"""Reuse Serenity Importer's verified localization compiler in generic merges."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Mapping

from elysian_fsd.client_merge import (
    ResourceAssetImport,
    ResourceAssetTransformResult,
    _available_asset_path,
)
from elysian_fsd.hashing import md5_bytes, sha256_bytes
from elysian_fsd.resource_index import ResourceIndex, ResourceRecord
from serenity_importer.auxiliary import (
    analyze_localization_merge,
    merge_localization_messages,
)

from .geometry import convert_merge_geometry


@dataclass(frozen=True, slots=True)
class LocalizationMergeAnalysis:
    status: str
    source_message_ids: int = 0
    added_entries: int = 0
    languages: int = 0
    reason: str = ""

    @property
    def can_merge(self) -> bool:
        return self.added_entries > 0


@dataclass(frozen=True, slots=True)
class PreparedLocalizationMerge:
    """Authoritative Stage-2 localization payloads and ID mapping."""

    resources: dict[str, bytes]
    languages: dict
    message_id_map: dict[int, int]
    error: str = ""

    @property
    def can_merge(self) -> bool:
        return bool(self.resources)


def _summary(languages: dict) -> tuple[int, int]:
    requested = max(
        (
            int(report.get("added", 0))
            + int(report.get("preservedExisting", 0))
            for report in languages.values()
        ),
        default=0,
    )
    added = sum(int(report.get("added", 0)) for report in languages.values())
    return requested, added


def analyze_client_localization(
    target: ResourceIndex,
    source: ResourceIndex,
    message_id_map: Mapping[int, int] | None = None,
) -> LocalizationMergeAnalysis:
    """Count verified donor localization additions without serializing pickles."""

    try:
        report = analyze_localization_merge(
            source, target, message_id_map=message_id_map
        )
    except FileNotFoundError as exc:
        return LocalizationMergeAnalysis("unavailable", reason=str(exc))
    languages = report.get("languages") or {}
    requested, added = _summary(languages)
    if not languages:
        return LocalizationMergeAnalysis(
            "unavailable",
            source_message_ids=requested,
            reason="The target client has no mergeable localization languages",
        )
    return LocalizationMergeAnalysis(
        "mergeable" if added else "not-required",
        source_message_ids=requested,
        added_entries=added,
        languages=len(languages),
    )


def prepare_localization_merge(
    target: ResourceIndex,
    source: ResourceIndex,
    message_id_map: Mapping[int, int] | None = None,
) -> PreparedLocalizationMerge:
    """Compile localization first so later FSD rewrites share one ID plan."""

    requested = dict(message_id_map or {})
    try:
        resources, languages = merge_localization_messages(
            source, target, message_id_map=requested
        )
    except FileNotFoundError as exc:
        return PreparedLocalizationMerge({}, {}, requested, str(exc))
    return PreparedLocalizationMerge(resources, languages, requested)


def _compiled_record(
    target: ResourceIndex,
    logical_path: str,
    payload: bytes,
) -> ResourceRecord:
    """Use Serenity Importer's content-addressed replacement convention."""

    original = target.require(logical_path)
    normalized = original.hashed_path.replace("\\", "/")
    relative = PurePosixPath(normalized)
    filename = relative.name
    prefix = filename.split("_", 1)[0]
    directory = relative.parent.as_posix()
    digest = md5_bytes(payload)
    hashed_path = f"{directory}/{prefix}_{digest}" if directory != "." else (
        f"{prefix}_{digest}"
    )
    return ResourceRecord(
        original.logical_path,
        hashed_path,
        digest,
        len(payload),
        len(payload),
    )


