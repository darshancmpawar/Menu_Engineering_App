"""
Shared constants for slot names, display labels, and other static config.

This module has zero heavy dependencies (no pandas, no ortools) so it can be
safely imported by lightweight layers like the UI without triggering the full
preprocessor import chain.
"""

from typing import Dict, List, Set

# ---------------------------------------------------------------------------
# Objective priority tiers (weighted-lexicographic)
# ---------------------------------------------------------------------------
# Hard rules are CP-SAT constraints, so a returned plan already satisfies all
# of them. Soft rules only shape the objective; to apply them *by priority*
# (rulebook §7 — never sacrifice a higher-priority soft rule to satisfy a
# lower one) each tier's weight is ~1000x the next. With realistic per-tier
# violation counts (tens, not thousands) a single higher-tier unit outweighs
# the entire pile of every lower tier, so one weighted solve behaves
# lexicographically without the cost of staged re-solves. The random
# tie-breaker (0..~1e3 per cell) sits below LOW.
OBJECTIVE_TIER_WEIGHTS: Dict[str, int] = {
    'theme': 10 ** 15,   # cuisine consistency — the top soft objective
    'high': 10 ** 12,    # rulebook high-priority soft rules
    'medium': 10 ** 9,   # rulebook medium-priority soft rules
    'low': 10 ** 6,      # rulebook low-priority soft rules
}

# ---------------------------------------------------------------------------
# Default weekday → cuisine-theme mapping (Mon..Fri)
# ---------------------------------------------------------------------------
# Single source of truth shared by the solver's global fallback
# (``_helpers.weekday_type``) and each client's default ``theme_map``
# (``client_config.DEFAULT_THEME_MAP``). Weekends / other days fall back to
# holiday / normal in ``weekday_type``.
DEFAULT_WEEKDAY_THEMES: Dict[str, str] = {
    'monday': 'mix',
    'tuesday': 'chinese',
    'wednesday': 'biryani',
    'thursday': 'south',
    'friday': 'north',
}

# ---------------------------------------------------------------------------
# Weekdays — one ordered list, everything else derived from it
# ---------------------------------------------------------------------------
# Six modules used to type out their own weekday table: the solver's name
# tuple, an alias->name map in `menu_solver`, alias->index maps in
# `slot_day_restriction_rule` and `selector_frequency_rule`, and two more in
# the regional-day code. They held the same fact in three shapes, and the
# hazard was them drifting: adding "thurs" to one leaves a config that works in
# `slot_day_restriction` and is silently ignored in `forbidden_weekdays` — a
# weekday ban that reads as configured and bans nothing.
#
# Both lookup shapes are still needed (a NAME is what `working_days` compares
# against, an INDEX is what `date.weekday()` needs), but deriving both from one
# tuple means they cannot disagree, which is better than a test checking that
# they have not. Indexed rather than `strftime('%A')` because `%A` is
# locale-dependent and would break every weekday comparison under a non-English
# locale.
WEEKDAY_NAMES: tuple = (
    'monday', 'tuesday', 'wednesday', 'thursday',
    'friday', 'saturday', 'sunday',
)

#: Accepted spelling -> weekday index (0 = Monday), long and 3-letter forms.
WEEKDAY_INDEX: Dict[str, int] = {
    spelling: i
    for i, name in enumerate(WEEKDAY_NAMES)
    for spelling in (name, name[:3])
}

#: Accepted spelling -> full lowercase name.
WEEKDAY_CANON: Dict[str, str] = {
    spelling: WEEKDAY_NAMES[i] for spelling, i in WEEKDAY_INDEX.items()
}


def canonical_weekday(value) -> str:
    """Full lowercase weekday name for a spelling, or ``''`` if unrecognised.

    Empty rather than the input echoed back, so a caller storing the result
    cannot persist a typo as though it were a weekday.
    """
    return WEEKDAY_CANON.get(str(value).strip().lower(), '')

# ---------------------------------------------------------------------------
# Slot names
# ---------------------------------------------------------------------------

SLOT_SUFFIX_SEP = '__'

