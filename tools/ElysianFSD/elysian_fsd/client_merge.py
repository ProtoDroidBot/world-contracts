from __future__ import annotations

import copy
import hashlib
import math
import os
import re
import shutil
import struct
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from itertools import combinations
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Mapping

from .binary import CfsdHeader, CfsdRootIndex
from .bundle import BundleArtifact, BundleManifest
from .compiler import FsdCompiler
from .cross_build import (
    CrossBuildMigrationError,
    _nested_integer_values,
    _nested_mapping_keys,
    _nested_string_values,
    _nested_vector_lengths,
    transplant_integer_records,
)
from .cfsd_shadow import finalize_cfsd_payload, transplant_integer_records_bulk
from .client_manifest import ClientManifestError, update_manifest_file_digest
from .deployment import (
    APPLICATION_NAME,
    PreparedFsdBundle,
    _content_path,
)
from .documents import DocumentLoader
from .general_compiler import GeneralCfsdDocumentEncoder, GeneralCompilerError
from .hashing import md5_bytes, sha256_bytes, sha256_file, stable_value_hash
from .jsonlines import load_jsonl_table
from .models import (
    BuildProfile,
    ChangeOperation,
    CompatibilityState,
    FsdChange,
    FsdChangeSet,
    FsdDocument,
)
from .native_export import NativeExportError, export_client_tables
from .native_loader import NativeLoaderHost
from .ownership import target_key
from .paths import REPO_ROOT
from .resource_index import ResourceIndex, ResourceRecord
from .root_profile import infer_root_layout
from .schema import infer_table_schema, validate_value
from .semantic_conversion import (
    SemanticConversionError,
    plan_integer_record_conversions,
)
from .transaction import StagedArtifact, atomic_write_json


MERGE_REPORT_FORMAT = "elysian-client-fsd-merge-v1"
SEMANTIC_CONVERSION_MUTATION_LIMIT = 512
LARGE_FIXED_LAYOUT_PROBE_BYTES = 32 * 1024 * 1024
LARGE_FIXED_LAYOUT_HEURISTIC_LIMIT = 4
FIXED_LAYOUT_PROBE_WORKERS = 4


class ClientMergeError(RuntimeError):
    pass


# A few FSD roots use a type ID as their own key even though the table name is
# not simply ``types``.  Keeping this small and explicit is safer than treating
# every equal integer key in an unrelated table as the same identifier.
ALIGNED_FSD_ID_ROOTS: dict[str, frozenset[str]] = {
    "types": frozenset(
        {"requiredskillsfortypes", "spacecomponentsbytype", "typedogma"}
    ),
}

FSD_REFERENCE_FIELDS: dict[str, dict[str, str]] = {
    "types": {
        "factionid": "factions",
        "graphicid": "graphicids",
        "groupid": "groups",
        "iconid": "iconids",
        "marketgroupid": "marketgroups",
        "metagroupid": "metagroups",
        "raceid": "races",
        "variationparenttypeid": "types",
        "wrecktypeid": "types",
    },
    "groups": {"categoryid": "categories"},
    "marketgroups": {
        "iconid": "iconids",
        "parentgroupid": "marketgroups",
    },
    "graphicids": {
        "explosionbucketid": "explosionbucketids",
        "graphiclocationid": "graphiclocations",
        "sofmaterialsetid": "graphicmaterialsets",
    },
    "dogmaattributes": {
        "categoryid": "dogmaattributecategories",
        "iconid": "iconids",
        "unitid": "dogmaunits",
    },
}


def normalize_fsd_id_migrations(
    value: Mapping[str, Mapping[int, int]] | None,
) -> dict[str, dict[int, int]]:
    """Validate table-scoped source ID -> stored ID migrations.

    Table names are case-insensitive.  Destination IDs must be unique within
    their FSD namespace; their absence from the donor and target is checked
    after both clients have been exported through their native loaders.
    """

    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ClientMergeError("FSD ID migrations must be grouped by table")
    result: dict[str, dict[int, int]] = {}
    for raw_table, raw_mapping in value.items():
        table_name = str(raw_table).strip()
        if not table_name:
            raise ClientMergeError("FSD ID migrations require a table name")
        folded = table_name.casefold()
        if folded in result:
            raise ClientMergeError(
                f"FSD ID migration table {table_name!r} is repeated"
            )
        if not isinstance(raw_mapping, Mapping):
            raise ClientMergeError(
                f"FSD ID migrations for {table_name} must be a source-to-stored mapping"
            )
        normalized: dict[int, int] = {}
        for raw_source, raw_stored in raw_mapping.items():
            if (
                not _is_migratable_fsd_id(raw_source)
                or not _is_migratable_fsd_id(raw_stored)
            ):
                raise ClientMergeError(
                    "FSD ID migrations require positive 32-bit integer IDs"
                )
            if raw_source == raw_stored:
                raise ClientMergeError(
                    f"Stored ID for {table_name}[{raw_source}] must differ from its source ID"
                )
            normalized[raw_source] = raw_stored
        repeated = sorted(
            stored
            for stored in set(normalized.values())
            if tuple(normalized.values()).count(stored) > 1
        )
        if repeated:
            raise ClientMergeError(
                f"Stored IDs for {table_name} must be unique; repeated IDs: {repeated}"
            )
        if normalized:
            result[folded] = normalized
    return result


def _is_migratable_fsd_id(value: object) -> bool:
    """Return whether ``value`` can participate in an FSD ID migration."""

    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 0 < value <= 0xFFFFFFFF
    )


def _identifier_aliases(table_name: str) -> frozenset[str]:
    """Return conservative field-name stems that can refer to one FSD root."""

    words = re.findall(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z]+|\d+", table_name)
    if not words:
        words = [table_name]
    lowered = [re.sub(r"[^a-z0-9]", "", word.casefold()) for word in words]
    compact = "".join(lowered)

    def singular(value: str) -> str:
        if value.endswith("ids") and len(value) > 3:
            return value[:-3]
        if value.endswith("ies") and len(value) > 3:
            return value[:-3] + "y"
        if value.endswith("ses") and len(value) > 3:
            return value[:-2]
        if value.endswith("s") and len(value) > 1:
            return value[:-1]
        return value

    aliases = {singular(compact)}
    if len(lowered) > 1:
        # Prefixes such as dogma/graphic commonly qualify the table but are
        # omitted by fields (dogmaAttributes -> attributeID).
        for start in range(1, len(lowered)):
            suffix = singular("".join(lowered[start:]))
            if len(suffix) >= 4:
                aliases.add(suffix)
    for prefix in ("dogma", "eve", "inv"):
        base = singular(compact)
        if base.startswith(prefix) and len(base) - len(prefix) >= 4:
            aliases.add(base[len(prefix):])
    # Older profiles expose these file stems without camel-case boundaries.
    known = {
        "dogmaattributes": "attribute",
        "dogmaeffects": "effect",
        "dogmaunits": "unit",
        "explosionbucketids": "explosionbucket",
        "graphicids": "graphic",
        "graphicmaterialsets": "materialset",
        "iconids": "icon",
    }
    if compact in known:
        aliases.add(known[compact])
    return frozenset(alias for alias in aliases if alias)


def _field_migration(
    field: str,
    migrations: Mapping[str, Mapping[int, int]],
    reference_fields: Mapping[str, str] | None = None,
) -> Mapping[int, int] | None:
    normalized = re.sub(r"[^a-z0-9]", "", str(field).casefold())
    forced_table = (reference_fields or {}).get(normalized)
    if forced_table is not None:
        return migrations.get(forced_table.casefold())
    if normalized.endswith("ids"):
        stem = normalized[:-3]
    elif normalized.endswith("id"):
        stem = normalized[:-2]
    else:
        return None
    localization = migrations.get("localization")
    if localization is not None and any(
        stem.endswith(suffix)
        for suffix in (
            "description",
            "displayname",
            "label",
            "message",
            "name",
            "text",
            "title",
            "tooltip",
        )
    ):
        return localization
    matches = [
        (max(map(len, _identifier_aliases(table))), mapping)
        for table, mapping in migrations.items()
        if table != "localization"
        if any(stem.endswith(alias) for alias in _identifier_aliases(table))
    ]
    if not matches:
        return None
    longest = max(length for length, _mapping in matches)
    choices = [mapping for length, mapping in matches if length == longest]
    # Refuse an ambiguous namespace instead of guessing which ID family owns
    # a numeric field.
    return choices[0] if len(choices) == 1 else None


def _remap_fsd_references(
    value: Any,
    migrations: Mapping[str, Mapping[int, int]],
    field: str = "",
    reference_fields: Mapping[str, str] | None = None,
) -> Any:
    """Rewrite only explicitly ID-named donor fields, vectors, and map keys."""

    mapping = _field_migration(field, migrations, reference_fields)
    folded = re.sub(r"[^a-z0-9]", "", str(field).casefold())
    if mapping is not None and folded.endswith("id"):
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return mapping.get(value, value)
        if isinstance(value, float) and math.isfinite(value) and value.is_integer():
            return float(mapping.get(int(value), int(value)))
    if isinstance(value, dict):
        result = {}
        keys_are_ids = mapping is not None and folded.endswith("ids")
        for key, child in value.items():
            new_key = key
            if keys_are_ids and not isinstance(key, bool):
                numeric = key
                if isinstance(key, str) and key.isascii() and key.isdecimal():
                    numeric = int(key)
                if isinstance(numeric, int):
                    stored = mapping.get(numeric, numeric)
                    new_key = str(stored) if isinstance(key, str) else stored
            if new_key in result:
                raise ClientMergeError(
                    f"FSD ID migration creates a duplicate reference in {field}"
                )
            result[new_key] = _remap_fsd_references(
                child, migrations, str(key), reference_fields
            )
        return result
    if isinstance(value, list):
        if mapping is not None and folded.endswith("ids"):
            return [
                mapping.get(child, child)
                if isinstance(child, int) and not isinstance(child, bool)
                else child
                for child in value
            ]
        return [
            _remap_fsd_references(child, migrations, field, reference_fields)
            for child in value
        ]
    if isinstance(value, tuple):
        return tuple(
            _remap_fsd_references(
                list(value), migrations, field, reference_fields
            )
        )
    return value


def _remap_table_record(
    table_name: str,
    value: Any,
    migrations: Mapping[str, Mapping[int, int]],
) -> Any:
    # requiredSkillsForTypes stores skill type IDs as mapping keys without an
    # enclosing ``...TypeIDs`` field name.  Supply that semantic container
    # name explicitly; all other tables use their decoded field names.
    if table_name.casefold() == "requiredskillsfortypes" and "types" in migrations:
        return _remap_fsd_references(
            value, {"types": migrations["types"]}, "requiredSkillTypeIDs"
        )
    return _remap_fsd_references(
        value,
        migrations,
        reference_fields=FSD_REFERENCE_FIELDS.get(table_name.casefold()),
    )


@dataclass(slots=True)
class TableMergeReport:
    name: str
    logical_path: str
    schema_fingerprint: str
    state: str
    reason: str = ""
    root_rows: int | None = None
    source_rows: int | None = None
    source_only_rows: int = 0
    inserted_rows: int = 0
    migrated_rows: int = 0
    rewritten_references: int = 0
    conflicting_rows: int = 0
    rejected_rows: int = 0
    verification_samples: int = 0
    matching_id_compared_rows: int = 0
    matching_id_equal_rows: int = 0
    matching_id_different_rows: int = 0


@dataclass(slots=True)
class ResourceAssetMergeReport:
    """Root-wins accounting for non-FSD entries in the resource cache."""

    source_assets: int = 0
    importable_assets: int = 0
    imported_assets: int = 0
    convertible_geometry_assets: int = 0
    existing_assets: int = 0
    identical_assets: int = 0
    conflicting_assets: int = 0
    matching_filename_assets: int = 0
    duplicate_filename_assets: int = 0
    duplicate_content_assets: int = 0
    unavailable_assets: int = 0
    rejected_assets: int = 0
    relocated_assets: int = 0
    reused_payloads: int = 0
    diagnostics: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "sourceAssets": self.source_assets,
            "importableAssets": self.importable_assets,
            "importedAssets": self.imported_assets,
            "convertibleGeometryAssets": self.convertible_geometry_assets,
            "existingAssets": self.existing_assets,
            "identicalAssets": self.identical_assets,
            "conflictingAssets": self.conflicting_assets,
            "matchingFilenameAssets": self.matching_filename_assets,
            "duplicateFilenameAssets": self.duplicate_filename_assets,
            "duplicateContentAssets": self.duplicate_content_assets,
            "unavailableAssets": self.unavailable_assets,
            "rejectedAssets": self.rejected_assets,
            "relocatedAssets": self.relocated_assets,
            "reusedPayloads": self.reused_payloads,
            "diagnostics": self.diagnostics,
        }


@dataclass(slots=True)
class ClientMergeReport:
    root_build: int
    root_app: str
    root_path: str
    source_build: int
    source_app: str
    source_path: str
    tables: list[TableMergeReport] = field(default_factory=list)
    resource_assets: ResourceAssetMergeReport = field(
        default_factory=ResourceAssetMergeReport
    )
    geometry_conversion: dict = field(
        default_factory=lambda: {
            "enabled": False,
            "status": "disabled",
            "mappings": {},
            "conversions": [],
            "warnings": [],
        }
    )
    localization_merge: dict = field(
        default_factory=lambda: {
            "enabled": False,
            "status": "disabled",
            "languages": {},
            "addedEntries": 0,
            "migratedEntries": 0,
        }
    )
    fsd_id_migrations: dict[str, dict[int, int]] = field(default_factory=dict)
    migrate_conflicting_ids: bool = False
    compare_matching_values: bool = False
    manual_fsd_edits: dict = field(
        default_factory=lambda: {
            "editedRows": 0,
            "tables": {},
        }
    )

    @property
    def inserted_rows(self) -> int:
        return sum(item.inserted_rows for item in self.tables)

    @property
    def merged_tables(self) -> int:
        return sum(
            item.state in {"merged", "merged-partial"}
            for item in self.tables
        )

    def to_dict(self) -> dict:
        states: dict[str, int] = {}
        for item in self.tables:
            states[item.state] = states.get(item.state, 0) + 1
        return {
            "format": MERGE_REPORT_FORMAT,
            "root": {
                "build": self.root_build,
                "appName": self.root_app,
                "path": self.root_path,
            },
            "source": {
                "build": self.source_build,
                "appName": self.source_app,
                "path": self.source_path,
            },
            "summary": {
                "mergedTables": self.merged_tables,
                "insertedRows": self.inserted_rows,
                "migratedRows": sum(item.migrated_rows for item in self.tables),
                "rewrittenReferences": sum(
                    item.rewritten_references for item in self.tables
                ),
                "importedAssets": self.resource_assets.imported_assets,
                "assetCollisionsSkipped": self.resource_assets.conflicting_assets,
                "assetFilenameMatchesSkipped": (
                    self.resource_assets.matching_filename_assets
                ),
                "duplicateFilenameAssetsSkipped": (
                    self.resource_assets.duplicate_filename_assets
                ),
                "duplicateContentAssetsSkipped": (
                    self.resource_assets.duplicate_content_assets
                ),
                "matchingIdValuesCompared": sum(
                    item.matching_id_compared_rows for item in self.tables
                ),
                "matchingIdValuesEqual": sum(
                    item.matching_id_equal_rows for item in self.tables
                ),
                "matchingIdValuesDifferent": sum(
                    item.matching_id_different_rows for item in self.tables
                ),
                "states": states,
            },
            "tables": [asdict(item) for item in self.tables],
            "resourceAssets": self.resource_assets.to_dict(),
            "geometryConversion": self.geometry_conversion,
            "localizationMerge": self.localization_merge,
            "fsdIdMigrations": {
                table: {str(source): stored for source, stored in sorted(mapping.items())}
                for table, mapping in sorted(self.fsd_id_migrations.items())
            },
            "migrateConflictingIds": self.migrate_conflicting_ids,
            "compareMatchingValues": self.compare_matching_values,
            "manualFsdEdits": self.manual_fsd_edits,
        }


@dataclass(frozen=True, slots=True)
class ImportedFsdEntry:
    """One donor row retained by a prepared merge."""

    table_name: str
    logical_path: str
    source_key: Any
    stored_key: Any
    migrated: bool = False


@dataclass(frozen=True, slots=True)
class ImportedFsdReviewRecord:
    """Donor source and exact target-decoded values exposed to staged review."""

    table_name: str
    logical_path: str
    source_key: Any
    stored_key: Any
    migrated: bool
    original_value: object
    current_value: object
    edited: bool = False
    source_value: object | None = None


@dataclass(frozen=True, slots=True)
class PreparedFsdReview:
    records: tuple[ImportedFsdReviewRecord, ...]
    schemas: dict[str, dict]


@dataclass(slots=True)
class PreparedFsdReviewContext:
    root_profile: BuildProfile
    source_profile: BuildProfile
    root_python: Path | None
    server_root: Path
    root_index_sha256: str
    source_index_sha256: str
    entries: dict[str, tuple[ImportedFsdEntry, ...]]
    base_replacements: dict[str, tuple[ResourceRecord, bytes]]
    replacements: dict[str, tuple[ResourceRecord, bytes]]
    asset_imports: dict[str, "ResourceAssetImport"] = field(default_factory=dict)
    additional_index_files: dict[Path, bytes] = field(default_factory=dict)
    manual_edits: dict[str, dict[Any, object]] = field(default_factory=dict)
    original_values: dict[str, dict[Any, object]] = field(default_factory=dict)
    source_values: dict[str, dict[Any, object]] = field(default_factory=dict)


@dataclass(slots=True)
class PreparedClientMerge:
    bundle: PreparedFsdBundle | None
    report: ClientMergeReport
    report_path: Path
    deferred_resources: DeferredResourceOperations | None = None
    fsd_review: PreparedFsdReviewContext | None = None

    @property
    def can_apply(self) -> bool:
        return self.bundle is not None or self.deferred_resources is not None

    @property
    def reviewable_fsd_rows(self) -> int:
        if self.fsd_review is None:
            return 0
        return sum(len(entries) for entries in self.fsd_review.entries.values())


