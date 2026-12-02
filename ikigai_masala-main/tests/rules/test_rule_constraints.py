"""
CP-SAT constraint logic tests for menu rules.

Creates real CP-SAT models, adds decision variables, calls rule.apply(),
and verifies the constraints produce correct solutions.
"""

import datetime as dt

import pandas as pd
from ortools.sat.python import cp_model

from src.menu_rules.coupling_menu_rule import CouplingMenuRule
from src.menu_rules.curd_side_menu_rule import CurdSideMenuRule
from src.menu_rules.theme_rules import (
    ThemeDayMenuRule, ThemeStarterPreferenceRule,
)
from src.menu_rules.color_rules import WelcomeDrinkColorMenuRule
from src.menu_rules.cooldown_rules import (
    WeekSignatureCooldownMenuRule, _parse_signature_to_expected_map,
)


# ---------------------------------------------------------------------------
# Helpers to build minimal solver-like context
# ---------------------------------------------------------------------------

class _FakeCell:
    """Lightweight stand-in for menu_solver._Cell."""
    def __init__(self, d_idx, date, slot_id, base_slot, rows, x_vars,
                 theme_pref_flags=None):
        self.d_idx = d_idx
        self.date = date
        self.slot_id = slot_id
        self.base_slot = base_slot
        self.cand_rows = rows
        self.x_vars = x_vars
        self.theme_pref_flags = theme_pref_flags or [False] * len(x_vars)


def _find_cells(cells, di, base_slot):
    return [c for c in cells if c.d_idx == di and c.base_slot == base_slot]


def _link_any(model, lits, y):
    if not lits:
        model.Add(y == 0)
        return
    model.Add(sum(lits) >= y)
    for lit in lits:
        model.Add(lit <= y)


def _solve(model):
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 5
    status = solver.Solve(model)
    return solver, status


# ---------------------------------------------------------------------------
# ThemeDayMenuRule — Monday mix
# ---------------------------------------------------------------------------

class TestThemeDayConstraint:
    def test_mix_day_requires_south_and_north(self):
        model = cp_model.CpModel()
        # 3 items: south, north, south
        south1 = model.NewBoolVar('south1')
        north1 = model.NewBoolVar('north1')
        south2 = model.NewBoolVar('south2')
        # Exactly one must be picked
        model.Add(south1 + north1 + south2 == 1)

        rule = ThemeDayMenuRule({"name": "mix", "type": "theme_day"})
        ctx = {
            'day_types': ['mix'],
            'monday_south_lits': {0: [south1, south2]},
            'monday_north_lits': {0: [north1]},
        }
        rule.apply(model, {}, None, ctx)

        # With exactly-one constraint AND requiring >=1 south AND >=1 north,
        # this should be INFEASIBLE (can't pick both with exactly 1 pick)
        _, status = _solve(model)
        assert status == cp_model.INFEASIBLE

    def test_mix_day_feasible_with_two_slots(self):
        model = cp_model.CpModel()
        s1 = model.NewBoolVar('s1')
        n1 = model.NewBoolVar('n1')
        s2 = model.NewBoolVar('s2')
        n2 = model.NewBoolVar('n2')
        # Two slots, each picks one
        model.Add(s1 + n1 == 1)
        model.Add(s2 + n2 == 1)

        rule = ThemeDayMenuRule({"name": "mix", "type": "theme_day"})
        ctx = {
            'day_types': ['mix'],
            'monday_south_lits': {0: [s1, s2]},
            'monday_north_lits': {0: [n1, n2]},
        }
        rule.apply(model, {}, None, ctx)

        solver, status = _solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        # At least one south AND one north selected
        assert solver.Value(s1) + solver.Value(s2) >= 1
        assert solver.Value(n1) + solver.Value(n2) >= 1

    def test_each_mix_day_gets_both_cuisines(self):
        """Two mix days: one all-south and one all-north is not two mix days."""
        model = cp_model.CpModel()
        s0, n0, s1, n1 = (model.NewBoolVar(x) for x in ('s0', 'n0', 's1', 'n1'))
        model.Add(s0 + n0 == 1)     # one cell on each day
        model.Add(s1 + n1 == 1)
        rule = ThemeDayMenuRule({"name": "mix", "type": "theme_day"})
        rule.apply(model, {}, None, {'day_types': ['mix', 'mix'],
                                     'monday_south_lits': {0: [s0], 1: [s1]},
                                     'monday_north_lits': {0: [n0], 1: [n1]}})
        assert _solve(model)[1] == cp_model.INFEASIBLE

    def test_non_mix_day_no_constraints(self):
        model = cp_model.CpModel()
        v = model.NewBoolVar('v')
        model.Add(v == 1)

        rule = ThemeDayMenuRule({"name": "mix", "type": "theme_day"})
        ctx = {'day_types': ['south'], 'monday_south_lits': {}, 'monday_north_lits': {}}
        rule.apply(model, {}, None, ctx)

        _, status = _solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)


