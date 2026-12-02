from __future__ import annotations

import json
from pathlib import Path

from .evejs import local_export_root
from .paths import REPO_ROOT, default_client_sde_exports


def discover_export_root(build: int, exports_root: Path | None = None) -> Path | None:
    if exports_root is None:
        local = local_export_root(REPO_ROOT, build)
        if local.is_dir():
            return local
    root = exports_root or default_client_sde_exports()
    if not root.is_dir():
        return None
    candidates = sorted(
        root.glob(f"*/eve-online-client-static-data-{build}-jsonl"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if candidates:
        return candidates[0]
    direct = root / f"eve-online-client-static-data-{build}-jsonl"
    return direct if direct.is_dir() else None


def table_export_path(export_root: Path, table_name: str) -> Path | None:
    normalized = table_name.casefold()
    for path in export_root.glob("*.jsonl"):
        if path.stem.casefold() == normalized:
            return path
    return None


def load_export_metadata(export_root: Path) -> dict:
    metadata = export_root / "_sde.jsonl"
    if not metadata.is_file():
        return {}
    try:
        return json.loads(metadata.read_text("utf-8").splitlines()[0])
    except (OSError, ValueError, IndexError):
        return {}
