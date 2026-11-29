"""Project local shipyard and Smart Assembly catalogs into the 3712181 UI."""

import builtins as _evejs_shipyard_builtins
import hashlib as _evejs_shipyard_hashlib
import json as _evejs_shipyard_json
from time import monotonic as _evejs_shipyard_monotonic
from types import FunctionType as _evejs_shipyard_function
from types import SimpleNamespace as _evejs_shipyard_record


_EVEJS_MINI_BERTH = 88069
_EVEJS_SHIPYARD_TYPES = frozenset((_EVEJS_MINI_BERTH, 88070, 88071))
_EVEJS_SHELTER_TYPES = frozenset((88093, 88094))
_EVEJS_ASSEMBLY_BUILD_GROUPS = (4852, 4856)
_EVEJS_V1_MINI_BERTH_RECIPES = {1009: 87847, 10084216: 84216}


def _evejs_shipyard_profile(manager, active_session):
    try:
        character_id = active_session.charid
        if not character_id:
            return None
        profile = manager.RemoteSvc("deploymentMgr").get_local_shipyard_profile()
        if active_session.charid == character_id and isinstance(profile, dict):
            return profile
    except Exception:
        # Old servers and disconnected sessions retain the native catalogs.
        pass
    return None


def _evejs_shipyard_facilities(profile):
    if not profile:
        return ()
    if "facilities" not in profile:
        if profile.get("facility_type_id") == _EVEJS_MINI_BERTH:
            return (profile,)
        return ()
    return _evejs_shipyard_profile_rows(profile["facilities"], _EVEJS_SHIPYARD_TYPES)


def _evejs_shipyard_profile_rows(rows, allowed_types):
    if not isinstance(rows, (list, tuple)):
        return ()
    return tuple(row for row in rows if isinstance(row, dict)
                 and type(row.get("facility_type_id")) is int
                 and row["facility_type_id"] in allowed_types)


def _evejs_assembly_build_catalog(manager, active_session):
    try:
        character_id = active_session.charid
        if not character_id:
            return None
        rows = manager.RemoteSvc("deploymentMgr").get_local_smart_assembly_build_catalog()
        if active_session.charid != character_id or not isinstance(rows, (list, tuple)):
            return None
    except Exception:
        return None

    catalog = {}
    denied_type_ids = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        type_id = row.get("type_id")
        if type(type_id) is not int or type_id <= 0:
            continue
        if row.get("build_enabled") is False:
            denied_type_ids.add(type_id)
            continue
        site_id = row.get("construction_site_type_id")
        cost = row.get("construction_cost")
        if (row.get("build_enabled") is True and type(site_id) is int and site_id >= 0
                and isinstance(cost, dict) and cost
                and all(type(material) is int and material > 0 and type(quantity) is int and quantity > 0
                        for material, quantity in cost.items())):
            catalog[type_id] = (site_id, dict(cost))
    for type_id in denied_type_ids:
        catalog.pop(type_id, None)
    return catalog, denied_type_ids


def _evejs_add_assembly_build_tabs(selection_container):
    original = getattr(selection_container, "_layout", None)
    if not isinstance(original, _evejs_shipyard_function) or "BUILD_GROUPS" not in original.__globals__:
        return

    def layout(self):
        native_groups = original.__globals__["BUILD_GROUPS"]
        additional_groups = [group for group in _EVEJS_ASSEMBLY_BUILD_GROUPS
                             if group not in native_groups and self._entries_by_group.get(group)]
        if not additional_groups:
            return original(self)
        # The stock grouping and labels still come from the type's FSD group.
        scoped_layout = _evejs_shipyard_function(
            original.__code__, dict(original.__globals__, BUILD_GROUPS=[*native_groups, *additional_groups]),
            original.__name__, original.__defaults__, original.__closure__,
        )
        return scoped_layout(self)

    selection_container._layout = layout


