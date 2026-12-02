# NCR — ontology integration

NCR (Delhi National Capital Region) is a North Indian city list with non-veg and
welcome drinks. This documents how its ontology was integrated, what data
corrections it needed, and how its pools and per-client logics are wired.

## The list

`data/raw/city_items/ncr.xlsx` — **1,630 items** (1,544 as imported, plus the
sambar / north rice / south bread the corrections below added), derived by
the deleted `normalize_city_ontology` step from `source_workbooks/NCR_menu_items.xlsx`.
Unlike Pune/Chennai, the raw file arrived already in the master 135-column schema
(a mapping pipeline had run — it carries `Mapping_Log`, `Review_Required` and
`Data_Quality_Log` sheets), so normalisation was a light pass (`--client-pool
keep` to preserve the embedded client tags; no flags needed coercing).

Declared categories (`ontology_categories.json`): welcome_drink, soup, salad,
bread, rice, veg_dry, veg_gravy, starter, dal, dessert, healthy_rice, curd_side,
nonveg_main. No rasam/sambar — see corrections below.

Ruleset: `customisation/rules/region/ncr.json` `extends` Bangalore and adds one
## Data corrections applied

Every correction is an idempotent script with a test, run in this order after the
normaliser (which rebuilds from the raw list and drops hand fixes):

1. **`seafood_taxonomy.py`** — NCR has 2 fish rows (`fish_curry`, `goan_fish_curry`);
   set `is_seafood`/`is_fish_dish` and moved them off the chicken buckets the
   import filed them under.
2. **`course_type_corrections.py`** (`ncr` block) — 31 misfiles the auditor
   caught, e.g. `kulfi`/`mathura_peda`/`rava_kesari` sitting in `veg_gravy` (a
   dessert served as a gravy), `kokum`/`mint_mojito`/`jaljeera` as gravies (they
   are welcome drinks), 4 soups filed as gravies, and **5 unservable** non-veg
   rows filed outside `nonveg_main` (`chicken_fried_rice`, `dhaba_chicken_curry`,
   `egg_curry_masala`, `kolhapuri_chicken`) plus `soya_keema` whose protein was
   wrongly `mutton` (it is minced soya).
3. **`remove_generic_rows.py`** (`ncr` block) — 10 rows named for a *category*,
   not a dish (`dal`, `rice`, `salad`, `sambar`, `rasam`, `chutney`, …). The only
   `rasam` and `sambar` rows were these bare labels, so NCR carries no
   rasam/sambar station — correct for a North list. `curd`, `papad` and `pickle`
   are KEPT: single fixed thali condiments/staples printed as-is.
4. **`dessert_cuisine_corrections.py`** — retagged 35 desserts by region
   (payasam/kesari families → south, western bakery → continental).
5. **`ncr_cuisine_corrections.py`** — 24 savoury dishes the pipeline mislabeled
   `cuisine_family = continental` (17 North Indian chicken curries in
   nonveg_main — each already `sub_category = chicken_north_*`, so the row
   contradicted itself — and 7 Indian chaat/pakora starters) → `north_indian`.
   They were silently **unservable**: ThemeSlotFilterRule hides a continental
   dish on every non-continental day, and no NCR client runs a continental day.
   Genuinely-continental veg_dry/soup rows are left alone.
6. **`ncr_fuzzy_unmerge.py`** — see next.
7. **`ncr_bread_misfiles.py`** — 12 curries/dals/a salad the pipeline filed as
   `course_type = bread`, so a counter could serve `paneer_jaipuri` (a paneer
   curry) as the day's roti. Ten re-filed, 2 removed. NCR bread 66 → 54.
8. **`add_ncr_sambar.py`** — 10 vegetable sambars copied from the master, since
   the raw list carried none (see item 3).
9. **`add_ncr_north_rice.py`** — 16 vegetarian North-Indian rices. See
   "Two pools that ran dry" below.
10. **`ncr_south_bread.py`** — a real South Indian bread pool. Same section.

## Two pools that ran dry

Both were invisible in a single week's plan and only appeared under the rolling
endurance sweep (5 consecutive weeks, each saved to history so the 20-day item
cooldown accumulates — the way the app is actually used). Neither showed up as a
starved slot: each pool looked healthy in isolation, and the shortfall only
existed *after* the theme filter narrowed it to one cuisine.

