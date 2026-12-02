"""Tests for HistoryManager."""

import datetime as dt
import pandas as pd
import pytest
from src.history.history_manager import HistoryManager


def _make_long_df():
    """Create synthetic long history."""
    return pd.DataFrame([
        {'service_date': '2026-03-01', 'slot': 'rice', 'item_base': 'jeera rice', 'client_name': 'Rippling'},
        {'service_date': '2026-03-02', 'slot': 'rice', 'item_base': 'lemon rice', 'client_name': 'Rippling'},
        {'service_date': '2026-03-03', 'slot': 'bread', 'item_base': 'rice roti', 'client_name': 'Rippling'},
        {'service_date': '2026-03-10', 'slot': 'rice', 'item_base': 'pulao', 'client_name': 'Stripe'},
        {'service_date': '2026-03-15', 'slot': 'white_rice', 'item_base': 'steamed rice', 'client_name': 'Rippling'},
    ])


def _make_weeks_df():
    return pd.DataFrame([
        {'week_start': '2026-03-02', 'week_signature': 'sig1', 'client_name': 'Rippling'},
        {'week_start': '2026-02-15', 'week_signature': 'sig2', 'client_name': 'Rippling'},
    ])


class TestHistoryManager:
    def test_load_from_dataframes(self):
        hm = HistoryManager().load_from_dataframes(_make_long_df(), _make_weeks_df())
        assert hm._long is not None
        assert hm._weeks is not None

    def test_empty_history(self):
        hm = HistoryManager()
        dates = [dt.date(2026, 3, 20)]
        bans = hm.banned_items_by_date(dates)
        assert bans[dates[0]] == set()

    def test_banned_items(self):
        hm = HistoryManager().load_from_dataframes(_make_long_df())
        dates = [dt.date(2026, 3, 20)]
        bans = hm.banned_items_by_date(dates, cooldown_days=20)
        # Items from March 1-19 within 20 day window of March 20
        assert 'jeera rice' in bans[dates[0]]
        assert 'lemon rice' in bans[dates[0]]

    def test_banned_items_excludes_const_slots(self):
        hm = HistoryManager().load_from_dataframes(_make_long_df())
        dates = [dt.date(2026, 3, 20)]
        bans = hm.banned_items_by_date(dates, cooldown_days=20, const_slots=['white_rice'])
        assert 'steamed rice' not in bans[dates[0]]

    def test_banned_items_excludes_repeatable(self):
        hm = HistoryManager().load_from_dataframes(_make_long_df())
        dates = [dt.date(2026, 3, 20)]
        bans = hm.banned_items_by_date(
            dates, cooldown_days=20, repeatable_items={'jeera rice'}
        )
        assert 'jeera rice' not in bans[dates[0]]

    def test_filter_by_client(self):
        hm = HistoryManager().load_from_dataframes(_make_long_df(), _make_weeks_df())
        filtered = hm.filter_by_client('Rippling')
        dates = [dt.date(2026, 3, 20)]
        bans = filtered.banned_items_by_date(dates, cooldown_days=20)
        assert 'pulao' not in bans[dates[0]]  # Stripe item

    def test_recent_week_signatures(self):
        hm = HistoryManager().load_from_dataframes(weeks_df=_make_weeks_df())
        sigs = hm.recent_week_signatures(dt.date(2026, 3, 16), cooldown_days=30)
        assert 'sig1' in sigs
        assert 'sig2' in sigs

    def test_ricebread_ban(self):
        hm = HistoryManager().load_from_dataframes(_make_long_df())
        dates = [dt.date(2026, 3, 10)]
        result = hm.ricebread_ban_by_date(dates, ricebread_items={'rice roti'}, gap_days=10)
        assert result[dates[0]] is True

    def test_ricebread_no_ban(self):
        hm = HistoryManager().load_from_dataframes(_make_long_df())
        dates = [dt.date(2026, 3, 20)]
        result = hm.ricebread_ban_by_date(dates, ricebread_items={'rice roti'}, gap_days=10)
        assert result[dates[0]] is False

    def test_ricebread_ban_reads_a_numbered_bread_slot(self):
        """A counter with two breads saves `bread__1`, `bread__2`."""
        df = _make_long_df()
        df.loc[df['slot'] == 'bread', 'slot'] = 'bread__1'
        hm = HistoryManager().load_from_dataframes(df)
        dates = [dt.date(2026, 3, 10)]
        assert hm.ricebread_ban_by_date(dates, {'rice roti'}, gap_days=10)[dates[0]] is True

    def test_a_replan_s_own_saved_rows_ban_nothing(self):
        """Re-planning 2-3 Mar: the saved 2 Mar lemon rice is being replaced,
        so it must not ban lemon rice on 3 Mar."""
        hm = HistoryManager().load_from_dataframes(_make_long_df())
        dates = [dt.date(2026, 3, 2), dt.date(2026, 3, 3)]
        past = hm.without_replaced(dates)
        assert past.selector_banned_by_date(dates, {'lemon rice'}, 5)[dates[1]] == set()
        assert hm.selector_banned_by_date(dates, {'lemon rice'}, 5)[dates[1]] == {'lemon rice'}

    def test_a_missing_region_column_is_not_a_missing_meal_column(self):
        """Read as `meal`, the lunch fallback deleted that date's dinner."""
        from src.history.history_manager import _missing_meal_column

        class PostgrestError(Exception):
            code = 'PGRST204'
        assert not _missing_meal_column(PostgrestError(
            "Could not find the 'region' column of 'menu_history' in the schema cache"))
        assert _missing_meal_column(PostgrestError(
            "Could not find the 'meal' column of 'menu_history' in the schema cache"))

    def test_compute_week_signature(self):
        plan = {
            dt.date(2026, 3, 16): {'rice': 'jeera rice', 'bread': 'naan'},
            dt.date(2026, 3, 17): {'rice': 'lemon rice', 'bread': 'roti'},
        }
        dates = [dt.date(2026, 3, 16), dt.date(2026, 3, 17)]
        sig = HistoryManager.compute_week_signature(plan, dates)
        assert '2026-03-16' in sig
        assert 'rice=jeera rice' in sig

    def test_parse_signature(self):
        sig = '2026-03-16|rice=jeera rice|bread=naan|2026-03-17|rice=lemon rice'
        result = HistoryManager.parse_signature_to_expected_map(sig)
        assert result[('2026-03-16', 'rice')] == 'jeera rice'
        assert result[('2026-03-17', 'rice')] == 'lemon rice'

    def test_save_writes_to_supabase(self):
        """save() writes one JSONB row per day (menu={slot:item}) + a week
        signature, deleting any previous rows for the same (client, dates)
        first so re-saving overwrites."""
        from tests.fake_supabase import FakeSupabase
        fake = FakeSupabase(seed={'menu_history': [], 'week_signatures': []})
        plan = {
            dt.date(2026, 3, 16): {'rice': 'jeera rice', 'bread': 'naan'},
        }
        dates = [dt.date(2026, 3, 16)]

        hm = HistoryManager()
        hm.save(plan, dates, 'Rippling', dt.date(2026, 3, 16), 'test_sig',
                supabase_client=fake)

        rows = fake.rows('menu_history')
        assert len(rows) == 1  # one row per day, not per dish
        assert rows[0]['client_name'] == 'Rippling'
        assert rows[0]['menu'] == {'rice': 'jeera rice', 'bread': 'naan'}
        sigs = fake.rows('week_signatures')
        assert len(sigs) == 1
        assert sigs[0]['week_signature'] == 'test_sig'

    def test_save_skips_empty_days(self):
        """A day with no items produces no row (keeps 'partial coverage'
        distinguishable from 'fully saved')."""
        from tests.fake_supabase import FakeSupabase
        fake = FakeSupabase(seed={'menu_history': [], 'week_signatures': []})
        hm = HistoryManager()
        hm.save(
            {dt.date(2026, 3, 16): {'rice': 'jeera rice'},
             dt.date(2026, 3, 17): {}},
            [dt.date(2026, 3, 16), dt.date(2026, 3, 17)],
            'Rippling', dt.date(2026, 3, 16), 'sig', supabase_client=fake,
        )
        rows = fake.rows('menu_history')
        assert len(rows) == 1
        assert rows[0]['service_date'] == '2026-03-16'

    def test_save_overwrites_existing_rows_for_same_dates(self):
        """A second save for the same (client, date) replaces the day row."""
        from tests.fake_supabase import FakeSupabase
        fake = FakeSupabase(seed={'menu_history': [], 'week_signatures': []})
        dates = [dt.date(2026, 3, 16)]
        hm = HistoryManager()

        hm.save({dt.date(2026, 3, 16): {'rice': 'jeera rice'}},
                dates, 'Rippling', dt.date(2026, 3, 16),
                'sig_a', supabase_client=fake)
        rows = fake.rows('menu_history')
        assert len(rows) == 1 and rows[0]['menu'] == {'rice': 'jeera rice'}

        hm.save({dt.date(2026, 3, 16): {'rice': 'biryani'}},
                dates, 'Rippling', dt.date(2026, 3, 16),
                'sig_b', supabase_client=fake)
        rows = fake.rows('menu_history')
        assert len(rows) == 1 and rows[0]['menu'] == {'rice': 'biryani'}
        sigs = fake.rows('week_signatures')
        assert len(sigs) == 1 and sigs[0]['week_signature'] == 'sig_b'

    def test_save_only_overwrites_for_matching_client(self):
        """Re-saving for Rippling must not touch Stripe's day row for the
        same date — the delete filter is keyed on client_name."""
        from tests.fake_supabase import FakeSupabase
        fake = FakeSupabase(seed={
            'menu_history': [
                {'client_name': 'Stripe', 'service_date': '2026-03-16',
                 'menu': {'rice': 'stripe rice'}},
            ],
            'week_signatures': [],
        })

        hm = HistoryManager()
        hm.save({dt.date(2026, 3, 16): {'rice': 'jeera rice'}},
                [dt.date(2026, 3, 16)], 'Rippling', dt.date(2026, 3, 16),
                'sig_a', supabase_client=fake)
        clients = {r['client_name'] for r in fake.rows('menu_history')}
        assert clients == {'Stripe', 'Rippling'}

    def test_save_requires_supabase_client(self):
        hm = HistoryManager()
        with pytest.raises(ValueError):
            hm.save({}, [], 'Rippling', dt.date(2026, 3, 16), 'sig',
                    supabase_client=None)

    def test_save_counters_writes_nested_menu(self):
        from tests.fake_supabase import FakeSupabase
        fake = FakeSupabase(seed={'menu_history': [], 'week_signatures': []})
        hm = HistoryManager()
        d = dt.date(2026, 3, 16)
        hm.save_counters(
            [
                ('Main', {d: {'rice': 'jeera rice', 'dal': 'tadka'}}),
                ('Live', {d: {'starter': 'tikka'}}),
            ],
            [d], 'Rippling', d, 'sig', supabase_client=fake,
        )
        rows = fake.rows('menu_history')
        assert len(rows) == 1
        assert rows[0]['menu'] == {
            'Main': {'rice': 'jeera rice', 'dal': 'tadka'},
            'Live': {'starter': 'tikka'},
        }
        assert len(fake.rows('week_signatures')) == 1