@dataclass(slots=True)
class DeferredResourceOperations:
    """Resource work intentionally delayed until the apply stage."""

    root_profile: BuildProfile
    source_profile: BuildProfile
    candidates: tuple[ResourceRecord, ...]
    replacements: dict[str, tuple[ResourceRecord, bytes]]
    resource_transform: Callable | None
    server_root: Path
    root_index_sha256: str
    source_index_sha256: str


@dataclass(frozen=True, slots=True)
class FixedRecordTransform:
    description: str
    target_stride: int
    source_stride: int
    apply: Callable[[int, bytes], bytes]


@dataclass(frozen=True, slots=True)
class ResourceAssetImport:
    record: ResourceRecord
    source_path: Path
    sha256: str
    reuse_existing: bool = False


@dataclass(slots=True)
class ResourceAssetTransformResult:
    """Verified generated assets and auxiliary client index files.

    Specialized front ends can transform the already frozen generic asset
    plan without teaching the core FSD merger about a particular file format.
    Every returned asset and index payload is still staged into the same
    content-addressed transaction and exact rollback baseline.
    """

    assets: dict[str, ResourceAssetImport]
    report: dict
    index_files: dict[Path, bytes] = field(default_factory=dict)
    localization_merge: dict = field(default_factory=dict)


ResourceAssetTransform = Callable[
    [
        ResourceIndex,
        ResourceIndex,
        Path,
        dict[str, ResourceAssetImport],
        Callable[[str], None] | None,
        Callable[[str, int, int], None] | None,
    ],
    ResourceAssetTransformResult,
]


def _table_lookup(profile: BuildProfile) -> dict[str, object]:
    return {
        table.logical_path.casefold(): table
        for table in profile.tables.values()
    }


def _selected_logical_paths(
    root: BuildProfile, names: Iterable[str] | None
) -> set[str] | None:
    if names is None:
        return None
    selected: set[str] = set()
    for name in names:
        try:
            selected.add(root.table(name).logical_path.casefold())
        except KeyError as exc:
            raise ClientMergeError(
                f"The root client has no FSD table named {name!r}"
            ) from exc
    return selected


def classify_tables(
    root: BuildProfile,
    source: BuildProfile,
    names: Iterable[str] | None = None,
) -> tuple[list[tuple[object, object]], list[TableMergeReport]]:
    """Return native-export candidates and all preflight skips.

    Equal fingerprints can use the lossless binary transplant path. Different
    fingerprints remain candidates because both sides can be decoded by their
    own generated loaders and source-only rows can be projected into the root
    layout. The root loader is still the final compatibility authority.
    """

    wanted = _selected_logical_paths(root, names)
    source_tables = _table_lookup(source)
    candidates: list[tuple[object, object]] = []
    reports: list[TableMergeReport] = []
    for root_table in sorted(
        root.tables.values(), key=lambda item: item.logical_path.casefold()
    ):
        logical = root_table.logical_path.casefold()
        if wanted is not None and logical not in wanted:
            continue
        source_table = source_tables.get(logical)
        base = {
            "name": root_table.name,
            "logical_path": root_table.logical_path,
            "schema_fingerprint": root_table.schema_fingerprint,
        }
        if source_table is None:
            reports.append(
                TableMergeReport(
                    **base,
                    state="missing-source",
                    reason="the source client does not contain this table",
                )
            )
        elif not root_table.schema_fingerprint:
            reports.append(
                TableMergeReport(
                    **base,
                    state="unreadable-root",
                    reason="the root resource header could not be read",
                )
            )
        elif not source_table.schema_fingerprint:
            reports.append(
                TableMergeReport(
                    **base,
                    state="unreadable-source",
                    reason="the source resource header could not be read",
                )
            )
        elif not root_table.loader_module or not source_table.loader_module:
            reports.append(
                TableMergeReport(
                    **base,
                    state="missing-loader",
                    reason="one or both clients lack a generated native loader",
                )
            )
        else:
            candidates.append((root_table, source_table))
    return candidates, reports


def _is_fsd_resource(record: ResourceRecord) -> bool:
    logical = record.logical_path.casefold()
    return logical.startswith("res:/") and logical.endswith(".fsdbinary")


def _resource_content_hash(record: ResourceRecord) -> str:
    """Return the resource/content hash prefix from a cache filename."""

    filename = PurePosixPath(record.hashed_path.replace("\\", "/")).name
    return filename.split("_", 1)[0].casefold()


def _resource_logical_filename(record: ResourceRecord) -> str | None:
    """Return the case-insensitive filename portion of a ``res:/`` name."""

    logical = record.logical_path.replace("\\", "/")
    if not logical.casefold().startswith("res:/"):
        return None
    filename = PurePosixPath(logical).name
    return filename.casefold() if filename else None


def _cache_relative_path(record: ResourceRecord) -> Path:
    text = record.hashed_path.replace("\\", "/")
    relative = PurePosixPath(text)
    if (
        not text
        or relative.is_absolute()
        or any(part in {"", ".", ".."} for part in relative.parts)
        or (relative.parts and ":" in relative.parts[0])
    ):
        raise ValueError(
            f"Unsafe cache path for {record.logical_path}: {record.hashed_path!r}"
        )
    return Path(*relative.parts)


def _indexed_cache_path(index: ResourceIndex, record: ResourceRecord) -> Path:
    return index.client_root / "ResFiles" / _cache_relative_path(record)


def _safe_cache_path(index: ResourceIndex, record: ResourceRecord) -> Path:
    """Resolve an indexed cache path without allowing it to leave ResFiles."""

    root = (index.client_root / "ResFiles").resolve()
    target = (root / _cache_relative_path(record)).resolve()
    if not target.is_relative_to(root):
        raise ValueError(
            f"Cache path escapes ResFiles for {record.logical_path}: "
            f"{record.hashed_path!r}"
        )
    return target


def classify_resource_assets(
    root: BuildProfile | ResourceIndex,
    source: BuildProfile | ResourceIndex,
) -> tuple[tuple[ResourceRecord, ...], ResourceAssetMergeReport]:
    """Find cached, source-only non-FSD resources without replacing root rows.

    A logical path already present in the root is never an import candidate,
    even when the source bytes differ. The target also wins when the filename
    portion of a source ``res:/`` name already occurs anywhere under a target
    ``res:/`` path, and only the first eligible source entry with a given
    filename is selected. A source entry is additionally skipped when its
    resource/content hash (the cache filename prefix before ``_``) already
    occurs anywhere in the root index, or when an earlier eligible source entry
    selected that same hash. The MD5 column remains an integrity checksum and
    is not used as the resource identity. Missing physical source files are
    normal for a partially populated EVE cache and are reported rather than
    treated as a fatal merge error.
    """

    root_index = root if isinstance(root, ResourceIndex) else ResourceIndex.load(
        root.tq_root
    )
    source_index = (
        source
        if isinstance(source, ResourceIndex)
        else ResourceIndex.load(source.tq_root)
    )
    report = ResourceAssetMergeReport()
    candidates: list[ResourceRecord] = []
    seen: set[str] = set()
    target_content_hashes = {
        _resource_content_hash(record)
        for record in root_index.records
        if _resource_content_hash(record)
    }
    target_logical_filenames = {
        filename
        for record in root_index.records
        if not _is_fsd_resource(record)
        and (filename := _resource_logical_filename(record)) is not None
    }
    selected_source_filenames: set[str] = set()
    selected_source_hashes: set[str] = set()
    for record in source_index.records:
        logical = record.logical_path.casefold()
        if logical in seen or _is_fsd_resource(record):
            continue
        seen.add(logical)
        report.source_assets += 1
        existing = root_index.get(record.logical_path)
        if existing is not None:
            report.existing_assets += 1
            if (
                existing.md5.casefold() == record.md5.casefold()
                and existing.uncompressed_size == record.uncompressed_size
            ):
                report.identical_assets += 1
            else:
                report.conflicting_assets += 1
            continue
        logical_filename = _resource_logical_filename(record)
        if (
            logical_filename is not None
            and logical_filename in target_logical_filenames
        ):
            report.matching_filename_assets += 1
            continue
        if (
            logical_filename is not None
            and logical_filename in selected_source_filenames
        ):
            report.duplicate_filename_assets += 1
            continue
        content_hash = _resource_content_hash(record)
        if (
            content_hash in target_content_hashes
            or content_hash in selected_source_hashes
        ):
            report.duplicate_content_assets += 1
            continue
        try:
            # Analysis can stay lexical and cheap. A physically present file is
            # resolved again before staging, where symlink containment is
            # enforced before any bytes are read.
            source_path = _indexed_cache_path(source_index, record)
        except ValueError as exc:
            report.rejected_assets += 1
            if len(report.diagnostics) < 20:
                report.diagnostics.append(str(exc))
            continue
        if not source_path.is_file():
            report.unavailable_assets += 1
            continue
        report.importable_assets += 1
        if (
            logical.endswith(".gr2")
            and root_index.get(logical[:-4] + ".cmf") is None
        ):
            report.convertible_geometry_assets += 1
        candidates.append(record)
        if logical_filename is not None:
            selected_source_filenames.add(logical_filename)
        selected_source_hashes.add(content_hash)
    return tuple(candidates), report


def _asset_file_hashes(path: Path) -> tuple[int, str, str]:
    size = 0
    md5 = hashlib.md5()
    sha256 = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            size += len(block)
            md5.update(block)
            sha256.update(block)
    return size, md5.hexdigest(), sha256.hexdigest()


def _available_asset_path(
    root_index: ResourceIndex,
    record: ResourceRecord,
    payload_sha256: str,
    reserved: dict[str, str],
) -> tuple[str, bool, bool]:
    """Allocate a physical cache path, relocating any byte-level collision."""

    relative = Path(record.hashed_path.replace("\\", "/"))
    candidates = [relative]
    # Resource-cache names are opaque to the client. Keep the source name when
    # it is free, and use a deterministic content suffix only for a collision.
    candidates.extend(
        relative.with_name(
            f"{relative.name}.import-{payload_sha256[:length]}"
        )
        for length in (16, 32, 64)
    )
    root = (root_index.client_root / "ResFiles").resolve()
    for candidate in candidates:
        normalized = candidate.as_posix()
        key = normalized.casefold()
        claimed = reserved.get(key)
        if claimed is not None:
            if claimed == payload_sha256:
                return normalized, True, candidate != relative
            continue
        target = (root / candidate).resolve()
        if not target.is_relative_to(root):
            continue
        if target.exists():
            if not target.is_file():
                continue
            if sha256_file(target) == payload_sha256:
                reserved[key] = payload_sha256
                return normalized, True, candidate != relative
            continue
        reserved[key] = payload_sha256
        return normalized, False, candidate != relative
    raise ClientMergeError(
        f"Could not allocate a collision-free cache path for {record.logical_path}"
    )


def prepare_resource_assets(
    root_index: ResourceIndex,
    source_index: ResourceIndex,
    candidates: Iterable[ResourceRecord],
    report: ResourceAssetMergeReport,
    *,
    reserved: dict[str, str] | None = None,
    progress: Callable[[str], None] | None = None,
    progress_detail: Callable[[str, int, int], None] | None = None,
) -> dict[str, ResourceAssetImport]:
    """Verify and plan source-only asset imports without loading blobs in RAM."""

    planned: dict[str, ResourceAssetImport] = {}
    claimed = dict(reserved or {})
    values = tuple(candidates)
    if progress_detail and values:
        progress_detail("Verifying resource cache", 0, len(values))
    for position, source_record in enumerate(values, 1):
        try:
            source_path = _safe_cache_path(source_index, source_record)
            size, md5, sha256 = _asset_file_hashes(source_path)
            if size != source_record.uncompressed_size:
                raise ValueError(
                    f"Size mismatch for {source_record.logical_path}: "
                    f"index={source_record.uncompressed_size}, cache={size}"
                )
            if md5.casefold() != source_record.md5.casefold():
                raise ValueError(
                    f"MD5 mismatch for {source_record.logical_path}"
                )
            hashed_path, reuse_existing, relocated = _available_asset_path(
                root_index, source_record, sha256, claimed
            )
            record = ResourceRecord(
                source_record.logical_path,
                hashed_path,
                source_record.md5.casefold(),
                source_record.uncompressed_size,
                source_record.compressed_size,
            )
            planned[record.logical_path] = ResourceAssetImport(
                record, source_path, sha256, reuse_existing
            )
            report.imported_assets += 1
            report.reused_payloads += int(reuse_existing)
            report.relocated_assets += int(relocated)
        except (ClientMergeError, OSError, ValueError) as exc:
            report.rejected_assets += 1
            if len(report.diagnostics) < 20:
                report.diagnostics.append(str(exc))
        if progress and (position == len(values) or position % 500 == 0):
            progress(
                f"Verified {position:,}/{len(values):,} source-only cache assets"
            )
        if progress_detail and (
            position == len(values) or position == 1 or position % 25 == 0
        ):
            progress_detail("Verifying resource cache", position, len(values))
    return planned


def _validate_resource_asset_plan(
    root_index: ResourceIndex,
    assets: dict[str, ResourceAssetImport],
    *,
    allow_existing_logical_replacements: bool = False,
) -> None:
    """Fail closed if a transform reintroduces a skipped asset collision.

    The initial cache classification enforces these invariants for source
    records, but a specialized transform can replace logical names and cache
    paths. Re-check the frozen plan immediately before bundle construction so
    generated assets cannot bypass the target-name or content-hash policy. A
    transform may explicitly replace the record at the same logical path; its
    existing filename and content hash do not count as newly introduced
    collisions.
    """

    target_filenames: dict[str, set[str]] = {}
    target_hashes: dict[str, set[str]] = {}
    for target_record in root_index.records:
        target_logical = target_record.logical_path.casefold()
        filename = _resource_logical_filename(target_record)
        if not _is_fsd_resource(target_record) and filename is not None:
            target_filenames.setdefault(filename, set()).add(target_logical)
        content_hash = _resource_content_hash(target_record)
        if content_hash:
            target_hashes.setdefault(content_hash, set()).add(target_logical)
    planned_logical: set[str] = set()
    planned_filenames: set[str] = set()
    planned_hashes: set[str] = set()
    planned_targets: dict[str, str] = {}

    for mapping_key, asset in sorted(
        assets.items(), key=lambda item: item[0].casefold()
    ):
        record = asset.record
        logical = record.logical_path.casefold()
        if mapping_key.casefold() != logical:
            raise ClientMergeError(
                f"Resource plan key does not match its record: {mapping_key!r} "
                f"!= {record.logical_path!r}"
            )
        existing = root_index.get(record.logical_path)
        replaces_existing = (
            allow_existing_logical_replacements and existing is not None
        )
        if logical in planned_logical or (
            existing is not None and not replaces_existing
        ):
            raise ClientMergeError(
                f"Resource transform produced an existing logical path: "
                f"{record.logical_path}"
            )

        filename = _resource_logical_filename(record)
        filename_collisions = set(target_filenames.get(filename, ()))
        if replaces_existing:
            filename_collisions.discard(logical)
        if filename is not None and filename_collisions:
            raise ClientMergeError(
                f"Resource transform produced a filename already present in the "
                f"target: {filename}"
            )
        if filename is not None and filename in planned_filenames:
            raise ClientMergeError(
                f"Resource transform produced a duplicate planned filename: {filename}"
            )

        content_hash = _resource_content_hash(record)
        hash_collisions = set(target_hashes.get(content_hash, ()))
        if replaces_existing:
            hash_collisions.discard(logical)
        if hash_collisions:
            raise ClientMergeError(
                f"Resource transform produced a content hash already present in the "
                f"target: {content_hash}"
            )
        if content_hash in planned_hashes:
            raise ClientMergeError(
                f"Resource transform produced a duplicate planned content hash: "
                f"{content_hash}"
            )

        target = _safe_cache_path(root_index, record)
        target_key_value = str(target).casefold()
        if target_key_value in planned_targets:
            raise ClientMergeError(
                f"Resource transform produced a duplicate physical cache target: "
                f"{target}"
            )

        planned_logical.add(logical)
        if filename is not None:
            planned_filenames.add(filename)
        planned_hashes.add(content_hash)
        planned_targets[target_key_value] = asset.sha256


def _integer_mapping(value, label: str) -> dict[int, object]:
    if not isinstance(value, dict):
        raise CrossBuildMigrationError(
            f"{label} root is not a keyed mapping"
        )
    if not all(isinstance(key, int) and not isinstance(key, bool) for key in value):
        raise CrossBuildMigrationError(
            f"{label} root is not integer-keyed"
        )
    return value


def _keyed_mapping(value, label: str) -> dict[int | str, object]:
    """Accept the two root-key families supported by the native cFSD compiler."""

    if not isinstance(value, dict):
        raise CrossBuildMigrationError(
            f"{label} root is not a keyed mapping"
        )
    keys = tuple(value)
    if not keys:
        return value
    integer_keyed = all(
        isinstance(key, int) and not isinstance(key, bool) for key in keys
    )
    string_keyed = all(isinstance(key, str) for key in keys)
    if not integer_keyed and not string_keyed:
        raise CrossBuildMigrationError(
            f"{label} root is not consistently integer- or string-keyed"
        )
    return value


def _mapping_key_kind(*mappings: Mapping[Any, object]) -> str:
    """Return the homogeneous cFSD root key family used by the mappings."""

    keys = tuple(key for mapping in mappings for key in mapping)
    if not keys or all(
        isinstance(key, int) and not isinstance(key, bool) for key in keys
    ):
        return "integer"
    if all(isinstance(key, str) for key in keys):
        return "string"
    raise CrossBuildMigrationError(
        "source and root mappings do not use the same key type"
    )


def _semantic_conversion_records(
    root_records: dict[int | str, object],
    source_records: dict[int | str, object],
    expected_records: dict[int | str, object],
) -> dict[int | str, object]:
    """Retain shared layout correspondences plus remapped rows to insert."""

    records = {
        key: source_records[key]
        for key in set(root_records) & set(source_records)
    }
    records.update(expected_records)
    return records


def _matching_id_value_counts(
    root_records: Mapping[int, object],
    source_records: Mapping[int, object],
    enabled: bool,
) -> tuple[int, int, int]:
    """Return compared, equal, and different shared-ID record counts."""

    if not enabled:
        return 0, 0, 0
    matching_ids = set(root_records) & set(source_records)
    equal = sum(
        root_records[key] == source_records[key] for key in matching_ids
    )
    return len(matching_ids), equal, len(matching_ids) - equal


