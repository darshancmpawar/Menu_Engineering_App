"""Tests for MenuRuleLoader and BaseMenuRule."""

import json

import pytest
from src.menu_rules import MenuRuleLoader
from src.menu_rules.base_menu_rule import BaseMenuRule, MenuRuleType


def _write_client(directory, slug, client_name, block):
    """Write one per-client rules file, the shape the loader reads.

    The client NAME goes inside the file and the filename is cosmetic — the
    lookup is an exact match against `clients.name`, and names like
    `Booking.com` or `ToastTab CHN` do not survive a filesystem-safe slug.
    """
    path = directory / f'{slug}.json'
    path.write_text(json.dumps({client_name: block}))
    return path


# Number of rules in the reference (bangalore) ruleset. Asserted rather than
# hard-coded per test so adding a city rule is a one-line update here.
_CITY_RULE_COUNT = 67


class TestMenuRuleLoader:
    def test_load_from_json_file(self):
        loader = MenuRuleLoader('customisation/rules/region/bangalore.json')
        rules = loader.load_from_file()
        assert len(rules) == _CITY_RULE_COUNT

    def test_all_rules_are_base_menu_rule(self):
        loader = MenuRuleLoader('customisation/rules/region/bangalore.json')
        rules = loader.load_from_file()
        for rule in rules:
            assert isinstance(rule, BaseMenuRule)

    def test_all_rules_have_rule_type(self):
        loader = MenuRuleLoader('customisation/rules/region/bangalore.json')
        rules = loader.load_from_file()
        for rule in rules:
            assert rule.rule_type is not None
            assert isinstance(rule.rule_type, MenuRuleType)

    def test_all_rules_validate(self):
        loader = MenuRuleLoader('customisation/rules/region/bangalore.json')
        rules = loader.load_from_file()
        for rule in rules:
            assert rule.validate_config() is True

    def test_load_from_dict(self):
        config = {
            "rules": [
                {"name": "test_premium", "type": "selector_frequency",
                 "selector": {"flag": "is_premium_gravy"},
                 "base_slot": "veg_gravy", "exact": 1}
            ]
        }
        loader = MenuRuleLoader()
        rules = loader.load_from_dict(config)
        assert len(rules) == 1
        assert rules[0].name == "test_premium"
        assert rules[0].rule_type == MenuRuleType.SELECTOR_FREQUENCY

    def test_unknown_rule_type_skipped(self):
        config = {"rules": [{"name": "bad", "type": "nonexistent"}]}
        loader = MenuRuleLoader()
        rules = loader.load_from_dict(config)
        assert len(rules) == 0

    def test_get_rules_by_type(self):
        loader = MenuRuleLoader('customisation/rules/region/bangalore.json')
        loader.load_from_file()
        # The broad `premium` rule (per-day + weekly cap) was retired per the
        # Bangalore rulebook (§5, rules 45-46) in favour of two slot-specific
        # exactly-one selector_frequency rules.
        assert 'premium' not in MenuRuleLoader.RULE_CLASSES
        premium_exact = [r for r in loader.get_rules_by_type('selector_frequency')
                         if r.name in ('premium_veg_gravy_exactly_one',
                                       'premium_veg_dry_exactly_one')]
        assert len(premium_exact) == 2
        assert all(r.exact == 1 for r in premium_exact)

    def test_get_enabled_rules_returns_all(self):
        loader = MenuRuleLoader('customisation/rules/region/bangalore.json')
        rules = loader.load_from_file()
        enabled = loader.get_enabled_rules()
        assert len(enabled) == len(rules)

    def test_missing_file_raises(self):
        loader = MenuRuleLoader('/nonexistent/file.json')
        with pytest.raises(FileNotFoundError):
            loader.load_from_file()

    def test_get_description(self):
        config = {"rules": [{"name": "test_coupling", "type": "coupling"}]}
        loader = MenuRuleLoader()
        rules = loader.load_from_dict(config)
        desc = rules[0].get_description()
        assert 'coupling' in desc
        assert 'test_coupling' in desc

    def test_rule_repr(self):
        config = {"rules": [{"name": "test_repr", "type": "selector_frequency",
                              "selector": {"flag": "is_premium_gravy"},
                              "base_slot": "veg_gravy", "exact": 1}]}
        loader = MenuRuleLoader()
        rules = loader.load_from_dict(config)
        r = repr(rules[0])
        assert 'SelectorFrequencyRule' in r
        assert 'test_repr' in r


