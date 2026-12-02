from __future__ import annotations

import copy
import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .hashing import sha256_file
from .paths import REPO_ROOT, SHARED_RUNTIME_ROOT


class TargetBusyError(RuntimeError):
    pass


class OwnershipBlockedError(RuntimeError):
    """The layering policy refuses this apply.

    Each tool catches this and re-raises its own deployment error, so callers
    and UIs keep seeing the exception type they always have.
    """


def target_key(server_root: Path) -> str:
    target_root = Path(server_root).resolve()
    # ElysianRegion identifies an installation by the EveJS repository root,
    # while FSD/Item Forge naturally receive its nested ``server`` directory.
    # Normalize both call shapes to the same identity so all three tools own
    # and lock the exact same target.
    if (
        target_root.name.casefold() == "server"
        and (target_root / "src").is_dir()
    ):
        target_root = target_root.parent
    normalized = str(target_root).casefold().encode("utf-8")
    return hashlib.sha256(normalized).hexdigest()[:20]


# `repo_root` is the EveJS installation whose record is being read, and it
# defaults to the one this tool is running from. That default is the whole
# behaviour for every caller that has one target: the record a tool writes
# lives beside the tool.
#
# It is a parameter at all because a record's location and its subject are two
# different things. An installation owns its own server source and its own
# market database, but the EVE client it writes FSD into is chosen by
# configuration and can be shared with another EveJS folder. When it is, the
# other folder can see the layer in the bytes and not in any record it can
# reach. Passing the owning folder here is how a tool reads that record where
# it actually is; nothing about which record is authoritative changes.
def _runtime_root(repo_root: Path | None) -> Path:
    if repo_root is None:
        return SHARED_RUNTIME_ROOT
    return Path(repo_root).resolve() / "tools" / ".elysian" / "runtime"


def _repo_root(repo_root: Path | None) -> Path:
    return REPO_ROOT if repo_root is None else Path(repo_root).resolve()


def installation_dir(key: str, repo_root: Path | None = None) -> Path:
    return _runtime_root(repo_root) / "installations" / key


def active_owner(key: str, repo_root: Path | None = None) -> dict | None:
    shared = installation_dir(key, repo_root) / "active-installation.json"
    candidates = [shared]
    candidates.extend(
        (
            _repo_root(repo_root)
            / "tools"
            / "ElysianRegion"
            / version
            / "runtime"
            / "installations"
            / key
            / "active-installation.json"
        )
        for version in ("V2", "V1")
    )
    for path in candidates:
        if path.is_file():
            try:
                value = json.loads(path.read_text("utf-8"))
                value["_statePath"] = str(path)
                return value
            except (OSError, ValueError):
                return {"application": "unknown Elysian tool", "_statePath": str(path)}
    return None


def resolve_parent_installation(
    owner: dict[str, Any] | None,
    state_target: Path,
    *,
    application: str,
    project_id: Any,
) -> dict[str, Any] | None:
    """Decide whether a bundle may layer over the target's current owner.

    One policy for all four tools, replacing the pairwise allowlists each of
    them used to carry. Anything may sit on top of anything else, to any depth:
    the stack is last-in-first-out and every apply captures the shared state
    record in its own baseline, so a rollback puts the previous owner's record
    back and the layer beneath becomes the top again. Each tool already refuses
    to roll back a record that is not its own, which is what keeps the unwind in
    reverse order.

    Returns the parent installation to record, or ``None`` when the target is
    unowned. Three things are still refused, and all three are about whether the
    unwind can work at all rather than about who owns what:

    ``_statePath`` must be the shared record. ``active_owner`` also reads
    ElysianRegion's own runtime directory, and a record there is not the file
    this bundle's baseline captures, so layering over it would leave no way to
    restore it.

    The owner must be ``active``. Any other state belongs to an operation that
    did not finish, and burying it under a new layer makes a person's problem
    into two people's problem.

    The same project may not layer over itself. That is a *replacement* — the
    ordinary edit-build-deploy loop — and both builds write the same files, so
    the lower baseline would be stranded underneath the upper one. Tools that
    support redeploying in place pop their own bundle first (see Item Forge's
    ``pop_own_active_bundle``); reaching here with your own record still applied
    means that did not happen.
    """
    if not owner:
        return None
    if Path(owner.get("_statePath", "")).resolve() != Path(state_target).resolve():
        raise OwnershipBlockedError(
            "This target is owned by "
            f"{_owner_label(owner)}, recorded outside the shared installation "
            "state. Roll it back with the tool that applied it."
        )
    if owner.get("state") != "active":
        raise OwnershipBlockedError(
            f"{_owner_label(owner)} left this target in the "
            f"'{owner.get('state', 'unknown')}' state. Finish or roll back that "
            "operation before applying another bundle."
        )
    if owner.get("application") == application and owner.get("projectId") == project_id:
        raise OwnershipBlockedError(
            f"{_owner_label(owner)} is already applied to this target from this "
            "same project. Roll it back first — a project cannot layer over "
            "itself."
        )
    return {
        name: copy.deepcopy(value)
        for name, value in owner.items()
        if name != "_statePath"
    }