def _verification_expected_records(
    expected_records: dict[int, object],
    compare_matching_values: bool,
    *,
    required: bool = False,
) -> dict[int, object] | None:
    """Enable strict decoded-value checks only when requested or required."""

    return expected_records if compare_matching_values or required else None


def _resolve_fsd_id_migrations(
    candidates: Iterable[tuple[object, object]],
    value: Mapping[str, Mapping[int, int]] | None,
) -> dict[str, dict[int, int]]:
    normalized = normalize_fsd_id_migrations(value)
    if not normalized:
        return {}
    tables: dict[str, str] = {}
    for root_table, source_table in candidates:
        canonical = root_table.name.casefold()
        tables[root_table.name.casefold()] = canonical
        tables[source_table.name.casefold()] = canonical
        tables[Path(root_table.logical_path).stem.casefold()] = canonical
        tables[Path(source_table.logical_path).stem.casefold()] = canonical
    resolved: dict[str, dict[int, int]] = {}
    for table, mapping in normalized.items():
        if table == "localization":
            resolved[table] = dict(mapping)
            continue
        canonical = tables.get(table)
        if canonical is None:
            raise ClientMergeError(
                f"FSD ID migration table {table!r} is not a selected importable table"
            )
        if canonical in resolved:
            raise ClientMergeError(
                f"FSD ID migration table {table!r} duplicates {canonical!r}"
            )
        resolved[canonical] = dict(mapping)
    return resolved


def _root_id_migrations(
    table_name: str,
    source_keys: set[int],
    migrations: Mapping[str, Mapping[int, int]],
) -> dict[int, int]:
    folded = table_name.casefold()
    result = dict(migrations.get(folded, {}))
    for owner, aligned_tables in ALIGNED_FSD_ID_ROOTS.items():
        if folded not in aligned_tables:
            continue
        for source, stored in migrations.get(owner, {}).items():
            if source in source_keys:
                if source in result and result[source] != stored:
                    raise ClientMergeError(
                        f"Conflicting FSD ID migrations for {table_name}[{source}]"
                    )
                result[source] = stored
    return result


def _validate_stored_id_migrations(
    table_name: str,
    root_keys: set[int],
    source_keys: set[int],
    mapping: Mapping[int, int],
) -> None:
    missing_sources = sorted(set(mapping) - source_keys)
    if missing_sources:
        raise ClientMergeError(
            f"FSD ID migrations name missing donor {table_name} entries: "
            f"{missing_sources[:20]}"
        )
    donor_collisions = sorted(set(mapping.values()) & source_keys)
    if donor_collisions:
        raise ClientMergeError(
            f"Stored IDs already exist in donor {table_name}: "
            f"{donor_collisions[:20]}"
        )
    target_collisions = sorted(set(mapping.values()) & root_keys)
    if target_collisions:
        raise ClientMergeError(
            f"Stored IDs already exist in target {table_name}: "
            f"{target_collisions[:20]}"
        )


def _next_available_id(used: set[int]) -> int:
    """Return a deterministic positive 32-bit ID outside ``used``."""

    candidate = max(used, default=0) + 1
    if candidate <= 0xFFFFFFFF:
        return candidate
    candidate = 1
    while candidate in used and candidate <= 0xFFFFFFFF:
        candidate += 1
    if candidate > 0xFFFFFFFF:
        raise ClientMergeError("No collision-free 32-bit FSD IDs remain")
    return candidate


def _allocate_conflicting_id_migrations(
    table_keys: Mapping[str, tuple[set[int], set[int]]],
    migrations: Mapping[str, Mapping[int, int]] | None = None,
) -> dict[str, dict[int, int]]:
    """Add deterministic migrations for donor IDs shared with the target.

    ``table_keys`` maps canonical, case-folded table names to target and donor
    key sets. Explicit migrations win. Conflicts in known type-keyed companion
    roots are promoted to the owning ``types`` namespace whenever the donor
    type is selected, which keeps those roots on one stored ID.
    """

    result = normalize_fsd_id_migrations(migrations)
    normalized_keys = {
        str(table).casefold(): (set(root_keys), set(source_keys))
        for table, (root_keys, source_keys) in table_keys.items()
    }

    def allocate(table: str, source_ids: Iterable[int], used: set[int]) -> None:
        mapping = result.setdefault(table, {})
        used.update(mapping.values())
        pending = {
            source_id
            for source_id in source_ids
            if _is_migratable_fsd_id(source_id) and source_id not in mapping
        }
        for source_id in sorted(pending):
            stored_id = _next_available_id(used)
            mapping[source_id] = stored_id
            used.add(stored_id)
        if not mapping:
            result.pop(table, None)

    # Process aligned namespaces first. A collision in typeDogma (for example)
    # must move its selected donor ``types`` row too, even if that row's key is
    # otherwise source-only in the types table.
    for owner, aligned_tables in ALIGNED_FSD_ID_ROOTS.items():
        owner_keys = normalized_keys.get(owner)
        if owner_keys is None:
            continue
        group = ({owner} | set(aligned_tables)) & set(normalized_keys)
        group_conflicts = set().union(
            *(
                normalized_keys[table][0] & normalized_keys[table][1]
                for table in group
            )
        )
        owner_sources = owner_keys[1]
        pending = group_conflicts & owner_sources
        used = set().union(
            *(normalized_keys[table][0] | normalized_keys[table][1] for table in group)
        )
        used.update(
            stored_id
            for table in group
            for stored_id in result.get(table, {}).values()
        )
        allocate(owner, pending, used)

    # Allocate remaining table-local collisions. Owner migrations already
    # propagated by ``_root_id_migrations`` are deliberately excluded.
    for table in sorted(normalized_keys):
        root_keys, source_keys = normalized_keys[table]
        covered = _root_id_migrations(table, source_keys, result)
        pending = (root_keys & source_keys) - set(covered)
        used = root_keys | source_keys | set(covered.values())
        used.update(result.get(table, {}).values())
        allocate(table, pending, used)

    return normalize_fsd_id_migrations(result)


def _leaf_differences(
    before: Any, after: Any, path: tuple[str | int, ...] = ()
) -> list[tuple[tuple[str | int, ...], Any, Any]]:
    if (
        isinstance(before, dict)
        and isinstance(after, dict)
        and before.keys() == after.keys()
    ):
        return [
            change
            for key in before
            for change in _leaf_differences(
                before[key], after[key], (*path, key)
            )
        ]
    if (
        isinstance(before, list)
        and isinstance(after, list)
        and len(before) == len(after)
    ):
        return [
            change
            for index, child in enumerate(before)
            for change in _leaf_differences(
                child, after[index], (*path, index)
            )
        ]
    return [] if before == after else [(path, before, after)]


def _at_mapping_path(value: Any, path: tuple[str | int, ...]) -> Any:
    for component in path:
        value = value[component]
    return value


def _mapping_key_changes(
    before: Any,
    after: Any,
    migrations: Mapping[str, Mapping[int, int]],
    path: tuple[str | int, ...] = (),
) -> list[tuple[tuple[str | int, ...], Any, Any]]:
    result: list[tuple[tuple[str | int, ...], Any, Any]] = []
    if isinstance(before, dict) and isinstance(after, dict):
        pairs = {
            (source, stored)
            for mapping in migrations.values()
            for source, stored in mapping.items()
        }
        for source, stored in pairs:
            for old_key in (source, str(source)):
                new_key = str(stored) if isinstance(old_key, str) else stored
                if (
                    old_key in before
                    and new_key not in before
                    and old_key not in after
                    and new_key in after
                ):
                    result.append((path, old_key, new_key))
        for key in before.keys() & after.keys():
            result.extend(
                _mapping_key_changes(
                    before[key], after[key], migrations, (*path, key)
                )
            )
    elif isinstance(before, list) and isinstance(after, list):
        for index, (left, right) in enumerate(zip(before, after)):
            result.extend(
                _mapping_key_changes(left, right, migrations, (*path, index))
            )
    return result


def _native_equal(actual: Any, expected: Any) -> bool:
    if isinstance(actual, dict) and isinstance(expected, dict):
        normalized = {
            (
                str(key)[2:]
                if str(key).startswith(("i:", "s:"))
                and str(key) not in expected
                else str(key)
            ): value
            for key, value in actual.items()
        }
        wanted = {str(key): value for key, value in expected.items()}
        return normalized.keys() == wanted.keys() and all(
            _native_equal(normalized[key], wanted[key]) for key in normalized
        )
    if isinstance(actual, list) and isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _native_equal(left, right) for left, right in zip(actual, expected)
        )
    if isinstance(actual, bool) or isinstance(expected, bool):
        return type(actual) is type(expected) and actual == expected
    if isinstance(expected, int) and isinstance(actual, float):
        return actual == expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-8)
    return actual == expected


def _patch_mapping_key(
    general: GeneralCfsdDocumentEncoder,
    table_name: str,
    payload: bytes,
    layout,
    key: int,
    path: tuple[str | int, ...],
    old_key: Any,
    new_key: Any,
    before: Any,
    protected_values: set[int],
) -> tuple[bytes, Any]:
    expected = copy.deepcopy(before)
    mapping = _at_mapping_path(expected, path)
    mapping[new_key] = mapping.pop(old_key)
    private, context = general._private_record(
        payload, layout, key, protected_values
    )
    body = private[32:]
    old_numeric = int(old_key)
    for location in range(context.record_offset, context.nested_end - 3, 4):
        if struct.unpack_from("<I", body, location)[0] != old_numeric:
            continue
        candidate_body = bytearray(body)
        struct.pack_into("<I", candidate_body, location, int(new_key))
        candidate = finalize_cfsd_payload(private[:32] + candidate_body)
        success, actual, _error = general._probe(
            table_name, candidate, key, ()
        )
        if success and _native_equal(actual, expected):
            return candidate, expected
    raise ClientMergeError(
        f"{table_name}[{key}]{list(path)!r}: could not rewrite linked FSD ID "
        f"key {old_key} to {new_key} with native parity"
    )


def _patch_migrated_references(
    general: GeneralCfsdDocumentEncoder,
    table_name: str,
    payload: bytes,
    root_payload: bytes,
    root_records: dict[int, object],
    records: Iterable[tuple[int, object, object]],
    migrations: Mapping[str, Mapping[int, int]],
) -> tuple[bytes, int]:
    values = tuple(records)
    if not values:
        return payload, 0
    layout = general.layout(table_name, root_payload, root_records)
    protected = _nested_integer_values(
        [*root_records.values(), *(desired for _key, _before, desired in values)]
    )
    rewritten = 0
    for key, original, desired in values:
        current = copy.deepcopy(original)
        for path, old_key, new_key in _mapping_key_changes(
            current, desired, migrations
        ):
            desired_mapping = _at_mapping_path(desired, path)
            if (
                not isinstance(desired_mapping, dict)
                or new_key not in desired_mapping
                or old_key in desired_mapping
            ):
                continue
            payload, current = _patch_mapping_key(
                general,
                table_name,
                payload,
                layout,
                key,
                path,
                old_key,
                new_key,
                current,
                protected,
            )
            rewritten += 1
        for path, old, new in _leaf_differences(current, desired):
            payload = general._patch_leaf(
                table_name,
                payload,
                layout,
                key,
                path,
                old,
                new,
                protected,
            )
            rewritten += 1
    return payload, rewritten


def _verification_keys(keys: tuple[Any, ...], limit: int = 128) -> tuple[Any, ...]:
    if len(keys) <= limit:
        return keys
    # Sample both ends and the body deterministically. Row-count verification
    # still covers the complete insertion set.
    positions = {
        round(index * (len(keys) - 1) / (limit - 1))
        for index in range(limit)
    }
    return tuple(keys[index] for index in sorted(positions))


def _mapping_child(value: dict, key: object):
    if key in value:
        return True, value[key]
    tokens = [f"s:{key}"]
    text_key = str(key)
    if text_key.lstrip("-").isdigit():
        tokens.append(f"i:{int(text_key)}")
    if text_key in {"True", "False"}:
        tokens.append(f"b:{text_key}")
    for token in tokens:
        if token in value:
            return True, value[token]
    return False, None


def _shared_scalar_comparison(expected, actual) -> tuple[int, int]:
    """Count comparable and unequal shared scalar leaves in two records."""

    if isinstance(expected, dict) and isinstance(actual, dict):
        # Matching empty containers are meaningful decoded structure even
        # though they contain no scalar leaves. Without this proof, valid
        # sparse records (notably empty typeDogma entries) force an unnecessary
        # destination-field fallback after an otherwise exact transplant.
        if not expected and not actual:
            return 1, 0
        compared = mismatched = 0
        for key, child in expected.items():
            present, candidate = _mapping_child(actual, key)
            if not present:
                continue
            child_compared, child_mismatched = _shared_scalar_comparison(
                child, candidate
            )
            compared += child_compared
            mismatched += child_mismatched
        return compared, mismatched
    if isinstance(expected, list) and isinstance(actual, list):
        if not expected and not actual:
            return 1, 0
        compared = mismatched = 0
        for before, after in zip(expected, actual):
            child_compared, child_mismatched = _shared_scalar_comparison(
                before, after
            )
            compared += child_compared
            mismatched += child_mismatched
        return compared, mismatched
    if isinstance(expected, bool) or isinstance(actual, bool):
        comparable = type(expected) is type(actual)
        return (1, int(expected != actual)) if comparable else (0, 0)
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        equal = (
            math.isclose(float(expected), float(actual), rel_tol=1e-6, abs_tol=1e-6)
            if isinstance(expected, float) or isinstance(actual, float)
            else expected == actual
        )
        return 1, int(not equal)
    if isinstance(expected, str) and isinstance(actual, str):
        return 1, int(expected != actual)
    return 0, 0


def _validate_native_merge(
    host: NativeLoaderHost,
    table_name: str,
    payload_path: Path,
    expected_rows: int,
    inserted_keys: tuple[Any, ...],
    expected_source_records: dict[Any, object] | None = None,
    required_keys: Iterable[Any] = (),
) -> int:
    samples = tuple(
        dict.fromkeys(
            (
                *_verification_keys(
                    inserted_keys,
                    32 if expected_source_records is not None else 128,
                ),
                *required_keys,
            )
        )
    )
    report = host.verify_table(
        table_name,
        resource_path=payload_path,
        probes=[
            {
                "key": key,
                "includeValue": expected_source_records is not None,
            }
            for key in samples
        ],
        persist=False,
        semantic=False,
    )
    if not report.success:
        raise ClientMergeError(
            f"{table_name}: root native loader rejected the merged payload: "
            f"{report.error or 'unknown native-loader error'}"
        )
    if report.row_count != expected_rows:
        raise ClientMergeError(
            f"{table_name}: merged native row count is {report.row_count}; "
            f"expected {expected_rows}"
        )
    missing = [
        sample
        for sample, probe in zip(samples, report.probes, strict=True)
        if not probe.get("present")
    ]
    if missing:
        raise ClientMergeError(
            f"{table_name}: native verification could not find inserted keys "
            f"{missing[:20]}"
        )
    if expected_source_records is not None:
        unproven: list[Any] = []
        mismatched: list[Any] = []
        for sample, probe in zip(samples, report.probes, strict=True):
            compared, unequal = _shared_scalar_comparison(
                expected_source_records[sample], probe.get("value")
            )
            if not compared:
                unproven.append(sample)
            elif unequal:
                mismatched.append(sample)
        if unproven:
            raise ClientMergeError(
                f"{table_name}: destination loader exposed no comparable fields "
                f"for rebased source records {unproven[:20]}"
            )
        if mismatched:
            raise ClientMergeError(
                f"{table_name}: destination conversion changed comparable decoded "
                f"values for source records {mismatched[:20]}"
            )
    return len(samples)


def _validate_native_export(
    profile: BuildProfile,
    table_name: str,
    payload_path: Path,
    expected_rows: int,
    inserted_keys: tuple[Any, ...],
    *,
    expected_source_records: dict[Any, object] | None = None,
    python_executable: Path | None = None,
    work: Path,
) -> int:
    """Fully traverse a merged table through its generated native loader.

    Presence probes prove the root index but do not dereference every nested
    value. A malformed relocated pointer can therefore pass ordinary native
    verification and crash only when review or the client later reads that
    row. Streaming the complete table export makes full traversal part of
    Stage 2 acceptance.
    """

    candidate = copy.deepcopy(profile)
    table = candidate.table(table_name)
    table.resource_path = Path(payload_path)
    table.resource_md5 = md5_bytes(payload_path.read_bytes())
    table.uncompressed_size = payload_path.stat().st_size
    table.compressed_size = table.uncompressed_size
    export_root = work / f"native-export-{table.name}-{uuid.uuid4().hex}"
    try:
        export_client_tables(
            candidate,
            (table.name,),
            destination=export_root,
            python_executable=python_executable,
        )
        records = _load_exported_mapping(
            DocumentLoader(candidate, export_root),
            export_root / f"{table.name}.jsonl",
            table.name,
            "merged",
        )
    except (CrossBuildMigrationError, NativeExportError, OSError, ValueError) as exc:
        raise ClientMergeError(
            f"{table.name}: full native traversal rejected the merged payload: {exc}"
        ) from exc

    if len(records) != expected_rows:
        raise ClientMergeError(
            f"{table.name}: fully exported native row count is {len(records)}; "
            f"expected {expected_rows}"
        )
    missing = [key for key in inserted_keys if key not in records]
    if missing:
        raise ClientMergeError(
            f"{table.name}: full native export could not find inserted keys "
            f"{missing[:20]}"
        )
    if expected_source_records is not None:
        unproven: list[Any] = []
        mismatched: list[Any] = []
        for key in inserted_keys:
            compared, unequal = _shared_scalar_comparison(
                expected_source_records[key], records[key]
            )
            if not compared:
                unproven.append(key)
            elif unequal:
                mismatched.append(key)
        if unproven:
            raise ClientMergeError(
                f"{table.name}: full native export exposed no comparable fields "
                f"for source records {unproven[:20]}"
            )
        if mismatched:
            raise ClientMergeError(
                f"{table.name}: full native export changed comparable decoded "
                f"values for source records {mismatched[:20]}"
            )
    return len(inserted_keys)


