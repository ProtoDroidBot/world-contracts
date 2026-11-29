"""Expose staged legacy ship layouts, module boxes and turrets to Creation fitting."""

from functools import wraps
import logging
from types import MappingProxyType


_reflex_creation_catalog_log = logging.getLogger(__name__)
_NATIVE_WEAPON_TYPE_ID = 95317


class _ReflexCreationRow:
    __slots__ = ("_values",)

    def __init__(self, **values):
        object.__setattr__(self, "_values", MappingProxyType(values))

    def __getattr__(self, name):
        try:
            return self._values[name]
        except KeyError as error:
            raise AttributeError(name) from error

    def __setattr__(self, name, value):
        raise AttributeError("Creation catalog rows are read-only")

    def __delattr__(self, name):
        raise AttributeError("Creation catalog rows are read-only")


def _reflex_creation_transform(row, **fields):
    return _ReflexCreationRow(
        position=tuple(row["position"]), rotation=tuple(row["rotation"]), **fields,
    )


def _reflex_creation_part(row):
    return _ReflexCreationRow(
        variant=row["variant"],
        cells=tuple(_ReflexCreationRow(**cell) for cell in row["cells"]),
        cell_origin=tuple(row["cell_origin"]),
        hardpoints=MappingProxyType({
            name: tuple(_reflex_creation_transform(locator) for locator in locators)
            for name, locators in row["hardpoints"].items()
        }),
        connectors=MappingProxyType({
            int(key): _ReflexCreationRow(
                kind=connector["kind"], locator=_reflex_creation_transform(connector["locator"]),
            )
            for key, connector in row.get("connectors", {}).items()
        }),
        mirror_plane=row.get("mirror_plane"),
    )


def _reflex_creation_interior(row):
    return _reflex_creation_transform(
        row, type_id=row["type_id"], part_id=row["part_id"],
        hardpoints=tuple(
            _reflex_creation_transform(
                locator, part_id=locator["part_id"], exterior_type_id=locator.get("exterior_type_id"),
            )
            for locator in row["hardpoints"]
        ),
    )


def _reflex_creation_template(row):
    restrictions = row["restrictions"]
    return _ReflexCreationRow(
        parts=MappingProxyType({
            int(key): _reflex_creation_transform(
                part, type_id=part["type_id"], mirrored=part.get("mirrored", False),
            )
            for key, part in row["parts"].items()
        }),
        connections=tuple(_ReflexCreationRow(**connection) for connection in row.get("connections", ())),
        interior_modules=tuple(_reflex_creation_interior(module) for module in row["interior_modules"]),
        restrictions=_ReflexCreationRow(
            by_type=MappingProxyType({
                int(key): _ReflexCreationRow(min=rule.get("min"), max=rule.get("max"))
                for key, rule in restrictions["by_type"].items()
            }),
            by_capability=MappingProxyType({
                key: _ReflexCreationRow(min=rule.get("min"), max=rule.get("max"))
                for key, rule in restrictions["by_capability"].items()
            }),
        ),
        cargo=tuple(_ReflexCreationRow(**cargo) for cargo in row.get("cargo", ())),
        fuel=_ReflexCreationRow(**row["fuel"]) if row.get("fuel") else None,
    )


def _reflex_creation_catalog_with_rows(load_native, rows):
    last_native, last_overlay = None, None

    @wraps(load_native)
    def load_catalog():
        nonlocal last_native, last_overlay
        native = load_native()
        if native is last_native:
            return last_overlay
        overlay = native
        try:
            if native is not None:
                entries = dict(native.items())
                for type_id, row in rows.items():
                    entries.setdefault(type_id, row)
                overlay = MappingProxyType(entries)
        except Exception:
            _reflex_creation_catalog_log.exception("Could not add legacy ship rows to %s", load_native.__name__)
        last_native, last_overlay = native, overlay
        return overlay

    return load_catalog


def _reflex_creation_modules_with_legacy_types(load_native, catalog):
    last_native, last_overlay = None, None

    @wraps(load_native)
    def load_catalog():
        nonlocal last_native, last_overlay
        native = load_native()
        if native is last_native:
            return last_overlay
        overlay = native
        if native is not None:
            rows = {}
            try:
                donor = native[catalog["mesh_type_id"]]
                box = _ReflexCreationRow(
                    occupancy=donor.occupancy,
                    placement=donor.placement,
                    behavior="generic",
                    system="engineering",
                    evejs_legacy_box=True,
                )
                rows.update(dict.fromkeys(catalog["legacy_box_type_ids"], box))
            except Exception:
                _reflex_creation_catalog_log.exception("Could not add legacy Creation module boxes")
            try:
                # Native fitting classifies this FSD placement by its exterior type.
                turret = _ReflexCreationRow(
                    placement=native[_NATIVE_WEAPON_TYPE_ID].placement,
                    behavior="generic",
                    system="weapons",
                    evejs_legacy_turret=True,
                )
                rows.update(dict.fromkeys(catalog["legacy_turret_type_ids"], turret))
            except Exception:
                _reflex_creation_catalog_log.exception("Could not add legacy Creation turrets")
            if rows:
                try:
                    entries = dict(native.items())
                    for type_id, row in rows.items():
                        entries.setdefault(type_id, row)
                    overlay = MappingProxyType(entries)
                except Exception:
                    _reflex_creation_catalog_log.exception("Could not overlay legacy Creation module types")
        last_native, last_overlay = native, overlay
        return overlay

    return load_catalog


