from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .hashing import sha256_file
from .paths import SHARED_RUNTIME_ROOT


class TransactionError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class StagedArtifact:
    logical_name: str
    target_path: Path
    staged_path: Path
    sha256: str
    target_scope: str = "client"
    index_file: bool = False


_ATOMIC_REPLACE_ATTEMPTS = 10
_ATOMIC_REPLACE_INITIAL_DELAY = 0.02
_ATOMIC_REPLACE_MAX_DELAY = 0.25


def _replace_with_retry(temporary: Path, path: Path) -> None:
    """Replace a file despite short-lived Windows sharing violations.

    Antivirus and indexing services can open a newly written JSON file without
    delete sharing between the close and the replace.  The denial is transient,
    but a one-shot ``os.replace`` used to abort and roll back a large apply.
    """
    delay = _ATOMIC_REPLACE_INITIAL_DELAY
    for attempt in range(_ATOMIC_REPLACE_ATTEMPTS):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if attempt + 1 == _ATOMIC_REPLACE_ATTEMPTS:
                raise
            time.sleep(delay)
            delay = min(delay * 2, _ATOMIC_REPLACE_MAX_DELAY)


def atomic_write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    )
    try:
        temporary.write_text(
            json.dumps(value, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        _replace_with_retry(temporary, path)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _journal_header(journal: dict) -> dict:
    return {name: value for name, value in journal.items() if name != "entries"}


def _write_journal_state(root: Path, journal: dict) -> None:
    atomic_write_json(root / "journal.json", _journal_header(journal))


def _load_journal_entries(root: Path, journal: dict) -> list[dict]:
    if int(journal.get("version", 1)) < 2:
        return list(journal.get("entries", []))
    entries_root = root / "entries"
    if not entries_root.is_dir():
        raise TransactionError(
            f"Transaction journal entries are missing: {entries_root}"
        )
    entries: list[dict] = []
    for index, path in enumerate(sorted(entries_root.glob("*.json"))):
        if path.name != f"{index:08d}.json":
            raise TransactionError(
                f"Transaction journal entry sequence is incomplete: {entries_root}"
            )
        try:
            entry = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError) as exc:
            raise TransactionError(
                f"Transaction journal entry is unreadable: {path}"
            ) from exc
        if not isinstance(entry, dict):
            raise TransactionError(
                f"Transaction journal entry is invalid: {path}"
            )
        entries.append(entry)
    return entries


def _new_journal(kind: str) -> tuple[Path, dict]:
    root = SHARED_RUNTIME_ROOT / "transactions" / uuid.uuid4().hex
    root.mkdir(parents=True, exist_ok=False)
    (root / "entries").mkdir()
    journal = {"version": 2, "kind": kind, "state": "active", "entries": []}
    _write_journal_state(root, journal)
    return root, journal


def _record(root: Path, journal: dict, entry: dict) -> None:
    entry_path = root / "entries" / f"{len(journal['entries']):08d}.json"
    atomic_write_json(entry_path, entry)
    journal["entries"].append(entry)


def _rollback(root: Path, journal: dict) -> None:
    failures: list[str] = []
    for entry in reversed(journal["entries"]):
        target = Path(entry["target"])
        backup = root / entry["backup"] if entry.get("backup") else None
        pending = Path(entry["pending"]) if entry.get("pending") else None
        try:
            if entry["beforeExisted"]:
                if not backup or not backup.is_file() or sha256_file(backup) != entry["beforeSha256"]:
                    raise TransactionError(f"Transaction backup is missing or corrupt: {target}")
                restore_pending = target.parent / f".{target.name}.elysian-rollback-{os.getpid()}"
                shutil.copy2(backup, restore_pending)
                os.replace(restore_pending, target)
            else:
                target.unlink(missing_ok=True)
            if pending:
                pending.unlink(missing_ok=True)
        except OSError as exc:
            failures.append(f"{target}: {exc}")
    journal["state"] = "rollback-failed" if failures else "rolled-back"
    _write_journal_state(root, journal)
    if failures:
        raise TransactionError("Automatic rollback needs recovery: " + "; ".join(failures))


def recover_incomplete_transactions(allowed_roots: list[Path]) -> list[str]:
    root_dir = SHARED_RUNTIME_ROOT / "transactions"
    if not root_dir.is_dir():
        return []
    allowed = [path.resolve() for path in allowed_roots]
    recovered: list[str] = []
    for root in sorted(path for path in root_dir.iterdir() if path.is_dir()):
        journal_path = root / "journal.json"
        if not journal_path.is_file():
            continue
        journal = json.loads(journal_path.read_text("utf-8"))
        journal["entries"] = _load_journal_entries(root, journal)
        if journal.get("state") not in {"active", "rollback-failed"}:
            shutil.rmtree(root, ignore_errors=True)
            continue
        for entry in journal.get("entries", []):
            target = Path(entry["target"]).resolve()
            if not any(target.is_relative_to(candidate) for candidate in allowed):
                raise TransactionError(f"Interrupted transaction targets a different installation: {target}")
        _rollback(root, journal)
        recovered.append(root.name)
        shutil.rmtree(root)
    return recovered


def _ordered(artifacts: list[StagedArtifact]) -> list[StagedArtifact]:
    def priority(item: StagedArtifact) -> tuple[int, str]:
        if item.logical_name.startswith("client-manifest:"):
            # The manifest authenticates the final index bytes, so publish it
            # only after every index in the transaction has been replaced.
            return 4, item.logical_name
        if item.index_file:
            return 3, item.logical_name
        if item.target_scope == "server":
            return 1, item.logical_name
        return 0, item.logical_name

    return sorted(artifacts, key=priority)


def apply_artifacts(
    artifacts: list[StagedArtifact],
    *,
    failure_injector: Callable[[int, StagedArtifact], None] | None = None,
    progress_callback: Callable[[int, int, StagedArtifact], None] | None = None,
) -> None:
    if not artifacts:
        raise ValueError("A transaction must contain at least one artifact")
    allowed_roots = list({item.target_path.parent.resolve() for item in artifacts})
    recover_incomplete_transactions(allowed_roots)
    root, journal = _new_journal("apply")
    ordered = _ordered(artifacts)
    try:
        for artifact in ordered:
            if (
                not artifact.staged_path.is_file()
                or sha256_file(artifact.staged_path) != artifact.sha256
            ):
                raise TransactionError(
                    f"Staged checksum failed: {artifact.logical_name}"
                )
        for index, artifact in enumerate(ordered):
            target = artifact.target_path.resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file() and sha256_file(target) == artifact.sha256:
                if progress_callback:
                    progress_callback(index + 1, len(ordered), artifact)
                continue
            existed = target.exists()
            backup = root / f"{index:04d}.backup"
            if existed:
                shutil.copy2(target, backup)
            pending = target.parent / f".{target.name}.elysian-pending-{os.getpid()}"
            _record(
                root,
                journal,
                {
                    "target": str(target),
                    "backup": backup.name if existed else None,
                    "beforeExisted": existed,
                    "beforeSha256": sha256_file(target) if existed else None,
                    "pending": str(pending),
                },
            )
            shutil.copy2(artifact.staged_path, pending)
            if sha256_file(pending) != artifact.sha256:
                raise TransactionError(f"Pending checksum failed: {artifact.logical_name}")
            os.replace(pending, target)
            if failure_injector:
                failure_injector(index, artifact)
            if progress_callback:
                progress_callback(index + 1, len(ordered), artifact)
        for artifact in artifacts:
            if sha256_file(artifact.target_path) != artifact.sha256:
                raise TransactionError(f"Installed checksum failed: {artifact.logical_name}")
        journal["state"] = "complete"
        _write_journal_state(root, journal)
    except Exception:
        _rollback(root, journal)
        raise
    finally:
        if journal.get("state") in {"complete", "rolled-back"}:
            shutil.rmtree(root, ignore_errors=True)


def restore_artifacts(
    files: list[tuple[Path, Path | None]],
    *,
    failure_injector: Callable[[int, Path], None] | None = None,
    progress_callback: Callable[[int, int, Path], None] | None = None,
) -> None:
    if not files:
        return
    recover_incomplete_transactions([target.parent for target, _source in files])
    root, journal = _new_journal("restore")
    try:
        for index, (target_value, source) in enumerate(files):
            target = target_value.resolve()
            if progress_callback:
                progress_callback(index + 1, len(files), target)
            target.parent.mkdir(parents=True, exist_ok=True)
            existed = target.exists()
            backup = root / f"{index:04d}.backup"
            if existed:
                shutil.copy2(target, backup)
            pending = target.parent / f".{target.name}.elysian-restore-{os.getpid()}"
            _record(
                root,
                journal,
                {
                    "target": str(target),
                    "backup": backup.name if existed else None,
                    "beforeExisted": existed,
                    "beforeSha256": sha256_file(target) if existed else None,
                    "pending": str(pending),
                },
            )
            if source is None:
                target.unlink(missing_ok=True)
            else:
                shutil.copy2(source, pending)
                if sha256_file(pending) != sha256_file(source):
                    raise TransactionError(f"Restore checksum failed: {target}")
                os.replace(pending, target)
            if failure_injector:
                failure_injector(index, target)
        for target, source in files:
            if source is None:
                if target.exists():
                    raise TransactionError(f"Target should have been removed: {target}")
            elif not target.is_file() or sha256_file(target) != sha256_file(source):
                raise TransactionError(f"Restored checksum failed: {target}")
        journal["state"] = "complete"
        _write_journal_state(root, journal)
    except Exception:
        _rollback(root, journal)
        raise
    finally:
        if journal.get("state") in {"complete", "rolled-back"}:
            shutil.rmtree(root, ignore_errors=True)