def _validate_native_candidate(
    host: NativeLoaderHost,
    profile: BuildProfile,
    table_name: str,
    payload_path: Path,
    expected_rows: int,
    inserted_keys: tuple[Any, ...],
    *,
    expected_source_records: dict[Any, object] | None = None,
    python_executable: Path | None = None,
    work: Path,
) -> int:
    """Reject an invalid candidate cheaply before fully exporting its rows.

    Full native traversal remains mandatory.  The bounded probe first catches
    row-count, inserted-key, and sampled-value failures without serializing and
    reparsing an entire large table merely to decide that a fallback is needed.
    """

    _validate_native_merge(
        host,
        table_name,
        payload_path,
        expected_rows,
        inserted_keys,
        expected_source_records=expected_source_records,
    )
    return _validate_native_export(
        profile,
        table_name,
        payload_path,
        expected_rows,
        inserted_keys,
        expected_source_records=expected_source_records,
        python_executable=python_executable,
        work=work,
    )


def _fixed_record(payload: bytes, stride: int, key: int) -> bytes:
    return _fixed_records(payload, stride, (key,))[key]


def _fixed_records(
    payload: bytes, stride: int, keys: Iterable[int]
) -> dict[int, bytes]:
    header = CfsdHeader.parse(payload)
    root = CfsdRootIndex.parse(payload, header)
    body = payload[32:]
    result: dict[int, bytes] = {}
    requested = tuple(dict.fromkeys(int(key) for key in keys))
    by_bucket: dict[int, set[int]] = {}
    for key in requested:
        by_bucket.setdefault(key % root.bucket_count, set()).add(key)
    for bucket, wanted in by_bucket.items():
        pointer = root.bucket_offsets[bucket]
        count = struct.unpack_from("<Q", body, pointer - 8)[0]
        for index in range(count):
            offset = pointer + index * stride
            key = struct.unpack_from("<I", body, offset)[0]
            if key in wanted:
                result[key] = bytes(body[offset:offset + stride])
                if len(result) == len(requested):
                    break
    missing = [key for key in requested if key not in result]
    if missing:
        raise KeyError(missing[0])
    return result


def _drop_bit_positions(value: int, positions: tuple[int, ...]) -> int:
    """Remove presence-mask bits while preserving the remaining bit order."""

    removed = set(positions)
    result = 0
    destination = 0
    for source in range(64):
        if source in removed:
            continue
        if value & (1 << source):
            result |= 1 << destination
        destination += 1
    return result


def _insert_zero_bit_positions(value: int, positions: tuple[int, ...]) -> int:
    """Insert absent presence-mask bits while preserving existing bit order."""

    inserted = set(positions)
    result = 0
    source = 0
    for destination in range(64):
        if destination in inserted:
            continue
        if value & (1 << source):
            result |= 1 << destination
        source += 1
    return result


def _rank_insertions(
    narrower_size: int,
    inserted_count: int,
    score: Callable[[int, int], int],
    *,
    limit: int,
) -> tuple[tuple[int, tuple[int, ...]], ...]:
    """Rank order-preserving ways to insert columns into a wider layout.

    The dynamic program retains only the strongest paths at each state.  This
    avoids enumerating combinations such as ``278 choose 6`` for large fixed
    records while still returning several layouts for the native-loader oracle
    to prove.
    """

    states: dict[tuple[int, int], list[tuple[int, tuple[int, ...]]]] = {
        (0, 0): [(0, ())]
    }
    wider_size = narrower_size + inserted_count
    for narrower in range(narrower_size + 1):
        for inserted in range(inserted_count + 1):
            candidates = states.get((narrower, inserted))
            if not candidates:
                continue
            wider = narrower + inserted
            if narrower < narrower_size and wider < wider_size:
                destination = states.setdefault((narrower + 1, inserted), [])
                destination.extend(
                    (total + score(wider, narrower), positions)
                    for total, positions in candidates
                )
                destination.sort(key=lambda item: (-item[0], item[1]))
                del destination[limit:]
            if inserted < inserted_count and wider < wider_size:
                destination = states.setdefault((narrower, inserted + 1), [])
                destination.extend(
                    (total, positions + (wider,))
                    for total, positions in candidates
                )
                destination.sort(key=lambda item: (-item[0], item[1]))
                del destination[limit:]
    return tuple(states.get((narrower_size, inserted_count), ()))


def _align_value_columns(
    target_columns: tuple[tuple[int, ...], ...],
    source_columns: tuple[tuple[int, ...], ...],
) -> tuple[tuple[int | None, ...], tuple[int, ...]]:
    """Align destination and source columns using shared-row value patterns."""

    if not target_columns or not source_columns:
        return (), ()
    sample_count = len(target_columns[0])
    if not sample_count or any(
        len(column) != sample_count
        for column in (*target_columns, *source_columns)
    ):
        return (), ()

    target_presence = tuple(
        sum(int(value != 0) << index for index, value in enumerate(column))
        for column in target_columns
    )
    source_presence = tuple(
        sum(int(value != 0) << index for index, value in enumerate(column))
        for column in source_columns
    )
    gap_penalty = -5 * sample_count

    def match_score(target: int, source: int) -> int:
        target_mask = target_presence[target]
        source_mask = source_presence[source]
        mismatched_presence = (target_mask ^ source_mask).bit_count()
        equal_presence = sample_count - mismatched_presence
        exact = sum(
            left == right
            for left, right in zip(
                target_columns[target], source_columns[source]
            )
        )
        score = 8 * equal_presence - 12 * mismatched_presence + 2 * exact
        if target_mask == source_mask and target_mask:
            score += 8 * sample_count
        if target_columns[target] == source_columns[source]:
            score += 16 * sample_count
        return score

    target_count = len(target_columns)
    source_count = len(source_columns)
    scores = [[0] * (source_count + 1) for _ in range(target_count + 1)]
    operations = [bytearray(source_count + 1) for _ in range(target_count + 1)]
    for target in range(1, target_count + 1):
        scores[target][0] = target * gap_penalty
        operations[target][0] = 1  # destination-only column
    for source in range(1, source_count + 1):
        scores[0][source] = source * gap_penalty
        operations[0][source] = 2  # source-only column
    for target in range(1, target_count + 1):
        for source in range(1, source_count + 1):
            diagonal = (
                scores[target - 1][source - 1]
                + match_score(target - 1, source - 1)
            )
            destination_gap = scores[target - 1][source] + gap_penalty
            source_gap = scores[target][source - 1] + gap_penalty
            # Prefer retaining a column when scores tie, then prefer an absent
            # destination value over retaining a source-only value.
            best = max(diagonal, destination_gap, source_gap)
            scores[target][source] = best
            operations[target][source] = (
                0 if diagonal == best else 1 if destination_gap == best else 2
            )

    mapping: list[int | None] = []
    removed: list[int] = []
    target = target_count
    source = source_count
    while target or source:
        operation = operations[target][source]
        if target and source and operation == 0:
            mapping.append(source - 1)
            target -= 1
            source -= 1
        elif target and (not source or operation == 1):
            mapping.append(None)
            target -= 1
        else:
            removed.append(source - 1)
            source -= 1
    mapping.reverse()
    removed.reverse()
    return tuple(mapping), tuple(removed)


def _aligned_record_transforms(
    target_payload: bytes,
    source_payload: bytes,
    root_records: dict[int, object],
    source_records: dict[int, object],
) -> tuple[FixedRecordTransform, ...]:
    """Learn mixed destination additions and source removals from shared rows."""

    target_layout = infer_root_layout(target_payload, root_records)
    source_layout = infer_root_layout(source_payload, source_records)
    if target_layout.stride is None or source_layout.stride is None:
        return ()
    target_stride = int(target_layout.stride)
    source_stride = int(source_layout.stride)
    if target_stride == source_stride or abs(target_stride - source_stride) > 32:
        return ()
    target_offsets = tuple(range(8, target_stride - 8, 4))
    source_offsets = tuple(range(8, source_stride - 8, 4))
    shared = _verification_keys(
        tuple(sorted(set(root_records) & set(source_records))), 256
    )
    if not shared:
        return ()
    try:
        target_fixed = _fixed_records(target_payload, target_stride, shared)
        source_fixed = _fixed_records(source_payload, source_stride, shared)
    except (KeyError, ValueError, struct.error):
        return ()

    target_columns = tuple(
        tuple(
            struct.unpack_from("<I", target_fixed[key], offset)[0]
            for key in shared
        )
        for offset in target_offsets
    )
    source_columns = tuple(
        tuple(
            struct.unpack_from("<I", source_fixed[key], offset)[0]
            for key in shared
        )
        for offset in source_offsets
    )
    slot_mapping, removed_slots = _align_value_columns(
        target_columns, source_columns
    )
    if not slot_mapping:
        return ()
    inserted_slots = tuple(
        index for index, source in enumerate(slot_mapping) if source is None
    )
    if len(inserted_slots) > 64 or len(removed_slots) > 64:
        return ()

    target_mask_columns = tuple(
        tuple(
            (
                struct.unpack_from(
                    "<Q", target_fixed[key], target_stride - 8
                )[0]
                >> bit
            )
            & 1
            for key in shared
        )
        for bit in range(64)
    )
    source_mask_columns = tuple(
        tuple(
            (
                struct.unpack_from(
                    "<Q", source_fixed[key], source_stride - 8
                )[0]
                >> bit
            )
            & 1
            for key in shared
        )
        for bit in range(64)
    )
    mask_mapping, removed_mask_bits = _align_value_columns(
        target_mask_columns, source_mask_columns
    )
    if not mask_mapping:
        return ()
    inserted_mask_bits = tuple(
        index for index, source in enumerate(mask_mapping) if source is None
    )
    if len(inserted_mask_bits) > 32 or len(removed_mask_bits) > 32:
        return ()

    def transform(_key: int, fixed: bytes) -> bytes:
        projected = bytearray(fixed[:8])
        for source_index in slot_mapping:
            if source_index is None:
                projected.extend(b"\x00\x00\x00\x00")
            else:
                source_offset = source_offsets[source_index]
                projected.extend(fixed[source_offset:source_offset + 4])
        source_mask = struct.unpack_from("<Q", fixed, source_stride - 8)[0]
        target_mask = 0
        for target_bit, source_bit in enumerate(mask_mapping):
            if source_bit is not None and source_mask & (1 << source_bit):
                target_mask |= 1 << target_bit
        projected.extend(struct.pack("<Q", target_mask))
        return bytes(projected)

    inserted_offsets = tuple(target_offsets[index] for index in inserted_slots)
    removed_offsets = tuple(source_offsets[index] for index in removed_slots)
    description = (
        f"align fixed fields: insert absent destination slots at "
        f"{list(inserted_offsets)}; drop source-only slots at "
        f"{list(removed_offsets)}"
    )
    if inserted_mask_bits or removed_mask_bits:
        description += (
            f"; insert absent mask bits {list(inserted_mask_bits)}; "
            f"drop source-only mask bits {list(removed_mask_bits)}"
        )
    return (
        FixedRecordTransform(
            description,
            target_stride,
            source_stride,
            transform,
        ),
    )


def _widening_record_transforms(
    target_payload: bytes,
    source_payload: bytes,
    root_records: dict[int, object],
    source_records: dict[int, object],
) -> tuple[FixedRecordTransform, ...]:
    """Learn safe source-to-destination expansion from records shared by both.

    Optimized objects place four-byte field slots between an eight-byte record
    prefix and an eight-byte optional-field mask.  A newer destination can add
    slots that do not exist in an older donor.  Shared rows identify where the
    destination inserted those slots and presence-mask bits.  Imported rows
    receive zeroed slots with the corresponding optional fields absent; every
    candidate is still required to pass the destination native loader and the
    shared semantic-field comparison before it can be used in bulk.
    """

    target_layout = infer_root_layout(target_payload, root_records)
    source_layout = infer_root_layout(source_payload, source_records)
    if target_layout.stride is None or source_layout.stride is None:
        return ()
    target_stride = int(target_layout.stride)
    source_stride = int(source_layout.stride)
    added = target_stride - source_stride
    if added <= 0 or added > 32 or added % 4:
        return ()

    inserted_chunks = added // 4
    target_offsets = tuple(range(8, target_stride - 8, 4))
    source_offsets = tuple(range(8, source_stride - 8, 4))
    if len(target_offsets) - len(source_offsets) != inserted_chunks:
        return ()
    shared = _verification_keys(
        tuple(sorted(set(root_records) & set(source_records))), 64
    )
    if not shared:
        return ()
    try:
        target_fixed = _fixed_records(target_payload, target_stride, shared)
        source_fixed = _fixed_records(source_payload, source_stride, shared)
    except (KeyError, ValueError, struct.error):
        return ()

    def slot_score(target_index: int, source_index: int) -> int:
        target_offset = target_offsets[target_index]
        source_offset = source_offsets[source_index]
        return sum(
            sum(
                left == right
                for left, right in zip(
                    target_fixed[key][target_offset:target_offset + 4],
                    source_fixed[key][source_offset:source_offset + 4],
                )
            )
            for key in shared
        )

    slot_ranked = _rank_insertions(
        len(source_offsets), inserted_chunks, slot_score, limit=12
    )
    if not slot_ranked:
        return ()

    target_masks = {
        key: struct.unpack_from("<Q", target_fixed[key], target_stride - 8)[0]
        for key in shared
    }
    source_masks = {
        key: struct.unpack_from("<Q", source_fixed[key], source_stride - 8)[0]
        for key in shared
    }
    mask_ranked: list[tuple[int, int, tuple[int, ...]]] = []
    for bit_count in range(inserted_chunks + 1):
        effective_source_bits = 64 - bit_count

        def mask_score(target_bit: int, source_bit: int) -> int:
            return sum(
                ((target_masks[key] >> target_bit) & 1)
                == ((source_masks[key] >> source_bit) & 1)
                for key in shared
            )

        high_zero_score = sum(
            not ((source_masks[key] >> bit) & 1)
            for key in shared
            for bit in range(effective_source_bits, 64)
        )
        for score_value, positions in _rank_insertions(
            effective_source_bits,
            bit_count,
            mask_score,
            limit=6,
        ):
            mask_ranked.append(
                (-(score_value + high_zero_score), bit_count, positions)
            )
    mask_ranked.sort(key=lambda item: (item[0], item[1], item[2]))
    mask_candidates = mask_ranked[:8]

    ranked: list[tuple[int, int, FixedRecordTransform]] = []
    order = 0
    for slot_score_value, inserted_indices in slot_ranked:
        inserted_offsets = tuple(target_offsets[index] for index in inserted_indices)
        inserted_offset_set = set(inserted_offsets)
        for negative_mask_score, _bit_count, mask_bits in mask_candidates:

            def transform(
                _key: int,
                fixed: bytes,
                *,
                inserted_offset_set: set[int] = inserted_offset_set,
                mask_bits: tuple[int, ...] = mask_bits,
            ) -> bytes:
                source_offset = 8
                projected = bytearray(fixed[:8])
                for target_offset in target_offsets:
                    if target_offset in inserted_offset_set:
                        projected.extend(b"\x00\x00\x00\x00")
                    else:
                        projected.extend(fixed[source_offset:source_offset + 4])
                        source_offset += 4
                source_tail = struct.unpack_from(
                    "<Q", fixed, source_stride - 8
                )[0]
                projected.extend(
                    struct.pack(
                        "<Q", _insert_zero_bit_positions(source_tail, mask_bits)
                    )
                )
                return bytes(projected)

            description = (
                f"insert {inserted_chunks} absent fixed uint32 field slot(s) "
                f"at offsets {list(inserted_offsets)}"
            )
            if mask_bits:
                description += f" and presence-mask bits {list(mask_bits)}"
            ranked.append(
                (
                    -(slot_score_value - negative_mask_score),
                    order,
                    FixedRecordTransform(
                        description,
                        target_stride,
                        source_stride,
                        transform,
                    ),
                )
            )
            order += 1
    ranked.sort(key=lambda item: (item[0], item[1]))
    return tuple(item[2] for item in ranked[:48])


def _shrinking_record_transforms(
    target_payload: bytes,
    source_payload: bytes,
    root_records: dict[int, object],
    source_records: dict[int, object],
) -> tuple[FixedRecordTransform, ...]:
    target_layout = infer_root_layout(target_payload, root_records)
    source_layout = infer_root_layout(source_payload, source_records)
    if target_layout.stride is None or source_layout.stride is None:
        return ()
    target_stride = int(target_layout.stride)
    source_stride = int(source_layout.stride)
    removed = source_stride - target_stride
    if removed <= 0 or removed > 32 or removed % 4:
        return ()

    # Optimized objects store four-byte field slots followed by an eight-byte
    # optional-field presence mask. A schema can remove multiple non-adjacent
    # fields while shrinking by the same total number of bytes (``types``
    # removes two separate uint32 fields, for example). Learn both projections
    # from records shared by the source and destination rather than assuming a
    # single contiguous deletion.
    removed_chunks = removed // 4
    chunk_offsets = tuple(range(8, source_stride - 8, 4))
    if removed_chunks > 3 or removed_chunks > len(chunk_offsets):
        return ()
    shared = _verification_keys(
        tuple(sorted(set(root_records) & set(source_records))), 64
    )
    if not shared:
        return ()
    try:
        target_fixed = _fixed_records(target_payload, target_stride, shared)
        source_fixed = _fixed_records(source_payload, source_stride, shared)
    except (KeyError, ValueError, struct.error):
        return ()

    mask_ranked: list[tuple[int, int, tuple[int, ...]]] = []
    for bit_count in range(removed_chunks + 1):
        for mask_bits in combinations(range(64), bit_count):
            equal = 0
            for key in shared:
                target_tail = struct.unpack_from(
                    "<Q", target_fixed[key], target_stride - 8
                )[0]
                source_tail = struct.unpack_from(
                    "<Q", source_fixed[key], source_stride - 8
                )[0]
                equal += int(
                    _drop_bit_positions(source_tail, mask_bits) == target_tail
                )
            mask_ranked.append((-equal, bit_count, mask_bits))
    mask_ranked.sort(key=lambda item: (item[0], item[1], item[2]))
    best_mask_score = mask_ranked[0][0]
    mask_candidates = [
        bits for score, _count, bits in mask_ranked if score == best_mask_score
    ][:4]

    def transform_at(
        offsets: tuple[int, ...], mask_bits: tuple[int, ...]
    ) -> Callable[[int, bytes], bytes]:
        removed_offsets = set(offsets)

        def transform(_key: int, fixed: bytes) -> bytes:
            projected = bytearray(
                b"".join(
                    fixed[offset:offset + 4]
                    for offset in range(0, source_stride, 4)
                    if offset not in removed_offsets
                )
            )
            source_tail = struct.unpack_from(
                "<Q", fixed, source_stride - 8
            )[0]
            struct.pack_into(
                "<Q",
                projected,
                target_stride - 8,
                _drop_bit_positions(source_tail, mask_bits),
            )
            return bytes(projected)

        return transform

    ranked: list[tuple[int, int, FixedRecordTransform]] = []
    order = 0
    for offsets in combinations(chunk_offsets, removed_chunks):
        for mask_bits in mask_candidates:
            transform = transform_at(offsets, mask_bits)
            score = 0
            for key in shared:
                expected = target_fixed[key]
                projected = transform(key, source_fixed[key])
                score += sum(
                    left == right
                    for left, right in zip(expected[4:], projected[4:])
                )
            description = (
                f"drop {removed_chunks} fixed uint32 field slot(s) at offsets "
                f"{list(offsets)}"
            )
            if mask_bits:
                description += f" and presence-mask bits {list(mask_bits)}"
            ranked.append(
                (
                    -score,
                    order,
                    FixedRecordTransform(
                        description,
                        target_stride,
                        source_stride,
                        transform,
                    ),
                )
            )
            order += 1
    ranked.sort(key=lambda item: (item[0], item[1]))
    # Each candidate is proven through the destination native loader. Keep the
    # expensive oracle loop bounded after statistical layout ranking.
    return tuple(item[2] for item in ranked[:24])


