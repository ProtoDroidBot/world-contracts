from __future__ import annotations

import json
import os
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .hashing import sha256_file
from .models import utc_now
from .ownership import installation_dir


@dataclass(slots=True)
class BundleArtifact:
    logical_name: str
    target_path: str
    scope: str
    original_sha256: str | None
    replacement_sha256: str
    created_payload: bool = False
    index_file: bool = False
    logical_original_sha256: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "logicalName": self.logical_name,
            "targetPath": self.target_path,
            "scope": self.scope,
            "originalSha256": self.original_sha256,
            "replacementSha256": self.replacement_sha256,
            "createdPayload": self.created_payload,
            "indexFile": self.index_file,
            "logicalOriginalSha256": self.logical_original_sha256,
        }


@dataclass(slots=True)
class BundleManifest:
    bundle_id: str
    application: str
    project_id: str
    target_key: str
    build: int
    build_fingerprints: dict[str, str]
    allocated_ids: dict[str, int]
    dependencies: list[str]
    artifacts: list[BundleArtifact]
    required_restarts: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": "elysian-target-bundle",
            "version": 1,
            "bundleId": self.bundle_id,
            "application": self.application,
            "projectId": self.project_id,
            "targetKey": self.target_key,
            "build": self.build,
            "buildFingerprints": self.build_fingerprints,
            "allocatedIds": self.allocated_ids,
            "dependencies": self.dependencies,
            "artifacts": [item.to_dict() for item in self.artifacts],
            "requiredRestarts": self.required_restarts,
            "createdAt": self.created_at,
        }


def create_baseline_archive(manifest: BundleManifest, targets: list[Path]) -> Path:
    folder = installation_dir(manifest.target_key)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"baseline-{manifest.bundle_id}.zip"
    fd, temporary_name = tempfile.mkstemp(prefix=".baseline-", suffix=".tmp", dir=folder)
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest.to_dict(), indent=2) + "\n")
            index: list[dict[str, Any]] = []
            for number, target in enumerate(targets):
                entry = {"target": str(target.resolve()), "existed": target.is_file()}
                if target.is_file():
                    member = f"files/{number:04d}.bin"
                    archive.write(target, member)
                    entry.update({"member": member, "sha256": sha256_file(target)})
                index.append(entry)
            archive.writestr("baseline-index.json", json.dumps(index, indent=2) + "\n")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def drifted_targets(state: dict[str, Any]) -> list[Path]:
    """Recorded targets that no longer hold the bytes this bundle installed.

    A rollback restores whole files from a baseline, so it is only correct while
    the target still holds what the apply put there. If something else has
    written to one of these files since — an EveJS upgrade, a mod, a person with
    an editor — restoring would put the older content back over the newer and
    report success. The server sources this suite patches are the dangerous
    case: a bundle applied before an emulator upgrade and rolled back after it
    would revert that upgrade's changes to `runtime.js` and `chatCommands.js`.

    A missing file counts as drift. Artifacts with no recorded replacement
    digest are skipped, which is how a record written by an older version of
    these tools stays rollback-able.
    """
    drifted: list[Path] = []
    for artifact in state.get("artifacts", []):
        expected = artifact.get("replacementSha256")
        if not expected:
            continue
        target = Path(artifact["targetPath"])
        if not target.is_file() or sha256_file(target) != expected:
            drifted.append(target)
    return drifted


def describe_drift(drifted: list[Path], limit: int = 5) -> str:
    listed = "\n".join(f"  - {path}" for path in drifted[:limit])
    if len(drifted) > limit:
        listed += f"\n  - … and {len(drifted) - limit} more"
    return listed


def extract_baseline(archive_path: Path, destination: Path) -> list[tuple[Path, Path | None]]:
    destination.mkdir(parents=True, exist_ok=True)
    result: list[tuple[Path, Path | None]] = []
    with zipfile.ZipFile(archive_path, "r") as archive:
        names = set(archive.namelist())
        index = json.loads(archive.read("baseline-index.json"))
        for number, entry in enumerate(index):
            target = Path(entry["target"])
            if not entry["existed"]:
                result.append((target, None))
                continue
            member = entry["member"]
            if member not in names or Path(member).is_absolute() or ".." in Path(member).parts:
                raise ValueError("Baseline archive contains an unsafe or missing member")
            output = destination / f"{number:04d}.bin"
            output.write_bytes(archive.read(member))
            if sha256_file(output) != entry["sha256"]:
                raise ValueError(f"Baseline checksum failed for {target}")
            result.append((target, output))
    return result