**North rice (6 of 8 counters).** Every NCR counter themes most or all of the
week `north`, so `rice` narrows to NCR's north-Indian rices. 18 of the original
23 were mixed-veg pulao or biryani — a family `mixedveg_pulao_biryani_weekly`
caps at **one day a week** — leaving 5 dishes to cover the other four days. Week
1 spent all five; from week 2 the cooldown had banned every one and the slot had
nothing legal left. That is what broke Carelon, Corning, SAEL, Siemens and
Stryker NCR in week 2, and Airtel Noida in week 3. `add_ncr_north_rice.py`
imports 16 rices from outside the capped family (rich pulaos, everyday pulaos,
the khichdi family), taking the usable count 5 → 21 against the ~19 a daily slot
needs (`floor(20 × 5/7) + 5`).

**South bread (Junglee Games).** Junglee is the only NCR counter with a
south-themed weekday (Thursday). The bread cuisine lock narrows `bread` to
`cuisine_family == south_indian`, and NCR carried **three** such rows — `idli`,
`idly`, `malabar_paratha` — of which the first two are one dish spelled twice
*and* both `is_rice_bread`. Once week 1 served `malabar_paratha` the cooldown
left nothing but rice-breads, so the bread slot was **forced**. Coupling rule 38
(rice-bread ⇒ liquid rice) then demanded a liquid rice, while the same cuisine
lock offers a south day 16 rices of which **none** is liquid — every khichdi in
NCR is north Indian. The two demands cannot both hold, so the solve came back
INFEASIBLE in 14 s (proven, not a timeout) with no slot to point at; dropping
any one of `item_cooldown_20d`, `theme_cuisine_filter` or `deep_fried_coupling`
unblocked it, which is the signature of a three-way conflict rather than a data
gap in one rule. `ncr_south_bread.py` retags the idli/vada rows the pipeline
left with no cuisine, removes the four duplicate spellings, and imports 12 south
breads — **6 of them deliberately not rice-bread** (kerala parotta, ragi / wheat
/ onion-tomato dosa, pesarattu, adai), which is the part that breaks the forced
chain. South bread 3 → 17, 7 of them non-rice-bread.

*Cadence.* A real south bread pool would otherwise put a dosa or idli on the
south day **every** week, because the cuisine lock narrows the slot to them —
wrong for a North Indian site, where the dosa/idli/parotta family is a treat and
the daily bread is a chapati. `ncr.json` therefore carries one NCR-specific
rule, `ncr_south_bread_cadence`: a `selector_history_window` on
`cuisine_family: south_indian` scoped to `base_slot: bread`, `window_days: 15`.
With a weekly south day that lands the family about once every three weeks
(served on day X, the next two south days at X+7 and X+14 fall inside the
window; X+21 clears it). It is safe by construction: when every south bread is
banned the cuisine lock finds no south candidate and falls back to the whole
bread pool, so the day serves a chapati rather than starving — pinned by
`test_ncr_south_bread.py::test_banning_the_family_leaves_the_south_day_a_bread`.
Shorten `window_days` to 13 for a strict fortnight.

The window is only half of it. It reads history, so it cannot stop two south
breads inside ONE plan — and the bread cuisine lock runs only on south/north
days (`ThemeSlotFilterRule.pre_filter_pool` sends biryani, chinese, continental
and mix days down other branches that never touch bread), so on those days every
south bread stays a candidate. Junglee's week 1 duly came back with `pesarattu`
on the biryani Wednesday *and* `malabar_paratha` on the south Thursday. The
within-plan half is `ncr_south_bread_weekly_max`, a `selector_frequency`
`max: 1` over the same selector — the pairing docs/repo_map.md note 23 describes. With
it the one allowed day goes to the south day, which the lock forces anyway, and
the biryani day is back to a roti.

## The fuzzy-merge reversal (client-requested)

The raw file fuzzy-matched each source dish name to the master at 0.82 string
similarity and, on a match, **overwrote the source name with the master name**
(`Mapping_Log` decision `ACCEPT_REVIEW`, 190 of them). Most are harmless spelling
variants — `kadhai`→`kadai`, `chola`→`chole`, `laddoo`→`laddu`, `ajwain`→`ajawin`
— and stay merged. But string similarity is blind to meaning, and **13 collapsed
genuinely different dishes**. The client confirmed only spelling variants may
merge; these were restored:

| Lost dish | Wrongly became | Fix |
|---|---|---|
| aloo_matar (peas) | aloo_tamatar (tomato) | split — a real aloo_tamatar existed too |
| aloo_matar_dry / _gravy, soya_matar | aloo/soya_tamatar\* | rename back |
| paneer_butter | paneer_mutter (peas) | rename back |
| matar_mushroom | malai_mushroom (cream) | rename back |
| lauki_kofta (gourd) | malai_kofta (cream) | rename back |
| kala_chana (black) | kabul_chana (white) | rename back |
| bhuna_chicken (N. Indian) | hunan_chicken (Chinese) | rename + refile off the Chinese bucket |
| paneer_achari | paneer_chingari | rename + restore paneer identity |
| paneer_adraki (ginger) | paneer_kadai (wok) | split — a real kadai paneer existed too |
| punjabi_kadhi, veg_kadhi (yogurt curry) | punjabi/veg_kadai (wok) | rename back |

Tellingly, the merged rows kept the *source* dish's attributes (the merged
`aloo_tamatar` row was key_ingredient `potato`, `malai_kofta` was `bottle_gourd`),
so the corruption was in the name — which is why most fixes are a rename. Two are
COLLISIONS (a real dish *and* a spelling variant both merged into the same row):
those are split, the existing row kept as the real dish and a fresh row added for
the restored one. The other ~177 merges are left as-is (`Review_Required` still
lists them for the client to eyeball).

## Pools: the full city list (no `common`)

Every NCR row is tagged to one or more of the **8 real NCR clients** (Stryker,
Carelon, Junglee Games, Airtel Noida, Sinch, Siemens, SAEL, Corning) and there is
**no `common` pool**. In the live DB every NCR client has `source_pools = []`.
Under the old F5 rule that resolved to common-only → an empty menu.

NCR is now listed in `src.constants.FULL_POOL_CITIES` alongside Bangalore, so
**every** NCR client plans from the whole NCR ontology, differentiated by its
per-client rules (below) rather than by dish pools. That was already the
observed behaviour, but only by accident: `source_pools = []` resolves to
common-only, which matches zero NCR rows, and `filtered_menu_data` falls back to
the full list when a subset comes out empty. Naming the city makes it
intentional, and it also keeps the whole list for a client who *does* set
`source_pools` — assigning `['stryker']` no longer drops that client to one
site's 504 dishes. The per-client `client` tags stay in the workbook; remove
`'ncr'` from `FULL_POOL_CITIES` to restore per-client narrowing.

## Client-specific logics

The client's `Site_Specific_Menu_items_logic` workbook carries per-site rules for
five NCR sites, and a later rulebook added Carelon, Corning and SAEL. Sheet → client-name mapping (they differ): `Stryker Sector 59` →
**Stryker NCR**, `Seimens` → **Siemens**, `Airtel Plot 5` → **Airtel Noida**,
`Sinch` → **Sinch NCR**, `Junglee` → **Junglee Games**. Encoded in
`customisation/rules/client/<slug>.json`, tested in `tests/test_ncr_client_logic.py`:

| Client | Encoded (lunch) | Deferred / out of scope |
|---|---|---|
| Stryker NCR | salad 1 = green salad daily (salad 2 varies); bread 1 = tawa roti daily (bread 2 varies); rice split — flavour rice Mon/Wed/Thu/Fri, white rice Tue only; 2 paneer gravies + 1 kofta gravy/wk; egg gravy 1×/wk; fish ≤1/wk; fish/biryani/sambar **once per 15 days** (history-checked at generation via `selector_history_window`); **'biryani not the same week as fish'** (`same_day_exclusion` `scope: week`) | positive 'serve a biryani day once/15 days' (the min direction across plans, not expressible from history bans); **10 sambar were imported into NCR** (the deleted `add_ncr_sambar` step) — serving them still needs a sambar/dal_sambar slot on the counter plus the 15-day cadence rule; 'Thursday special' (undefined); cut fruit (breakfast) |
| Siemens | salad = green salad daily; bread = plain chapati daily; non-veg pair — Tue one egg + one chicken, other days two chicken; 1 paneer + 1 soya/wk; kofta ≤1/wk | kofta 'once per 2 weeks' (capped to ≤1/wk; fortnightly is history-checked); tetrapack juice (snacks); brown bread / cut fruit / boiled egg (breakfast) |
| Airtel Noida | paneer 2×/wk; non-veg Wed & Fri only; potato ≤2×/wk | fish / paratha monthly (long-horizon); 'no repeat in 15 days' (already covered by cooldown 20); Wed 'regional theme' (needs the cuisine named) |
| Sinch NCR | bread = tawa roti daily; flavour rice Mon/Wed, white rice Tue/Thu/Fri; raita Mon/Fri only; welcome drink Tue/Thu only; **starter Wednesday only + chaats only**; chicken Mon/Wed/Fri, egg curry Tue/Thu; paneer 1×/wk | the starter rules are **inert until a starter category (count 1) is added** to this counter in the editor — then they activate (verified in the tests); only 3 chaat starters exist today (dhokla/kachori/samosa_chaat), add more for a 4th consecutive week |
| Junglee Games | chicken 4×/wk; egg curry 1×/wk; paneer 1×/wk | one chaat item 1×/wk (no starter/salad slot on this counter — add one to serve it) |
| Carelon | 2 breads — tawa roti pinned to cell 1, cell 2 held to a flavoured bread; paneer gravy 2×/wk and never consecutive; 1 kofta/wk; no non-veg Tue or Sat (it serves 7 days); egg gravy ≤1/wk; curd side is a raita; white rice Mon/Thu/Sat with flavour rice on the other four | — |
| Corning | roti pinned daily; paneer 2×/wk; curd side is a raita; white rice Thu with flavour rice on the other four | the grid's Seasonal Greens / Green Base / Cyclic Toppings rows are a salad BAR the diner assembles, not a slot — the same reading Corning Chakan's Pune menu got — and Fruit 1 / Fruit 2 likewise |
| SAEL | tawa roti pinned daily; veg dry Mon/Wed/Fri and veg gravy Tue/Thu, which is also 'veg dry and Veg Gravy cant come together'; paneer 1×/wk; curd side is a raita; white rice Wed with flavour rice on the other four | the counter's row declares BOTH veg slots daily, so the day split is what cuts the plate to the one veg dish the sample grids print — confirm that is intended |

"When white rice is served we will not serve flavour rice and vice verse" is in
all three of the new sheets with a count but never a weekday, so each site gets a
fixed split copied from its own sample week. The days are a CHOICE, each
`_comment` says so, and the two rules of a pair move together.

Selectors: `primary_protein` = paneer/chicken/soya, `is_egg_dish`,
`is_fish_dish`, `is_veg_kofta_gravy`, `key_ingredient` = potato, `item` =
green_salad / tawa_roti (staple pins). "N times a week" is `exact`/`min`/`max`
day-count (`selector_frequency`, auto-capped so it never forces INFEASIBLE);
day-specific placement uses `slot_composition.components_by_weekday`; "non-veg
only Wed/Fri" and the rice/raita/welcome-drink weekday windows use
`slot_day_restriction`; a same-dish-daily staple pinned into one expansion of a
multi-slot (Stryker salad 1 / bread 1) also carries a `repeatable_items`
declaration so `unique_items` allows the daily repeat.

**Two operator notes:**
- **Stryker bread must be slot_count 2** for the second (varying) bread the
  sample shows — the live counter has bread 1. At count 1 the pin still holds
  (tawa roti daily) with no second bread; set it to 2 in the editor to get the
  variety bread.
- **Stryker and Siemens disable `deep_fried_coupling`** (the Bangalore rice-bread /
  deep-fried-family rule). It links bread to the deep-fried rice/veg-dry family
  and cannot be satisfied once bread is pinned to plain chapati / tawa roti on
  these simple North-Indian counters; it is irrelevant to the NCR menu.

The **15-day / fortnightly cadences** (Stryker fish/biryani/sambar, Siemens
kofta) exceed a weekly horizon, so they are enforced across plans by the
`selector_history_window` rule type (docs/repo_map.md note 23): it reads saved
`menu_history` and bans the whole family on dates within the window of a prior
occurrence, paired with a within-plan `max` cap. So "fish once per 15 days" is
now automatic — a fish served last week holds the family off until the 15 days
clear — not a manual check. Stryker's sambar window is inert until the counter
serves sambar (switch `dal` → `dal_sambar`); Stryker's biryani window enforces
the *cap* half only. **"Biryani not the same week as fish"** is now enforced
directly by `same_day_exclusion` with `"scope": "week"`
(`strykerncr_fish_biryani_not_same_week`) — a within-plan constraint over the
whole horizon rather than a history read (docs/repo_map.md §4.2 + note 23). Only the
positive "serve a biryani day once/15 days" (the min direction across plans)
stays deferred. The remaining **deferred** rows are the ones the next round of
client input / a sample menu should pin down.