def _resolve_fixed_record_transform(
    host: NativeLoaderHost,
    table_name: str,
    root_payload: bytes,
    source_payload: bytes,
    root_records: dict[int, object],
    source_records: dict[int, object],
    inserted: tuple[int, ...],
    work: Path,
    *,
    progress: Callable[[str], None] | None = None,
) -> tuple[FixedRecordTransform, int]:
    target_layout = infer_root_layout(root_payload, root_records)
    source_layout = infer_root_layout(source_payload, source_records)
    aligned = _aligned_record_transforms(
        root_payload, source_payload, root_records, source_records
    )
    if (
        target_layout.stride is not None
        and source_layout.stride is not None
        and int(target_layout.stride) > int(source_layout.stride)
    ):
        candidates = aligned + _widening_record_transforms(
            root_payload, source_payload, root_records, source_records
        )
    else:
        candidates = _shrinking_record_transforms(
            root_payload, source_payload, root_records, source_records
        ) + aligned
    estimated_probe_bytes = len(root_payload) + len(source_payload)
    # A probe embeds the complete donor graph and must calculate the cFSD
    # content hash over the resulting payload. For large roots that pure-
    # Python hash dominates each attempt and does not scale across threads.
    # The dynamic-programming alignment is learned from up to 256 shared rows
    # and has proven more reliable than the lower-confidence combinatorial
    # guesses. If it exists, try it once before the native-verified semantic
    # fallback; otherwise retain a small ranked heuristic sample.
    if estimated_probe_bytes >= LARGE_FIXED_LAYOUT_PROBE_BYTES:
        if aligned:
            candidates = aligned
        else:
            candidates = candidates[:LARGE_FIXED_LAYOUT_HEURISTIC_LIMIT]
    if not candidates:
        source_layout = infer_root_layout(source_payload, source_records)
        target_layout = infer_root_layout(root_payload, root_records)
        raise SemanticConversionError(
            "no safe fixed-record conversion is available for destination "
            f"stride {target_layout.stride} and source stride {source_layout.stride}"
        )

    probes = _verification_keys(inserted, 16)
    rebased_source = root_payload[:16] + source_payload[16:]
    def probe_candidate(number: int, candidate: FixedRecordTransform):
        path: Path | None = None
        try:
            payload = transplant_integer_records(
                root_payload,
                rebased_source,
                source_records,
                probes,
                existing_keys=root_records,
                target_records=root_records,
                target_stride=candidate.target_stride,
                record_transform=candidate.apply,
            ).payload
            path = _write_staged(
                work,
                Path("verify-layout")
                / f"{table_name}-{number:02}.fsdbinary",
                payload,
            )
            samples = _validate_native_merge(
                host,
                table_name,
                path,
                len(root_records) + len(probes),
                probes,
                expected_source_records=source_records,
            )
            return candidate, samples, None
        except (
            ClientMergeError,
            CrossBuildMigrationError,
            OSError,
            ValueError,
        ) as exc:
            return candidate, None, str(exc)
        finally:
            # Rejected dungeon candidates can exceed 50 MB each. Keeping every
            # oracle attempt until the whole merge finishes consumed gigabytes
            # without adding evidence beyond the captured failure string.
            if path is not None:
                path.unlink(missing_ok=True)

    # Native loader checks are isolated subprocesses. Two concurrent attempts
    # overlap their startup and traversal costs without multiplying the large
    # decoded-table footprint aggressively. Results are consumed in rank order
    # so candidate selection remains deterministic.
    worker_count = (
        1
        if estimated_probe_bytes >= LARGE_FIXED_LAYOUT_PROBE_BYTES
        else min(
            FIXED_LAYOUT_PROBE_WORKERS,
            len(candidates),
            os.cpu_count() or 1,
        )
    )
    if progress:
        progress(
            f"{table_name}: testing {len(candidates)} ranked fixed-record "
            f"layout(s) with {worker_count} parallel native loader(s)"
        )
    failures: list[str] = []
    with ThreadPoolExecutor(
        max_workers=worker_count,
        thread_name_prefix="elysian-layout",
    ) as executor:
        futures = [
            executor.submit(probe_candidate, number, candidate)
            for number, candidate in enumerate(candidates, 1)
        ]
        for number, future in enumerate(futures, 1):
            candidate, samples, error = future.result()
            if error is None:
                for pending in futures:
                    pending.cancel()
                return candidate, int(samples or 0)
            failures.append(f"{candidate.description}: {error}")
            if progress and (
                number == len(candidates) or number % worker_count == 0
            ):
                progress(
                    f"{table_name}: rejected {number}/{len(candidates)} "
                    "ranked fixed-record layout(s)"
                )
    raise SemanticConversionError(
        "destination fixed-record layout could not be resolved; "
        + " | ".join(failures[:3])
    )


def _load_exported_mapping(
    loader: DocumentLoader,
    export_path: Path,
    table_name: str,
    label: str,
) -> dict[int | str, object]:
    records, _projected, singleton = loader._apply_root_projection(
        table_name, load_jsonl_table(export_path)
    )
    if singleton:
        raise CrossBuildMigrationError(f"{label} root is a singleton object")
    return _keyed_mapping(records, label)


def _convert_integer_records(
    root_profile: BuildProfile,
    root_table,
    root_payload: bytes,
    root_records: dict[int | str, object],
    source_records: dict[int | str, object],
    inserted: tuple[int | str, ...],
    *,
    source_payload: bytes | None = None,
    root_export: Path,
    host: NativeLoaderHost,
    progress: Callable[[str], None] | None = None,
) -> tuple[bytes, int]:
    """Compile source-only rows into the destination table's native layout."""

    plans = plan_integer_record_conversions(
        root_records, source_records, inserted
    )
    mutation_count = sum(1 + len(plan.updates) for plan in plans)
    if progress:
        progress(
            f"{root_table.name}: destination-field plan contains "
            f"{len(plans)} row(s) and {mutation_count} native-proven mutation(s)"
        )
    integer_keyed = all(
        isinstance(key, int) and not isinstance(key, bool)
        for key in (*root_records, *source_records)
    )
    if integer_keyed and mutation_count > SEMANTIC_CONVERSION_MUTATION_LIMIT:
        return _convert_integer_records_from_templates(
            root_profile,
            root_table,
            root_payload,
            root_records,
            source_records,
            plans,
            source_payload=source_payload,
            root_export=root_export,
            host=host,
            progress=progress,
        )
    return _compile_integer_conversion_plans(
        root_profile,
        root_table,
        root_payload,
        root_records,
        plans,
        root_export=root_export,
        host=host,
        progress=progress,
    )


def _compile_integer_conversion_plans(
    root_profile: BuildProfile,
    root_table,
    root_payload: bytes,
    root_records: dict[int | str, object],
    plans,
    *,
    root_export: Path,
    host: NativeLoaderHost,
    progress: Callable[[str], None] | None = None,
) -> tuple[bytes, int]:
    documents = DocumentLoader(root_profile, root_export)
    encoder = GeneralCfsdDocumentEncoder(
        root_profile,
        documents=documents,
        native=host,
    )
    merged = copy.deepcopy(root_records)
    changes: list[FsdChange] = []
    ignored_paths = 0
    for plan in plans:
        # Insert a byte-for-byte destination-shaped template first. Subsequent
        # edits are applied by the target compiler and proven by its loader.
        changes.append(
            FsdChange(
                ChangeOperation.INSERT,
                plan.key,
                value=copy.deepcopy(plan.template),
            )
        )
        for path, value in plan.updates:
            changes.append(
                FsdChange(
                    ChangeOperation.UPDATE,
                    plan.key,
                    path,
                    copy.deepcopy(value),
                )
            )
        merged[plan.key] = copy.deepcopy(plan.projected)
        ignored_paths += len(plan.ignored_paths)

    source_sha = sha256_bytes(root_payload)
    document = FsdDocument(
        root_table.name,
        root_table.logical_path,
        source_sha,
        infer_table_schema(merged.values(), root_table.name),
        merged,
        FsdChangeSet(root_table.name, source_sha, changes),
    )
    try:
        return (
            encoder.compile(document, root_payload, progress=progress),
            ignored_paths,
        )
    except Exception as exc:
        raise SemanticConversionError(
            f"destination-layout conversion failed: {exc}"
        ) from exc


def _mapping_path(value: object, path: tuple[str | int, ...]) -> object:
    current = value
    for component in path:
        if isinstance(current, dict):
            if component not in current:
                raise KeyError(component)
            current = current[component]
        elif isinstance(current, list) and isinstance(component, int):
            current = current[component]
        else:
            raise KeyError(component)
    return current


def _fixed_uint32_path_offset(
    payload: bytes,
    stride: int,
    records: dict[int, object],
    path: tuple[str | int, ...],
) -> int | None:
    """Find one fixed uint32 slot that exactly represents a semantic path."""

    observations: list[tuple[int, int]] = []
    candidate_keys = _verification_keys(tuple(sorted(records)), 256)
    for key in candidate_keys:
        try:
            value = _mapping_path(records[key], path)
        except (KeyError, IndexError, TypeError):
            continue
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 0 <= value <= 0xFFFFFFFF
        ):
            return None
        observations.append((key, value))
        if len(observations) >= 128:
            break
    if (
        len(observations) < 3
        or len({value for _key, value in observations}) < 2
    ):
        return None
    try:
        fixed = _fixed_records(
            payload, stride, (key for key, _value in observations)
        )
    except (KeyError, ValueError, struct.error):
        return None
    candidates = []
    for offset in range(8, stride - 8, 4):
        if all(
            struct.unpack_from("<I", fixed[key], offset)[0] == value
            for key, value in observations
        ):
            candidates.append(offset)
    return candidates[0] if len(candidates) == 1 else None


def _fixed_float_path_storage(
    payload: bytes,
    stride: int,
    records: dict[int, object],
    path: tuple[str | int, ...],
) -> tuple[int, int] | None:
    """Find one fixed float32/float64 slot representing a semantic path."""

    observations: list[tuple[int, float]] = []
    for key in _verification_keys(tuple(sorted(records)), 256):
        try:
            value = _mapping_path(records[key], path)
        except (KeyError, IndexError, TypeError):
            continue
        if not isinstance(value, float) or not math.isfinite(value):
            return None
        observations.append((key, value))
        if len(observations) >= 128:
            break
    if (
        len(observations) < 3
        or len({value for _key, value in observations}) < 2
    ):
        return None
    try:
        fixed = _fixed_records(
            payload, stride, (key for key, _value in observations)
        )
    except (KeyError, ValueError, struct.error):
        return None
    candidates: list[tuple[int, int]] = []
    for width, format_code in ((4, "<f"), (8, "<d")):
        for offset in range(8, stride - 8 - width + 1, 4):
            if all(
                math.isclose(
                    struct.unpack_from(format_code, fixed[key], offset)[0],
                    value,
                    rel_tol=1e-6,
                    abs_tol=1e-6,
                )
                for key, value in observations
            ):
                candidates.append((offset, width))
    return candidates[0] if len(candidates) == 1 else None


def _fixed_boolean_path_bit(
    payload: bytes,
    stride: int,
    records: dict[int, object],
    path: tuple[str | int, ...],
) -> int | None:
    """Find one fixed-record bit whose shared-row signature is a 0/1 field."""

    observations: list[tuple[int, int]] = []
    for key in _verification_keys(tuple(sorted(records)), 512):
        try:
            value = _mapping_path(records[key], path)
        except (KeyError, IndexError, TypeError):
            continue
        if isinstance(value, bool):
            value = int(value)
        if not isinstance(value, int) or value not in (0, 1):
            return None
        observations.append((key, value))
    if len(observations) < 8 or len({value for _key, value in observations}) < 2:
        return None
    try:
        fixed = _fixed_records(
            payload, stride, (key for key, _value in observations)
        )
    except (KeyError, ValueError, struct.error):
        return None
    candidates = []
    # The final eight bytes are a relocatable nested-data pointer, never a
    # scalar field.  Excluding it prevents accidental matches against 0/1
    # values when a sampled table happens to use tiny nested offsets.
    for bit in range(64, (stride - 8) * 8):
        byte_offset, bit_offset = divmod(bit, 8)
        if all(
            ((fixed[key][byte_offset] >> bit_offset) & 1) == value
            for key, value in observations
        ):
            candidates.append(bit)
    return candidates[0] if len(candidates) == 1 else None


def _set_mapping_path(
    value: object, path: tuple[str | int, ...], replacement: object
) -> None:
    current = value
    for component in path[:-1]:
        if isinstance(current, dict):
            current = current[component]
        elif isinstance(current, list) and isinstance(component, int):
            current = current[component]
        else:
            raise KeyError(component)
    final = path[-1]
    if isinstance(current, dict):
        current[final] = replacement
    elif isinstance(current, list) and isinstance(final, int):
        current[final] = replacement
    else:
        raise KeyError(final)


def _learn_fixed_update_recipe(
    root_profile: BuildProfile,
    root_table,
    root_payload: bytes,
    root_records: dict[int, object],
    stride: int,
    template_key: int,
    path: tuple[str | int, ...],
    new_value: int,
    *,
    root_export: Path,
    host: NativeLoaderHost,
) -> tuple[tuple[int, int, int], ...] | None:
    """Ask the native-oracle compiler for one reusable fixed-byte bit recipe."""

    # Only the selected template is mutated. Copying the complete decoded
    # table for every learned recipe multiplies large-table memory and CPU by
    # the number of distinct old/new value pairs (dozens for ``types``).
    updated_records = dict(root_records)
    updated_template = copy.deepcopy(root_records[template_key])
    _set_mapping_path(updated_template, path, new_value)
    updated_records[template_key] = updated_template
    source_sha = sha256_bytes(root_payload)
    document = FsdDocument(
        root_table.name,
        root_table.logical_path,
        source_sha,
        infer_table_schema(updated_records.values(), root_table.name),
        updated_records,
        FsdChangeSet(
            root_table.name,
            source_sha,
            [
                FsdChange(
                    ChangeOperation.UPDATE,
                    template_key,
                    path,
                    new_value,
                )
            ],
        ),
    )
    encoder = GeneralCfsdDocumentEncoder(
        root_profile,
        documents=DocumentLoader(root_profile, root_export),
        native=host,
    )
    try:
        compiled = encoder.compile(document, root_payload)
        before = _fixed_record(root_payload, stride, template_key)
        after = _fixed_record(compiled, stride, template_key)
    except Exception:
        return None
    changed = [
        offset
        for offset, (left, right) in enumerate(zip(before, after))
        if left != right
    ]
    if not changed or len(changed) > 8 or any(
        offset < 8 or offset >= stride for offset in changed
    ):
        return None
    return tuple(
        (
            offset,
            after[offset] & ~before[offset],
            before[offset] & ~after[offset],
        )
        for offset in changed
    )


def _unavoidable_native_conversion_work(plans) -> tuple[int, int]:
    """Count plans that fixed-scalar bulk conversion can never represent.

    The template fast path can rewrite only finite numeric leaves. Strings and
    containers require the native-oracle compiler even if every numeric offset
    is learned successfully. Count that lower bound before learning expensive
    per-value recipes so an over-limit conversion fails promptly instead of
    appearing to hang for several minutes before reaching the same result.
    """

    native_plans = [
        plan
        for plan in plans
        if any(
            not (
                (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and 0 <= value <= 0xFFFFFFFF
                )
                or (isinstance(value, float) and math.isfinite(value))
            )
            for _path, value in plan.updates
        )
    ]
    return (
        len(native_plans),
        sum(1 + len(plan.updates) for plan in native_plans),
    )