def _owner_label(owner: dict[str, Any]) -> str:
    return (
        owner.get("application")
        or owner.get("projectName")
        or "another Elysian bundle"
    )


def parent_installation_record(
    parent_state: dict[str, Any] | None,
    state_target: Path,
) -> dict[str, Any] | None:
    """The ``parentInstallation`` block a layered bundle writes into its state.

    ``stateSha256`` is the digest of the parent's record as it stands right now,
    before this bundle overwrites it. Rollback compares the restored file
    against it, which is how a tool proves it handed ownership back to exactly
    the layer it took it from rather than to something that drifted underneath.
    """
    if not parent_state:
        return None
    return {
        "application": parent_state.get("application"),
        "bundleId": parent_state.get("bundleId"),
        "projectId": parent_state.get("projectId"),
        "stateSha256": (
            sha256_file(state_target) if Path(state_target).is_file() else None
        ),
    }


def parent_was_restored(state: dict[str, Any], state_target: Path) -> bool:
    """Did rolling this bundle back leave the layer beneath it exactly as found?

    An unlayered bundle recorded no parent, so the record should be gone. A
    layered one recorded the parent's digest, so the file should be back and
    match it byte for byte.
    """
    expected = (state.get("parentInstallation") or {}).get("stateSha256")
    state_target = Path(state_target)
    if expected is None:
        return not state_target.exists()
    return state_target.is_file() and sha256_file(state_target) == expected


@contextmanager
def operation_lock(
    key: str, application: str, repo_root: Path | None = None
) -> Iterator[None]:
    # The lock has to live where the record lives, not where the tool lives.
    # A rollback driven from another EveJS folder still has to exclude the
    # owning folder's own tools, and they only ever take this lock.
    paths = [installation_dir(key, repo_root) / ".operation.lock"]
    legacy = (
        _repo_root(repo_root)
        / "tools"
        / "ElysianRegion"
        / "V2"
        / "runtime"
        / "installations"
        / key
        / ".operation.lock"
    )
    # Acquiring the legacy V2 lock as well makes current ElysianRegion builds
    # participate in the shared lock without modifying that tool's source.
    if legacy.parent.parent.parent.is_dir():
        paths.append(legacy)
    streams = []
    try:
        # Only acquisition is "the target is busy". The operation itself runs
        # outside this handler because `FileNotFoundError` and every other
        # `OSError` a body can raise are not contention, and reporting a
        # missing ownership record as a lock held by somebody else sends the
        # reader looking for a process that was never running.
        try:
            for path in paths:
                path.parent.mkdir(parents=True, exist_ok=True)
                stream = path.open("a+b")
                streams.append(stream)
                if stream.tell() == 0:
                    stream.write(b"0")
                    stream.flush()
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise TargetBusyError(
                f"{application} cannot change this target while another Elysian operation is running."
            ) from exc
        yield
    finally:
        for stream in reversed(streams):
            try:
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            stream.close()
