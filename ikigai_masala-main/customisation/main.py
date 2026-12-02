"""
Customisation Editor — create / edit clients with single or multi cuisine
counters, styled with the Pulse (OP Lens) light design language.

Flow (top to bottom):
  Step 1  Client        — select an existing client or type a new name
  Step 2  Counter setup — Single Cuisine Counter vs Multi Cuisine Counter;
                          for multi, pick how many counters
  Step 3  Configure     — per counter: food categories, frequency, day themes

Called from app.py when st.session_state.view == "editor".
"""

from typing import Dict, List

import html

import streamlit as st

from ui.api_client import MenuApiClient
from ui.branding import logo_img_tag
from ui.formatters import display_label_for_slot_id
from src.constants import (
    BREAKFAST_ONLY_SLOTS, BREAKFAST_SLOTS, DEFAULT_ITEM_COOLDOWN_DAYS, SNACKS_SLOTS,
    DISPLAY_SLOT_ORDER,
)
from customisation.pulse import PULSE_EDITOR_CSS
from customisation.counter_editor import render_counter_editor
from src.history import BREAKFAST, LUNCH, MEALS, SNACKS, normalize_meals
from src.client.client_config import normalize_features

#: The editor's add-on switches, in the order shown (keys of FEATURE_DEFAULTS).
FEATURE_LABELS = {
    'regional_days': "Regional days",
    'explain_menu': "Menu explainer: Explain the menu",
    'ask_chef': "Menu explainer: Ask the chef",
    'banned_vegetables': "Banned vegetables section",
    'veg_markers': "Veg / non-veg marker",
    'last_served': "Last served",
}


def pools_for_city(metadata: Dict, city) -> List[str]:
    """Item-pool tokens offerable for *city*, and nothing else.

    A pool token names a pool inside ONE city's item list, so a Bangalore token on
    a Pune client would match nothing there — and the API rejects it on save. This
    deliberately does NOT fall back to ``available_client_pools`` (the cross-city
    union the endpoint returns when no city is given): offering the wrong city's
    pools is worse than offering none, so an API build without
    ``client_pools_by_city`` yields an empty list rather than a misleading one.
    """
    if not city:
        return []
    return list((metadata.get('client_pools_by_city') or {}).get(city, []))


def _token_words(s) -> set:
    return set(str(s).strip().lower().replace('-', ' ').replace('_', ' ').split())


def pool_token_client_labels(api, city, tokens) -> Dict[str, str]:
    """Map each ontology pool token to the app client of the same city it names.

    The `client` column tags dishes with short tokens ('stryker', 'junglee
    games'); the app knows those clients by fuller names ('Stryker NCR',
    'Junglee Games'). Match by word-subset (token words ⊆ client words, or the
    reverse), scoped to the selected city's clients so 'siemens' resolves to the
    NCR Siemens and not a Bangalore namesake. An unmatched token keeps its
    titled form so the picker never hides a real pool.
    """
    try:
        detail = api.list_clients_with_city()
    except Exception:  # noqa: BLE001 — labels are cosmetic; never break the editor
        detail = []
    city_clients = [c.get('name') for c in detail
                    if (c.get('city') or None) == (city or None) and c.get('name')]
    labels: Dict[str, str] = {}
    for t in tokens:
        tw = _token_words(t)
        cands = [c for c in city_clients
                 if tw and (tw <= _token_words(c) or _token_words(c) <= tw)]
        labels[t] = min(cands, key=len) if cands else str(t).title()
    return labels


def _default_counter(idx: int, all_base_slots: List[str], const_slots: List[str],
                     default_theme_map: Dict[str, str],
                     default_off_slots: List[str] = ()) -> Dict:
    """Build a fresh counter config from editor metadata.

    ``default_off_slots`` (e.g. curd_rice) are selectable but excluded from a
    new client's defaults.
    """
    skip = set(const_slots) | set(default_off_slots or ())
    cats = [s for s in all_base_slots if s not in skip]
    return {
        'name': f'Counter {idx + 1}',
        'categories': list(cats),
        'slot_counts': {s: 1 for s in cats},
        'theme_map': dict(default_theme_map),
    }