def _convert_integer_records_from_templates(
    root_profile: BuildProfile,
    root_table,
    root_payload: bytes,
    root_records: dict[int, object],
    source_records: dict[int, object],
    plans,
    *,
    source_payload: bytes | None,
    root_export: Path,
    host: NativeLoaderHost,
    progress: Callable[[str], None] | None = None,
) -> tuple[bytes, int]:
    """Scale semantic conversion by bulk-cloning proven destination templates."""

    layout = infer_root_layout(root_payload, root_records)
    if layout.stride is None or layout.key_kind != "integer":
        raise SemanticConversionError(
            "bulk destination-template conversion requires a fixed integer root"
        )
    stride = int(layout.stride)
    mutation_count = sum(1 + len(plan.updates) for plan in plans)
    native_plan_count, unavoidable_native_mutations = (
        _unavoidable_native_conversion_work(plans)
    )
    if unavoidable_native_mutations > SEMANTIC_CONVERSION_MUTATION_LIMIT:
        raise SemanticConversionError(
            f"semantic fallback needs {mutation_count} native-proven mutations; "
            f"the safe limit is {SEMANTIC_CONVERSION_MUTATION_LIMIT}, and "
            f"{unavoidable_native_mutations} mutation(s) across "
            f"{native_plan_count} row(s) contain string, container, or "
            "unsupported scalar updates that cannot use fixed-scalar bulk "
            "conversion"
        )
    if progress:
        progress(
            f"{root_table.name}: learning reusable fixed-field recipes for "
            f"{len(plans) - native_plan_count} bulk-convertible row(s)"
        )
    update_paths = {
        path
        for plan in plans
        for path, value in plan.updates
        if isinstance(value, int)
        and not isinstance(value, bool)
        and 0 <= value <= 0xFFFFFFFF
    }
    float_paths = {
        path
        for plan in plans
        for path, value in plan.updates
        if isinstance(value, float) and math.isfinite(value)
    }
    offsets = {
        path: _fixed_uint32_path_offset(root_payload, stride, root_records, path)
        for path in update_paths
    }
    bit_offsets = {
        path: _fixed_boolean_path_bit(root_payload, stride, root_records, path)
        for path in update_paths
        if offsets.get(path) is None
    }
    float_storage = {
        path: _fixed_float_path_storage(root_payload, stride, root_records, path)
        for path in float_paths
    }
    if source_payload is not None:
        source_layout = infer_root_layout(source_payload, source_records)
        if source_layout.stride is not None:
            source_stride = int(source_layout.stride)
            source_offsets = {
                path: _fixed_uint32_path_offset(
                    source_payload, source_stride, source_records, path
                )
                for path in update_paths
            }
            shifts = [
                int(offsets[path]) - int(source_offset)
                for path, source_offset in source_offsets.items()
                if source_offset is not None and offsets.get(path) is not None
            ]
            if shifts:
                shift = max(set(shifts), key=lambda value: (shifts.count(value), -abs(value)))
                if shifts.count(shift) >= 3:
                    for path, source_offset in source_offsets.items():
                        candidate = (
                            None
                            if source_offset is None
                            else int(source_offset) + shift
                        )
                        if (
                            offsets.get(path) is None
                            and candidate is not None
                            and 8 <= candidate <= stride - 12
                        ):
                            offsets[path] = candidate
            source_bit_offsets = {
                path: _fixed_boolean_path_bit(
                    source_payload, source_stride, source_records, path
                )
                for path in update_paths
                if offsets.get(path) is None
            }
            bit_shifts = [
                int(bit_offsets[path]) - int(source_bit)
                for path, source_bit in source_bit_offsets.items()
                if source_bit is not None and bit_offsets.get(path) is not None
            ]
            if bit_shifts:
                bit_shift = max(
                    set(bit_shifts),
                    key=lambda value: (bit_shifts.count(value), -abs(value)),
                )
                if bit_shifts.count(bit_shift) >= 2:
                    for path, source_bit in source_bit_offsets.items():
                        candidate = (
                            None
                            if source_bit is None
                            else int(source_bit) + bit_shift
                        )
                        if (
                            offsets.get(path) is None
                            and bit_offsets.get(path) is None
                            and candidate is not None
                            and 64 <= candidate < (stride - 8) * 8
                        ):
                            bit_offsets[path] = candidate

    # Determine root-key mirror fields in one pass over the mutations.  The
    # former path-first comprehension rescanned every plan for every path;
    # typeDogma can carry hundreds of thousands of updates across many indexed
    # list paths, making that classification quadratic.
    key_paths = {
        path
        for path in update_paths
        if offsets.get(path) is None and bit_offsets.get(path) is None
    }
    for plan in plans:
        for path, value in plan.updates:
            if path not in key_paths:
                continue
            if not (
                isinstance(value, int)
                and not isinstance(value, bool)
                and value == plan.key
                and _mapping_path(plan.template, path) == plan.template_key
            ):
                key_paths.discard(path)

    recipes: dict[
        tuple[tuple[str | int, ...], int, int],
        tuple[tuple[int, int, int], ...] | None,
    ] = {}
    for plan in plans:
        for path, value in plan.updates:
            if (
                offsets.get(path) is not None
                or bit_offsets.get(path) is not None
                or float_storage.get(path) is not None
                or path in key_paths
            ):
                continue
            try:
                old_value = _mapping_path(plan.template, path)
            except (KeyError, IndexError, TypeError):
                continue
            if (
                isinstance(old_value, bool)
                or not isinstance(old_value, int)
                or not 0 <= old_value <= 0xFFFFFFFF
                or isinstance(value, bool)
                or not isinstance(value, int)
                or not 0 <= value <= 0xFFFFFFFF
            ):
                continue
            recipe_key = (path, old_value, value)
            if recipe_key not in recipes:
                recipes[recipe_key] = _learn_fixed_update_recipe(
                    root_profile,
                    root_table,
                    root_payload,
                    root_records,
                    stride,
                    plan.template_key,
                    path,
                    value,
                    root_export=root_export,
                    host=host,
                )

    fast = []
    slow = []
    for plan in plans:
        if all(
            (
                isinstance(value, int)
                and not isinstance(value, bool)
                and 0 <= value <= 0xFFFFFFFF
                and (
                    path in key_paths
                    or offsets.get(path) is not None
                    or bit_offsets.get(path) is not None
                    or recipes.get(
                        (path, int(_mapping_path(plan.template, path)), int(value))
                    )
                    is not None
                )
            )
            or (
                isinstance(value, float)
                and math.isfinite(value)
                and float_storage.get(path) is not None
            )
            for path, value in plan.updates
        ):
            fast.append(plan)
        else:
            slow.append(plan)
    slow_mutations = sum(1 + len(plan.updates) for plan in slow)
    if not fast or slow_mutations > SEMANTIC_CONVERSION_MUTATION_LIMIT:
        mutation_count = sum(1 + len(plan.updates) for plan in plans)
        raise SemanticConversionError(
            f"semantic fallback needs {mutation_count} native-proven mutations; "
            f"the safe limit is {SEMANTIC_CONVERSION_MUTATION_LIMIT}, and "
            "the excess mutations could not be reduced to unique fixed scalar fields"
        )

    payload = root_payload
    working_records = dict(root_records)
    ignored_paths = 0
    if slow:
        payload, slow_ignored = _compile_integer_conversion_plans(
            root_profile,
            root_table,
            payload,
            working_records,
            tuple(slow),
            root_export=root_export,
            host=host,
            progress=progress,
        )
        ignored_paths += slow_ignored
        working_records.update(
            (plan.key, copy.deepcopy(plan.projected)) for plan in slow
        )

    source_keys = tuple(plan.template_key for plan in fast)
    target_keys = tuple(plan.key for plan in fast)
    plan_by_key = {plan.key: plan for plan in fast}

    def transform(_source_key: int, target_key: int, fixed: bytes) -> bytes:
        converted = bytearray(fixed)
        plan = plan_by_key[target_key]
        for path, value in plan.updates:
            if path in key_paths:
                continue
            offset = offsets.get(path)
            if offset is not None:
                struct.pack_into("<I", converted, int(offset), int(value))
                continue
            bit = bit_offsets.get(path)
            if bit is not None:
                byte_offset, bit_offset = divmod(bit, 8)
                mask = 1 << bit_offset
                converted[byte_offset] = (
                    converted[byte_offset] | mask
                    if int(value)
                    else converted[byte_offset] & (~mask & 0xFF)
                )
                continue
            float_slot = float_storage.get(path)
            if float_slot is not None:
                float_offset, width = float_slot
                struct.pack_into(
                    "<f" if width == 4 else "<d",
                    converted,
                    int(float_offset),
                    float(value),
                )
                continue
            old_value = int(_mapping_path(plan.template, path))
            recipe = recipes[(path, old_value, int(value))]
            for byte_offset, set_bits, clear_bits in recipe or ():
                converted[byte_offset] = (
                    converted[byte_offset] | set_bits
                ) & (~clear_bits & 0xFF)
        return bytes(converted)

    protected = set()
    for value in root_records.values():
        protected.update(_nested_mapping_keys(value))
        protected.update(_nested_integer_values(value))
    protected_strings = {
        encoded
        for value in root_records.values()
        for encoded in _nested_string_values(value)
    }
    record_values: dict[int, set[int]] = {}
    record_vectors: dict[int, set[int]] = {}
    for plan in fast:
        record_values[plan.key] = _nested_integer_values(plan.projected)
        record_vectors.setdefault(plan.template_key, set()).update(
            _nested_vector_lengths(plan.template)
        )
    payload = transplant_integer_records_bulk(
        payload,
        root_payload,
        source_keys,
        stride,
        protected_values=protected,
        record_request_protected_values=record_values,
        protected_strings=protected_strings,
        record_vector_lengths=record_vectors,
        table_vector_lengths={
            length
            for value in root_records.values()
            for length in _nested_vector_lengths(value)
        },
        source_stride=stride,
        requested_target_keys=target_keys,
        record_request_transform=transform,
    )
    ignored_paths += sum(len(plan.ignored_paths) for plan in fast)
    return payload, ignored_paths


def _write_staged(root: Path, relative: Path, payload: bytes) -> Path:
    destination = root / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)
    return destination


def _prepare_bundle(
    root_profile: BuildProfile,
    source_profile: BuildProfile,
    destination: Path,
    replacements: dict[str, tuple[ResourceRecord, bytes]],
    asset_imports: dict[str, ResourceAssetImport],
    report: ClientMergeReport,
    *,
    server_root: Path,
    additional_index_files: dict[Path, bytes] | None = None,
    progress_detail: Callable[[str, int, int], None] | None = None,
) -> PreparedFsdBundle:
    index = ResourceIndex.load(root_profile.tq_root)
    resource_records: dict[str, ResourceRecord] = {}
    artifacts: list[StagedArtifact] = []
    manifest_artifacts: list[BundleArtifact] = []
    emitted_targets: dict[str, str] = {}

    sorted_replacements = sorted(replacements.items())
    if progress_detail and sorted_replacements:
        progress_detail("Staging merged FSD resources", 0, len(sorted_replacements))
    for position, (logical_path, (record, payload)) in enumerate(
        sorted_replacements, 1
    ):
        resource_records[logical_path] = record
        target = root_profile.resfiles_root / Path(record.hashed_path)
        target_key_value = str(target.resolve()).casefold()
        replacement_sha = sha256_bytes(payload)
        prior_sha = emitted_targets.get(target_key_value)
        if prior_sha is not None:
            if prior_sha != replacement_sha:
                raise ClientMergeError(
                    f"Two merge outputs target the same cache file with different "
                    f"bytes: {target}"
                )
            continue
        emitted_targets[target_key_value] = replacement_sha
        staged = _write_staged(
            destination,
            Path("client") / "ResFiles" / Path(record.hashed_path),
            payload,
        )
        artifacts.append(
            StagedArtifact(
                f"client-resource:{logical_path}",
                target,
                staged,
                replacement_sha,
                "client",
            )
        )
        original = index.require(logical_path)
        artifacts_original = sha256_file(target) if target.is_file() else None
        manifest_artifacts.append(
            BundleArtifact(
                f"client-resource:{logical_path}",
                str(target),
                "client",
                artifacts_original,
                replacement_sha,
                created_payload=not target.exists(),
                logical_original_sha256=sha256_file(index.physical_path(original)),
            )
        )
        if progress_detail:
            progress_detail(
                "Staging merged FSD resources",
                position,
                len(sorted_replacements),
            )

    sorted_assets = sorted(asset_imports.items())
    if progress_detail and sorted_assets:
        progress_detail("Copying resource cache", 0, len(sorted_assets))
    for position, (logical_path, asset) in enumerate(sorted_assets, 1):
        record = asset.record
        resource_records[logical_path] = record
        target = _safe_cache_path(index, record)
        target_key_value = str(target).casefold()
        prior_sha = emitted_targets.get(target_key_value)
        if prior_sha is not None:
            if prior_sha != asset.sha256:
                raise ClientMergeError(
                    f"Two merge outputs target the same cache file with different "
                    f"bytes: {target}"
                )
            if progress_detail and (
                position == len(sorted_assets) or position % 25 == 0
            ):
                progress_detail(
                    "Copying resource cache", position, len(sorted_assets)
                )
            continue
        emitted_targets[target_key_value] = asset.sha256
        staged = destination / "client" / "ResFiles" / Path(record.hashed_path)
        staged.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(asset.source_path, staged)
        if sha256_file(staged) != asset.sha256:
            raise ClientMergeError(
                f"Source cache asset changed while staging: {logical_path}"
            )
        artifacts.append(
            StagedArtifact(
                f"client-resource:{logical_path}",
                target,
                staged,
                asset.sha256,
                "client",
            )
        )
        manifest_artifacts.append(
            BundleArtifact(
                f"client-resource:{logical_path}",
                str(target),
                "client",
                sha256_file(target) if target.is_file() else None,
                asset.sha256,
                created_payload=not target.exists(),
            )
        )
        if progress_detail and (
            position == len(sorted_assets) or position == 1 or position % 25 == 0
        ):
            progress_detail(
                "Copying resource cache", position, len(sorted_assets)
            )

    # Auxiliary-only bundles (for example a verified code.ccp conversion) do
    # not need to restage otherwise unchanged resource indexes.
    index_payloads = (
        index.render_updated_files(resource_records) if resource_records else {}
    )
    for target, payload in (additional_index_files or {}).items():
        resolved = Path(target).resolve()
        if resolved in index_payloads:
            raise ClientMergeError(f"Two merge stages produced the same index file: {resolved}")
        if resolved.parent != root_profile.tq_root.resolve():
            raise ClientMergeError(f"Auxiliary index file is outside the target client: {resolved}")
        index_payloads[resolved] = payload
    for target, payload in index_payloads.items():
        staged = _write_staged(
            destination, Path("client") / root_profile.tq_root.name / target.name, payload
        )
        digest = sha256_file(staged)
        artifacts.append(
            StagedArtifact(
                f"client-index:{target.name}", target, staged, digest, "client", True
            )
        )
        manifest_artifacts.append(
            BundleArtifact(
                f"client-index:{target.name}",
                str(target),
                "client",
                sha256_file(target) if target.is_file() else None,
                digest,
                created_payload=not target.exists(),
                index_file=True,
            )
        )

    client_root = root_profile.tq_root.resolve()
    manifest_inputs: dict[str, tuple[bytes, bool]] = {}
    for target, payload in index_payloads.items():
        relative = Path(target).resolve().relative_to(client_root)
        relative_name = PurePosixPath(*relative.parts).as_posix()
        folded_relative = relative_name.casefold()
        candidate_names = [
            f"app:/{relative_name}",
            f"root:/{relative_name}",
        ]
        if relative.parts and relative.parts[0].casefold() == "bin64":
            candidate_names.append(
                f"bin:/{PurePosixPath(*relative.parts[1:]).as_posix()}"
            )
        required_name = (
            "app:/resfileindex.txt"
            if folded_relative == "resfileindex.txt"
            else "root:/code.ccp"
            if folded_relative == "code.ccp"
            else None
        )
        for candidate in candidate_names:
            key_name = candidate.casefold()
            manifest_inputs[key_name] = (
                payload,
                candidate.casefold() == required_name,
            )

    manifest_original_sha256 = None
    manifest_required = any(required for _payload, required in manifest_inputs.values())
    manifest_target = root_profile.tq_root / "manifest.dat"
    if manifest_inputs and (manifest_target.is_file() or manifest_required):
        if not manifest_target.is_file():
            raise ClientMergeError(
                f"The target client has no manifest.dat beside its indexed files: "
                f"{manifest_target}"
            )
        manifest_original = manifest_target.read_bytes()
        try:
            manifest_payload = manifest_original
            matched_entries = 0
            for entry_name, (payload, required) in sorted(manifest_inputs.items()):
                update = update_manifest_file_digest(
                    manifest_payload,
                    entry_name,
                    payload,
                    required=required,
                )
                if update is not None:
                    manifest_payload = update.payload
                    matched_entries += 1
        except ClientManifestError as exc:
            raise ClientMergeError(
                f"Could not update manifest.dat for the staged client files: {exc}"
            ) from exc
        if matched_entries:
            manifest_staged = _write_staged(
                destination,
                Path("client") / root_profile.tq_root.name / "manifest.dat",
                manifest_payload,
            )
            manifest_digest = sha256_file(manifest_staged)
            manifest_original_sha256 = sha256_file(manifest_target)
            artifacts.append(
                StagedArtifact(
                    "client-manifest:manifest.dat",
                    manifest_target,
                    manifest_staged,
                    manifest_digest,
                    "client",
                )
            )
            manifest_artifacts.append(
                BundleArtifact(
                    "client-manifest:manifest.dat",
                    str(manifest_target),
                    "client",
                    manifest_original_sha256,
                    manifest_digest,
                )
            )

    key = target_key(server_root)
    project_id = f"client-merge-{uuid.uuid4().hex}"
    manifest = BundleManifest(
        bundle_id=uuid.uuid4().hex,
        application=APPLICATION_NAME,
        project_id=project_id,
        target_key=key,
        build=root_profile.build,
        build_fingerprints={
            "rootIndexSha256": sha256_file(root_profile.resource_index_path),
            "sourceIndexSha256": sha256_file(source_profile.resource_index_path),
            "sourceBuild": str(source_profile.build),
            **(
                {"rootManifestSha256": manifest_original_sha256}
                if manifest_original_sha256 is not None
                else {}
            ),
        },
        allocated_ids={
            f"{table}:{source}": stored
            for table, mapping in report.fsd_id_migrations.items()
            for source, stored in mapping.items()
        },
        dependencies=sorted(
            item.name for item in report.tables if item.state == "merged"
        ),
        artifacts=manifest_artifacts,
        required_restarts=["game-client"],
    )
    manifest_path = destination / "manifest.json"
    atomic_write_json(manifest_path, manifest.to_dict())
    return PreparedFsdBundle(destination, manifest, artifacts, manifest_path)


