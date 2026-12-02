"""The Serenity server-code patches on their own, as a removable layer.

A Serenity import carries these patches inside its bundle, and that is where
they belong: they are half of what makes the Colossus turrets fit, the Stellian
carry six drones, and an imported citadel reach the deployment service. But the
two halves come apart in the other direction as well. A tree can want the
*rules* without the *ships* — a fork carrying the turret springboard but not the
drone-cap rule, or a pack that was built while a hook site had moved and shipped
without one of them. Nothing about the patches depends on a type being imported;
the structure-catalogue sweep in particular fixes a stale catalogue whether the
types that exposed it came from this importer or anywhere else.

So this module installs exactly the payloads
``fitting_runtime.build_fitting_runtime_payloads`` produces, and nothing else.
It is not a shortcut past the ownership record: it takes one, with its own
baseline archive and its own parent, under the same application and a
**different project ID**. That distinction is what lets a full Serenity import
layer on top of a patch-only layer (different projects may stack) while a
second patch-only apply is refused (a project may not layer over itself), and
it is what each rollback path reads to refuse a record it did not write.

Two things this deliberately does not do:

- **It installs no Item Forge payload.** ``build_server_runtime_payloads``
  patches ``runtime.js`` and ``chatCommands.js`` for the item manifest, which
  has nothing to do with fitting and belongs to another tool's project.
- **It takes no ownership when there is nothing to install.** A payload that
  is byte-identical to the file already on disk is dropped before the layer is
  built, and a layer with no remaining payload is refused rather than applied.
  Owning a target in order to change none of it is the one outcome that would
  be worse than doing nothing.
"""

from __future__ import annotations

import json
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime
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
from elysian_fsd.evejs import configured_client_root
from elysian_fsd.hashing import sha256_bytes, sha256_file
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
from elysian_fsd.transaction import (
    StagedArtifact,
    apply_artifacts,
    atomic_write_json,
    restore_artifacts,
)
from elysian_item_forge.deployment import running_target_processes

from .deployment import APPLICATION, DeploymentBlockedError
# Same application, different project. Everything here that refuses a record
# reads this, and so does `deployment.py`, which refuses it right back. It is
# defined in `fitting_runtime` so the GUI can name the layer without importing
# the deployment stack.
from .fitting_runtime import (
    SERVER_PATCH_LABELS,
    SERVER_PATCH_PROJECT_ID,
    build_fitting_runtime_payloads,
    fitting_runtime_status,
)


__all__ = [
    "SERVER_PATCH_PROJECT_ID",
    "ServerPatchPlan",
    "active_server_patch_layer",
    "apply_server_patches",
    "plan_server_patches",
    "rollback_server_patches",
]


@dataclass(slots=True)
class ServerPatchPlan:
    """What a patch-only apply would write, and what it would not."""

    server_root: Path
    payloads: dict[Path, bytes] = field(default_factory=dict)
    # Files the adapter rebuilt and the target already matches byte for byte.
    # A file it declined to rebuild at all is in neither list: the optional
    # off-grid hook is simply absent from the result when the rule is already
    # there or the fork has no such consumer, and `warnings` is where a reason
    # appears if there is one.
    unchanged: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def has_work(self) -> bool:
        return bool(self.payloads)

    def to_dict(self) -> dict[str, Any]:
        return {
            "serverRoot": str(self.server_root),
            "filesToPatch": [str(path) for path in sorted(self.payloads)],
            "filesAlreadyPatched": [
                str(path) for path in sorted(self.unchanged)
            ],
            "warnings": list(self.warnings),
            "statuses": fitting_runtime_status(self.server_root),
        }


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text("utf-8"))


def _server_root(repository_root: Path) -> Path:
    return Path(repository_root).resolve() / "server"