# ---------------------------------------------------------------------------
# WelcomeDrinkColorMenuRule — consecutive-day color
# ---------------------------------------------------------------------------

class TestWelcomeDrinkColorConstraint:
    def test_consecutive_same_color_blocked(self):
        model = cp_model.CpModel()
        d0_red = model.NewBoolVar('d0_red')
        d1_red = model.NewBoolVar('d1_red')
        # Force both to be selected
        model.Add(d0_red == 1)
        model.Add(d1_red == 1)

        rule = WelcomeDrinkColorMenuRule({"name": "wd", "type": "welcome_drink_color"})
        dates = [dt.date(2026, 3, 23), dt.date(2026, 3, 24)]
        ctx = {
            'dates': dates,
            'known_welcome_colors': ['red'],
            # Keyed by CELL as the solver builds it, so a counter running two
            # drinks can scope the rule to one of them (`slot_indices`).
            'day_welcome_color_vars': {(0, 'red', 'welcome_drink__1'): [d0_red],
                                       (1, 'red', 'welcome_drink__1'): [d1_red]},
        }
        rule.apply(model, {}, None, ctx)

        _, status = _solve(model)
        assert status == cp_model.INFEASIBLE

    def test_different_colors_allowed(self):
        model = cp_model.CpModel()
        d0_red = model.NewBoolVar('d0_red')
        d0_green = model.NewBoolVar('d0_green')
        d1_red = model.NewBoolVar('d1_red')
        d1_green = model.NewBoolVar('d1_green')
        model.Add(d0_red + d0_green == 1)
        model.Add(d1_red + d1_green == 1)

        rule = WelcomeDrinkColorMenuRule({"name": "wd", "type": "welcome_drink_color"})
        dates = [dt.date(2026, 3, 23), dt.date(2026, 3, 24)]
        ctx = {
            'dates': dates,
            'known_welcome_colors': ['red', 'green'],
            'day_welcome_color_vars': {
                (0, 'red', 'welcome_drink__1'): [d0_red],
                (0, 'green', 'welcome_drink__1'): [d0_green],
                (1, 'red', 'welcome_drink__1'): [d1_red],
                (1, 'green', 'welcome_drink__1'): [d1_green],
            },
        }
        rule.apply(model, {}, None, ctx)

        solver, status = _solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        # They must pick different colors
        assert solver.Value(d0_red) != solver.Value(d1_red)


# ---------------------------------------------------------------------------
# CurdSideMenuRule — biryani/pulao/curd logic
# ---------------------------------------------------------------------------

