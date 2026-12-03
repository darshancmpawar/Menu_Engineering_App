"""
Unit tests for individual menu rule implementations.

Tests validate_config, rule_type, config parsing, and basic properties.
CP-SAT constraint logic is tested indirectly via the integration test.
"""

import datetime as dt

import pandas as pd
from src.menu_rules.coupling_menu_rule import CouplingMenuRule
from src.menu_rules.curd_side_menu_rule import CurdSideMenuRule
from src.menu_rules.unique_items_menu_rule import UniqueItemsMenuRule
from src.menu_rules.theme_rules import (
    ThemeSlotFilterRule,
    ThemeFallbackPenaltyRule,
)
from src.menu_rules.color_rules import (
    ColorPairingMenuRule,
)
from src.menu_rules.cooldown_rules import (
    ItemCooldownMenuRule,
    RiceBreadGapMenuRule,
)


# --- CouplingMenuRule ---

class TestCouplingMenuRule:
    def test_apply_no_context_is_safe(self):
        from ortools.sat.python import cp_model
        model = cp_model.CpModel()
        rule = CouplingMenuRule({"name": "coupling", "type": "coupling"})
        # apply with empty context should not crash
        rule.apply(model, {}, None, {})


# --- CurdSideMenuRule ---

class TestCurdSideMenuRule:
    def test_pulao_subcats_default(self):
        rule = CurdSideMenuRule({"name": "curd", "type": "curd_side"})
        assert isinstance(rule.pulao_subcats, (list, set))

    def test_apply_no_context_is_safe(self):
        from ortools.sat.python import cp_model
        model = cp_model.CpModel()
        rule = CurdSideMenuRule({"name": "curd", "type": "curd_side"})
        rule.apply(model, {}, None, {})


# --- ThemeDayMenuRule ---

# --- WelcomeDrinkColorMenuRule ---

# --- WeekSignatureCooldownMenuRule ---

# --- ThemeStarterPreferenceRule ---

# --- ThemeFallbackPenaltyRule ---

class TestThemeFallbackPenaltyRule:
    def test_get_objective_terms_empty_context(self):
        from ortools.sat.python import cp_model
        model = cp_model.CpModel()
        rule = ThemeFallbackPenaltyRule({"name": "pen", "type": "theme_fallback_penalty"})
        terms = rule.get_objective_terms(model, {})
        assert terms == []

    def test_get_objective_terms_with_fallback_bools(self):
        from ortools.sat.python import cp_model
        model = cp_model.CpModel()
        bools = [model.NewBoolVar(f"fb_{i}") for i in range(3)]
        rule = ThemeFallbackPenaltyRule({
            "name": "pen", "type": "theme_fallback_penalty", "penalty": 500,
        })
        terms = rule.get_objective_terms(model, {"theme_fallback_bools": bools})
        assert len(terms) == 1
        # Negative coefficient; actual sign+magnitude verified via the model solve.
        model.Maximize(sum(terms))
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = 1
        status = solver.Solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        # Maximizing a negative sum drives every fallback bool to 0.
        assert all(solver.Value(b) == 0 for b in bools)


# --- UniqueItemsMenuRule ---

class TestUniqueItemsMenuRule:
    def test_validate(self):
        rule = UniqueItemsMenuRule({"name": "unique", "type": "unique_items", "scope": "session"})
        assert rule.validate_config()

# --- ColorPairingMenuRule ---

class TestColorPairingMenuRule:
    def test_validate(self):
        rule = ColorPairingMenuRule({"name": "color_pair", "type": "color_pairing",
                                      "course_type_a": "rice", "course_type_b": "veg_gravy"})
        assert rule.validate_config()

    def test_validate_fails_without_courses(self):
        rule = ColorPairingMenuRule({"name": "color_pair", "type": "color_pairing"})
        assert rule.validate_config() is False

# --- ItemCooldownMenuRule ---

