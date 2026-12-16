"""Corning Chakan (Pune): the client's stated guidelines, against a real week.

Three of these rules were wrong in a way no unit test would have shown, and
each failure mode is why this file solves a real menu rather than asserting on
config:

  * **a cap written where a floor was asked for.** "Sprouts gravy at least
    twice a week" was configured `max_per_week: 2`. A cap is satisfied by
    serving none, so the requirement read as enforced and was not;
  * **a floor written where a cap was asked for.** "Only two leafy-based
    dishes per week" carried `min: 2`, which forces two every week;
  * **a selector that matched almost nothing.** The 15-day biryani window
    selected `is_biryani_item`, which is set on 3 of the 15 biryanis in Pune's
    rice pool, and a backward-looking window cannot see the week it is
    planning. Both halves missing, a real week served a biryani on the
    Thursday and the Saturday while the rule reported zero.

The last one is the shape this repo keeps paying for: a rule that loads,
validates, and constrains nothing.
"""

from __future__ import annotations

import datetime as dt
import json
import re

import pandas as pd
import pytest

from src.ontology import repository

CLIENT = 'Corning Chakan'
BODY = {'client_name': CLIENT, 'start_date': '2026-11-02', 'num_days': 7,
        'time_limit_seconds': 40}


@pytest.fixture(scope='module')
def pune():
    df, _ = repository.menu_data('Pune')
    df = df.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    return df


@pytest.fixture
def week(fake_supabase):
    """One real seven-day plan, solved once and read by every test below."""
    from api.app import app
    from tests.client_fixtures import CLIENTS
    fake_supabase.seed('clients', [dict(next(c for c in CLIENTS if c['name'] == CLIENT))])
    app.config['TESTING'] = True
    with app.test_client() as c:
        resp = c.post('/api/v1/plan', json=BODY)
    assert resp.status_code == 200, resp.get_json()
    solution = resp.get_json()['solution']
    return {iso: {s: v['item_base'] for s, v in day['items'].items()}
            for iso, day in solution.items()}


def _slot(week, slot):
    return {iso: str(row.get(slot) or '').lower() for iso, row in week.items()}


def _weekday(iso):
    return dt.date.fromisoformat(iso).strftime('%a').lower()


def test_sprouts_gravy_no_more_than_twice(week):
    """Rulebook Lunch/Dinner 3: 'Sprouts not to be served (gravy) for more than
    02 days in a week.' A CEILING and nothing else.

    There was a `test_sprouts_gravy_at_least_twice` here, pinning a `min: 2`
    that forced two every week. It came from an earlier instruction worded
    'sprouts gravy at least twice a week'; the client has since confirmed the
    rulebook wording governs, so the floor is gone and a week with one or none
    is compliant. The file docstring's first bullet still stands as history —
    a cap WAS once written where a floor was asked for — but the requirement
    it describes is no longer the live one.
    """
    n = sum(1 for s in ('veg_dry', 'veg_gravy') for g in _slot(week, s).values()
            if 'sprout' in g or 'matki' in g)    # owner, 9 Dec: dry or gravy
    assert n <= 2, f'sprouts served {n} times, the cap is two'


def test_aloo_is_a_dry_never_a_gravy(week, pune):
    """Owner, 9 Dec: 'aloo in dry and not in gravy', once a week."""
    potato = set(pune.loc[pune['key_ingredient'] == 'potato', 'item'])
    is_aloo = lambda d: d in potato or any(w in d for w in ('aloo', 'batata', 'potato'))
    assert not [g for g in _slot(week, 'veg_gravy').values() if is_aloo(g)]
    assert sum(is_aloo(d) for d in _slot(week, 'veg_dry').values()) == 1


def test_baby_potato_is_aloo(pune):
    """Owner, 16 Dec: baby potato is aloo too, so the dum aloo and baby aloo
    gravies the 21 Dec plan served are held to the aloo rules."""
    from src.menu_rules.selector_frequency_rule import SelectorFrequencyRule
    for name in ('corning_chakan_aloo_once_a_week', 'corning_chakan_aloo_dry_not_gravy'):
        rule = SelectorFrequencyRule(_rule(name))
        for dish in ('baby_aloo_hyderabadi', 'dum_aloo_banarasi', 'dum_aloo_kashmiri', 'dum_aloo'):
            assert rule._row_matches(pune[pune['item'] == dish].iloc[0]), (name, dish)


def test_at_most_two_leafy_veg_dry(week, pune):
    leafy = {str(i).lower() for i, v in zip(pune['item'], pune['is_leafy_based_dish'])
             if pd.to_numeric(v, errors='coerce') == 1}
    assert sum(1 for d in _slot(week, 'veg_dry').values() if d in leafy) <= 2


def test_at_most_one_biryani_in_the_week(week):
    """By NAME, not by the flag: `is_biryani_item` is set on 3 of the 15
    biryanis in Pune's rice pool, so a flag-only assertion here would pass
    while two biryanis sat in the menu."""
    n = sum(1 for r in _slot(week, 'rice').values() if 'biryani' in r or 'biriyani' in r)
    assert n <= 1, f'{n} biryanis in one week'


