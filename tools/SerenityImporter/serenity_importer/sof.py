from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from elysian_fsd.resource_index import ResourceIndex

from .audit import ResourceClosure, _black_metadata
from .data import ExportTables
from .models import ImportAudit, ModelledTypeAudit
from .native import NativeSofRunner


SOF_COLLECTIONS = {
    "factions": "faction",
    "hulls": "hull",
    "layouts": "layout",
    "materials": "material",
    "patterns": "pattern",
    "races": "race",
}
SOF_PREFIX = "res:/dx9/model/spaceobjectfactory/"


def sof_faction_root(faction: str) -> str:
    """The SOF resource a `sofFactionName` names.

    A faction is a file, not a string in a table, and confusing the two is how
    the skin audit went wrong the first time: asking whether some *other*
    material set already mentioned the name reported `zhongchuan` -- six of the
    ten skinned hulls' worth -- as unresolvable, when the target had carried
    `factions/zhongchuan.black` the whole time. Only the resource can answer,
    so both callers ask it the same way.
    """

    return f"{SOF_PREFIX}factions/{faction}.black"


#: The `graphicmaterialsets` fields that name a SOF resource, and the
#: collection each one is looked up in.
MATERIAL_SET_RESOURCE_FIELDS: tuple[tuple[str, str], ...] = (
    ("sofFactionName", "factions"),
    ("sofPatternName", "patterns"),
    ("material1", "materials"),
    ("material2", "materials"),
    ("material3", "materials"),
    ("material4", "materials"),
    ("custommaterial1", "materials"),
    ("custommaterial2", "materials"),
)


def material_set_roots(material_set: dict[Any, Any] | None) -> set[str]:
    """Every SOF resource one `graphicmaterialsets` row names.

    A material set was described here as four colours, a `sofFactionName` and
    a `sofRaceHint`, with no file behind it. That is true of the sets a hull's
    stock livery uses and false of most of the ones a SKIN uses: `bloodmoon`
    also names a pattern and two custom materials, and all three are files.
    The type path already walked all eight fields; the skin path walked only
    the faction, so a `graphicmaterialsets` row crossed into the target
    pointing at art that had never been staged.

    One function now, called from both, because the answer to "what does this
    row need" cannot depend on which side reached the row.
    """

    roots: set[str] = set()
    for field_name, collection in MATERIAL_SET_RESOURCE_FIELDS:
        # Not stripped. Serenity's set 5088 names `'rock_magma_dirt '` with a
        # trailing space, and `rock_magma_dirt.black` -- which both builds
        # carry -- is almost certainly what was meant. Trimming it here would
        # stage a file under a name the client will not ask for and report
        # nothing; leaving it alone puts the typo in `missing`, where a human
        # can see it. The closure reports what the row says, it does not
        # correct the row.
        value = str((material_set or {}).get(field_name) or "")
        if not value or value.casefold() == "none":
            continue
        roots.add(f"{SOF_PREFIX}{collection}/{value}.black")
    return roots


def skin_livery_roots(
    skins: Iterable[Any],
    source_material_sets: dict[Any, Any],
) -> set[str]:
    """The SOF art the imported skins need, off their material sets.

    A skin's livery is SOF art like a hull's, and the same `.black` files
    under the same prefix -- it is only reached differently, off the skin's
    material set rather than the type's `graphicids` row. Called from
    `_additional_resource_closure` rather than given a staging pass of its own,
    which is what keeps one closure deciding what crosses.

    **The whole material set, not just its faction.** This walked only
    `sofFactionName`, and that is the bug behind the Crescent Bloody Moon
    crash: set 3562 names `factions/bloodmoon`, which the target already had,
    plus `patterns/bloodmoon` and two `bloodmoon_*` materials, which it did
    not and which nothing staged. The `graphicmaterialsets` row crossed
    regardless -- it is client FSD and rides the ordinary transplant -- so the
    client was handed a livery pointing at art that was never there. Across
    the 188 skins in scope on build 3416949, 119 named at least one such
    resource and 140 of the 144 distinct files were sitting in the source
    client unstaged.

    These drag in corporate decals -- `logo_chamberlain_01_*` and
    `logo_guristas_01_*` -- that both builds ship with different bytes.
    `classify` sorts them into `conflicts` rather than `source_only`, so they
    are reported and NOT staged, and the imported liveries render with the
    target's own decals. That is the right way round: a paint job is not worth
    overwriting art a Tranquility hull is already wearing.

    A resource neither build has stays a warning rather than a blocker, on the
    same reasoning the faction check already used: refusing a hull because one
    of its paint jobs names a file nobody has would trade a working ship for a
    cosmetic. Four do on this pair, one of them a trailing-space typo in
    Serenity's own table.

    `sof_faction_name` is the fallback and not the rule. It is the audit's
    copy of one field of the same row, so it says nothing the material set
    does not -- but a skin whose material set the export cannot produce still
    has a faction worth staging, and that is the only case it answers.
    """

    roots: set[str] = set()
    for skin in skins:
        material_set = (
            source_material_sets.get(skin.material_set_id)
            if skin.material_set_id is not None
            else None
        )
        if material_set:
            roots.update(material_set_roots(material_set))
        elif skin.sof_faction_name:
            roots.add(sof_faction_root(skin.sof_faction_name))
    return roots