class TestCurdSideConstraint:
    def test_biryani_day_forces_raita(self):
        model = cp_model.CpModel()
        # Rice candidates
        rice_plain = model.NewBoolVar('rice_plain')
        # Curd candidates: curd and raita
        curd_v = model.NewBoolVar('curd_v')
        raita_v = model.NewBoolVar('raita_v')
        model.Add(rice_plain == 1)
        model.Add(curd_v + raita_v == 1)

        rice_cell = _FakeCell(0, dt.date(2026, 3, 25), 'rice', 'rice',
                              [pd.Series({'sub_category': 'biryani'})], [rice_plain])
        curd_cell = _FakeCell(0, dt.date(2026, 3, 25), 'curd_side', 'curd_side',
                              [pd.Series({'sub_category': 'curd', 'is_raita': 0}),
                               pd.Series({'sub_category': 'raita', 'is_raita': 1})],
                              [curd_v, raita_v])
        cells = [rice_cell, curd_cell]

        rule = CurdSideMenuRule({"name": "curd", "type": "curd_side"})
        ctx = {
            'cells': cells,
            'dates': [dt.date(2026, 3, 25)],
            'day_types': ['biryani'],
            'find_cells_fn': _find_cells,
            'link_any_fn': _link_any,
        }
        rule.apply(model, {}, None, ctx)

        solver, status = _solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        assert solver.Value(raita_v) == 1
        assert solver.Value(curd_v) == 0

    def test_non_pulao_day_forces_curd(self):
        model = cp_model.CpModel()
        rice_jeera = model.NewBoolVar('rice_jeera')
        curd_v = model.NewBoolVar('curd_v')
        raita_v = model.NewBoolVar('raita_v')
        model.Add(rice_jeera == 1)
        model.Add(curd_v + raita_v == 1)

        rice_cell = _FakeCell(0, dt.date(2026, 3, 27), 'rice', 'rice',
                              [pd.Series({'sub_category': 'jeera_rice'})], [rice_jeera])
        curd_cell = _FakeCell(0, dt.date(2026, 3, 27), 'curd_side', 'curd_side',
                              [pd.Series({'sub_category': 'curd', 'is_raita': 0}),
                               pd.Series({'sub_category': 'raita', 'is_raita': 1})],
                              [curd_v, raita_v])

        rule = CurdSideMenuRule({"name": "curd", "type": "curd_side"})
        ctx = {
            'cells': [rice_cell, curd_cell],
            'dates': [dt.date(2026, 3, 27)],
            'day_types': ['north'],
            'find_cells_fn': _find_cells,
            'link_any_fn': _link_any,
        }
        rule.apply(model, {}, None, ctx)

        solver, status = _solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        assert solver.Value(curd_v) == 1


# ---------------------------------------------------------------------------
# CouplingMenuRule — rice-bread / deep-fried
# ---------------------------------------------------------------------------