def categories_for_meal(meal: str, base_slots: List[str],
                        const_slots: List[str]) -> tuple:
    """``(base, const)`` categories one service's editor offers: a breakfast
    service its breakfast rows only, a snacks service its snack rows, every
    other service all the rest."""
    if meal == BREAKFAST:
        return [s for s in base_slots if s in BREAKFAST_SLOTS], []
    if meal == SNACKS:
        return [s for s in base_slots if s in SNACKS_SLOTS], []
    return [s for s in base_slots if s not in BREAKFAST_ONLY_SLOTS], list(const_slots)


def _step_header(num: int, title: str, desc: str) -> None:
    st.markdown(
        f'<div class="pulse-step">'
        f'<span class="pulse-step-badge">{num}</span>'
        f'<p class="pulse-step-title">{title}</p></div>'
        f'<p class="pulse-step-desc">{desc}</p>',
        unsafe_allow_html=True,
    )


def rail_steps(client: str, mode: str, counters: int, ready: bool) -> List[tuple]:
    """`[(number, title, meta, state)]` where state is "done", "now" or "".

    Separated from the rendering because this is the part that can be WRONG.
    Two things it guarantees, and both are the reason the rail is worth having:
    a step is `done` only when the editor's own state says so, never from a
    click count; and at most ONE step is `now` — two highlighted steps is
    exactly the confusion a progress rail exists to remove.
    """
    steps = [
        (1, "Client", client or "none picked yet", bool(client)),
        (2, "Counters",
         (f"{counters} counters" if mode == "multi" else "single counter")
         if mode else "not chosen yet",
         bool(mode)),
        (3, "Categories",
         "ready to save" if ready else "set what each counter serves",
         bool(ready)),
    ]
    # The first unfinished step is the live one. All finished -> none is live,
    # which is correct: there is nothing left to point at.
    nxt = next((n for n, _t, _m, done in steps if not done), None)
    return [(n, t, m, "done" if done else ("now" if n == nxt else ""))
            for n, t, m, done in steps]


def _wizard_rail(client: str, mode: str, counters: int, ready: bool) -> None:
    """The three steps, which are done, and which one is live.

    `_step_header` numbers each step but a number alone says "this is step 2",
    not "of how many, which are behind you, what is left". All three render
    stacked on one page, so without this a long client has no sense of place
    and no way to tell a step they finished from one they scrolled past.

    Done is decided by the editor's OWN state rather than by a click count, so
    the rail cannot claim progress that was not made: step 1 is done when a
    client is named, step 2 when a counter layout is chosen, step 3 when the
    categories are ready to save.
    """
    out = ['<div class="pulse-rail">']
    for num, title, meta, cls in rail_steps(client, mode, counters, ready):
        mark = "&#10003;" if cls == "done" else str(num)
        out.append(
            f'<div class="pulse-rail-step {cls}">'
            f'<span class="pulse-rail-num">{mark}</span>'
            f'<span class="pulse-rail-text">'
            f'<div class="pulse-rail-name">{html.escape(title)}</div>'
            f'<div class="pulse-rail-meta">{html.escape(str(meta))}</div>'
            f'</span></div>')
    out.append("</div>")
    st.markdown("".join(out), unsafe_allow_html=True)


def seed_counters_for(meal: str, loaded: List[Dict]) -> List[Dict]:
    """The stored counters to open this service's tab with.

    Its own, if it has been split out before. Otherwise the untagged ones —
    which is every counter of a site that has never split a service — so
    Dinner opens as a copy of what Lunch is running rather than as a blank
    form somebody has to fill in twice.
    """
    own = [c for c in loaded if meal in (c.get('meals') or [])]
    if own:
        return own
    shared = [c for c in loaded if not c.get('meals')] or list(loaded)
    # Breakfast and snacks serve other rows than lunch: a copy of the lunch
    # counter opened Snacks empty and Breakfast with lunch's veg gravy ticked.
    rows = {BREAKFAST: BREAKFAST_SLOTS, SNACKS: SNACKS_SLOTS}.get(meal)
    if rows is not None:
        shared = [c for c in shared if set(c.get('categories') or ()) <= rows]
    return shared


