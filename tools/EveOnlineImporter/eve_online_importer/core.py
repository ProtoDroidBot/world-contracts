from __future__ import annotations

import fnmatch
import os
from collections import Counter, deque
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Iterable

import yaml

from elysian_fsd.client_runtime import detect_client_runtime
from elysian_fsd.evejs import load_suite_config
from elysian_fsd.hashing import sha256_file
from elysian_fsd.paths import REPO_ROOT
from elysian_fsd.resource_index import ResourceIndex, ResourceRecord


def discover_defaults() -> tuple[Path, Path]:
    clients = REPO_ROOT.parent / "clients"
    source = clients / "eo" / "3503375" / "EVE"
    config = load_suite_config(REPO_ROOT)
    candidates = [Path(value) for value in (
        os.environ.get("EVEJS_CLIENT_PATH"), config.get("clientPath"),
    ) if value]
    candidates.extend((clients / "ef" / "3502403" / "EVE Frontier",
                       clients / "3502403" / "EVE Frontier"))
    for candidate in candidates:
        try:
            return source, ResourceIndex.load(candidate).tq_root
        except (OSError, ValueError):
            continue
    return source, candidates[-2]


def normalize_resource(value: str) -> str:
    value = str(value).strip().replace("\\", "/").casefold()
    if not value.startswith("res:/") or any(part in (".", "..") for part in value[5:].split("/")):
        raise ValueError(f"Expected a res:/ resource path: {value!r}")
    if any(c in value for c in ("\n", "\r", ",", "\0", ":")) and ":" in value[5:]:
        raise ValueError(f"Invalid resource path: {value!r}")
    if any(c in value for c in ("\n", "\r", ",", "\0")):
        raise ValueError(f"Invalid resource path: {value!r}")
    return "res:/" + value[5:].lstrip("/")


def resource_file(index: ResourceIndex, record: ResourceRecord) -> Path:
    relative = record.hashed_path.replace("\\", "/")
    if ":" in relative or relative.startswith("/") or ".." in relative.split("/"):
        raise ValueError(f"Unsafe cache path: {record.hashed_path}")
    root = (index.client_root / "ResFiles").resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ValueError(f"Cache path escapes ResFiles: {record.hashed_path}")
    return path


def blocked_reason(path: str) -> str | None:
    """Build-specific code, databases and aggregate SOF need a converter."""
    path = normalize_resource(path)
    suffix = PurePosixPath(path).suffix
    if suffix in {".ccp", ".py", ".pyc", ".pyo", ".pyd", ".dll", ".exe", ".zip"}:
        return "Client code and runtime files are outside this import workflow."
    if path.startswith(("res:/staticdata/", "res:/localization/")) or suffix in {".fsdbinary", ".static", ".pickle"}:
        return "Build-specific data must use selected item/ship conversion, not a raw resource replacement."
    if path == "res:/dx9/model/spaceobjectfactory/data.black":
        return "The aggregate SOF database must be merged by the item/ship converter."
    return None


def client_info(index: ResourceIndex) -> dict:
    values = {}
    start = index.tq_root / "start.ini"
    if start.is_file():
        for line in start.read_text("utf-8-sig", errors="replace").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key.strip().casefold()] = value.strip()
    try:
        runtime = detect_client_runtime(index.tq_root / "bin64").label
    except (OSError, ValueError, RuntimeError):
        runtime = "unknown (not needed for resource copying)"
    dependency_path = index.tq_root / "resfiledependencies.yaml"
    return {
        "clientRoot": str(index.tq_root), "sharedRoot": str(index.client_root),
        "build": values.get("build", "unknown"), "appName": values.get("appname", "unknown"),
        "region": values.get("region", ""), "runtime": runtime,
        "indexSha256": sha256_file(index.tq_root / "resfileindex.txt"),
        "dependenciesSha256": sha256_file(dependency_path) if dependency_path.is_file() else None,
        "resourceCount": len(index.records),
    }