def test_soup_only_on_tuesday_thursday_saturday_sunday(week):
    for iso, soup in _slot(week, 'soup').items():
        if soup:
            assert _weekday(iso) in {'tue', 'thu', 'sat', 'sun'}, (iso, soup)


def test_sweets_only_on_monday_wednesday_friday(week):
    for iso, sweet in _slot(week, 'dessert').items():
        if sweet:
            assert _weekday(iso) in {'mon', 'wed', 'fri'}, (iso, sweet)


def test_every_day_carries_a_soup_or_a_sweet_but_not_both(week):
    """'Sweet and soup on alternate days' is not a rule of its own — it is
    what the two day-restrictions produce, and this is the assertion that
    says so."""
    soups, sweets = _slot(week, 'soup'), _slot(week, 'dessert')
    for iso in week:
        assert bool(soups[iso]) != bool(sweets[iso]), (iso, soups[iso], sweets[iso])


def test_no_liquid_sweets(week, pune):
    liquid = {str(i).lower() for i, v, s in zip(pune['item'], pune['is_liquid_dessert'], pune['sub_category'])
              if pd.to_numeric(v, errors='coerce') == 1 or s == 'payasam_/_kheer'}
    assert not [d for d in _slot(week, 'dessert').values() if d in liquid]


def test_the_ban_reaches_every_kheer_and_payasam(pune):
    """Owner, 23 Nov: no kheer or payasam. Three payasams are not flagged
    liquid, so a flag-only ban let them through."""
    import json
    from src.menu_rules.selector_frequency_rule import SelectorFrequencyRule as S
    rules = json.load(open('customisation/rules/client/corning_chakan.json', encoding='utf-8'))[CLIENT]['rules']
    sel = S._parse_matcher(next(r for r in rules if r['name'] == 'corning_chakan_no_liquid_sweets')['selector'])
    desserts = pune[pune['course_type'].astype(str).str.lower() == 'dessert']
    kheers = desserts[desserts['item'].str.contains('kheer|payas|phirni|firni', case=False)]
    assert len(kheers) >= 20 and {'daliya_payasum', 'gulkand_firni'} <= set(kheers['item'])
    assert [i for i, row in zip(kheers['item'], kheers.to_dict('records')) if not S._matches(row, sel)] == []


def test_salad_and_dressing_follow_the_sheet_by_weekday(week):
    """'Corning Menu option.xlsx' (owner, 23 Nov). Thursday is the chaat day:
    no salad or dressing."""
    salad, dressing = _slot(week, 'salad'), _slot(week, 'dressing')
    by_day = {_weekday(iso): (salad[iso], dressing[iso]) for iso in week}
    assert by_day['mon'][0].startswith('iceberg lettuce, cottage cheese')
    assert by_day['wed'][0].startswith('iceberg lettuce, soya chunks')
    assert by_day['sun'][0].endswith('roasted sweet potatoes')
    assert by_day['sat'][1].startswith('herby lemon vinaigrette')
    assert by_day['tue'][1] == by_day['fri'][1] == by_day['sun'][1] != by_day['mon'][1]
    assert by_day['thu'] == ('', '')


def test_a_chaat_day_has_no_salad_or_dressing_even_when_ticked(fake_supabase):
    """Owner, 24 Nov: on a day chaat is served, salad and dressing are blank.
    With the Salad and Dressing categories ticked on the counter, the solver
    would otherwise fill Thursday's salad from the list and stamp the
    default dressing text."""
    from api.app import app
    from tests.client_fixtures import CLIENTS
    client = json.loads(json.dumps(next(c for c in CLIENTS if c['name'] == CLIENT)))
    counter = client['counters'][0]
    counter['categories'] += ['salad', 'dressing']
    counter['slot_counts']['salad'] = 1
    fake_supabase.seed('clients', [client])
    app.config['TESTING'] = True
    with app.test_client() as c:
        resp = c.post('/api/v1/plan', json=BODY)
    assert resp.status_code == 200, resp.get_json()
    week = {iso: {s: v['item_base'] for s, v in day['items'].items()}
            for iso, day in resp.get_json()['solution'].items()}
    starter, salad, dressing = (_slot(week, s) for s in ('starter', 'salad', 'dressing'))
    chaat_days = [iso for iso in week if starter[iso]]
    assert chaat_days, starter
    for iso in chaat_days:
        assert (salad[iso], dressing[iso]) == ('', ''), (iso, salad[iso], dressing[iso])
    assert all(salad[iso] and dressing[iso] for iso in week if iso not in chaat_days)


