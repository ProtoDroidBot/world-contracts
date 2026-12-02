from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from elysian_fsd.bundle import (
    BundleArtifact,
    BundleManifest,
    create_baseline_archive,
    describe_drift,
    drifted_targets,
    extract_baseline,
)
from elysian_fsd.hashing import (
    md5_bytes,
    sha256_bytes,
    sha256_file,
)
from elysian_fsd.ownership import (
    OwnershipBlockedError,
    active_owner,
    installation_dir,
    operation_lock,
    parent_installation_record,
    parent_was_restored,
    resolve_parent_installation,
    target_key,
)
from elysian_fsd.resource_index import (
    ResourceIndex,
    ResourceRecord,
    normalize_client_root,
)
from elysian_fsd.transaction import (
    StagedArtifact,
    apply_artifacts,
    atomic_write_json,
    restore_artifacts,
)
from elysian_fsd.evejs import configured_client_root, server_data_root
from elysian_item_forge.deployment import running_target_processes
from elysian_item_forge.market_adapter import (
    apply_market_plan,
    capture_market_baseline,
    default_market_database,
    restore_market_baseline,
    verify_market_plan,
)
from elysian_item_forge.server_runtime import (
    build_server_runtime_payloads,
)

from .audit import SerenityAuditor
from .data import ExportTables
from .fighter_abilities import (
    DOCUMENT_NAME as FIGHTER_DOCUMENT,
    FIGHTER_CATEGORY_ID,
)
from .fitting_runtime import (
    SERVER_PATCH_PROJECT_ID,
    build_fitting_runtime_payloads,
)
from .selection import apply_selection, selection_summary


APPLICATION = "Elysian Serenity Importer"


def acceptance_gate_failures(
    fsd_report: dict[str, Any],
    auxiliary_report: dict[str, Any],
    sof_report: dict[str, Any],
    server_report: dict[str, Any],
    expected_model_type_ids: set[int],
    expected_module_type_ids: set[int] = frozenset(),
    expected_skin_ids: set[int] = frozenset(),
) -> list[str]:
    """What, if anything, the four compilers left incomplete.

    This replaces three literals -- `tableCount == 13`,
    `resourceCount == 10` and `nativeModelMatrix.count == 31` -- that all said
    the same unhelpful thing: the scope has not moved since the day they were
    written. `tableCount` is `len(plan.records)`, so a new record table trips
    it; the model count is ships plus wrecks, so every new SOF category trips
    it. Both then reported the same opaque message for either cause.

    Each check below is the invariant the count was standing in for, and each
    failure names itself.
    """

    failures: list[str] = []

    tables = fsd_report.get("tables") or {}
    if not tables:
        failures.append("the FSD compiler produced no tables")
    uncompiled = sorted(
        name
        for name, table in tables.items()
        if not (table or {}).get("compiledSha256")
    )
    if uncompiled:
        failures.append(
            "FSD tables did not compile: " + ", ".join(uncompiled)
        )

    # Localization is one resource per language plus the Info Bubbles blob,
    # and neither varies with what is being imported -- so this one is
    # genuinely structural. It is derived rather than written down so it stays
    # that way. The fighter ability cache is the one auxiliary resource that
    # does vary, and it is counted from its own presence in the report rather
    # than assumed.
    summary = auxiliary_report.get("summary") or {}
    fighter_cache = auxiliary_report.get("fighterAbilitiesByType") or {}
    skin_caches = auxiliary_report.get("skinStaticCaches") or {}
    language_count = int(
        summary.get("languageCount")
        or len(auxiliary_report.get("localization") or {})
    )
    # The skin caches are counted from what the compiler reports staging rather
    # than from the presence of skins, because zero to three of the three can
    # be written: a table whose every row the target already has stages
    # nothing, and that is a success rather than a gap.
    skin_cache_count = sum(
        1
        for table in (skin_caches.get("tables") or {}).values()
        if table.get("compiledSha256")
    )
    expected_resources = (
        language_count + 1 + (1 if fighter_cache else 0) + skin_cache_count
    )
    actual_resources = int(summary.get("resourceCount") or 0)
    if not language_count or actual_resources != expected_resources:
        failures.append(
            f"auxiliary compiler staged {actual_resources} resources for "
            f"{language_count} languages plus Info Bubbles"
            + (" and the fighter ability cache" if fighter_cache else "")
            + (
                f" and {skin_cache_count} skin caches"
                if skin_cache_count
                else ""
            )
        )

    # A fighter's abilities live in two stores that neither compiler can see
    # the other half of: the server document decides what may fire, and the
    # client's `fighterabilitiesbytype.static` row decides what the player is
    # offered. EveJS transmits only charges and cooldowns keyed by slot ID, so
    # a server record with no client row is a squadron with an empty ability
    # bar and no error anywhere -- exactly the silent failure this gate exists
    # for.
    server_fighters = {
        int(value)
        for value in (
            (server_report.get("fighterAbilityParity") or {}).get(
                "fighterTypeIDs"
            )
            or []
        )
    }
    client_fighters = {
        int(value) for value in (fighter_cache.get("fighterTypeIDs") or [])
    }
    if server_fighters != client_fighters:
        missing_client = sorted(server_fighters - client_fighters)
        missing_server = sorted(client_fighters - server_fighters)
        if missing_client:
            failures.append(
                "the auxiliary compiler staged no client ability row for "
                "fighter "
                + ", ".join(str(value) for value in missing_client)
            )
        if missing_server:
            failures.append(
                "the server compiler wrote no fighterAbilities record for "
                "fighter "
                + ", ".join(str(value) for value in missing_server)
            )

    models = (sof_report.get("nativeModelMatrix") or {}).get("models") or []
    built = {int(model["typeID"]) for model in models}
    unbuilt = sorted(set(expected_model_type_ids) - built)
    if unbuilt:
        failures.append(
            "no native model was built for type "
            + ", ".join(str(value) for value in unbuilt)
        )

    # A module has no native model, so the matrix above cannot speak for one.
    # Its proof is that the FSD compiler actually put its `types` row in the
    # table -- which is what a selection naming a module is asking for, and
    # what a stage that re-seeded independently would get wrong.
    compiled_types = {
        int(key)
        for key in ((tables.get("types") or {}).get("keys") or [])
        if isinstance(key, int)
    }
    missing_modules = sorted(set(expected_module_type_ids) - compiled_types)
    if missing_modules:
        failures.append(
            "the FSD compiler carried no `types` row for module "
            + ", ".join(str(value) for value in missing_modules)
        )

    # A skin has neither a native model nor a `types` row of its own, so
    # neither check above can speak for one. Its two halves land in two
    # different compilers, and the whole point of the gate is that a selection
    # reaching one stage and not the other fails here rather than shipping:
    # the server compiler owns the catalogue entry, and the FSD compiler owns
    # the `graphicmaterialsets` row without which that entry indexes colours
    # the client does not have.
    installed_skins = {
        int(value) for value in (server_report.get("skinIDs") or [])
    }
    missing_skins = sorted(set(expected_skin_ids) - installed_skins)
    if missing_skins:
        failures.append(
            "the server compiler wrote no cosmetics catalogue entry for skin "
            + ", ".join(str(value) for value in missing_skins)
        )

    compiled_material_sets = {
        int(key)
        for key in (
            (tables.get("graphicmaterialsets") or {}).get("keys") or []
        )
        if isinstance(key, int)
    }
    missing_material_sets = sorted(
        {
            int(value)
            for value in (server_report.get("skinMaterialSetIDs") or [])
        }
        - compiled_material_sets
    )
    if missing_material_sets:
        failures.append(
            "the FSD compiler carried no `graphicmaterialsets` row for skin "
            "material set "
            + ", ".join(str(value) for value in missing_material_sets)
        )

    # A skin has a third half, and it is the one that fails loudest. The client
    # resolves every skin ID it is handed against its own `skins.static` before
    # it draws anything, so a catalogue entry with no cache row does not omit a
    # row from the panel -- it raises `KeyError: 'No Static Data'` and takes
    # Personalization down with it. The auxiliary compiler owns that row.
    cached_skins = {int(value) for value in (skin_caches.get("skinIDs") or [])}
    uncached_skins = sorted(set(expected_skin_ids) - cached_skins)
    if uncached_skins:
        failures.append(
            "the auxiliary compiler staged no client cache row for skin "
            + ", ".join(str(value) for value in uncached_skins)
        )

    # A fitting restriction grown onto a shared module lands in two places:
    # EveJS's dogma row, which decides the fit the server accepts, and the
    # client's record, which decides whether the drag is offered at all. Each
    # compiler reports the slots it wrote, so a pair that disagrees -- one
    # stage run against a different selection, or a compiler that skipped the
    # table -- is a module the window refuses and the server would allow, or
    # the reverse.
    server_slots = server_report.get("dogmaAttributeOverlays") or {}
    client_slots = fsd_report.get("dogmaAttributeOverlays") or {}
    if server_slots != client_slots:
        disagreeing = sorted(
            {
                str(type_id)
                for type_id in set(server_slots) | set(client_slots)
                if server_slots.get(str(type_id)) != client_slots.get(str(type_id))
            },
            key=int,
        )
        failures.append(
            "the server and FSD compilers disagree on the fitting restrictions "
            "grown onto type " + ", ".join(disagreeing)
        )

    if not bool(server_report.get("passed")):
        failures.append("the server compiler did not pass its own parity gate")

    return failures


