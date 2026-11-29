"""Expose staged standard legacy ship layouts and module boxes to Creation fitting."""

from functools import wraps
import logging
from types import MappingProxyType


_reflex_creation_catalog_log = logging.getLogger(__name__)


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


def _reflex_creation_modules_with_boxes(load_native, boxes):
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
                donor = native[boxes["mesh_type_id"]]
                box = _ReflexCreationRow(
                    occupancy=donor.occupancy,
                    placement=donor.placement,
                    behavior="generic",
                    system="engineering",
                    evejs_legacy_box=True,
                )
                entries = dict(native.items())
                for type_id in boxes["legacy_box_type_ids"]:
                    entries.setdefault(type_id, box)
                overlay = MappingProxyType(entries)
        except Exception:
            _reflex_creation_catalog_log.exception("Could not add legacy Creation module boxes")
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
        namespace["get_creation_modules"] = _reflex_creation_modules_with_boxes(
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


def _evejs_install_3712181_legacy_creation_menu(namespace, boxes):
    integration = namespace["ManagementViewIntegration"]
    original_add_entries = integration._add_entries
    type_ids = frozenset(boxes["legacy_box_type_ids"])
    ship_type_ids = frozenset(boxes["ship_type_ids"])

    @wraps(original_add_entries)
    def add_entries(view):
        entries = original_add_entries(view)
        try:
            if getattr(view._scene_creation(), "type_id", None) in ship_type_ids:
                return entries
            from frontier.creation.common.data_loader import get_creation_module

            return tuple(entry for entry in entries if entry.type_id not in type_ids
                         or not getattr(get_creation_module(entry.type_id), "evejs_legacy_box", False))
        except Exception:
            _reflex_creation_catalog_log.exception("Could not scope legacy Creation box choices")
            return entries

    integration._add_entries = add_entries