@dataclass(slots=True)
class SofDefinition:
    collection: str
    name: str
    logical_path: str
    physical_path: str
    md5: str
    size: int


@dataclass(slots=True)
class SofMergePlan:
    source_build: int
    target_build: int
    # Every type with a SOF model. `hull_type_ids` is the category-6 subset,
    # and the only one whose Trinity object family has been observed, so it is
    # the only one the render gate pins to an exact type.
    modelled_type_ids: list[int]
    hull_type_ids: list[int] = field(default_factory=list)
    dependent_type_ids: list[int] = field(default_factory=list)
    dnas: dict[int, str] = field(default_factory=dict)
    definitions: list[SofDefinition] = field(default_factory=list)

    def by_collection(self) -> dict[str, list[Path]]:
        result: dict[str, list[Path]] = {}
        for definition in self.definitions:
            result.setdefault(definition.collection, []).append(
                Path(definition.physical_path)
            )
        return result

    def to_dict(self) -> dict[str, object]:
        return {
            "format": "elysian-serenity-sof-merge-plan",
            "version": 1,
            "sourceBuild": self.source_build,
            "targetBuild": self.target_build,
            "modelledTypeIDs": self.modelled_type_ids,
            "hullTypeIDs": self.hull_type_ids,
            "dependentTypeIDs": self.dependent_type_ids,
            "dnas": {
                str(key): value
                for key, value in sorted(self.dnas.items())
            },
            "definitions": [asdict(value) for value in self.definitions],
        }


def _definition(logical_path: str) -> tuple[str, str] | None:
    normalized = logical_path.replace("\\", "/")
    lower = normalized.casefold()
    if not lower.startswith(SOF_PREFIX) or not lower.endswith(".black"):
        return None
    relative = normalized[len(SOF_PREFIX) :]
    if "/" not in relative:
        return None
    directory, filename = relative.split("/", 1)
    collection = SOF_COLLECTIONS.get(directory.casefold())
    if collection is None or "/" in filename:
        return None
    return collection, Path(filename).stem


@dataclass(slots=True)
class ResourcePayloadPlan:
    source_build: int
    target_build: int
    logical_paths: list[str]
    total_bytes: int
    conflicts: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": "elysian-serenity-resource-payload-plan",
            "version": 1,
            "sourceBuild": self.source_build,
            "targetBuild": self.target_build,
            "logicalPaths": self.logical_paths,
            "totalBytes": self.total_bytes,
            "conflicts": self.conflicts,
            "missing": self.missing,
        }


def _type_resource_roots(
    type_id: int,
    source_types: dict[Any, Any],
    source_graphics: dict[Any, Any],
    source_material_sets: dict[Any, Any],
    closure: ResourceClosure,
    source_index: ResourceIndex,
) -> set[str]:
    type_record = source_types.get(int(type_id), {})
    graphic = source_graphics.get(type_record.get("graphicID"), {})
    material_set = source_material_sets.get(
        graphic.get("sofMaterialSetID"), {}
    )
    roots: set[str] = set()
    hull = str(graphic.get("sofHullName") or "")
    race = str(graphic.get("sofRaceName") or "")
    if hull:
        roots.add(f"{SOF_PREFIX}hulls/{hull}.black")
    if race:
        roots.add(f"{SOF_PREFIX}races/{race}.black")
    graphic_faction = str(graphic.get("sofFactionName") or "")
    if graphic_faction:
        roots.add(sof_faction_root(graphic_faction))
    roots.update(material_set_roots(material_set))
    icon_info = graphic.get("iconInfo")
    if isinstance(icon_info, dict) and icon_info.get("folder"):
        roots.update(closure.directory(str(icon_info["folder"])))
    hull_root = next(
        (
            value
            for value in roots
            if "/spaceobjectfactory/hulls/" in value.casefold()
        ),
        None,
    )
    if hull_root:
        record = closure.source_records.get(
            hull_root.replace("\\", "/").casefold()
        )
        if record is not None:
            metadata = _black_metadata(source_index.read(record))
            geometry = metadata.get("geometryResFilePath")
            if geometry:
                roots.add(geometry)
                roots.update(
                    closure.directory(geometry.rsplit("/", 1)[0])
                )
    return roots


