from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from elysian_fsd.client_merge import (
    PreparedClientMerge,
    PreparedFsdReview,
    ResourceAssetMergeReport,
    ResourceAssetTransformResult,
    TableMergeReport,
    classify_tables,
    classify_resource_assets,
    finalize_deferred_resource_operations,
    load_prepared_fsd_review,
    normalize_fsd_id_migrations,
    prepare_client_merge,
    revise_prepared_fsd_rows,
)
from elysian_fsd.deployment import (
    APPLICATION_NAME,
    apply_prepared_fsd_bundle,
    rollback_active_fsd_bundle,
)
from elysian_fsd.discovery import discover_build_profile
from elysian_fsd.models import BuildProfile, CompatibilityState
from elysian_fsd.ownership import active_owner, target_key
from elysian_fsd.paths import REPO_ROOT, SUITE_RUNTIME_ROOT, default_client_root
from elysian_fsd.resource_index import ResourceIndex

from .localization import (
    LocalizationMergeAnalysis,
    analyze_client_localization,
    merge_localization_resources,
    prepare_localization_merge,
    transform_merge_resources,
)
from .code_archive import (
    CodeArchiveAnalysis,
    analyze_code_archives,
    parse_code_module_patterns,
    prepare_code_archive_conversion,
)


@dataclass(frozen=True, slots=True)
class MergeAnalysis:
    root: BuildProfile
    source: BuildProfile
    tables: tuple[TableMergeReport, ...]
    resource_assets: ResourceAssetMergeReport = field(
        default_factory=ResourceAssetMergeReport
    )
    localization: LocalizationMergeAnalysis = field(
        default_factory=lambda: LocalizationMergeAnalysis("not-analyzed")
    )
    code_archive: CodeArchiveAnalysis = field(default_factory=CodeArchiveAnalysis)

    @property
    def compatible_tables(self) -> tuple[str, ...]:
        return tuple(
            item.name
            for item in self.tables
            if item.state in {"compatible", "convertible"}
        )

    @property
    def source_style(self) -> str:
        return describe_client_style(self.source)

    @property
    def can_prepare(self) -> bool:
        return (
            self.root.compatibility == CompatibilityState.SUPPORTED
            and bool(
                self.compatible_tables
                or self.resource_assets.importable_assets
                or self.localization.can_merge
                or self.code_archive.can_convert
            )
        )


@dataclass(frozen=True, slots=True)
class ToolLaunch:
    key: str
    label: str
    bootstrap_tool: str

    def command(self, target: Path | None = None) -> tuple[str, ...]:
        command = (
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(REPO_ROOT / "tools" / "ElysianToolSuite" / "Bootstrap.ps1"),
            "-Tool",
            self.bootstrap_tool,
        )
        if target is not None:
            command += ("-Client", str(target))
        return command


TOOLS: dict[str, ToolLaunch] = {
    "editor": ToolLaunch("editor", "FSD Workbench", "FSD"),
    "serenity": ToolLaunch("serenity", "Serenity Importer", "Serenity"),
    "eve-online": ToolLaunch("eve-online", "EVE Online Importer", "EveOnline"),
}


def describe_client_style(profile: BuildProfile) -> str:
    """Return the product/channel label relevant to cross-generation merges."""

    channel = Path(getattr(profile, "tq_root", "")).name.casefold()
    container = Path(getattr(profile, "tq_root", "")).parent.name.casefold()
    app_name = str(getattr(profile, "app_name", "")).casefold()
    branch = str(getattr(profile, "branch", "")).casefold()
    if container == "project awakening" or (
        channel == "nebula" and "eve-frontier" in branch
    ):
        return "Project Awakening / EO-style nebula"
    if channel == "tq" or app_name in {"eve", "eve online"}:
        return "EVE Online"
    if channel in {"stillness", "utopia", "nova", "nebula"}:
        return f"EVE Frontier {channel}"
    return str(getattr(profile, "app_name", "")).strip() or "client"