def prepare_client_merge(
    root_profile: BuildProfile,
    source_profile: BuildProfile,
    destination: Path,
    *,
    table_names: Iterable[str] | None = None,
    id_migrations: Mapping[str, Mapping[int, int]] | None = None,
    root_python: Path | None = None,
    source_python: Path | None = None,
    server_root: Path | None = None,
    progress: Callable[[str], None] | None = None,
    progress_detail: Callable[[str, int, int], None] | None = None,
    resource_transform: ResourceAssetTransform | None = None,
    localization_transform: bool = False,
    defer_resource_operations: bool = False,
    include_resource_assets: bool = True,
    migrate_conflicting_ids: bool = False,
    compare_matching_values: bool = False,
) -> PreparedClientMerge:
    """Build and natively verify a root-wins union of two client FSD sets."""

    destination = Path(destination).resolve()
    if destination.exists():
        raise FileExistsError(f"Merge staging directory already exists: {destination}")
    if root_profile.tq_root.resolve() == source_profile.tq_root.resolve():
        raise ClientMergeError("Root and source resolve to the same client build")
    if root_profile.compatibility != CompatibilityState.SUPPORTED:
        raise ClientMergeError(
            f"Root build {root_profile.build} is not supported for writes: "
            + "; ".join(root_profile.diagnostics[:10])
        )

    candidates, skipped = classify_tables(root_profile, source_profile, table_names)
    migrations = _resolve_fsd_id_migrations(candidates, id_migrations)
    root_index = ResourceIndex.load(root_profile.tq_root)
    source_index = ResourceIndex.load(source_profile.tq_root)
    if include_resource_assets:
        asset_candidates, asset_report = classify_resource_assets(
            root_index, source_index
        )
    else:
        asset_candidates, asset_report = [], ResourceAssetMergeReport()
    report = ClientMergeReport(
        root_profile.build,
        root_profile.app_name,
        str(root_profile.tq_root),
        source_profile.build,
        source_profile.app_name,
        str(source_profile.tq_root),
        tables=skipped,
        resource_assets=asset_report,
        fsd_id_migrations={
            table: dict(mapping) for table, mapping in migrations.items()
        },
        migrate_conflicting_ids=migrate_conflicting_ids,
        compare_matching_values=compare_matching_values,
    )
    if not candidates and not asset_candidates and resource_transform is None:
        raise ClientMergeError(
            "The clients have no selected FSD tables that both native loaders can "
            "decode and no cached source-only assets to import"
        )

    destination.mkdir(parents=True)
    work = destination / ".work"
    root_export = work / "root-export"
    source_export = work / "source-export"
    root_export.mkdir(parents=True)
    source_export.mkdir(parents=True)
    names = [root_table.name for root_table, _ in candidates]
    if candidates:
        if progress:
            progress(
                f"Exporting {len(names)} destination tables through native loaders"
            )
        if progress_detail:
            progress_detail("Exporting target FSD", 0, len(names))
        export_client_tables(
            root_profile,
            names,
            destination=root_export,
            python_executable=root_python,
            progress=(
                lambda current, total, _name: progress_detail(
                    "Exporting target FSD", current, total
                )
            ) if progress_detail else None,
        )
        if progress_detail:
            progress_detail("Exporting target FSD", len(names), len(names))
        if progress:
            progress(f"Exporting {len(names)} source tables through native loaders")
        if progress_detail:
            progress_detail("Exporting source FSD", 0, len(names))
        export_client_tables(
            source_profile,
            [source_table.name for _, source_table in candidates],
            destination=source_export,
            python_executable=source_python,
            progress=(
                lambda current, total, _name: progress_detail(
                    "Exporting source FSD", current, total
                )
            ) if progress_detail else None,
        )
        if progress_detail:
            progress_detail("Exporting source FSD", len(names), len(names))

    host = NativeLoaderHost(root_profile, python_executable=root_python)
    root_documents = DocumentLoader(root_profile, root_export)
    source_documents = DocumentLoader(source_profile, source_export)
    load_errors: dict[str, Exception] = {}
    if migrate_conflicting_ids:
        table_keys: dict[str, tuple[set[int], set[int]]] = {}
        for root_table, source_table in candidates:
            canonical = root_table.name.casefold()
            try:
                root_records = _load_exported_mapping(
                    root_documents,
                    root_export / f"{root_table.name}.jsonl",
                    root_table.name,
                    "root",
                )
                source_records = _load_exported_mapping(
                    source_documents,
                    source_export / f"{source_table.name}.jsonl",
                    source_table.name,
                    "source",
                )
                if _mapping_key_kind(root_records, source_records) == "integer":
                    table_keys[canonical] = (
                        set(root_records),
                        set(source_records),
                    )
                elif migrations.get(canonical):
                    raise CrossBuildMigrationError(
                        f"{root_table.name} is string-keyed and cannot use FSD ID migrations"
                    )
                del root_records, source_records
            except (CrossBuildMigrationError, OSError, ValueError) as exc:
                load_errors[canonical] = exc
        migrations = _allocate_conflicting_id_migrations(
            table_keys,
            migrations,
        )
        report.fsd_id_migrations = {
            table: dict(mapping) for table, mapping in migrations.items()
        }
    replacements: dict[str, tuple[ResourceRecord, bytes]] = {}
    review_entries: dict[str, tuple[ImportedFsdEntry, ...]] = {}
    review_source_values: dict[str, dict[Any, object]] = {}
    try:
        if progress_detail and candidates:
            progress_detail("Merging and verifying FSD tables", 0, len(candidates))
        for position, (root_table, source_table) in enumerate(candidates, 1):
            if progress_detail:
                progress_detail(
                    "Merging and verifying FSD tables",
                    position - 1,
                    len(candidates),
                )
            if progress:
                progress(f"[{position:03}/{len(candidates):03}] {root_table.name}")
            try:
                canonical = root_table.name.casefold()
                if canonical in load_errors:
                    raise load_errors[canonical]
                root_records = _load_exported_mapping(
                    root_documents,
                    root_export / f"{root_table.name}.jsonl",
                    root_table.name,
                    "root",
                )
                source_records = _load_exported_mapping(
                    source_documents,
                    source_export / f"{source_table.name}.jsonl",
                    source_table.name,
                    "source",
                )
                integer_keyed = (
                    _mapping_key_kind(root_records, source_records) == "integer"
                )
            except (CrossBuildMigrationError, OSError, ValueError) as exc:
                report.tables.append(
                    TableMergeReport(
                        root_table.name,
                        root_table.logical_path,
                        root_table.schema_fingerprint,
                        "unsupported-root",
                        reason=str(exc),
                    )
                )
                continue
            root_keys = set(root_records)
            source_keys = set(source_records)
            root_key_map = (
                _root_id_migrations(root_table.name, source_keys, migrations)
                if integer_keyed
                else {}
            )
            if integer_keyed:
                _validate_stored_id_migrations(
                    root_table.name, root_keys, source_keys, root_key_map
                )
            source_origins = tuple(
                sorted((source_keys - root_keys) | set(root_key_map))
            )
            inserted = tuple(
                sorted(root_key_map.get(key, key) for key in source_origins)
            )
            if len(inserted) != len(set(inserted)):
                raise ClientMergeError(
                    f"FSD ID migrations produce duplicate stored keys in "
                    f"{root_table.name}"
                )
            desired_source_records = (
                {
                    key: _remap_table_record(
                        root_table.name, source_records[key], migrations
                    )
                    for key in source_origins
                }
                if migrations
                else {
                    # Reference remapping recursively rebuilds each decoded
                    # graph. With no migration plan that work is a no-op and
                    # can duplicate large tables such as dungeons in memory.
                    key: source_records[key]
                    for key in source_origins
                }
            )
            expected_records = {
                root_key_map.get(key, key): desired_source_records[key]
                for key in source_origins
            }
            semantic_source_records = _semantic_conversion_records(
                root_records,
                source_records,
                expected_records,
            )
            changed_references = tuple(
                (
                    root_key_map.get(key, key),
                    source_records[key],
                    desired_source_records[key],
                )
                for key in source_origins
                if source_records[key] != desired_source_records[key]
            )
            matching_ids = source_keys & root_keys
            conflicts = len(matching_ids - set(root_key_map))
            matching_compared, matching_equal, matching_different = (
                _matching_id_value_counts(
                    root_records,
                    source_records,
                    compare_matching_values,
                )
            )
            base = TableMergeReport(
                root_table.name,
                root_table.logical_path,
                root_table.schema_fingerprint,
                "unchanged",
                root_rows=len(root_records),
                source_rows=len(source_records),
                source_only_rows=len(source_origins),
                migrated_rows=len(root_key_map),
                conflicting_rows=conflicts,
                matching_id_compared_rows=matching_compared,
                matching_id_equal_rows=matching_equal,
                matching_id_different_rows=matching_different,
            )
            if not source_origins:
                base.reason = "the source has no keys absent from the root"
                if base.matching_id_compared_rows:
                    base.reason += (
                        f"; compared {base.matching_id_compared_rows} matching ID value(s): "
                        f"{base.matching_id_equal_rows} equal, "
                        f"{base.matching_id_different_rows} different"
                    )
                report.tables.append(base)
                continue

            # Verify index hashes before any source bytes participate in a merge.
            root_payload = root_index.read(root_table.logical_path)
            source_payload = source_index.read(source_table.logical_path)
            same_schema = (
                root_table.schema_fingerprint.casefold()
                == source_table.schema_fingerprint.casefold()
            )
            try:
                ignored_paths = 0
                conversion_method = "exact"
                already_verified = False
                if not integer_keyed:
                    if progress:
                        progress(
                            f"{root_table.name}: converting string-keyed source rows "
                            "through the destination compiler"
                        )
                    merged_payload, ignored_paths = _convert_integer_records(
                        root_profile,
                        root_table,
                        root_payload,
                        root_records,
                        semantic_source_records,
                        inserted,
                        source_payload=None,
                        root_export=root_export,
                        host=host,
                        progress=progress,
                    )
                    conversion_method = "string-keyed destination-field projection"
                elif same_schema:
                    merged_payload = transplant_integer_records(
                        root_payload,
                        source_payload,
                        source_records,
                        source_origins,
                        existing_keys=root_keys,
                        key_map=root_key_map,
                    ).payload
                else:
                    if progress:
                        progress(
                            f"{root_table.name}: converting source fingerprint "
                            f"{source_table.schema_fingerprint} to "
                            f"{root_table.schema_fingerprint}"
                        )
                    try:
                        rebased_source = (
                            root_payload[:16] + source_payload[16:]
                        )
                        root_layout = infer_root_layout(
                            root_payload, root_records
                        )
                        source_layout = infer_root_layout(
                            source_payload, source_records
                        )
                        if root_layout.stride == source_layout.stride:
                            merged_payload = transplant_integer_records(
                                root_payload,
                                rebased_source,
                                source_records,
                                source_origins,
                                existing_keys=root_keys,
                                key_map=root_key_map,
                            ).payload
                            conversion_method = "bulk fingerprint rebase"
                        else:
                            if progress:
                                progress(
                                    f"{root_table.name}: resolving fixed-record "
                                    f"stride {source_layout.stride} -> "
                                    f"{root_layout.stride}"
                                )
                            fixed, _probe_samples = (
                                _resolve_fixed_record_transform(
                                    host,
                                    root_table.name,
                                    root_payload,
                                    source_payload,
                                    root_records,
                                    source_records,
                                    source_origins,
                                    work,
                                    progress=progress,
                                )
                            )
                            merged_payload = transplant_integer_records(
                                root_payload,
                                rebased_source,
                                source_records,
                                source_origins,
                                existing_keys=root_keys,
                                target_records=root_records,
                                target_stride=fixed.target_stride,
                                record_transform=fixed.apply,
                                key_map=root_key_map,
                            ).payload
                            conversion_method = (
                                "fixed-record destination conversion "
                                f"({fixed.description})"
                            )
                        if changed_references:
                            general = GeneralCfsdDocumentEncoder(
                                root_profile,
                                documents=root_documents,
                                native=host,
                            )
                            merged_payload, base.rewritten_references = (
                                _patch_migrated_references(
                                    general,
                                    root_table.name,
                                    merged_payload,
                                    root_payload,
                                    root_records,
                                    changed_references,
                                    migrations,
                                )
                            )
                        verify_path = _write_staged(
                            work,
                            Path("verify") / f"{root_table.name}.fsdbinary",
                            merged_payload,
                        )
                        base.verification_samples = _validate_native_candidate(
                            host,
                            root_profile,
                            root_table.name,
                            verify_path,
                            len(root_records) + len(inserted),
                            inserted,
                            expected_source_records=_verification_expected_records(
                                expected_records,
                                compare_matching_values,
                                required=bool(root_key_map or changed_references),
                            ),
                            python_executable=root_python,
                            work=work,
                        )
                        already_verified = True
                    except (
                        ClientMergeError,
                        CrossBuildMigrationError,
                        GeneralCompilerError,
                        SemanticConversionError,
                        OSError,
                        ValueError,
                    ) as bulk_exc:
                        if progress:
                            progress(
                                f"{root_table.name}: bulk rebase was rejected; "
                                "trying destination-field conversion"
                            )
                        try:
                            merged_payload, ignored_paths = _convert_integer_records(
                                root_profile,
                                root_table,
                                root_payload,
                                root_records,
                                semantic_source_records,
                                inserted,
                                source_payload=(
                                    None
                                    if root_key_map or changed_references
                                    else source_payload
                                ),
                                root_export=root_export,
                                host=host,
                                progress=progress,
                            )
                            conversion_method = "destination-field projection"
                        except SemanticConversionError as semantic_exc:
                            raise SemanticConversionError(
                                f"bulk fingerprint rebase was rejected ({bulk_exc}); "
                                f"semantic fallback was rejected ({semantic_exc})"
                            ) from semantic_exc
                if integer_keyed and same_schema and changed_references:
                    general = GeneralCfsdDocumentEncoder(
                        root_profile,
                        documents=root_documents,
                        native=host,
                    )
                    merged_payload, base.rewritten_references = (
                        _patch_migrated_references(
                            general,
                            root_table.name,
                            merged_payload,
                            root_payload,
                            root_records,
                            changed_references,
                            migrations,
                        )
                    )
                if not already_verified:
                    verify_path = _write_staged(
                        work,
                        Path("verify") / f"{root_table.name}.fsdbinary",
                        merged_payload,
                    )
                    expected_for_validation = (
                        expected_records
                        if same_schema
                        else _verification_expected_records(
                            expected_records,
                            compare_matching_values,
                            required=bool(root_key_map or changed_references),
                        )
                    )
                    try:
                        base.verification_samples = _validate_native_candidate(
                            host,
                            root_profile,
                            root_table.name,
                            verify_path,
                            len(root_records) + len(inserted),
                            inserted,
                            expected_source_records=expected_for_validation,
                            python_executable=root_python,
                            work=work,
                        )
                    except ClientMergeError as exact_exc:
                        if not same_schema or conversion_method != "exact":
                            raise
                        if progress:
                            progress(
                                f"{root_table.name}: exact transplant was rejected; "
                                "trying destination-field conversion"
                            )
                        try:
                            merged_payload, ignored_paths = _convert_integer_records(
                                root_profile,
                                root_table,
                                root_payload,
                                root_records,
                                semantic_source_records,
                                inserted,
                                source_payload=(
                                    None
                                    if root_key_map or changed_references
                                    else source_payload
                                ),
                                root_export=root_export,
                                host=host,
                                progress=progress,
                            )
                            conversion_method = (
                                "destination-field projection after exact "
                                "transplant rejection"
                            )
                        except SemanticConversionError as semantic_exc:
                            raise SemanticConversionError(
                                f"exact transplant was rejected ({exact_exc}); "
                                f"semantic fallback was rejected ({semantic_exc})"
                            ) from semantic_exc
                        verify_path = _write_staged(
                            work,
                            Path("verify") / f"{root_table.name}.fsdbinary",
                            merged_payload,
                        )
                        base.verification_samples = _validate_native_candidate(
                            host,
                            root_profile,
                            root_table.name,
                            verify_path,
                            len(root_records) + len(inserted),
                            inserted,
                            expected_source_records=expected_records,
                            python_executable=root_python,
                            work=work,
                        )
            except (
                ClientMergeError,
                CrossBuildMigrationError,
                GeneralCompilerError,
                SemanticConversionError,
                OSError,
                ValueError,
            ) as exc:
                base.state = "blocked"
                base.rejected_rows = len(source_origins)
                base.reason = str(exc)
                report.tables.append(base)
                continue
            original = root_index.require(root_table.logical_path)
            record = ResourceRecord(
                root_table.logical_path,
                _content_path(root_table.logical_path, merged_payload, original),
                md5_bytes(merged_payload),
                len(merged_payload),
                len(merged_payload),
            )
            replacements[root_table.logical_path] = (record, merged_payload)
            review_entries[root_table.name.casefold()] = tuple(
                ImportedFsdEntry(
                    root_table.name,
                    root_table.logical_path,
                    source_key,
                    root_key_map.get(source_key, source_key),
                    source_key in root_key_map,
                )
                for source_key in source_origins
            )
            review_source_values[root_table.name.casefold()] = {
                # Source records are immutable after this table finishes and
                # the review loader already deep-copies a value before exposing
                # it for editing.  Retaining the existing objects avoids a full
                # second copy of large tables such as typeDogma.
                source_key: source_records[source_key]
                for source_key in source_origins
            }
            base.state = "merged"
            base.inserted_rows = len(source_origins)
            if same_schema and conversion_method == "exact":
                base.reason = "root records kept; source-only keys inserted"
            else:
                base.reason = (
                    f"source-only rows converted by {conversion_method} and "
                    "accepted by the destination native loader"
                )
                if ignored_paths:
                    base.reason += (
                        f"; {ignored_paths} source-only or incompatible field path(s) "
                        "were omitted"
                    )
            if root_key_map:
                base.reason += (
                    f"; {len(root_key_map)} donor ID migration(s) stored under "
                    "collision-free keys"
                )
            if base.rewritten_references:
                base.reason += (
                    f"; {base.rewritten_references} linked reference(s) rewritten"
                )
            if base.matching_id_compared_rows:
                base.reason += (
                    f"; compared {base.matching_id_compared_rows} matching ID value(s): "
                    f"{base.matching_id_equal_rows} equal, "
                    f"{base.matching_id_different_rows} different"
                )
            report.tables.append(base)
        if progress_detail and candidates:
            progress_detail(
                "Merging and verifying FSD tables",
                len(candidates),
                len(candidates),
            )
    finally:
        shutil.rmtree(work, ignore_errors=True)

    if defer_resource_operations and (
        asset_candidates or resource_transform is not None
    ):
        if resource_transform is not None:
            report.geometry_conversion = {
                "enabled": True,
                "status": "deferred-to-apply",
                "mappings": {},
                "conversions": [],
                "skipped": [],
                "warnings": [],
            }
        if localization_transform:
            report.localization_merge = {
                "enabled": True,
                "status": "deferred-to-apply",
                "languages": {},
                "addedEntries": 0,
                "migratedEntries": len(migrations.get("localization", {})),
            }
        report.tables.sort(key=lambda item: item.logical_path.casefold())
        report_path = destination / "client-merge-report.json"
        atomic_write_json(report_path, report.to_dict())
        bundle = None
        if replacements:
            bundle = _prepare_bundle(
                root_profile,
                source_profile,
                destination,
                replacements,
                {},
                report,
                server_root=Path(server_root or (REPO_ROOT / "server")),
                progress_detail=progress_detail,
            )
        deferred = DeferredResourceOperations(
            root_profile=root_profile,
            source_profile=source_profile,
            candidates=tuple(asset_candidates),
            replacements=replacements,
            resource_transform=resource_transform,
            server_root=Path(server_root or (REPO_ROOT / "server")),
            root_index_sha256=sha256_file(root_profile.resource_index_path),
            source_index_sha256=sha256_file(source_profile.resource_index_path),
        )
        review = None
        if review_entries:
            review = PreparedFsdReviewContext(
                root_profile=root_profile,
                source_profile=source_profile,
                root_python=Path(root_python) if root_python else None,
                server_root=Path(server_root or (REPO_ROOT / "server")),
                root_index_sha256=deferred.root_index_sha256,
                source_index_sha256=deferred.source_index_sha256,
                entries=review_entries,
                base_replacements=copy.deepcopy(replacements),
                replacements=replacements,
                source_values=review_source_values,
            )
        return PreparedClientMerge(bundle, report, report_path, deferred, review)

    if progress and asset_candidates:
        progress(
            f"Verifying {len(asset_candidates):,} source-only resource-cache assets"
        )
    reserved = {
        record.hashed_path.casefold(): sha256_bytes(payload)
        for record, payload in replacements.values()
    }
    asset_imports = prepare_resource_assets(
        root_index,
        source_index,
        asset_candidates,
        report.resource_assets,
        reserved=reserved,
        progress=progress,
        progress_detail=progress_detail,
    )

    additional_index_files: dict[Path, bytes] = {}
    if resource_transform is not None:
        transformed = resource_transform(
            root_index,
            source_index,
            destination,
            asset_imports,
            progress,
            progress_detail,
        )
        asset_imports = transformed.assets
        report.geometry_conversion = transformed.report
        if transformed.localization_merge:
            report.localization_merge = transformed.localization_merge
        additional_index_files = transformed.index_files

    _validate_resource_asset_plan(
        root_index,
        asset_imports,
        allow_existing_logical_replacements=(resource_transform is not None),
    )

    report.tables.sort(key=lambda item: item.logical_path.casefold())
    report_path = destination / "client-merge-report.json"
    atomic_write_json(report_path, report.to_dict())
    bundle = None
    if replacements or asset_imports or additional_index_files:
        bundle = _prepare_bundle(
            root_profile,
            source_profile,
            destination,
            replacements,
            asset_imports,
            report,
            server_root=Path(server_root or (REPO_ROOT / "server")),
            additional_index_files=additional_index_files,
            progress_detail=progress_detail,
        )
    review = None
    if review_entries:
        review = PreparedFsdReviewContext(
            root_profile=root_profile,
            source_profile=source_profile,
            root_python=Path(root_python) if root_python else None,
            server_root=Path(server_root or (REPO_ROOT / "server")),
            root_index_sha256=sha256_file(root_profile.resource_index_path),
            source_index_sha256=sha256_file(source_profile.resource_index_path),
            entries=review_entries,
            base_replacements=copy.deepcopy(replacements),
            replacements=replacements,
            asset_imports=dict(asset_imports),
            additional_index_files=dict(additional_index_files),
            source_values=review_source_values,
        )
    return PreparedClientMerge(bundle, report, report_path, fsd_review=review)


