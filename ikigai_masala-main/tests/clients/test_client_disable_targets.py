"""A client's `disable` must name a rule that client's city actually has.

`load_for_client()` drops a city rule whose `name` appears in the client's
`disable` list. A name that matches nothing is dropped silently — same shape as
the `clients.name` mismatch note 9 describes, and it fails the same way: the
config reads as though a rule were switched off, `/diagnose` reports clean, and
a plausible plan comes back.

It bit once already. Tekion CHN was written by re-keying Tekion BLR's block to
the Chennai site, and BLR's `disable: ["deep_fried_coupling"]` came across with
it. `deep_fried_coupling` is a **Bangalore** rule; Chennai's ruleset is
standalone rather than an `extends`, so it has no coupling rule at all. That one
was inert in the harmless direction — nothing was left running that should have
been off — but the next copy need not be, and the file claimed something untrue
either way.

`use.ref` is checked here too, for the same reason: a ref naming no component in
`rule_library.json` contributes no rule and says nothing about it.
"""

from __future__ import annotations

import ast
import inspect
import json
from functools import lru_cache
from pathlib import Path

import pytest

from src.constants import BASE_SLOT_NAMES, CONST_SLOTS
from src.history.history_manager import MEALS
from src.menu_rules.menu_rule_loader import MenuRuleLoader
from tests.client_fixtures import CLIENTS as CLIENT_ROWS

ROOT = Path(__file__).resolve().parents[2]
CLIENT_DIR = ROOT / "customisation" / "rules" / "client"
RULE_LIBRARY = ROOT / "customisation" / "rules" / "common" / "rule_library.json"
CITY_DIR = ROOT / "customisation" / "rules" / "region"

DEFAULT_CITY = "bangalore"


def _city_of(name: str):
    for row in CLIENT_ROWS:
        if row.get("name") == name:
            return (row.get("city") or DEFAULT_CITY).strip().lower()
    return None


def _blocks(blk):
    """(label, block) for the client-level entry and each per-counter one."""
    yield "", blk
    for cname, cblk in (blk.get("counters") or {}).items():
        if isinstance(cblk, dict):
            yield f" / {cname}", cblk


def _client_entries():
    for path in sorted(CLIENT_DIR.glob("*.json")):
        blob = json.loads(path.read_text(encoding="utf-8"))
        for client, blk in blob.items():
            if client.startswith("_") or not isinstance(blk, dict):
                continue
            yield path.name, client, blk


@pytest.fixture(scope="module")
def city_rule_names():
    loader = MenuRuleLoader()
    cache = {}

    def names(city: str):
        if city not in cache:
            cache[city] = {r.name for r in loader.load_for_city(city)}
        return cache[city]

    return names


class TestEveryDisableNamesARealRule:
    def test_no_client_disables_a_rule_its_city_does_not_have(self, city_rule_names):
        dead = []
        for fname, client, blk in _client_entries():
            city = _city_of(client)
            if city is None:      # covered by its own test below
                continue
            known = city_rule_names(city)
            for label, block in _blocks(blk):
                for target in (block.get("disable") or []):
                    if target not in known:
                        dead.append(f"{fname}: {client}{label} disables "
                                    f"{target!r}, which no {city} rule is named")
        assert dead == [], "\n".join(dead)

    def test_every_client_file_key_matches_a_real_client(self):
        """The lookup is exact-match with no normalisation, so a key that names
        no row in `clients` loads every rule in the block as zero (note 9)."""
        unknown = [f"{fname}: {client!r}"
                   for fname, client, _blk in _client_entries()
                   if _city_of(client) is None]
        assert unknown == [], "\n".join(unknown)

    def test_the_guard_catches_a_planted_dead_disable(self, city_rule_names):
        """Otherwise this passes whether or not it is looking at anything."""
        known = city_rule_names("chennai")
        assert "deep_fried_coupling" not in known
        assert "no_such_rule_anywhere" not in known

    def test_it_still_recognises_a_real_one(self, city_rule_names):
        """The counter-case: the rule Tekion BLR disables does exist in its own
        city, so the check is not simply rejecting everything."""
        assert "deep_fried_coupling" in city_rule_names("bangalore")