def load_clients(source: Path, target: Path) -> tuple[ResourceIndex, ResourceIndex]:
    src, dst = ResourceIndex.load(source), ResourceIndex.load(target)
    if src.tq_root == dst.tq_root or src.client_root == dst.client_root:
        raise ValueError("Source and destination must use separate client/resource installations.")
    for index in (src, dst):
        names = [record.logical_path.casefold() for record in index.records]
        if len(names) != len(set(names)):
            raise ValueError(f"Duplicate logical resource paths in {index.tq_root}")
    return src, dst


def scan_resources(source: Path, target: Path, query: str = "") -> dict:
    src, dst = load_clients(source, target)
    rows = []
    for record in src.records:
        path = record.logical_path.casefold()
        if not path.startswith("res:/") or query.casefold() not in path:
            continue
        other = dst.get(path)
        rows.append({
            "path": record.logical_path, "size": record.uncompressed_size,
            "extension": PurePosixPath(path).suffix,
            "status": "source-only" if other is None else "identical" if other.md5 == record.md5 else "conflict",
            "present": resource_file(src, record).is_file(),
            "blockedReason": blocked_reason(path),
        })
    rows.sort(key=lambda row: row["path"].casefold())
    return {"source": client_info(src), "target": client_info(dst), "resources": rows}


@lru_cache(maxsize=6)
def _read_dependencies(filename: str, size: int, mtime: int) -> dict[str, list[str]]:
    # Same dependency graph and .red/.black alias rules as Serenity's
    # ResourceClosure. A separate graph is used for retained Frontier assets.
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    with Path(filename).open("r", encoding="utf-8-sig") as stream:
        raw = yaml.load(stream, Loader=loader)
    if not isinstance(raw, dict):
        raise ValueError(f"Dependency graph is not a mapping: {filename}")
    graph = {}
    for key, values in raw.items():
        if values is not None and not isinstance(values, list):
            raise ValueError(f"Dependency list is malformed for {key}")
        # Real CCP graphs contain a few malformed, unrelated references (for
        # example a trailing comma). Preserve them so only a selected closure
        # reports the missing dependency; never turn them into file paths.
        clean = lambda value: str(value).strip().replace("\\", "/").casefold()
        graph[clean(key)] = [clean(value) for value in values or []]
    return graph


def dependency_graph(index: ResourceIndex) -> dict[str, list[str]]:
    path = index.tq_root / "resfiledependencies.yaml"
    stat = path.stat()
    return _read_dependencies(str(path), stat.st_size, stat.st_mtime_ns)


def aliases(path: str) -> tuple[str, ...]:
    if path.endswith(".red"):
        return path, path[:-4] + ".black"
    if path.endswith(".black"):
        return path, path[:-6] + ".red"
    return (path,)


def _resolve(index: ResourceIndex, path: str) -> ResourceRecord | None:
    return next((index.get(name) for name in aliases(path) if index.get(name) is not None), None)


def _dependencies(graph: dict, path: str) -> list[str]:
    return next((graph[name] for name in aliases(path) if name in graph), [])


def expand_resources(index: ResourceIndex, values: Iterable[str]) -> list[str]:
    result = set()
    physical = None
    for value in values:
        if not str(value).casefold().startswith("res:"):
            # A file selected from ResFiles is mapped back to its logical name.
            selected = Path(value).resolve()
            if physical is None:
                physical = {}
                for record in index.records:
                    physical.setdefault(resource_file(index, record), []).append(record.logical_path)
            if selected not in physical:
                raise ValueError(f"File is not indexed by this source client: {selected}")
            result.update(physical[selected])
            continue
        pattern = normalize_resource(value)
        if any(char in pattern for char in "*?["):
            matches = [name for name in index.by_logical if fnmatch.fnmatchcase(name, pattern)]
            if not matches:
                raise ValueError(f"Resource pattern matched no source files: {value}")
            result.update(matches)
        else:
            result.add(pattern)
    return sorted(result)