class TestLoadForClient:
    """Tests for MenuRuleLoader.load_for_client()."""

    def test_missing_config_returns_generic(self, monkeypatch):
        monkeypatch.setattr(
            'src.menu_rules.menu_rule_loader.CLIENT_RULES_DIR',
            '/nonexistent/clients')
        monkeypatch.setattr(
            'src.menu_rules.menu_rule_loader.CLIENT_RULES_CONFIG_PATH',
            '/nonexistent/nope.json')
        loader = MenuRuleLoader()
        generic = [object()]  # dummy rule
        result = loader.load_for_client('Tekion', generic)
        assert result == generic

    def test_unknown_client_returns_generic(self):
        loader = MenuRuleLoader()
        generic = [object()]
        result = loader.load_for_client('UnknownClientXYZ', generic)
        assert result == generic

    def test_tekion_seed_loads_its_configured_rules(self):
        """Asserts the rule *types* present, not a count.

        A count assertion breaks every time a client gains a requirement, which
        says nothing about whether the loader works. Tekion's block grew from 3
        rules to 8 when its sheet-embedded requirements were configured.
        """
        from src.menu_rules.ingredient_ban_rule import IngredientBanRule
        from src.menu_rules.selector_frequency_rule import SelectorFrequencyRule
        from src.menu_rules.slot_day_restriction_rule import SlotDayRestrictionRule
        from src.menu_rules.slot_composition_rule import SlotCompositionRule
        loader = MenuRuleLoader()
        result = loader.load_for_client('Tekion', [])
        assert result, 'Tekion has a client_rules block; it must load'
        kinds = {type(r) for r in result}
        for expected in (IngredientBanRule, SelectorFrequencyRule,
                         SlotDayRestrictionRule, SlotCompositionRule):
            assert expected in kinds, (expected.__name__, sorted(
                k.__name__ for k in kinds))
        assert all(r.validate_config() for r in result), [
            (r.name, r.validation_errors()) for r in result
            if not r.validate_config()]

    def test_invalid_rule_is_skipped(self, tmp_path):
        _write_client(tmp_path, 'testclient', 'TestClient', [
            {"name": "bad", "type": "nonexistent_type"},
            {"name": "good", "type": "ingredient_ban", "ingredients": ["egg"]},
        ])
        from unittest.mock import patch
        with patch('src.menu_rules.menu_rule_loader.CLIENT_RULES_DIR', str(tmp_path)):
            loader = MenuRuleLoader()
            result = loader.load_for_client('TestClient', [])
        assert len(result) == 1
        assert result[0].name == 'good'

    def test_object_form_disable_and_override(self, tmp_path):
        from src.menu_rules.welcome_drink_buttermilk_rule import WelcomeDrinkButtermilkRule
        from src.menu_rules.ingredient_ban_rule import IngredientBanRule
        city = MenuRuleLoader().load_from_dict({'rules': [
            {'name': 'buttermilk_twice_weekly', 'type': 'welcome_drink_buttermilk',
             'count': 2, 'non_consecutive': True},
            {'name': 'keep_me', 'type': 'unique_items'},
            {'name': 'drop_me', 'type': 'unique_items'},
        ]})
        _write_client(tmp_path, 'acme', 'Acme', {
            "disable": ["drop_me"],
            "rules": [
                {"name": "buttermilk_twice_weekly", "type": "welcome_drink_buttermilk",
                 "count": 1, "non_consecutive": False},
                {"name": "acme_ban", "type": "ingredient_ban", "ingredients": ["egg"]},
            ],
            "constant_items": {"salad": "green salad"},
        })
        from unittest.mock import patch
        with patch('src.menu_rules.menu_rule_loader.CLIENT_RULES_DIR', str(tmp_path)):
            loader = MenuRuleLoader()
            result = loader.load_for_client('Acme', city)
            consts = loader.get_client_constant_items('Acme')
        names = [r.name for r in result]
        assert names == ['buttermilk_twice_weekly', 'keep_me', 'acme_ban']
        assert isinstance(result[0], WelcomeDrinkButtermilkRule)
        assert result[0].count == 1
        assert isinstance(result[2], IngredientBanRule)
        assert consts == {"salad": "green salad"}

    def test_legacy_list_form_still_appends(self, tmp_path):
        city = MenuRuleLoader().load_from_dict({'rules': [
            {'name': 'city_rule', 'type': 'unique_items'},
        ]})
        _write_client(tmp_path, 'legacy', 'Legacy', [
            {"name": "extra", "type": "ingredient_ban", "ingredients": ["egg"]},
        ])
        from unittest.mock import patch
        with patch('src.menu_rules.menu_rule_loader.CLIENT_RULES_DIR', str(tmp_path)):
            result = MenuRuleLoader().load_for_client('Legacy', city)
        assert [r.name for r in result] == ['city_rule', 'extra']

    def test_quince_disables_curd_raita_and_has_constants(self):
        city = MenuRuleLoader().load_for_city('bangalore')
        loader = MenuRuleLoader()
        rules = loader.load_for_client('Quince', city)
        names = [r.name for r in rules]
        assert 'curd_raita_logic' not in names
        assert len(names) == len(set(names))  # no duplicate names after merge
        consts = loader.get_client_constant_items('Quince')
        assert consts['curd_side']['friday'] == 'raita'


