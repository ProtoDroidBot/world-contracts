from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .models import BuildProfile, NativeVerificationReport, VerificationState
from .paths import RUNTIME_ROOT


def verification_path(build: int) -> Path:
    return RUNTIME_ROOT / "verification" / f"build-{build}-native.json"


def load_cached_verification(profile: BuildProfile) -> None:
    path = verification_path(profile.build)
    if not path.is_file():
        return
    try:
        document = json.loads(path.read_text("utf-8"))
        if int(document.get("build", 0)) != profile.build:
            return
        for name, value in document.get("tables", {}).items():
            try:
                table = profile.table(name)
            except KeyError:
                continue
            if value.get("resourceMd5") != table.resource_md5:
                continue
            state = VerificationState(value.get("state", "unchecked"))
            # Writable states are never accepted from this read-only milestone
            # cache. Compiler proof has its own signed/profiled registry.
            if state in {VerificationState.NOOP_VERIFIED, VerificationState.MUTATION_VERIFIED}:
                state = VerificationState.NATIVE_READABLE
            table.verification_state = state
            table.row_count = value.get("row_count", value.get("rowCount"))
            table.root_type = value.get("root_type", value.get("rootType"))
            table.diagnostic = value.get("error") or ""
    except (OSError, ValueError, TypeError):
        return


def save_verification_report(profile: BuildProfile, report: NativeVerificationReport) -> None:
    path = verification_path(profile.build)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        document: dict[str, Any] = json.loads(path.read_text("utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        document = {}
    document.update(
        {
            "format": "elysian-native-verification-cache",
            "version": 1,
            "build": profile.build,
            "profileId": profile.profile_id,
        }
    )
    tables = document.setdefault("tables", {})
    table = profile.table(report.table_name)
    tables[table.name] = {
        **report.to_dict(),
        "resourceMd5": table.resource_md5,
    }
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", "utf-8")
    os.replace(temporary, path)
