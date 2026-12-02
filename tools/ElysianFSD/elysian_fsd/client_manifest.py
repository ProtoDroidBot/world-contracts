from __future__ import annotations

import hashlib
import re
import struct
from dataclasses import dataclass
from pathlib import PurePosixPath


MANIFEST_VERSION = 4
RESOURCE_INDEX_ENTRY = "app:/resfileindex.txt"


class ClientManifestError(ValueError):
    """The client manifest cannot be safely inspected or updated."""


@dataclass(frozen=True, slots=True)
class ClientManifestEntry:
    name: str
    normalized_name: str
    flags: int
    digest_offset: int | None
    digest_length: int | None


@dataclass(frozen=True, slots=True)
class ParsedClientManifest:
    entries: tuple[ClientManifestEntry, ...]
    trailer_offset: int
    trailer: bytes
    version: int


@dataclass(frozen=True, slots=True)
class ClientManifestUpdate:
    payload: bytes
    entry_name: str
    original_digest: str
    replacement_digest: str
    changed: bool


def _normalize_direct_name(name: str) -> str:
    normalized = name.replace("\\", "/")
    match = re.fullmatch(r"(?i)(root|app|bin):/(.+)", normalized)
    if not match:
        raise ClientManifestError(f"Unsupported manifest path: {name!r}")
    scheme = match.group(1).lower()
    relative = PurePosixPath(match.group(2))
    if relative.is_absolute() or not relative.parts:
        raise ClientManifestError(f"Invalid manifest path: {name!r}")
    if any(part in {"", ".", ".."} or ":" in part for part in relative.parts):
        raise ClientManifestError(f"Manifest path escapes the client root: {name!r}")
    return f"{scheme}:/{'/'.join(relative.parts)}"


def _normalize_entry_name(name: str, flags: int) -> str:
    if flags == 0:
        return _normalize_direct_name(name)
    if flags != 1:
        raise ClientManifestError(
            f"Unsupported manifest field type {flags} for {name!r}"
        )
    normalized = name.replace("\\", "/")
    match = re.fullmatch(r"(?i)(lib|bin|app|root):(.+)", normalized)
    if not match:
        raise ClientManifestError(f"Invalid manifest alias entry: {name!r}")
    return f"{match.group(1).lower()}:{_normalize_direct_name(match.group(2))}"


def parse_client_manifest(data: bytes) -> ParsedClientManifest:
    if len(data) < 8:
        raise ClientManifestError("manifest.dat is too small")
    version, count = struct.unpack_from("<II", data, 0)
    if version != MANIFEST_VERSION:
        raise ClientManifestError(f"Unsupported manifest.dat version {version}")
    if count <= 0 or count > 100_000:
        raise ClientManifestError(f"Invalid manifest entry count {count}")

    cursor = 8
    entries: list[ClientManifestEntry] = []
    exact_names: set[str] = set()
    normalized_names: dict[str, str] = {}
    for index in range(count):
        if cursor + 8 > len(data):
            raise ClientManifestError(f"manifest.dat ended before entry {index}")
        flags, name_length = struct.unpack_from("<II", data, cursor)
        cursor += 8
        if (
            name_length <= 0
            or name_length > 4096
            or cursor + name_length > len(data)
        ):
            raise ClientManifestError(
                f"Invalid manifest path length at entry {index}"
            )
        try:
            name = data[cursor : cursor + name_length].decode("utf-8", "strict")
        except UnicodeDecodeError as exc:
            raise ClientManifestError(
                f"Invalid UTF-8 manifest path at entry {index}"
            ) from exc
        cursor += name_length
        if name in exact_names:
            raise ClientManifestError(f"Duplicate manifest path: {name!r}")
        exact_names.add(name)

        normalized = _normalize_entry_name(name, flags)
        collision_key = normalized.casefold()
        if collision_key in normalized_names:
            raise ClientManifestError(
                f"Duplicate normalized manifest path: {name!r} and "
                f"{normalized_names[collision_key]!r}"
            )
        normalized_names[collision_key] = name

        digest_offset = None
        digest_length = None
        if flags == 0:
            if cursor + 4 > len(data):
                raise ClientManifestError(
                    f"Missing digest length at manifest entry {index}"
                )
            digest_length = struct.unpack_from("<I", data, cursor)[0]
            cursor += 4
            if digest_length != 32 or cursor + digest_length > len(data):
                raise ClientManifestError(f"Invalid digest at manifest entry {index}")
            digest_offset = cursor
            cursor += digest_length

        entries.append(
            ClientManifestEntry(
                name=name,
                normalized_name=normalized,
                flags=flags,
                digest_offset=digest_offset,
                digest_length=digest_length,
            )
        )

    return ParsedClientManifest(
        entries=tuple(entries),
        trailer_offset=cursor,
        trailer=data[cursor:],
        version=version,
    )


