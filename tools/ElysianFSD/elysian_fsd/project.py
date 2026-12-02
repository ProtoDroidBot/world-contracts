from __future__ import annotations

import json
import os
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import FsdChangeSet, utc_now


PROJECT_FORMAT = "elysian-fsd-project"
PROJECT_VERSION = 1


@dataclass(slots=True)
class FsdProject:
    project_id: str
    name: str
    build: int
    profile_id: str
    change_sets: dict[str, FsdChangeSet] = field(default_factory=dict)
    notes: str = ""
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def to_manifest(self) -> dict[str, Any]:
        return {
            "format": PROJECT_FORMAT,
            "version": PROJECT_VERSION,
            "projectId": self.project_id,
            "name": self.name,
            "build": self.build,
            "profileId": self.profile_id,
            "notes": self.notes,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
            "tables": sorted(self.change_sets),
        }


def save_project(project: FsdProject, path: Path) -> None:
    if path.suffix.casefold() != ".elysianfsdproj":
        path = path.with_suffix(".elysianfsdproj")
    path.parent.mkdir(parents=True, exist_ok=True)
    project.updated_at = utc_now()
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "manifest.json",
                json.dumps(project.to_manifest(), indent=2, ensure_ascii=False) + "\n",
            )
            for table_name, change_set in sorted(project.change_sets.items()):
                archive.writestr(
                    f"changes/{table_name}.json",
                    json.dumps(change_set.to_dict(), indent=2, ensure_ascii=False) + "\n",
                )
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def load_project(path: Path) -> FsdProject:
    with zipfile.ZipFile(path, "r") as archive:
        names = set(archive.namelist())
        if "manifest.json" not in names:
            raise ValueError("FSD project has no manifest")
        manifest = json.loads(archive.read("manifest.json"))
        if manifest.get("format") != PROJECT_FORMAT or int(manifest.get("version", 0)) != PROJECT_VERSION:
            raise ValueError("Unsupported FSD project format")
        changes: dict[str, FsdChangeSet] = {}
        for table_name in manifest.get("tables", []):
            member = f"changes/{table_name}.json"
            if member not in names:
                raise ValueError(f"Missing project change set: {table_name}")
            changes[table_name] = FsdChangeSet.from_dict(json.loads(archive.read(member)))
        return FsdProject(
            project_id=str(manifest["projectId"]),
            name=str(manifest["name"]),
            build=int(manifest["build"]),
            profile_id=str(manifest["profileId"]),
            change_sets=changes,
            notes=str(manifest.get("notes", "")),
            created_at=str(manifest.get("createdAt", utc_now())),
            updated_at=str(manifest.get("updatedAt", utc_now())),
        )