def _evejs_build_catalog_overrides(namespace, catalog):
    native_sites = namespace["get_assembly_site_type_ids_dict"]
    native_cost = namespace["get_construction_cost"]
    native_entry = namespace["BuildEntryController"]
    costs = {site_id or type_id: cost for type_id, (site_id, cost) in catalog.items()}
    costs.update({type_id: cost for type_id, (_, cost) in catalog.items()})

    def sites(site_type_ids):
        # Direct rows use the completed type as a private lookup key in the native
        # enumeration. The resulting card always has a null site for direct placement.
        return {**native_sites(site_type_ids),
                **{type_id: site_id or type_id for type_id, (site_id, _) in catalog.items()}}

    def cost(type_id):
        return dict(costs[type_id]) if type_id in costs else native_cost(type_id)

    def entry(**fields):
        definition = catalog.get(fields["type_id"])
        if definition:
            fields["site_type_id"] = definition[0] or None
        return native_entry(**fields)

    return {"get_assembly_site_type_ids_dict": sites, "get_construction_cost": cost,
            "BuildEntryController": entry}


def _evejs_install_assembly_build_claims(browse, namespace):
    original = getattr(browse, "_update_claimed_packs", None)
    body = getattr(original, "__wrapped__", None)
    if not isinstance(body, _evejs_shipyard_function):
        return
    native_pack = namespace["get_building_pack_for_type_id"]
    threaded = namespace["threadutils"].threaded

    def update_claimed_packs(self):
        approved = getattr(self, "_evejs_assembly_build_approved", ())
        if not approved:
            return original(self)

        def get_pack(type_id):
            return None if type_id in approved else native_pack(type_id)

        scoped_update = _evejs_shipyard_function(
            body.__code__, dict(body.__globals__, get_building_pack_for_type_id=get_pack),
            body.__name__, body.__defaults__, body.__closure__,
        )
        return threaded(scoped_update)(self)

    browse._update_claimed_packs = update_claimed_packs


