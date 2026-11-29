"""Project the server's local shipyard policy into the native 3712181 UI."""

import builtins as _evejs_shipyard_builtins
import hashlib as _evejs_shipyard_hashlib
import json as _evejs_shipyard_json
from time import monotonic as _evejs_shipyard_monotonic
from types import FunctionType as _evejs_shipyard_function
from types import SimpleNamespace as _evejs_shipyard_record


_EVEJS_MINI_BERTH = 88069
_EVEJS_SHIPYARD_TYPES = frozenset((_EVEJS_MINI_BERTH, 88070, 88071))
_EVEJS_SHELTER_TYPES = frozenset((88093, 88094))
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

    def initialize(self):
        if self._build_entries:
            return original(self)
        profile = _evejs_shipyard_profile(self._service_manager, self._session)
        shelters = _evejs_shipyard_profile_rows((profile or {}).get("shelters"), _EVEJS_SHELTER_TYPES)
        build_rows = (*_evejs_shipyard_facilities(profile), *shelters)
        enabled_type_ids = frozenset(row["facility_type_id"] for row in build_rows if row.get("build_enabled") is True)
        if not enabled_type_ids:
            return original(self)

        # This clone gives only the native menu enumeration a local predicate.
        # Other tasks and menus continue to see the exact source publication flags.
        try:
            native_types = namespace["evetypes"]
            scoped_types = _evejs_shipyard_record(
                IsPublished=lambda type_id: type_id in enabled_type_ids or native_types.IsPublished(type_id),
            )
            scoped_initialize = _evejs_shipyard_function(
                original.__code__, dict(namespace, evetypes=scoped_types),
                original.__name__, original.__defaults__, original.__closure__,
            )
        except (AttributeError, KeyError, TypeError):
            return original(self)
        return scoped_initialize(self)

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