class TestLoadSavedPlan:
    """Verify the readback path used by /api/v1/saved-plan (JSON day rows)."""

    def _seed(self, rows):
        from tests.fake_supabase import FakeSupabase
        return FakeSupabase(seed={'menu_history': rows})

    def test_returns_empty_when_no_rows(self):
        fake = self._seed([])
        out = HistoryManager.load_saved_plan(
            fake, 'Rippling', [dt.date(2026, 3, 16)],
        )
        assert out == {}

    def test_returns_saved_menu_grouped_by_date(self):
        fake = self._seed([
            {'client_name': 'Rippling', 'service_date': '2026-03-16',
             'menu': {'rice': 'jeera_rice', 'bread': 'naan'}},
            {'client_name': 'Rippling', 'service_date': '2026-03-17',
             'menu': {'rice': 'lemon_rice'}},
        ])
        out = HistoryManager.load_saved_plan(
            fake, 'Rippling',
            [dt.date(2026, 3, 16), dt.date(2026, 3, 17)],
        )
        assert out[dt.date(2026, 3, 16)] == {'rice': 'jeera_rice', 'bread': 'naan'}
        assert out[dt.date(2026, 3, 17)] == {'rice': 'lemon_rice'}

    def test_filters_other_clients(self):
        fake = self._seed([
            {'client_name': 'Stripe', 'service_date': '2026-03-16',
             'menu': {'rice': 'stripe_rice'}},
            {'client_name': 'Rippling', 'service_date': '2026-03-16',
             'menu': {'rice': 'rippling_rice'}},
        ])
        out = HistoryManager.load_saved_plan(
            fake, 'Rippling', [dt.date(2026, 3, 16)],
        )
        assert out[dt.date(2026, 3, 16)] == {'rice': 'rippling_rice'}

    def test_only_returns_dates_with_rows(self):
        """Caller distinguishes 'fully saved' from 'partial' by checking
        len(out) vs len(requested_dates)."""
        fake = self._seed([
            {'client_name': 'Rippling', 'service_date': '2026-03-16',
             'menu': {'rice': 'jeera_rice'}},
        ])
        out = HistoryManager.load_saved_plan(
            fake, 'Rippling',
            [dt.date(2026, 3, 16), dt.date(2026, 3, 17)],
        )
        assert list(out.keys()) == [dt.date(2026, 3, 16)]

    def test_skips_empty_menu_rows(self):
        fake = self._seed([
            {'client_name': 'Rippling', 'service_date': '2026-03-16', 'menu': {}},
        ])
        out = HistoryManager.load_saved_plan(
            fake, 'Rippling', [dt.date(2026, 3, 16)],
        )
        assert out == {}

    def test_empty_dates_is_noop(self):
        fake = self._seed([
            {'client_name': 'Rippling', 'service_date': '2026-03-16',
             'menu': {'rice': 'jeera_rice'}},
        ])
        assert HistoryManager.load_saved_plan(fake, 'Rippling', []) == {}

    def test_requires_supabase_client(self):
        with pytest.raises(ValueError):
            HistoryManager.load_saved_plan(None, 'Rippling', [dt.date(2026, 3, 16)])


