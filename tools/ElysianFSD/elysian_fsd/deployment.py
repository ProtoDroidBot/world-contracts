from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from .bundle import (
    BundleArtifact,
    BundleManifest,
    create_baseline_archive,
    describe_drift,
    drifted_targets,
    extract_baseline,
)
from .client_manifest import (
    ClientManifestError,
    manifest_file_digest,
    update_resource_index_digest,
)
from .compiler import FsdCompiler
from .documents import DocumentLoader
from .hashing import (
    md5_bytes,
    sha256_bytes,
    sha256_file,
    stable_value_hash,
)
from .models import ChangeOperation, CompiledResource, FsdDocument
from .ownership import (
    OwnershipBlockedError,
    active_owner,
    installation_dir,
    operation_lock,
    parent_installation_record,
    parent_was_restored,
    resolve_parent_installation,
    target_key,
)
from .paths import REPO_ROOT
from .project import FsdProject
from .resource_index import ResourceIndex, ResourceRecord
from .transaction import (
    StagedArtifact,
    apply_artifacts,
    atomic_write_json,
    restore_artifacts,
)


APPLICATION_NAME = "Elysian FSD Workbench"


class FsdDeploymentBlocked(RuntimeError):
    pass


@dataclass(slots=True)
class PreparedFsdBundle:
    root: Path
    manifest: BundleManifest
    artifacts: list[StagedArtifact]
    manifest_path: Path


def _content_path(
    logical_path: str, payload: bytes, original: ResourceRecord
) -> str:
    content_hash = md5_bytes(payload)
    normalized = original.hashed_path.replace("\\", "/")
    directory, filename = (
        normalized.split("/", 1)
        if "/" in normalized
        else (content_hash[:2], normalized)
    )
    prefix = filename.split("_", 1)[0]
    return f"{directory}/{prefix}_{content_hash}"


def _write_staged(root: Path, relative: Path, payload: bytes) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def _apply_changes(document: FsdDocument, project_changes) -> FsdDocument:
    if document.source_sha256 != project_changes.base_sha256:
        raise FsdDeploymentBlocked(
            f"{document.table_name}: project baseline does not match this client"
        )
    records = document.records
    for change in project_changes.changes:
        if change.operation == ChangeOperation.INSERT:
            if not isinstance(records, dict):
                raise FsdDeploymentBlocked(
                    f"{document.table_name}: insert requires a keyed root"
                )
            if change.key in records:
                raise FsdDeploymentBlocked(
                    f"{document.table_name}: duplicate key {change.key!r}"
                )
            records[change.key] = copy.deepcopy(change.value)
        elif change.operation == ChangeOperation.DELETE:
            if not isinstance(records, dict) or change.key not in records:
                raise FsdDeploymentBlocked(
                    f"{document.table_name}: delete key is missing: {change.key!r}"
                )
            del records[change.key]
        elif change.operation == ChangeOperation.UPDATE:
            if change.key is None:
                if change.path:
                    target = records
                    for component in change.path[:-1]:
                        target = target[component]
                    target[change.path[-1]] = copy.deepcopy(change.value)
                else:
                    records = copy.deepcopy(change.value)
                    document.records = records
            else:
                if not isinstance(records, dict) or change.key not in records:
                    raise FsdDeploymentBlocked(
                        f"{document.table_name}: update key is missing: {change.key!r}"
                    )
                if change.path:
                    target = records[change.key]
                    for component in change.path[:-1]:
                        target = target[component]
                    target[change.path[-1]] = copy.deepcopy(change.value)
                else:
                    records[change.key] = copy.deepcopy(change.value)
        else:
            raise FsdDeploymentBlocked(
                f"{document.table_name}: unsupported change {change.operation}"
            )
    document.change_set = copy.deepcopy(project_changes)
    return document