PROJECT_ID = "serenity-3416949-native-ships"
SOF_LOGICAL_PATH = "res:/dx9/model/spaceobjectfactory/data.black"


class DeploymentBlockedError(RuntimeError):
    pass


def _refuse_server_patch_record(state: dict[str, Any]) -> None:
    """This tool writes two kinds of record; each path takes only its own.

    The patch-only layer in `server_patches.py` runs under the same
    application name and a different project ID, so an application check alone
    would let a full-import rollback read a record with no market plan and no
    client index and fail somewhere less informative than here.
    """

    if state.get("projectId") == SERVER_PATCH_PROJECT_ID:
        raise DeploymentBlockedError(
            "The active layer is the Serenity server-patch layer, not a "
            "Serenity import. Remove it with the server-patch rollback."
        )


def _shared_client_root(repository_root: Path) -> Path:
    """The EVE client this EveJS folder is configured to write FSD into."""

    return normalize_client_root(configured_client_root(repository_root))[0]


def _refuse_unshared_client(
    repository_root: Path, owner_root: Path, client_root: Path
) -> None:
    """Refuse another installation's record unless this folder shares its client.

    An installation owns three things, and only one of them can be reached
    from somewhere else. Its server source and its market database live inside
    its own folder; the EVE client it writes FSD into is chosen by
    configuration, and two EveJS folders can be pointed at one client. When
    they are, the second folder sees the layer in the client's bytes and can
    see no record of it anywhere it looks -- `active_owner` resolves a record
    under the running folder, so the layer reads as content the target simply
    has, and a fresh import will happily stack over it.

    That shared client is the entire warrant for touching a foreign record, so
    it is checked rather than assumed. A record naming some other client
    describes an installation this window has nothing to do with, and running
    its rollback from here would reach into a target the operator never named.
    """

    try:
        configured = _shared_client_root(repository_root)
    except (FileNotFoundError, OSError) as exc:
        raise DeploymentBlockedError(
            "This EveJS folder has no readable EVE client configured, so "
            "there is no shared target to justify removing another "
            f"installation's layer from here: {exc}"
        ) from exc
    try:
        recorded = normalize_client_root(client_root)[0]
    except (FileNotFoundError, OSError) as exc:
        raise DeploymentBlockedError(
            f"The layer recorded in {owner_root} names an EVE client that "
            f"cannot be read here: {exc}"
        ) from exc
    if configured != recorded:
        raise DeploymentBlockedError(
            f"The Serenity layer in {owner_root} is applied to the client at "
            f"{recorded}, and this EveJS folder uses {configured}. Nothing "
            "that layer wrote is visible from here, so remove it from its own "
            "folder."
        )


@dataclass(slots=True)
class PreparedSerenityBundle:
    root: Path
    manifest: BundleManifest
    artifacts: list[StagedArtifact]
    market_database: Path
    market_plan: dict[str, Any]
    build_report: dict[str, Any]


def _content_path(
    logical_path: str,
    payload: bytes,
    original: ResourceRecord | None,
) -> str:
    content_hash = md5_bytes(payload)
    if original:
        normalized = original.hashed_path.replace("\\", "/")
        directory, filename = (
            normalized.split("/", 1)
            if "/" in normalized
            else (content_hash[:2], normalized)
        )
        prefix = filename.split("_", 1)[0]
    else:
        prefix = hashlib.sha256(
            logical_path.casefold().encode("utf-8")
        ).hexdigest()[:16]
        directory = prefix[:2]
    return f"{directory}/{prefix}_{content_hash}"