class TestExplodeHistoryRows:
    """The JSONB day rows → long per-item DataFrame conversion the cooldown
    readers consume."""

    def test_explode_flattens_menu(self):
        rows = [
            {'client_name': 'Rippling', 'service_date': '2026-03-16',
             'menu': {'rice': 'jeera rice', 'bread': 'naan'}},
            {'client_name': 'Rippling', 'service_date': '2026-03-17',
             'menu': {'rice': 'lemon rice'}},
        ]
        df = HistoryManager.explode_history_rows(rows)
        assert set(df.columns) >= {'client_name', 'service_date', 'slot', 'item_base'}
        assert len(df) == 3
        assert set(df['item_base']) == {'jeera rice', 'naan', 'lemon rice'}

    def test_explode_nested_menu_flattens_all_counters(self):
        rows = [
            {'client_name': 'Rippling', 'service_date': '2026-03-16',
             'menu': {'Main': {'rice': 'jeera rice'}, 'Live': {'starter': 'tikka'}}},
        ]
        df = HistoryManager.explode_history_rows(rows)
        assert len(df) == 2
        assert set(df['item_base']) == {'jeera rice', 'tikka'}

    def test_explode_empty_is_none(self):
        assert HistoryManager.explode_history_rows([]) is None
        assert HistoryManager.explode_history_rows(None) is None

    def test_explode_round_trips_into_cooldowns(self):
        rows = [
            {'client_name': 'Rippling', 'service_date': '2026-03-01',
             'menu': {'rice': 'jeera rice'}},
        ]
        df = HistoryManager.explode_history_rows(rows)
        hm = HistoryManager().load_from_dataframes(df)
        bans = hm.banned_items_by_date([dt.date(2026, 3, 10)], cooldown_days=20)
        assert 'jeera rice' in bans[dt.date(2026, 3, 10)]