def _evejs_install_3712181_reflex_creation_catalog(namespace, catalog):
    try:
        if catalog["build"] != 3712181:
            raise ValueError("Unexpected legacy ship Creation catalog build")
        native_parts = namespace["get_creation_parts"]
        native_templates = namespace["get_creation_templates"]
    except (KeyError, TypeError, ValueError):
        _reflex_creation_catalog_log.exception("Could not load the legacy ship Creation catalog")
        return

    parts, templates = {}, {}
    for type_key, ship in catalog["ships"].items():
        try:
            type_id = int(type_key)
            template = ship["template"]
            part = ship["parts"][type_key]
            if template["_key"] != type_id or part["_key"] != type_id:
                raise ValueError("Unexpected legacy ship Creation catalog type")
            part_row = _reflex_creation_part(part)
            template_row = _reflex_creation_template(template)
            parts[type_id], templates[type_id] = part_row, template_row
        except (KeyError, TypeError, ValueError):
            _reflex_creation_catalog_log.exception("Could not add legacy ship %s to Creation", type_key)

    # The native singular accessors delegate to the module-level loaders.
    namespace["get_creation_parts"] = _reflex_creation_catalog_with_rows(native_parts, parts)
    namespace["get_creation_templates"] = _reflex_creation_catalog_with_rows(native_templates, templates)
    try:
        namespace["get_creation_modules"] = _reflex_creation_modules_with_legacy_types(
            namespace["get_creation_modules"], catalog["legacy_boxes"],
        )
    except (KeyError, TypeError):
        _reflex_creation_catalog_log.exception("Could not install the legacy Creation box catalog")


def _evejs_install_3712181_legacy_creation_mesh(namespace, boxes):
    resolve_native = namespace["placeholder_path"]
    type_ids = frozenset(boxes["legacy_box_type_ids"])
    donor_type_id = boxes["mesh_type_id"]

    @wraps(resolve_native)
    def placeholder_path(type_id):
        if type_id in type_ids:
            try:
                from frontier.creation.common.data_loader import get_creation_module

                if getattr(get_creation_module(type_id), "evejs_legacy_box", False):
                    path = resolve_native(donor_type_id)
                    if path:
                        return path
            except Exception:
                _reflex_creation_catalog_log.exception("Could not resolve legacy box mesh for %s", type_id)
        return resolve_native(type_id)

    namespace["placeholder_path"] = placeholder_path


class _CapsuleHangarInventory:
    def __init__(self, inventory, capsule_id, station_id, flag_id):
        object.__setattr__(self, "_inventory", inventory)
        object.__setattr__(self, "_capsule_id", capsule_id)
        object.__setattr__(self, "_station_id", station_id)
        object.__setattr__(self, "_inventory_cache_service", self)
        object.__setattr__(self, "_source_flag_id", flag_id)

    def GetInventoryFromId(self, item_id):
        source_id = self._station_id if item_id == self._capsule_id else item_id
        return self._inventory._inventory_cache_service.GetInventoryFromId(source_id)

    def __getattr__(self, name):
        return getattr(self._inventory, name)

    def __setattr__(self, name, value):
        if name == "_loaded_id" and value == self._capsule_id:
            value = self._station_id
        setattr(self._inventory, name, value)


def _capsule_fitting_context(view, capsule_type_id):
    creation = view._scene_creation()
    if getattr(creation, "type_id", None) != capsule_type_id:
        return False, None

    session = view._draft_session._session
    if creation.item_id != getattr(session, "shipid", None):
        return True, None
    return True, getattr(session, "stationid", None) or getattr(session, "stationid2", None)