BASE_SLOT_NAMES: List[str] = [
    'welcome_drink', 'infused_water', 'soup', 'nonveg_soup', 'salad',
    'bread', 'rice',
    'veg_dry', 'veg_gravy', 'starter', 'dal', 'sambar', 'rasam', 'dessert',
    # other veg categories (shown after the mains)
    'healthy_rice', 'curd', 'curd_side', 'curd_rice',
    'dal_rasam', 'sambar_rasam', 'dal_sambar',
    # Solved from the Papad category since 2.08.01 (owner, 18 Nov), no longer
    # the fixed text "Papad".
    'papad',
    # Solved from the Chutney category since 23 Nov (owner), like Papad.
    'chutney',
    # breakfast only (BREAKFAST_ONLY_SLOTS)
    'beverage', 'breakfast_main', 'side', 'breakfast_chutney', 'accompaniment', 'sandwich',
    'snack', 'fruit', 'condiment',
    # non-veg last
    'nonveg_main', 'nonveg_sandwich',
]

# `dressing` is the salad's own fixed-text row, never the chutney (owner, 23 Nov).
# `speciality` names the day's theme menu, text only (Corning Chakan's
# Wednesday, owner 9 Dec); no CONSTANT_ITEMS default, so only a pin prints it.
CONST_SLOTS: List[str] = ['white_rice', 'pickle', 'dressing', 'speciality']

# Breakfast is its own session of the city list (the `session` column). These
# rows exist only at breakfast; the config editor offers a breakfast service
# BREAKFAST_SLOTS and nothing else, and every other service everything else.
# `breakfast_chutney` is a chosen dish, unlike the fixed-text `chutney`.
# `accompaniment` is the whole accompaniment list in one row (chutney, sambar,
# curry, curd, pickle); a `pairing` rule picks one or two to suit the main.
BREAKFAST_ONLY_SLOTS: List[str] = [
    'beverage', 'breakfast_main', 'side', 'breakfast_chutney', 'accompaniment', 'sandwich',
    'nonveg_sandwich', 'snack', 'fruit', 'condiment',
]
# `snack` is the Snacks service's row, not breakfast's (owner, 23 Nov).
BREAKFAST_SLOTS: Set[str] = (set(BREAKFAST_ONLY_SLOTS) - {'snack'}) | {
    'salad', 'veg_gravy', 'sambar', 'curd_side', 'nonveg_main'}
# The evening-snacks session: a snack and the accompaniments that go with it
# (Corning Chakan, owner 23 Nov).
SNACKS_SLOTS: Set[str] = {'snack', 'accompaniment'}
# The services a regional day applies to (owner, 18 Nov): not breakfast or snacks.
REGIONAL_MEALS = frozenset({'lunch', 'dinner'})
# The only row a rule may leave blank on some days, and only at breakfast and
# snacks (owner, 18 + 23 Nov): Accompaniments holds the sides the main asks for.
BLANK_ALLOWED_SLOTS = frozenset({'accompaniment'})
BLANK_ALLOWED_MEALS = frozenset({'breakfast', 'snacks'})
# Rows whose dish may come back on another day of a plan (owner, 25 Nov: "chutney
# can repeat"). unique_items charges each repeat instead of forbidding it, so
# they still vary whenever the list allows.
REPEAT_ALLOWED_SLOTS = frozenset({'chutney'})

# Add-on features, switched per client in the editor (`clients.features`).
# Every one is OFF until switched on for a client (owner, 2026-11-17); a
# missing key, or a database without the column, reads as off. They only show
# or hide a section: `banned_vegetables` off hides the panel, the ban itself
# still runs.
FEATURE_DEFAULTS: Dict[str, bool] = {
    'regional_days': False,
    'explain_menu': False,
    'ask_chef': False,
    'banned_vegetables': False,
    'veg_markers': False,
    'last_served': False,
}

# Default item-cooldown window (days): a dish served within this many days
# before a date is banned from that date. THREE WEEKS, and it spans services —
# `HistoryManager.explode_history_rows` drops the `meal` column, so a dish
# served at dinner is banned from lunch for the same three weeks and the other
# way round. Lives here rather than in `client_config` because three places
# needed the number (the rule's own default, `banned_items_by_date`, and the
# per-client column's default) and three copies of a window are three things
# that can disagree. Per-client overridable via `clients.item_cooldown_days`.
DEFAULT_ITEM_COOLDOWN_DAYS: int = 21