def finalize_deferred_resource_operations(
    prepared: PreparedClientMerge,
    *,
    progress: Callable[[str], None] | None = None,
    progress_detail: Callable[[str, int, int], None] | None = None,
) -> PreparedClientMerge:
    """Materialize cache assets and format transforms immediately before apply."""

    deferred = prepared.deferred_resources
    if deferred is None:
        return prepared
    if (
        sha256_file(deferred.root_profile.resource_index_path)
        != deferred.root_index_sha256
    ):
        raise ClientMergeError(
            "The target resource index changed after Stage 2; analyze and stage again"
        )
    if (
        sha256_file(deferred.source_profile.resource_index_path)
        != deferred.source_index_sha256
    ):
        raise ClientMergeError(
            "The source resource index changed after Stage 2; analyze and stage again"
        )

    root_index = ResourceIndex.load(deferred.root_profile.tq_root)
    source_index = ResourceIndex.load(deferred.source_profile.tq_root)
    report = copy.deepcopy(prepared.report)
    apply_work = prepared.report_path.parent / f".resource-apply-{uuid.uuid4().hex}"
    apply_work.mkdir(parents=True)
    reserved = {
        record.hashed_path.casefold(): sha256_bytes(payload)
        for record, payload in deferred.replacements.values()
    }
    try:
        if progress and deferred.candidates:
            progress(
                f"Verifying {len(deferred.candidates):,} source-only resource-cache assets"
            )
        asset_imports = prepare_resource_assets(
            root_index,
            source_index,
            deferred.candidates,
            report.resource_assets,
            reserved=reserved,
            progress=progress,
            progress_detail=progress_detail,
        )

        additional_index_files: dict[Path, bytes] = {}
        if deferred.resource_transform is not None:
            transformed = deferred.resource_transform(
                root_index,
                source_index,
                apply_work,
                asset_imports,
                progress,
                progress_detail,
            )
            asset_imports = transformed.assets
            report.geometry_conversion = transformed.report
            if transformed.localization_merge:
                report.localization_merge = transformed.localization_merge
            additional_index_files = transformed.index_files

        _validate_resource_asset_plan(
            root_index,
            asset_imports,
            allow_existing_logical_replacements=(
                deferred.resource_transform is not None
            ),
        )
        bundle = None
        if deferred.replacements or asset_imports or additional_index_files:
            bundle = _prepare_bundle(
                deferred.root_profile,
                deferred.source_profile,
                prepared.report_path.parent,
                deferred.replacements,
                asset_imports,
                report,
                server_root=deferred.server_root,
                additional_index_files=additional_index_files,
                progress_detail=progress_detail,
            )
    finally:
        shutil.rmtree(apply_work, ignore_errors=True)
    atomic_write_json(prepared.report_path, report.to_dict())
    prepared.bundle = bundle
    prepared.report = report
    prepared.deferred_resources = None
    if prepared.fsd_review is not None:
        prepared.fsd_review.asset_imports = dict(asset_imports)
        prepared.fsd_review.additional_index_files = dict(additional_index_files)
        prepared.fsd_review.replacements = deferred.replacements
    return prepared


def _check_review_context(context: PreparedFsdReviewContext) -> None:
    if sha256_file(context.root_profile.resource_index_path) != context.root_index_sha256:
        raise ClientMergeError(
            "The target resource index changed after Stage 2; analyze and stage again"
        )
    if (
        sha256_file(context.source_profile.resource_index_path)
        != context.source_index_sha256
    ):
        raise ClientMergeError(
            "The source resource index changed after Stage 2; analyze and stage again"
        )


def _load_review_document(
    context: PreparedFsdReviewContext,
    table_name: str,
    payload: bytes,
    work: Path,
) -> tuple[BuildProfile, FsdDocument]:
    """Decode a staged payload through the target runtime into an editable document."""

    profile = copy.deepcopy(context.root_profile)
    table = profile.table(table_name)
    payload_path = _write_staged(
        work,
        Path("payload") / f"{table.name}.fsdbinary",
        payload,
    )
    table.resource_path = payload_path
    table.resource_md5 = md5_bytes(payload)
    table.uncompressed_size = len(payload)
    table.compressed_size = len(payload)
    export_root = work / "export"
    export_client_tables(
        profile,
        (table.name,),
        destination=export_root,
        python_executable=context.root_python,
    )
    document = DocumentLoader(profile, export_root).load(table.name)
    # A fingerprint-matched schema can come from the persistent target export
    # and retain that exportPath. The review compiler must instead baseline its
    # working records on this exact staged payload.
    document.schema.metadata["exportPath"] = str(
        export_root / f"{table.name}.jsonl"
    )
    return profile, document


def load_prepared_fsd_review(
    prepared: PreparedClientMerge,
    *,
    progress: Callable[[str], None] | None = None,
    progress_detail: Callable[[str, int, int], None] | None = None,
) -> PreparedFsdReview:
    """Return exact target-decoded values for every imported staged FSD row."""

    context = prepared.fsd_review
    if context is None or not context.entries:
        raise ClientMergeError("The staged merge has no imported FSD rows to inspect")
    _check_review_context(context)
    records: list[ImportedFsdReviewRecord] = []
    schemas: dict[str, dict] = {}
    tables = sorted(context.entries)
    if progress_detail:
        progress_detail("Loading staged FSD entries", 0, len(tables))
    for position, canonical in enumerate(tables, 1):
        entries = context.entries[canonical]
        logical_path = entries[0].logical_path
        if progress:
            progress(f"Loading staged {entries[0].table_name} entries")
        work = prepared.report_path.parent / f".review-load-{uuid.uuid4().hex}"
        work.mkdir(parents=True)
        try:
            base_payload = context.base_replacements[logical_path][1]
            current_payload = context.replacements[logical_path][1]
            _base_profile, base_document = _load_review_document(
                context,
                entries[0].table_name,
                base_payload,
                work / "base",
            )
            if current_payload == base_payload:
                current_document = base_document
            else:
                _current_profile, current_document = _load_review_document(
                    context,
                    entries[0].table_name,
                    current_payload,
                    work / "current",
                )
            if not isinstance(base_document.records, dict) or not isinstance(
                current_document.records, dict
            ):
                raise ClientMergeError(
                    f"{entries[0].table_name}: imported-row review requires a keyed table"
                )
            schemas[canonical] = base_document.schema.to_dict()
            original_values = context.original_values.setdefault(canonical, {})
            source_values = context.source_values.get(canonical, {})
            for entry in entries:
                if entry.stored_key not in base_document.records:
                    raise ClientMergeError(
                        f"{entry.table_name}: staged row {entry.stored_key} is missing"
                    )
                if entry.stored_key not in current_document.records:
                    raise ClientMergeError(
                        f"{entry.table_name}: edited row {entry.stored_key} is missing"
                    )
                original = copy.deepcopy(base_document.records[entry.stored_key])
                original_values.setdefault(entry.stored_key, copy.deepcopy(original))
                source = (
                    copy.deepcopy(source_values[entry.source_key])
                    if entry.source_key in source_values
                    else copy.deepcopy(original)
                )
                records.append(
                    ImportedFsdReviewRecord(
                        entry.table_name,
                        entry.logical_path,
                        entry.source_key,
                        entry.stored_key,
                        entry.migrated,
                        original,
                        copy.deepcopy(current_document.records[entry.stored_key]),
                        entry.stored_key
                        in context.manual_edits.get(canonical, {}),
                        source,
                    )
                )
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if progress_detail:
            progress_detail("Loading staged FSD entries", position, len(tables))
    return PreparedFsdReview(tuple(records), schemas)


def revise_prepared_fsd_rows(
    prepared: PreparedClientMerge,
    edits: Mapping[str, Mapping[Any, object]],
    *,
    progress: Callable[[str], None] | None = None,
    progress_detail: Callable[[str, int, int], None] | None = None,
) -> PreparedClientMerge:
    """Rebuild a prepared merge with value-only edits to imported rows.

    The replacement is published to ``prepared`` only after every changed table
    compiles and reloads successfully through the target generated loader.
    Passing an empty mapping resets all manual edits to the Stage 2 result.
    """

    context = prepared.fsd_review
    if context is None or not context.entries:
        raise ClientMergeError("The staged merge has no imported FSD rows to edit")
    _check_review_context(context)
    if not isinstance(edits, Mapping):
        raise ClientMergeError("Manual FSD edits must be grouped by table")
    if not context.original_values:
        load_prepared_fsd_review(prepared, progress=progress, progress_detail=progress_detail)

    normalized: dict[str, dict[Any, object]] = {}
    migrations = normalize_fsd_id_migrations(prepared.report.fsd_id_migrations)
    for raw_table, raw_rows in edits.items():
        canonical = str(raw_table).casefold()
        if canonical not in context.entries:
            raise ClientMergeError(f"Manual edits name an unreviewable table: {raw_table}")
        if not isinstance(raw_rows, Mapping):
            raise ClientMergeError(f"{raw_table}: edits must be keyed by stored row ID")
        allowed = {entry.stored_key for entry in context.entries[canonical]}
        for raw_key, value in raw_rows.items():
            if raw_key in allowed:
                key = raw_key
            elif allowed and all(
                isinstance(candidate, int) and not isinstance(candidate, bool)
                for candidate in allowed
            ):
                try:
                    key = int(raw_key)
                except (TypeError, ValueError):
                    key = raw_key
            else:
                key = str(raw_key)
            if key not in allowed:
                raise ClientMergeError(
                    f"{raw_table}: row {key} is not an imported staged row"
                )
            # A review edit replaces the complete decoded value.  Apply the
            # same migration plan used by the automatic Stage 2 merge so an
            # inspected record cannot put a donor ID back into any of its FSD
            # references.  This is deliberately done before comparing with
            # the baseline: an edit which only reintroduces an old ID is a
            # no-op after the authoritative migration is reapplied.
            value = _remap_table_record(
                context.entries[canonical][0].table_name,
                value,
                migrations,
            )
            original = context.original_values[canonical][key]
            if stable_value_hash(value) != stable_value_hash(original):
                normalized.setdefault(canonical, {})[key] = copy.deepcopy(value)

    replacements = copy.deepcopy(context.base_replacements)
    report = copy.deepcopy(prepared.report)
    edit_report: dict[str, dict] = {}
    tables = sorted(normalized)
    if progress_detail:
        progress_detail("Recompiling edited FSD tables", 0, len(tables))
    for position, canonical in enumerate(tables, 1):
        entries = context.entries[canonical]
        table_name = entries[0].table_name
        logical_path = entries[0].logical_path
        if progress:
            progress(f"Recompiling manually edited {table_name} rows")
        work = prepared.report_path.parent / f".review-compile-{uuid.uuid4().hex}"
        work.mkdir(parents=True)
        try:
            base_payload = context.base_replacements[logical_path][1]
            review_profile, document = _load_review_document(
                context,
                table_name,
                base_payload,
                work / "document",
            )
            if not isinstance(document.records, dict):
                raise ClientMergeError(
                    f"{table_name}: imported-row editing requires a keyed table"
                )
            changed_rows: list[dict] = []
            for key, value in sorted(normalized[canonical].items()):
                issues = validate_value(value, document.schema)
                if issues:
                    raise ClientMergeError(
                        f"{table_name}:{key}: " + "; ".join(issues[:20])
                    )
                before = copy.deepcopy(document.records[key])
                document.update_value(key, (), value)
                entry = next(item for item in entries if item.stored_key == key)
                changed_rows.append(
                    {
                        "sourceKey": entry.source_key,
                        "storedKey": entry.stored_key,
                        "migrated": entry.migrated,
                        "beforeSha256": stable_value_hash(before),
                        "afterSha256": stable_value_hash(value),
                    }
                )
            review_documents = DocumentLoader(
                review_profile,
                Path(document.schema.metadata["exportPath"]).parent,
            )
            review_native = NativeLoaderHost(
                review_profile,
                python_executable=context.root_python,
            )
            compiled = FsdCompiler(
                review_profile,
                documents=review_documents,
                native=review_native,
            ).compile(document)
            compiled_path = _write_staged(
                work,
                Path("verify") / f"{table_name}.fsdbinary",
                compiled.payload,
            )
            keys = tuple(sorted(normalized[canonical]))
            native = review_native.verify_table(
                table_name,
                resource_path=compiled_path,
                probes=[{"key": key, "includeValue": True} for key in keys],
                persist=False,
                semantic=False,
            )
            if not native.success:
                raise ClientMergeError(
                    f"{table_name}: target native loader rejected manual edits: "
                    f"{native.error or 'unknown error'}"
                )
            if native.row_count != len(document.records):
                raise ClientMergeError(
                    f"{table_name}: edited native row count is {native.row_count}; "
                    f"expected {len(document.records)}"
                )
            for key, probe in zip(keys, native.probes, strict=True):
                if not probe.get("present"):
                    raise ClientMergeError(
                        f"{table_name}: target native loader could not find edited row {key}"
                    )
                compared, unequal = _shared_scalar_comparison(
                    normalized[canonical][key], probe.get("value")
                )
                if compared and unequal:
                    raise ClientMergeError(
                        f"{table_name}: target native loader changed the edited value for {key}"
                    )
            root_original = ResourceIndex.load(
                context.root_profile.tq_root
            ).require(logical_path)
            record = ResourceRecord(
                logical_path,
                _content_path(logical_path, compiled.payload, root_original),
                md5_bytes(compiled.payload),
                len(compiled.payload),
                len(compiled.payload),
            )
            replacements[logical_path] = (record, compiled.payload)
            edit_report[table_name] = {
                "editedRows": len(changed_rows),
                "rows": changed_rows,
            }
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if progress_detail:
            progress_detail("Recompiling edited FSD tables", position, len(tables))

    report.manual_fsd_edits = {
        "editedRows": sum(item["editedRows"] for item in edit_report.values()),
        "tables": edit_report,
    }
    revision = prepared.report_path.parent / f".review-revision-{uuid.uuid4().hex}"
    bundle = _prepare_bundle(
        context.root_profile,
        context.source_profile,
        revision,
        replacements,
        context.asset_imports,
        report,
        server_root=context.server_root,
        additional_index_files=context.additional_index_files,
        progress_detail=progress_detail,
    )
    atomic_write_json(prepared.report_path, report.to_dict())
    context.replacements.clear()
    context.replacements.update(replacements)
    context.manual_edits = copy.deepcopy(normalized)
    if prepared.deferred_resources is not None:
        prepared.deferred_resources.replacements = context.replacements
    prepared.bundle = bundle
    prepared.report = report
    return prepared