def plan_import(source: Path, target: Path, resources: list[str], conflict_policy: str = "keep-target",
                type_ids: list[int] | None = None, type_id_map: dict[int, int] | None = None) -> dict:
    if conflict_policy not in {"keep-target", "replace", "error"}:
        raise ValueError("Conflict policy must be keep-target, replace, or error.")
    src, dst = load_clients(source, target)
    from .data import normalize_type_id_map
    normalized_map = normalize_type_id_map(type_id_map)
    roots = expand_resources(src, resources)
    source_graph = dependency_graph(src)
    target_graph = dependency_graph(dst) if (dst.tq_root / "resfiledependencies.yaml").is_file() else {}
    entries, blockers, warnings = [], [], []
    seen = set()
    queue = deque((root, None) for root in roots)
    while queue:
        requested, parent = queue.popleft()
        source_record, target_record = _resolve(src, requested), _resolve(dst, requested)
        record = source_record or target_record
        if record is None:
            blockers.append(f"Missing dependency: {requested}" + (f" (from {parent})" if parent else ""))
            continue
        path = record.logical_path.casefold()
        if path in seen:
            continue
        seen.add(path)
        conflict = source_record is not None and target_record is not None and source_record.md5 != target_record.md5
        if source_record is None:
            action = "reuse"
        elif target_record is None:
            action = "copy"
        elif not conflict:
            action = "reuse"
        else:
            action = {"keep-target": "keep-target", "replace": "replace", "error": "blocked"}[conflict_policy]
        if action == "replace" and source_record.logical_path.casefold() != target_record.logical_path.casefold():
            blockers.append(f"{path}: replacing an authored/compiled alias requires format conversion; retain the Frontier resource instead.")
            action = "blocked"
        effective_index = src if action in {"copy", "replace"} else dst
        effective = source_record if action in {"copy", "replace"} else target_record
        reason = blocked_reason(path) if action in {"copy", "replace"} or requested in roots else None
        if reason:
            action = "blocked"
            blockers.append(f"{path}: {reason}")
        elif action == "blocked":
            blockers.append(f"Conflicting resource: {path}")
        if action == "keep-target":
            warnings.append(f"Retaining Frontier's version of {path}")
        physical = resource_file(effective_index, effective)
        if not physical.is_file():
            blockers.append(f"Missing cached file: {path} ({physical})")
        dependencies = _dependencies(source_graph if effective_index is src else target_graph, effective.logical_path.casefold())
        entries.append({"path": effective.logical_path, "action": action, "size": effective.uncompressed_size,
                        "sourcePath": str(physical), "md5": effective.md5,
                        "record": effective.render(), "dependencies": dependencies,
                        "selected": requested in roots, "requiredBy": parent})
        if action != "blocked":
            queue.extend((value, path) for value in dependencies)
    entries.sort(key=lambda row: row["path"].casefold())
    if any(PurePosixPath(row["path"]).suffix in {".black", ".gr2", ".red"} and row["action"] in {"copy", "replace"} for row in entries):
        warnings.append("Resource integrity and declared dependencies do not prove rendering compatibility; native object validation is recorded separately when staging.")
    if not roots and not type_ids:
        blockers.append("Select at least one resource or item/ship type ID.")
    if type_ids:
        warnings.append("Selected item/ship records receive native conversion and dependency checks during staging.")
    unknown_mappings = sorted(set(normalized_map) - set(type_ids or []))
    if unknown_mappings:
        blockers.append(f"Stored ID mappings name unselected source type IDs: {unknown_mappings}")
    if normalized_map:
        warnings.append("Mapped type IDs and every imported FSD/server reference are rewritten and native-verified during staging.")
    return {"version": 1, "source": client_info(src), "target": client_info(dst), "roots": roots,
            "conflictPolicy": conflict_policy,
            "typeIdMap": {str(key): value for key, value in sorted(normalized_map.items())},
            "entries": entries, "blockers": sorted(set(blockers)),
            "warnings": sorted(set(warnings)), "summary": {**dict(Counter(row["action"] for row in entries)),
            "resources": len(entries), "copyBytes": sum(row["size"] for row in entries if row["action"] in {"copy", "replace"})}}