class TestInvalidConfigLogging:
    """The loader should log *why* a rule was dropped so admins can fix it."""

    def test_min_gt_max_per_week_logs_reason(self, caplog):
        import logging
        caplog.set_level(logging.WARNING)
        config = {
            "rules": [{
                "name": "bad_freq", "type": "selector_frequency",
                "selector": {"flag": "is_liquid_rice"},
                "min_per_week": 3, "max_per_week": 1,
            }]
        }
        loader = MenuRuleLoader()
        rules = loader.load_from_dict(config)
        assert rules == []
        joined = "\n".join(rec.message for rec in caplog.records)
        assert "bad_freq" in joined
        assert "min_per_week" in joined and "<=" in joined

    def test_invalid_premium_rule_logs_reason(self, caplog):
        import logging
        caplog.set_level(logging.WARNING)
        config = {
            "rules": [{
                "name": "bad_premium", "type": "selector_frequency",
                "selector": {"flag": "is_premium_gravy"},
                "min": 5, "max": 1,
            }]
        }
        loader = MenuRuleLoader()
        rules = loader.load_from_dict(config)
        assert rules == []
        joined = "\n".join(rec.message for rec in caplog.records)
        assert "bad_premium" in joined
        assert "min (5) must be <= max (1)" in joined


class TestCityRules:
    """Per-city rule files: resolution, extends/override/disable, fallback."""

    def test_bangalore_loads_full_ruleset(self):
        rules = MenuRuleLoader().load_for_city('Bangalore')
        assert len(rules) == _CITY_RULE_COUNT
        assert all(r.validate_config() for r in rules)

    def test_city_name_is_case_insensitive(self):
        assert len(MenuRuleLoader().load_for_city('bangalore')) == _CITY_RULE_COUNT

    # Chennai left this list once it became standalone, and NCR once it grew
    # its own south-bread cadence rules. hyderabad.json is still a bare
    # extends-bangalore stub.
    @pytest.mark.parametrize('city', ['Hyderabad'])
    def test_city_without_its_own_rules_inherits_bangalore(self, city):
        # These files extend bangalore with no overrides yet → same ruleset.
        assert len(MenuRuleLoader().load_for_city(city)) == _CITY_RULE_COUNT

    def test_ncr_extends_bangalore_and_adds_its_own(self):
        """NCR inherits every Bangalore rule and adds its own five.

        Asserted by name rather than by count: the point of `extends` is that
        nothing is silently dropped, and a count check cannot tell an added rule
        from a replaced one.

        The three sambar rules are the owner's "sambar can repeat only in NCR".
        They live here rather than in `REPEATABLE_ITEM_BASES` because that set
        is ontology-wide and would grant the exemption in Chennai and Bangalore
        too; a city ruleset is the scope that means "only in NCR". One per slot
        because `repeatable_items` takes a single `base_slot` and a sambar
        reaches a plate through three — the station and both combinations.
        """
        loader = MenuRuleLoader()
        parent = {r.name for r in loader.load_for_city('Bangalore')}
        ncr = {r.name for r in loader.load_for_city('NCR')}
        assert parent - ncr == set(), f'NCR lost inherited rules: {parent - ncr}'
        assert ncr - parent == {
            'ncr_south_bread_cadence', 'ncr_south_bread_weekly_max',
            'sambar_is_a_staple', 'sambar_is_a_staple_dal_sambar',
            'sambar_is_a_staple_sambar_rasam',
        }, ncr - parent
        assert all(r.validate_config() for r in loader.load_for_city('NCR'))

    @pytest.mark.parametrize('city', ['Pune', 'Chennai'])
    def test_cities_with_their_own_ruleset_are_standalone(self, city):
        """Both have their own list and must not be Bangalore's. Chennai's is
        standalone for a different reason than Pune's: not a rival rulebook but
        an item list that leaves a third of Bangalore's selectors matching
        nothing — every welcome-drink rule among them."""
        raw = json.load(open(f'customisation/rules/region/{city.lower()}.json'))
        assert 'extends' not in raw
        rules = MenuRuleLoader().load_for_city(city)
        assert 0 < len(rules) < _CITY_RULE_COUNT
        assert all(r.validate_config() for r in rules), [
            r.name for r in rules if not r.validate_config()]

    def test_pune_is_standalone_not_a_bangalore_extension(self):
        """Pune has its own rulebook, so its ruleset must NOT be Bangalore's.

        Pinned because pune.json used to be an extends-bangalore stub, and the
        two rulebooks genuinely disagree — Bangalore mandates exactly one
        premium gravy a week, Pune caps it at one.
        """
        rules = MenuRuleLoader().load_for_city('Pune')
        assert 0 < len(rules) < _CITY_RULE_COUNT
        assert all(r.validate_config() for r in rules), [
            r.name for r in rules if not r.validate_config()
        ]
        names = {r.name for r in rules}
        # Bangalore-only rules that must not leak in.
        assert 'nonveg_biryani_once_per_week' not in names
        assert 'premium_veg_gravy_exactly_one' not in names
        # Pune-specific rules that must be there.
        assert 'colour_three_distinct_max_two_alike' in names
        assert 'plain_chapati_may_repeat' in names

    def test_unknown_or_blank_city_falls_back_to_default(self):
        assert len(MenuRuleLoader().load_for_city('Atlantis')) == _CITY_RULE_COUNT
        assert len(MenuRuleLoader().load_for_city(None)) == _CITY_RULE_COUNT

    def test_extends_override_and_disable(self, tmp_path):
        (tmp_path / 'bangalore.json').write_text(json.dumps({'rules': [
            {'name': 'a', 'type': 'coupling'},
            {'name': 'b', 'type': 'unique_items'},
        ]}))
        (tmp_path / 'pune.json').write_text(json.dumps({
            'extends': 'bangalore', 'disable': ['b'],
            'rules': [{'name': 'c', 'type': 'curd_side'}],
        }))
        rules = MenuRuleLoader().load_for_city('pune', cities_dir=str(tmp_path))
        names = [r.name for r in rules]
        assert names == ['a', 'c']  # b disabled, c appended, bangalore order kept

    def test_child_overrides_parent_by_name(self, tmp_path):
        (tmp_path / 'bangalore.json').write_text(json.dumps({'rules': [
            {'name': 'cap', 'type': 'selector_frequency',
             'selector': {'flag': 'is_pulao'}, 'max': 1},
        ]}))
        (tmp_path / 'pune.json').write_text(json.dumps({
            'extends': 'bangalore',
            'rules': [{'name': 'cap', 'type': 'selector_frequency',
                       'selector': {'flag': 'is_pulao'}, 'max': 3}],
        }))
        rules = MenuRuleLoader().load_for_city('pune', cities_dir=str(tmp_path))
        assert len(rules) == 1 and rules[0].max == 3  # child's max wins

    def test_circular_extends_raises(self, tmp_path):
        import pytest as _pytest
        (tmp_path / 'a.json').write_text(json.dumps({'extends': 'b', 'rules': []}))
        (tmp_path / 'b.json').write_text(json.dumps({'extends': 'a', 'rules': []}))
        with _pytest.raises(ValueError, match='circular'):
            MenuRuleLoader().load_for_city('a', cities_dir=str(tmp_path))


