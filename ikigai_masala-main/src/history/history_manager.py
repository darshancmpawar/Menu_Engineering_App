"""
History manager for menu planning.

Loads history from Supabase dataframes, filters by client, computes bans
and signatures, and persists completed weeks back to Supabase.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from typing import Dict, List, Optional, Set

import pandas as pd

from ..constants import DEFAULT_ITEM_COOLDOWN_DAYS
from ..preprocessor.column_mapper import _norm_str

logger = logging.getLogger(__name__)


def _missing_meal_column(exc: BaseException) -> bool:
    """Is *exc* Postgres saying `menu_history.meal` does not exist?

    Same shape as `client_config._is_missing_relation` and kept local rather
    than imported so the history layer does not depend on the client layer for
    a five-line predicate.

    The message must name `meal`: the same codes come back for a missing
    `region`, and the meal-free fallback deletes every service's rows.
    """
    msg = str(exc).lower()
    return "meal" in msg and (
        getattr(exc, "code", None) in ("42703", "PGRST204", "PGRST205")
        or "does not exist" in msg or "could not find" in msg
        or "schema cache" in msg)


#: What to tell an operator whose database predates the two-services change.
MEAL_MIGRATION_HINT = (
    "the menu_history.meal column is missing — run scripts/setup_all.sql "
    "(it is idempotent) to add it before saving a dinner menu"
)


def _write_week_signature(supabase_client, client_name, week_start,
                          week_signature, meal):
    """Replace the week-signature row. Same degradation rule as the history
    write above: lunch falls back to the meal-free shape, dinner refuses."""
    row = {'week_start': week_start.isoformat(),
           'week_signature': week_signature,
           'client_name': client_name, 'meal': meal}

    def _delete(use_meal):
        q = (supabase_client.table('week_signatures').delete()
             .eq('client_name', client_name))
        if use_meal:
            q = q.eq('meal', meal)
        return q.eq('week_start', week_start.isoformat()).execute()

    try:
        _delete(True)
        supabase_client.table('week_signatures').insert(row).execute()
    except Exception as exc:
        if not _missing_meal_column(exc):
            raise
        if normalize_meal(meal) != DEFAULT_MEAL:
            # Its own table named: the menus are already written by now, and
            # MEAL_MIGRATION_HINT points at menu_history, which is fine.
            raise RuntimeError(
                f"Cannot save the {meal} week signature: the "
                "week_signatures.meal column is missing — run "
                "scripts/setup_all.sql (it is idempotent).") from exc
        _delete(False)
        supabase_client.table('week_signatures').insert(
            {k: v for k, v in row.items() if k != 'meal'}).execute()


def _missing_region_column(exc: BaseException) -> bool:
    """Is *exc* the database saying `menu_history.region` does not exist?"""
    msg = str(exc).lower()
    return "region" in msg and (
        "does not exist" in msg or "could not find" in msg
        or "schema cache" in msg)


def _region_of(regions, d) -> Dict[str, str]:
    """``{'region': name}`` when *d* was a regional day, else nothing, so a
    week without one never writes the column at all."""
    name = str((regions or {}).get(d.isoformat()) or '').strip()
    return {'region': name} if name else {}


def _write_history(supabase_client, day_rows, client_name, date_isos, meal,
                   table='menu_history'):
    """`_write_day_rows`, then again without `region` on a database that has
    not added that column yet: a regional day's label is never worth losing
    the menu over (owner, 18 Nov)."""
    try:
        _write_day_rows(supabase_client, day_rows, client_name, date_isos, meal, table)
    except Exception as exc:
        if not (any('region' in r for r in day_rows) and _missing_region_column(exc)):
            raise
        logger.warning("menu_history.region is missing (run scripts/setup_all.sql); "
                       "saved %s without its regional days", client_name)
        _write_day_rows(supabase_client,
                        [{k: v for k, v in r.items() if k != 'region'} for r in day_rows],
                        client_name, date_isos, meal, table)


def _write_day_rows(supabase_client, day_rows, client_name, date_isos, meal,
                    table='menu_history'):
    """Replace this (client, dates, meal) slice of history.

    Degrades on a database that has not run the `meal` migration, but ONLY for
    lunch: without the column there is one row per (client, date), which is
    exactly what a single-service client always had, so dropping `meal` from
    the write reproduces the old behaviour precisely. For DINNER it refuses —
    a meal-free write would delete that date's LUNCH row and leave the day
    holding one menu where there should be two, silently. A loud failure with
    the migration named is the only safe answer there.
    """
    def _delete(use_meal):
        q = (supabase_client.table(table).delete()
             .eq('client_name', client_name))
        if use_meal:
            q = q.eq('meal', meal)
        return q.in_('service_date', date_isos).execute()

    try:
        if date_isos:
            _delete(True)
        if day_rows:
            supabase_client.table(table).insert(day_rows).execute()
    except Exception as exc:
        if not _missing_meal_column(exc):
            raise
        if normalize_meal(meal) != DEFAULT_MEAL:
            raise RuntimeError(
                f"Cannot save the {meal} menu: {MEAL_MIGRATION_HINT}.") from exc
        if date_isos:
            _delete(False)
        if day_rows:
            supabase_client.table(table).insert(
                [{k: v for k, v in r.items() if k != 'meal'} for r in day_rows]
            ).execute()


#: The services a client can run in one day. ``lunch`` is the default
#: everywhere, so a single-service client is byte-for-byte unchanged by the
#: arrival of dinner: the column defaults to it, every save that does not name
#: a meal writes it, and every read that does not name one finds it.
BREAKFAST = 'breakfast'
LUNCH = 'lunch'
SNACKS = 'snacks'
DINNER = 'dinner'
DEFAULT_MEAL = LUNCH

#: The services a site can run, in the order they are EATEN — which is not the
#: order they are usually listed in. Snacks sit between lunch and dinner
#: because that is when a canteen serves them (late afternoon), and this tuple
#: is not just a label list: it is the order the planner solves in, and each
#: service is handed every EARLIER service's dishes to avoid. Put dinner before
#: snacks here and the evening snack would be told to avoid nothing while
#: dinner avoided it, which is backwards.
MEALS = (BREAKFAST, LUNCH, SNACKS, DINNER)

#: What a client serves unless its config says otherwise. Every existing client
#: gets this, so a site that has never been configured plans both services.
DEFAULT_MEALS = (LUNCH, DINNER)


def normalize_meals(value) -> list:
    """A client's `meals` config -> an ordered, de-duplicated, valid list.

    Ordered by `MEALS` rather than by what the caller passed, so the solve
    order and the render order cannot depend on the order someone happened to
    tick boxes in. Anything unrecognised is dropped, and an empty result falls
    back to `DEFAULT_MEALS` — a client that serves NO meal cannot be planned
    at all, and silently returning nothing would read as a solver failure.
    """
    if value is None:
        return list(DEFAULT_MEALS)
    if isinstance(value, str):
        value = [value]
    try:
        given = {str(v).strip().lower() for v in value}
    except TypeError:
        return list(DEFAULT_MEALS)
    got = [m for m in MEALS if m in given]
    return got or list(DEFAULT_MEALS)


def normalize_meal(value) -> str:
    """Coerce a meal input to one of :data:`MEALS`, defaulting to lunch.

    Unknown input falls back rather than raising: a meal is a label on a menu,
    and refusing to save a generated plan over a bad label would lose the plan
    (the same argument `/save` makes about an unrecognised dish name).
    """
    v = str(value or '').strip().lower()
    return v if v in MEALS else DEFAULT_MEAL


class HistoryManager:
    """Encapsulates menu history for cooldown and signature operations."""

    def __init__(self):
        self._long: Optional[pd.DataFrame] = None
        self._weeks: Optional[pd.DataFrame] = None

    # ----- Loading -----

    def load_from_dataframes(
        self,
        long_df: Optional[pd.DataFrame] = None,
        weeks_df: Optional[pd.DataFrame] = None,
    ) -> 'HistoryManager':
        """Load history from existing DataFrames. Returns self for chaining."""
        self._long = self._ensure_long(long_df)
        self._weeks = self._ensure_weeks(weeks_df)
        return self

    # ----- Schema validation -----

    @staticmethod
    def _ensure_long(df: Optional[pd.DataFrame]) -> Optional[pd.DataFrame]:
        if df is None or len(df) == 0:
            return None
        h = df.copy()
        if 'service_date' not in h.columns or 'item_base' not in h.columns:
            return None
        h['service_date'] = pd.to_datetime(h['service_date'], errors='coerce').dt.date
        h['item_base'] = h['item_base'].map(_norm_str)
        if 'slot' in h.columns:
            h['slot'] = h['slot'].map(_norm_str)
        if 'client_name' in h.columns:
            h['client_name'] = h['client_name'].map(_norm_str)
        h = h[h['service_date'].notna() & (h['item_base'] != '')]
        return h

    @staticmethod
    def _ensure_weeks(df: Optional[pd.DataFrame]) -> Optional[pd.DataFrame]:
        if df is None or len(df) == 0:
            return None
        h = df.copy()
        if 'week_start' not in h.columns or 'week_signature' not in h.columns:
            return None
        h['week_start'] = pd.to_datetime(h['week_start'], errors='coerce').dt.date
        h['week_signature'] = h['week_signature'].astype(str)
        if 'client_name' in h.columns:
            h['client_name'] = h['client_name'].map(_norm_str)
        h = h[h['week_start'].notna()]
        return h

    # ----- Filtering -----

    def filter_by_client(self, client_name: str) -> 'HistoryManager':
        """Return a new HistoryManager filtered to a single client."""
        c = _norm_str(client_name) if client_name else ''
        hm = HistoryManager()
        hm._long = self._long
        hm._weeks = self._weeks
        if not c:
            return hm
        if hm._long is not None and 'client_name' in hm._long.columns:
            hm._long = hm._long[hm._long['client_name'] == c]
        if hm._weeks is not None and 'client_name' in hm._weeks.columns:
            hm._weeks = hm._weeks[hm._weeks['client_name'] == c]
        return hm

    def without_replaced(self, dates, meal=None) -> 'HistoryManager':
        """A copy without the rows a plan replaces: its own service (*meal*;
        every service when None) on its own *dates*. Those are not history."""
        hm = HistoryManager()
        hm._long = self._long
        hm._weeks = self._weeks
        if hm._long is not None:
            replaced = hm._long['service_date'].isin(set(dates))
            if meal is not None and 'meal' in hm._long.columns:
                replaced &= hm._long['meal'] == normalize_meal(meal)
            hm._long = hm._long[~replaced]
        return hm

    # ----- Ban computation -----

    def banned_items_by_date(
        self,
        dates: List[dt.date],
        cooldown_days: int = DEFAULT_ITEM_COOLDOWN_DAYS,
        const_slots: List[str] = (),
        repeatable_items: Set[str] = frozenset(),
        meal: Optional[str] = None,
    ) -> Dict[dt.date, Set[str]]:
        """Return banned items per date: anything saved within
        ``cooldown_days`` BEFORE OR AFTER it, at any service.

        Two-way (owner, 17 Nov): weeks and services are not always planned in
        date order (Rippling saved dinner before lunch, and next week before
        this one), and a backward-only window let a lunch reprint a dinner dish
        saved for two days later. Rows this plan replaces are not history: its
        own service (*meal*; every service when None) on its own *dates*.
        """
        h = self.without_replaced(dates, meal)._long
        if h is None:
            return {d: set() for d in dates}
        const_set = set(const_slots)
        out: Dict[dt.date, Set[str]] = {}
        span = dt.timedelta(days=cooldown_days)
        for d in dates:
            m = (h['service_date'] >= d - span) & (h['service_date'] <= d + span)
            if 'slot' in h.columns:
                m &= ~h['slot'].isin(const_set)
            banned = set(h.loc[m, 'item_base'].tolist()) - set(repeatable_items)
            out[d] = banned
        return out

    def selector_banned_by_date(
        self,
        dates: List[dt.date],
        matching_items: Set[str],
        window_days: int,
    ) -> Dict[dt.date, Set[str]]:
        """Ban a whole selector on dates within ``window_days`` of its last use.

        *matching_items* are the (lower-cased) item names that satisfy the
        selector. For each planned date, if ANY of them was served in history
        inside ``[date - window_days, date)``, every one of them is banned on
        that date — the selector-level analogue of ``banned_items_by_date``.
        Cross-week cadences ("fish once per 15 days") are enforced this way.
        """
        h = self._long
        if h is None or not matching_items or not window_days:
            return {d: set() for d in dates}
        matching = {str(m).strip().lower() for m in matching_items}
        # item_base is already _norm_str'd (lower-cased) in _ensure_long.
        served = h[h['item_base'].isin(matching)]
        out: Dict[dt.date, Set[str]] = {}
        for d in dates:
            start = d - dt.timedelta(days=window_days)
            recent = (served['service_date'] >= start) & (served['service_date'] < d)
            out[d] = set(matching) if bool(recent.any()) else set()
        return out

    def days_since_last_served(
        self,
        as_of: dt.date,
        const_slots: List[str] = (),
        repeatable_items: Set[str] = frozenset(),
    ) -> Dict[str, int]:
        """Days since each dish was last served before ``as_of``.

        Returns ``{item_base: days_since}`` where ``days_since`` counts back
        from ``as_of`` to the dish's most recent service date strictly before
        it. This feeds the solver's soft **freshness** objective: an item
        served long ago (large value) is preferred over one served recently,
        so a plan does not reprint day-1's dishes the moment their hard
        cooldown expires ("day 1 on day 21"). A dish absent from the map was
        not served in the queried history window and the objective treats it
        as maximally fresh.

        ``const_slots`` and ``repeatable_items`` are excluded: a staple that
        recurs by design (steamed rice, the daily kebab) must not be pushed
        away by freshness.
        """
        h = self._long
        if h is None or len(h) == 0:
            return {}
        m = h['service_date'] < as_of
        if 'slot' in h.columns and const_slots:
            m = m & ~h['slot'].isin(set(const_slots))
        sub = h.loc[m, ['service_date', 'item_base']]
        if sub.empty:
            return {}
        repeat = set(repeatable_items)
        out: Dict[str, int] = {}
        last = sub.groupby('item_base')['service_date'].max()
        for item_base, last_date in last.items():
            if not item_base or item_base in repeat:
                continue
            out[str(item_base)] = max(0, (as_of - last_date).days)
        return out

    def served_by_date(self, before: dt.date) -> Dict[dt.date, Set[str]]:
        """``{date: {item_base}}`` for every saved date before *before*: the
        ORDER past menus came in, where ``days_since_last_served`` keeps only
        each dish's latest date."""
        h = self._long
        if h is None or len(h) == 0:
            return {}
        sub = h.loc[h['service_date'] < before, ['service_date', 'item_base']]
        out: Dict[dt.date, Set[str]] = {}
        for d, item in zip(sub['service_date'], sub['item_base']):
            if item:
                out.setdefault(d, set()).add(str(item))
        return out

    def recent_week_signatures(
        self,
        week_start: dt.date,
        cooldown_days: int = 30,
    ) -> Set[str]:
        """Return week signatures within the cooldown window."""
        h = self._weeks
        if h is None:
            return set()
        start = week_start - dt.timedelta(days=cooldown_days)
        mask = (h['week_start'] >= start) & (h['week_start'] < week_start)
        return set(h.loc[mask, 'week_signature'].tolist())

    def ricebread_ban_by_date(
        self,
        dates: List[dt.date],
        ricebread_items: Set[str],
        gap_days: int = 10,
    ) -> Dict[dt.date, bool]:
        """Return per-date flag if rice-bread was used too recently."""
        h = self._long
        if h is None or gap_days <= 0 or not ricebread_items:
            return {d: False for d in dates}
        out: Dict[dt.date, bool] = {}
        for d in dates:
            start = d - dt.timedelta(days=gap_days)
            m = (h['service_date'] >= start) & (h['service_date'] < d)
            if 'slot' in h.columns:
                # Saved as `bread__1`, `bread__2` on a counter with two breads.
                m &= h['slot'].astype(str).str.split('__').str[0] == 'bread'
            m &= h['item_base'].isin(ricebread_items)
            out[d] = bool(m.any())
        return out

    # ----- Save -----

    def save(
        self,
        week_plan: Dict,
        dates: List[dt.date],
        client_name: str,
        week_start: dt.date,
        week_signature: str,
        supabase_client,
        strip_color_fn=None,
        meal: str = DEFAULT_MEAL,
        regions: Optional[Dict[str, str]] = None,
    ):
        """Persist a completed week plan to Supabase with **overwrite**
        semantics.

        Storage: one row per (client, service_date, meal) in ``menu_history``,
        with the day's whole menu in a ``menu`` JSONB column
        (``{slot: item_base}``) — not one row per dish. Re-saving a plan
        for the same (client, dates, meal) replaces those day rows (DELETE then
        INSERT, since that triple is the primary key).
        The ``week_signatures`` row is overwritten the same way, keyed by
        ``(client_name, week_start, meal)``.

        ``meal`` defaults to ``'lunch'``, so a single-service client saves
        exactly what it always did. It is part of BOTH delete keys because it
        is part of the identity of what is being replaced: without it the
        dinner save deletes the lunch rows for the same dates and the day comes
        back holding one menu instead of two, silently and with no error.
        """
        if supabase_client is None:
            raise ValueError("supabase_client is required to save history.")
        meal = normalize_meal(meal)

        # One JSONB row per date. Empty days are skipped so "partially
        # saved" ranges stay distinguishable from fully-saved ones.
        day_rows = []
        for d in dates:
            day_map = week_plan.get(d, {})
            menu = {}
            for slot_id, item_val in day_map.items():
                item_base = strip_color_fn(item_val) if strip_color_fn else item_val
                item_base = _norm_str(item_base)
                if item_base:
                    menu[slot_id] = item_base
            if menu:
                day_rows.append({
                    'client_name': client_name,
                    'service_date': d.isoformat(),
                    'meal': meal,
                    'menu': menu,
                    **_region_of(regions, d),
                })

        date_isos = [d.isoformat() for d in dates]
        _write_history(supabase_client, day_rows, client_name, date_isos, meal)
        _write_week_signature(supabase_client, client_name, week_start,
                              week_signature, meal)

    def save_counters(
        self,
        counter_plans,
        dates: List[dt.date],
        client_name: str,
        week_start: dt.date,
        week_signature: str,
        supabase_client,
        strip_color_fn=None,
        meal: str = DEFAULT_MEAL,
        regions: Optional[Dict[str, str]] = None,
    ):
        """Persist a multi-cuisine week: one ``menu_history`` row per
        (day, meal) with a **nested** menu ``{counter_name: {slot: item_base}}``.

        ``counter_plans`` is a list of ``(counter_name, week_plan)`` where each
        ``week_plan`` is ``{date: {slot: item}}``. Overwrite semantics, the
        meal key and the single week-signature row all match :meth:`save`.
        """
        if supabase_client is None:
            raise ValueError("supabase_client is required to save history.")
        meal = normalize_meal(meal)

        day_rows = []
        for d in dates:
            day_menu = {}
            for cname, wp in counter_plans:
                menu = {}
                for slot_id, item_val in (wp.get(d, {}) or {}).items():
                    item_base = strip_color_fn(item_val) if strip_color_fn else item_val
                    item_base = _norm_str(item_base)
                    if item_base:
                        menu[slot_id] = item_base
                if menu:
                    day_menu[cname] = menu
            if day_menu:
                day_rows.append({
                    'client_name': client_name,
                    'meal': meal,
                    'service_date': d.isoformat(),
                    'menu': day_menu,
                    **_region_of(regions, d),
                })

        date_isos = [d.isoformat() for d in dates]
        _write_history(supabase_client, day_rows, client_name, date_isos, meal)
        _write_week_signature(supabase_client, client_name, week_start,
                              week_signature, meal)

    # ----- Load saved plan -----

    @staticmethod
    def load_saved_plan(
        supabase_client,
        client_name: str,
        dates: List[dt.date],
        meal: str = DEFAULT_MEAL,
    ) -> Dict[dt.date, Dict[str, str]]:
        """Return the saved menu for *client_name* across *dates*.

        Result shape: ``{date: {slot_id: item_base}}``, read straight from
        the ``menu`` JSONB column (one row per (day, meal), PK on
        ``(client_name, service_date, meal)``). The meal filter is not
        optional in effect: the result is keyed by DATE, so reading both
        services would silently return whichever row came back last. Only
        dates with a non-empty menu
        are present, so callers distinguish "fully saved" (all requested
        dates present) from "partial" / "not saved".

        ``item_base`` is the de-colorised name we persisted; the caller
        re-attaches a color suffix for display (``_enrich_history_plan``).
        """
        if supabase_client is None:
            raise ValueError("supabase_client is required to load history.")
        if not dates:
            return {}

        date_isos = [d.isoformat() for d in dates]
        resp = (
            supabase_client.table('menu_history')
            .select('service_date, meal, menu')
            .eq('client_name', client_name)
            .in_('service_date', date_isos)
            .execute()
        )
        rows = resp.data or []

        # The meal is matched HERE rather than with a `.eq('meal', …)` on the
        # query, for two reasons. A database that has not run the migration has
        # no such column, and a server-side filter on it is an error rather than
        # an empty result — this way an un-migrated deployment keeps working and
        # simply sees every row as lunch. And a row written before the column
        # existed carries no meal at all, which is lunch by definition, not a
        # row to hide. The cost is at most two meals' rows for the same dates.
        want = normalize_meal(meal)

        out: Dict[dt.date, Dict[str, str]] = {}
        for r in rows:
            iso = r.get('service_date')
            menu = r.get('menu')
            if not iso or not isinstance(menu, dict) or not menu:
                continue
            if normalize_meal(r.get('meal')) != want:
                continue
            try:
                d = dt.date.fromisoformat(iso)
            except (TypeError, ValueError):
                continue
            out[d] = {slot: (item or '') for slot, item in menu.items()}
        return out

    @staticmethod
    def load_saved_regions(supabase_client, client_name: str,
                           dates: List[dt.date], meal: str = DEFAULT_MEAL) -> Dict[str, str]:
        """``{iso: region}`` for the saved days of *meal* that were regional days.

        A label, read apart from the menu so a database without the column
        (or any trouble reading it) costs the label and never the saved menu.
        """
        if supabase_client is None or not dates:
            return {}
        try:
            resp = (supabase_client.table('menu_history')
                    .select('service_date, meal, region')
                    .eq('client_name', client_name)
                    .in_('service_date', [d.isoformat() for d in dates])
                    .execute())
        except Exception:  # noqa: BLE001 — see the docstring
            logger.warning("could not read regional days for %s", client_name, exc_info=True)
            return {}
        want = normalize_meal(meal)
        return {r['service_date']: str(r['region']) for r in (resp.data or [])
                if r.get('region') and r.get('service_date')
                and normalize_meal(r.get('meal')) == want}

    # ----- Explode JSONB day rows into the long (per-item) form -----

    @staticmethod
    def explode_history_rows(rows: Optional[List[Dict]]) -> Optional[pd.DataFrame]:
        """Turn ``menu_history`` day rows (``{client_name, service_date,
        menu:{slot:item}}``) into the long ``(client_name, service_date,
        slot, item_base)`` DataFrame the cooldown readers expect.

        Returns None for empty input so ``load_from_dataframes`` treats it
        as "no history".
        """
        long_rows: List[Dict] = []
        for r in rows or []:
            menu = r.get('menu')
            if not isinstance(menu, dict):
                continue
            cn = r.get('client_name')
            sd = r.get('service_date')
            # Kept so the cooldown can tell the rows a re-plan replaces (its
            # own service) from another service's dishes on the same dates.
            meal = normalize_meal(r.get('meal'))
            for key, val in menu.items():
                if isinstance(val, dict):
                    # nested (multi-cuisine): key=counter, val={slot: item}
                    for slot, item in val.items():
                        long_rows.append({
                            'client_name': cn, 'service_date': sd,
                            'slot': slot, 'item_base': item, 'meal': meal,
                        })
                else:
                    # flat (single-cuisine): key=slot, val=item
                    long_rows.append({
                        'client_name': cn, 'service_date': sd,
                        'slot': key, 'item_base': val, 'meal': meal,
                    })
        return pd.DataFrame(long_rows) if long_rows else None

    # ----- Signature computation -----

    @staticmethod
    def compute_week_signature(
        week_plan: Dict,
        dates: List[dt.date],
        const_slots: List[str] = (),
        strip_color_fn=None,
    ) -> str:
        """Compute a deterministic signature string for a week plan."""
        const_set = set(const_slots)

        # Infer slot order from the first non-empty day
        slot_order: List[str] = []
        for d in dates:
            day_map = week_plan.get(d, {})
            if day_map:
                slot_order = [k for k in day_map.keys() if k not in const_set]
                break

        parts: List[str] = []
        for d in dates:
            parts.append(d.isoformat())
            day_map = week_plan.get(d, {})
            for slot_id in slot_order:
                val = day_map.get(slot_id, '')
                if strip_color_fn:
                    val = strip_color_fn(val)
                parts.append(f'{slot_id}={_norm_str(val)}')
        return '|'.join(parts)

    # ----- Signature parsing -----

    @staticmethod
    def parse_signature_to_expected_map(sig: str) -> Dict:
        """Parse a week signature into {(date_iso, slot): item_base} map."""
        parts = sig.split('|')
        out: Dict = {}
        i = 0
        while i < len(parts):
            token = parts[i]
            if re.match(r'^\d{4}-\d{2}-\d{2}$', token):
                date_iso = token
                i += 1
                while i < len(parts) and not re.match(r'^\d{4}-\d{2}-\d{2}$', parts[i]):
                    kv = parts[i]
                    if '=' in kv:
                        slot, val = kv.split('=', 1)
                        out[(date_iso, _norm_str(slot))] = _norm_str(val)
                    i += 1
            else:
                i += 1
        return out
