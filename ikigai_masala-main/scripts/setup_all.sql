-- =============================================================================
-- IKIGAI MASALA — MASTER SETUP + OPTIMIZE (idempotent, safe to re-run)
-- =============================================================================
-- Creates the 4 tables on a fresh install and adds any column a running
-- database is missing. (The one-off migrations from the pre-counters schema and
-- the per-dish menu_history have run and were removed.)
--
-- Run it in the Supabase SQL Editor (Dashboard > SQL Editor > New query).
--
-- FINAL SCHEMA (4 tables):
--   clients (name PK, version, counters JSONB, created_at)
--   app_settings (key PK, value JSONB)
--   menu_history / week_signatures (history + cooldown tracking)
--
-- The whole per-client config is ONE document — clients.counters:
--     [{name, categories, slot_counts, theme_map}, …]
--   counters[0] is the primary (what the menu solver plans from); extra
--   entries are additional cuisine stations. Mode is derived (single ⇔ 1
--   counter, multi ⇔ 2+).
-- =============================================================================

-- 1. Clients — the whole config lives in the counters JSONB column.
--    `city` is an optional client location (Bangalore / Pune / Chennai /
--    Hyderabad / NCR); NULL means unset.
CREATE TABLE IF NOT EXISTS clients (
    name               TEXT PRIMARY KEY,
    version            INT  NOT NULL DEFAULT 1,
    counters           JSONB NOT NULL DEFAULT '[]'::jsonb,
    city               TEXT,
    serve_weekends     BOOLEAN NOT NULL DEFAULT false,
    item_cooldown_days INT,
    source_pools       JSONB,
    working_days       JSONB,
    is_launch_site     BOOLEAN NOT NULL DEFAULT false,
    shared_categories  JSONB,
    region_map         JSONB,
    created_at         TIMESTAMPTZ DEFAULT now()
);

-- 2. App-level settings (core_min_one_slots, constant_slots, fallback, etc.)
CREATE TABLE IF NOT EXISTS app_settings (
    key   TEXT  PRIMARY KEY,
    value JSONB NOT NULL
);

-- 3. Menu history — one row per (client, date, meal); the day's whole menu
--    lives in the `menu` JSONB column ({slot: item_base}, or
--    {counter: {slot: item_base}} for a multi-cuisine site). Item-level
--    cooldowns explode this in memory. (Was one row per dish — collapsed to one
--    row per day.)
--
--    `meal` is in the PRIMARY KEY because a site serving lunch AND dinner has
--    two menus for one date, and without it the second save silently replaces
--    the first. It defaults to 'lunch' so every existing row and every
--    single-meal client is unchanged.
CREATE TABLE IF NOT EXISTS menu_history (
    client_name  TEXT NOT NULL REFERENCES clients(name) ON DELETE CASCADE,
    service_date DATE NOT NULL,
    meal         TEXT NOT NULL DEFAULT 'lunch',
    menu         JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at   TIMESTAMPTZ DEFAULT now(),
    PRIMARY KEY (client_name, service_date, meal)
);

-- 4. Week signatures — one row per saved week plan
CREATE TABLE IF NOT EXISTS week_signatures (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    client_name     TEXT NOT NULL REFERENCES clients(name) ON DELETE CASCADE,
    week_start      DATE NOT NULL,
    week_signature  TEXT NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT now()
);

-- -----------------------------------------------------------------------------
-- MIGRATE existing databases into clients.counters
-- -----------------------------------------------------------------------------
ALTER TABLE clients ADD COLUMN IF NOT EXISTS version            INT   NOT NULL DEFAULT 1;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS counters           JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS city               TEXT;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS serve_weekends     BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS item_cooldown_days INT;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS source_pools       JSONB;
ALTER TABLE clients ADD COLUMN IF NOT EXISTS working_days       JSONB;
-- Launch sites (F: launch view). NOT NULL DEFAULT false means every client that
-- already exists becomes NON-launch the moment the column is added; only clients
-- configured through the launch view afterwards are flagged true.
ALTER TABLE clients ADD COLUMN IF NOT EXISTS is_launch_site     BOOLEAN NOT NULL DEFAULT false;
-- Cross-counter common categories (editor toggle+multiselect). NULL = none;
-- the planner falls back to the file-based value in client_rules.json (DXC).
ALTER TABLE clients ADD COLUMN IF NOT EXISTS shared_categories  JSONB;
-- Standing weekday -> regional theme pattern, e.g. {"thursday": "Tamil Nadu"}.
-- NULL and {} both read as "no regional days", so every existing row plans
-- exactly as it did. A region is picked per week on the planner; this column
-- only holds the pattern somebody chose to keep. Regions come from the item
-- list's `state_origin` column, so a city whose workbook lacks it simply has
-- none to offer and the planner hides the control.
ALTER TABLE clients ADD COLUMN IF NOT EXISTS region_map         JSONB;
-- Which services a client runs, as an ordered list: breakfast / lunch /
-- snacks / dinner. Replaces the older `serve_dinner` boolean, which could only
-- say "lunch, and maybe dinner". DEFAULT is lunch + dinner, so every existing
-- row plans both without anyone editing it; NULL reads as the same default in
-- `normalize_meals`, so a row written before this column existed behaves
-- identically to one written after.
ALTER TABLE clients ADD COLUMN IF NOT EXISTS meals              JSONB DEFAULT '["lunch","dinner"]'::jsonb;
-- Backfill in the same shape. A site that had serve_dinner=false was NOT
-- opting out of dinner — the column defaulted false and nobody ever set it —
-- so every row becomes lunch+dinner rather than carrying that false forward.
UPDATE clients SET meals = '["lunch","dinner"]'::jsonb WHERE meals IS NULL;
-- Add-on features (2.08.01): which optional planner sections a client sees.
-- Keys: regional_days, explain_menu, ask_chef, banned_vegetables (hides the
-- panel only; the ban always applies), veg_markers, last_served. NULL or a
-- missing key reads as OFF (`normalize_features`, src/client/client_config.py):
-- every switch is turned on per client in the editor.
ALTER TABLE clients ADD COLUMN IF NOT EXISTS features           JSONB;
-- `serve_dinner` is left in place rather than dropped: nothing reads it any
-- more, and dropping a column is the one migration step that cannot be undone
-- by re-running this file.