class TestCouplingConstraint:
    def test_ricebread_implies_liquid_rice(self):
        model = cp_model.CpModel()
        bread_rb = model.NewBoolVar('bread_rb')
        bread_naan = model.NewBoolVar('bread_naan')
        rice_liq = model.NewBoolVar('rice_liq')
        rice_jeera = model.NewBoolVar('rice_jeera')
        starter_df = model.NewBoolVar('starter_df')
        starter_reg = model.NewBoolVar('starter_reg')
        vd_df = model.NewBoolVar('vd_df')
        vd_reg = model.NewBoolVar('vd_reg')

        model.Add(bread_rb + bread_naan == 1)
        model.Add(rice_liq + rice_jeera == 1)
        model.Add(starter_df + starter_reg == 1)
        model.Add(vd_df + vd_reg == 1)

        # Force rice-bread
        model.Add(bread_rb == 1)
        # Force NO liquid rice — should be infeasible
        model.Add(rice_jeera == 1)

        bread_cell = _FakeCell(0, dt.date(2026, 3, 23), 'bread', 'bread',
                               [pd.Series({'is_rice_bread': 1}),
                                pd.Series({'is_rice_bread': 0})],
                               [bread_rb, bread_naan])
        rice_cell = _FakeCell(0, dt.date(2026, 3, 23), 'rice', 'rice',
                              [pd.Series({'is_liquid_rice': 1}),
                               pd.Series({'is_liquid_rice': 0})],
                              [rice_liq, rice_jeera])
        starter_cell = _FakeCell(0, dt.date(2026, 3, 23), 'starter', 'starter',
                                 [pd.Series({'is_deep_fried_starter': 1, 'item': 'pakoda', 'sub_category': ''}),
                                  pd.Series({'is_deep_fried_starter': 0, 'item': 'paneer', 'sub_category': ''})],
                                 [starter_df, starter_reg])
        vd_cell = _FakeCell(0, dt.date(2026, 3, 23), 'veg_dry', 'veg_dry',
                            [pd.Series({'is_deep_fried_veg_dry': 1}),
                             pd.Series({'is_deep_fried_veg_dry': 0})],
                            [vd_df, vd_reg])

        rule = CouplingMenuRule({"name": "c", "type": "coupling"})
        ctx = {
            'cells': [bread_cell, rice_cell, starter_cell, vd_cell],
            'dates': [dt.date(2026, 3, 23)],
            'find_cells_fn': _find_cells,
            'link_any_fn': _link_any,
        }
        rule.apply(model, {}, None, ctx)

        _, status = _solve(model)
        assert status == cp_model.INFEASIBLE

    def test_no_ricebread_no_deepfried_starter_required(self):
        model = cp_model.CpModel()
        bread_naan = model.NewBoolVar('bread_naan')
        rice_jeera = model.NewBoolVar('rice_jeera')
        starter_reg = model.NewBoolVar('starter_reg')
        vd_reg = model.NewBoolVar('vd_reg')
        model.Add(bread_naan == 1)
        model.Add(rice_jeera == 1)
        model.Add(starter_reg == 1)
        model.Add(vd_reg == 1)

        bread_cell = _FakeCell(0, dt.date(2026, 3, 23), 'bread', 'bread',
                               [pd.Series({'is_rice_bread': 0})], [bread_naan])
        rice_cell = _FakeCell(0, dt.date(2026, 3, 23), 'rice', 'rice',
                              [pd.Series({'is_liquid_rice': 0})], [rice_jeera])
        starter_cell = _FakeCell(0, dt.date(2026, 3, 23), 'starter', 'starter',
                                 [pd.Series({'is_deep_fried_starter': 0, 'item': 'paneer', 'sub_category': ''})],
                                 [starter_reg])
        vd_cell = _FakeCell(0, dt.date(2026, 3, 23), 'veg_dry', 'veg_dry',
                            [pd.Series({'is_deep_fried_veg_dry': 0})], [vd_reg])

        rule = CouplingMenuRule({"name": "c", "type": "coupling"})
        ctx = {
            'cells': [bread_cell, rice_cell, starter_cell, vd_cell],
            'dates': [dt.date(2026, 3, 23)],
            'find_cells_fn': _find_cells,
            'link_any_fn': _link_any,
        }
        rule.apply(model, {}, None, ctx)

        _, status = _solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)

    def test_deepfried_starter_can_be_flexible_when_pair_unavailable(self):
        model = cp_model.CpModel()
        bread_naan = model.NewBoolVar('bread_naan')
        rice_jeera = model.NewBoolVar('rice_jeera')
        starter_df = model.NewBoolVar('starter_df')
        vd_reg = model.NewBoolVar('vd_reg')

        model.Add(bread_naan == 1)    # no rice-bread candidate exists
        model.Add(rice_jeera == 1)    # no liquid-rice candidate exists
        model.Add(starter_df == 1)    # force deep-fried starter
        model.Add(vd_reg == 1)

        bread_cell = _FakeCell(0, dt.date(2026, 3, 24), 'bread', 'bread',
                               [pd.Series({'is_rice_bread': 0})], [bread_naan])
        rice_cell = _FakeCell(0, dt.date(2026, 3, 24), 'rice', 'rice',
                              [pd.Series({'is_liquid_rice': 0})], [rice_jeera])
        starter_cell = _FakeCell(0, dt.date(2026, 3, 24), 'starter', 'starter',
                                 [pd.Series({'is_deep_fried_starter': 1, 'item': 'spring_roll', 'sub_category': ''})],
                                 [starter_df])
        vd_cell = _FakeCell(0, dt.date(2026, 3, 24), 'veg_dry', 'veg_dry',
                            [pd.Series({'is_deep_fried_veg_dry': 0})], [vd_reg])

        rule = CouplingMenuRule({"name": "c", "type": "coupling"})
        ctx = {
            'cells': [bread_cell, rice_cell, starter_cell, vd_cell],
            'dates': [dt.date(2026, 3, 24)],
            'find_cells_fn': _find_cells,
            'link_any_fn': _link_any,
        }
        rule.apply(model, {}, None, ctx)

        _, status = _solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)


