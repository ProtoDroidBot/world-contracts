from __future__ import annotations

import configparser
import json
import re
from pathlib import Path

from .binary import CfsdFormatError, CfsdHeader
from .models import (
    BuildProfile,
    CompatibilityState,
    FsdTableProfile,
)
from .resource_index import ResourceIndex
from .paths import PROFILES_ROOT


# Kept for API compatibility with early projects. Writable builds are now
# selected by an exact profile manifest, not by this historical constant.
SUPPORTED_BUILD = 3444265
EXPECTED_TABLE_COUNT = 149


def _read_start_ini(path: Path) -> dict[str, str]:
    parser = configparser.ConfigParser()
    parser.read(path, encoding="utf-8-sig")
    return dict(parser["main"]) if parser.has_section("main") else {}


def _loader_lookup(bin_root: Path) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for path in bin_root.glob("*Loader.pyd"):
        result[path.stem.casefold()] = path
    return result


def _loader_for_resource(stem: str, lookup: dict[str, Path]) -> Path | None:
    direct = lookup.get(f"{stem}loader".casefold())
    if direct:
        return direct
    normalized = re.sub(r"[^a-z0-9]", "", stem.casefold())
    for key, path in lookup.items():
        if re.sub(r"[^a-z0-9]", "", key.removesuffix("loader")) == normalized:
            return path
    return None


def _header_parts(payload: bytes) -> tuple[str, str]:
    header = CfsdHeader.parse(payload)
    return header.schema_fingerprint.hex(), header.data_hash.hex()


def _profile_manifest(build: int) -> dict | None:
    path = PROFILES_ROOT / f"build-{build}" / "profile.json"
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text("utf-8"))
        if (
            value.get("format") != "elysian-fsd-build-profile"
            or int(value.get("build", 0)) != int(build)
        ):
            return None
        return value
    except (OSError, TypeError, ValueError):
        return None


def profiled_build_report(
    build: int, tables: dict[str, FsdTableProfile]
) -> tuple[list[str], list[str]]:
    """Compare a client against its build profile as (blocking, advisory).

    ``resourceMd5`` is the *content* of a table as CCP shipped it, not its
    layout. Any legitimate modification of a client changes it — a Serenity
    import above all, which replaces whole FSD binaries — while leaving the
    binary layout the encoders bind to untouched. Treating that as a write gate
    locks the tools out of every client they have already been used on, so it
    is reported as drift rather than a block.

    What has to match for a write to be safe is the schema fingerprint, the
    generated loader and the logical resource path. ``build_has_encoder_profile``
    already gates the encoders on the fingerprint alone for the same reason, and
    the compiler proofs remain the independent write gate either way.
    """
    manifest = _profile_manifest(build)
    if manifest is None:
        return (
            [f"No exact writable profile is installed for build {build or 'unknown'}."],
            [],
        )
    expected = {
        str(name).casefold(): value
        for name, value in dict(manifest.get("tables", {})).items()
    }
    blocking: list[str] = []
    advisory: list[str] = []
    if int(manifest.get("expectedTableCount", EXPECTED_TABLE_COUNT)) != len(tables):
        blocking.append(
            f"Profile expects {manifest.get('expectedTableCount')} tables; "
            f"the client exposes {len(tables)}."
        )
    for name, table in tables.items():
        wanted = expected.get(name)
        if not isinstance(wanted, dict):
            blocking.append(f"{table.name}: absent from the installed build profile")
            continue
        if wanted.get("logicalPath") != table.logical_path:
            blocking.append(f"{table.name}: logical resource path changed")
        if wanted.get("loaderModule") != table.loader_module:
            blocking.append(f"{table.name}: generated loader changed")
        if wanted.get("schemaFingerprint") != table.schema_fingerprint:
            blocking.append(f"{table.name}: schema fingerprint changed")
        if wanted.get("resourceMd5") != table.resource_md5:
            advisory.append(f"{table.name}: baseline resource content changed")
    for name in sorted(set(expected) - set(tables)):
        blocking.append(f"{name}: profiled table is missing from the client")
    return blocking, advisory