def merge_localization_resources(
    target: ResourceIndex,
    source: ResourceIndex,
    destination: Path,
    assets: dict[str, ResourceAssetImport],
    progress=None,
    progress_detail=None,
    localization_id_map: Mapping[int, int] | None = None,
    prepared_localization: PreparedLocalizationMerge | None = None,
) -> ResourceAssetTransformResult:
    """Compile all donor-only message IDs into the target language pickles."""

    if prepared_localization is not None:
        requested_map = {
            int(source_id): int(stored_id)
            for source_id, stored_id in (localization_id_map or {}).items()
        }
        if requested_map != prepared_localization.message_id_map:
            raise ValueError(
                "Prepared localization mapping differs from the FSD migration plan"
            )
        resources = dict(prepared_localization.resources)
        languages = dict(prepared_localization.languages)
        unavailable_reason = prepared_localization.error
    else:
        unavailable_reason = ""
        try:
            resources, languages = merge_localization_messages(
                source, target, message_id_map=localization_id_map
            )
        except FileNotFoundError as exc:
            resources, languages = {}, {}
            unavailable_reason = str(exc)
    if unavailable_reason:
        return ResourceAssetTransformResult(
            dict(assets),
            {
                "enabled": False,
                "status": "disabled",
                "mappings": {},
                "conversions": [],
                "skipped": [],
                "warnings": [],
            },
            localization_merge={
                "enabled": True,
                "status": "unavailable",
                "reason": unavailable_reason,
                "languages": {},
                "addedEntries": 0,
            },
        )

    requested, added = _summary(languages)
    changed = {
        str(report["logicalPath"]).casefold()
        for report in languages.values()
        if int(report.get("added", 0)) > 0
    }
    report = {
        "enabled": True,
        "status": "merged" if changed else "not-required",
        "sourceMessageIDs": requested,
        "addedEntries": added,
        "migratedEntries": max(
            (int(item.get("migrated", 0)) for item in languages.values()),
            default=0,
        ),
        "changedLanguages": len(changed),
        "languages": languages,
    }
    if not changed:
        return ResourceAssetTransformResult(
            dict(assets),
            {
                "enabled": False,
                "status": "disabled",
                "mappings": {},
                "conversions": [],
                "skipped": [],
                "warnings": [],
            },
            localization_merge=report,
        )

    if progress:
        progress(
            f"Merging {added:,} donor localization entr"
            f"{'y' if added == 1 else 'ies'} across {len(changed):,} language(s)"
        )
    if progress_detail:
        progress_detail("Merging localization", 0, len(changed))

    transformed = dict(assets)
    reserved = {
        asset.record.hashed_path.casefold(): asset.sha256
        for asset in transformed.values()
    }
    localization_root = Path(destination) / "localization-merge"
    localization_root.mkdir(parents=True, exist_ok=True)
    position = 0
    for logical_path, payload in sorted(resources.items()):
        logical = logical_path.casefold()
        if logical not in changed:
            continue
        position += 1
        staged = localization_root / PurePosixPath(logical_path).name
        staged.write_bytes(payload)
        desired = _compiled_record(target, logical_path, payload)
        sha256 = sha256_bytes(payload)
        hashed_path, reuse_existing, _relocated = _available_asset_path(
            target,
            desired,
            sha256,
            reserved,
        )
        record = ResourceRecord(
            desired.logical_path,
            hashed_path,
            desired.md5,
            desired.uncompressed_size,
            desired.compressed_size,
        )
        transformed[record.logical_path] = ResourceAssetImport(
            record,
            staged.resolve(),
            sha256,
            reuse_existing,
        )
        if progress_detail:
            progress_detail("Merging localization", position, len(changed))

    return ResourceAssetTransformResult(
        transformed,
        {
            "enabled": False,
            "status": "disabled",
            "mappings": {},
            "conversions": [],
            "skipped": [],
            "warnings": [],
        },
        localization_merge=report,
    )


def transform_merge_resources(
    target: ResourceIndex,
    source: ResourceIndex,
    destination: Path,
    assets: dict[str, ResourceAssetImport],
    progress=None,
    progress_detail=None,
    localization_id_map: Mapping[int, int] | None = None,
    prepared_localization: PreparedLocalizationMerge | None = None,
) -> ResourceAssetTransformResult:
    """Run geometry conversion and localization compilation as one transform."""

    geometry = convert_merge_geometry(
        target,
        source,
        destination,
        assets,
        progress,
        progress_detail,
    )
    localization = merge_localization_resources(
        target,
        source,
        destination,
        geometry.assets,
        progress,
        progress_detail,
        localization_id_map,
        prepared_localization,
    )
    return ResourceAssetTransformResult(
        localization.assets,
        geometry.report,
        geometry.index_files,
        localization.localization_merge,
    )