# Canonical order for BOTH the config editor and the rendered menu (table +
# Excel). Interleaves base and constant slots: welcome drink → soup → salad →
# breads/rices → veg dry → veg gravy → starter → dal/sambar/rasam → dessert →
# other veg categories → non-veg last. `slot_sort_key` and the slot editor both
# rank by this list, so config order and display order always match.
DISPLAY_SLOT_ORDER: List[str] = [
    'speciality', 'welcome_drink', 'beverage', 'breakfast_main', 'side', 'breakfast_chutney', 'accompaniment',
    'infused_water', 'soup', 'nonveg_soup', 'salad', 'dressing', 'sandwich', 'snack', 'fruit',
    'bread', 'rice', 'white_rice',
    'veg_dry', 'veg_gravy', 'starter', 'dal', 'sambar', 'rasam', 'dessert',
    # other veg categories
    'healthy_rice', 'curd', 'curd_side', 'curd_rice',
    'dal_rasam', 'sambar_rasam', 'dal_sambar', 'papad', 'pickle', 'chutney',
    'condiment',
    # non-veg last
    'nonveg_sandwich', 'nonveg_main',
]

# Combination categories: ONE visible slot that alternates between two
# component course_types across the week — the majority variant fills most
# days, the minority the rest (see COMBO_MINORITY split). Keyed by the combo
# slot → (majority_course_type, minority_course_type).
COMBO_CATEGORIES: Dict[str, tuple] = {
    'dal_rasam':    ('dal', 'rasam'),     # 3 dal + 2 rasam over 5 days
    'sambar_rasam': ('rasam', 'sambar'),  # 3 rasam + 2 sambar over 5 days
    'dal_sambar':   ('dal', 'sambar'),    # 3 dal + 2 sambar over 5 days (dal majority)
}

# Categories that are selectable per client but OFF by default (a fresh client
# does not get them until an admin adds them in the editor): the optional
# plain-curd station, the curd-rice station, and the combination categories.
# `infused_water` and `nonveg_soup` join the selectable-but-off set: they came
# from one client's menu (Booking.com) and switching them on for the other 50
# Bangalore counters would change every one of their plans.
DEFAULT_OFF_SLOTS: Set[str] = (
    {'curd', 'curd_rice', 'infused_water', 'nonveg_soup',
     # Opt-in as it was while it was a fixed row: a fresh client still starts
     # without it, and a session without papads (breakfast) does not need one.
     'papad', 'chutney'}
    | set(COMBO_CATEGORIES) | set(BREAKFAST_ONLY_SLOTS)
)

# Slots whose items may repeat freely across the horizon (exempt from the
# unique-items constraint and the item-cooldown pre-filter). ``curd`` is a
# plain-curd station: the same plain curd is a daily staple, so it must not be
# starved by cooldown or forced to vary day-to-day by unique_items.
# `curd_rice` sits here with `curd` because curd rice is a STAPLE, the way
# steamed rice is: the same bowl every day is what the station serves, not a
# variety slot to rotate. It is therefore exempt from `unique_items` as well as
# the cooldown. (It was only cooldown-exempt before, so `unique_items` still
# demanded a distinct curd rice per day — ToastTab CHN has 2 and needed 3.)
REPEATABLE_SLOTS: Set[str] = {'curd', 'curd_rice'}

# Slots exempt from the item-cooldown ban ONLY — unlike REPEATABLE_SLOTS they
# KEEP unique_items, so they still serve distinct dishes within a week and only
# repeat once every distinct dish has been used ("once everything is done").
#
# The curd/raita side (``curd_side``), curd-rice station (``curd_rice``), ``soup``
# and ``healthy_rice`` are condiment/side slots with small pools (2-13 distinct
# dishes). The 21-day cooldown is a hard ban, so over a multi-week run it empties
# these pools and the solve goes INFEASIBLE — a fleet sweep found this drained
# ~18 counters by week 2-3. They are sides, not variety centrepieces, so the
# cross-week no-repeat window is wrong for them: dropping the hard ban lets the
# pool stay full, while unique_items still varies them within the week and the
# soft freshness objective rotates least-recently-served first across weeks — so
# they only repeat once the whole cycle of distinct dishes is used. Pan-India
# (global), mirroring how plain ``curd`` is already cooldown-exempt.
COOLDOWN_EXEMPT_SLOTS: Set[str] = {
    'curd_side', 'curd_rice', 'soup', 'healthy_rice',
    # Same argument as `soup`: sides with a small pool, where a hard 21-day ban
    # empties the slot before the cycle of distinct dishes is used up. They keep
    # unique_items, so they still vary within the week.
    'infused_water', 'nonveg_soup',
    # Breakfast's small rows (6-15 dishes each), same argument.
    'condiment', 'side', 'fruit', 'snack', 'breakfast_chutney', 'accompaniment',
    # 4-14 papads a city: no repeat within the week, least recent first after.
    'papad',
    # 5-75 chutneys a city, the same argument.
    'chutney',
}

