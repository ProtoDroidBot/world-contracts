from __future__ import annotations

import json
import os
from pathlib import Path

from .models import BuildProfile, FsdSchema
from .paths import PROFILES_ROOT


def schema_path(profile: BuildProfile, table_name: str) -> Path:
    return PROFILES_ROOT / f"build-{profile.build}" / "schemas" / f"{table_name.casefold()}.json"


def load_schema(profile: BuildProfile, table_name: str) -> FsdSchema | None:
    table = profile.table(table_name)
    path = schema_path(profile, table.name)
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text("utf-8"))
        if (
            value.get("format") != "elysian-fsd-schema"
            or int(value.get("build", 0)) != profile.build
            or str(value.get("table", "")).casefold() != table.name.casefold()
            or value.get("logicalPath") != table.logical_path
            or value.get("loaderModule") != table.loader_module
            or value.get("schemaFingerprint") != table.schema_fingerprint
        ):
            return None
        return FsdSchema.from_dict(value["schema"])
    except (OSError, TypeError, ValueError, KeyError):
        return None


def save_schema(profile: BuildProfile, table_name: str, schema: FsdSchema) -> Path:
    table = profile.table(table_name)
    path = schema_path(profile, table.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    value = {
        "format": "elysian-fsd-schema",
        "version": 1,
        "build": profile.build,
        "table": table.name,
        "logicalPath": table.logical_path,
        "schemaFingerprint": table.schema_fingerprint,
        "loaderModule": table.loader_module,
        "schema": schema.to_dict(),
    }
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", "utf-8")
    os.replace(temporary, path)
    return path


def save_profile_manifest(profile: BuildProfile) -> Path:
    path = PROFILES_ROOT / f"build-{profile.build}" / "profile.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    value = {
        "format": "elysian-fsd-build-profile",
        "version": 1,
        "profileId": profile.profile_id,
        "build": profile.build,
        "clientVersion": profile.version,
        "codename": profile.codename,
        "appName": profile.app_name,
        "branch": profile.branch,
        "expectedTableCount": len(profile.tables),
        "tables": {
            table.name: {
                "logicalPath": table.logical_path,
                "loaderModule": table.loader_module,
                "schemaFingerprint": table.schema_fingerprint,
                "resourceMd5": table.resource_md5,
            }
            for table in sorted(profile.tables.values(), key=lambda item: item.name.casefold())
        },
    }
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", "utf-8")
    os.replace(temporary, path)
    return path
