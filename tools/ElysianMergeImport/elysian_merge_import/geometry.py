"""Adapt the EVE Online importer's verified geometry workflow to merge assets."""
from __future__ import annotations

import hashlib
import re
from collections import deque
from pathlib import Path

import yaml

from elysian_fsd.client_merge import (
    ResourceAssetImport,
    ResourceAssetTransformResult,
    _asset_file_hashes,
    _available_asset_path,
)
from elysian_fsd.resource_index import ResourceIndex, ResourceRecord
from eve_online_importer.core import dependency_graph, normalize_resource
from eve_online_importer.deployment import _native_assets
from eve_online_importer.geometry import convert_gr2


_RESOURCE_GR2 = re.compile(rb"res:/[a-z0-9_./-]+\.gr2")


def _graph(index: ResourceIndex) -> dict[str, list[str]]:
    path = index.tq_root / "resfiledependencies.yaml"
    return dependency_graph(index) if path.is_file() else {}


def _entry(asset: ResourceAssetImport, dependencies: list[str]) -> dict:
    record = asset.record
    return {
        "path": record.logical_path,
        "action": "copy",
        "sourcePath": str(asset.source_path),
        "size": record.uncompressed_size,
        "md5": record.md5,
        "record": record.render(),
        "dependencies": dependencies,
        "selected": False,
        "requiredBy": None,
    }


def _generated_asset(
    target: ResourceIndex,
    logical: str,
    source: Path,
    reserved: dict[str, str],
) -> ResourceAssetImport:
    logical = normalize_resource(logical)
    size, md5, sha256 = _asset_file_hashes(Path(source))
    name_hash = hashlib.sha256(logical.encode("utf-8")).hexdigest()[:16]
    desired = ResourceRecord(
        logical,
        f"{name_hash[:2]}/{name_hash}_{md5}",
        md5,
        size,
        size,
    )
    hashed_path, reuse_existing, _relocated = _available_asset_path(
        target, desired, sha256, reserved
    )
    record = ResourceRecord(logical, hashed_path, md5, size, size)
    return ResourceAssetImport(record, Path(source).resolve(), sha256, reuse_existing)


def _references_converted_geometry(
    row: dict,
    mappings: dict[str, str],
) -> bool:
    dependencies = set()
    for value in row.get("dependencies", []):
        try:
            dependencies.add(normalize_resource(value))
        except ValueError:
            continue
    if dependencies.intersection(mappings):
        return True
    payload = Path(row["sourcePath"]).read_bytes().lower()
    return bool(set(_RESOURCE_GR2.findall(payload)).intersection(
        value.encode("utf-8") for value in mappings
    ))


def _changed_geometry_mappings(
    entries: list[dict],
    mappings: dict[str, str],
) -> dict[str, str]:
    """Limit rewrites to CMFs that this merge will copy or replace."""

    changed_cmf = {
        normalize_resource(row["path"])
        for row in entries
        if row.get("action") in {"copy", "replace"}
        and normalize_resource(row["path"]).endswith(".cmf")
    }
    return {
        source: target
        for source, target in mappings.items()
        if target in changed_cmf
    }


def _native_subset(
    entries: list[dict],
    rewrite_mappings: dict[str, str],
) -> tuple[list[dict], set[str]]:
    by_path = {normalize_resource(row["path"]): row for row in entries}
    object_paths = {
        logical
        for logical, row in by_path.items()
        if logical.endswith((".black", ".red"))
        and row.get("action") in {"copy", "replace"}
        and _references_converted_geometry(row, rewrite_mappings)
    }
    included = set(object_paths)
    included.update(rewrite_mappings.values())
    pending = deque(object_paths)
    while pending:
        logical = pending.popleft()
        row = by_path.get(logical)
        if row is None:
            continue
        for dependency in row.get("dependencies", []):
            try:
                dependency = normalize_resource(dependency)
            except ValueError:
                continue
            if dependency.endswith((".gr2", ".cmf")):
                continue
            candidates = (dependency,)
            if dependency.endswith(".red"):
                candidates += (dependency[:-4] + ".black",)
            elif dependency.endswith(".black"):
                candidates += (dependency[:-6] + ".red",)
            child = next((value for value in candidates if value in by_path), None)
            if child is not None and child not in included:
                included.add(child)
                pending.append(child)
    return [row for logical, row in by_path.items() if logical in included], object_paths