def _additional_resource_closure(
    audit: ImportAudit,
    source_index: ResourceIndex,
    type_ids: Iterable[int],
) -> tuple[list[str], int, list[str], list[str]]:
    target_index = ResourceIndex.load(Path(audit.target.client_root))
    closure = ResourceClosure(
        source_index,
        target_index,
        Path(audit.source.client_root) / "resfiledependencies.yaml",
    )
    tables = ExportTables(Path(audit.source.export_root))
    source_types = tables.load("types")
    source_graphics = tables.load("graphicids")
    source_material_sets = tables.load("graphicmaterialsets")
    roots: set[str] = set()
    for type_id in type_ids:
        roots.update(
            _type_resource_roots(
                int(type_id),
                source_types,
                source_graphics,
                source_material_sets,
                closure,
                source_index,
            )
        )
    roots.update(
        skin_livery_roots(audit.skins_in_scope, source_material_sets)
    )
    found, missing = closure.walk(roots)
    source_only, total_bytes, conflicts = closure.classify(found)
    return (
        source_only,
        total_bytes,
        conflicts,
        sorted(missing),
    )


def create_resource_payload_plan(
    audit: ImportAudit,
    source_index: ResourceIndex,
    dependent_type_ids: Iterable[int] = (),
) -> ResourcePayloadPlan:
    logical_paths = {
        logical_path
        for ship in audit.modelled
        for logical_path in ship.source_only_resources
    }
    conflicts = {
        logical_path
        for ship in audit.modelled
        for logical_path in ship.current_resource_conflicts
    }
    missing = {
        logical_path
        for ship in audit.modelled
        for logical_path in ship.missing_source_resources
    }
    additional, _bytes, extra_conflicts, extra_missing = (
        _additional_resource_closure(
            audit, source_index, dependent_type_ids
        )
    )
    logical_paths.update(additional)
    conflicts.update(extra_conflicts)
    missing.update(extra_missing)
    ordered = sorted(logical_paths, key=str.casefold)
    total_bytes = sum(
        source_index.require(logical).uncompressed_size
        for logical in ordered
    )
    return ResourcePayloadPlan(
        source_build=audit.source.build,
        target_build=audit.target.build,
        logical_paths=ordered,
        total_bytes=total_bytes,
        conflicts=sorted(conflicts, key=str.casefold),
        missing=sorted(missing, key=str.casefold),
    )


def create_sof_merge_plan(
    audit: ImportAudit,
    source_index: ResourceIndex,
    ships: Iterable[ModelledTypeAudit] | None = None,
    dependent_type_ids: Iterable[int] = (),
) -> SofMergePlan:
    selected = sorted(
        ships if ships is not None else audit.modelled,
        key=lambda value: value.source_type_id,
    )
    dependent_ids = sorted({int(value) for value in dependent_type_ids})
    additional_paths, _bytes, _conflicts, missing = (
        _additional_resource_closure(
            audit, source_index, dependent_ids
        )
    )
    # Dependency YAML includes authored aliases and optional effect resources
    # that are absent from both packaged builds. They remain visible in the
    # resource plan, while the target Trinity DNA matrix below is the runtime
    # authority for whether the model is actually complete.
    logical_paths = {
        logical
        for ship in selected
        for logical in ship.source_only_resources
        if _definition(logical) is not None
    }
    logical_paths.update(
        logical
        for logical in additional_paths
        if _definition(logical) is not None
    )
    definitions: list[SofDefinition] = []
    for logical in sorted(logical_paths, key=str.casefold):
        parsed = _definition(logical)
        if parsed is None:
            continue
        collection, name = parsed
        record = source_index.require(logical)
        definitions.append(
            SofDefinition(
                collection=collection,
                name=name,
                logical_path=record.logical_path,
                physical_path=str(source_index.physical_path(record)),
                md5=record.md5,
                size=record.uncompressed_size,
            )
        )
    tables = ExportTables(Path(audit.source.export_root))
    source_types = tables.load("types")
    source_graphics = tables.load("graphicids")
    dnas = {
        ship.source_type_id: ship.dna
        for ship in selected
        if ship.dna
    }
    for type_id in dependent_ids:
        type_record = source_types.get(type_id, {})
        graphic = source_graphics.get(
            type_record.get("graphicID"), {}
        )
        values = [
            str(graphic.get(field_name) or "")
            for field_name in (
                "sofHullName",
                "sofFactionName",
                "sofRaceName",
            )
        ]
        if values[0]:
            dnas[type_id] = ":".join(
                value for value in values if value
            )
    return SofMergePlan(
        source_build=audit.source.build,
        target_build=audit.target.build,
        modelled_type_ids=[ship.source_type_id for ship in selected],
        hull_type_ids=[
            ship.source_type_id
            for ship in selected
            if ship.category_id == 6
        ],
        dependent_type_ids=dependent_ids,
        dnas=dnas,
        definitions=definitions,
    )