def test_the_preferred_dishes_lead(week):
    """Owner, 23 Nov ('Preffered items') and 9 Dec ('daily menu options'):
    every day but Wednesday is built from the list wherever the rules allow.
    At HIGH a real week fills 28 of 29 cells (the odd one: the khichdi the
    15-day cadence asks for, which the list has none of)."""
    pref = {s['item'] for s in _rule('corning_chakan_preferred_dishes')['selector']['any_of']}
    cells = [d for iso, day in week.items() if _weekday(iso) != 'wed'    # fixed theme menu
             for s, d in day.items()
             if s.split('__')[0] in ('veg_dry', 'veg_gravy', 'dessert', 'soup', 'dal', 'rice')]
    assert sum(d in pref for d in cells) >= 0.9 * len(cells), cells


def _rule(name):
    rules = json.load(open('customisation/rules/client/corning_chakan.json', encoding='utf-8'))[CLIENT]['rules']
    return next(r for r in rules if r['name'] == name)


SESSIONS = {'breakfast': ('breakfast_main', 3, 'corning_chakan_breakfast_sides_follow_the_main'),
            'snacks': ('snack', 2, 'corning_chakan_snack_sides_follow_the_snack')}


@pytest.fixture(params=sorted(SESSIONS))
def session_week(request, fake_supabase):
    """A week of breakfast or evening snacks, on the counters the owner sets up:
    the main row and an Accompaniments row, every day a 'mix' theme."""
    return _session_plan(fake_supabase, request.param, BODY)


def test_a_fortnight_of_breakfast_has_fourteen_different_mains(fake_supabase):
    """25 Nov: past 7 days breakfast was infeasible. Plain curd in the
    Accompaniments row read as a staple, so every other side stayed once per
    plan and only 7 mains could ever be accompanied."""
    _assert_sheet_combos(*_session_plan(
        fake_supabase, 'breakfast', {**BODY, 'start_date': '2026-12-01', 'num_days': 14}), days=14)


@pytest.mark.parametrize('meal', sorted(SESSIONS))
def test_two_fortnights_of_mains_never_repeat_in_a_week_or_cycle(fake_supabase, meal):
    """Owner, 25 Nov: a main may repeat once the list runs out, but never the
    same type on consecutive days, never the same dish within a week (across
    two plans too), and the next round not in the same order as the last."""
    main = SESSIONS[meal][0]
    body = {**BODY, 'num_days': 14}
    _, first = _session_plan(fake_supabase, meal, {**body, 'start_date': '2026-12-01'})
    fake_supabase.seed('menu_history', [
        {'client_name': CLIENT, 'service_date': iso, 'meal': meal, 'menu': day, 'region': None}
        for iso, day in first.items()])
    _, second = _session_plan(fake_supabase, meal, {**body, 'start_date': '2026-12-15'})
    seq = [day[main] for _, day in sorted({**first, **second}.items())]
    rows = repository.all_rows('Pune')
    kind = dict(zip(rows['item'], rows['sub_category']))
    base = dict(zip(rows['item'], rows['key_ingredient']))
    for i, dish in enumerate(seq):
        assert dish not in seq[i + 1:i + 7], (i, dish)               # not twice in 7 days
        if i:   # nor the same type or key ingredient as yesterday (sabudana, 25 Nov)
            assert kind[dish] != kind[seq[i - 1]], (i, seq[i - 1], dish)
            assert base[dish] != base[seq[i - 1]], (i, seq[i - 1], dish)
    # Not the same order: across both plans, no dish follows the same dish twice.
    pairs = list(zip(seq, seq[1:]))
    assert len(pairs) == len(set(pairs)), seq


def test_curd_and_raita_cycle_through_the_whole_row(fake_supabase):
    """Owner, 16 Dec: "curd and raita can cycle after 1 cycle, no frequency".
    Every dish of the Curd / Raita row, plain curd too, comes once before any
    comes back. Only the owner's seasonal list may hold one back (pineapple,
    Dec–Jan), since the plain `curd` staple has been taken off the row."""
    from api.app import app
    from src.seasonal.bans import bans_for
    from tests.client_fixtures import CLIENTS
    base = json.loads(json.dumps(next(c for c in CLIENTS if c['name'] == CLIENT)))
    ctr = base['counters'][0]
    ctr['categories'] = ctr['categories'] + ['curd_side']
    ctr['slot_counts'] = {**ctr['slot_counts'], 'curd_side': 1}
    fake_supabase.seed('clients', [base])
    app.config['TESTING'] = True
    body = {**BODY, 'meal': 'lunch', 'num_days': 14, 'time_limit_seconds': 120}

    def plan(start):
        with app.test_client() as c:
            resp = c.post('/api/v1/plan', json={**body, 'start_date': start})
        assert resp.status_code == 200, resp.get_json()
        return {iso: {s: v['item_base'] for s, v in day['items'].items()}
                for iso, day in resp.get_json()['solution'].items()}

    first = plan('2026-12-21')
    fake_supabase.seed('menu_history', [
        {'client_name': CLIENT, 'service_date': iso, 'meal': 'lunch', 'menu': day, 'region': None}
        for iso, day in first.items()])
    second = plan('2027-01-04')
    r1, r2 = ([day['curd_side'] for day in plan_.values()] for plan_ in (first, second))
    assert 'curd' not in r1 + r2 and len(set(r1)) == len(set(r2)) == 14, (r1, r2)
    rows = repository.all_rows('Pune')
    row = rows[(rows['course_type'] == 'curd_side') & (rows['category'] == 'curd/raita')]
    month = bans_for('pune', dt.date(2027, 1, 4))
    held = set(row.loc[row['key_ingredient'].isin(month.red | month.yellow), 'item'])
    assert 'pineapple_raita' in held   # the test reads the real seasonal list
    unused = set(row['item']) - {'curd'} - held - set(r1)
    assert unused <= set(r2), sorted(unused - set(r2))