# The two yogurt-side categories are mutually exclusive on a single counter:
# a counter serves EITHER plain curd OR the curd/raita side, never both. The
# curd-rice station is independent and may be combined with either.
MUTUALLY_EXCLUSIVE_SLOT_GROUPS: List[frozenset] = [frozenset({'curd', 'curd_side'})]


def combo_minority_count(n_days: int) -> int:
    """Days the *minority* variant of a combination category gets over an
    ``n_days`` horizon — as many as it can have without outnumbering the
    majority, which is ``n_days // 2``.

    That is the client's own week: "dal Mon/Wed/Fri, sambar Tue/Thu" is three
    and two, and three and two is what five days give. What it also does, and
    the 2-of-5 ratio this used to scale did not, is **alternate**. Two majority
    days can avoid being adjacent only while ``majority <= minority + 1``, and
    the old formula broke that on every horizon from six days up except seven
    and nine — a six-day week came out dal / sambar / dal / **dal** / sambar /
    dal, and a ten-day one was worse. Six was the one anybody noticed because
    six is a week with Saturday service.

    The majority still never has fewer days than the minority, since
    ``n_days // 2 <= n_days - n_days // 2`` for every ``n_days``.
    """
    return 0 if n_days < 2 else n_days // 2

CONSTANT_ITEMS: Dict[str, str] = {
    'white_rice': 'steamed rice',
    'pickle': 'Pickle',
    'dressing': 'Dressing',
}

# Slots the day's theme must NOT hard-filter by cuisine. `dessert` and
# `curd_side` are here because a sweet or a raita does not have to match the
# day's region: serve the region's own when there is a good one, otherwise any
# is fine. Hard-narrowing them starved single-theme counters — L&T's all-south
# lunch saw 4 south desserts and 3 south raitas for a 5-day week and went
# INFEASIBLE, while Bangalore held 256 desserts. They are also in
# THEME_FALLBACK_SLOTS, which keeps "own region first" as a *preference*.
EXEMPT_FROM_CUISINE: Set[str] = {
    'welcome_drink', 'dal', 'sambar', 'rasam',
    'dal_rasam', 'sambar_rasam', 'dal_sambar',
    'starter', 'soup', 'salad', 'healthy_rice', 'curd_rice',
    'dessert', 'curd_side',
    # An infused water and a chicken broth carry no regional identity, so the
    # theme filter must not narrow them on a south/north/chinese day.
    'infused_water', 'nonveg_soup',
    # Nor does plain curd, the Curd row's only dish since 2.08.01: narrowed, it
    # warned "0 north curd items" on every North day.
    'curd',
    # A papad or a chutney goes with any day's menu.
    'papad', 'chutney',
}

REPEATABLE_ITEM_BASES: Set[str] = {'curd'}

# Ontology flags marking a dish that recurs like a staple **within one slot**:
# the SAME dish may be served every day there, the way steamed rice is. Such a
# dish is exempt from unique_items and from the item-cooldown ban, exactly like
# the plain-curd station — the 21-day no-repeat window governs ordinary dishes,
# not staples.
#
# The chicken kebab on a non-veg station is one of these. Treating it as an
# ordinary dish made a 5-dish counter unsatisfiable: only one kebab is eligible
# for a common-only client, so "a kebab every day" needed five distinct ones. It
# is a staple, not a variety slot.
#
# Keyed BY SLOT on purpose. ``is_tandoor`` also marks tandoor breads
# (butter_naan, butter_kulcha) and veg kebabs, and a flat flag list would have
# let butter naan repeat all week in the bread slot and skip its cooldown. The
# kebab is a staple of the non-veg station specifically.
REPEATABLE_ITEM_FLAGS_BY_SLOT: Dict[str, Set[str]] = {
    'nonveg_main': {'is_tandoor', 'is_tandoor_nonveg_dry'},
}

_TRUTHY = ('1', 'true', 'yes', 'y')