def _validated_precompiled_resource(
    profile,
    table_name: str,
    changes,
    resources: Mapping[str, CompiledResource] | None,
) -> CompiledResource | None:
    if not resources:
        return None
    cached = next(
        (
            resource
            for name, resource in resources.items()
            if name.casefold() == table_name.casefold()
        ),
        None,
    )
    if cached is None:
        return None
    table = profile.table(table_name)
    expected_change_hash = stable_value_hash(changes.to_dict())
    problems = []
    if cached.table_name.casefold() != table.name.casefold():
        problems.append("table name")
    if cached.logical_path != table.logical_path:
        problems.append("logical path")
    if cached.schema_fingerprint.casefold() != table.schema_fingerprint.casefold():
        problems.append("schema fingerprint")
    if cached.change_set_hash != expected_change_hash:
        problems.append("change set")
    if cached.sha256 != sha256_bytes(cached.payload):
        problems.append("SHA-256")
    if cached.md5 != md5_bytes(cached.payload):
        problems.append("MD5")
    if problems:
        raise FsdDeploymentBlocked(
            f"{table.name}: cached compilation does not match its "
            + ", ".join(problems)
        )
    return cached


def prepare_fsd_bundle(
    profile,
    project: FsdProject,
    destination: Path,
    *,
    server_root: Path | None = None,
    precompiled_resources: Mapping[str, CompiledResource] | None = None,
    application_name: str = APPLICATION_NAME,
    export_root: Path | None = None,
) -> PreparedFsdBundle:
    if project.build != profile.build:
        raise FsdDeploymentBlocked(
            f"Project build {project.build} does not match client build {profile.build}"
        )
    documents = DocumentLoader(profile, export_root)
    compiler = FsdCompiler(profile, documents=documents)
    gate = compiler.release_gate_issues(project.change_sets)
    if gate:
        raise FsdDeploymentBlocked(
            "The project's native compiler verification has not passed:\n- "
            + "\n- ".join(gate[:20])
            + (f"\n- … {len(gate) - 20} more" if len(gate) > 20 else "")
        )
    if not project.change_sets:
        raise FsdDeploymentBlocked("The project contains no FSD changes")
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    index = ResourceIndex.load(profile.tq_root)
    replacements: dict[str, ResourceRecord] = {}
    artifacts: list[StagedArtifact] = []
    manifest_artifacts: list[BundleArtifact] = []

    for table_name, changes in sorted(project.change_sets.items()):
        document = _apply_changes(documents.load(table_name), changes)
        compiled = _validated_precompiled_resource(
            profile,
            table_name,
            changes,
            precompiled_resources,
        ) or compiler.compile(document)
        original = index.require(compiled.logical_path)
        record = ResourceRecord(
            compiled.logical_path,
            _content_path(compiled.logical_path, compiled.payload, original),
            compiled.md5,
            len(compiled.payload),
            len(compiled.payload),
        )
        replacements[compiled.logical_path] = record
        staged = _write_staged(
            destination,
            Path("client") / "ResFiles" / Path(record.hashed_path),
            compiled.payload,
        )
        target = profile.client_root / "ResFiles" / Path(record.hashed_path)
        artifacts.append(
            StagedArtifact(
                f"client-resource:{compiled.logical_path}",
                target,
                staged,
                compiled.sha256,
                "client",
            )
        )
        manifest_artifacts.append(
            BundleArtifact(
                f"client-resource:{compiled.logical_path}",
                str(target),
                "client",
                sha256_file(target) if target.is_file() else None,
                compiled.sha256,
                created_payload=not target.exists(),
                logical_original_sha256=sha256_file(
                    index.physical_path(original)
                ),
            )
        )

    index_payloads = index.render_updated_files(replacements)
    for target, payload in index_payloads.items():
        staged = _write_staged(
            destination, Path("client") / "tq" / target.name, payload
        )
        digest = sha256_file(staged)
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

    manifest_original_sha256 = None
    primary_index = (profile.tq_root / "resfileindex.txt").resolve()
    primary_payload = next(
        (
            payload
            for target, payload in index_payloads.items()
            if Path(target).resolve() == primary_index
        ),
        None,
    )
    if primary_payload is not None:
        manifest_target = profile.tq_root / "manifest.dat"
        if not manifest_target.is_file():
            raise FsdDeploymentBlocked(
                f"The target client has no manifest.dat beside its resource index: "
                f"{manifest_target}"
            )
        manifest_original = manifest_target.read_bytes()
        try:
            manifest_update = update_resource_index_digest(
                manifest_original, primary_payload
            )
        except ClientManifestError as exc:
            raise FsdDeploymentBlocked(
                f"Could not update manifest.dat for the staged resource index: {exc}"
            ) from exc
        manifest_staged = _write_staged(
            destination,
            Path("client") / "tq" / "manifest.dat",
            manifest_update.payload,
        )
        manifest_digest = sha256_file(manifest_staged)
        manifest_original_sha256 = sha256_file(manifest_target)
        artifacts.append(
            StagedArtifact(
                "client-manifest:manifest.dat",
                manifest_target,
                manifest_staged,
                manifest_digest,
                "client",
            )
        )
        manifest_artifacts.append(
            BundleArtifact(
                "client-manifest:manifest.dat",
                str(manifest_target),
                "client",
                manifest_original_sha256,
                manifest_digest,
            )
        )

    server_target = Path(server_root or (REPO_ROOT / "server"))
    key = target_key(server_target)
    manifest = BundleManifest(
        bundle_id=uuid.uuid4().hex,
        application=application_name,
        project_id=project.project_id,
        target_key=key,
        build=profile.build,
        build_fingerprints={
            "resfileindexSha256": sha256_file(profile.resource_index_path),
            **(
                {"manifestSha256": manifest_original_sha256}
                if manifest_original_sha256 is not None
                else {}
            ),
            "schemaSetSha256": sha256_bytes(
                "\n".join(
                    f"{table.name}:{table.schema_fingerprint}"
                    for table in sorted(
                        profile.tables.values(),
                        key=lambda value: value.name.casefold(),
                    )
                ).encode("utf-8")
            ),
        },
        allocated_ids={},
        dependencies=sorted(project.change_sets),
        artifacts=manifest_artifacts,
    )
    manifest_path = destination / "manifest.json"
    atomic_write_json(manifest_path, manifest.to_dict())
    return PreparedFsdBundle(destination, manifest, artifacts, manifest_path)