def test_lunch_and_dinner_never_share_a_chutney_or_an_aloo_day(fake_supabase):
    """Owner, 25 Nov: "chutney can repeat but not same in a day's sessions".
    14 chutneys for 14 days left dinner no room once one was unavailable, so a
    chutney may now come back on another day, but never at lunch and dinner
    of the same day. Owner, 1 Dec: an aloo veg dry or gravy once a week at
    each service, and not at dinner the day lunch had one."""
    from api.app import app
    from tests.client_fixtures import CLIENTS
    from ui.formatters import dishes_from_solution
    client = json.loads(json.dumps(next(c for c in CLIENTS if c['name'] == CLIENT)))
    counter = client['counters'][0]
    counter['categories'] = counter['categories'] + ['chutney']
    counter['slot_counts'] = dict(counter['slot_counts'], chutney=1)
    fake_supabase.seed('clients', [client])
    app.config['TESTING'] = True
    body = {**BODY, 'start_date': '2026-12-01', 'num_days': 14, 'time_limit_seconds': 90}
    keep = ['dessert', 'soup', 'bread']
    with app.test_client() as c:
        lunch = c.post('/api/v1/plan', json={**body, 'meal': 'lunch'}).get_json()['solution']
        resp = c.post('/api/v1/plan', json={**body, 'meal': 'dinner', 'exclude_items':
                                            dishes_from_solution(lunch, keep_slots=keep)})
    assert resp.status_code == 200, resp.get_json()
    dinner = resp.get_json()['solution']
    weds = {iso for iso in lunch if _weekday(iso) == 'wed'}
    for iso in weds:    # owner, 9 Dec: the Wednesday theme menu is served at both
        menu = lambda plan: {s: v['item_base'] for s, v in plan[iso]['items'].items()}
        assert menu(dinner) == menu(lunch), iso
    for iso in set(lunch) - weds:
        at = lambda plan: (plan[iso]['items'].get('chutney') or {}).get('item_base')
        assert at(lunch) != at(dinner), (iso, at(lunch))
    rows = repository.all_rows('Pune')
    potato = dict(zip(rows['item'], rows['key_ingredient'] == 'potato'))
    is_aloo = lambda d: potato.get(d) or any(w in d for w in ('aloo', 'batata', 'potato'))
    days = {name: {iso for iso, day in plan.items()
                   for s, it in day['items'].items()
                   if s.split('__')[0] in ('veg_dry', 'veg_gravy') and is_aloo(it['item_base'])}
            for name, plan in (('lunch', lunch), ('dinner', dinner))}
    assert not (days['lunch'] & days['dinner']) - weds, days
    for name, aloo in days.items():
        for week in ('2026-12-0[1-6]', '2026-12-(0[7-9]|1[0-3])'):    # the two full weeks
            n = sum(1 for d in aloo if re.fullmatch(week, d))
            assert n == 1, (name, week, sorted(aloo))


def _session_plan(fake_supabase, meal, body):
    from api.app import app
    from tests.client_fixtures import CLIENTS
    main, n_sides, _ = SESSIONS[meal]
    base = json.loads(json.dumps(next(c for c in CLIENTS if c['name'] == CLIENT)))
    session = {'name': 'Counter 1', 'meals': [meal], 'categories': [main, 'accompaniment'],
               'slot_counts': {main: 1, 'accompaniment': n_sides},
               'theme_map': {d: 'mix' for d in ('monday', 'tuesday', 'wednesday', 'thursday', 'friday')}}
    base['meals'] = ['breakfast', 'lunch', 'snacks', 'dinner']
    base['counters'] = [dict(base['counters'][0], meals=['lunch', 'dinner']), session]
    fake_supabase.seed('clients', [base])
    app.config['TESTING'] = True
    with app.test_client() as c:
        resp = c.post('/api/v1/plan', json={**body, 'meal': meal, 'counter_index': 0})
    assert resp.status_code == 200, resp.get_json()
    return meal, {iso: {s: v['item_base'] for s, v in day['items'].items()}
                  for iso, day in resp.get_json()['solution'].items()}