def repeatable_row(row, base_slot: str = None) -> bool:
    """True when *row* is a staple that may recur daily in *base_slot*.

    Matches on item name (:data:`REPEATABLE_ITEM_BASES`) or, when *base_slot* has
    an entry in :data:`REPEATABLE_ITEM_FLAGS_BY_SLOT`, on any of that slot's flag
    columns being set — so the ontology decides which dishes are staples and the
    slot decides where that applies. ``base_slot=None`` checks names only.

    ONTOLOGY-WIDE, so anything here is a staple in every city. A staple in ONE
    city is a `repeatable_items` rule in that city's ruleset instead, read
    through `matches_declared` — see NCR's sambar and Chennai's rasam.
    """
    name = str(row.get('item', '') or '').strip().lower()
    if name in REPEATABLE_ITEM_BASES:
        return True
    for flag in REPEATABLE_ITEM_FLAGS_BY_SLOT.get(base_slot or '', ()):
        value = row.get(flag)
        if value is not None and str(value).strip().lower() in _TRUTHY:
            return True
    return False

# Proteins that mark a dish non-vegetarian (matched against the ontology's
# ``primary_protein`` column, plus the ``is_egg_dish`` flag). Single source of
# truth shared by the UI's red-dish tagging AND the pool builder's rule that
# non-veg items may appear only in the nonveg_main slot.
NONVEG_PROTEINS: Set[str] = {
    'chicken', 'egg', 'mutton', 'lamb', 'goat', 'fish', 'prawn', 'prawns',
    'shrimp', 'crab', 'keema', 'kheema', 'meat', 'seafood', 'beef', 'pork',
    'duck', 'turkey',
}

# The slots a non-veg dish may be served in. Every guard tests the SET, because
# a non-veg soup is also legitimately non-veg and would otherwise be dropped
# from its own slot by `_nonveg_mask`.
NONVEG_SLOTS: Set[str] = {'nonveg_main', 'nonveg_soup', 'nonveg_sandwich'}

PULAO_SUBCATS: Set[str] = {
    'south_veg_pulao', 'north_simple_veg_pulao', 'north_rich_pulao',
    'millet_pulao', 'mixed_grain_pulao',
}

# Slots whose pool is NOT hard-filtered by cuisine but which still *prefer* the
# day's region: the solver samples the theme-matching items first and pays a
# fallback penalty when it has to reach outside. That is "fit its own region
# first, otherwise take one from another region" — the rule for `dessert` and
# `curd_side`, which have no regional obligation but should still read as local
# when the city carries a suitable dish.
THEME_FALLBACK_SLOTS: Set[str] = {'starter', 'veg_dry', 'dessert', 'curd_side'}