class TestItemCooldownMenuRule:
    def test_validate(self):
        rule = ItemCooldownMenuRule({"name": "cd", "type": "item_cooldown", "cooldown_days": 20})
        assert rule.validate_config()

    def test_cooldown_default(self):
        """Read from the one constant rather than restated here: a literal in
        this assertion is a fifth copy of the window, and the point of moving
        it to `constants` was that four were already too many."""
        from src.constants import DEFAULT_ITEM_COOLDOWN_DAYS
        rule = ItemCooldownMenuRule({"name": "cd", "type": "item_cooldown"})
        assert rule.cooldown_days == DEFAULT_ITEM_COOLDOWN_DAYS

    def test_pre_filter_removes_banned(self):
        rule = ItemCooldownMenuRule({"name": "cd", "type": "item_cooldown"})
        pool = pd.DataFrame({'item': ['paneer_tikka', 'dal_makhani', 'chole']})
        d = dt.date(2026, 3, 24)
        ctx = {'banned_by_date': {d: {'paneer_tikka', 'chole'}}}
        filtered = rule.pre_filter_pool(pool, d, 'starter', 'south', ctx)
        assert list(filtered['item']) == ['dal_makhani']

# --- RiceBreadGapMenuRule ---

class TestRiceBreadGapMenuRule:
    def test_validate(self):
        rule = RiceBreadGapMenuRule({"name": "rb", "type": "ricebread_gap", "gap_days": 10})
        assert rule.validate_config()

    def test_pre_filter_removes_ricebread_when_banned(self):
        rule = RiceBreadGapMenuRule({"name": "rb", "type": "ricebread_gap"})
        pool = pd.DataFrame({
            'item': ['naan', 'rice_roti', 'chapati'],
            'is_rice_bread': [0, 1, 0],
        })
        d = dt.date(2026, 3, 24)
        ctx = {'ricebread_ban_day': {d: True}}
        filtered = rule.pre_filter_pool(pool, d, 'bread', 'south', ctx)
        assert list(filtered['item']) == ['naan', 'chapati']

    def test_pre_filter_ignores_non_bread(self):
        rule = RiceBreadGapMenuRule({"name": "rb", "type": "ricebread_gap"})
        pool = pd.DataFrame({'item': ['x'], 'is_rice_bread': [1]})
        d = dt.date(2026, 3, 24)
        ctx = {'ricebread_ban_day': {d: True}}
        filtered = rule.pre_filter_pool(pool, d, 'rice', 'south', ctx)
        assert len(filtered) == 1


# --- ThemeSlotFilterRule ---