def test_breakfast_and_snacks_are_the_sheet_combos(session_week):
    """Owner, 23 Nov: each combo is a main and the sides the sheet lists with
    it, a blank where it has fewer; no main twice in the week; and none of
    lunch's pinned rows (chapati, salad, dressing) at these services."""
    _assert_sheet_combos(*session_week, days=7)



@pytest.mark.parametrize('meal', sorted(SESSIONS))
def test_regenerating_a_main_changes_the_combo(fake_supabase, meal):
    """16 Dec, 'regenerate is not working': a regenerated breakfast or snack
    main came back unchanged. Its sides stayed locked, only the old main fits
    them, so the block fell back to the old dish. The combo re-solves as one."""
    from api.app import app
    main = SESSIONS[meal][0]
    _, week = _session_plan(fake_supabase, meal, BODY)
    day = sorted(week)[1]
    with app.test_client() as c:
        r = c.post('/api/v1/regenerate', json={
            **BODY, 'meal': meal, 'counter_index': 0, 'base_plan': week,
            'replace_slots': {day: [main]}})
    assert r.status_code == 200, r.get_json()
    out = {iso: {s: v['item_base'] for s, v in d['items'].items()}
           for iso, d in r.get_json()['solution'].items()}
    assert out[day][main] != week[day][main], (day, out[day])
    assert all(out[iso] == week[iso] for iso in week if iso != day)
    _assert_sheet_combos(meal, out, days=7)

def _assert_sheet_combos(meal, week, days):
    main, n_sides, rule = SESSIONS[meal]
    table = {p['when']['item']: p['then'] for p in _rule(rule)['pairs']}
    mains = [day[main] for day in week.values()]
    assert len(set(mains)) == len(mains) == days, mains
    for day in week.values():
        assert set(day) <= {main} | {f'accompaniment__{i}' for i in range(1, n_sides + 1)}, day
        for i, want in enumerate(table[day[main]], start=1):
            got = day.get(f'accompaniment__{i}')
            ok = [want['item']] if want and 'item' in want else [s['item'] for s in (want or {}).get('any_of', [])]
            assert (got is None) if want is None else (got in ok), (day[main], i, got, want)


def test_the_starter_is_a_chaat_and_only_on_thursday(week):
    """Live only because the counter now HAS a starter category; the rules
    were written while it did not and were inert until it was added."""
    for iso, starter in _slot(week, 'starter').items():
        if starter:
            assert _weekday(iso) == 'thu', (iso, starter)
            assert 'chaat' in starter or 'chat' in starter, starter


def test_paneer_gravy_exactly_once(week):
    n = sum(1 for g in _slot(week, 'veg_gravy').values() if 'paneer' in g)
    assert n == 1, f'paneer gravy served {n} times, the client asked for one'


def test_the_indian_bread_is_chapati_every_day(week):
    """'Indian Bread staple only Chapati' — a pin, so the same dish on all
    seven days. Asserted on the MENU rather than on the pin, because a pin
    that names no ontology dish is stamped as text and a pin for a slot the
    counter does not serve is dropped; both read as configured and neither
    reaches the plate."""
    breads = {iso: b for iso, b in _slot(week, 'bread').items() if _weekday(iso) != 'wed'}
    assert set(breads.values()) == {'chapati'}, breads    # Wednesday: the theme menu's bread


@pytest.mark.parametrize('wed, menu', [('2026-12-16', 10), ('2026-12-23', 9),
                                       ('2027-02-17', 1), ('2027-02-24', 10)])
def test_wednesday_runs_the_ten_theme_menus_backwards(wed, menu):
    """Owner, 9 Dec ('WEDNESDAY Theme based menu options.xlsx'): ten fixed
    Wednesday menus, lunch and dinner, from menu 10 on 16 Dec down to 1 and
    round again. Menus 1 and 5 serve white rice and no flavoured rice."""
    from src.application.solve_inputs import rules_and_skip_for_client
    from src.solver._helpers import week_number
    from src.solver.menu_solver import _resolve_client_constant
    d = dt.date.fromisoformat(wed)
    expect = {10: ('paneer_bhurjee', 'special_jeera_rice'), 9: ('saoji_paneer', 'nagpuri_vada_bhat'),
              1: ('matki_dry_masala', None)}[menu]
    for meal in ('lunch', 'dinner'):
        _r, skip, pins, _w, forced = rules_and_skip_for_client(CLIENT, [d], city='Pune', meal=meal)
        assert forced[(d, 'veg_dry')] == expect[0], (meal, forced)
        assert forced.get((d, 'rice')) == expect[1], (meal, forced)
        assert ((d, 'rice') in skip) == (expect[1] is None)          # "" = off that week
        white = _resolve_client_constant(pins['white_rice'], 'wednesday', week_number(d))
        assert white == ('steamed rice' if expect[1] is None else ''), white