def _evejs_shipyard_slots(slots):
    if not isinstance(slots, dict):
        raise ValueError("Invalid shipyard recipe slots")
    items = []
    run_counts = set()
    for type_id, slot in slots.items():
        quantity = slot["quantity_per_run"]
        maximum = slot["max_storable_quantity"]
        if (type(type_id) is not int or type_id <= 0 or slot["type_id"] != type_id
                or type(quantity) is not int or type(maximum) is not int
                or quantity <= 0 or maximum < quantity or maximum % quantity):
            raise ValueError("Invalid shipyard recipe slot")
        run_counts.add(maximum // quantity)
        items.append(_evejs_shipyard_record(typeID=type_id, quantity=quantity))
    if len(run_counts) != 1:
        raise ValueError("Inconsistent shipyard recipe capacity")
    return tuple(sorted(items, key=lambda item: item.typeID)), run_counts.pop()


def _evejs_shipyard_recipe(source, is_v1):
    blueprint_id = source["blueprint_id"]
    primary_type = (_EVEJS_V1_MINI_BERTH_RECIPES[blueprint_id] if is_v1 else source["primary_type_id"])
    run_time = source["run_time"]
    if (type(blueprint_id) is not int or blueprint_id <= 0 or type(primary_type) is not int
            or type(run_time) is not int or run_time <= 0 or primary_type not in source["outputs"]):
        raise ValueError("Invalid shipyard recipe")
    fields = {key: source[key] for key in ("blueprint_id", "inputs", "outputs", "run_time")}
    payload = _evejs_shipyard_json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    if _evejs_shipyard_hashlib.sha256(payload.encode("utf-8")).hexdigest() != source["content_hash"]:
        raise ValueError("Shipyard recipe digest mismatch")
    inputs, max_input_runs = _evejs_shipyard_slots(source["inputs"])
    outputs, max_output_runs = _evejs_shipyard_slots(source["outputs"])
    recipe = _evejs_shipyard_record(
        inputs=inputs, outputs=outputs, runTime=run_time, primaryTypeID=primary_type,
        name=None, icon=None,
    )
    assignment = _evejs_shipyard_record(
        blueprintID=blueprint_id, maxInputRuns=max_input_runs, maxOutputRuns=max_output_runs,
    )
    return blueprint_id, recipe, assignment


def _evejs_install_shipyard_build_menu(namespace):
    browse = namespace["BrowseViewMode"]
    original = browse._initialize_build_entries
    _evejs_install_assembly_build_claims(browse, namespace)
    selection_container = namespace.get("BuildModeSelectionContainer")
    if selection_container is not None:
        _evejs_add_assembly_build_tabs(selection_container)

    def initialize(self):
        if self._build_entries:
            return original(self)
        build_catalog = _evejs_assembly_build_catalog(self._service_manager, self._session)
        if build_catalog is None:
            catalog, denied_type_ids = {}, set()
            profile = _evejs_shipyard_profile(self._service_manager, self._session)
            shelters = _evejs_shipyard_profile_rows((profile or {}).get("shelters"), _EVEJS_SHELTER_TYPES)
            build_rows = (*_evejs_shipyard_facilities(profile), *shelters)
            enabled_type_ids = {row["facility_type_id"] for row in build_rows if row.get("build_enabled") is True}
        else:
            catalog, denied_type_ids = build_catalog
            enabled_type_ids = set(catalog)
        self._evejs_assembly_build_approved = enabled_type_ids if build_catalog is not None else ()
        if not enabled_type_ids and not denied_type_ids:
            return original(self)

        # This clone gives only the native menu enumeration a local predicate.
        # Other tasks and menus continue to see the exact source publication flags.
        try:
            native_types = namespace["evetypes"]
            scoped_types = _evejs_shipyard_record(
                IsPublished=lambda type_id: type_id not in denied_type_ids
                and (type_id in enabled_type_ids or native_types.IsPublished(type_id)),
            )
            scoped_globals = dict(namespace, evetypes=scoped_types)
            if catalog:
                scoped_globals.update(_evejs_build_catalog_overrides(namespace, catalog))
            scoped_initialize = _evejs_shipyard_function(
                original.__code__, scoped_globals,
                original.__name__, original.__defaults__, original.__closure__,
            )
        except (AttributeError, KeyError, TypeError):
            return original(self)
        result = scoped_initialize(self)
        if denied_type_ids:
            # The native Network Node card is created before the publication check.
            self._build_entries[:] = [entry for entry in self._build_entries if entry.type_id not in denied_type_ids]
        return result

    browse._initialize_build_entries = initialize


def _evejs_install_shipyard_industry(namespace):
    original_facility = namespace["get_facility_data"]
    original_recipe = namespace["get_blueprint_data"]
    cache_key, cache_until, cached_catalog = None, 0, ({}, {})

    def catalog():
        nonlocal cache_key, cache_until, cached_catalog
        manager = namespace.get("sm") or getattr(_evejs_shipyard_builtins, "sm", None)
        active_session = namespace.get("session") or getattr(_evejs_shipyard_builtins, "session", None)
        key = (id(manager), id(active_session), getattr(active_session, "sid", None),
               getattr(active_session, "charid", None))
        now = _evejs_shipyard_monotonic()
        if key == cache_key and now < cache_until:
            return cached_catalog
        profile = _evejs_shipyard_profile(manager, active_session)
        recipes = {}
        enabled_facilities = {}
        is_v1 = bool(profile and "facilities" not in profile)
        for facility in _evejs_shipyard_facilities(profile):
            definitions = facility.get("blueprints")
            if not isinstance(definitions, (list, tuple)):
                continue
            assignments = {}
            for source in definitions:
                try:
                    blueprint_id, recipe, assignment = _evejs_shipyard_recipe(source, is_v1)
                    # Native definitions are global. Facility-specific caps stay on the assignment.
                    if recipes.setdefault(blueprint_id, recipe) == recipe:
                        assignments[blueprint_id] = assignment
                except (KeyError, TypeError, ValueError):
                    # One invalid assignment must leave other valid recipes usable.
                    continue
            if facility.get("production_enabled") is True and assignments:
                enabled_facilities[facility["facility_type_id"]] = tuple(assignments.values())
        cached_catalog = (enabled_facilities, recipes)
        cache_key = key
        cache_until = now + (5 if profile else 1)
        return cached_catalog

    def get_facility_data(facility_type_id):
        native = original_facility(facility_type_id)
        if facility_type_id in _EVEJS_SHIPYARD_TYPES:
            facilities, _ = catalog()
            if facility_type_id in facilities:
                return _evejs_shipyard_record(blueprints=facilities[facility_type_id])
        return native

    def get_blueprint_data(blueprint_id):
        try:
            return original_recipe(blueprint_id)
        except KeyError:
            _, recipes = catalog()
            if blueprint_id in recipes:
                # A previous job still needs its output names and icons when disabled.
                return recipes[blueprint_id]
            raise

    namespace["get_facility_data"] = get_facility_data
    namespace["get_blueprint_data"] = get_blueprint_data


def _evejs_install_local_shipyard(namespace, member):
    if member == "build":
        _evejs_install_shipyard_build_menu(namespace)
    elif member == "industry":
        _evejs_install_shipyard_industry(namespace)
