from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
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
from elysian_fsd.hashing import md5_bytes, sha256_bytes, sha256_file
from elysian_fsd.ownership import (
    OwnershipBlockedError,
    active_owner,
    installation_dir,
    operation_lock,
    parent_installation_record,
    parent_was_restored,
    resolve_parent_installation as resolve_shared_parent,
    target_key,
)
from elysian_fsd.resource_index import ResourceIndex, ResourceRecord
from elysian_fsd.transaction import (
    StagedArtifact,
    apply_artifacts,
    atomic_write_json,
    restore_artifacts,
)
from elysian_fsd.evejs import server_data_root

from .catalog import ClientCatalog
from .compiler import ItemForgeCompiler
from .localization import localization_records, patch_language_payload
from .market_adapter import (
    apply_market_plan,
    build_market_plan,
    capture_market_baseline,
    default_market_database,
    restore_market_baseline,
)
from .models import ItemPack
from .server_adapter import write_server_documents
from .server_runtime import build_server_runtime_payloads


APPLICATION = "Elysian Item Forge"

# Serenity already layers over an active Item Forge bundle, recording it as its
# parentInstallation. Item Forge accepts the reverse for the same reason: a
# Serenity import otherwise takes exclusive ownership of the target and locks
# Item Forge out of it entirely until the whole import is rolled back.
SERENITY_APPLICATION = "Elysian Serenity Importer"


class DeploymentBlockedError(RuntimeError):
    pass


@dataclass(slots=True)
class PreparedItemBundle:
    root: Path
    manifest: BundleManifest
    artifacts: list[StagedArtifact]
    manifest_path: Path
    market_database: Path
    market_plan: dict[str, Any]