# ---------------------------------------------------------------------------
# WeekSignatureCooldownMenuRule — signature parsing + constraint
# ---------------------------------------------------------------------------

class TestWeekSignatureCooldown:
    def test_parse_signature(self):
        sig = '2026-03-23|rice=biryani|bread=naan|2026-03-24|rice=jeera'
        result = _parse_signature_to_expected_map(sig)
        assert result == {
            ('2026-03-23', 'rice'): 'biryani',
            ('2026-03-23', 'bread'): 'naan',
            ('2026-03-24', 'rice'): 'jeera',
        }

    def test_parse_empty_signature(self):
        assert _parse_signature_to_expected_map('') == {}

    def test_blocks_exact_repeat(self):
        model = cp_model.CpModel()
        r1 = model.NewBoolVar('r1')
        r2 = model.NewBoolVar('r2')
        model.Add(r1 + r2 == 1)
        b1 = model.NewBoolVar('b1')
        b2 = model.NewBoolVar('b2')
        model.Add(b1 + b2 == 1)

        # Force exact match of old signature
        model.Add(r1 == 1)  # biryani
        model.Add(b1 == 1)  # naan

        d = dt.date(2026, 3, 23)
        rice_cell = _FakeCell(0, d, 'rice', 'rice',
                              [pd.Series({'item': 'biryani'}),
                               pd.Series({'item': 'jeera'})], [r1, r2])
        bread_cell = _FakeCell(0, d, 'bread', 'bread',
                               [pd.Series({'item': 'naan'}),
                                pd.Series({'item': 'roti'})], [b1, b2])

        rule = WeekSignatureCooldownMenuRule({"name": "s", "type": "week_signature_cooldown"})
        sig = '2026-03-23|rice=biryani|bread=naan'
        ctx = {
            'cells': [rice_cell, bread_cell],
            'recent_sigs': {sig},
        }
        rule.apply(model, {}, None, ctx)

        _, status = _solve(model)
        assert status == cp_model.INFEASIBLE

    def test_blocks_a_repeat_of_a_week_saved_earlier(self):
        """The saved week is always a PAST week: the same Monday menu four
        weeks on is the repeat, though no date matches."""
        model = cp_model.CpModel()
        r1, r2, b1, b2 = (model.NewBoolVar(x) for x in ('r1', 'r2', 'b1', 'b2'))
        model.Add(r1 + r2 == 1)
        model.Add(b1 + b2 == 1)
        model.Add(r1 == 1)
        model.Add(b1 == 1)
        d = dt.date(2026, 4, 20)       # a Monday, four weeks after the saved one
        cells = [_FakeCell(0, d, 'rice', 'rice', [pd.Series({'item': 'biryani'}),
                                                   pd.Series({'item': 'jeera'})], [r1, r2]),
                 _FakeCell(0, d, 'bread', 'bread', [pd.Series({'item': 'naan'}),
                                                     pd.Series({'item': 'roti'})], [b1, b2])]
        rule = WeekSignatureCooldownMenuRule({"name": "s", "type": "week_signature_cooldown"})
        rule.apply(model, {}, None, {'cells': cells,
                                     'recent_sigs': {'2026-03-23|rice=biryani|bread=naan'}})
        assert _solve(model)[1] == cp_model.INFEASIBLE


# ---------------------------------------------------------------------------
# ThemeStarterPreferenceRule — objective bonus
# ---------------------------------------------------------------------------