class TestThemeSlotFilterRule:
    def test_chinese_filters_rice(self):
        rule = ThemeSlotFilterRule({"name": "tf", "type": "theme_slot_filter"})
        pool = pd.DataFrame({
            'item': ['veg_fried_rice', 'jeera_rice', 'schezwan_rice'],
            'is_chinese_fried_rice': [1, 0, 1],
        })
        d = dt.date(2026, 3, 24)
        cfg = type('Cfg', (), {'cuisine_col': 'cuisine_family',
                                'cuisine_south_value': 'south_indian',
                                'cuisine_north_value': 'north_indian'})()
        filtered = rule.pre_filter_pool(pool, d, 'rice', 'chinese', {'cfg': cfg})
        assert set(filtered['item']) == {'veg_fried_rice', 'schezwan_rice'}

    def test_biryani_filters_rice(self):
        rule = ThemeSlotFilterRule({"name": "tf", "type": "theme_slot_filter"})
        pool = pd.DataFrame({
            'item': ['veg_biryani', 'jeera_rice'],
            'is_mixedveg_biryani': [1, 0],
        })
        d = dt.date(2026, 3, 24)
        filtered = rule.pre_filter_pool(pool, d, 'rice', 'biryani', {'cfg': None})
        assert list(filtered['item']) == ['veg_biryani']

    def test_continental_filters_veg_gravy(self):
        rule = ThemeSlotFilterRule({"name": "tf", "type": "theme_slot_filter"})
        pool = pd.DataFrame({
            'item': ['mushroom_stroganoff', 'paneer_butter_masala'],
            'is_continental_veg_gravy': [1, 0],
        })
        d = dt.date(2026, 3, 24)
        filtered = rule.pre_filter_pool(pool, d, 'veg_gravy', 'continental', {'cfg': None})
        assert list(filtered['item']) == ['mushroom_stroganoff']

    def test_continental_falls_back_when_flag_empty(self):
        rule = ThemeSlotFilterRule({"name": "tf", "type": "theme_slot_filter"})
        pool = pd.DataFrame({
            'item': ['dal_tadka', 'dal_fry'],
            'is_continental_veg_gravy': [0, 0],
        })
        d = dt.date(2026, 3, 24)
        # No continental items → fall back to the full pool (day stays feasible).
        filtered = rule.pre_filter_pool(pool, d, 'veg_gravy', 'continental', {'cfg': None})
        assert list(filtered['item']) == ['dal_tadka', 'dal_fry']

    def test_chinese_does_not_force_starter_flag(self):
        rule = ThemeSlotFilterRule({"name": "tf", "type": "theme_slot_filter"})
        pool = pd.DataFrame({
            'item': ['paneer_tikka', 'schezwan_mushroom'],
            'is_chinese_starter': [0, 1],
        })
        d = dt.date(2026, 3, 24)
        filtered = rule.pre_filter_pool(pool, d, 'starter', 'chinese', {'cfg': None})
        assert set(filtered['item']) == {'paneer_tikka', 'schezwan_mushroom'}

    def test_south_filters_cuisine(self):
        rule = ThemeSlotFilterRule({"name": "tf", "type": "theme_slot_filter"})
        pool = pd.DataFrame({
            'item': ['sambar_rice', 'jeera_rice'],
            'cuisine_family': ['south_indian', 'north_indian'],
        })
        d = dt.date(2026, 3, 24)
        cfg = type('Cfg', (), {'cuisine_col': 'cuisine_family',
                                'cuisine_south_value': 'south_indian',
                                'cuisine_north_value': 'north_indian'})()
        filtered = rule.pre_filter_pool(pool, d, 'rice', 'south', {'cfg': cfg})
        assert list(filtered['item']) == ['sambar_rice']

    def test_exempt_slot_not_filtered(self):
        rule = ThemeSlotFilterRule({"name": "tf", "type": "theme_slot_filter"})
        pool = pd.DataFrame({
            'item': ['toor_dal', 'moong_dal'],
            'cuisine_family': ['south_indian', 'north_indian'],
        })
        d = dt.date(2026, 3, 24)
        cfg = type('Cfg', (), {'cuisine_col': 'cuisine_family',
                                'cuisine_south_value': 'south_indian',
                                'cuisine_north_value': 'north_indian'})()
        # 'dal' is exempt
        filtered = rule.pre_filter_pool(pool, d, 'dal', 'south', {'cfg': cfg})
        assert len(filtered) == 2

    def test_mix_day_no_filtering(self):
        rule = ThemeSlotFilterRule({"name": "tf", "type": "theme_slot_filter"})
        pool = pd.DataFrame({
            'item': ['a', 'b'],
            'cuisine_family': ['south_indian', 'north_indian'],
        })
        d = dt.date(2026, 3, 24)
        filtered = rule.pre_filter_pool(pool, d, 'rice', 'mix', {'cfg': None})
        assert len(filtered) == 2

    def test_bread_south_lock(self):
        rule = ThemeSlotFilterRule({"name": "tf", "type": "theme_slot_filter"})
        pool = pd.DataFrame({
            'item': ['dosa', 'naan', 'paratha'],
            'cuisine_family': ['south_indian', 'north_indian', 'north_indian'],
        })
        d = dt.date(2026, 3, 24)
        cfg = type('Cfg', (), {'cuisine_col': 'cuisine_family',
                                'cuisine_south_value': 'south_indian',
                                'cuisine_north_value': 'north_indian'})()
        # South day: bread should be south only
        filtered = rule.pre_filter_pool(pool, d, 'bread', 'south', {'cfg': cfg})
        assert list(filtered['item']) == ['dosa']

        # North day: bread should be non-south
        filtered = rule.pre_filter_pool(pool, d, 'bread', 'north', {'cfg': cfg})
        assert set(filtered['item']) == {'naan', 'paratha'}


