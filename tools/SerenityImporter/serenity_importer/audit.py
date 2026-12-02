from __future__ import annotations

import json
import struct
from collections import deque
from pathlib import Path
from typing import Any, Iterable

import yaml

from elysian_fsd.resource_index import ResourceIndex

from .data import localization_texts
from .i18n import NAME_LANGUAGES
from .discovery import discover_source, discover_target
from .models import (
    FIT_RESTRICTION_HULL_CATEGORIES,
    ImportAudit,
    ModuleAudit,
    ModelledTypeAudit,
    SkinAudit,
)
from .skins import audit_skins, read_skin_tables


BLACK_MAGIC = 0xB1ACF11E
# canFitShipType1-4 and canFitShipGroup01-10. A module that names one of these
# cannot be fitted anywhere else, which is what makes "built for this hull"
# decidable from the data rather than from a curated list of type IDs.
CAN_FIT_TYPE_ATTRIBUTES = (1302, 1303, 1304, 1305, 3777, 3778, 3779, 3780)
CAN_FIT_GROUP_ATTRIBUTES = (
    1298, 1299, 1300, 1301, 1872, 1879, 1880, 1881, 2065, 2396,
)


def _load_table(root: Path, name: str) -> dict[Any, Any]:
    path = root / f"{name}.jsonl"
    if not path.is_file():
        return {}
    result: dict[Any, Any] = {}
    with path.open("r", encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            key = row.get("_key", row.get("typeID"))
            if key is not None:
                try:
                    key = int(key)
                except (TypeError, ValueError):
                    key = str(key)
                result[key] = row
    return result


def _english(record: dict[str, Any] | None, key: str = "name") -> str:
    value = (record or {}).get(key)
    if isinstance(value, dict):
        return str(value.get("en") or value.get("en-us") or next(iter(value.values()), ""))
    return str(value or "")


def _localized(
    messages: dict[int, str],
    record: dict[str, Any] | None,
    *fields: str,
) -> str:
    for field in fields:
        value = (record or {}).get(field)
        if isinstance(value, int) and not isinstance(value, bool):
            text = messages.get(value)
            if text:
                return text
    return ""


def _normalize_resource(value: str) -> str:
    return value.replace("\\", "/").strip().casefold()


def _contains_type(value: Any, type_id: int, field: str = "") -> bool:
    if isinstance(value, dict):
        return any(
            (
                ("type" in str(key).casefold() and child == type_id)
                or _contains_type(child, type_id, str(key).casefold())
            )
            for key, child in value.items()
        )
    if isinstance(value, list):
        if "type" in field and type_id in value:
            return True
        return any(_contains_type(child, type_id, field) for child in value)
    return False


def _black_metadata(payload: bytes) -> dict[str, str]:
    if len(payload) < 14 or struct.unpack_from("<I", payload)[0] != BLACK_MAGIC:
        return {}
    string_bytes = struct.unpack_from("<I", payload, 8)[0]
    end = min(len(payload), 14 + string_bytes)
    values = payload[14:end].split(b"\0")
    strings = [value.decode("utf-8", "replace") for value in values if value]
    result: dict[str, str] = {}
    for key in ("name", "category", "geometryResFilePath", "description"):
        try:
            index = strings.index(key)
        except ValueError:
            continue
        if index + 1 < len(strings):
            result[key] = strings[index + 1]
    return result


# The categories this import seeds its plan from. Each entry is a scope
# decision, not a number to extend casually: a category belongs here when
# Serenity's own content in it is reachable no other way, AND when the client
# art it brings is art this importer already knows how to stage.
#
# All five qualify on the same evidence. Their `graphicids` rows are
# structurally identical to a ship's -- `sofHullName`, `sofFactionName`,
# `sofRaceName`, `sofMaterialSetID`, `iconInfo.folder` -- and every SOF root
# derived from them resolves in the Serenity index, exactly as a hull's does.
# So they ride the existing closure, staging and native render path unchanged.
#
# Deliberately absent:
#   7   modules and
#   8   charges -- neither has a SOF model, so neither has anything for this
#       path to stage, render or prove. They seed through
#       `seeded_module_type_ids` below and arrive as data plus an icon.
#   91  SKINs -- still absent, but not for the reason first written here. The
#       licence-to-entitlement path does exist: stock 0.12.7's
#       `shipCosmeticsMgrService.js::Handle_ActivateSkinLicense` consumes the
#       hangar item and calls `giveSkin`. What a licence type row cannot bring
#       is the thing that backs it. EveJS reads SKINs from
#       `shipCosmeticsCatalog`, a generated root under `gameStore/data/`, built
#       once by DatabaseCreator from the SDE's `skins`/`skinMaterials`/
#       `skinLicenses` JSONL -- none of which is one of the 149 client FSD
#       tables this path plans from. On the client they are `.static` caches,
#       not `.fsdbinary`. So a type row alone really would be inert, though
#       because nothing indexes it rather than because nothing activates it.
#
#       Two measurements bound what is actually missing. Against build
#       3396210 the Tranquility SDE already carries 667 Serenity-exclusive
#       skins, and `buildShipCosmeticsCatalog` does not filter on
#       `visibleSerenity`, so all 667 are already in the target's catalogue
#       with their 3282 licence types in `itemTypes` and all 87 of their
#       material sets in the target client's `graphicmaterialsets`. Nothing
#       needs importing for those. And no skin in that SDE names a type the
#       target lacks, so the gap is exactly one thing: skins for the hulls
#       this importer installs. Those live only in Serenity's own three
#       `.static` caches, which `native_export.read_static_cache` can read --
#       it is the same reader `fighter_abilities.py` uses.
SEED_CATEGORIES: dict[int, str] = {
    6: "ship",
    18: "drone",
    22: "deployable",
    65: "structure",
    87: "fighter",
}


def seed_roots(
    source_types: dict[int, Any],
    source_groups: dict[int, Any],
    target_types: dict[int, Any],
    categories: dict[int, str] | None = None,
) -> dict[int, int]:
    """Serenity-only published types this import plans from, by category.

    Seeding is from what the target LACKS, which is why an audit run against a
    tree that already carries the import returns nothing.

    Returns ``{type_id: category_id}``.
    """

    wanted = SEED_CATEGORIES if categories is None else categories
    groups_by_category = {
        group_id: int(group.get("categoryID", 0))
        for group_id, group in source_groups.items()
        if int(group.get("categoryID", 0)) in wanted
    }
    return {
        type_id: groups_by_category[int(record.get("groupID", 0))]
        for type_id, record in source_types.items()
        if int(record.get("groupID", 0)) in groups_by_category
        and type_id not in target_types
        and bool(record.get("published"))
    }


# "Module", throughout this tool, means a Serenity-only type the import carries
# WITHOUT a SOF model -- so category 7 and category 8 both. That is the split
# that matters here: `SEED_CATEGORIES` above is everything with geometry to
# stage, a render gate and a DNA; this is everything else. The two categories
# take one path because they need one thing each -- a `types` row, a `typedogma`
# row, a grant, a market row where eligible, and an icon.
#
# They do not seed the way the modelled categories do. "Everything Serenity-only
# and published" is 233 types in category 7 whose only gate is an icon, so
# category 7 is narrowed by rule and category 8 is not narrowed at all:
#
#   meta group 4      the faction modules. 60 types on build 3416949, and the
#                     only meta group whose Serenity content is content rather
#                     than a tech-level variant of a type the target has.
#   groups 4784/4789  the precursor weapon rigs. Neither group exists in the
#                     target at all, so nothing in it can be a variant of
#                     anything; they arrive as whole groups or not at all.
#   category 8        all 28 published charges. There is nothing to narrow:
#                     every one is Serenity ammunition with no counterpart in
#                     the target, and they bring no new group, no new market
#                     group and no new effect between them.
META_GROUP_ATTRIBUTE = 1692
MODULE_CATEGORY = 7
CHARGE_CATEGORY = 8
SEED_MODULE_META_GROUPS = frozenset({4})
SEED_MODULE_GROUPS = frozenset({4784, 4789})
# The one exclusion, and it is written here rather than left to the operator
# because it is not a judgement about usefulness. Serenity ships type 84237
# published, named `Unused Rig`, in group 4784 with no market group and the
# same dogma as `Medium Exotic Particle Flow Booster I`. It is an unfinished
# row its own build does not sell, and offering it would put a row in the
# hangar list that means nothing in either game.
EXCLUDED_MODULE_TYPE_IDS = frozenset({84237})
# A `graphicids` row whose whole content is a colour. Serenity's charges carry
# one each: four floats saying what the tracer looks like, no model, no icon
# folder, nothing to stage. `_key` is the export's own row key, not content.
COLOUR_ONLY_GRAPHIC_FIELDS = frozenset({"_key", "ammoColor"})


def graphic_stages_art(row: dict[str, Any] | None) -> bool:
    """Whether a `graphicids` row names client art this path cannot supply.

    The module path stages no 3D art and has no native render gate, so a row
    naming a model has to be refused. A colour-only row names nothing: it is a
    data row like an `iconids` row, and inserting it is complete in itself.

    Read as "anything but a colour", not as a list of art fields, so a row with
    a field this tool has never seen is refused rather than waved through.
    """

    return bool(set(row or {}) - COLOUR_ONLY_GRAPHIC_FIELDS)


def seeded_module_type_ids(
    source_types: dict[int, Any],
    source_groups: dict[int, Any],
    source_dogma: dict[int, Any],
    target_types: dict[int, Any],
) -> dict[int, str]:
    """Serenity-only modules and charges seeded directly, by why they qualify.

    The companion path (`hull_restricted_type_ids`) reaches a module only
    through a hull that fits it, which is right for a bastion module and wrong
    for a faction railgun: nothing in the import points at one, and it is
    content in its own right rather than a hull's accessory.

    So these are roots, chosen by rule. A type both rules reach -- Mordu's
    Legion Rapid Torpedo Launcher is faction AND fits an imported hull -- is
    one record with both origins, not two.

    Returns ``{type_id: "faction" | "precursor-rig" | "charge"}``.
    """

    results: dict[int, str] = {}
    for type_id, record in source_types.items():
        if type_id in target_types or type_id in EXCLUDED_MODULE_TYPE_IDS:
            continue
        if not bool(record.get("published")):
            continue
        group_id = int(record.get("groupID", 0))
        group = source_groups.get(group_id, {})
        category_id = int(group.get("categoryID", 0))
        if category_id == CHARGE_CATEGORY:
            results[type_id] = "charge"
            continue
        if category_id != MODULE_CATEGORY:
            continue
        if group_id in SEED_MODULE_GROUPS:
            results[type_id] = "precursor-rig"
            continue
        meta_group = next(
            (
                int(entry["value"])
                for entry in source_dogma.get(type_id, {}).get(
                    "dogmaAttributes", []
                )
                if int(entry.get("attributeID", 0)) == META_GROUP_ATTRIBUTE
                and isinstance(entry.get("value"), (int, float))
                and not isinstance(entry.get("value"), bool)
            ),
            None,
        )
        if meta_group in SEED_MODULE_META_GROUPS:
            results[type_id] = "faction"
    return results


def shared_record_blocker(
    label: str,
    record_id: int,
    source_row: dict[str, Any],
    target_row: dict[str, Any] | None,
) -> str | None:
    """Refuse an ID collision; permit reuse of a row the target already has.

    A Serenity hull always brings a new graphic, so while the plan seeded from
    category 6 alone, an ID the target already carried could only mean the two
    builds disagreed about it. Past category 6 that inverts: a variant reuses
    its stock model and names a graphic the target has *and* agrees with.

    Reuse costs nothing -- `data.py` skips the row when the target has the ID,
    so nothing is inserted and no art is staged. The collision is what has to
    be refused, so compare the rows rather than observe the ID is taken.

    ``_key`` is the export's own row key, not content. Returns the refusal, or
    ``None`` when there is nothing to refuse.
    """

    if target_row is None:
        return None
    differing = sorted(
        field
        for field in set(source_row) | set(target_row)
        if field != "_key" and source_row.get(field) != target_row.get(field)
    )
    if not differing:
        return None
    return (
        f"{label} {record_id} means something different in the target "
        f"(differs in {', '.join(differing)}); importing it would overwrite "
        "a record the target owns"
    )


def hull_restricted_type_ids(
    source_types: dict[int, Any],
    source_groups: dict[int, Any],
    source_dogma: dict[int, Any],
    target_types: dict[int, Any],
    hull_ids: set[int],
    hull_group_ids: set[int],
) -> dict[int, tuple[str, list[int]]]:
    """Serenity-only types that only an imported hull can fit.

    The plan's closure walk follows a ship's own references outward, and a hull
    never names the module built for it -- the link exists only as the module's
    fitting restriction pointing back at the hull. This is that link, followed
    in reverse and no further than the hulls the import already installs, which
    is what keeps it a companion rule rather than a category-7 port.

    "Hull" is `FIT_RESTRICTION_HULL_CATEGORIES` -- ships and structures both,
    because a `canFitShipType` slot on an Upwell service module names a citadel
    and EveJS reads it with the same function it reads a turret's with. On
    build 3416949 the structure half admits nothing: every module restricted to
    an imported citadel is one the target already has, so this widening is the
    rule agreeing with `_server_dogma_repairs` rather than new content. That is
    a measurement, not a guarantee, and it is why the rule is widened rather
    than left to match today's count.

    Returns ``{type_id: (restriction, fitted hull IDs)}``.
    """

    if not hull_ids:
        return {}
    results: dict[int, tuple[str, list[int]]] = {}
    for type_id, record in source_types.items():
        if type_id in target_types or type_id in hull_ids:
            continue
        if not bool(record.get("published")):
            continue
        group = source_groups.get(int(record.get("groupID", 0)), {})
        if int(group.get("categoryID", 0)) in FIT_RESTRICTION_HULL_CATEGORIES:
            continue
        values = {
            int(entry["attributeID"]): entry.get("value")
            for entry in source_dogma.get(type_id, {}).get(
                "dogmaAttributes", []
            )
        }

        def named(attributes: Iterable[int]) -> set[int]:
            return {
                int(values[attribute])
                for attribute in attributes
                if isinstance(values.get(attribute), (int, float))
                and not isinstance(values.get(attribute), bool)
                and float(values[attribute]).is_integer()
                and int(values[attribute])
            }

        fits = sorted(named(CAN_FIT_TYPE_ATTRIBUTES) & hull_ids)
        if fits:
            results[type_id] = ("type", fits)
            continue
        # A group restriction is weaker: 'The Oldest' Fighter Support Unit
        # names the Carrier group, so it fits the imported Mountain and every
        # Tranquility carrier as well. Still Serenity content reachable no
        # other way, so it is imported and labelled rather than dropped.
        groups_named = named(CAN_FIT_GROUP_ATTRIBUTES)
        if groups_named & hull_group_ids:
            results[type_id] = (
                "group",
                sorted(
                    hull_id
                    for hull_id in hull_ids
                    if int(
                        source_types.get(hull_id, {}).get("groupID", 0)
                    )
                    in groups_named
                ),
            )
    return results


class ResourceClosure:
    def __init__(
        self,
        source_index: ResourceIndex,
        current_index: ResourceIndex,
        dependencies_path: Path,
    ) -> None:
        self.source = source_index
        self.current = current_index
        raw = yaml.safe_load(dependencies_path.read_text("utf-8"))
        self.dependencies = {
            _normalize_resource(str(key)): [
                _normalize_resource(str(value)) for value in values or []
            ]
            for key, values in (raw or {}).items()
        }
        self.source_records = {
            _normalize_resource(record.logical_path): record
            for record in source_index.records
        }
        self.current_records = {
            _normalize_resource(record.logical_path): record
            for record in current_index.records
        }

    def _source_path(self, logical: str) -> str | None:
        logical = _normalize_resource(logical)
        if logical in self.source_records:
            return logical
        if logical.endswith(".red"):
            compiled = logical[:-4] + ".black"
            if compiled in self.source_records:
                return compiled
        if logical.endswith(".black"):
            authored = logical[:-6] + ".red"
            if authored in self.source_records:
                return authored
        return None

    def _current_path(self, logical: str) -> str | None:
        logical = _normalize_resource(logical)
        if logical in self.current_records:
            return logical
        if logical.endswith(".red"):
            compiled = logical[:-4] + ".black"
            if compiled in self.current_records:
                return compiled
        if logical.endswith(".black"):
            authored = logical[:-6] + ".red"
            if authored in self.current_records:
                return authored
        return None

    def _dependencies_for(self, logical: str) -> list[str]:
        values = self.dependencies.get(logical)
        if values is None and logical.endswith(".black"):
            values = self.dependencies.get(logical[:-6] + ".red")
        if values is None and logical.endswith(".red"):
            values = self.dependencies.get(logical[:-4] + ".black")
        return list(values or ())

    def directory(self, prefix: str) -> list[str]:
        prefix = _normalize_resource(prefix).rstrip("/") + "/"
        return sorted(
            path for path in self.source_records if path.startswith(prefix)
        )

    def walk(self, roots: Iterable[str]) -> tuple[set[str], set[str]]:
        found: set[str] = set()
        missing: set[str] = set()
        queue = deque(_normalize_resource(root) for root in roots if root)
        while queue:
            requested = queue.popleft()
            logical = self._source_path(requested)
            if logical is None:
                if self._current_path(requested) is None:
                    missing.add(requested)
                continue
            if logical in found or logical in missing:
                continue
            found.add(logical)
            queue.extend(self._dependencies_for(logical))
        return found, missing

    def classify(
        self, logical_paths: Iterable[str]
    ) -> tuple[list[str], int, list[str]]:
        source_only: list[str] = []
        conflicts: list[str] = []
        total_bytes = 0
        for logical in sorted(set(logical_paths)):
            source = self.source_records[logical]
            current = self.current_records.get(logical)
            if current is None:
                source_only.append(source.logical_path)
                total_bytes += int(source.uncompressed_size)
            elif current.md5 != source.md5:
                conflicts.append(source.logical_path)
        return source_only, total_bytes, conflicts


class SerenityAuditor:
    def __init__(
        self,
        source_repository: Path,
        target_repository: Path,
        seed_categories: dict[int, str] | None = None,
    ) -> None:
        self.seed_categories = (
            SEED_CATEGORIES if seed_categories is None else seed_categories
        )
        self.source = discover_source(source_repository, target_repository)
        self.target = discover_target(target_repository)
        self.source_export = Path(self.source.export_root)
        self.source_public = Path(self.source.public_export_root)
        self.target_export = Path(self.target.export_root)
        self.target_public = Path(self.target.public_export_root)
        self.source_index = ResourceIndex.load(Path(self.source.client_root))
        self.target_index = ResourceIndex.load(Path(self.target.client_root))
        self.source_messages = localization_texts(self.source_index)
        # Every extra language the window can display a name in, read once.
        # `NAME_LANGUAGES` is the only list that decides this, so a language
        # added to the UI table becomes available here without a second edit,
        # and one the source client does not ship reads back empty.
        self.display_messages = {
            language: messages
            for language in NAME_LANGUAGES
            for messages in [localization_texts(self.source_index, language)]
            if messages
        }
        dependency_file = (
            Path(self.source.client_root) / "resfiledependencies.yaml"
        )
        if not dependency_file.is_file():
            raise FileNotFoundError(
                f"Serenity resource dependency graph is missing: {dependency_file}"
            )
        self.resources = ResourceClosure(
            self.source_index, self.target_index, dependency_file
        )

    def run(self) -> ImportAudit:
        source_types = _load_table(self.source_export, "types")
        target_types = _load_table(self.target_export, "types")
        source_public_types = _load_table(self.source_public, "types")
        source_groups = _load_table(self.source_export, "groups")
        source_public_groups = _load_table(self.source_public, "groups")
        target_groups = _load_table(self.target_export, "groups")
        source_market_groups = _load_table(self.source_export, "marketgroups")
        target_market_groups = _load_table(self.target_export, "marketgroups")
        source_graphics = _load_table(self.source_export, "graphicids")
        target_graphics = _load_table(self.target_export, "graphicids")
        source_material_sets = _load_table(
            self.source_export, "graphicmaterialsets"
        )
        target_material_sets = _load_table(
            self.target_export, "graphicmaterialsets"
        )
        source_dogma = _load_table(self.source_export, "typedogma")
        target_attributes = _load_table(self.target_export, "dogmaattributes")
        target_effects = _load_table(self.target_export, "dogmaeffects")
        source_skills = _load_table(
            self.source_export, "requiredskillsfortypes"
        )
        source_materials = _load_table(self.source_export, "typematerials")
        source_type_list = _load_table(self.source_export, "typelist")
        source_dynamic = _load_table(
            self.source_export, "dynamicitemattributes"
        )
        source_manufacturable = _load_table(
            self.source_export, "manufacturableitems"
        )

        seeded = seed_roots(
            source_types,
            source_groups,
            target_types,
            self.seed_categories,
        )
        ship_groups = {
            key
            for key, value in source_groups.items()
            if int(value.get("categoryID", 0)) == 6
        }
        source_ships = {
            key: value
            for key, value in source_types.items()
            if int(value.get("groupID", 0)) in ship_groups
        }
        # Unpublished and shared-change reporting stays hull-only. Both are
        # about what a Serenity ship import does or does not carry across, and
        # neither has been read against the other categories.
        unpublished = sorted(
            key
            for key, value in source_ships.items()
            if key not in target_types and not bool(value.get("published"))
        )
        shared_changes = sorted(
            key
            for key, value in source_ships.items()
            if key in target_types
            and any(
                value.get(field) != target_types[key].get(field)
                for field in ("graphicID", "groupID", "published")
            )
        )

        modelled = [
            self._audit_ship(
                type_id,
                seeded[type_id],
                source_types[type_id],
                source_public_types.get(type_id, {}),
                source_groups,
                source_public_groups,
                target_groups,
                source_market_groups,
                target_market_groups,
                source_graphics,
                target_graphics,
                source_material_sets,
                target_material_sets,
                source_dogma,
                target_attributes,
                target_effects,
                source_skills,
                source_materials,
                source_type_list,
                source_dynamic,
                source_manufacturable,
                target_types,
            )
            for type_id in sorted(seeded)
        ]
        # Two ways a module reaches this list, merged into one set of records.
        # The companion path is followed back from HULLS only -- a drone bay is
        # not a fitting restriction -- but "hull" means ships and structures
        # both, because a service module names the citadel it fits by type ID.
        # Fighters and drones stay out: nothing has been read against what they
        # restrict, and neither is something modules are fitted to.
        modules = self._modules(
            [
                entry
                for entry in modelled
                if entry.category_id in FIT_RESTRICTION_HULL_CATEGORIES
            ],
            source_types,
            target_types,
            source_groups,
            source_public_types,
            source_public_groups,
            target_groups,
            source_market_groups,
            target_market_groups,
            source_dogma,
            target_attributes,
            target_effects,
            source_skills,
            source_graphics,
            target_graphics,
            _load_table(self.source_export, "iconids"),
            _load_table(self.target_export, "iconids"),
        )
        # Skins follow hulls. On the imported side that is category 6 only,
        # for the same reason the companion-module walk is: nothing has been
        # read against what an imported structure or fighter wears.
        #
        # On the target side the whole type table is offered, because there is
        # no closure to protect -- the target has these types already, and
        # narrowing to category 6 would silently drop the 32 structure
        # liveries the plan decided to install and count separately. Whether
        # each of those is in scope at all is `target_hull_liveries`.
        skins = self._skins(
            {
                entry.source_type_id
                for entry in modelled
                if entry.category_id == 6
            },
            target_types,
            source_material_sets,
            target_material_sets,
        )
        return ImportAudit(
            format="elysian-serenity-import-audit",
            version=1,
            source=self.source,
            target=self.target,
            modelled=modelled,
            unpublished_ship_ids=unpublished,
            shared_ship_changes=shared_changes,
            modules=modules,
            skins=skins,
        )

    def _skins(
        self,
        hull_type_ids: set[int],
        target_types: dict[int, Any],
        source_material_sets: dict[int, Any],
        target_material_sets: dict[int, Any],
    ) -> list[SkinAudit]:
        """The cosmetics half, read from three caches the export cannot see.

        Kept behind its own method because it is the one part of the audit
        whose authority is `.static` files rather than the JSONL export, and
        because a client that ships none of them should cost a build nothing:
        a missing cache means no skins, exactly as a missing localization
        table means no alternate names.
        """

        # Imported here rather than at module scope: `sof` reads
        # `ResourceClosure` off this module, so the dependency only runs one
        # way at import time. The prefix knowledge stays in `sof` either way,
        # which is the point -- a second copy of it is what produced the
        # `zhongchuan` mistake.
        from .sof import sof_faction_root

        if not hull_type_ids and not target_types:
            return []
        try:
            source_tables = read_skin_tables(self.source_index)
            target_tables = read_skin_tables(self.target_index)
        except KeyError:
            return []

        def resolves(faction: str) -> bool:
            """Whether the APPLIED target will have this livery.

            Not whether it has it now. `sof._additional_resource_closure`
            stages a skin's faction root exactly as it stages a hull's, so a
            faction the target lacks and the source has is one this import
            supplies -- reporting that as a fallback would warn about the
            thing it just fixed. Only a faction neither build has is a real
            fallback, and against build 3416949 there are none.

            Measured while getting this wrong: reading the target alone said
            12 of 38 skins would render in default paint, and every one of
            those 12 stages fine.
            """

            root = sof_faction_root(faction)
            for index in (self.target_index, self.source_index):
                try:
                    index.require(root)
                except KeyError:
                    continue
                return True
            return False

        audited = audit_skins(
            source_tables,
            target_tables,
            hull_type_ids,
            set(target_material_sets),
            source_material_sets,
            resolves,
            set(target_types),
        )
        # Named from the TARGET's localization, not the source's: these are the
        # target's own hulls, and the operator is being asked whether the Orca
        # should get a Serenity livery. Read once, and only when something
        # actually stands on that ground.
        wanted_names = {
            hull for skin in audited for hull in skin.target_hull_type_ids
        }
        if wanted_names:
            target_messages = localization_texts(self.target_index)
            names = {
                hull: _localized(
                    target_messages,
                    target_types.get(hull),
                    "typeNameID",
                    "nameID",
                )
                or _english(target_types.get(hull))
                for hull in wanted_names
            }
            for skin in audited:
                skin.target_hull_names = {
                    hull: names[hull]
                    for hull in skin.target_hull_type_ids
                    if names.get(hull)
                }
        return audited

    def _modules(
        self,
        hulls: list[ModelledTypeAudit],
        source_types: dict[int, Any],
        target_types: dict[int, Any],
        source_groups: dict[int, Any],
        source_public_types: dict[int, Any],
        source_public_groups: dict[int, Any],
        target_groups: dict[int, Any],
        source_market_groups: dict[int, Any],
        target_market_groups: dict[int, Any],
        source_dogma: dict[int, Any],
        target_attributes: dict[int, Any],
        target_effects: dict[int, Any],
        source_skills: dict[int, Any],
        source_graphics: dict[int, Any],
        target_graphics: dict[int, Any],
        source_icons: dict[int, Any],
        target_icons: dict[int, Any],
    ) -> list[ModuleAudit]:
        """Audit every module in scope, from either path, once each."""

        restricted = hull_restricted_type_ids(
            source_types,
            source_groups,
            source_dogma,
            target_types,
            {hull.source_type_id for hull in hulls},
            {hull.group_id for hull in hulls},
        )
        seeded = seeded_module_type_ids(
            source_types, source_groups, source_dogma, target_types
        )
        results: list[ModuleAudit] = []
        for type_id in sorted(set(restricted) | set(seeded)):
            restriction, fits = restricted.get(type_id, ("", []))
            origins = [
                origin
                for origin in (
                    seeded.get(type_id),
                    "hull-restricted" if type_id in restricted else None,
                )
                if origin
            ]
            results.append(
                self._audit_module(
                    type_id,
                    source_types[type_id],
                    fits,
                    restriction,
                    origins,
                    source_public_types.get(type_id, {}),
                    source_groups,
                    source_public_groups,
                    target_groups,
                    source_market_groups,
                    target_market_groups,
                    source_dogma,
                    target_attributes,
                    target_effects,
                    source_skills,
                    target_types,
                    source_graphics,
                    target_graphics,
                    source_icons,
                    target_icons,
                )
            )
        return results

    def _audit_module(
        self,
        type_id: int,
        record: dict[str, Any],
        fits: list[int],
        restriction: str,
        origins: list[str],
        public_record: dict[str, Any],
        source_groups: dict[int, Any],
        public_groups: dict[int, Any],
        target_groups: dict[int, Any],
        source_market_groups: dict[int, Any],
        target_market_groups: dict[int, Any],
        source_dogma: dict[int, Any],
        target_attributes: dict[int, Any],
        target_effects: dict[int, Any],
        source_skills: dict[int, Any],
        target_types: dict[int, Any],
        source_graphics: dict[int, Any],
        target_graphics: dict[int, Any],
        source_icons: dict[int, Any],
        target_icons: dict[int, Any],
    ) -> ModuleAudit:
        group_id = int(record.get("groupID", 0))
        market_group_id = (
            int(record["marketGroupID"])
            if record.get("marketGroupID") is not None
            else None
        )
        icon_id = (
            int(record["iconID"]) if record.get("iconID") is not None else None
        )
        graphic_id = (
            int(record["graphicID"])
            if record.get("graphicID") is not None
            else None
        )
        dogma = source_dogma.get(type_id, {})
        attribute_ids = {
            int(value["attributeID"])
            for value in dogma.get("dogmaAttributes", [])
        }
        effect_ids = {
            int(value["effectID"]) for value in dogma.get("dogmaEffects", [])
        }
        skill_map = source_skills.get(type_id, {})
        skill_ids = {
            int(key)
            for key in skill_map
            if str(key).casefold() != "_key"
        } if isinstance(skill_map, dict) else set()
        missing_refs = {
            "dogmaAttributes": sorted(attribute_ids - set(target_attributes)),
            "dogmaEffects": sorted(effect_ids - set(target_effects)),
            "skills": sorted(skill_ids - set(target_types)),
        }
        missing_refs = {
            key: value for key, value in missing_refs.items() if value
        }
        import_records: dict[str, list[int]] = {
            "types": [type_id],
            "typedogma": [type_id],
        }
        if type_id in source_skills:
            import_records["requiredskillsfortypes"] = [type_id]
        if group_id not in target_groups:
            import_records["groups"] = [group_id]
        if (
            market_group_id is not None
            and market_group_id not in target_market_groups
            and market_group_id in source_market_groups
        ):
            import_records["marketgroups"] = [market_group_id]

        # The module path stages no 3D art: a record whose model the target
        # lacks would import as an invisible item, and there is no native
        # render gate here to catch it, so it is refused. Two narrowings, both
        # to the case that still warrants a refusal:
        #
        # A `graphicids` row is not always art. Every Serenity charge names one
        # that is four floats of tracer colour and nothing else -- there is no
        # model to stage, and refusing them would refuse nineteen of the
        # twenty-eight charges over a data row. `graphic_stages_art` is the
        # test, and it still refuses the two firework charges, whose rows name
        # a `graphicFile` under `res:/dx9/model/turret/launcher/holiday/`.
        #
        # An icon used to be refused alongside a model. It is one PNG named by
        # one `iconids` row; `data.py` resolves and stages it content-addressed
        # and `prepare-bundle` proves every row resolves in the applied target.
        blockers = []
        icon_resource = None
        if (
            graphic_id is not None
            and graphic_id not in target_graphics
            and graphic_stages_art(source_graphics.get(graphic_id))
        ):
            blockers.append(
                f"graphic ID {graphic_id} names client art the target does "
                "not have; a module model would have to be staged through "
                "the SOF path"
            )
        if icon_id is not None and icon_id not in target_icons:
            icon_file = str(
                (source_icons.get(icon_id) or {}).get("iconFile") or ""
            ).strip()
            art = (
                self.target_index.get(icon_file)
                or self.source_index.get(icon_file)
                if icon_file
                else None
            )
            if not icon_file:
                blockers.append(
                    f"icon ID {icon_id} is absent from the target and names "
                    "no icon file, so nothing could be staged for it"
                )
            elif art is None:
                blockers.append(
                    f"icon ID {icon_id} names {icon_file}, which neither "
                    "client carries; the module would import with no icon"
                )
            else:
                icon_resource = art.logical_path
        warnings = []
        if restriction == "group":
            warnings.append(
                "restricted by ship group rather than ship type, so Tranquility "
                "hulls in that group can fit it too"
            )
        if missing_refs:
            warnings.append(
                "the older target is missing referenced dogma or skill data; "
                "the migration plan will import and parity-check that closure"
            )
        return ModuleAudit(
            source_type_id=type_id,
            name=(
                _english(public_record)
                or _localized(
                    self.source_messages, record, "typeNameID", "nameID"
                )
                or f"Serenity type {type_id}"
            ),
            group_id=group_id,
            group_name=(
                _english(public_groups.get(group_id))
                or _localized(
                    self.source_messages,
                    source_groups.get(group_id),
                    "groupNameID",
                    "nameID",
                )
                or f"Group {group_id}"
            ),
            market_group_id=market_group_id,
            icon_id=icon_id,
            icon_resource=icon_resource,
            graphic_id=graphic_id,
            description=self._description(public_record, record),
            localized=self._localized_set(
                record, source_groups.get(group_id)
            ),
            fits_type_ids=fits,
            restriction=restriction,
            origins=origins,
            missing_target_references=missing_refs,
            import_records=import_records,
            warnings=warnings,
            blockers=blockers,
        )

    def _description(
        self,
        public_record: dict[str, Any] | None,
        record: dict[str, Any] | None,
    ) -> str:
        """The type's blurb, from the same two sources its name comes from.

        A public SDE spells the text out; a client-only Serenity installation
        gives a `descriptionID` into the en-us localization instead. Both paths
        are already how `name` is resolved, so a description is present exactly
        when a readable name is. Only en-us is read: a Serenity type whose
        English translation is a placeholder shows that placeholder rather than
        falling back to the zh text an English UI cannot use.
        """

        return (
            _english(public_record, "description")
            or _localized(self.source_messages, record, "descriptionID")
        ).strip()

    def _localized_set(
        self,
        record: dict[str, Any] | None,
        group_record: dict[str, Any] | None,
    ) -> dict[str, dict[str, str]]:
        """The type's name, group and blurb in the client's other languages.

        Only the ID path is read. A public SDE spells its English out and has
        no other language to spell out; the message IDs on the client record
        are what make a Chinese name available at all, which is why a Serenity
        installation audited without an SDE is the case this serves best.

        A language contributes nothing unless it resolves at least one of the
        three, so an empty dict here means "no alternate exists" rather than
        "three empty strings", and the window falls back to English per field.
        """

        result: dict[str, dict[str, str]] = {}
        for language, messages in self.display_messages.items():
            values = {
                "name": _localized(messages, record, "typeNameID", "nameID"),
                "groupName": _localized(
                    messages, group_record, "groupNameID", "nameID"
                ),
                "description": _localized(messages, record, "descriptionID"),
            }
            present = {
                key: value.strip()
                for key, value in values.items()
                if value.strip()
            }
            if present:
                result[language] = present
        return result

    def _audit_ship(
        self,
        type_id: int,
        category_id: int,
        record: dict[str, Any],
        public_record: dict[str, Any],
        source_groups: dict[int, Any],
        public_groups: dict[int, Any],
        target_groups: dict[int, Any],
        source_market_groups: dict[int, Any],
        target_market_groups: dict[int, Any],
        source_graphics: dict[int, Any],
        target_graphics: dict[int, Any],
        source_material_sets: dict[int, Any],
        target_material_sets: dict[int, Any],
        source_dogma: dict[int, Any],
        target_attributes: dict[int, Any],
        target_effects: dict[int, Any],
        source_skills: dict[int, Any],
        source_materials: dict[int, Any],
        source_type_list: dict[int, Any],
        source_dynamic: dict[int, Any],
        source_manufacturable: dict[int, Any],
        target_types: dict[int, Any],
    ) -> ModelledTypeAudit:
        group_id = int(record.get("groupID", 0))
        market_group_id = (
            int(record["marketGroupID"])
            if record.get("marketGroupID") is not None
            else None
        )
        graphic_id = int(record.get("graphicID", 0))
        graphic = source_graphics.get(graphic_id, {})
        material_set_id = (
            int(graphic["sofMaterialSetID"])
            if graphic.get("sofMaterialSetID") is not None
            else None
        )
        material_set = source_material_sets.get(material_set_id, {})
        hull = str(graphic.get("sofHullName") or "")
        faction = str(graphic.get("sofFactionName") or "")
        race = str(graphic.get("sofRaceName") or "")
        roots: set[str] = set()
        if hull:
            roots.add(
                f"res:/dx9/model/spaceobjectfactory/hulls/{hull}.black"
            )
        if race:
            roots.add(
                f"res:/dx9/model/spaceobjectfactory/races/{race}.black"
            )
        for faction_name in {
            faction,
            str(material_set.get("sofFactionName") or ""),
        } - {""}:
            roots.add(
                "res:/dx9/model/spaceobjectfactory/factions/"
                f"{faction_name}.black"
            )
        pattern = str(material_set.get("sofPatternName") or "")
        if pattern:
            roots.add(
                f"res:/dx9/model/spaceobjectfactory/patterns/{pattern}.black"
            )
        for field in (
            "material1",
            "material2",
            "material3",
            "material4",
            "custommaterial1",
            "custommaterial2",
        ):
            material = str(material_set.get(field) or "")
            if material and material.casefold() != "none":
                roots.add(
                    "res:/dx9/model/spaceobjectfactory/materials/"
                    f"{material}.black"
                )
        icon_info = graphic.get("iconInfo")
        icon_folder = (
            str(icon_info.get("folder") or "")
            if isinstance(icon_info, dict)
            else ""
        )
        if icon_folder:
            roots.update(self.resources.directory(icon_folder))

        hull_root = next(
            (
                value
                for value in roots
                if "/spaceobjectfactory/hulls/" in value.casefold()
            ),
            None,
        )
        if hull_root:
            source_record = self.resources.source_records.get(
                _normalize_resource(hull_root)
            )
            if source_record:
                metadata = _black_metadata(self.source_index.read(source_record))
                geometry = metadata.get("geometryResFilePath")
                if geometry:
                    roots.add(geometry)
                    roots.update(
                        self.resources.directory(geometry.rsplit("/", 1)[0])
                    )

        closure, missing = self.resources.walk(roots)
        source_only, source_only_bytes, conflicts = self.resources.classify(
            closure
        )
        dogma = source_dogma.get(type_id, {})
        attribute_ids = {
            int(value["attributeID"])
            for value in dogma.get("dogmaAttributes", [])
        }
        effect_ids = {
            int(value["effectID"])
            for value in dogma.get("dogmaEffects", [])
        }
        skill_map = source_skills.get(type_id, {})
        skill_ids = {
            int(key)
            for key in skill_map
            if str(key).casefold() != "_key"
        } if isinstance(skill_map, dict) else set()
        missing_refs = {
            "dogmaAttributes": sorted(attribute_ids - set(target_attributes)),
            "dogmaEffects": sorted(effect_ids - set(target_effects)),
            "skills": sorted(skill_ids - set(target_types)),
        }
        missing_refs = {
            key: value for key, value in missing_refs.items() if value
        }
        import_records: dict[str, list[int]] = {
            "types": [type_id],
            "typedogma": [type_id],
        }
        # A reused graphic inserts nothing, so the report does not claim it
        # does. This mirrors `data.py`, which skips a row the target has.
        if graphic_id not in target_graphics:
            import_records["graphicids"] = [graphic_id]
        if type_id in source_skills:
            import_records["requiredskillsfortypes"] = [type_id]
        if type_id in source_materials:
            import_records["typematerials"] = [type_id]
        if (
            material_set_id is not None
            and material_set_id not in target_material_sets
        ):
            import_records["graphicmaterialsets"] = [material_set_id]
        if group_id not in target_groups:
            import_records["groups"] = [group_id]
        if (
            market_group_id is not None
            and market_group_id not in target_market_groups
            and market_group_id in source_market_groups
        ):
            import_records["marketgroups"] = [market_group_id]
        manufacturable = source_manufacturable.get("ManufacturableItems", {})
        manufacturable_values = (
            manufacturable.get("value", [])
            if isinstance(manufacturable, dict)
            else []
        )
        membership_records = {
            "typelist": sorted(
                key
                for key, value in source_type_list.items()
                if _contains_type(value, type_id)
            ),
            "dynamicitemattributes": sorted(
                key
                for key, value in source_dynamic.items()
                if _contains_type(value, type_id)
            ),
            "manufacturableitems": (
                [0] if type_id in manufacturable_values else []
            ),
        }
        membership_records = {
            key: value for key, value in membership_records.items() if value
        }
        blockers = []
        if not hull:
            blockers.append("graphicIDs row has no SOF hull name")
        blockers.extend(
            blocker
            for blocker in (
                shared_record_blocker(
                    "graphic ID",
                    graphic_id,
                    graphic,
                    target_graphics.get(graphic_id),
                ),
                shared_record_blocker(
                    "material-set ID",
                    material_set_id,
                    material_set,
                    target_material_sets.get(material_set_id),
                ) if material_set_id is not None else None,
            )
            if blocker
        )
        warnings = []
        if missing:
            warnings.append(
                f"{len(missing)} dependency-graph path(s) are absent from the "
                "Serenity cache; the native SOF compile/render gate will decide "
                "whether they are optional"
            )
        if missing_refs:
            warnings.append(
                "the older target is missing referenced dogma or skill data; "
                "the migration plan will import and parity-check that closure"
            )
        if conflicts:
            warnings.append(
                f"{len(conflicts)} dependency path(s) differ in the "
                "target and will require native render verification"
            )
        return ModelledTypeAudit(
            source_type_id=type_id,
            category_id=category_id,
            name=(
                _english(public_record)
                or _localized(
                    self.source_messages,
                    record,
                    "typeNameID",
                    "nameID",
                )
                or f"Serenity type {type_id}"
            ),
            group_id=group_id,
            group_name=(
                _english(public_groups.get(group_id))
                or _localized(
                    self.source_messages,
                    source_groups.get(group_id),
                    "groupNameID",
                    "nameID",
                )
                or f"Group {group_id}"
            ),
            market_group_id=market_group_id,
            graphic_id=graphic_id,
            sof_hull_name=hull,
            sof_faction_name=faction,
            sof_race_name=race,
            sof_material_set_id=material_set_id,
            published=True,
            description=self._description(public_record, record),
            localized=self._localized_set(
                record, source_groups.get(group_id)
            ),
            source_only_resources=source_only,
            source_only_bytes=source_only_bytes,
            current_resource_conflicts=conflicts,
            missing_source_resources=sorted(missing),
            missing_target_references=missing_refs,
            import_records=import_records,
            membership_records=membership_records,
            warnings=warnings,
            blockers=blockers,
        )