def _evejs_install_capsule_hangar_fitting(namespace, capsule_type_id, capsule_module_type_ids):
    integration = namespace["ManagementViewIntegration"]
    inventory_integration = namespace["InventoryIntegration"]
    source_type = namespace["HeldModuleInventorySource"]
    hangar_flag = namespace["inventorycommon"].const.flagHangar
    original_update_real = inventory_integration._update_real
    original_source_for = inventory_integration.source_for
    original_can_uninstall = integration._can_uninstall
    original_remove_interior = integration._remove_interior

    @wraps(original_update_real)
    def update_real(inventory):
        try:
            _, station_id = _capsule_fitting_context(inventory._creation_id.__self__, capsule_type_id)
            if station_id:
                # Native industry lookups keep the Capsule ID. Only the inventory source uses the hangar.
                return original_update_real(_CapsuleHangarInventory(
                    inventory, inventory._creation_id(), station_id, hangar_flag,
                ))
        except Exception:
            _reflex_creation_catalog_log.exception("Could not list the Capsule's station fitting inventory")
        return original_update_real(inventory)

    @wraps(original_source_for)
    def source_for(inventory, *args, **kwargs):
        try:
            is_capsule, station_id = _capsule_fitting_context(inventory._creation_id.__self__, capsule_type_id)
        except Exception:
            _reflex_creation_catalog_log.exception("Could not resolve the Capsule's fitting inventory")
            return original_source_for(inventory, *args, **kwargs)
        if not is_capsule:
            return original_source_for(inventory, *args, **kwargs)
        if not station_id:
            return None
        try:
            source = original_source_for(inventory, *args, **kwargs)
            if (source is not None and source.location_id == station_id
                    and source.type_id in capsule_module_type_ids):
                return source_type(
                    item_id=source.item_id, type_id=source.type_id, location_id=station_id, flag_id=hangar_flag,
                )
        except Exception:
            _reflex_creation_catalog_log.exception("Could not select a module from the Capsule's station hangar")
        return None

    @wraps(original_can_uninstall)
    def can_uninstall(view, item_id):
        try:
            is_capsule, station_id = _capsule_fitting_context(view, capsule_type_id)
            if is_capsule and not station_id:
                return False
        except Exception:
            _reflex_creation_catalog_log.exception("Could not check the Capsule's module removal destination")
        return original_can_uninstall(view, item_id)

    @wraps(original_remove_interior)
    def remove_interior(view, item_id):
        try:
            is_capsule, station_id = _capsule_fitting_context(view, capsule_type_id)
        except Exception:
            _reflex_creation_catalog_log.exception("Could not resolve the Capsule's module removal destination")
            return original_remove_interior(view, item_id)
        if not is_capsule:
            return original_remove_interior(view, item_id)
        if station_id:
            try:
                from frontier.creation.common.management_changes import RemoveChange

                errors = view._draft_session._draft_change(RemoveChange(
                    module_item_id=item_id, dest_location_id=station_id, dest_flag_id=hangar_flag,
                ))
                if errors:
                    view._present_errors(errors)
            except Exception:
                _reflex_creation_catalog_log.exception("Could not route the removed Capsule module to Item Hangar")
        return None

    inventory_integration._update_real = update_real
    inventory_integration.source_for = source_for
    integration._can_uninstall = can_uninstall
    integration._remove_interior = remove_interior


def _evejs_install_3712181_legacy_creation_menu(namespace, boxes):
    integration = namespace["ManagementViewIntegration"]
    original_add_entries = integration._add_entries
    type_ids = frozenset(boxes["legacy_box_type_ids"]) | frozenset(boxes["legacy_turret_type_ids"])
    ship_type_ids = frozenset(boxes["ship_type_ids"])
    capsule_type_id = boxes.get("capsule_type_id")
    capsule_module_type_ids = frozenset(boxes.get("capsule_module_type_ids", ()))

    @wraps(original_add_entries)
    def add_entries(view):
        entries = original_add_entries(view)
        try:
            creation_type_id = getattr(view._scene_creation(), "type_id", None)
            if capsule_type_id is not None and creation_type_id == capsule_type_id:
                return tuple(entry for entry in entries if entry.type_id in capsule_module_type_ids)
            if creation_type_id in ship_type_ids:
                return entries
            from frontier.creation.common.data_loader import get_creation_module

            filtered = []
            for entry in entries:
                try:
                    if entry.type_id in type_ids:
                        module = get_creation_module(entry.type_id)
                        if getattr(module, "evejs_legacy_box", False) or getattr(module, "evejs_legacy_turret", False):
                            continue
                except Exception:
                    _reflex_creation_catalog_log.exception("Could not check a legacy Creation fitting choice")
                filtered.append(entry)
            return tuple(filtered)
        except Exception:
            _reflex_creation_catalog_log.exception("Could not scope legacy Creation fitting choices")
            return entries

    integration._add_entries = add_entries
    if capsule_type_id is not None:
        _evejs_install_capsule_hangar_fitting(namespace, capsule_type_id, capsule_module_type_ids)