class TestTheMealDimension:
    """Two services a day, keyed so the second does not erase the first.

    `menu_history` was keyed (client, date). A site serving lunch AND dinner
    has two menus for one date, so without `meal` in the key the dinner save
    deletes the lunch rows for those dates — no error, no warning, and the
    cooldown then reads half the history. Every assertion here is about that
    one failure mode, plus the migration path for rows written before the
    column existed.
    """

    def _fake(self, rows=None):
        from tests.fake_supabase import FakeSupabase
        return FakeSupabase(seed={'menu_history': rows or [],
                                  'week_signatures': []})

    def _save(self, fake, meal, item, dates=None):
        dates = dates or [dt.date(2026, 3, 16)]
        HistoryManager().save(
            week_plan={d: {'rice': item} for d in dates},
            dates=dates, client_name='Rippling',
            week_start=dates[0], week_signature=f'sig-{meal}',
            supabase_client=fake, meal=meal,
        )

    def test_normalize_meal(self):
        from src.history.history_manager import normalize_meal
        assert normalize_meal('dinner') == 'dinner'
        assert normalize_meal('DINNER') == 'dinner'
        assert normalize_meal(' Lunch ') == 'lunch'
        # Unknown falls back rather than raising: refusing to save a generated
        # plan over a bad label would lose the plan.
        assert normalize_meal('brunch') == 'lunch'
        assert normalize_meal(None) == 'lunch'
        assert normalize_meal('') == 'lunch'

    def test_saving_dinner_does_not_erase_lunch(self):
        fake = self._fake()
        self._save(fake, 'lunch', 'jeera_rice')
        self._save(fake, 'dinner', 'lemon_rice')
        rows = fake.rows('menu_history')
        assert len(rows) == 2, rows
        assert {r['meal'] for r in rows} == {'lunch', 'dinner'}

    def test_each_meal_reads_back_its_own_menu(self):
        fake = self._fake()
        self._save(fake, 'lunch', 'jeera_rice')
        self._save(fake, 'dinner', 'lemon_rice')
        d = dt.date(2026, 3, 16)
        assert HistoryManager.load_saved_plan(
            fake, 'Rippling', [d], meal='lunch')[d] == {'rice': 'jeera_rice'}
        assert HistoryManager.load_saved_plan(
            fake, 'Rippling', [d], meal='dinner')[d] == {'rice': 'lemon_rice'}

    def test_resaving_one_meal_replaces_only_that_meal(self):
        fake = self._fake()
        self._save(fake, 'lunch', 'jeera_rice')
        self._save(fake, 'dinner', 'lemon_rice')
        self._save(fake, 'dinner', 'curd_rice')
        rows = {r['meal']: r['menu']['rice'] for r in fake.rows('menu_history')}
        assert rows == {'lunch': 'jeera_rice', 'dinner': 'curd_rice'}

    def test_the_week_signature_is_per_meal_too(self):
        # Same defect one table over: week_signatures is deleted by
        # (client, week_start) and re-inserted, so a dinner save dropped
        # lunch's signature and the week-level cooldown lost half its memory.
        fake = self._fake()
        self._save(fake, 'lunch', 'jeera_rice')
        self._save(fake, 'dinner', 'lemon_rice')
        sigs = fake.rows('week_signatures')
        assert len(sigs) == 2, sigs
        assert {s['meal'] for s in sigs} == {'lunch', 'dinner'}

    def test_a_row_with_no_meal_reads_as_lunch(self):
        # Rows written before the column existed carry no meal at all. That is
        # lunch by definition, not a row to hide — and an un-migrated database
        # would ERROR on a server-side .eq('meal', …) rather than return empty,
        # which is why the match happens in Python.
        d = dt.date(2026, 3, 16)
        fake = self._fake([{'client_name': 'Rippling',
                            'service_date': '2026-03-16',
                            'menu': {'rice': 'jeera_rice'}}])
        assert HistoryManager.load_saved_plan(
            fake, 'Rippling', [d])[d] == {'rice': 'jeera_rice'}
        assert HistoryManager.load_saved_plan(
            fake, 'Rippling', [d], meal='dinner') == {}

    def test_a_save_with_no_meal_is_unchanged(self):
        # The whole fleet saves this way today; the row must look as it always
        # did apart from carrying the default.
        fake = self._fake()
        dates = [dt.date(2026, 3, 16)]
        HistoryManager().save(
            week_plan={dates[0]: {'rice': 'jeera_rice'}}, dates=dates,
            client_name='Rippling', week_start=dates[0],
            week_signature='sig', supabase_client=fake,
        )
        row = fake.rows('menu_history')[0]
        assert row['meal'] == 'lunch'
        assert row['menu'] == {'rice': 'jeera_rice'}

    def test_multi_counter_save_is_meal_keyed_as_well(self):
        fake = self._fake()
        dates = [dt.date(2026, 3, 16)]
        for meal, item in (('lunch', 'jeera_rice'), ('dinner', 'lemon_rice')):
            HistoryManager().save_counters(
                counter_plans=[('Main', {dates[0]: {'rice': item}})],
                dates=dates, client_name='Rippling', week_start=dates[0],
                week_signature=f'sig-{meal}', supabase_client=fake, meal=meal,
            )
        rows = {r['meal']: r['menu'] for r in fake.rows('menu_history')}
        assert rows == {'lunch': {'Main': {'rice': 'jeera_rice'}},
                        'dinner': {'Main': {'rice': 'lemon_rice'}}}

    def test_the_cooldown_sees_both_meals(self):
        # A dish served at dinner must still be banned at lunch the next day,
        # so the history READ is deliberately not meal-filtered.
        rows = [
            {'client_name': 'Rippling', 'service_date': '2026-03-16',
             'meal': 'lunch', 'menu': {'rice': 'jeera_rice'}},
            {'client_name': 'Rippling', 'service_date': '2026-03-16',
             'meal': 'dinner', 'menu': {'rice': 'lemon_rice'}},
        ]
        long_df = HistoryManager.explode_history_rows(rows)
        hm = HistoryManager().load_from_dataframes(long_df, None)
        banned = hm.banned_items_by_date([dt.date(2026, 3, 17)], cooldown_days=20)
        assert banned[dt.date(2026, 3, 17)] == {'jeera_rice', 'lemon_rice'}