def test_wednesday_is_the_theme_menu(week):
    """The real week (4 Nov is menu 6, Punjabi): pinned dishes solved; the
    chutney, a row this counter does not serve, and the speciality printed as
    text."""
    wed = next(day for iso, day in week.items() if _weekday(iso) == 'wed')
    assert (wed['veg_dry'], wed['veg_gravy'], wed['dal'], wed['rice'], wed['bread'],
            wed['dessert']) == ('tandoori_gobi', 'veg_omelette_curry', 'masala_dal',
                                'nawabi_pulao', 'ajwain_chapati', 'moong_dal_halwa'), wed
    assert wed['chutney'] == 'Tomato Chutney' and 'white_rice' not in wed, wed
    assert wed['speciality'] == 'Punjabi', wed


def test_corning_only_dishes_stay_off_the_solver_days(week, pune):
    """The Wednesday theme dishes are tagged `corning_chakan` and pin-only
    (owner, 9 Dec), so no other day picks one, and no other Pune client can."""
    common = set(pune.loc[pune['client'] != 'corning_chakan', 'item'])
    only = set(pune.loc[pune['client'] == 'corning_chakan', 'item']) - common
    hits = [(iso, d) for iso, day in week.items() if _weekday(iso) != 'wed'
            for d in day.values() if d in only]
    assert not hits, hits



def test_a_wednesday_of_two_mixed_veg_dishes_still_plans(fake_supabase):
    """30 Dec is menu 8: avial and veg chettinad curry, both mixed vegetables.
    Pune's one-dish-per-key-ingredient rule made that week INFEASIBLE once
    avial became a dish; a day of fixed dishes is the client's menu, as with
    colour."""
    from api.app import app
    from tests.client_fixtures import CLIENTS
    fake_supabase.seed('clients', [dict(next(c for c in CLIENTS if c['name'] == CLIENT))])
    app.config['TESTING'] = True
    with app.test_client() as c:
        resp = c.post('/api/v1/plan', json={**BODY, 'start_date': '2026-12-28'})
    assert resp.status_code == 200, resp.get_json()
    wed = {s: v['item_base'] for s, v in resp.get_json()['solution']['2026-12-30']['items'].items()}
    assert (wed['veg_dry'], wed['veg_gravy']) == ('avial', 'veg_chettinad_curry'), wed

def test_a_wednesday_paneer_dry_is_the_weeks_paneer(fake_supabase, pune):
    """16 Dec is menu 10 (Paneer Bhurji). With 'paneer/kofta once a week' that
    is the week's paneer, so no paneer gravy; every such week was INFEASIBLE."""
    from api.app import app
    from tests.client_fixtures import CLIENTS
    fake_supabase.seed('clients', [dict(next(c for c in CLIENTS if c['name'] == CLIENT))])
    app.config['TESTING'] = True
    with app.test_client() as c:
        resp = c.post('/api/v1/plan', json={**BODY, 'start_date': '2026-12-14'})
    assert resp.status_code == 200, resp.get_json()
    week = {iso: {s: v['item_base'] for s, v in day['items'].items()}
            for iso, day in resp.get_json()['solution'].items()}
    paneer = set(pune.loc[pune['key_ingredient'] == 'paneer', 'item'])
    served = sorted((iso, d) for iso, day in week.items() for s, d in day.items()
                    if s.split('__')[0] in ('veg_dry', 'veg_gravy') and d in paneer)
    assert served == [('2026-12-16', 'paneer_bhurjee')], served


def test_at_most_one_khichdi_in_the_week(week, pune):
    """The within-plan cap. The cross-plan halves are below."""
    fam = {str(i).lower() for i, s in zip(pune['item'], pune['sub_category'])
           if str(s).strip().lower() == 'north_khichdi'}
    n = sum(1 for r in _slot(week, 'rice').values() if r in fam)
    assert n <= 1, f'{n} khichdis in one week'


def test_the_khichdi_selector_is_not_inert(pune):
    """Note 9, and the biryani rule's own history: a selector that matches
    nothing loads, validates and constrains nothing while /plan answers 200.
    Seven dishes spelled khichdi, khichadi and khicha share one sub_category,
    which is why the rule reads the column and not the name."""
    fam = pune[pune['sub_category'].astype(str).str.strip().str.lower()
               == 'north_khichdi']
    assert len(fam) >= 5, f'only {len(fam)} north_khichdi rows left'
    assert set(fam['course_type'].astype(str).str.lower()) == {'rice'}, (
        'a khichdi moved out of the rice slot; the rule is scoped to rice')


def test_a_saved_khichdi_keeps_the_whole_family_off_the_next_week(monkeypatch, pune):
    """The backward half, which a single generated week cannot show.

    A 15-day window bans the FAMILY, not just the dish: a `moong_khichadi`
    five days after a `dal_khichdi` is still a khichdi inside the fortnight.
    The biryani rule's first version failed exactly here — it loaded,
    validated, and banned nothing — so this seeds history and reads the menu
    rather than asserting the rule exists.

    Seeded five days back on purpose: the ban then covers the whole horizon
    (five plus fifteen is past its last day), so "no khichdi all week" is a
    guarantee rather than something the solver happened not to want.
    """
    served, rices = _solve_with_history(monkeypatch, 5, 'dal_khichdi')
    fam = _khichdi_family(pune)
    hits = {iso: r for iso, r in rices.items() if r in fam}
    assert not hits, f'khichdi served inside 15 days of {served}: {hits}'