# Cities where EVERY client plans from the whole city list, ignoring the
# per-client `source_pools` narrowing (F5).
#
# Bangalore is here because the narrowing was costing far more than it bought:
# only 893 of its 4,349 rows carry `common`, the other 3,456 sit in eight
# client pools (healthineers 1,870 · continental 752 · cloudera 666 ·
# infineon 463 · zscalar 300 · amadeus 297 · computacenter 256 · icon 103), and
# most Bangalore clients have `source_pools = []` — so they were planning from
# roughly a fifth of the list while the rest was unreachable. An all-south
# counter like L&T saw 9 south desserts where the city holds 69.
#
# NCR is here for the same reason, and its list is even more lopsided: it has
# NO `common` pool at all — all 1,630 rows are tagged to one of eight sites
# (stryker 504 · carelon 443 · junglee games 353 · airtel noida 273 · sinch 247
# · siemens 223 · sael 203 · corning 124), with 93 untagged. Every live NCR
# client already planned from the whole list, but only by accident: their
# `source_pools = []` resolves to common-only, which matches zero NCR rows, and
# `filtered_menu_data` falls back to the full list when the subset comes out
# empty. Naming NCR here makes that intentional rather than incidental, and it
# also means a client who *does* set `source_pools` keeps the whole list instead
# of dropping to one site's dishes.
#
# Chennai joined for the same reason once its four new clients were wired: 191
# of its 673 rows sit in eight per-site pools (tata communications · rntbci ·
# wells fargo · ltm · world bank · icon · accenture · toast tab) while three of
# those four clients have `source_pools = []`. The effects were concrete and
# silent — World Bank could not see the 21 rows tagged "World Bank", and TCL,
# which serves a veg biryani in its first rice slot every day, could reach 4 of
# Chennai's 14 veg biryanis because the other 10 are tagged to sites. Same
# argument as Bangalore: these are dishes the same operation cooks in the same
# city, and ICON's own `source_pools` already names all eight tokens.
#
# Hyderabad is the strongest case of the four, because its pool tags are not
# merely lopsided — they name the wrong city. `hyderabad.xlsx` was seeded from
# Bangalore's list (a 191-dish standalone city would starve under the cooldown),
# so 5,300 of its 6,260 rows carry a BANGALORE client's token: healthineers,
# citrix, booking.com, cloudera, moengage. Those are sites in another city and
# no Hyderabad client will ever name one, so without this line every Hyderabad
# client would resolve to `common` alone — 960 rows of 6,260, and none of the
# Telugu or Hyderabadi cooking the Quest import added, all 140 rows of which are
# tagged `quest`. The tokens are an artefact of where the list came from; the
# dishes are simply the city's list.
#
# Pune is the last to join, and the client's own words are the reason: the full
# Pune list is the common menu for every Pune site, as NCR's is. The corrected
# workbook made that a live problem rather than a tidiness one — it tripled the
# list to 1,315 rows and tagged only 512 of them `common`, so a Pune client was
# still planning from the old 512 while 656 new VEG dishes sat unreachable. The
# other 147 untagged rows are non-veg, and PhonePe (3 non-veg mains a day) and
# ChrysCapital Advisors (1) could not produce a menu at all without them: the
# solve came back INFEASIBLE on `nonveg_main (0 distinct items)`.
#
# Widening the pool cannot put meat on a vegetarian counter. Amadeus Pune and
# Corning Chakan declare no `nonveg_main` slot, so there is no cell for a
# non-veg dish to land in, and `PoolBuilder._nonveg_mask` keeps non-veg out of
# every veg slot regardless of pool. The vegetarian line is held by the slot and
# the mask, not by a missing pool token — which is the right place for it, since
# a pool token is a menu decision and this is a dietary one.
#
# Deliberately a city-level switch, not a per-client edit: it is reversible in
# one line and leaves every client row untouched. Remove a city from this set to
# restore per-client pools.
FULL_POOL_CITIES: Set[str] = {'bangalore', 'chennai', 'hyderabad', 'ncr', 'pune'}

# Items that must never appear in a flavored-rice slot — plain/steamed rice
# variants belong in the CONST_SLOTS 'white_rice' slot instead.
RICE_EXCLUDE_ITEMS: Set[str] = {
    'steamed_rice', 'steamed rice',
    'white_rice', 'white rice',
    'steam rice',
    'plain_rice', 'plain rice',
    # Plain rice filed under other sub-categories of the Bangalore (and
    # Hyderabad) list: "Flavoured Rice is every rice except white rice; the
    # other rice is steamed rice" (owner, Nov 2026).
    'boiled_rice', 'white_boiled_rice', 'plain_basmati_rice', 'jasmine_rice',
}

DISPLAY_SLOT_NAME: Dict[str, str] = {
    'rice': 'Flavoured Rice',
    'bread': 'Indian Bread',
    'healthy_rice': 'Healthy Rice',
    'white_rice': 'White Rice',
    'welcome_drink': 'Welcome Drink',
    'soup': 'Soup',
    'nonveg_soup': 'Non Veg Soup',
    'infused_water': 'Infused Water / Detox Drink',
    'salad': 'Salad',
    'veg_gravy': 'Veg Gravy',
    'veg_dry': 'Veg Dry',
    'nonveg_main': 'Nonveg Main',
    'curd': 'Curd',
    'curd_side': 'Curd / Raita',
    'curd_rice': 'Curd Rice',
    'dal_rasam': 'Dal / Rasam',
    'sambar_rasam': 'Sambar / Rasam',
    'dal_sambar': 'Dal / Sambar',
    'papad': 'Papad',
    'pickle': 'Pickle',
    'chutney': 'Chutney',
    'dressing': 'Dressing',
    'speciality': 'Speciality',
    'beverage': 'Beverage',
    'breakfast_main': 'Breakfast Main',
    'side': 'Side',
    'breakfast_chutney': 'Chutney',
    'accompaniment': 'Accompaniments',
    'sandwich': 'Sandwich',
    'nonveg_sandwich': 'Non-veg Sandwich',
    'snack': 'Snack',
    'fruit': 'Fruit',
    'condiment': 'Condiment',
}