def running_target_processes(client_root: Path, server_root: Path) -> list[str]:
    if os.name != "nt":
        return []
    repository_path = server_root.resolve().parent
    aliases = [repository_path]
    # Windows reports the spelling used to launch an executable. John keeps
    # an EvEJS junction pointing at the repository, so a process launched via
    # that alias must still own the same physical installation.
    try:
        for candidate in repository_path.parent.iterdir():
            try:
                if (
                    candidate.is_dir()
                    and candidate.absolute() != repository_path
                    and candidate.samefile(repository_path)
                ):
                    aliases.append(candidate)
            except OSError:
                continue
    except OSError:
        pass
    try:
        client_relative = client_root.resolve().relative_to(repository_path)
    except ValueError:
        client_relative = None
    try:
        server_relative = server_root.resolve().relative_to(repository_path)
    except ValueError:
        server_relative = None

    def ps_array(values: list[Path]) -> str:
        return "@(" + ",".join(
            "'" + str(value).replace("'", "''") + "'"
            for value in values
        ) + ")"

    clients = ps_array(
        [client_root.resolve()]
        if client_relative is None
        else [alias / client_relative for alias in aliases]
    )
    servers = ps_array(
        [server_root.resolve()]
        if server_relative is None
        else [alias / server_relative for alias in aliases]
    )
    repositories = ps_array(aliases)
    script = (
        "$clients=" + clients + ";$servers=" + servers
        + ";$repositories=" + repositories + ";"
        "$serverNames=@('node.exe','nodejs.exe');"
        "Get-CimInstance Win32_Process | Where-Object {$process=$_;"
        "($process.ExecutablePath -and ($clients | Where-Object {"
        "$process.ExecutablePath.StartsWith($_,[System.StringComparison]::OrdinalIgnoreCase)"
        "})) -or "
        "($serverNames -contains $process.Name.ToLowerInvariant() -and $process.CommandLine -and ($servers | Where-Object {"
        "$process.CommandLine.Contains($_)"
        "})) -or "
        "($process.Name -ieq 'market-server.exe' -and $process.ExecutablePath -and "
        "($repositories | Where-Object {"
        "$process.ExecutablePath.StartsWith($_,[System.StringComparison]::OrdinalIgnoreCase)"
        "}))"
        "} | Select-Object -ExpandProperty Name"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return sorted({line.strip() for line in result.stdout.splitlines() if line.strip()})


def _content_path(logical_path: str, payload: bytes, original: ResourceRecord | None) -> str:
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
        prefix = hashlib.sha256(logical_path.casefold().encode("utf-8")).hexdigest()[:16]
        directory = prefix[:2]
    return f"{directory}/{prefix}_{content_hash}"


def _resource_record(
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


def _write_staged(root: Path, relative: Path, payload: bytes) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def prepare_item_bundle(
    pack: ItemPack,
    catalog: ClientCatalog,
    destination: Path,
    *,
    scan_dependencies: bool = True,
) -> PreparedItemBundle:
    compiler = ItemForgeCompiler(catalog)
    intent = compiler.build_intent(pack, scan_dependencies=scan_dependencies)
    report = compiler.validate(pack, intent)
    blocking = [issue.message for issue in report.issues if issue.blocking]
    if blocking:
        raise DeploymentBlockedError(
            "Item pack is incomplete and cannot be bundled:\n- " + "\n- ".join(blocking)
        )
    compiled_fsd = compiler.compile_verified_client(intent)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    index = ResourceIndex.load(catalog.profile.tq_root)
    replacements: dict[str, ResourceRecord] = {}
    artifacts: list[StagedArtifact] = []
    manifest_artifacts: list[BundleArtifact] = []

    def add_resource(logical: str, payload: bytes, original: ResourceRecord | None) -> None:
        record = _resource_record(logical, payload, original)
        replacements[logical] = record
        staged = _write_staged(
            destination,
            Path("client") / "ResFiles" / Path(record.hashed_path),
            payload,
        )
        target = catalog.profile.client_root / "ResFiles" / Path(record.hashed_path)
        digest = sha256_file(staged)
        artifacts.append(
            StagedArtifact(
                f"client-resource:{logical}",
                target,
                staged,
                digest,
                "client",
                False,
            )
        )
        manifest_artifacts.append(
            BundleArtifact(
                f"client-resource:{logical}",
                str(target),
                "client",
                sha256_file(target) if target.is_file() else None,
                digest,
                created_payload=not target.exists(),
                logical_original_sha256=(
                    sha256_file(index.physical_path(original))
                    if original
                    else None
                ),
            )
        )

    for table_name, payload in compiled_fsd.items():
        table = catalog.profile.table(table_name)
        add_resource(table.logical_path, payload, index.require(table.logical_path))

    for record in localization_records(index):
        payload = patch_language_payload(index.read(record), pack)
        add_resource(record.logical_path, payload, record)

    for item in pack.items:
        payload = intent.icons.get(item.item_id)
        if payload is None:
            continue
        logical = f"res:/ui/texture/icons/elysian/{item.target_icon_id}.png"
        add_resource(logical, payload, None)

    for target, payload in index.render_updated_files(replacements).items():
        staged = _write_staged(destination, Path("client") / "tq" / target.name, payload)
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

    if not catalog.profile.is_frontier:
        data_root = server_data_root(catalog.server_root)
        item_target = data_root / "itemTypes" / "data.json"
        dogma_target = data_root / "typeDogma" / "data.json"
        elysian_target = data_root / "elysianItems" / "data.json"
        item_stage = destination / "server" / "itemTypes.data.json"
        dogma_stage = destination / "server" / "typeDogma.data.json"
        elysian_stage = destination / "server" / "elysianItems.data.json"
        item_stage.parent.mkdir(parents=True, exist_ok=True)
        write_server_documents(
            intent.server,
            item_stage,
            dogma_stage,
            elysian_stage,
        )
        for logical, staged, target in (
            ("server:itemTypes", item_stage, item_target),
            ("server:typeDogma", dogma_stage, dogma_target),
            ("server:elysianItems", elysian_stage, elysian_target),
        ):
            digest = sha256_file(staged)
            artifacts.append(StagedArtifact(logical, target, staged, digest, "server"))
            manifest_artifacts.append(
                BundleArtifact(
                    logical,
                    str(target),
                    "server",
                    sha256_file(target) if target.is_file() else None,
                    digest,
                    created_payload=not target.exists(),
                )
            )

        for target, payload in build_server_runtime_payloads(
            catalog.server_root
        ).items():
            relative = target.relative_to(catalog.server_root)
            logical = (
                "server-runtime:"
                + relative.as_posix()
            )
            staged = _write_staged(
                destination,
                Path("server-runtime") / relative,
                payload,
            )
            digest = sha256_file(staged)
            artifacts.append(
                StagedArtifact(
                    logical,
                    target,
                    staged,
                    digest,
                    "server",
                )
            )
            manifest_artifacts.append(
                BundleArtifact(
                    logical,
                    str(target),
                    "server",
                    sha256_file(target) if target.is_file() else None,
                    digest,
                    created_payload=not target.exists(),
                )
            )

    key = target_key(catalog.server_root)
    fingerprints = {
        "resfileindexSha256": sha256_file(catalog.profile.resource_index_path),
        "schemaSetSha256": sha256_bytes(
            "\n".join(
                f"{table.name}:{table.schema_fingerprint}"
                for table in sorted(
                    catalog.profile.tables.values(), key=lambda value: value.name.casefold()
                )
            ).encode("utf-8")
        ),
    }
    allocated: dict[str, int] = {}
    for item in pack.items:
        allocated[f"{item.item_id}:type"] = int(item.target_type_id)
        if item.native_icon_id is None and not item.inherit_no_icon:
            allocated[f"{item.item_id}:icon"] = int(item.target_icon_id)
        allocated[f"{item.item_id}:name"] = int(item.name_message_id)
        allocated[f"{item.item_id}:description"] = int(item.description_message_id)
    manifest = BundleManifest(
        bundle_id=uuid.uuid4().hex,
        application="Elysian Item Forge",
        project_id=pack.project_id,
        target_key=key,
        build=catalog.profile.build,
        build_fingerprints=fingerprints,
        allocated_ids=allocated,
        dependencies=sorted(
            {
                table
                for dependency in intent.dependencies.values()
                for table in [
                    *dependency.identity_tables,
                    *dependency.membership_tables,
                ]
            }
        ),
        artifacts=manifest_artifacts,
        required_restarts=(["EVE Frontier client"] if catalog.profile.is_frontier else ["EveJS server", "market-server"]),
    )
    manifest_path = destination / "manifest.json"
    atomic_write_json(manifest_path, manifest.to_dict())
    for artifact in artifacts:
        if sha256_file(artifact.staged_path) != artifact.sha256:
            raise RuntimeError(f"Staged checksum failed: {artifact.logical_name}")
    (destination / "parity-report.json").write_text(
        json.dumps(intent.parity, indent=2, ensure_ascii=False) + "\n",
        "utf-8",
    )
    market_database = default_market_database(catalog.server_root)
    market_plan = build_market_plan(intent.server) if intent.server is not None else {"items": []}
    atomic_write_json(destination / "market-plan.json", market_plan)
    return PreparedItemBundle(
        destination,
        manifest,
        artifacts,
        manifest_path,
        market_database,
        market_plan,
    )


def is_own_active_bundle(
    owner: dict[str, Any] | None,
    project_id: str,
    state_target: Path,
) -> bool:
    """Is `owner` this same project's own active bundle?

    Deploying a pack that is already deployed is the ordinary authoring loop —
    edit an item, build, deploy again — and refusing it made every iteration
    cost a manual rollback first. It is a *replacement*, not a layer: the same
    project cannot sit on top of itself, because both builds write the same
    files and the lower baseline would be stranded underneath the upper one.

    The other two conditions are the ones `resolve_parent_installation` uses and
    they are load-bearing here too. Only the shared state record can be popped,
    because only that file is the one a baseline captures and restores; and a
    record that is not `active` belongs to an operation that did not finish, so
    the honest answer is to make somebody look at it rather than roll it back
    automatically.
    """
    if not owner:
        return False
    return (
        owner.get("application") == APPLICATION
        and owner.get("projectId") == project_id
        and owner.get("state") == "active"
        and Path(owner.get("_statePath", "")).resolve() == state_target.resolve()
    )


def active_own_bundle(
    server_root: Path,
    project_id: str,
) -> dict[str, Any] | None:
    """Read back this project's own active bundle, without changing anything.

    For asking the question before offering to act on it. Takes no lock and
    writes nothing, so the answer is advisory: `pop_own_active_bundle` checks
    again under the lock before it touches the target.
    """
    key = target_key(server_root)
    state_target = installation_dir(key) / "active-installation.json"
    owner = active_owner(key)
    if not is_own_active_bundle(owner, project_id, state_target):
        return None
    return {name: value for name, value in owner.items() if name != "_statePath"}


def pop_own_active_bundle(
    server_root: Path,
    project_id: str,
) -> dict[str, Any] | None:
    """Roll back this project's own active bundle so a new build can replace it.

    Returns the record that was popped, or `None` when this project does not own
    the target — in which case nothing happened and the caller should go on to
    apply normally, where an owner it may not replace raises the usual refusal.

    **The new bundle must be compiled after this, not before.** The compiler
    builds its payloads by transplanting into the target's *current* files, so a
    bundle prepared while the old one was still applied carries the old build's
    records inside it. Popping first is what makes the replacement a replacement
    rather than an accumulation.
    """
    key = target_key(server_root)
    with operation_lock(key, APPLICATION):
        state_path = installation_dir(key) / "active-installation.json"
        owner = active_owner(key)
        if not is_own_active_bundle(owner, project_id, state_path):
            return None
        popped = {name: value for name, value in owner.items() if name != "_statePath"}
        _rollback_locked(key, server_root, state_path)
        return popped


def resolve_parent_installation(
    owner: dict[str, Any] | None,
    state_target: Path,
    project_id: str,
) -> dict[str, Any] | None:
    """Decide whether this bundle may layer over the current target owner.

    The decision itself is the suite-wide policy in ``elysian_fsd.ownership``;
    this wrapper only re-raises it as the error type Item Forge's callers and UI
    already handle. It used to allow exactly one owner underneath — an active
    Serenity import — which meant an Item Forge pack could not sit on another
    Item Forge pack from a different project, nor on an FSD bundle, for no
    reason that the unwind actually required.
    """
    try:
        return resolve_shared_parent(
            owner,
            state_target,
            application=APPLICATION,
            project_id=project_id,
        )
    except OwnershipBlockedError as exc:
        raise DeploymentBlockedError(str(exc)) from exc


def apply_prepared_bundle(bundle: PreparedItemBundle) -> Path:
    key = bundle.manifest.target_key
    with operation_lock(key, APPLICATION):
        state_target = installation_dir(key) / "active-installation.json"
        parent_state = resolve_parent_installation(
            active_owner(key), state_target, bundle.manifest.project_id
        )
        client_targets = [
            artifact.target_path
            for artifact in bundle.artifacts
            if artifact.target_scope == "client"
        ]
        client_root = (
            next(
                (
                    path.parents[1]
                    for path in client_targets
                    if path.name in {"resfileindex.txt", "resfileindex_prefetch.txt"}
                ),
                None,
            )
        )
        server_targets = [
            artifact.target_path
            for artifact in bundle.artifacts
            if artifact.target_scope == "server"
        ]
        server_root = (
            next(
                (
                    parent
                    for target in server_targets
                    for parent in target.parents
                    if parent.name.casefold() == "server"
                ),
                None,
            )
        )
        if client_root:
            running = running_target_processes(client_root, server_root or client_root / "__client_only__")
            if running:
                raise DeploymentBlockedError(
                    "Close the target client, EveJS, and market processes before applying: "
                    + ", ".join(running)
                )
        for artifact, manifest_artifact in zip(
            bundle.artifacts, bundle.manifest.artifacts, strict=True
        ):
            if artifact.logical_name.startswith("client-resource:"):
                if (
                    artifact.target_path.exists()
                    and sha256_file(artifact.target_path)
                    != manifest_artifact.replacement_sha256
                ):
                    raise DeploymentBlockedError(
                        f"Content-addressed payload collision: {artifact.target_path}"
                    )
                continue
            if (
                not manifest_artifact.created_payload
                and manifest_artifact.original_sha256
                and (
                    not artifact.target_path.is_file()
                    or sha256_file(artifact.target_path) != manifest_artifact.original_sha256
                )
            ):
                raise DeploymentBlockedError(
                    f"Target drift detected before apply: {artifact.target_path}"
                )
        # The state record is captured in the baseline like any other target.
        # When this bundle layers over Serenity that restores Serenity's
        # ownership on rollback; when it does not, the baseline records the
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
            "state": "active",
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
            apply_market_plan(bundle.market_database, bundle.market_plan)
            state["marketApplied"] = True
            atomic_write_json(state_target, state)
        except Exception:
            if files_applied:
                restore_market_baseline(market_baseline)
                with tempfile.TemporaryDirectory(
                    prefix="elysian-item-apply-rollback-"
                ) as temporary:
                    files = extract_baseline(baseline, Path(temporary))
                    # The baseline covers state_target, so this restores a
                    # Serenity parent record rather than deleting it.
                    restore_artifacts(files)
            baseline.unlink(missing_ok=True)
            raise
        return state_target


def rollback_active_bundle(server_root: Path) -> None:
    key = target_key(server_root)
    with operation_lock(key, APPLICATION):
        _rollback_locked(
            key, server_root, installation_dir(key) / "active-installation.json"
        )


# The body of a rollback, with the operation lock already held. Separated so a
# redeploy can pop and re-apply inside one lock: the lock is not re-entrant, and
# a second acquisition from the same process opens its own handle and deadlocks
# against the first.
def _rollback_locked(key: str, server_root: Path, state_path: Path) -> None:
    if not state_path.is_file():
        raise FileNotFoundError("No active Elysian bundle owns this target")
    state = json.loads(state_path.read_text("utf-8"))
    if state.get("application") != APPLICATION:
        raise DeploymentBlockedError(
            f"The active bundle belongs to {state.get('application', 'another Elysian tool')}."
        )
    client_root = None
    for artifact in state.get("artifacts", []):
        if artifact.get("logicalName", "").startswith("client-index:"):
            client_root = Path(artifact["targetPath"]).parents[1]
            break
    if client_root:
        running = running_target_processes(client_root, server_root)
        if running:
            raise DeploymentBlockedError(
                "Close the target client, EveJS, and market processes before rollback: "
                + ", ".join(running)
            )
    drifted = drifted_targets(state)
    if drifted:
        raise DeploymentBlockedError(
            "These targets have changed since this pack was applied, so rolling "
            "back would put the older content back over them:\n"
            + describe_drift(drifted)
            + "\nIf you upgraded EveJS while this pack was applied, the baseline "
            "predates the upgrade and must not be restored."
        )
    baseline = installation_dir(key) / state["baselineArchive"]
    # The market rows and the files have to come back together. They cannot be
    # one transaction — one is SQLite, the other is the file journal — so if the
    # files fail to restore after the rows already have, put the rows back the
    # way the still-installed files expect them. Without this the target is left
    # with the pack's files installed and a market that says it is not.
    market_restored = False
    try:
        if state.get("marketRollback"):
            restore_market_baseline(state["marketRollback"])
            market_restored = True
        with tempfile.TemporaryDirectory(prefix="elysian-item-rollback-") as temporary:
            files = extract_baseline(baseline, Path(temporary))
            restore_artifacts(files)
    except Exception:
        if market_restored and state.get("marketPlan"):
            apply_market_plan(
                default_market_database(server_root), state["marketPlan"]
            )
        raise
    # Bundles applied by this version carry the state record in their
    # baseline, so the restore above has already put back the layer beneath
    # this one or removed the file. Only clear it by hand if the baseline
    # predates that and left this bundle's own record in place.
    if _state_still_owned_by(state_path, state.get("bundleId")):
        state_path.unlink(missing_ok=True)
    # The baseline outlives the check on purpose. This is the one moment where
    # somebody needs to see what the target held before the apply, and deleting
    # the archive first would throw that away.
    if not parent_was_restored(state, state_path):
        raise DeploymentBlockedError(
            "Item Forge files rolled back but the layer beneath was not "
            f"restored exactly. The baseline archive has been kept at "
            f"{baseline}. Look at the shared installation record before "
            "applying anything else to this target."
        )
    baseline.unlink(missing_ok=True)


def _state_still_owned_by(state_path: Path, bundle_id: Any) -> bool:
    if not state_path.is_file():
        return False
    try:
        current = json.loads(state_path.read_text("utf-8"))
    except (OSError, ValueError):
        return False
    return (
        current.get("application") == APPLICATION
        and current.get("bundleId") == bundle_id
    )