def running_target_processes(
    client_root: Path, server_root: Path
) -> list[str]:
    if os.name != "nt":
        return []
    client = str(client_root.resolve()).replace("'", "''")
    server = str(server_root.resolve()).replace("'", "''")
    script = (
        "$c='" + client + "';$s='" + server + "';"
        "$serverNames=@('node.exe','nodejs.exe');"
        "Get-CimInstance Win32_Process | Where-Object {"
        "($_.ExecutablePath -and $_.ExecutablePath.StartsWith("
        "$c,[System.StringComparison]::OrdinalIgnoreCase)) -or "
        "($serverNames -contains $_.Name.ToLowerInvariant() -and "
        "$_.CommandLine -and $_.CommandLine.Contains($s))"
        "} | Select-Object -ExpandProperty Name"
    )
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return sorted(
        {
            line.strip()
            for line in completed.stdout.splitlines()
            if line.strip()
        }
    )


def _validate_index_manifest_artifacts(bundle: PreparedFsdBundle) -> None:
    """Require digest-coupled client files to carry their matching manifest."""

    coupled: list[tuple[StagedArtifact, str]] = []
    for artifact in bundle.artifacts:
        if not artifact.index_file:
            continue
        name = artifact.target_path.name.casefold()
        if name == "resfileindex.txt":
            coupled.append((artifact, "app:/resfileindex.txt"))
        elif name == "code.ccp":
            coupled.append((artifact, "root:/code.ccp"))
    if not coupled:
        return
    coupled_targets = {
        str(artifact.target_path.resolve()).casefold()
        for artifact, _entry_name in coupled
    }
    if len(coupled_targets) != len(coupled):
        raise FsdDeploymentBlocked(
            "A client bundle contains duplicate manifest-coupled targets"
        )
    manifest_targets = {
        (artifact.target_path.parent / "manifest.dat").resolve()
        for artifact, _entry_name in coupled
    }
    if len(manifest_targets) != 1:
        raise FsdDeploymentBlocked(
            "Manifest-coupled client files do not share one manifest.dat"
        )
    manifest_target = next(iter(manifest_targets))
    manifests = [
        artifact
        for artifact in bundle.artifacts
        if artifact.logical_name == "client-manifest:manifest.dat"
        and artifact.target_path.resolve() == manifest_target
    ]
    if len(manifests) != 1:
        raise FsdDeploymentBlocked(
            "The staged client files have no matching manifest.dat update"
        )
    manifest_artifact = manifests[0]
    if not manifest_artifact.staged_path.is_file():
        raise FsdDeploymentBlocked(
            f"The staged manifest.dat is missing: {manifest_artifact.staged_path}"
        )
    try:
        manifest_payload = manifest_artifact.staged_path.read_bytes()
    except (ClientManifestError, OSError) as exc:
        raise FsdDeploymentBlocked(
            f"The staged manifest.dat is invalid: {exc}"
        ) from exc
    for artifact, entry_name in coupled:
        try:
            declared_digest = manifest_file_digest(manifest_payload, entry_name)
        except ClientManifestError as exc:
            raise FsdDeploymentBlocked(
                f"The staged manifest.dat is invalid: {exc}"
            ) from exc
        if declared_digest.casefold() != artifact.sha256.casefold():
            raise FsdDeploymentBlocked(
                f"The staged manifest.dat digest does not match "
                f"{artifact.target_path.name}"
            )