class TestThemeStarterPreferenceObjective:
    def test_bonus_applied_to_theme_starters(self):
        model = cp_model.CpModel()
        theme_v = model.NewBoolVar('theme_starter')
        notheme_v = model.NewBoolVar('notheme_starter')
        model.Add(theme_v + notheme_v == 1)

        cell = _FakeCell(0, dt.date(2026, 3, 23), 'starter', 'starter',
                         [{}, {}], [theme_v, notheme_v],
                         theme_pref_flags=[True, False])

        cfg = type('Cfg', (), {'prefer_theme_starter': True})()
        rule = ThemeStarterPreferenceRule({"name": "p", "type": "theme_starter_preference",
                                           "bonus_weight": 100})
        ctx = {
            'cells': [cell],
            'dates': [dt.date(2026, 3, 23)],
            'find_cells_fn': _find_cells,
            'link_any_fn': _link_any,
            'cfg': cfg,
        }
        terms = rule.get_objective_terms(model, ctx)
        assert len(terms) == 1

        model.Maximize(sum(terms))
        solver, status = _solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        # Solver should pick theme starter for bonus
        assert solver.Value(theme_v) == 1

    def test_no_bonus_when_disabled(self):
        model = cp_model.CpModel()
        cfg = type('Cfg', (), {'prefer_theme_starter': False})()
        rule = ThemeStarterPreferenceRule({"name": "p", "type": "theme_starter_preference"})
        terms = rule.get_objective_terms(model, {
            'cells': [], 'dates': [], 'find_cells_fn': _find_cells,
            'link_any_fn': _link_any, 'cfg': cfg,
        })
        assert terms == []


# ---------------------------------------------------------------------------
# CouplingMenuRule — deep-fried rice/bread/veg-dry family (rulebook 34-42)
# ---------------------------------------------------------------------------

