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
            hybrid = site_id > 0 and row.get("uses_network_node_placement_mode") is True
            catalog[type_id] = (site_id, dict(cost), hybrid)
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
    native_entry = namespace["BuildEntryController"]

    def sites(site_type_ids):
        # Direct rows use the completed type as a private lookup key in the native
        # enumeration. The resulting card always has a null site for direct placement.
        return {**native_sites(site_type_ids),
                **{type_id: definition[0] or type_id for type_id, definition in catalog.items()}}

    def entry(**fields):
        definition = catalog.get(fields["type_id"])
        if definition:
            site_id, cost, hybrid = definition
            fields["site_type_id"] = site_id or None
            fields["required_materials"] = dict(cost)
            result = native_entry(**fields)
            if hybrid:
                result._evejs_network_node_placement = True
            return result
        return native_entry(**fields)

    return {"get_assembly_site_type_ids_dict": sites, "BuildEntryController": entry}


def _evejs_install_hybrid_build_cost_label(info_panel):
    original = info_panel._get_cost_label_text

    def cost_label(self):
        if getattr(self._controller, "_evejs_network_node_placement", False):
            # The card precedes the choice of actual placement coordinates.
            return "Build or Placement Cost"
        return original(self)

    info_panel._get_cost_label_text = cost_label


def _evejs_install_hybrid_node_preview(deployment_entity, context):
    original = deployment_entity._get_advisory_conflict
    namespace = original.__globals__
    native_validate = namespace["placement_rules"].validate_position
    node_type = namespace["inv_const"].typeNetworkNode

    def validate_position(candidate_position, nearby_bases, **kwargs):
        def eligible_owned_node(cr_data):
            activation = getattr(cr_data, "component_activate", None)
            return (getattr(cr_data, "ownerID", None) == context.character_id
                    and getattr(cr_data, "assembly_status", None) != 5
                    and not (activation and activation[1]))

        # The server uses these Nodes to select direct placement or a site.
        # Native stargate, foreign-base and separate geometry checks still run.
        other_bases = tuple(base for base in nearby_bases if not eligible_owned_node(base[1]))
        return native_validate(candidate_position, other_bases, **kwargs)

    scoped = _evejs_shipyard_function(
        original.__code__,
        dict(namespace, placement_rules=_evejs_shipyard_record(validate_position=validate_position)),
        original.__name__, original.__defaults__, original.__closure__,
    )

    def advisory(self, type_id, candidate_position, ballpark):
        if (type_id == node_type and type_id in context.type_ids and context.session is not None
                and context.character_id == getattr(context.session, "charid", None)):
            return scoped(self, type_id, candidate_position, ballpark)
        return original(self, type_id, candidate_position, ballpark)

    deployment_entity._get_advisory_conflict = advisory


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
    hybrid_context = _evejs_shipyard_record(session=None, character_id=None, type_ids=frozenset())
    _evejs_install_assembly_build_claims(browse, namespace)
    selection_container = namespace.get("BuildModeSelectionContainer")
    if selection_container is not None:
        _evejs_add_assembly_build_tabs(selection_container)
    try:
        from frontier.base_building.client.build.browse_mode.build_card import BuildInfoPanel
        _evejs_install_hybrid_build_cost_label(BuildInfoPanel)
    except (AttributeError, ImportError):
        pass
    try:
        from frontier.base_building.client.build.placement_mode.entity import DeploymentEntity
        _evejs_install_hybrid_node_preview(DeploymentEntity, hybrid_context)
    except (AttributeError, ImportError, KeyError):
        pass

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
        hybrid_context.session = self._session
        hybrid_context.character_id = self._session.charid
        hybrid_context.type_ids = frozenset(type_id for type_id, (_, _, hybrid) in catalog.items() if hybrid)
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