def service_split_note(loaded: List[Dict], meals: List[str]) -> str:
    """One line saying whether this site's services are shared or split.

    Matters far more on an EXISTING client than on a new one. Two tabs look
    identical whether dinner is genuinely its own setup or merely a copy of
    lunch that nobody has changed, and the difference decides whether editing
    the Dinner tab affects lunch. Nothing on the screen said which, so the
    honest answer is one sentence above the tabs.
    """
    if len(meals) <= 1:
        return ""
    # Ordered by MEALS — the order they are EATEN — not alphabetically, which
    # is what every other service list in this codebase does and which reads
    # as "Dinner and Lunch" otherwise.
    tagged = {m for c in loaded for m in (c.get('meals') or [])}
    split = [m for m in MEALS if m in tagged]
    if not split:
        return ("All services share one setup. Change a tab to give that "
                "service its own — the others stay as they are.")
    named = " and ".join(m.capitalize() for m in split)
    return (f"{named} are configured separately. Make them identical again "
            f"and they go back to sharing one setup.")


def counters_for_write(by_meal: Dict[str, List[Dict]]) -> List[Dict]:
    """Flatten the per-service tabs into the one list `clients.counters` holds.

    **Tagged only when the services actually differ.** Every client already
    has `meals: [lunch, dinner]`, so tagging unconditionally would double the
    stored counters of every site on the first save and show "unsaved changes"
    to someone who changed nothing. Identical services therefore write the
    single untagged list they write today, and the document only grows when a
    site genuinely runs different food at lunch and at dinner.
    """
    meals = list(by_meal)
    if not meals:
        return []
    first = by_meal[meals[0]]
    if all(_counters_equal(by_meal[m], first) for m in meals[1:]):
        return [{k: v for k, v in c.items() if k != 'meals'} for c in first]
    return [dict(c, meals=[m]) for m in meals for c in by_meal[m]]


def _counters_equal(a: List[Dict], b: List[Dict]) -> bool:
    """Structural comparison of two counter lists (order matters)."""
    if len(a) != len(b):
        return False
    for ca, cb in zip(a, b):
        if (ca.get('name') != cb.get('name')
                or sorted(ca.get('categories', [])) != sorted(cb.get('categories', []))
                or ca.get('slot_counts', {}) != cb.get('slot_counts', {})
                or ca.get('theme_map', {}) != cb.get('theme_map', {})):
            return False
    return True


