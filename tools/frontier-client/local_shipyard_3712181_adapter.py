"""Project the server's local Mini Berth policy into the native 3712181 UI."""

import builtins as _evejs_shipyard_builtins
import hashlib as _evejs_shipyard_hashlib
import json as _evejs_shipyard_json
from time import monotonic as _evejs_shipyard_monotonic
from types import FunctionType as _evejs_shipyard_function
from types import SimpleNamespace as _evejs_shipyard_record


_EVEJS_MINI_BERTH = 88069
_EVEJS_MINI_BERTH_RECIPES = {1009: 87847, 10084216: 84216}


def _evejs_shipyard_profile(manager, active_session):
    try:
        character_id = active_session.charid
        if not character_id:
            return None
        profile = manager.RemoteSvc("deploymentMgr").get_local_shipyard_profile()
        if (active_session.charid == character_id and isinstance(profile, dict)
                and profile.get("facility_type_id") == _EVEJS_MINI_BERTH):
            return profile
    except Exception:
        # Old servers and disconnected sessions retain the native catalogs.
        pass
    return None


def _evejs_shipyard_slots(slots):
    items = []
    run_counts = set()
    for type_id, slot in slots.items():
        quantity = slot["quantity_per_run"]
        maximum = slot["max_storable_quantity"]
        if (type(type_id) is not int or type_id <= 0 or slot["type_id"] != type_id
                or type(quantity) is not int or type(maximum) is not int
                or quantity <= 0 or maximum < quantity or maximum % quantity):
            raise ValueError("Invalid Mini Berth recipe slot")
        run_counts.add(maximum // quantity)
        items.append(_evejs_shipyard_record(typeID=type_id, quantity=quantity))
    if len(run_counts) != 1:
        raise ValueError("Inconsistent Mini Berth recipe capacity")
    return tuple(items), run_counts.pop()


def _evejs_shipyard_recipe(source):
    blueprint_id = source["blueprint_id"]
    primary_type = _EVEJS_MINI_BERTH_RECIPES[blueprint_id]
    run_time = source["run_time"]
    if type(run_time) is not int or run_time <= 0 or set(source["outputs"]) != {primary_type}:
        raise ValueError("Invalid Mini Berth recipe")
    fields = {key: source[key] for key in ("blueprint_id", "inputs", "outputs", "run_time")}
    payload = _evejs_shipyard_json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    if _evejs_shipyard_hashlib.sha256(payload.encode("utf-8")).hexdigest() != source["content_hash"]:
        raise ValueError("Mini Berth recipe digest mismatch")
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
        if not profile or profile.get("build_enabled") is not True:
            return original(self)

        # This clone gives only the native menu enumeration a local predicate.
        # Other tasks and menus continue to see the exact source publication flags.
        try:
            native_types = namespace["evetypes"]
            scoped_types = _evejs_shipyard_record(
                IsPublished=lambda type_id: type_id == _EVEJS_MINI_BERTH or native_types.IsPublished(type_id),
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
    cache_key, cache_until, cached_catalog = None, 0, (False, {}, ())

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
        assignments = {}
        definitions = profile.get("blueprints") if profile else None
        if isinstance(definitions, (list, tuple)):
            for source in definitions:
                try:
                    blueprint_id, recipe, assignment = _evejs_shipyard_recipe(source)
                    recipes[blueprint_id] = recipe
                    assignments[blueprint_id] = assignment
                except (KeyError, TypeError, ValueError):
                    # One invalid assignment must leave other valid recipes usable.
                    continue
        enabled = bool(profile and profile.get("production_enabled") is True)
        cached_catalog = (enabled, recipes, tuple(assignments.values()))
        cache_key = key
        cache_until = now + (5 if profile else 1)
        return cached_catalog

    def get_facility_data(facility_type_id):
        native = original_facility(facility_type_id)
        if facility_type_id == _EVEJS_MINI_BERTH:
            enabled, _, assignments = catalog()
            if enabled and assignments:
                return _evejs_shipyard_record(blueprints=assignments)
        return native

    def get_blueprint_data(blueprint_id):
        try:
            return original_recipe(blueprint_id)
        except KeyError:
            if blueprint_id in _EVEJS_MINI_BERTH_RECIPES:
                _, recipes, _ = catalog()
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