def plan_server_patches(repository_root: Path) -> ServerPatchPlan:
    """The missing patches only, read off the target as it stands.

    ``build_fitting_runtime_payloads`` returns the patched form of every file
    it can build, including files it left alone because the rule is already
    there. Comparing each payload against the bytes on disk is what turns that
    into *missing*, and it is the same comparison for a rule this tool applied,
    a rule an earlier bundle applied, and a rule the fork was written with.
    """

    server_root = _server_root(repository_root)
    payloads, warnings = build_fitting_runtime_payloads(server_root)
    plan = ServerPatchPlan(server_root=server_root, warnings=list(warnings))
    for target, payload in payloads.items():
        if target.is_file() and target.read_bytes() == payload:
            plan.unchanged.append(target)
        else:
            plan.payloads[target] = payload
    return plan


def _staging_root(repository_root: Path, runtime_root: Path | None) -> Path:
    if runtime_root is not None:
        return Path(runtime_root).resolve() / "server-patches"
    return (
        Path(repository_root).resolve()
        / "tools"
        / "SerenityImporter"
        / "runtime"
        / "server-patches"
    )


def _process_check_client_root(repository_root: Path) -> Path:
    """A client root for the running-process check, or a harmless stand-in.

    The patches touch server source only, and the check that matters is the
    EveJS server itself. A tree with no configured client still gets that
    check rather than skipping the whole thing.
    """

    try:
        return configured_client_root(Path(repository_root))
    except Exception:
        return _server_root(repository_root)


def _pop_own_active_layer(repository_root: Path) -> dict[str, Any] | None:
    """Roll this layer's own active record back so an apply can replace it.

    A project cannot sit on top of itself — both applies write the same files,
    and the lower baseline would be stranded under the upper one. Refusing was
    the safe answer while the set of patches was fixed. It stopped being the
    useful one the moment the set could grow: a tool that learns a new patch
    leaves everyone who already applied this layer looking at a row that reads
    *Not applied yet* beside a button that only offers to remove things.

    So an apply over this layer's own record is a **replacement**: pop first,
    then plan. The order is the whole point. `plan_server_patches` reads the
    target's *current* files to decide what is missing, so a plan computed
    before the pop would describe the patched tree and find nothing to do,
    and one computed after describes the restored tree and finds everything —
    including whatever the previous version of this tool installed, which is
    then reinstalled alongside the new patch from one baseline.

    Returns the popped record, or ``None`` when this layer does not own the
    target, in which case nothing happened and the caller applies normally —
    where an owner it may not replace raises the usual refusal.

    The two conditions beyond application and project are the ones
    `resolve_parent_installation` uses, and they are load-bearing here too.
    Only the shared state record can be popped, because that is the file a
    baseline captures and restores; and a record that is not `active` belongs
    to an operation that did not finish, so the honest answer is to make
    somebody look at it rather than unwind it unasked.
    """

    server_root = _server_root(repository_root)
    key = target_key(server_root)
    state_target = installation_dir(key) / "active-installation.json"
    # Nothing to gain, so nothing to risk: a layer that is already carrying
    # every patch this tool installs is not popped at all, and the caller goes
    # on to the ordinary "cannot layer over itself" refusal. Popping a complete
    # layer would take a working target apart to put it back the same way.
    if not any(
        patch["status"] == "Not applied yet"
        for patch in fitting_runtime_status(server_root)
    ):
        return None
    with operation_lock(key, APPLICATION):
        owner = active_owner(key)
        if not owner:
            return None
        if (
            owner.get("application") != APPLICATION
            or owner.get("projectId") != SERVER_PATCH_PROJECT_ID
            or owner.get("state") != "active"
            or Path(owner.get("_statePath", "")).resolve()
            != state_target.resolve()
        ):
            return None
        popped = {
            name: value for name, value in owner.items() if name != "_statePath"
        }
    # Outside the lock, because `rollback_server_patches` takes it itself and
    # re-checks the application and project underneath — which is the check
    # that matters, since it is what keeps a record this tool did not write
    # from ever being restored over.
    rollback_server_patches(repository_root)
    return popped