# ---------------------------------------------------------------------------
# A database that has not run the `meal` migration.
# ---------------------------------------------------------------------------

class _NoMealColumn:
    """A Supabase stand-in whose menu_history/week_signatures lack `meal`.

    Raises the way PostgREST does for an unknown column, on either a filter or
    an insert that mentions it.
    """

    class _Q:
        def __init__(self, outer, table, mode):
            self._o, self._t, self._mode = outer, table, mode
            self._touched_meal = False

        def eq(self, col, _val):
            if col == 'meal':
                self._touched_meal = True
            return self

        def in_(self, _col, _vals):
            return self

        def execute(self):
            if self._touched_meal:
                raise RuntimeError(
                    "column menu_history.meal does not exist")
            self._o.calls.append((self._t, self._mode))
            return type('R', (), {'data': []})()

    class _T:
        def __init__(self, outer, name):
            self._o, self._n = outer, name

        def delete(self):
            return _NoMealColumn._Q(self._o, self._n, 'delete')

        def insert(self, rows):
            payload = rows if isinstance(rows, list) else [rows]
            if any('meal' in r for r in payload):
                raise RuntimeError(
                    f"Could not find the 'meal' column of '{self._n}' "
                    "in the schema cache")
            outer, name = self._o, self._n

            class _Ins:
                def execute(self_inner):
                    outer.inserted.extend(payload)
                    outer.calls.append((name, 'insert'))
                    return type('R', (), {'data': payload})()
            return _Ins()

    def __init__(self):
        self.calls, self.inserted = [], []

    def table(self, name):
        return _NoMealColumn._T(self, name)