def compile_sof_plan(
    plan: SofMergePlan,
    target_repository: Path,
    destination: Path,
) -> dict[str, object]:
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    plan_path = destination / "sof-merge-plan.json"
    plan_path.write_text(
        json.dumps(plan.to_dict(), indent=2, sort_keys=True) + "\n",
        "utf-8",
    )
    aggregate_path = destination / "data.black"
    native_report_path = destination / "native-sof-merge-report.json"
    runner = NativeSofRunner(target_repository)
    result = runner.merge(
        native_report_path,
        aggregate_path,
        plan.by_collection(),
    )
    model_report_path = (
        destination / "native-model-matrix.json"
    )
    model_result = runner.inspect(
        model_report_path,
        str(aggregate_path),
        build_dnas=[
            dna for _type_id, dna in sorted(plan.dnas.items())
        ],
    )
    built_models = model_result.get("builtModels", [])
    typed_models = list(
        zip(sorted(plan.dnas), built_models, strict=True)
    ) if len(built_models) == len(plan.dnas) else []
    # What each planned DNA must come back as. A hull's Trinity object family
    # has been observed and is pinned exactly. The other modelled categories --
    # drone, fighter, structure, deployable -- have not been observed here, so
    # pinning them would be guessing; what is required of them is that they
    # built at all, with some object family and a real bounding sphere. The
    # matrix records what they came back as, which is how the exact families
    # get pinned later rather than invented now.
    hull_ids = set(plan.hull_type_ids)
    wreck_families = {"trinity.EveShip2", "trinity.EveStation2"}
    unexpected = [
        (type_id, model.get("blueType"))
        for type_id, model in typed_models
        if (
            model.get("blueType") != "trinity.EveShip2"
            if type_id in hull_ids
            else (
                not model.get("blueType")
                or float(model.get("boundingSphereRadius") or 0) <= 0
                or (
                    type_id in set(plan.dependent_type_ids)
                    and model.get("blueType") not in wreck_families
                )
            )
        )
    ]
    if len(built_models) != len(plan.dnas) or unexpected:
        raise RuntimeError(
            "Native SOF model matrix did not build every Serenity type "
            "with a usable Trinity object family: "
            f"built {len(built_models)} of {len(plan.dnas)}, "
            f"rejected {unexpected}"
        )
    payload = aggregate_path.read_bytes()
    report = {
        "format": "elysian-serenity-compiled-sof",
        "version": 1,
        "sourceBuild": plan.source_build,
        "targetBuild": plan.target_build,
        "modelledTypeIDs": plan.modelled_type_ids,
        "hullTypeIDs": plan.hull_type_ids,
        "dependentTypeIDs": plan.dependent_type_ids,
        "definitionCount": len(plan.definitions),
        "definitionCounts": {
            name: sum(
                value.collection == name for value in plan.definitions
            )
            for name in sorted(SOF_COLLECTIONS.values())
        },
        "aggregate": {
            "path": str(aggregate_path),
            "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        },
        "nativeReport": str(native_report_path),
        "nativeMerge": result.get("merge", {}),
        "reloadedCounts": result.get("reloadedCounts", {}),
        "reloadedNames": result.get("reloadedNames", {}),
        "nativeModelMatrix": {
            "path": str(model_report_path),
            "count": len(built_models),
            "models": [
                {
                    "typeID": type_id,
                    **model,
                }
                for type_id, model in typed_models
            ],
        },
    }
    report_path = destination / "compiled-sof-report.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        "utf-8",
    )
    return report