def apply_prepared_fsd_bundle(
    bundle: PreparedFsdBundle,
    *,
    server_root: Path | None = None,
    progress_detail: Callable[[str, int, int], None] | None = None,
    application_name: str = APPLICATION_NAME,
) -> Path:
    _validate_index_manifest_artifacts(bundle)
    server_target = Path(server_root or (REPO_ROOT / "server"))
    key = bundle.manifest.target_key
    if bundle.manifest.application != application_name:
        raise FsdDeploymentBlocked(
            "The prepared bundle belongs to "
            f"{bundle.manifest.application}, not {application_name}"
        )
    with operation_lock(key, application_name):
        state_target = installation_dir(key) / "active-installation.json"
        try:
            parent_state = resolve_parent_installation(
                active_owner(key),
                state_target,
                application=application_name,
                project_id=bundle.manifest.project_id,
            )
        except OwnershipBlockedError as exc:
            raise FsdDeploymentBlocked(str(exc)) from exc
        indexes = [
            item.target_path
            for item in bundle.artifacts
            if item.index_file
        ]
        client_root = indexes[0].parents[1] if indexes else None
        if client_root:
            running = running_target_processes(client_root, server_target)
            if running:
                raise FsdDeploymentBlocked(
                    "Close target processes before applying: "
                    + ", ".join(running)
                )
        for artifact, declared in zip(
            bundle.artifacts, bundle.manifest.artifacts, strict=True
        ):
            if artifact.logical_name.startswith("client-resource:"):
                if (
                    artifact.target_path.exists()
                    and sha256_file(artifact.target_path)
                    != declared.replacement_sha256
                ):
                    raise FsdDeploymentBlocked(
                        f"Content-addressed collision: {artifact.target_path}"
                    )
            elif (
                declared.original_sha256
                and (
                    not artifact.target_path.is_file()
                    or sha256_file(artifact.target_path)
                    != declared.original_sha256
                )
            ):
                raise FsdDeploymentBlocked(
                    f"Target drift detected: {artifact.target_path}"
                )
        # The state record is captured in the baseline like any other target.
        # When this bundle layers over another tool that restores the previous
        # owner's record on rollback; when it does not, the baseline records the
        # file as absent and the restore deletes it.
        targets = list(
            dict.fromkeys(
                [
                    *(artifact.target_path for artifact in bundle.artifacts),
                    state_target,
                ]
            )
        )
        baseline = create_baseline_archive(bundle.manifest, targets)
        state_staged = bundle.root / "active-installation.json"
        atomic_write_json(
            state_staged,
            {
                **bundle.manifest.to_dict(),
                "baselineArchive": baseline.name,
                "parentInstallation": parent_installation_record(
                    parent_state, state_target
                ),
                "state": "active",
            },
        )
        state_artifact = StagedArtifact(
            "installation-state",
            state_target,
            state_staged,
            sha256_file(state_staged),
            "metadata",
            True,
        )
        staged_artifacts = [*bundle.artifacts, state_artifact]
        if progress_detail:
            progress_detail("Applying verified merge", 0, len(staged_artifacts))

        def report_apply_progress(
            current: int,
            total: int,
            _artifact: StagedArtifact,
        ) -> None:
            if progress_detail and (
                current == total or current == 1 or current % 25 == 0
            ):
                progress_detail("Applying verified merge", current, total)

        try:
            apply_artifacts(
                staged_artifacts,
                progress_callback=report_apply_progress,
            )
        except Exception:
            baseline.unlink(missing_ok=True)
            raise
        return state_target