class TestSavingBeforeTheMealMigration:
    """Adding `meal` to every write made SAVING depend on a migration.

    The column is sent for lunch too, so an un-migrated database lost the
    ability to save anything at all — a regression for every existing
    single-service client, not just for the new feature.
    """

    @staticmethod
    def _args(meal):
        import datetime as dt
        d = dt.date(2026, 3, 2)
        return dict(
            week_plan={d: {'bread__1': 'plain_chapati'}},
            dates=[d], client_name='X', week_start=d,
            week_signature='sig', meal=meal)

    def test_lunch_still_saves_without_the_column(self):
        """Falls back to the meal-free write, which is EXACTLY what a
        single-service client always had: one row per (client, date)."""
        fake = _NoMealColumn()
        HistoryManager().save(supabase_client=fake, **self._args('lunch'))
        assert ('menu_history', 'insert') in fake.calls
        assert fake.inserted, 'nothing was written'
        assert all('meal' not in r for r in fake.inserted)
        assert any(r.get('service_date') == '2026-03-02'
                   for r in fake.inserted)

    def test_dinner_refuses_loudly_instead_of_eating_lunch(self):
        """Without the column there is one row per (client, date), so a
        meal-free dinner write would DELETE that date's lunch row and leave
        the day holding one menu where there should be two — silently. The
        only safe answer is to fail and name the migration."""
        fake = _NoMealColumn()
        with pytest.raises(RuntimeError) as err:
            HistoryManager().save(supabase_client=fake, **self._args('dinner'))
        assert 'setup_all.sql' in str(err.value)
        assert not fake.inserted, 'a dinner row was written anyway'

    def test_an_unrelated_database_error_is_not_swallowed(self):
        """The fallback keys on the missing COLUMN. A connection failure or a
        constraint violation must still surface."""
        class Boom:
            def table(self, _n):
                raise RuntimeError('connection refused')
        with pytest.raises(RuntimeError, match='connection refused'):
            HistoryManager().save(supabase_client=Boom(), **self._args('lunch'))
