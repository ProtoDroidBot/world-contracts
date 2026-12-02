"""Build a private logical resource tree for native object inspection."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path, PureWindowsPath

from elysian_fsd.resource_index import ResourceRecord

from .core import normalize_resource


def _logical_path(value: str) -> str:
    logical = normalize_resource(value)
    parts = logical[5:].split("/")
    if any(not part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
           or any(character in part for character in '<>"|?*') for part in parts):
        raise ValueError(f"Unsafe overlay resource path: {value!r}")
    return logical


def build_resource_overlay(
    entries: list[dict],
    destination: Path,
    *,
    aliases: bool = False,
    progress=None,
    progress_phase: str = "Preparing native resource overlay",
) -> Path:
    """Copy verified planned bytes, including retained target dependencies.

    The caller supplies a new directory within its bundle. No client indexes,
    shared caches, or source payloads are changed. Optional .red aliases are
    private byte copies and never replace an explicitly planned .red file.
    """
    root = Path(destination).resolve()
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ValueError(f"Resource overlay destination must be empty: {root}")
    resources = {}
    for row in entries:
        if row.get("action") not in {"copy", "replace", "keep-target", "reuse"}:
            raise ValueError(f"Cannot inspect a blocked or unknown resource action: {row.get('action')}")
        logical = _logical_path(row["path"])
        record = ResourceRecord.parse(row["record"])
        if _logical_path(record.logical_path) != logical:
            raise ValueError(f"Resource overlay index path differs from the plan: {logical}")
        size = row["size"]
        if isinstance(size, bool) or not isinstance(size, int) or size < 0 or size != record.uncompressed_size:
            raise ValueError(f"Resource overlay index size differs from the plan: {logical}")
        md5 = row["md5"]
        if not isinstance(md5, str) or not re.fullmatch("[0-9a-fA-F]{32}", md5) or md5.casefold() != record.md5:
            raise ValueError(f"Resource overlay index MD5 differs from the plan: {logical}")
        if logical in resources:
            raise ValueError(f"Duplicate resource overlay path: {logical}")
        source = Path(row["sourcePath"]).resolve()
        if source == root or source.is_relative_to(root):
            raise ValueError(f"Resource overlay cannot contain its source: {source}")
        candidate = root / logical[5:]
        if not candidate.resolve().is_relative_to(root):
            raise ValueError(f"Resource overlay path escapes its destination: {logical}")
        resources[logical] = (source, size, md5.casefold(), candidate)
    root.mkdir(parents=True, exist_ok=True)
    total = len(resources)
    if progress:
        progress(progress_phase, 0, total)
    for position, (logical, (source, size, expected, candidate)) in enumerate(
        resources.items(), 1
    ):
        payload = source.read_bytes()
        if len(payload) != size:
            raise ValueError(f"Size mismatch for overlay resource {logical}")
        if hashlib.md5(payload).hexdigest() != expected:
            raise ValueError(f"MD5 mismatch for overlay resource {logical}")
        candidate.parent.mkdir(parents=True, exist_ok=True)
        with candidate.open("xb") as handle:
            handle.write(payload)
        if aliases and logical.endswith(".black") and logical[:-6] + ".red" not in resources:
            with candidate.with_suffix(".red").open("xb") as handle:
                handle.write(payload)
        if progress:
            progress(progress_phase, position, total)
    return root