def render_customisation_editor(api: MenuApiClient, *, launch_mode: bool = False):
    """Main entry point for the customisation editor view.

    ``launch_mode`` flags a client created here as a launch site — the launch
    view sets it from the sidebar toggle. The editor UI is otherwise identical
    in both modes (same UI/UX for launch and non-launch clients).
    """
    st.markdown(PULSE_EDITOR_CSS, unsafe_allow_html=True)

    # --- Top bar ---
    col_back, col_title = st.columns([1, 5])
    with col_back:
        if st.button("< Back to Menu", key="editor_back_btn", use_container_width=True):
            st.session_state.view = "planner"
            st.rerun()
    with col_title:
        _logo = logo_img_tag(height=34, extra_style="flex-shrink:0;")
        st.markdown(
            f'<div style="display:flex;align-items:center;gap:0.7rem;">{_logo}'
            '<div><p class="pulse-title">Customisation Editor</p>'
            '<p class="pulse-subtitle">Create or edit clients, cuisine counters, '
            'categories, frequency, and day themes</p></div></div>',
            unsafe_allow_html=True,
        )
    st.markdown("")

    if st.session_state.get('editor_success_msg'):
        st.success(st.session_state.pop('editor_success_msg'))

    # --- Load metadata ---
    try:
        metadata = api.get_editor_metadata()
    except Exception as e:
        st.error(f"Failed to load editor data: {e}")
        return

    clients = metadata.get('clients', [])  # every client name — for the dup check
    # Clients WITH their city, for the city-first picker (city → clients of that
    # city, the same shape as the planner's sidebar). Falls back to the flat
    # name list (no city) if the detail call fails, and is launch-filtered in
    # the launch view (same scoping as the planner).
    try:
        clients_detail = api.list_clients_with_city()
    except Exception:  # noqa: BLE001 — never break the editor over this
        clients_detail = [{'name': n, 'city': None, 'is_launch_site': False}
                          for n in clients]
    if launch_mode:
        clients_detail = [c for c in clients_detail if c.get('is_launch_site')]
    all_base_slots = metadata.get('base_slot_names', [])
    const_slots = metadata.get('const_slots', [])
    default_off_slots = metadata.get('default_off_slots', [])
    default_theme_map = metadata.get('default_theme_map', {})
    available_cities = metadata.get('available_cities', [])
    # The fourth place this number lived. The API serves it; the literal is
    # only the fallback for a metadata call that came back thin, and it reads
    # the one constant so a changed window cannot show the old default here.
    default_cooldown = int(metadata.get('default_item_cooldown_days')
                           or DEFAULT_ITEM_COOLDOWN_DAYS)
    max_counters = int(metadata.get('max_counters', 6) or 6)

    # The rail goes at the TOP but can only be filled once the steps below
    # have run — Streamlit renders in call order, so a rail drawn first knows
    # nothing. A placeholder is the one way to have both.
    rail_slot = st.empty()

    # ============================================================
    # Step 1 — Client
    # ============================================================
    with st.container(border=True):
        _step_header(1, "Client",
                     "Pick a city, then a client served from it — or create a "
                     "new one in that city.")
        if launch_mode:
            st.caption("🚀 Launch view — the existing-client list shows launch "
                       "sites only; a new client created here is a launch site.")

        selected_client = None
        new_client_name = ""
        config = None

        # City FIRST — it filters the existing-client list to that city (and is
        # the city a new client is created in). Reordered above the client
        # picker per request; one City control, no cross-city editing. Cities
        # present among clients are unioned in so a client whose city is not in
        # AVAILABLE_CITIES is still reachable.
        city_options = sorted(
            set(available_cities)
            | {c['city'] for c in clients_detail if c.get('city')}
        )
        selected_city = st.selectbox(
            "City", city_options, key="editor_city_filter",
            help="The existing-client list below shows only this city's clients.",
        ) if city_options else None

        # Existing vs New client as two tabs. Streamlit tabs are visual-only
        # (the server can't tell which is active), so the signal for "create"
        # is a name typed on the New tab; otherwise we edit the selected
        # existing client.
        tab_existing, tab_new = st.tabs(["Existing client", "➕ New client"])
        with tab_new:
            new_client_name = st.text_input(
                "New client name", key="editor_new_client_name",
                placeholder="e.g. Acme Corp",
            )
        is_create_mode = bool(new_client_name.strip())
        with tab_existing:
            city_client_names = [
                c['name'] for c in clients_detail
                if (c.get('city') or None) == selected_city
            ]
            if city_client_names:
                selected_client = st.selectbox(
                    "Client", city_client_names,
                    key=f"editor_client_select_{selected_city}",
                    label_visibility="collapsed",
                )
            elif not is_create_mode:
                _noun = "launch sites" if launch_mode else "clients"
                st.info(f"No {_noun} in {selected_city or 'this city'}. Pick "
                        f"another city, or use the **New client** tab to add one.")

        if not is_create_mode:
            if not selected_client:
                return
            try:
                config = api.get_client_config(selected_client)
            except Exception as e:
                st.error(f"Failed to load config for {selected_client}: {e}")
                return

        # For an existing client the city equals its stored city (the list is
        # filtered by it), so the save sends it unchanged; for a new client it
        # is the city being created in.
        loaded_city = (config or {}).get('city') if not is_create_mode else None

        # Weekend-service toggle — when on, generated plans also cover Sat/Sun.
        loaded_serve_weekends = bool((config or {}).get('serve_weekends', False))
        serve_weekends = st.toggle(
            "Serve on weekends (Sat / Sun)",
            value=loaded_serve_weekends,
            key=f"editor_weekends_{'new' if is_create_mode else selected_client}",
            help="If on, menu generation includes Saturday/Sunday instead of "
                 "skipping them.",
        )

        # Which services this site runs. One Generate click produces one menu
        # per service, in the order they are eaten, each one handed the earlier
        # ones' dishes to avoid — and each saved to history under its own
        # `meal` key. Default is lunch + dinner for every client.
        loaded_meals = normalize_meals((config or {}).get('meals'))
        selected_meals = st.multiselect(
            "Services planned",
            options=list(MEALS),
            default=loaded_meals,
            format_func=lambda m: m.title(),
            key=f"editor_meals_{'new' if is_create_mode else selected_client}",
            help="One menu is generated per service, in the order they are "
                 "eaten (breakfast, lunch, snacks, dinner). Each avoids the "
                 "dishes of the services before it on the same day. Solve time "
                 "scales with the number of services.",
        )
        # An empty multiselect is a UI state, not an instruction: a client that
        # serves nothing cannot be planned, so it reads as the default rather
        # than being written as an empty list.
        selected_meals = normalize_meals(selected_meals)

        # Item-cooldown window — how many days before a dish can repeat.
        _loaded_cooldown = (config or {}).get('item_cooldown_days')
        loaded_cooldown = (
            int(_loaded_cooldown) if _loaded_cooldown is not None
            else default_cooldown
        )
        item_cooldown_days = int(st.number_input(
            "Item cooldown (days)",
            min_value=0, max_value=60, value=loaded_cooldown, step=1,
            key=f"editor_cooldown_{'new' if is_create_mode else selected_client}",
            help="A dish served within this many days is not repeated. "
                 f"Default {default_cooldown}.",
        ))

    # ============================================================
    # Item Pools (F5) — which client item-pools feed this client
    # ============================================================
    # Pool tokens live inside ONE city's item list, so ONLY the selected city's
    # are offered. There is deliberately no fall back to the cross-city union
    # (`available_client_pools`): offering a Bangalore pool to a Pune client is
    # worse than offering none — the API rejects it on save, and the pool would
    # match nothing in Pune's list even if it didn't. An API build that predates
    # `client_pools_by_city` therefore shows an empty list, not the wrong one.
    available_client_pools = pools_for_city(metadata, selected_city)
    loaded_source_pools = (
        list((config or {}).get('source_pools') or [])
        if not is_create_mode else []
    )
    selected_source_pools = loaded_source_pools
    if selected_city:
        with st.container(border=True):
            st.markdown(
                '<p class="pulse-step-title">Item Pools</p>'
                '<p class="pulse-step-desc">Choose which <b>clients</b> of this '
                'city this client can borrow items from. <b>Common</b> is always '
                'included; add others to widen the available items. The client\'s '
                'own rules still apply to borrowed items.</p>',
                unsafe_allow_html=True,
            )
            st.caption("✓ Common — always included")
            # Show pool tokens by the app client each names (city-scoped match).
            _pool_labels = pool_token_client_labels(
                api, selected_city, available_client_pools)
            if not available_client_pools:
                # Say so rather than rendering an empty control: a city whose item
                # list tags every dish `common` has no pools to pick, and silence
                # reads like a bug.
                st.caption(
                    f"{selected_city}'s item list has no per-client pools — every "
                    f"dish in it is shared, so this client already draws from all "
                    f"of it. Pools from other cities are not offered: they name "
                    f"pools inside those cities' lists and would match nothing "
                    f"here."
                )
                selected_source_pools = []
            else:
                selected_source_pools = st.multiselect(
                    "Borrow items from these clients",
                    options=available_client_pools,
                    default=[p for p in loaded_source_pools
                             if p in available_client_pools],
                    key=f"editor_pools_{'new' if is_create_mode else selected_client}",
                    format_func=lambda s: _pool_labels.get(s, s.title()),
                    help="Each option is a client of this city; picking it lets "
                         "this client draw from that client's items. An item is "
                         "eligible if it belongs to Common or any selected pool.",
                )
            try:
                preview = api.pool_preview(selected_source_pools, city=selected_city)
                cats = preview.get('category_counts', {})
                st.markdown(
                    f"**Eligible distinct items:** "
                    f"{preview.get('eligible_item_count', 0)}  \n"
                    f"*Pools: {', '.join(preview.get('active_pools', []))}*"
                )
                if cats:
                    top = sorted(cats.items(), key=lambda kv: -kv[1])
                    st.caption("By category — " + " · ".join(
                        f"{k}: {v}" for k, v in top))
            except Exception as e:
                st.caption(f"(eligible-count preview unavailable: {e})")

    # --- Resolve the config + counters we start from ---
    if not is_create_mode:
        loaded_mode = config.get('counter_mode', 'single')
        loaded_counters = config.get('counters') or [
            _default_counter(0, all_base_slots, const_slots, default_theme_map, default_off_slots)
        ]
        loaded_shared_categories = list(config.get('shared_categories') or [])
        current_version = config.get('version')
        client_key = f"exist_{selected_client}"
    else:
        if not new_client_name.strip():
            st.markdown(
                '<div style="text-align:center;padding:2.5rem;color:#AEAEAE;">'
                'Enter a client name above to start configuring counters.</div>',
                unsafe_allow_html=True,
            )
            return
        loaded_mode = 'single'
        loaded_counters = [
            _default_counter(0, all_base_slots, const_slots, default_theme_map, default_off_slots)
        ]
        loaded_shared_categories = []
        current_version = None
        client_key = "_new_"

    # ============================================================
    # Steps 2 and 3 — once per service
    # ============================================================
    # Step 1 is the site: its city, its services, its cooldown. Everything
    # below is the FOOD, and a site's lunch and its dinner are not the same
    # food — different stations, different categories, different themes. So
    # the counter setup repeats per service, and a one-service site sees no
    # tabs at all, which is exactly the screen it had before.
    def _service_config(meal: str, seed: List[Dict]) -> tuple:
        """Steps 2 and 3 for one service. Returns `(is_multi, counters)`.

        `meal` scopes every widget key: Streamlit keys are global, and lunch's
        category checkboxes would otherwise BE dinner's.
        """
        scope = f"{client_key}__{meal}"
        seed_mode = 'multi' if len(seed) >= 2 else 'single'
        base, const = categories_for_meal(meal, all_base_slots, const_slots)
        meta = dict(metadata, base_slot_names=base, const_slots=const)
        # A new breakfast or snacks counter starts with every row of its
        # service ticked (untick what the site doesn't serve), themed "mix"
        # every day: the lunch themes (chinese, biryani) don't apply there.
        sessions = meal in (BREAKFAST, SNACKS)
        off = () if sessions else default_off_slots
        themes = ({d: 'mix' for d in default_theme_map} if sessions
                  else default_theme_map)
        with st.container(border=True):
            _step_header(
                2, "Cuisine Counter Setup",
                "A single counter serves one cuisine plan. Multiple counters "
                "let you run independent stations, each with its own "
                "categories, frequency, and day themes.",
            )
            choice = st.radio(
                "Counter type",
                ["Single Cuisine Counter", "Multi Cuisine Counter"],
                index=(1 if seed_mode == 'multi' else 0),
                horizontal=True,
                key=f"counter_mode_{scope}",
                label_visibility="collapsed",
            )
            multi = (choice == "Multi Cuisine Counter")
            if multi:
                default_num = min(max(2, len(seed)), max_counters)
                n = int(st.number_input(
                    "Number of counters",
                    min_value=2, max_value=max_counters, value=default_num,
                    step=1, key=f"num_counters_{scope}",
                    help=f"Between 2 and {max_counters} counters.",
                ))
            else:
                n = 1

        _step_header(
            3, "Configure Counters",
            "For each counter, choose its food categories, how many items per "
            "category, and the theme for each weekday.",
        )

        def _seed_at(i: int) -> Dict:
            if i < len(seed):
                return seed[i]
            return _default_counter(i, base, const, themes, off)

        out: List[Dict] = []
        if not multi:
            out.append(render_counter_editor(
                _seed_at(0), 0, meta,
                key_prefix=f"{scope}__c0", show_name=False))
        else:
            # Tab labels reflect the (possibly edited) counter name from the
            # previous rerun, falling back to the seed / default name.
            labels = []
            for i in range(n):
                edited = st.session_state.get(f"cname_{scope}__c{i}")
                labels.append(edited or _seed_at(i).get('name') or f"Counter {i + 1}")
            for i, tab in enumerate(st.tabs(labels)):
                with tab:
                    out.append(render_counter_editor(
                        _seed_at(i), i, meta,
                        key_prefix=f"{scope}__c{i}", show_name=True))
        return multi, out

    by_meal: Dict[str, List[Dict]] = {}
    multi_flags: List[bool] = []
    if len(selected_meals) <= 1:
        meal = (selected_meals or [LUNCH])[0]
        m, cs = _service_config(meal, seed_counters_for(meal, loaded_counters))
        by_meal[meal], multi_flags = cs, [m]
    else:
        note = service_split_note(loaded_counters, selected_meals)
        if note:
            st.caption(note)
        for meal, tab in zip(selected_meals, st.tabs(
                [m.capitalize() for m in selected_meals])):
            with tab:
                m, cs = _service_config(meal, seed_counters_for(meal, loaded_counters))
                by_meal[meal] = cs
                multi_flags.append(m)

    result_counters = counters_for_write(by_meal)
    counter_mode = 'multi' if any(multi_flags) else 'single'
    empty_counters = [c['name'] for c in result_counters if not c['categories']]

    # Fill the rail now that every step's real state is known. `empty_counters`
    # is the editor's OWN readiness test — the same list the save path warns
    # about — so the rail cannot show a tick for work that would not save.
    with rail_slot.container():
        _wizard_rail(
            (selected_client or new_client_name or "").strip(),
            counter_mode, len(result_counters),
            bool(result_counters) and not empty_counters)

    # ============================================================
    # Shared categories (multi-counter only)
    # ============================================================
    # A common category serves the SAME dish on every counter each day: the
    # planner solves the primary counter, then pins its dish for each shared
    # base slot into the others. Only offered for multi-counter clients, and
    # only for base slots present on 2+ counters (a slot on one counter has
    # nothing to sync).
    selected_shared_categories: List[str] = []
    if counter_mode == 'multi':
        from collections import Counter as _Counter
        # Counted WITHIN a service, not across the flattened list. Sharing
        # pins the primary counter's dish onto its siblings for the same day's
        # same service; a slot that lunch has once and dinner has once is on
        # two counters and shareable on neither.
        shareable = sorted({
            s for counters in by_meal.values()
            for s, n in _Counter(
                x for c in counters for x in (c.get('categories') or [])
            ).items() if n >= 2
        })
        shareable_sorted = sorted(
            shareable,
            key=lambda s: DISPLAY_SLOT_ORDER.index(s)
            if s in DISPLAY_SLOT_ORDER else 999,
        )
        with st.container(border=True):
            st.markdown(
                '<p class="pulse-step-title">Shared categories</p>'
                '<p class="pulse-step-desc">Turn on to serve the same dish on '
                'every counter for the chosen categories each day (the primary '
                'counter decides; the others follow).</p>',
                unsafe_allow_html=True,
            )
            share_on = st.toggle(
                "Share common categories across counters",
                value=bool(loaded_shared_categories),
                key=f"share_toggle_{client_key}",
            )
            if share_on:
                if shareable_sorted:
                    selected_shared_categories = st.multiselect(
                        "Categories shared across counters",
                        options=shareable_sorted,
                        default=[s for s in loaded_shared_categories
                                 if s in shareable_sorted],
                        key=f"share_cats_{client_key}",
                        format_func=display_label_for_slot_id,
                        help="Only categories present on 2+ counters can be "
                             "shared.",
                    )
                else:
                    st.caption("No category is present on 2 or more counters "
                               "yet — add a common category to share it.")

    # ============================================================
    # Add-on features (stored in clients.features)
    # ============================================================
    loaded_features = normalize_features((config or {}).get('features'))
    selected_features = dict(loaded_features)
    if not is_create_mode:
        with st.container(border=True):
            st.markdown(
                '<p class="pulse-step-title">Add-on features</p>'
                '<p class="pulse-step-desc">Which extra sections the planner '
                'shows for this client. Turning one off only hides it: the '
                'banned-vegetable rule still applies to every menu.</p>',
                unsafe_allow_html=True,
            )
            for key, label in FEATURE_LABELS.items():
                selected_features[key] = st.toggle(
                    label, value=loaded_features[key],
                    key=f"feature_{key}_{client_key}")

    # ============================================================
    # Action bar
    # ============================================================
    st.markdown("")

    if not is_create_mode:
        dirty = (
            selected_features != loaded_features or
            counter_mode != loaded_mode
            or selected_city != loaded_city
            or serve_weekends != loaded_serve_weekends
            or sorted(selected_meals) != sorted(loaded_meals)
            or item_cooldown_days != loaded_cooldown
            or sorted(selected_source_pools) != sorted(loaded_source_pools)
            or sorted(selected_shared_categories) != sorted(loaded_shared_categories)
            or not _counters_equal(result_counters, loaded_counters)
        )
        if dirty:
            st.markdown(
                '<div class="pulse-changes">&#9679; Unsaved changes</div>',
                unsafe_allow_html=True,
            )

    if empty_counters:
        st.markdown(
            f'<p class="pulse-hint warn">Every counter needs at least one '
            f'food category. Missing: '
            # Counter names are free text typed by an admin, and this block
            # renders with unsafe_allow_html — escape before interpolating so a
            # name containing markup cannot execute. Every other raw-HTML site
            # in the app already does this (ui/formatters.py, app.py).
            f'{", ".join(html.escape(n) for n in empty_counters)}.</p>',
            unsafe_allow_html=True,
        )

    if is_create_mode:
        col_create, col_reset = st.columns(2)
        with col_create:
            create_clicked = st.button(
                "Create Client", type="primary",
                key="editor_create_btn", use_container_width=True,
            )
        with col_reset:
            reset_clicked = st.button(
                "Reset Setup", key="editor_reset_new", use_container_width=True,
            )

        if create_clicked:
            name = new_client_name.strip()
            if not name:
                st.error("Enter a client name.")
            elif name in clients:
                st.error(f"Client '{name}' already exists.")
            elif empty_counters:
                st.error("Give every counter at least one food category.")
            else:
                try:
                    api.create_client(
                        name, counter_mode=counter_mode, counters=result_counters,
                        city=selected_city, serve_weekends=serve_weekends,
                        meals=selected_meals,
                        item_cooldown_days=item_cooldown_days,
                        source_pools=selected_source_pools,
                        is_launch_site=launch_mode,
                        shared_categories=selected_shared_categories,
                    )
                    st.cache_data.clear()
                    st.session_state['editor_success_msg'] = (
                        f"Client '{name}' created with "
                        f"{len(result_counters)} counter"
                        f"{'s' if len(result_counters) != 1 else ''}."
                    )
                    _clear_new_client_state()
                    st.rerun()
                except Exception as e:
                    st.error(f"Create failed: {e}")

        if reset_clicked:
            _clear_new_client_state()
            st.rerun()

    else:
        # Delete also erases the client's saved menus; neither can be undone.
        confirmed = st.checkbox(
            f"Allow Reset and Delete for {selected_client} (Delete also erases "
            "its saved menus; neither can be undone)",
            key=f"editor_confirm_destructive_{selected_client}")
        col_save, col_reset, col_delete = st.columns(3)
        with col_save:
            save_clicked = st.button(
                "Save", type="primary",
                key="editor_save_all", use_container_width=True,
            )
        with col_reset:
            reset_clicked = st.button(
                "Reset to Defaults", key="editor_reset_all",
                use_container_width=True, disabled=not confirmed,
            )
        with col_delete:
            delete_clicked = st.button(
                "Delete Client", key="editor_delete_btn",
                use_container_width=True, disabled=not confirmed,
            )

        if save_clicked:
            if empty_counters:
                st.error("Give every counter at least one food category.")
            else:
                payload = {
                    'version': current_version,
                    'counter_mode': counter_mode,
                    'counters': result_counters,
                    'city': selected_city,
                    'serve_weekends': serve_weekends,
                    'meals': selected_meals,
                    'item_cooldown_days': item_cooldown_days,
                    'source_pools': selected_source_pools,
                    'shared_categories': selected_shared_categories,
                    'features': selected_features,
                }
                try:
                    api.update_client_config(selected_client, payload)
                    st.session_state['editor_success_msg'] = (
                        f"Configuration saved for {selected_client}."
                    )
                    st.rerun()
                except Exception as e:
                    st.error(f"Save failed: {e}")

        if reset_clicked:
            payload = {
                'version': current_version,
                'counter_mode': 'single',
                'counters': [
                    _default_counter(0, all_base_slots, const_slots, default_theme_map, default_off_slots)
                ],
                'shared_categories': [],
            }
            try:
                api.update_client_config(selected_client, payload)
                st.session_state['editor_success_msg'] = (
                    f"Reset {selected_client} to a single default counter."
                )
                # Drop the per-widget state for this client so the reloaded
                # defaults render instead of the stale edited values.
                _clear_client_state(client_key)
                st.rerun()
            except Exception as e:
                st.error(f"Reset failed: {e}")

        if delete_clicked:
            try:
                api.delete_client(selected_client)
                st.cache_data.clear()
                st.session_state['editor_success_msg'] = (
                    f"Client '{selected_client}' deleted."
                )
                st.rerun()
            except Exception as e:
                st.error(f"Delete failed: {e}")


def _clear_new_client_state() -> None:
    """Drop all widget state tied to the in-progress new client."""
    for key in list(st.session_state.keys()):
        if key == 'editor_new_client_name' or '_new_' in key:
            st.session_state.pop(key, None)


def _clear_client_state(client_key: str) -> None:
    """Drop per-counter widget state for a specific client key."""
    for key in list(st.session_state.keys()):
        if client_key in key:
            st.session_state.pop(key, None)