class TestEveryUseRefNamesARealComponent:
    def test_no_client_references_a_missing_library_component(self):
        library = json.loads(RULE_LIBRARY.read_text(encoding="utf-8"))
        refs = set(library.get("components", library))
        assert refs, "rule_library.json has no components to check against"

        missing = []
        for fname, client, blk in _client_entries():
            for label, block in _blocks(blk):
                for spec in (block.get("use") or []):
                    ref = (spec or {}).get("ref")
                    if ref not in refs:
                        missing.append(f"{fname}: {client}{label} uses "
                                       f"{ref!r}, which rule_library.json "
                                       f"does not define")
        assert missing == [], "\n".join(missing)


class TestEveryClientRuleActuallyBuilds:
    """A rule that fails to build or validate is dropped and the plan is served.

    `load_for_client` calls `_create_rule` and `validate_config()` per rule and,
    on a failure, logs a warning and moves on — so an unknown `type`, a
    misspelled field or an out-of-range number costs the client that rule while
    `/plan` still answers 200 and `/diagnose` still reports clean. It is the
    same failure SHAPE as the two guards above (a config that reads as though it
    says something and says nothing), and the log line is the only trace, on a
    server nobody is tailing.

    The per-city rulesets already have this check — `test_pune_rules.py` and
    `test_chennai_rules.py` each assert every rule in their file validates — and
    the 36 per-client files had none, which is where the untested rules are:
    a city ruleset is written once and reviewed, a client block is written per
    site and copied between them.
    """

    def _built(self, client, blk):
        """Every rule the loader ends up with for this client, per counter."""
        loader = MenuRuleLoader()
        city = _city_of(client) or DEFAULT_CITY
        generic = loader.load_for_city(city)
        out = [("", loader.load_for_client(client, generic))]
        for cname in (blk.get("counters") or {}):
            out.append((f" / {cname}",
                        loader.load_for_client(client, generic, cname)))
        return out

    def test_every_rule_in_every_client_file_validates(self):
        bad = []
        for fname, client, blk in _client_entries():
            for label, rules in self._built(client, blk):
                for rule in rules:
                    if not rule.validate_config():
                        errs = "; ".join(rule.validation_errors() or
                                         ["validate_config() returned False"])
                        bad.append(f"{fname}: {client}{label} → "
                                   f"{getattr(rule, 'name', '?')}: {errs}")
        assert bad == [], "\n".join(bad)

    def test_every_declared_rule_survives_the_merge(self):
        """The other half: validating is not the same as being THERE.

        A rule dropped by `_create_rule` raising never reaches the list above,
        so it would pass that test by being absent. Count what each block
        declares against what comes back named.
        """
        missing = []
        for fname, client, blk in _client_entries():
            built = {getattr(r, "name", None)
                     for _label, rules in self._built(client, blk)
                     for r in rules}
            for label, block in _blocks(blk):
                for spec in (block.get("rules") or []):
                    name = (spec or {}).get("name")
                    if name and name not in built:
                        missing.append(f"{fname}: {client}{label} declares "
                                       f"{name!r}, which the loader did not "
                                       f"return")
        assert missing == [], "\n".join(missing)

    def test_the_guard_catches_a_planted_bad_rule(self):
        """Otherwise it passes whether or not it is looking at anything."""
        loader = MenuRuleLoader()
        rule = loader._create_rule({
            "name": "planted", "type": "selector_frequency",
            "selector": {"flag": "is_x"}, "max": -1,
        })
        assert rule is None or not rule.validate_config()


# Rule keys read outside the rule's own class: the loader reads `type`, and
# solve_inputs reads `meals` to pick each service's rules.
READ_OUTSIDE_THE_RULE = frozenset({"type", "meals"})
SLOT_KEYS = ("base_slot", "base_slot_a", "base_slot_b", "when_slot", "then_slot")
SLOTS = frozenset(BASE_SLOT_NAMES) | frozenset(CONST_SLOTS)