def profiled_build_issues(
    build: int, tables: dict[str, FsdTableProfile]
) -> list[str]:
    blocking, advisory = profiled_build_report(build, tables)
    return [*blocking, *advisory]


def build_has_encoder_profile(profile: BuildProfile) -> bool:
    """Return whether general encoders may be instantiated for verification.

    Compiler proofs remain the independent write gate. This only allows a
    fingerprinted profile to be tested on its declared build.
    """
    manifest = _profile_manifest(profile.build)
    if manifest is None:
        return False
    expected = {
        str(name).casefold(): value
        for name, value in dict(manifest.get("tables", {})).items()
    }
    expected_count = int(manifest.get("expectedTableCount", len(expected)))
    return expected_count > 0 and len(expected) == len(profile.tables) == expected_count and all(
        isinstance(expected.get(name), dict)
        and expected[name].get("schemaFingerprint")
        == table.schema_fingerprint
        and expected[name].get("logicalPath") == table.logical_path
        and expected[name].get("loaderModule") == table.loader_module
        and (
            PROFILES_ROOT
            / f"build-{profile.build}"
            / "schemas"
            / f"{name}.json"
        ).is_file()
        for name, table in profile.tables.items()
    )


def discover_build_profile(client_path: Path) -> BuildProfile:
    index = ResourceIndex.load(client_path)
    tq_root = index.tq_root
    bin_root = tq_root / "bin64"
    start = _read_start_ini(tq_root / "start.ini")
    build = int(start.get("build", "0") or 0)
    version = start.get("version", "")
    codename = start.get("codename", "")
    loaders = _loader_lookup(bin_root)
    diagnostics: list[str] = []
    tables: dict[str, FsdTableProfile] = {}

    for record in index.fsd_records():
        stem = Path(record.logical_path).stem
        loader_path = _loader_for_resource(stem, loaders)
        resource_path = index.physical_path(record)
        schema_fingerprint, data_hash = "", ""
        try:
            payload = resource_path.read_bytes()
            schema_fingerprint, data_hash = _header_parts(payload)
        except (OSError, CfsdFormatError) as exc:
            diagnostics.append(f"{record.logical_path}: {exc}")
        table = FsdTableProfile(
            name=stem,
            logical_path=record.logical_path,
            hashed_path=record.hashed_path,
            resource_md5=record.md5,
            uncompressed_size=record.uncompressed_size,
            compressed_size=record.compressed_size,
            loader_module=loader_path.stem if loader_path else None,
            loader_path=loader_path,
            resource_path=resource_path,
            schema_fingerprint=schema_fingerprint,
            data_hash=data_hash,
        )
        tables[stem.casefold()] = table
        if loader_path is None:
            diagnostics.append(f"No generated loader for {record.logical_path}")

    blocking_issues, advisory_issues = profiled_build_report(build, tables)
    manifest = _profile_manifest(build)
    if manifest is None:
        compatibility = CompatibilityState.READ_ONLY_BUILD
        diagnostics.extend(blocking_issues)
    elif diagnostics or blocking_issues:
        compatibility = CompatibilityState.INCOMPLETE
        diagnostics.extend(blocking_issues)
    else:
        compatibility = CompatibilityState.SUPPORTED
    # Recorded after the decision above, so content drift never changes it.
    if advisory_issues:
        diagnostics.append(
            f"{len(advisory_issues)} table(s) differ in content from the "
            "profiled baseline, which is expected on a client carrying an "
            "Elysian or Serenity layer. Content drift alone does not block "
            "writes; writes stay gated on matching layouts and compiler proofs."
        )

    profile = BuildProfile(
        profile_id=f"client-{build or 'unknown'}",
        build=build,
        version=version,
        codename=codename,
        client_root=index.client_root,
        tq_root=tq_root,
        bin_root=bin_root,
        resfiles_root=index.client_root / "ResFiles",
        resource_index_path=tq_root / "resfileindex.txt",
        tables=tables,
        compatibility=compatibility,
        diagnostics=diagnostics,
        app_name=start.get("appname", ""),
        branch=start.get("branch", ""),
    )
    from .verification_store import load_cached_verification

    load_cached_verification(profile)
    return profile