def convert_merge_geometry(
    target: ResourceIndex,
    source: ResourceIndex,
    destination: Path,
    assets: dict[str, ResourceAssetImport],
    progress=None,
    progress_detail=None,
) -> ResourceAssetTransformResult:
    """Convert planned GR2s, rewrite imported object references, and verify natively."""

    source_graph = _graph(source)
    entries = [
        _entry(asset, source_graph.get(normalize_resource(asset.record.logical_path), []))
        for _logical, asset in sorted(assets.items())
    ]
    entry_paths = {normalize_resource(row["path"]) for row in entries}
    gr2_paths = {path for path in entry_paths if path.endswith(".gr2")}
    paired_gr2 = {
        path
        for path in gr2_paths
        if path[:-4] + ".cmf" in entry_paths
        or target.get(path[:-4] + ".cmf") is not None
    }
    gr2_count = len(gr2_paths - paired_gr2)
    if not gr2_paths:
        return ResourceAssetTransformResult(
            dict(assets),
            {
                "enabled": True,
                "status": "not-required",
                "mappings": {},
                "conversions": [],
                "skipped": [],
                "warnings": [],
            },
        )

    if progress:
        if paired_gr2 and gr2_count:
            progress(
                f"Converting {gr2_count:,} unpaired GR2 asset(s) to verified CMF; "
                f"reusing {len(paired_gr2):,} existing CMF pair(s)"
            )
        elif paired_gr2:
            progress(
                f"Reusing {len(paired_gr2):,} existing CMF pair(s); "
                "no GR2 conversion required"
            )
        else:
            progress(f"Converting {gr2_count:,} GR2 asset(s) to verified CMF")
    converted_entries, geometry_report = convert_gr2(
        entries,
        target,
        destination / "geometry-conversion",
        "keep-target",
        skip_failures=True,
        progress=progress_detail,
    )
    geometry_report = {"enabled": True, **geometry_report}
    skipped_count = len(geometry_report.get("skipped", []))
    if skipped_count and progress:
        progress(
            f"Converted {len(geometry_report.get('conversions', [])):,} GR2 asset(s); "
            f"skipped {skipped_count:,} failed asset(s)"
        )

    mappings = {
        normalize_resource(old): normalize_resource(new)
        for old, new in geometry_report.get("mappings", {}).items()
    }
    rewrite_mappings = _changed_geometry_mappings(converted_entries, mappings)
    native_entries, object_paths = _native_subset(converted_entries, rewrite_mappings)
    if native_entries:
        if progress:
            progress(
                f"Natively verifying changed geometry and rewriting "
                f"{len(object_paths):,} imported object reference(s)"
            )
        native_replacements, native_report = _native_assets(
            target.tq_root,
            native_entries,
            destination / "native-assets",
            geometry_mapping=rewrite_mappings,
            object_paths=object_paths,
            progress=progress_detail,
            # Generic bulk merges already treat GR2 conversion as best effort.
            # An older object that the target runtime cannot deserialize must
            # retain its original GR2 reference without aborting unrelated
            # conversions; the original GR2 remains in ``transformed`` below.
            skip_geometry_rewrite_failures=True,
        )
    else:
        native_replacements = []
        native_report = {
            "objects": [],
            "status": "not-required",
            "unpairedGr2": [],
        }
        if progress:
            progress("No changed geometry requires native verification")
    geometry_report["nativeAssets"] = native_report

    original = {
        normalize_resource(asset.record.logical_path): asset
        for asset in assets.values()
    }
    transformed = dict(original)
    for skipped in geometry_report.get("skipped", []):
        transformed.pop(normalize_resource(skipped["source"]), None)
    reserved = {
        asset.record.hashed_path.casefold(): asset.sha256
        for asset in transformed.values()
    }
    for row in converted_entries:
        logical = normalize_resource(row["path"])
        action = row.get("action")
        prior = original.get(logical)
        if (
            prior is not None
            and action in {"copy", "replace"}
            and Path(row["sourcePath"]).resolve() == prior.source_path.resolve()
        ):
            continue
        if action in {"copy", "replace"}:
            transformed[logical] = _generated_asset(
                target, logical, Path(row["sourcePath"]), reserved
            )
        elif action in {"reuse", "keep-target"}:
            transformed.pop(logical, None)

    for replacement in native_replacements:
        logical = normalize_resource(replacement["logicalPath"])
        transformed[logical] = _generated_asset(
            target, logical, Path(replacement["stagedPath"]), reserved
        )

    target_graph = _graph(target)
    additional: dict[Path, bytes] = {}
    if target_graph or source_graph:
        rewritten = {
            normalize_resource(row["path"])
            for row in native_report.get("geometryRewrites", [])
            if row.get("changedCount", 0)
        }
        for row in converted_entries:
            if row.get("action") not in {"copy", "replace"}:
                continue
            logical = normalize_resource(row["path"])
            dependencies = []
            for value in row.get("dependencies", []):
                text = str(value).strip().replace("\\", "/").casefold()
                try:
                    text = normalize_resource(text)
                except ValueError:
                    pass
                dependencies.append(text)
            if logical in rewritten:
                dependencies = [mappings.get(value, value) for value in dependencies]
            target_graph[logical] = dependencies
        payload = yaml.safe_dump(
            target_graph, sort_keys=True, allow_unicode=True
        ).encode("utf-8")
        additional[target.tq_root / "resfiledependencies.yaml"] = payload

    geometry_report["rewrittenObjects"] = len(
        [
            row
            for row in native_report.get("geometryRewrites", [])
            if row.get("changedCount", 0)
        ]
    )
    return ResourceAssetTransformResult(transformed, geometry_report, additional)