def apply_server_patches(
    repository_root: Path,
    *,
    runtime_root: Path | None = None,
) -> dict[str, Any]:
    """Install the missing server patches as their own removable layer."""

    repository_root = Path(repository_root).resolve()
    server_root = _server_root(repository_root)
    key = target_key(server_root)
    # Before the lock and before the plan: an apply over this layer's own
    # record replaces it, and the plan has to be read off the restored tree.
    replaced = _pop_own_active_layer(repository_root)
    with operation_lock(key, APPLICATION):
        state_target = installation_dir(key) / "active-installation.json"
        plan = plan_server_patches(repository_root)
        if not plan.has_work:
            # Deliberately not an error, and deliberately not an install. The
            # honest answer to "apply what is missing" when nothing is missing
            # is to change nothing and take no ownership.
            return {
                "format": "elysian-serenity-server-patch-report",
                "version": 1,
                "applied": False,
                # A replacement that reaches here has already removed the old
                # layer, so say so: the target is unpatched and the reason it
                # was not re-patched is the same one that would have stopped a
                # first apply.
                "replacedBundleID": (
                    replaced.get("bundleId") if replaced else None
                ),
                "reason": (
                    "Every Serenity server patch this tool installs is "
                    "already present in the target."
                    if plan.unchanged
                    else "No Serenity server patch could be built for this "
                    "server."
                ),
                **plan.to_dict(),
            }
        try:
            parent_state = resolve_parent_installation(
                active_owner(key),
                state_target,
                application=APPLICATION,
                project_id=SERVER_PATCH_PROJECT_ID,
            )
        except OwnershipBlockedError as exc:
            raise DeploymentBlockedError(str(exc)) from exc

        running = running_target_processes(
            _process_check_client_root(repository_root), server_root
        )
        if running:
            raise DeploymentBlockedError(
                "Close the target client, EveJS, and market processes "
                "before patching server source: " + ", ".join(running)
            )

        bundle_id = uuid.uuid4().hex
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        destination = (
            _staging_root(repository_root, runtime_root)
            / f"serenity-fitting-rules-{stamp}-{bundle_id[:8]}"
        )
        destination.mkdir(parents=True, exist_ok=True)

        artifacts: list[StagedArtifact] = []
        manifest_artifacts: list[BundleArtifact] = []
        fingerprints: dict[str, str] = {}
        for target, payload in sorted(plan.payloads.items()):
            relative = target.relative_to(server_root)
            logical = "server-runtime:" + relative.as_posix()
            staged = destination / relative
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(payload)
            original = sha256_file(target) if target.is_file() else None
            digest = sha256_bytes(payload)
            fingerprints[relative.as_posix()] = original or ""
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
                    original,
                    digest,
                    created_payload=original is None,
                )
            )

        manifest = BundleManifest(
            bundle_id=bundle_id,
            application=APPLICATION,
            project_id=SERVER_PATCH_PROJECT_ID,
            target_key=key,
            # No client build is involved: this layer imports no type and
            # reads no resource index. The pre-patch digests below are the
            # fingerprint that means something for these artifacts.
            build=0,
            build_fingerprints=fingerprints,
            allocated_ids={},
            dependencies=sorted(SERVER_PATCH_LABELS.values()),
            artifacts=manifest_artifacts,
            required_restarts=["EveJS server"],
        )
        atomic_write_json(destination / "manifest.json", manifest.to_dict())

        unique_targets = list(
            dict.fromkeys(
                [
                    *(artifact.target_path for artifact in artifacts),
                    state_target,
                ]
            )
        )
        baseline = create_baseline_archive(manifest, unique_targets)
        state_staged = destination / "active-installation.json"
        state = {
            **manifest.to_dict(),
            "application": APPLICATION,
            "baselineArchive": baseline.name,
            "parentInstallation": parent_installation_record(
                parent_state, state_target
            ),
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
            apply_artifacts([*artifacts, state_artifact])
            files_applied = True
            state["state"] = "active"
            atomic_write_json(state_target, state)
        except Exception:
            if files_applied or state_target.exists():
                with tempfile.TemporaryDirectory(
                    prefix="elysian-serenity-patch-rollback-"
                ) as temporary:
                    restore_artifacts(
                        extract_baseline(baseline, Path(temporary))
                    )
            baseline.unlink(missing_ok=True)
            raise
        return {
            "format": "elysian-serenity-server-patch-report",
            "version": 1,
            "applied": True,
            "bundleID": bundle_id,
            # Set when this apply replaced an earlier patch layer of its own
            # rather than stacking on someone else's. The parent below is then
            # whatever that layer was sitting on, restored and re-recorded.
            "replacedBundleID": (
                replaced.get("bundleId") if replaced else None
            ),
            "statePath": str(state_target),
            "stagedAt": str(destination),
            "parentApplication": (
                (parent_state or {}).get("application")
            ),
            **plan.to_dict(),
        }


def active_server_patch_layer(repository_root: Path) -> dict[str, Any] | None:
    """The patch-only record if it is the active owner, else ``None``."""

    owner = active_owner(target_key(_server_root(repository_root)))
    if (
        owner
        and owner.get("application") == APPLICATION
        and owner.get("projectId") == SERVER_PATCH_PROJECT_ID
    ):
        return owner
    return None


def rollback_server_patches(repository_root: Path) -> dict[str, Any]:
    """Remove the patch-only layer and hand the target back to its parent."""

    repository_root = Path(repository_root).resolve()
    server_root = _server_root(repository_root)
    key = target_key(server_root)
    with operation_lock(key, APPLICATION):
        state_path = installation_dir(key) / "active-installation.json"
        if not state_path.is_file():
            raise FileNotFoundError(
                "No active Elysian bundle owns this target"
            )
        state = _read_json(state_path)
        if (
            state.get("application") != APPLICATION
            or state.get("projectId") != SERVER_PATCH_PROJECT_ID
        ):
            raise DeploymentBlockedError(
                "The active layer is not the Serenity server-patch layer; it "
                f"belongs to {state.get('application', 'another Elysian tool')}"
                f" / {state.get('projectId', 'an unknown project')}. Remove "
                "that first — layers come apart in the order they went on."
            )
        running = running_target_processes(
            _process_check_client_root(repository_root), server_root
        )
        if running:
            raise DeploymentBlockedError(
                "Close the target client, EveJS, and market processes "
                "before removing the server patches: " + ", ".join(running)
            )
        drifted = drifted_targets(state)
        if drifted:
            raise DeploymentBlockedError(
                "These server files have changed since the patches were "
                "applied, so restoring would put the older content back over "
                "them:\n"
                + describe_drift(drifted)
                + "\nIf you upgraded EveJS while these patches were applied, "
                "the baseline predates the upgrade and must not be restored."
            )
        baseline = installation_dir(key) / state["baselineArchive"]
        if not baseline.is_file():
            raise DeploymentBlockedError(
                f"Server-patch rollback baseline is missing: {baseline}"
            )
        state["state"] = "rolling-back"
        atomic_write_json(state_path, state)
        try:
            with tempfile.TemporaryDirectory(
                prefix="elysian-serenity-patch-rollback-"
            ) as temporary:
                restore_artifacts(
                    extract_baseline(baseline, Path(temporary))
                )
        except Exception:
            state["state"] = "active"
            atomic_write_json(state_path, state)
            raise
        # Same rule as the full import: the baseline outlives the parent check,
        # because it is the only copy of the pre-apply source.
        parent_restored = parent_was_restored(state, state_path)
        if not parent_restored:
            raise RuntimeError(
                "Server patches rolled back but the parent installation "
                "state was not restored exactly. The baseline archive has "
                f"been kept at {baseline}"
            )
        baseline.unlink(missing_ok=True)
        parent = _read_json(state_path) if state_path.is_file() else None
        return {
            "format": "elysian-serenity-server-patch-rollback",
            "version": 1,
            "removedBundleID": state["bundleId"],
            "parentRestored": parent_restored,
            "parentApplication": (
                parent.get("application") if parent else None
            ),
            "statuses": fitting_runtime_status(server_root),
            "passed": parent_restored,
        }