def test_one_saved_khichdi_bans_all_seven_and_the_window_has_an_edge(pune):
    """The assertion above can pass by luck — the solver might not have wanted
    a khichdi that week. This is the one that cannot.

    Two halves, and the second matters as much: the ban reaches the whole
    FAMILY from one member (a cadence, not a no-repeat rule), and it STOPS,
    fifteen days on. A ban with no edge is not a window, and a cadence whose
    window never lapses is a deletion.
    """
    from src.history.history_manager import HistoryManager
    start = dt.date.fromisoformat(BODY['start_date'])
    fam = _khichdi_family(pune)
    assert len(fam) > 1, 'one khichdi makes the family half of this vacuous'
    served = start - dt.timedelta(days=10)
    hm = HistoryManager()
    hm.load_from_dataframes(HistoryManager.explode_history_rows(
        [{'client_name': CLIENT, 'service_date': served.isoformat(),
          'menu': {'rice': 'dal_khichdi'}}]))
    dates = [start + dt.timedelta(days=i) for i in range(12)]
    banned = hm.selector_banned_by_date(dates, fam, 15)
    deadline = served + dt.timedelta(days=15)
    for d in dates:
        if d <= deadline:
            assert banned[d] == fam, f'{d}: only {banned[d]} banned'
        else:
            assert not banned[d], f'{d}: still banned {len(banned[d])} days on'


def test_a_khichdi_appears_when_the_cadence_falls_due(monkeypatch, pune):
    """The FLOOR, which is the half 'once in fifteen days' also means.

    A ceiling alone is satisfied by serving no khichdi ever — the sprouts
    gravy defect of v2.07.01 in a second place — so this seeds a khichdi 15
    days back and checks one comes round again. Paired with the test above it:
    not twice inside the window, and not never.
    """
    served, rices = _solve_with_history(monkeypatch, 15, 'dal_khichdi')
    fam = _khichdi_family(pune)
    hits = {iso: r for iso, r in rices.items() if r in fam}
    assert hits, f'nothing from the khichdi family 15 days after {served}'


def test_and_a_client_with_no_history_at_all_gets_one(monkeypatch, pune):
    """A family absent from the history window is OVERDUE, not fresh — the
    opposite of how the freshness objective reads the same map."""
    _served, rices = _solve_with_history(monkeypatch, None, None)
    assert {iso: r for iso, r in rices.items() if r in _khichdi_family(pune)}


def _khichdi_family(pune):
    return {str(i).lower() for i, s in zip(pune['item'], pune['sub_category'])
            if str(s).strip().lower() == 'north_khichdi'}


def _solve_with_history(monkeypatch, days_ago, item):
    """One Corning Chakan week with a single dish seeded `days_ago` back."""
    from tests.fake_supabase import FakeSupabase
    from tests.client_fixtures import CLIENTS
    import src.db as db_mod
    import api.app as api_app

    start = dt.date.fromisoformat(BODY['start_date'])
    served = None if days_ago is None else start - dt.timedelta(days=days_ago)
    history = [] if served is None else [{
        'client_name': CLIENT, 'meal': 'lunch',
        'service_date': served.isoformat(), 'menu': {'rice': item}}]
    fake = FakeSupabase(seed={
        'clients': [dict(next(c for c in CLIENTS if c['name'] == CLIENT))],
        'app_settings': [], 'week_signatures': [], 'menu_history': history,
    })
    monkeypatch.setattr(db_mod, '_sb_client', fake, raising=False)
    monkeypatch.setattr(api_app, '_client_loader', None, raising=False)
    api_app.reset_caches()
    api_app.app.config['TESTING'] = True
    from api.rate_limit import reset_for_tests
    reset_for_tests()
    resp = api_app.app.test_client().post('/api/v1/plan', json=BODY)
    body = resp.get_json() or {}
    assert resp.status_code == 200, body.get('error') or body.get('message')
    return served, {iso: str(d['items'].get('rice', {}).get('item_base') or '').lower()
                    for iso, d in body['solution'].items()}


# --- the rulebook lines that were not configured at all --------------------
#
# Each of these was in the client's written rulebook and enforced by nothing.
# They are asserted here, against a real week, by predicates written
# INDEPENDENTLY of the rules' own selectors — which is the point of this file:
# a test that matched through the rule's selector could not tell a rule that
# selects the wrong dishes from one that selects the right ones.


def _ki(pune, base):
    hit = pune[pune['item'].astype(str).str.strip() == base]
    return '' if hit.empty else str(hit.iloc[0].get('key_ingredient') or '').strip().lower()