def rollback_active_fsd_bundle(
    *,
    server_root: Path | None = None,
    progress_detail: Callable[[str, int, int], None] | None = None,
    application_name: str = APPLICATION_NAME,
) -> None:
    server_target = Path(server_root or (REPO_ROOT / "server"))
    key = target_key(server_target)
    with operation_lock(key, application_name):
        state_path = installation_dir(key) / "active-installation.json"
        if not state_path.is_file():
            raise FileNotFoundError("No active Elysian bundle owns this target")
        state = json.loads(state_path.read_text("utf-8"))
        if state.get("application") != application_name:
            raise FsdDeploymentBlocked(
                f"The active bundle belongs to {state.get('application', 'another tool')}"
            )
        client_root = None
        for artifact in state.get("artifacts", []):
            if artifact.get("logicalName", "").startswith("client-index:"):
                client_root = Path(artifact["targetPath"]).parents[1]
                break
        if client_root:
            running = running_target_processes(client_root, server_target)
            if running:
                raise FsdDeploymentBlocked(
                    "Close target processes before rollback: "
                    + ", ".join(running)
                )
        if progress_detail:
            progress_detail("Checking rollback safety", 0, 0)
        drifted = drifted_targets(state)
        if drifted:
            raise FsdDeploymentBlocked(
                "These targets have changed since this bundle was applied, so "
                "rolling back would put the older content back over them:\n"
                + describe_drift(drifted)
                + "\nIf you upgraded EveJS while this bundle was applied, the "
                "baseline predates the upgrade and must not be restored."
            )
        baseline = installation_dir(key) / state["baselineArchive"]
        with tempfile.TemporaryDirectory(
            prefix="elysian-fsd-rollback-"
        ) as temporary:
            if progress_detail:
                progress_detail("Reading rollback baseline", 0, 0)
            baseline_files = extract_baseline(baseline, Path(temporary))
            rollback_labels = {
                str(Path(artifact["targetPath"]).resolve()): str(
                    artifact.get("logicalName") or artifact["targetPath"]
                )
                for artifact in state.get("artifacts", [])
                if artifact.get("targetPath")
            }
            rollback_labels[str(state_path.resolve())] = "merge installation state"

            def report_rollback_progress(
                current: int,
                total: int,
                target: Path,
            ) -> None:
                if not progress_detail:
                    return
                item = rollback_labels.get(str(target.resolve()), str(target))
                progress_detail(f"Rolling back {item}", current, total)

            restore_artifacts(
                baseline_files,
                progress_callback=report_rollback_progress,
            )
        # Bundles applied by this version carry the state record in their own
        # baseline, so the restore above has already put back the layer beneath
        # this one or removed the file. Only clear it by hand if the baseline
        # predates that and left this bundle's own record standing.
        if _state_still_owned_by(
            state_path,
            state.get("bundleId"),
            application_name=application_name,
        ):
            state_path.unlink(missing_ok=True)
        # The baseline outlives the check on purpose. This is the one moment
        # where somebody needs to see what the target held before the apply,
        # and deleting the archive first would throw that away.
        if not parent_was_restored(state, state_path):
            raise FsdDeploymentBlocked(
                "FSD files rolled back but the layer beneath was not restored "
                "exactly. The baseline archive has been kept at "
                f"{baseline}. Look at the shared installation record before "
                "applying anything else to this target."
            )
        baseline.unlink(missing_ok=True)


def _state_still_owned_by(
    state_path: Path,
    bundle_id: str | None,
    *,
    application_name: str = APPLICATION_NAME,
) -> bool:
    if not state_path.is_file():
        return False
    try:
        current = json.loads(state_path.read_text("utf-8"))
    except (OSError, ValueError):
        return False
    return (
        current.get("application") == application_name
        and current.get("bundleId") == bundle_id
    )