class TestCouplingConstraints:
    """Directly exercises the coupling logic with forced scenarios a normal
    solve would rarely pick (liquid rice, rice-bread, deep-fried, dosa)."""

    def _cell(self, model, di, base_slot, items):
        """Build a cell whose slot picks exactly one of `items` (list of flag
        dicts). Returns the cell and its x_vars."""
        rows = [pd.Series({'item': f'{base_slot}_{i}', **it})
                for i, it in enumerate(items)]
        xs = [model.NewBoolVar(f'x_{di}_{base_slot}_{i}') for i in range(len(items))]
        model.Add(sum(xs) == 1)
        return _FakeCell(di, dt.date(2026, 3, 23), f'{base_slot}__1', base_slot, rows, xs)

    def _ctx(self, cells, n_days=1):
        return {
            'cells': cells,
            'dates': [dt.date(2026, 3, 23) + dt.timedelta(days=i) for i in range(n_days)],
            'find_cells_fn': _find_cells,
            'link_any_fn': _link_any,
        }

    def _rule(self):
        return CouplingMenuRule({"name": "coupling", "type": "coupling"})

    def test_liquid_rice_without_deepfried_is_infeasible(self):
        # Rule 36: liquid rice forced but neither veg_dry nor starter can be
        # deep-fried → infeasible.
        model = cp_model.CpModel()
        cells = [
            self._cell(model, 0, 'rice', [{'is_liquid_rice': 1}]),
            self._cell(model, 0, 'veg_dry', [{'is_deep_fried_veg_dry': 0}]),
            self._cell(model, 0, 'starter', [{'is_deep_fried_starter': 0}]),
            self._cell(model, 0, 'bread', [{'is_rice_bread': 0}]),
        ]
        self._rule().apply(model, {}, None, self._ctx(cells))
        _, status = _solve(model)
        assert status == cp_model.INFEASIBLE

    def test_liquid_rice_satisfied_by_deepfried_starter(self):
        # Rule 34/35: liquid rice is fine if the active starter goes deep-fried.
        model = cp_model.CpModel()
        rice = self._cell(model, 0, 'rice', [{'is_liquid_rice': 1}])
        starter = self._cell(model, 0, 'starter',
                             [{'is_deep_fried_starter': 1}, {'is_deep_fried_starter': 0}])
        cells = [rice, starter]
        self._rule().apply(model, {}, None, self._ctx(cells))
        solver, status = _solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        assert solver.Value(starter.x_vars[0]) == 1  # deep-fried starter chosen

    def test_deepfried_vegdry_forces_ricebread_and_liquid(self):
        # Rule 37: forced deep-fried veg_dry ⇒ rice-bread + liquid rice chosen.
        model = cp_model.CpModel()
        rice = self._cell(model, 0, 'rice',
                          [{'is_liquid_rice': 1}, {'is_liquid_rice': 0}])
        bread = self._cell(model, 0, 'bread',
                           [{'is_rice_bread': 1}, {'is_rice_bread': 0}])
        vd = self._cell(model, 0, 'veg_dry', [{'is_deep_fried_veg_dry': 1}])
        starter = self._cell(model, 0, 'starter', [{'is_deep_fried_starter': 0}])
        self._rule().apply(model, {}, None, self._ctx([rice, bread, vd, starter]))
        solver, status = _solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        assert solver.Value(rice.x_vars[0]) == 1   # liquid rice
        assert solver.Value(bread.x_vars[0]) == 1   # rice-bread

    def test_deepfried_vegdry_without_ricebread_infeasible(self):
        # Rule 37: forced deep-fried veg_dry but no rice-bread available → infeasible.
        model = cp_model.CpModel()
        cells = [
            self._cell(model, 0, 'rice', [{'is_liquid_rice': 1}]),
            self._cell(model, 0, 'bread', [{'is_rice_bread': 0}]),
            self._cell(model, 0, 'veg_dry', [{'is_deep_fried_veg_dry': 1}]),
        ]
        self._rule().apply(model, {}, None, self._ctx(cells))
        _, status = _solve(model)
        assert status == cp_model.INFEASIBLE

    def test_ricebread_without_liquid_rice_infeasible(self):
        # Rule 38: forced rice-bread but rice pool has no liquid rice → infeasible.
        model = cp_model.CpModel()
        cells = [
            self._cell(model, 0, 'rice', [{'is_liquid_rice': 0}]),
            self._cell(model, 0, 'bread', [{'is_rice_bread': 1}]),
        ]
        self._rule().apply(model, {}, None, self._ctx(cells))
        _, status = _solve(model)
        assert status == cp_model.INFEASIBLE

    def test_dosa_bread_forces_si_chicken_nonveg(self):
        # Rule 41: dosa bread + active non-veg ⇒ non-veg must be SI chicken gravy.
        model = cp_model.CpModel()
        rice = self._cell(model, 0, 'rice', [{'is_liquid_rice': 0}])
        bread = self._cell(model, 0, 'bread', [{'is_dosa': 1}])
        nonveg = self._cell(model, 0, 'nonveg_main',
                            [{'is_south_chicken_gravy': 1}, {'is_south_chicken_gravy': 0}])
        self._rule().apply(model, {}, None, self._ctx([rice, bread, nonveg]))
        solver, status = _solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        assert solver.Value(nonveg.x_vars[0]) == 1  # SI chicken forced

    def test_dosa_rule_guarded_when_no_si_chicken(self):
        # Rule 41 guard: no SI-chicken candidate ⇒ rule not applied, so a dosa
        # day with a non-SI non-veg is still feasible (never INFEASIBLE).
        model = cp_model.CpModel()
        rice = self._cell(model, 0, 'rice', [{'is_liquid_rice': 0}])
        bread = self._cell(model, 0, 'bread', [{'is_dosa': 1}])
        nonveg = self._cell(model, 0, 'nonveg_main', [{'is_south_chicken_gravy': 0}])
        self._rule().apply(model, {}, None, self._ctx([rice, bread, nonveg]))
        _, status = _solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)

    def test_weekly_ricebread_cap(self):
        # Rule 62: rice-bread forced on two days → exceeds the max-1 cap.
        model = cp_model.CpModel()
        cells = []
        for di in range(2):
            cells.append(self._cell(model, di, 'rice', [{'is_liquid_rice': 1}]))
            cells.append(self._cell(model, di, 'bread', [{'is_rice_bread': 1}]))
            cells.append(self._cell(model, di, 'starter', [{'is_deep_fried_starter': 1}]))
        self._rule().apply(model, {}, None, self._ctx(cells, n_days=2))
        _, status = _solve(model)
        assert status == cp_model.INFEASIBLE