class TestPerClientRuleFiles:
    """One file per client (`customisation/rules/client/<slug>.json`).

    The single `client_rules.json` had grown to 2,453 lines across 36 clients,
    so every client edit touched the same document. The loader now reads the
    directory and falls back to the single file only when the directory is
    absent, so an un-migrated deployment still works.
    """

    def test_every_live_client_has_its_own_file(self):
        from pathlib import Path
        from src.menu_rules.menu_rule_loader import CLIENT_RULES_DIR
        files = sorted(Path(CLIENT_RULES_DIR).glob('*.json'))
        assert files, 'no per-client rule files found'
        blob = MenuRuleLoader._read_client_blob()
        assert len(blob) == len(files), (
            f'{len(files)} files but {len(blob)} clients — a file holding two '
            f'clients, or an empty one')

    def test_each_file_holds_exactly_one_client(self):
        from pathlib import Path
        from src.menu_rules.menu_rule_loader import CLIENT_RULES_DIR
        for path in sorted(Path(CLIENT_RULES_DIR).glob('*.json')):
            blob = json.loads(path.read_text())
            assert isinstance(blob, dict), f'{path.name}: not an object'
            assert len(blob) == 1, (
                f'{path.name} holds {len(blob)} clients; one file per client')

    def test_a_client_defined_twice_is_an_error(self, tmp_path):
        """Silent last-one-wins is the same class of bug as a name typo: the
        rules load as something nobody wrote, and neither file's diff shows it."""
        _write_client(tmp_path, 'a', 'Duplicated', {'rules': []})
        _write_client(tmp_path, 'b', 'Duplicated', {'rules': []})
        from unittest.mock import patch
        with patch('src.menu_rules.menu_rule_loader.CLIENT_RULES_DIR', str(tmp_path)):
            with pytest.raises(ValueError, match='more than one file'):
                MenuRuleLoader._read_client_blob()

    def test_the_filename_is_cosmetic_only(self, tmp_path):
        """A name that cannot be a filename must still resolve."""
        _write_client(tmp_path, 'whatever', 'ToastTab CHN', {
            'rules': [{'name': 'x', 'type': 'ingredient_ban',
                       'ingredients': ['egg']}]})
        from unittest.mock import patch
        with patch('src.menu_rules.menu_rule_loader.CLIENT_RULES_DIR', str(tmp_path)):
            got = MenuRuleLoader().load_for_client('ToastTab CHN', [])
        assert [r.name for r in got] == ['x']

    def test_a_malformed_file_does_not_take_the_others_down(self, tmp_path):
        (tmp_path / 'broken.json').write_text('{not json')
        _write_client(tmp_path, 'good', 'Good', {
            'rules': [{'name': 'ok', 'type': 'ingredient_ban',
                       'ingredients': ['egg']}]})
        from unittest.mock import patch
        with patch('src.menu_rules.menu_rule_loader.CLIENT_RULES_DIR', str(tmp_path)):
            got = MenuRuleLoader().load_for_client('Good', [])
        assert [r.name for r in got] == ['ok']

    def test_the_legacy_single_file_is_still_read_without_a_directory(self, tmp_path):
        cfg = tmp_path / 'client_rules.json'
        cfg.write_text(json.dumps({'Solo': {'rules': [
            {'name': 'legacy', 'type': 'ingredient_ban', 'ingredients': ['egg']}]}}))
        from unittest.mock import patch
        with patch('src.menu_rules.menu_rule_loader.CLIENT_RULES_DIR',
                   str(tmp_path / 'no_such_dir')), \
             patch('src.menu_rules.menu_rule_loader.CLIENT_RULES_CONFIG_PATH', str(cfg)):
            got = MenuRuleLoader().load_for_client('Solo', [])
        assert [r.name for r in got] == ['legacy']