-- The week signature is per service too: `_write_week_signature` keys it by
-- (client, week, meal). Without this column a lunch save falls back to the
-- meal-free row, and a dinner save writes its menus and then fails here (found
-- on the live database, 17 Nov: no dinner week had a signature).
ALTER TABLE week_signatures ADD COLUMN IF NOT EXISTS meal TEXT NOT NULL DEFAULT 'lunch';

-- Migrate menu_history to the (client, date, MEAL) key. Idempotent: the column
-- is added with a default, existing rows become 'lunch', and the primary key is
-- only rebuilt when it does not already include `meal`. Dropping and recreating
-- the constraint is safe here because the widened key is a superset of the old
-- one — no existing row can collide under it.
ALTER TABLE menu_history ADD COLUMN IF NOT EXISTS meal TEXT NOT NULL DEFAULT 'lunch';
-- The regional day a saved date was planned with ('Karnataka', 'Tamil Nadu' ...),
-- shown again in the day header when the week is reopened. NULL = none.
ALTER TABLE menu_history ADD COLUMN IF NOT EXISTS region TEXT;
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.key_column_usage k
         WHERE k.table_name = 'menu_history'
           AND k.constraint_name = 'menu_history_pkey'
        GROUP BY k.constraint_name
        HAVING COUNT(*) = 2
    ) THEN
        ALTER TABLE menu_history DROP CONSTRAINT menu_history_pkey;
        ALTER TABLE menu_history
            ADD CONSTRAINT menu_history_pkey
            PRIMARY KEY (client_name, service_date, meal);
    END IF;
END $$;

-- -----------------------------------------------------------------------------
-- Indexes
-- -----------------------------------------------------------------------------
-- menu_history is keyed by its PK (client_name, service_date), which already
-- serves the "client + date range" cooldown query — no extra index needed.
CREATE INDEX IF NOT EXISTS idx_week_signatures_client_date
    ON week_signatures(client_name, week_start DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_week_signatures_unique
    ON week_signatures(client_name, week_start, week_signature);
-- (No index on clients.counters — it is never filtered on, so skipping it
--  saves storage and keeps writes cheap. Clients are looked up by PK.)

-- -----------------------------------------------------------------------------
-- Row Level Security + open policies (single-tenant app, anon key)
-- -----------------------------------------------------------------------------
ALTER TABLE clients          ENABLE ROW LEVEL SECURITY;
ALTER TABLE app_settings     ENABLE ROW LEVEL SECURITY;
ALTER TABLE menu_history     ENABLE ROW LEVEL SECURITY;
ALTER TABLE week_signatures  ENABLE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE policyname = 'Allow all on clients') THEN
        CREATE POLICY "Allow all on clients"        ON clients        FOR ALL USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE policyname = 'Allow all on app_settings') THEN
        CREATE POLICY "Allow all on app_settings"   ON app_settings   FOR ALL USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE policyname = 'Allow all on menu_history') THEN
        CREATE POLICY "Allow all on menu_history"   ON menu_history   FOR ALL TO anon, authenticated USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE policyname = 'Allow all on week_signatures') THEN
        CREATE POLICY "Allow all on week_signatures" ON week_signatures FOR ALL TO anon, authenticated USING (true) WITH CHECK (true);
    END IF;
END
$$;

-- -----------------------------------------------------------------------------
-- Optional sanity check (run separately):
--   SELECT name, counters FROM clients ORDER BY name;      -- 1+ counters each
-- -----------------------------------------------------------------------------