def _compiled_record(
    logical_path: str,
    payload: bytes,
    original: ResourceRecord | None,
) -> ResourceRecord:
    return ResourceRecord(
        logical_path,
        _content_path(logical_path, payload, original),
        md5_bytes(payload),
        len(payload),
        len(payload),
    )


def _safe_hashed_path(value: str) -> Path:
    path = Path(value.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Unsafe ResFiles path: {value}")
    return path


def _copy_staged(source: Path, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target


def _write_staged(target: Path, payload: bytes) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    return target


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text("utf-8"))


def _require_report(
    path: Path,
    source_build: int,
    target_build: int,
) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Missing verified compiler report: {path}")
    report = _read_json(path)
    if (
        int(report.get("sourceBuild", 0)) != source_build
        or int(report.get("targetBuild", 0)) != target_build
    ):
        raise DeploymentBlockedError(
            f"Compiler report is for the wrong build pair: {path}"
        )
    if report.get("passed") is False:
        raise DeploymentBlockedError(
            f"Compiler report did not pass: {path}"
        )
    return report


def _source_prefetch_paths(source_index: ResourceIndex) -> set[str]:
    path = source_index.tq_root / "resfileindex_prefetch.txt"
    if not path.is_file():
        return set()
    return {
        line.split(",", 1)[0].casefold()
        for line in path.read_text(
            "utf-8", errors="replace"
        ).splitlines()
        if line.strip()
    }


def _render_indexes(
    target_index: ResourceIndex,
    replacements: dict[str, ResourceRecord],
    source_prefetch: set[str],
) -> dict[Path, bytes]:
    normalized = {
        key.casefold(): record
        for key, record in replacements.items()
    }
    outputs: dict[Path, bytes] = {}
    for filename in (
        "resfileindex.txt",
        "resfileindex_prefetch.txt",
    ):
        path = target_index.tq_root / filename
        if not path.is_file():
            continue
        lines = path.read_text(
            "utf-8", errors="replace"
        ).splitlines()
        positions = {
            line.split(",", 1)[0].casefold(): index
            for index, line in enumerate(lines)
            if line.strip()
        }
        for logical, record in normalized.items():
            if logical in positions:
                lines[positions[logical]] = record.render()
                continue
            should_append = filename == "resfileindex.txt" or (
                filename == "resfileindex_prefetch.txt"
                and logical in source_prefetch
            )
            if should_append:
                positions[logical] = len(lines)
                lines.append(record.render())
        outputs[path] = (
            "\n".join(lines) + "\n"
        ).encode("utf-8")
    return outputs


def _manifest_from_dict(value: dict[str, Any]) -> BundleManifest:
    return BundleManifest(
        bundle_id=str(value["bundleId"]),
        application=str(value["application"]),
        project_id=str(value["projectId"]),
        target_key=str(value["targetKey"]),
        build=int(value["build"]),
        build_fingerprints=dict(value["buildFingerprints"]),
        allocated_ids={
            str(key): int(item)
            for key, item in value.get("allocatedIds", {}).items()
        },
        dependencies=[
            str(item) for item in value.get("dependencies", [])
        ],
        artifacts=[
            BundleArtifact(
                str(item["logicalName"]),
                str(item["targetPath"]),
                str(item["scope"]),
                item.get("originalSha256"),
                str(item["replacementSha256"]),
                bool(item.get("createdPayload")),
                bool(item.get("indexFile")),
                item.get("logicalOriginalSha256"),
            )
            for item in value.get("artifacts", [])
        ],
        required_restarts=[
            str(item)
            for item in value.get("requiredRestarts", [])
        ],
        created_at=str(value["createdAt"]),
    )


def prepare_serenity_bundle(
    source_root: Path,
    repository_root: Path,
    destination: Path,
    *,
    runtime_root: Path | None = None,
    selection: Path | None = None,
    target_hull_liveries: bool = False,
) -> PreparedSerenityBundle:
    source_root = Path(source_root).resolve()
    repository_root = Path(repository_root).resolve()
    destination = Path(destination).resolve()
    if destination.exists():
        raise FileExistsError(
            f"Bundle destination already exists: {destination}"
        )
    destination.mkdir(parents=True)
    runtime = (
        Path(runtime_root).resolve()
        if runtime_root
        else repository_root / "tools" / "SerenityImporter" / "runtime"
    )

    # Narrowed before the acceptance gate reads `audit.modelled`, so a partial
    # pack is checked against the same scope its four compile stages were
    # built at. A selection that reached the compilers but not this call fails
    # the gate rather than shipping a mismatched bundle.
    #
    # `target_hull_liveries` is the no-selection-file path only: with a file,
    # the file carries the switch, and the CLI refuses the two together so the
    # gate cannot be handed two answers.
    audit = apply_selection(
        SerenityAuditor(source_root, repository_root).run(), selection
    )
    if selection is None and target_hull_liveries:
        audit = replace(audit, target_hull_liveries=True)
    if audit.errors:
        raise DeploymentBlockedError(
            "Serenity audit contains errors: "
            + "; ".join(audit.errors)
        )
    source_build = audit.source.build
    target_build = audit.target.build
    target_index = ResourceIndex.load(Path(audit.target.client_root))
    source_index = ResourceIndex.load(Path(audit.source.client_root))
    if (
        sha256_file(target_index.tq_root / "resfileindex.txt")
        != audit.target.index_sha256
    ):
        raise DeploymentBlockedError(
            "Target resource index drifted after Serenity compilation"
        )

    fsd_root = runtime / "compiled-fsd"
    auxiliary_root = runtime / "compiled-auxiliary"
    sof_root = runtime / "compiled-sof-with-wrecks"
    server_root = runtime / "compiled-server"
    fsd_report = _require_report(
        fsd_root / "compiled-fsd-report.json",
        source_build,
        target_build,
    )
    auxiliary_report = _require_report(
        auxiliary_root / "compiled-auxiliary-report.json",
        source_build,
        target_build,
    )
    sof_report = _require_report(
        sof_root / "compiled-sof-report.json",
        source_build,
        target_build,
    )
    server_report = _require_report(
        server_root / "compiled-server-report.json",
        source_build,
        target_build,
    )
    failures = acceptance_gate_failures(
        fsd_report,
        auxiliary_report,
        sof_report,
        server_report,
        {entry.source_type_id for entry in audit.modelled},
        {module.source_type_id for module in audit.compatible_modules},
        {skin.skin_id for skin in audit.compatible_skins},
    )
    if failures:
        raise DeploymentBlockedError(
            "Native compiler acceptance gates are incomplete: "
            + "; ".join(failures)
        )
    payload_plan = _read_json(
        sof_root / "resource-payload-plan.json"
    )
    if int(payload_plan.get("sourceBuild", 0)) != source_build:
        raise DeploymentBlockedError(
            "SOF resource payload plan is for the wrong source build"
        )

    artifacts: list[StagedArtifact] = []
    manifest_artifacts: list[BundleArtifact] = []
    replacements: dict[str, ResourceRecord] = {}
    staged_physical_paths: set[Path] = set()
    reused_payloads: set[Path] = set()

    def add_resource(
        logical_path: str,
        payload: bytes,
        record: ResourceRecord,
        original: ResourceRecord | None,
    ) -> None:
        replacements[logical_path] = record
        relative = _safe_hashed_path(record.hashed_path)
        target = target_index.client_root / "ResFiles" / relative
        expected_sha = sha256_bytes(payload)
        if target.is_file():
            if sha256_file(target) != expected_sha:
                raise DeploymentBlockedError(
                    f"Content-addressed payload collision: {target}"
                )
            reused_payloads.add(target)
            return
        if target in staged_physical_paths:
            return
        staged_physical_paths.add(target)
        staged = _write_staged(
            destination / "client" / "ResFiles" / relative,
            payload,
        )
        artifacts.append(
            StagedArtifact(
                f"client-resource:{logical_path}",
                target,
                staged,
                expected_sha,
                "client",
                False,
            )
        )
        manifest_artifacts.append(
            BundleArtifact(
                f"client-resource:{logical_path}",
                str(target),
                "client",
                None,
                expected_sha,
                created_payload=True,
                logical_original_sha256=(
                    sha256_file(target_index.physical_path(original))
                    if original
                    else None
                ),
            )
        )

    for table_name, table_report in sorted(
        fsd_report["tables"].items()
    ):
        logical = str(table_report["logicalPath"])
        source = (
            fsd_root
            / "resources"
            / f"{table_name}.fsdbinary"
        )
        payload = source.read_bytes()
        if sha256_bytes(payload) != table_report["compiledSha256"]:
            raise DeploymentBlockedError(
                f"Compiled FSD checksum failed: {table_name}"
            )
        original = target_index.require(logical)
        add_resource(
            logical,
            payload,
            _compiled_record(logical, payload, original),
            original,
        )

    info_report = auxiliary_report["infoBubbles"]
    info_payload = (
        auxiliary_root / "infobubbles.static"
    ).read_bytes()
    info_logical = str(info_report["logicalPath"])
    if sha256_bytes(info_payload) != info_report["compiledSha256"]:
        raise DeploymentBlockedError(
            "Compiled Info Bubbles checksum failed"
        )
    info_original = target_index.require(info_logical)
    add_resource(
        info_logical,
        info_payload,
        _compiled_record(
            info_logical, info_payload, info_original
        ),
        info_original,
    )
    # The client's half of a fighter's abilities, replaced through the same
    # path as Info Bubbles above -- so it is captured in the baseline and
    # unwound by the ordinary rollback. Absent from a bundle that carries no
    # fighter.
    fighter_cache_report = auxiliary_report.get("fighterAbilitiesByType")
    if fighter_cache_report:
        fighter_logical = str(fighter_cache_report["logicalPath"])
        fighter_payload = (
            auxiliary_root / fighter_logical.rsplit("/", 1)[-1]
        ).read_bytes()
        if (
            sha256_bytes(fighter_payload)
            != fighter_cache_report["compiledSha256"]
        ):
            raise DeploymentBlockedError(
                "Compiled fighter ability cache checksum failed"
            )
        fighter_original = target_index.require(fighter_logical)
        add_resource(
            fighter_logical,
            fighter_payload,
            _compiled_record(
                fighter_logical, fighter_payload, fighter_original
            ),
            fighter_original,
        )

    # The client's half of a skin. Same path again, and the reason it is a
    # separate block rather than folded into the one above is that a bundle
    # carrying skins may still stage none of these -- a table whose every row
    # the target already had produces a report entry and no payload.
    for table_report in (
        (auxiliary_report.get("skinStaticCaches") or {}).get("tables") or {}
    ).values():
        if not table_report.get("compiledSha256"):
            continue
        skin_logical = str(table_report["logicalPath"])
        skin_payload = (
            auxiliary_root / skin_logical.rsplit("/", 1)[-1]
        ).read_bytes()
        if sha256_bytes(skin_payload) != table_report["compiledSha256"]:
            raise DeploymentBlockedError(
                f"Compiled skin cache checksum failed: {skin_logical}"
            )
        skin_original = target_index.require(skin_logical)
        add_resource(
            skin_logical,
            skin_payload,
            _compiled_record(skin_logical, skin_payload, skin_original),
            skin_original,
        )

    for language, localization in sorted(
        auxiliary_report["localization"].items()
    ):
        logical = str(localization["logicalPath"])
        payload = (
            auxiliary_root
            / f"localization_fsd_{language}.pickle"
        ).read_bytes()
        if sha256_bytes(payload) != localization["sha256"]:
            raise DeploymentBlockedError(
                f"Compiled localization checksum failed: {language}"
            )
        original = target_index.require(logical)
        add_resource(
            logical,
            payload,
            _compiled_record(logical, payload, original),
            original,
        )

    sof_payload = (sof_root / "data.black").read_bytes()
    if (
        sha256_bytes(sof_payload)
        != sof_report["aggregate"]["sha256"]
    ):
        raise DeploymentBlockedError(
            "Compiled SOF aggregate checksum failed"
        )
    sof_original = target_index.require(SOF_LOGICAL_PATH)
    add_resource(
        SOF_LOGICAL_PATH,
        sof_payload,
        _compiled_record(
            SOF_LOGICAL_PATH, sof_payload, sof_original
        ),
        sof_original,
    )

    for logical in payload_plan["logicalPaths"]:
        source_record = source_index.require(str(logical))
        payload = source_index.read(source_record)
        add_resource(
            source_record.logical_path,
            payload,
            source_record,
            None,
        )

    # 2D icon art, staged through the same content-addressed path as a hull's
    # geometry. An `iconids` row and the file it names are two halves of one
    # thing, and until this the compiler carried only the row.
    for entry in fsd_report.get("iconPayloads", []):
        if not entry.get("staged"):
            continue
        source_record = source_index.require(str(entry["logicalPath"]))
        add_resource(
            source_record.logical_path,
            source_index.read(source_record),
            source_record,
            None,
        )

    source_client_tables = ExportTables(Path(audit.source.export_root))
    source_types = source_client_tables.load("types")
    source_graphics = source_client_tables.load("graphicids")
    replacement_logical_paths = {
        value.casefold() for value in replacements
    }
    icon_matrix: list[dict[str, Any]] = []
    for ship in audit.modelled:
        type_row = source_types.get(ship.source_type_id, {})
        graphic_id = int(type_row.get("graphicID", ship.graphic_id))
        graphic = source_graphics.get(graphic_id, {})
        icon_info = (
            graphic.get("iconInfo")
            if isinstance(graphic, dict)
            else {}
        ) or {}
        folder = str(icon_info.get("folder") or "").rstrip("/")
        resolutions: dict[str, str | None] = {}
        for size in (64, 128, 512):
            candidates = (
                f"{folder}/{graphic_id}_{size}.png",
                f"{folder}/{graphic_id}_{size}.jpg",
            )
            resolutions[str(size)] = next(
                (
                    candidate
                    for candidate in candidates
                    if (
                        candidate.casefold()
                        in replacement_logical_paths
                        or target_index.get(candidate) is not None
                    )
                ),
                None,
            )
        icon_matrix.append(
            {
                "typeID": ship.source_type_id,
                "graphicID": graphic_id,
                "folder": folder,
                "resolutions": resolutions,
                "passed": bool(
                    folder and all(resolutions.values())
                ),
            }
        )
    if not all(item["passed"] for item in icon_matrix):
        raise DeploymentBlockedError(
            "One or more Serenity ships is missing its native "
            "64/128/512 icon set"
        )

    # The same proof for 2D art, and the reason the module path's blanket icon
    # refusal can narrow: every `iconids` row this bundle inserts is shown to
    # resolve against what the target will have once the bundle is applied --
    # its own ResFiles, or a payload this bundle stages.
    icon_payload_matrix: list[dict[str, Any]] = []
    for entry in fsd_report.get("iconPayloads", []):
        logical = str(entry.get("logicalPath") or "")
        icon_payload_matrix.append(
            {
                "iconID": entry.get("iconID"),
                "iconFile": entry.get("iconFile"),
                "logicalPath": entry.get("logicalPath"),
                "staged": bool(entry.get("staged")),
                # A row naming no file carries no art and is not asked to
                # prove any; the type it labels renders with the client's
                # default, exactly as it does on the target's own build.
                "passed": (
                    not entry.get("iconFile")
                    or logical.casefold() in replacement_logical_paths
                    or target_index.get(logical) is not None
                ),
            }
        )
    unresolved_icons = [
        str(item["iconFile"])
        for item in icon_payload_matrix
        if not item["passed"]
    ]
    if unresolved_icons:
        raise DeploymentBlockedError(
            "Serenity icon rows would install against art the applied target "
            "would not have: " + ", ".join(sorted(unresolved_icons))
        )

    source_prefetch = _source_prefetch_paths(source_index)
    for target, payload in _render_indexes(
        target_index, replacements, source_prefetch
    ).items():
        staged = _write_staged(
            destination / "client" / "tq" / target.name,
            payload,
        )
        digest = sha256_bytes(payload)
        artifacts.append(
            StagedArtifact(
                f"client-index:{target.name}",
                target,
                staged,
                digest,
                "client",
                True,
            )
        )
        manifest_artifacts.append(
            BundleArtifact(
                f"client-index:{target.name}",
                str(target),
                "client",
                sha256_file(target),
                digest,
                index_file=True,
            )
        )

    target_server_data = server_data_root(repository_root)
    for name, relative in sorted(
        server_report["outputFiles"].items()
    ):
        source = server_root / relative
        if sha256_file(source) != server_report["outputHashes"][name]:
            raise DeploymentBlockedError(
                f"Compiled server checksum failed: {name}"
            )
        target = target_server_data / name / "data.json"
        staged = _copy_staged(
            source,
            destination / "server" / name / "data.json",
        )
        digest = sha256_file(staged)
        artifacts.append(
            StagedArtifact(
                f"server:{name}",
                target,
                staged,
                digest,
                "server",
                False,
            )
        )
        manifest_artifacts.append(
            BundleArtifact(
                f"server:{name}",
                str(target),
                "server",
                sha256_file(target) if target.is_file() else None,
                digest,
                created_payload=not target.is_file(),
            )
        )

    target_server_root = repository_root / "server"
    # The item-manifest adapter and the Serenity fitting rules are all
    # server-source splices, and they land in the same artifact class so they
    # unwind through the same baseline. A moved optional hook is allowed to be
    # absent. `fitting_skips` carries the reason into the build report.
    fitting_payloads, fitting_skips = build_fitting_runtime_payloads(
        target_server_root
    )
    server_runtime_payloads = {
        **build_server_runtime_payloads(target_server_root),
        **fitting_payloads,
    }
    for target, payload in server_runtime_payloads.items():
        relative = target.relative_to(target_server_root)
        logical = (
            "server-runtime:"
            + relative.as_posix()
        )
        staged = _write_staged(
            destination / "server-runtime" / relative,
            payload,
        )
        digest = sha256_bytes(payload)
        artifacts.append(
            StagedArtifact(
                logical,
                target,
                staged,
                digest,
                "server",
                False,
            )
        )
        manifest_artifacts.append(
            BundleArtifact(
                logical,
                str(target),
                "server",
                sha256_file(target) if target.is_file() else None,
                digest,
                created_payload=not target.is_file(),
            )
        )

    market_plan = _read_json(server_root / "market-plan.json")
    market_target = default_market_database(
        repository_root / "server"
    )
    key = target_key(repository_root / "server")
    # Modules are allocated alongside the hulls: the ownership record is what
    # a rollback reads back, so anything this bundle inserts has to be in it.
    allocated_ids = {
        f"serenity:type:{type_id}": type_id
        for type_id in (
            *(entry.source_type_id for entry in audit.modelled),
            *(module.source_type_id for module in audit.compatible_modules),
        )
    }
    manifest = BundleManifest(
        bundle_id=uuid.uuid4().hex,
        application=APPLICATION,
        project_id=PROJECT_ID,
        target_key=key,
        build=target_build,
        build_fingerprints={
            "sourceResfileindexSha256": audit.source.index_sha256,
            "targetResfileindexSha256": audit.target.index_sha256,
            "fsdReportSha256": sha256_file(
                fsd_root / "compiled-fsd-report.json"
            ),
            "auxiliaryReportSha256": sha256_file(
                auxiliary_root
                / "compiled-auxiliary-report.json"
            ),
            "sofReportSha256": sha256_file(
                sof_root / "compiled-sof-report.json"
            ),
            "serverReportSha256": sha256_file(
                server_root / "compiled-server-report.json"
            ),
        },
        allocated_ids=allocated_ids,
        dependencies=sorted(
            [
                *fsd_report["tables"].keys(),
                "Info Bubbles",
                "localization",
                "Space Object Factory",
                "Serenity ResFiles payload closure",
                "server item/dogma/ship/skill/movement authority",
                "market seeding",
            ]
        ),
        artifacts=manifest_artifacts,
        required_restarts=["EveJS server", "market-server"],
    )
    atomic_write_json(destination / "manifest.json", manifest.to_dict())
    build_report = {
        "format": "elysian-serenity-prepared-bundle",
        "version": 1,
        "bundleID": manifest.bundle_id,
        "sourceBuild": source_build,
        "targetBuild": target_build,
        "shipCount": len(audit.ships),
        "modelledTypeCount": len(audit.modelled),
        "moduleCount": len(audit.compatible_modules),
        # The scope travels with the pack. The selection file lives in runtime
        # state and does not, so without this an operator holding a bundle --
        # or reading a rollback months later -- cannot tell a partial import
        # from a full one.
        "selection": selection_summary(audit),
        "logicalResourceCount": len(replacements),
        "newPhysicalPayloadCount": len(staged_physical_paths),
        "reusedPhysicalPayloadCount": len(reused_payloads),
        "sourceOnlyAssetCount": len(payload_plan["logicalPaths"]),
        "sourceOnlyAssetBytes": int(payload_plan["totalBytes"]),
        "resourceConflictCount": len(payload_plan["conflicts"]),
        "nonFatalMissingAliasCount": len(payload_plan["missing"]),
        "prefetchImportedCount": sum(
            logical.casefold() in source_prefetch
            for logical in payload_plan["logicalPaths"]
        ),
        "nativeIconMatrix": icon_matrix,
        "iconPayloadMatrix": icon_payload_matrix,
        "artifactCount": len(artifacts),
        "stagedBytes": sum(
            artifact.staged_path.stat().st_size
            for artifact in artifacts
        ),
        "clientNativeAcceptance": {
            "fsdTables": fsd_report["summary"]["tableCount"],
            "auxiliaryResources": auxiliary_report["summary"][
                "resourceCount"
            ],
            "sofModels": sof_report["nativeModelMatrix"]["count"],
        },
        "serverAcceptance": {
            "passed": server_report["passed"],
            "ships": server_report["counts"]["ships"],
            "activeEffects": server_report[
                "modifierCompatibility"
            ]["activeEffectCount"],
            "unsupportedModifiers": len(
                server_report["modifierCompatibility"]["unsupported"]
            ),
            "preservation": server_report["preservation"]["passed"],
        },
        # Not part of `passed`. A bundle may omit a fitting rule and still be
        # valid; the warning says which Serenity behavior remains unavailable.
        "fittingRuntime": {
            "installed": bool(fitting_payloads),
            "warnings": fitting_skips,
        },
        # Also not part of `passed`, and carried here so a reader of the
        # bundle sees what it does not contain without opening the plan.
        "tablesNotCarried": {
            "absentFromTarget": fsd_report.get(
                "unsupportedSourceTables", []
            ),
            "schemaDivergent": fsd_report.get(
                "schemaDivergentSourceTables", []
            ),
        },
        "passed": True,
    }
    atomic_write_json(
        destination / "prepared-bundle-report.json",
        build_report,
    )
    atomic_write_json(destination / "market-plan.json", market_plan)
    atomic_write_json(
        destination / "prepared-bundle.json",
        {
            "manifest": manifest.to_dict(),
            "marketDatabase": str(market_target),
            "marketPlan": market_plan,
            "artifacts": [
                {
                    "logicalName": artifact.logical_name,
                    "targetPath": str(artifact.target_path),
                    "stagedPath": str(
                        artifact.staged_path.relative_to(destination)
                    ),
                    "sha256": artifact.sha256,
                    "targetScope": artifact.target_scope,
                    "indexFile": artifact.index_file,
                }
                for artifact in artifacts
            ],
            "buildReport": build_report,
        },
    )
    return PreparedSerenityBundle(
        destination,
        manifest,
        artifacts,
        market_target,
        market_plan,
        build_report,
    )


def load_prepared_bundle(path: Path) -> PreparedSerenityBundle:
    root = Path(path).resolve()
    value = _read_json(root / "prepared-bundle.json")
    manifest = _manifest_from_dict(value["manifest"])
    artifacts = [
        StagedArtifact(
            str(item["logicalName"]),
            Path(item["targetPath"]),
            root / item["stagedPath"],
            str(item["sha256"]),
            str(item["targetScope"]),
            bool(item.get("indexFile")),
        )
        for item in value["artifacts"]
    ]
    for artifact in artifacts:
        if (
            not artifact.staged_path.is_file()
            or sha256_file(artifact.staged_path) != artifact.sha256
        ):
            raise DeploymentBlockedError(
                f"Prepared artifact checksum failed: "
                f"{artifact.logical_name}"
            )
    return PreparedSerenityBundle(
        root,
        manifest,
        artifacts,
        Path(value["marketDatabase"]),
        dict(value["marketPlan"]),
        dict(value["buildReport"]),
    )


def _roots_from_bundle(
    bundle: PreparedSerenityBundle,
) -> tuple[Path, Path]:
    client_root = next(
        (
            artifact.target_path.parents[1]
            for artifact in bundle.artifacts
            if artifact.logical_name.startswith("client-index:")
        ),
        None,
    )
    server_root = next(
        (
            parent
            for artifact in bundle.artifacts
            if artifact.target_scope == "server"
            for parent in artifact.target_path.parents
            if parent.name.casefold() == "server"
        ),
        None,
    )
    if client_root is None or server_root is None:
        raise DeploymentBlockedError(
            "Prepared bundle does not identify client and server roots"
        )
    return client_root, server_root


def _verify_pre_apply_drift(
    bundle: PreparedSerenityBundle,
) -> None:
    manifest_by_name = {
        artifact.logical_name: artifact
        for artifact in bundle.manifest.artifacts
    }
    for artifact in bundle.artifacts:
        declared = manifest_by_name[artifact.logical_name]
        target = artifact.target_path
        if declared.created_payload:
            if (
                target.exists()
                and sha256_file(target)
                != declared.replacement_sha256
            ):
                raise DeploymentBlockedError(
                    f"Content-addressed payload collision: {target}"
                )
            continue
        if declared.original_sha256 is None:
            if target.exists():
                raise DeploymentBlockedError(
                    f"Unexpected target appeared before apply: {target}"
                )
            continue
        if (
            not target.is_file()
            or sha256_file(target) != declared.original_sha256
        ):
            raise DeploymentBlockedError(
                f"Target drift detected before apply: {target}"
            )


def apply_prepared_bundle(
    bundle: PreparedSerenityBundle,
) -> Path:
    key = bundle.manifest.target_key
    with operation_lock(key, APPLICATION):
        state_target = (
            installation_dir(key) / "active-installation.json"
        )
        # Serenity used to accept exactly one owner underneath, an active Item
        # Forge pack, and refuse everything else. The suite-wide policy in
        # elysian_fsd.ownership allows any layer over any other; what it still
        # refuses is a stack that could not unwind.
        try:
            parent_state = resolve_parent_installation(
                active_owner(key),
                state_target,
                application=APPLICATION,
                project_id=bundle.manifest.project_id,
            )
        except OwnershipBlockedError as exc:
            raise DeploymentBlockedError(str(exc)) from exc
        _verify_pre_apply_drift(bundle)
        client_root, server_root = _roots_from_bundle(bundle)
        running = running_target_processes(client_root, server_root)
        if running:
            raise DeploymentBlockedError(
                "Close the target client, EveJS, and market processes "
                "before applying Serenity: "
                + ", ".join(running)
            )

        unique_targets = list(
            dict.fromkeys(
                [
                    *(artifact.target_path for artifact in bundle.artifacts),
                    state_target,
                ]
            )
        )
        baseline = create_baseline_archive(
            bundle.manifest, unique_targets
        )
        market_baseline = capture_market_baseline(
            bundle.market_database,
            bundle.market_plan,
        )
        state_staged = bundle.root / "active-installation.json"
        state = {
            **bundle.manifest.to_dict(),
            "application": APPLICATION,
            "baselineArchive": baseline.name,
            "parentInstallation": parent_installation_record(
                parent_state, state_target
            ),
            "marketPlan": bundle.market_plan,
            "marketRollback": market_baseline,
            "marketApplied": False,
            "state": "applying",
        }
        atomic_write_json(state_staged, state)
        state_artifact = StagedArtifact(
            "installation-state",
            state_target,
            state_staged,
            sha256_file(state_staged),
            "metadata",
            True,
        )
        files_applied = False
        try:
            apply_artifacts([*bundle.artifacts, state_artifact])
            files_applied = True
            apply_market_plan(
                bundle.market_database, bundle.market_plan
            )
            market_verification = verify_market_plan(
                bundle.market_database, bundle.market_plan
            )
            if not all(market_verification.values()):
                raise RuntimeError(
                    "Installed Serenity market rows failed verification"
                )
            state["marketApplied"] = True
            state["marketVerification"] = {
                str(key_value): value
                for key_value, value in market_verification.items()
            }
            state["state"] = "active"
            atomic_write_json(state_target, state)
        except Exception:
            try:
                restore_market_baseline(market_baseline)
            finally:
                if files_applied or state_target.exists():
                    with tempfile.TemporaryDirectory(
                        prefix="elysian-serenity-apply-rollback-"
                    ) as temporary:
                        files = extract_baseline(
                            baseline, Path(temporary)
                        )
                        restore_artifacts(files)
                baseline.unlink(missing_ok=True)
            raise
        return state_target


def verify_active_installation(
    repository_root: Path,
) -> dict[str, Any]:
    repository_root = Path(repository_root).resolve()
    key = target_key(repository_root / "server")
    state_path = installation_dir(key) / "active-installation.json"
    if not state_path.is_file():
        raise FileNotFoundError(
            "No active Elysian installation owns this target"
        )
    state = _read_json(state_path)
    if state.get("application") != APPLICATION:
        raise DeploymentBlockedError(
            f"The active bundle belongs to "
            f"{state.get('application', 'another Elysian tool')}"
        )
    _refuse_server_patch_record(state)
    artifact_checks = []
    for artifact in state.get("artifacts", []):
        path = Path(artifact["targetPath"])
        actual = sha256_file(path) if path.is_file() else None
        artifact_checks.append(
            {
                "logicalName": artifact["logicalName"],
                "expected": artifact["replacementSha256"],
                "actual": actual,
                "passed": actual
                == artifact["replacementSha256"],
            }
        )
    market_database = default_market_database(
        repository_root / "server"
    )
    market_checks = verify_market_plan(
        market_database,
        state["marketPlan"],
        require_exact_price=False,
    )
    data_root = server_data_root(repository_root)
    item_types = _read_json(data_root / "itemTypes" / "data.json")
    dogma = _read_json(data_root / "typeDogma" / "data.json")
    serenity_type_ids = {
        int(value)
        for key_name, value in state.get("allocatedIds", {}).items()
        if key_name.startswith("serenity:type:")
    }
    item_type_ids = {
        int(row["typeID"]) for row in item_types.get("types", [])
    }
    dogma_type_ids = {
        int(key_name)
        for key_name in dogma.get("typesByTypeID", {})
    }
    server_checks = {
        "itemTypes": serenity_type_ids <= item_type_ids,
        "typeDogma": serenity_type_ids <= dogma_type_ids,
    }
    # A fighter with no `fighterAbilities` record launches with no abilities
    # and says nothing about it, so this is checked on the installed tree
    # rather than trusted from the compile. Read back from `itemTypes` because
    # that is where the installed categories are.
    installed_fighter_ids = {
        int(row["typeID"])
        for row in item_types.get("types", [])
        if int(row["typeID"]) in serenity_type_ids
        and int(row.get("categoryID") or 0) == FIGHTER_CATEGORY_ID
    }
    if installed_fighter_ids:
        fighter_document = _read_json(
            data_root / FIGHTER_DOCUMENT / "data.json"
        )
        server_checks["fighterAbilities"] = installed_fighter_ids <= {
            int(key)
            for key, value in (
                fighter_document.get("fighterTypesByID") or {}
            ).items()
            if (value or {}).get("abilitySlots")
        }
    result = {
        "format": "elysian-serenity-install-verification",
        "version": 1,
        "bundleID": state["bundleId"],
        "state": state.get("state"),
        "artifactChecks": artifact_checks,
        "marketChecks": {
            str(key_value): value
            for key_value, value in market_checks.items()
        },
        "serverChecks": server_checks,
        # Ships AND hull-restricted modules. This was named `shipTypeIDs` and
        # counted against a literal 23 back when the import was ships only;
        # the modules made both wrong.
        "installedTypeIDs": sorted(serenity_type_ids),
        "installedTypeCount": len(serenity_type_ids),
    }
    result["passed"] = bool(
        state.get("state") == "active"
        and all(item["passed"] for item in artifact_checks)
        and all(market_checks.values())
        and all(server_checks.values())
        # Deliberately not a fixed number. The set comes out of the record's
        # own `allocatedIds`, so comparing its size to a constant asserted
        # nothing about the installation — only that this project still
        # imports exactly as many types as it did the day the literal was
        # written. What actually matters is that every allocated type is
        # present in the server authority, and `server_checks` above is that.
        and len(serenity_type_ids) > 0
    )
    return result


def rollback_active_bundle(
    repository_root: Path, owner_root: Path | None = None
) -> dict[str, Any]:
    """Remove the active Serenity layer and restore its parent exactly.

    `owner_root` names the EveJS folder holding the record, when that is not
    this one. Everything the rollback needs is in the record already -- the
    client root comes out of its own `client-index:` artifact, the market
    database out of `marketRollback.databasePath`, and every target path out
    of the baseline archive -- so the only thing the folder decides is where
    to read the record, its baseline and its lock from. Which means the layer
    comes off whole: the owning folder's server source and market rows are
    restored along with the shared client, because a half-removed layer is
    worse than one nobody could remove.
    """

    repository_root = Path(repository_root).resolve()
    owner_root = None if owner_root is None else Path(owner_root).resolve()
    foreign = owner_root is not None and owner_root != repository_root
    # `None` rather than `repository_root` when the record is this folder's:
    # the default is the running tool's shared runtime root, which is not
    # always the same directory as the target and is what the suite patches.
    # Substituting a path here would quietly stop resolving that default.
    record_root = owner_root if foreign else None
    server_root = (owner_root or repository_root) / "server"
    key = target_key(server_root)
    with operation_lock(key, APPLICATION, record_root):
        state_path = (
            installation_dir(key, record_root) / "active-installation.json"
        )
        if not state_path.is_file():
            raise FileNotFoundError(
                "No active Elysian bundle owns this target"
                if not foreign
                else f"No active Elysian bundle is recorded in {owner_root}"
            )
        state = _read_json(state_path)
        if state.get("application") != APPLICATION:
            raise DeploymentBlockedError(
                f"The active bundle belongs to "
                f"{state.get('application', 'another Elysian tool')}"
            )
        _refuse_server_patch_record(state)
        client_root = next(
            (
                Path(artifact["targetPath"]).parents[1]
                for artifact in state.get("artifacts", [])
                if str(artifact.get("logicalName", "")).startswith(
                    "client-index:"
                )
            ),
            None,
        )
        if client_root is None:
            raise DeploymentBlockedError(
                "Active Serenity state has no client index"
            )
        if foreign:
            _refuse_unshared_client(
                repository_root, owner_root, client_root
            )
        running = running_target_processes(client_root, server_root)
        if running:
            raise DeploymentBlockedError(
                "Close the target client, EveJS, and market processes "
                "before removing Serenity: "
                + ", ".join(running)
            )
        drifted = drifted_targets(state)
        if drifted:
            raise DeploymentBlockedError(
                "These targets have changed since this import was applied, so "
                "rolling back would put the older content back over them:\n"
                + describe_drift(drifted)
                + "\nIf you upgraded EveJS while this import was applied, the "
                "baseline predates the upgrade and must not be restored."
            )

        baseline = (
            installation_dir(key, record_root) / state["baselineArchive"]
        )
        if not baseline.is_file():
            raise DeploymentBlockedError(
                f"Serenity rollback baseline is missing: {baseline}"
            )
        state["state"] = "rolling-back"
        atomic_write_json(state_path, state)
        market_database = default_market_database(server_root)
        market_restored = False
        try:
            restore_market_baseline(state["marketRollback"])
            market_restored = True
            with tempfile.TemporaryDirectory(
                prefix="elysian-serenity-rollback-"
            ) as temporary:
                files = extract_baseline(
                    baseline, Path(temporary)
                )
                restore_artifacts(files)
        except Exception:
            if market_restored:
                apply_market_plan(
                    market_database, state["marketPlan"]
                )
            state["state"] = "active"
            atomic_write_json(state_path, state)
            raise
        # The baseline outlives the check on purpose. This is the one moment
        # where somebody needs to see what the target held before the apply,
        # and deleting the archive first would throw that away.
        parent_restored = parent_was_restored(state, state_path)
        if not parent_restored:
            raise RuntimeError(
                "Serenity files rolled back but the parent installation "
                "state was not restored exactly. The baseline archive has "
                f"been kept at {baseline}"
            )
        baseline.unlink(missing_ok=True)
        parent = (
            _read_json(state_path)
            if state_path.is_file()
            else None
        )
        return {
            "format": "elysian-serenity-rollback-report",
            "version": 1,
            "removedBundleID": state["bundleId"],
            # Named even when it is this folder, so a report is readable
            # without knowing which way it was run.
            "ownerRoot": str(owner_root or repository_root),
            "removedFromAnotherInstallation": foreign,
            "parentRestored": parent_restored,
            "parentApplication": (
                parent.get("application") if parent else None
            ),
            "parentBundleID": (
                parent.get("bundleId") if parent else None
            ),
            "passed": parent_restored,
        }