# ---------------------------------------------------------------------------
# Per-client custom rules
# ---------------------------------------------------------------------------

class TestIngredientBanRule:
    """Tests for IngredientBanRule."""

    def test_exact_match_case_insensitive(self):
        from src.menu_rules.ingredient_ban_rule import IngredientBanRule
        rule = IngredientBanRule({
            "name": "no_mushroom", "type": "ingredient_ban",
            "ingredients": ["mushroom"],
        })
        pool = pd.DataFrame({
            'item': ['mushroom_biryani', 'corn_pulao', 'babycorn_fry', 'paneer_tikka'],
            'key_ingredient': ['Mushroom', 'corn', 'babycorn', 'paneer'],
        })
        d = dt.date(2026, 4, 20)
        out = rule.pre_filter_pool(pool, d, 'rice', 'mix', {})
        assert sorted(out['item'].tolist()) == ['babycorn_fry', 'corn_pulao', 'paneer_tikka']

    def test_missing_column_is_noop(self):
        from src.menu_rules.ingredient_ban_rule import IngredientBanRule
        rule = IngredientBanRule({
            "name": "no_mushroom", "type": "ingredient_ban",
            "ingredients": ["mushroom"],
        })
        pool = pd.DataFrame({'item': ['a', 'b'], 'sub_category': ['x', 'y']})
        d = dt.date(2026, 4, 20)
        out = rule.pre_filter_pool(pool, d, 'rice', 'mix', {})
        assert len(out) == 2

    def test_empty_ingredients_invalid(self):
        from src.menu_rules.ingredient_ban_rule import IngredientBanRule
        rule = IngredientBanRule({
            "name": "empty", "type": "ingredient_ban",
            "ingredients": [],
        })
        assert rule.validate_config() is False




class TestSlotDayRestrictionRule:
    """Tests for SlotDayRestrictionRule."""

    def test_compute_skip_cells(self):
        from src.menu_rules.slot_day_restriction_rule import SlotDayRestrictionRule
        rule = SlotDayRestrictionRule({
            "name": "nv_mwf", "type": "slot_day_restriction",
            "base_slot": "nonveg_main",
            "allowed_weekdays": ["mon", "wed", "fri"],
        })
        # 2026-04-20 is a Monday
        dates = [dt.date(2026, 4, 20 + i) for i in range(5)]  # Mon-Fri
        skipped = rule.compute_skip_cells(dates)
        assert skipped == {
            (dt.date(2026, 4, 21), 'nonveg_main'),  # Tue
            (dt.date(2026, 4, 23), 'nonveg_main'),  # Thu
        }

    def test_tokens_case_insensitive(self):
        from src.menu_rules.slot_day_restriction_rule import SlotDayRestrictionRule
        rule = SlotDayRestrictionRule({
            "name": "t", "type": "slot_day_restriction",
            "base_slot": "nonveg_main",
            "allowed_weekdays": ["Mon", "WED", "Friday"],
        })
        assert rule.validate_config() is True
        assert rule.allowed_weekdays == {0, 2, 4}

    def test_empty_weekdays_invalid(self):
        from src.menu_rules.slot_day_restriction_rule import SlotDayRestrictionRule
        rule = SlotDayRestrictionRule({
            "name": "bad", "type": "slot_day_restriction",
            "base_slot": "nonveg_main",
            "allowed_weekdays": [],
        })
        assert rule.validate_config() is False