def manifest_file_digest(manifest: bytes, entry_name: str) -> str:
    parsed = parse_client_manifest(manifest)
    entry = _find_digest_entry(parsed, entry_name, required=True)
    assert entry is not None
    assert entry.digest_offset is not None
    return manifest[entry.digest_offset : entry.digest_offset + 32].hex()


def resource_index_digest(manifest: bytes) -> str:
    return manifest_file_digest(manifest, RESOURCE_INDEX_ENTRY)


def update_manifest_file_digest(
    manifest: bytes,
    entry_name: str,
    payload: bytes,
    *,
    required: bool = True,
) -> ClientManifestUpdate | None:
    """Update one direct manifest entry, or return ``None`` when optional."""

    parsed = parse_client_manifest(manifest)
    normalized_entry_name = _normalize_direct_name(entry_name)
    entry = _find_digest_entry(parsed, normalized_entry_name, required=required)
    if entry is None:
        return None
    assert entry.digest_offset is not None
    start = entry.digest_offset
    end = start + 32
    original = manifest[start:end]
    replacement = hashlib.sha256(payload).digest()
    output = bytearray(manifest)
    output[start:end] = replacement

    if bytes(output[parsed.trailer_offset :]) != parsed.trailer:
        raise ClientManifestError("manifest.dat trailer changed unexpectedly")
    changed_indexes = {
        index
        for index, (before, after) in enumerate(zip(manifest, output, strict=True))
        if before != after
    }
    if not changed_indexes.issubset(set(range(start, end))):
        raise ClientManifestError(
            f"manifest.dat changed outside the {normalized_entry_name} digest"
        )

    result = bytes(output)
    reparsed = parse_client_manifest(result)
    updated = _find_digest_entry(
        reparsed, normalized_entry_name, required=True
    )
    assert updated is not None and updated.digest_offset is not None
    if result[updated.digest_offset : updated.digest_offset + 32] != replacement:
        raise ClientManifestError(
            f"manifest.dat {normalized_entry_name} digest did not verify"
        )
    if result[reparsed.trailer_offset :] != parsed.trailer:
        raise ClientManifestError("manifest.dat trailer was not preserved")
    return ClientManifestUpdate(
        payload=result,
        entry_name=entry.name,
        original_digest=original.hex(),
        replacement_digest=replacement.hex(),
        changed=original != replacement,
    )


def update_resource_index_digest(
    manifest: bytes,
    resource_index: bytes,
) -> ClientManifestUpdate:
    """Return a manifest whose app index digest matches ``resource_index``.

    Version, entry structure, path uniqueness, digest width, and trailer bytes
    are all verified before returning. Only the selected 32-byte digest span is
    permitted to differ from the input.
    """

    update = update_manifest_file_digest(
        manifest,
        RESOURCE_INDEX_ENTRY,
        resource_index,
        required=True,
    )
    assert update is not None
    return update


def _find_digest_entry(
    parsed: ParsedClientManifest,
    entry_name: str,
    *,
    required: bool,
) -> ClientManifestEntry | None:
    normalized_entry_name = _normalize_direct_name(entry_name)
    matches = [
        entry
        for entry in parsed.entries
        if entry.normalized_name.casefold() == normalized_entry_name.casefold()
    ]
    if not matches and not required:
        return None
    if len(matches) != 1:
        raise ClientManifestError(
            f"manifest.dat must contain exactly one {normalized_entry_name} entry"
        )
    entry = matches[0]
    if entry.flags != 0 or entry.digest_length != 32 or entry.digest_offset is None:
        raise ClientManifestError(
            f"manifest.dat {normalized_entry_name} entry has no SHA-256 digest"
        )
    return entry