def parse_table_names(value: str | Iterable[str] | None) -> tuple[str, ...] | None:
    if value is None:
        return None
    pieces = value.replace(",", " ").split() if isinstance(value, str) else value
    result: list[str] = []
    seen: set[str] = set()
    for piece in pieces:
        name = str(piece).strip()
        folded = name.casefold()
        if name and folded not in seen:
            seen.add(folded)
            result.append(name)
    return tuple(result) or None


def parse_fsd_id_migrations(
    value: str | None,
) -> dict[str, dict[int, int]]:
    """Parse ``TABLE:SOURCE:STORED`` mappings from the MergeImport field."""

    if not value or not value.strip():
        return {}
    grouped: dict[str, dict[int, int]] = {}
    labels: dict[str, str] = {}
    for token in value.replace(",", " ").replace(";", " ").split():
        pieces = token.split(":")
        if len(pieces) != 3:
            raise ValueError(
                f"Invalid FSD ID migration {token!r}; use TABLE:SOURCE:STORED"
            )
        table, raw_source, raw_stored = pieces
        table = table.strip()
        try:
            source = int(raw_source)
            stored = int(raw_stored)
        except ValueError as exc:
            raise ValueError(
                f"Invalid FSD ID migration {token!r}; IDs must be integers"
            ) from exc
        folded = table.casefold()
        labels.setdefault(folded, table)
        mapping = grouped.setdefault(folded, {})
        if source in mapping:
            raise ValueError(
                f"{labels[folded]}[{source}] has more than one stored ID migration"
            )
        mapping[source] = stored
    try:
        return normalize_fsd_id_migrations(
            {labels[table]: mapping for table, mapping in grouped.items()}
        )
    except Exception as exc:
        raise ValueError(str(exc)) from exc


def analyze_profiles(
    root: BuildProfile,
    source: BuildProfile,
    table_names: Iterable[str] | None = None,
) -> MergeAnalysis:
    candidates, skipped = classify_tables(root, source, table_names)
    compatible = [
        TableMergeReport(
            root_table.name,
            root_table.logical_path,
            root_table.schema_fingerprint,
            (
                "compatible"
                if root_table.schema_fingerprint.casefold()
                == source_table.schema_fingerprint.casefold()
                else "convertible"
            ),
            reason=(
                "exact schema fingerprint and native loaders match"
                if root_table.schema_fingerprint.casefold()
                == source_table.schema_fingerprint.casefold()
                else (
                    f"source fingerprint {source_table.schema_fingerprint} differs; "
                    "source-only rows will be projected into the destination layout "
                    "and verified by its native loader"
                )
            ),
        )
        for root_table, source_table in candidates
    ]
    tables = tuple(
        sorted((*compatible, *skipped), key=lambda item: item.logical_path.casefold())
    )
    resource_assets = ResourceAssetMergeReport()
    localization = LocalizationMergeAnalysis("not-analyzed")
    code_archive = CodeArchiveAnalysis()
    if hasattr(root, "tq_root") and hasattr(source, "tq_root"):
        _candidates, resource_assets = classify_resource_assets(root, source)
        target_index = ResourceIndex.load(root.tq_root)
        source_index = ResourceIndex.load(source.tq_root)
        localization = analyze_client_localization(target_index, source_index)
        if hasattr(root, "bin_root") and hasattr(source, "bin_root"):
            code_archive = analyze_code_archives(root, source)
    return MergeAnalysis(
        root,
        source,
        tables,
        resource_assets,
        localization,
        code_archive,
    )