def _is_sprout(base):
    return 'sprout' in base or 'matki' in base


def _is_brinjal(base):
    return any(k in base for k in ('brinjal', 'wangi', 'baingan', 'vangi'))


def _is_potato(pune, base):
    return _ki(pune, base) == 'potato' or any(
        k in base for k in ('aloo', 'batata', 'potato'))


def _is_non_vegetable_prep(pune, base):
    """pithla, sev bhaji, sandga curry, soya masala — the client's examples."""
    return _ki(pune, base) in ('soy', 'besan') or any(
        k in base for k in ('zunka', 'pithla', 'pitla', 'sandga', 'sev_',
                            'besan', 'soya'))


def _veg_pair(week, iso):
    row = week[iso]
    return [str(row.get(s) or '').lower() for s in ('veg_dry', 'veg_gravy')
            if row.get(s)]


def test_at_least_one_leafy_veg_dry_in_the_week(week, pune):
    """General 3: 'Green leafy vegetable to be served once in a week.'

    A FLOOR, and until it was configured every rule in play was a ceiling —
    this client's cap of two, Pune's cap of one, and `leafy_daily_max_1`. A
    week of none satisfied all three, and a real seven-day solve served
    exactly none while reporting nothing.

    NOT a return of the `min: 2` this file's docstring records as a bug. That
    one forced TWO leafy days, which the client never asked for; this is the
    one a week the rulebook does ask for, and the cap of two still stands
    above it (`test_at_most_two_leafy_veg_dry`).
    """
    leafy = {str(i).lower() for i, v in zip(pune['item'], pune['is_leafy_based_dish'])
             if pd.to_numeric(v, errors='coerce') == 1}
    n = sum(1 for d in _slot(week, 'veg_dry').values() if d in leafy)
    assert n >= 1, f'no leafy veg dry in the week: {_slot(week, "veg_dry")}'


def test_every_day_carries_a_real_vegetable(week, pune):
    """Lunch/Dinner 4: 'At least one of the dry/gravy vegetables should be a
    preparation of vegetables other than leafy vegetables & sprouts.'

    The excluded set also drops the non-vegetable preparations of the next
    test: a besan or soya dish is neither leafy nor sprouts, so a floor that
    only excluded those two would be satisfied by a plate of soya and sprouts.
    """
    leafy = {str(i).lower() for i, v in zip(pune['item'], pune['is_leafy_based_dish'])
             if pd.to_numeric(v, errors='coerce') == 1}
    for iso in week:
        pair = _veg_pair(week, iso)
        assert any(d not in leafy and not _is_sprout(d)
                   and not _is_non_vegetable_prep(pune, d) for d in pair), (iso, pair)


def test_at_most_one_non_vegetable_preparation_a_day(week, pune):
    """Lunch/Dinner 5: 'Do not serve 2 non-vegetable preparation in one meal.'
    For example pithla, sev bhaji, sandga curry, soya masala."""
    for iso in week:
        pair = _veg_pair(week, iso)
        bad = [d for d in pair if _is_non_vegetable_prep(pune, d)]
        assert len(bad) <= 1, (iso, bad)


def test_brinjal_sprouts_and_potato_never_share_a_day(week, pune):
    """General 2: 'Eggplant (Brinjal/Wangi), sprouts (dry or gravy) and potato
    not to be served on one day.'

    Read as no TWO of the three sharing a day, and checked across EVERY slot
    rather than the veg pair — the client is describing the day's plate, and a
    potato could arrive in the rice, the soup or the starter. A measured week
    served aloo_bhendi_amritsari beside sprouted_green_moong before this was
    configured.
    """
    for iso, row in week.items():
        # Planned dishes only: the fixed salad is the client's own sheet, and its
        # Sunday 'roasted sweet potatoes' is not potato (aloo / batata).
        served = [str(v).lower() for s, v in row.items() if v and s not in ('salad', 'dressing')]
        fams = [n for n, hit in (
            ('brinjal', any(_is_brinjal(d) for d in served)),
            ('sprouts', any(_is_sprout(d) for d in served)),
            ('potato', any(_is_potato(pune, d) for d in served)))
            if hit]
        assert len(fams) <= 1, (iso, fams, served)


def test_the_two_vegetables_are_one_dry_and_one_gravy(week):
    """Lunch/Dinner 6: 'Out of the 2 vegetables, one should be dry & other
    should be gravy.'

    True because the counter runs exactly one `veg_dry` and one `veg_gravy`,
    not because a rule says so — which is precisely why it is pinned here. It
    is the one line in the rulebook that a counter edit, rather than a rule
    change, would silently break.
    """
    for iso, row in week.items():
        assert row.get('veg_dry'), (iso, 'no veg_dry')
        assert row.get('veg_gravy'), (iso, 'no veg_gravy')
        assert not [s for s in row if s.startswith('veg_dry__')
                    or s.startswith('veg_gravy__')], (iso, sorted(row))