@lru_cache(maxsize=None)
def _words_in_code(rule_cls):
    """Every string literal in the modules that define *rule_cls* and its bases.

    An option a rule reads is spelled out somewhere in that code, so a key that
    appears nowhere there is a typo or an option no rule has."""
    words = set(READ_OUTSIDE_THE_RULE)
    for klass in rule_cls.__mro__[:-1]:
        tree = ast.parse(inspect.getsource(inspect.getmodule(klass)))
        words |= {n.value for n in ast.walk(tree)
                  if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    return frozenset(words)


def _listed(value):
    return [value] if isinstance(value, str) else list(value or [])


def _rule_problems(cfg):
    """What in one rule dict the app would silently not do as written."""
    rule_cls = MenuRuleLoader.RULE_CLASSES.get(str(cfg.get("type", "")).lower())
    if rule_cls is None:
        return []    # an unknown type is TestEveryClientRuleActuallyBuilds' job
    known = _words_in_code(rule_cls)
    out = [f"unknown option {k!r}" for k in cfg
           if not str(k).startswith("_") and k not in known]
    out += [f"{key} {s!r} is not a category" for key in SLOT_KEYS
            for s in _listed(cfg.get(key)) if s not in SLOTS]
    # normalize_meal() reads an unknown meal as lunch, not as an error.
    out += [f"meal {m!r} is not one of {list(MEALS)}"
            for m in _listed(cfg.get("meals"))
            if str(m).strip().lower() not in MEALS]
    return out


def _city_dicts(city):
    path = CITY_DIR / f"{city}.json"
    if not path.exists():
        path = CITY_DIR / f"{DEFAULT_CITY}.json"
    return MenuRuleLoader()._resolve_rule_dicts(path, set())


class TestEveryRuleOptionIsReal:
    """A misspelled option is read as "not set", and a misspelled meal as lunch.

    `"max_per_weeek": 1` builds and validates (the rule just has no weekly
    cap), so the two classes above pass it, and so does every plan. This checks
    each rule as the app merges it: each city file on its own, and each client
    (and each of its counters) over its city."""

    @pytest.mark.parametrize("path", sorted(CITY_DIR.glob("*.json")),
                             ids=lambda p: p.stem)
    def test_every_city_rule_says_something_real(self, path):
        bad = [f"{cfg.get('name')}: {p}"
               for cfg in MenuRuleLoader()._resolve_rule_dicts(path, set())
               for p in _rule_problems(cfg)]
        assert bad == [], "\n".join(bad)

    def test_every_client_rule_says_something_real(self):
        loader = MenuRuleLoader()
        bad = []
        for fname, client, blk in _client_entries():
            city = _city_dicts(_city_of(client) or DEFAULT_CITY)
            for counter in [None, *(blk.get("counters") or {})]:
                parsed = loader._parse_client_block(blk, counter)
                own = {r.get("name") for r in parsed["rules"]}
                for cfg in loader._merge_rule_dicts(city, parsed["rules"],
                                                    parsed["disable"]):
                    if cfg.get("name") in own:     # city rules are checked above
                        bad += [f"{fname}: {client} → {cfg.get('name')}: {p}"
                                for p in _rule_problems(cfg)]
        assert sorted(set(bad)) == [], "\n".join(sorted(set(bad)))

    def test_every_common_rule_says_something_real(self):
        bad = [f"{name}: {p}" for name, comp in _common_rules()
               for p in _rule_problems(comp)]
        assert bad == [], "\n".join(bad)

    def test_the_guard_catches_a_planted_typo(self):
        """Otherwise it passes whether or not it is looking at anything."""
        assert _rule_problems({
            "name": "planted", "type": "selector_frequency", "selector": {},
            "base_slot": "veg_dyr", "max_per_weeek": 1, "meals": ["dinnr"],
        }) == ["unknown option 'max_per_weeek'",
               "base_slot 'veg_dyr' is not a category",
               "meal 'dinnr' is not one of ['breakfast', 'lunch', 'snacks', 'dinner']"]

    def test_it_still_passes_a_correct_rule(self):
        assert _rule_problems({
            "name": "fine", "type": "selector_frequency", "selector": {},
            "base_slot": ["veg_dry", "veg_gravy"], "max_per_week": 1,
            "meals": ["lunch", "dinner"], "_comment": "notes are ignored",
        }) == []


def _common_rules():
    library = json.loads(RULE_LIBRARY.read_text(encoding="utf-8"))
    return [(name, comp) for name, comp in library.items()
            if not name.startswith("_") and isinstance(comp, dict)]


def _body(rule):
    """What a rule says: everything but its name and its `_` notes."""
    return json.dumps({k: v for k, v in rule.items()
                       if k != "name" and not str(k).startswith("_")},
                      sort_keys=True)


#: The keys that say HOW MUCH, not WHAT: two rules equal apart from these are
#: one rule written twice.
LIMIT_KEYS = frozenset({
    "max", "min", "exact", "max_per_week", "min_per_week", "daily_max",
    "daily_min", "non_consecutive", "cooldown_days", "window_days", "priority",
    "min_days_between", "at_least_once_per_window", "max_share", "min_distinct",
    "gap_days", "count"})


def _same_rule_twice(rules):
    """`a = b` for each rule that (where, rule) pairs hold more than once."""
    seen = {}
    for where, rule in rules:
        seen.setdefault(_body(rule), []).append(where)
    return [" = ".join(w) for w in seen.values() if len(w) > 1]


class TestEachRuleIsWrittenOnce:
    """A rule lives in one place: rules/region, rules/common or rules/client.

    Two clients that need the same rule `use` one copy from common, and a client
    never restates a rule its region already gives it: a second copy is a place
    for the two to drift apart, and a copy under another name runs twice.
    Region files are each a whole ruleset (Pune and Chennai do not extend
    Bangalore), so one rule in two region files is expected."""

    def test_no_rule_is_written_twice_across_common_and_client_files(self):
        written = [(f"common: {name}", comp) for name, comp in _common_rules()]
        written += [(f"{fname}: {client}{label} → {rule.get('name')}", rule)
                    for fname, client, blk in _client_entries()
                    for label, block in _blocks(blk)
                    for rule in (block.get("rules") or [])]
        dupes = _same_rule_twice(written)
        assert dupes == [], "\n".join(dupes)

    def test_no_client_gets_the_same_rule_twice(self):
        loader = MenuRuleLoader()
        dupes = []
        for fname, client, blk in _client_entries():
            city = _city_dicts(_city_of(client) or DEFAULT_CITY)
            for counter in [None, *(blk.get("counters") or {})]:
                parsed = loader._parse_client_block(blk, counter)
                merged = loader._merge_rule_dicts(city, parsed["rules"],
                                                  parsed["disable"])
                dupes += [f"{fname}: {client} gets {d}" for d in
                          _same_rule_twice((r.get("name"), r) for r in merged)]
        assert sorted(set(dupes)) == [], "\n".join(sorted(set(dupes)))

    def test_no_client_gets_two_rules_on_the_same_dishes(self):
        """Same type, dishes, slot and days, different limits: say it in one
        rule. A client that wants a tighter limit than its region overrides the
        region's rule by name (`max_per_week: null` drops the inherited cap)."""
        loader = MenuRuleLoader()
        twice = []
        for fname, client, blk in _client_entries():
            city = _city_dicts(_city_of(client) or DEFAULT_CITY)
            for counter in [None, *(blk.get("counters") or {})]:
                parsed = loader._parse_client_block(blk, counter)
                merged = loader._merge_rule_dicts(city, parsed["rules"],
                                                  parsed["disable"])
                twice += [f"{fname}: {client} gets {d}" for d in _same_rule_twice(
                    (r.get("name"), {k: v for k, v in r.items() if k not in LIMIT_KEYS})
                    for r in merged)]
        assert sorted(set(twice)) == [], "\n".join(sorted(set(twice)))

    def test_the_guard_catches_a_planted_copy(self):
        """Otherwise it passes whether or not it is looking at anything."""
        rule = {"type": "ingredient_ban", "ingredients": ["mushroom"]}
        assert _same_rule_twice([("a", {**rule, "name": "x", "_comment": "1"}),
                                 ("b", {**rule, "name": "y"}),
                                 ("c", {**rule, "ingredients": ["onion"]})]) == ["a = b"]