class MergeBackend:
    """Thin coordinator around the verified FSD merge/deployment engines."""

    def __init__(self, server_root: Path | None = None) -> None:
        self.server_root = Path(server_root or (REPO_ROOT / "server")).resolve()
        self.staging_root = SUITE_RUNTIME_ROOT / "merge-import"

    def default_target(self) -> Path:
        return default_client_root()

    def analyze(
        self,
        root_path: Path,
        source_path: Path,
        table_names: Iterable[str] | None = None,
    ) -> MergeAnalysis:
        root = discover_build_profile(Path(root_path))
        source = discover_build_profile(Path(source_path))
        if root.tq_root.resolve() == source.tq_root.resolve():
            raise ValueError("Source and target resolve to the same client")
        return analyze_profiles(root, source, table_names)

    def prepare(
        self,
        root_path: Path,
        source_path: Path,
        table_names: Iterable[str] | None = None,
        *,
        root_python: Path | None = None,
        source_python: Path | None = None,
        progress: Callable[[str], None] | None = None,
        progress_detail: Callable[[str, int, int], None] | None = None,
        convert_geometry: bool = True,
        migrate_conflicting_ids: bool = False,
        compare_matching_values: bool = False,
        code_modules: str | Iterable[str] | None = None,
        id_migrations: Mapping[str, Mapping[int, int]] | None = None,
    ) -> PreparedClientMerge:
        # Re-discover immediately before staging. An earlier analysis is a UI
        # aid, not authority to compile against client bytes that may have moved.
        root = discover_build_profile(Path(root_path))
        source = discover_build_profile(Path(source_path))
        self.staging_root.mkdir(parents=True, exist_ok=True)
        destination = self.staging_root / f"merge-{uuid.uuid4().hex}"
        code_patterns = parse_code_module_patterns(code_modules)
        migrations = normalize_fsd_id_migrations(id_migrations)
        localization_id_map = migrations.get("localization", {})
        prepared_localization = None
        if localization_id_map:
            # Compile the authoritative localization result before FSD work.
            # Later nameID/descriptionID rewrites and the resource transaction
            # consume this exact mapping and payload instead of re-reading the
            # donor pickles independently.
            if progress:
                progress("Compiling localization ID migration first")
            if progress_detail:
                progress_detail("Compiling localization ID migration", 0, 1)
            prepared_localization = prepare_localization_merge(
                ResourceIndex.load(root.tq_root),
                ResourceIndex.load(source.tq_root),
                localization_id_map,
            )
            if progress_detail:
                progress_detail("Compiling localization ID migration", 1, 1)
            if not prepared_localization.can_merge:
                raise ValueError(
                    "Localization ID migration cannot be staged: "
                    + (
                        prepared_localization.error
                        or "the selected donor messages produced no target additions"
                    )
                )
            localization_id_map = dict(prepared_localization.message_id_map)
            migrations["localization"] = localization_id_map
        selected_tables = (
            tuple(table_names) if table_names is not None else None
        )
        code_only = (
            bool(code_patterns)
            and selected_tables == ()
            and not migrations
        )

        def code_only_base_transform(
            _target_index,
            _source_index,
            _transform_destination,
            assets,
            _transform_progress=None,
            _transform_progress_detail=None,
        ):
            return ResourceAssetTransformResult(
                dict(assets),
                {
                    "enabled": False,
                    "status": "disabled-for-code-only-merge",
                    "mappings": {},
                    "conversions": [],
                    "skipped": [],
                    "warnings": [],
                },
                localization_merge={
                    "enabled": False,
                    "status": "disabled-for-code-only-merge",
                    "languages": {},
                    "addedEntries": 0,
                },
            )

        base_transform = (
            code_only_base_transform
            if code_only
            else transform_merge_resources
            if convert_geometry
            else merge_localization_resources
        )
        if prepared_localization is not None and not code_only:
            configured_transform = base_transform

            def transform_with_localization_ids(
                target_index,
                source_index,
                transform_destination,
                assets,
                transform_progress=None,
                transform_progress_detail=None,
            ):
                return configured_transform(
                    target_index,
                    source_index,
                    transform_destination,
                    assets,
                    transform_progress,
                    transform_progress_detail,
                    localization_id_map,
                    prepared_localization,
                )

            base_transform = transform_with_localization_ids
        resource_transform = base_transform
        if code_patterns:
            # A code archive is compiled and target-ABI verified during Stage 2,
            # not deferred to Apply. This keeps the final confirmation a pure,
            # checksum-verified transaction.
            def transform_with_legacy_code(
                target_index,
                source_index,
                transform_destination,
                assets,
                transform_progress=None,
                transform_progress_detail=None,
            ):
                transformed = base_transform(
                    target_index,
                    source_index,
                    transform_destination,
                    assets,
                    transform_progress,
                    transform_progress_detail,
                )
                code = prepare_code_archive_conversion(
                    root,
                    source,
                    Path(transform_destination) / "legacy-code",
                    code_patterns,
                    target_python=Path(root_python) if root_python else None,
                    progress=transform_progress,
                    progress_detail=transform_progress_detail,
                )
                transformed.index_files[code.target_path] = code.staged_path.read_bytes()
                transformed.report = dict(transformed.report)
                transformed.report["codeArchiveConversion"] = code.report()
                return transformed

            resource_transform = transform_with_legacy_code
        return prepare_client_merge(
            root,
            source,
            destination,
            table_names=selected_tables,
            id_migrations=migrations,
            root_python=Path(root_python) if root_python else None,
            source_python=Path(source_python) if source_python else None,
            server_root=self.server_root,
            progress=progress,
            progress_detail=progress_detail,
            resource_transform=resource_transform,
            localization_transform=not code_only,
            defer_resource_operations=not bool(code_patterns),
            include_resource_assets=not code_only,
            migrate_conflicting_ids=migrate_conflicting_ids,
            compare_matching_values=compare_matching_values,
        )

    def apply(
        self,
        prepared: PreparedClientMerge,
        *,
        progress: Callable[[str], None] | None = None,
        progress_detail: Callable[[str, int, int], None] | None = None,
    ) -> Path:
        finalize_deferred_resource_operations(
            prepared,
            progress=progress,
            progress_detail=progress_detail,
        )
        if prepared.bundle is None:
            raise ValueError("The staged merge contains no source-only records")
        return apply_prepared_fsd_bundle(
            prepared.bundle,
            server_root=self.server_root,
            progress_detail=progress_detail,
        )

    def load_fsd_review(
        self,
        prepared: PreparedClientMerge,
        *,
        progress: Callable[[str], None] | None = None,
        progress_detail: Callable[[str, int, int], None] | None = None,
    ) -> PreparedFsdReview:
        return load_prepared_fsd_review(
            prepared,
            progress=progress,
            progress_detail=progress_detail,
        )

    def revise_fsd_review(
        self,
        prepared: PreparedClientMerge,
        edits: Mapping[str, Mapping[Any, object]],
        *,
        progress: Callable[[str], None] | None = None,
        progress_detail: Callable[[str, int, int], None] | None = None,
    ) -> PreparedClientMerge:
        return revise_prepared_fsd_rows(
            prepared,
            edits,
            progress=progress,
            progress_detail=progress_detail,
        )

    def active_merge(self) -> dict | None:
        owner = active_owner(target_key(self.server_root))
        if not owner:
            return None
        if (
            owner.get("application") == APPLICATION_NAME
            and str(owner.get("projectId", "")).startswith("client-merge-")
        ):
            return owner
        return None

    def rollback(
        self,
        *,
        progress_detail: Callable[[str, int, int], None] | None = None,
    ) -> None:
        owner = self.active_merge()
        if owner is None:
            current = active_owner(target_key(self.server_root))
            if current:
                label = current.get("application") or "another Elysian tool"
                raise RuntimeError(
                    f"The active layer belongs to {label}; roll it back there"
                )
            raise FileNotFoundError("No active generic FSD merge is installed")
        rollback_active_fsd_bundle(
            server_root=self.server_root,
            progress_detail=progress_detail,
        )

    @staticmethod
    def tool(key: str) -> ToolLaunch:
        try:
            return TOOLS[key]
        except KeyError as exc:
            raise ValueError(f"Unknown Elysian workflow {key!r}") from exc
