from __future__ import annotations

import configparser
import hashlib
from pathlib import Path

from elysian_fsd.discovery import discover_build_profile
from elysian_fsd.evejs import configured_client_root, local_export_root, normalize_client_root
from elysian_fsd.native_export import export_client_tables, export_is_current
from elysian_fsd.resource_index import ResourceIndex

from .models import SourceProfile, TargetProfile


def _start_values(client_root: Path) -> dict[str, str]:
    start = normalize_client_root(client_root) / "start.ini"
    if not start.is_file():
        raise FileNotFoundError(f"No start.ini under {client_root}")
    parser = configparser.ConfigParser()
    parser.read(start, encoding="utf-8-sig")
    return {key.casefold(): value for key, value in parser["main"].items()}


def _index_path(client_root: Path) -> Path:
    path = normalize_client_root(client_root) / "resfileindex.txt"
    if not path.is_file():
        raise FileNotFoundError(f"No resfileindex.txt under {client_root}")
    return path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _find_exports(
    repository_root: Path, build: int
) -> tuple[Path | None, Path | None]:
    exports = repository_root / "tools" / "ClientSDE" / "exports"
    client_name = f"eve-online-client-static-data-{build}-jsonl"
    public_name = f"eve-online-static-data-{build}-jsonl"
    client_roots = sorted(
        (path for path in exports.rglob(client_name) if path.is_dir()),
        key=lambda path: path.stat().st_mtime_ns,
    )
    public_roots = sorted(
        (path for path in exports.rglob(public_name) if path.is_dir()),
        key=lambda path: path.stat().st_mtime_ns,
    )
    return (
        client_roots[-1] if client_roots else None,
        public_roots[-1] if public_roots else None,
    )


def _client_candidate(value: Path, *, optic: bool) -> tuple[Path, dict[str, str]]:
    value = Path(value).resolve()
    direct = [
        normalize_client_root(value),
        value,
        value / "tq",
        value / "EVE",
        value / "EVE" / "tq",
        value / "client" / "EVE",
        value / "client" / "EVE" / "tq",
    ]
    scanned = [
        path.parent for path in (value / "client").glob("*/*/start.ini")
    ]
    scanned.extend(
        path.parent for path in (value / "client").glob("*/start.ini")
    )
    for root in (value / "clients", value.parent / "clients"):
        scanned.extend(path.parent for path in root.glob("*/*/start.ini"))
        scanned.extend(path.parent for path in root.glob("*/*/*/start.ini"))
    candidates: list[tuple[int, Path, dict[str, str]]] = []
    for candidate in dict.fromkeys((*direct, *scanned)):
        candidate = normalize_client_root(candidate)
        try:
            values = _start_values(candidate)
            ResourceIndex.load(candidate)
        except (OSError, KeyError, ValueError):
            continue
        if optic and values.get("region", "").casefold() != "optic":
            continue
        candidates.append(
            (int(values.get("build", "0") or 0), candidate, values)
        )
    if not candidates:
        kind = "Serenity/Optic " if optic else ""
        raise FileNotFoundError(f"No {kind}EVE client was found below {value}")
    _build, candidate, values = max(candidates, key=lambda item: item[0])
    return candidate, values


def _ensure_exports(
    client_root: Path,
    repository_root: Path,
    cache_repository: Path,
) -> tuple[Path, Path]:
    profile = discover_build_profile(client_root)
    client_export, public_export = (None, None) if profile.is_frontier else _find_exports(
        repository_root, profile.build
    )
    if client_export is None:
        client_export = local_export_root(cache_repository, profile.build)
        if not export_is_current(profile, client_export):
            export_client_tables(profile, destination=client_export)
    # Public SDE contributes friendly names only. Every required native record
    # comes from the client export, so a client-only Serenity installation can
    # still be imported and is labelled from localization/fallback IDs.
    return client_export, public_export or client_export


def discover_source(
    repository_root: Path,
    cache_repository: Path | None = None,
) -> SourceProfile:
    repository_root = Path(repository_root).resolve()
    cache_repository = Path(cache_repository or repository_root).resolve()
    client_root, values = _client_candidate(repository_root, optic=True)
    build = int(values["build"])
    export_root, public_export_root = _ensure_exports(
        client_root, repository_root, cache_repository
    )
    index_object = ResourceIndex.load(client_root)
    resfiles = index_object.client_root / "ResFiles"
    if not resfiles.is_dir():
        raise FileNotFoundError(f"Serenity ResFiles cache is missing: {resfiles}")
    index = _index_path(client_root)
    return SourceProfile(
        repository_root=str(repository_root),
        client_root=str(index_object.tq_root),
        resfiles_root=str(resfiles),
        export_root=str(export_root),
        public_export_root=str(public_export_root),
        version=values.get("version", ""),
        build=build,
        region=values.get("region", ""),
        index_sha256=_sha256(index),
        app_name=values.get("appname", ""),
        branch=values.get("branch", ""),
    )


def _legacy_discover_source(repository_root: Path) -> SourceProfile:
    """Retained as a readable history marker for old report paths."""
    repository_root = Path(repository_root).resolve()
    candidates = [
        path.parent
        for path in (repository_root / "client").glob("*/*/start.ini")
    ]
    candidates.extend(
        path.parent for path in (repository_root / "client").glob("*/start.ini")
    )
    optic = []
    for candidate in candidates:
        try:
            values = _start_values(candidate)
        except (OSError, KeyError):
            continue
        if values.get("region", "").casefold() == "optic":
            optic.append((int(values["build"]), candidate, values))
    if not optic:
        raise FileNotFoundError(
            f"No Serenity/Optic client was found below {repository_root / 'client'}"
        )
    build, client_root, values = max(optic, key=lambda value: value[0])
    export_root, public_export_root = _find_exports(repository_root, build)
    resfiles = client_root.parent / "ResFiles"
    if not resfiles.is_dir():
        raise FileNotFoundError(f"Serenity ResFiles cache is missing: {resfiles}")
    index = _index_path(client_root)
    return SourceProfile(
        repository_root=str(repository_root),
        client_root=str(client_root),
        resfiles_root=str(resfiles),
        export_root=str(export_root),
        public_export_root=str(public_export_root),
        version=values.get("version", ""),
        build=build,
        region=values.get("region", ""),
        index_sha256=_sha256(index),
        app_name=values.get("appname", ""),
        branch=values.get("branch", ""),
    )


def discover_target(repository_root: Path) -> TargetProfile:
    repository_root = Path(repository_root).resolve()
    client_root = configured_client_root(repository_root)
    values = _start_values(client_root)
    build = int(values["build"])
    export_root, public_export_root = _ensure_exports(
        client_root, repository_root, repository_root
    )
    index = _index_path(client_root)
    index_object = ResourceIndex.load(client_root)
    return TargetProfile(
        repository_root=str(repository_root),
        client_root=str(index_object.tq_root),
        export_root=str(export_root),
        public_export_root=str(public_export_root),
        version=values.get("version", ""),
        build=build,
        region=values.get("region", ""),
        index_sha256=_sha256(index),
        app_name=values.get("appname", ""),
        branch=values.get("branch", ""),
    )
