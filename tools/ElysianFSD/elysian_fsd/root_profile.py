from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Any

from .binary import CfsdFormatError, CfsdHeader, CfsdRootIndex
from .cfsd_shadow import CfsdEncodingError


@dataclass(frozen=True, slots=True)
class RootLayout:
    kind: str
    key_kind: str | None
    stride: int | None
    row_count: int | None
    bucket_count: int | None

    @property
    def editable_mapping(self) -> bool:
        return (
            self.kind == "optimized-dict"
            and self.key_kind in {"integer", "string"}
            and self.stride is not None
        )


def _physical_ends(offsets: tuple[int, ...], body_length: int) -> dict[int, int]:
    physical = sorted(set(offsets))
    return {
        pointer: (
            physical[index + 1] - 8
            if index + 1 < len(physical)
            else body_length
        )
        for index, pointer in enumerate(physical)
    }


def _read_string(body: bytes, record: int) -> str:
    pointer = struct.unpack_from("<Q", body, record)[0]
    if pointer < 8 or pointer > len(body):
        raise CfsdEncodingError("root string-key pointer is invalid")
    length = struct.unpack_from("<Q", body, pointer - 8)[0]
    if pointer + length > len(body):
        raise CfsdEncodingError("root string key extends beyond the body")
    return body[pointer:pointer + length].decode("utf-8")


def _keys_at_stride(
    body: bytes,
    offsets: tuple[int, ...],
    stride: int,
    key_kind: str,
) -> list[int | str] | None:
    result: list[int | str] = []
    try:
        for pointer in offsets:
            count = struct.unpack_from("<Q", body, pointer - 8)[0]
            if pointer + count * stride > len(body):
                return None
            for index in range(count):
                record = pointer + index * stride
                if key_kind == "integer":
                    result.append(struct.unpack_from("<I", body, record)[0])
                else:
                    result.append(_read_string(body, record))
    except (struct.error, UnicodeDecodeError, CfsdEncodingError):
        return None
    return result


def infer_root_layout(payload: bytes, records: Any) -> RootLayout:
    if not isinstance(records, dict):
        return RootLayout("object", None, None, None, None)
    if not records:
        raise CfsdEncodingError("empty mapping roots need an explicit profile override")
    keys = list(records)
    if all(isinstance(key, int) and not isinstance(key, bool) for key in keys):
        key_kind = "integer"
    elif all(isinstance(key, str) for key in keys):
        key_kind = "string"
    else:
        raise CfsdEncodingError("mixed root key types are unsupported")
    try:
        header = CfsdHeader.parse(payload)
        root = CfsdRootIndex.parse(payload, header)
    except CfsdFormatError as exc:
        raise CfsdEncodingError(str(exc)) from exc
    body = payload[32:]
    row_count, bucket_count = root.row_count, root.bucket_count
    if row_count != len(records):
        raise CfsdEncodingError(
            f"binary/export root count mismatch: {row_count}/{len(records)}"
        )
    if bucket_count == 0:
        raise CfsdEncodingError("a non-empty mapping root must have lookup buckets")
    offsets = root.bucket_offsets
    total_rows = 0
    occupied: set[int] = set()
    for pointer in offsets:
        if pointer < 8 or pointer > len(body):
            raise CfsdEncodingError(f"root bucket pointer is invalid: {pointer}")
        count = struct.unpack_from("<Q", body, pointer - 8)[0]
        if count > row_count:
            raise CfsdEncodingError(f"root bucket row count exceeds the root: {count}")
        if count and pointer in occupied:
            raise CfsdEncodingError("multiple root buckets share a non-empty record array")
        if count:
            occupied.add(pointer)
        total_rows += count
    if total_rows != row_count:
        raise CfsdEncodingError(
            f"root bucket counts disagree with the root: {total_rows}/{row_count}"
        )
    ends = _physical_ends(offsets, len(body))
    candidates: set[int] = set()
    end_candidates: set[int] = set()
    for pointer in set(offsets):
        count = struct.unpack_from("<Q", body, pointer - 8)[0]
        if not count:
            continue
        end = ends[pointer]
        if (end - pointer) % count == 0:
            end_candidates.add((end - pointer) // count)
        scan_end = min(end, pointer + min(4096 * count, end - pointer))
        for location in range(pointer, scan_end - 7, 4):
            value = struct.unpack_from("<Q", body, location)[0]
            if not (pointer + 8 <= value <= end):
                continue
            nested_count = struct.unpack_from("<Q", body, value - 8)[0]
            if nested_count >= 100_000_000 or value + nested_count > len(body):
                continue
            fixed_length = value - 8 - pointer
            if (
                fixed_length > 0
                and fixed_length % count == 0
                and (fixed_length // count) % 4 == 0
            ):
                candidates.add(fixed_length // count)
    candidates.update(end_candidates)
    expected = set(keys)
    for stride in sorted(value for value in candidates if 4 <= value <= 4096):
        found = _keys_at_stride(body, offsets, stride, key_kind)
        if found is not None and len(found) == len(keys) and set(found) == expected:
            return RootLayout(
                "optimized-dict", key_kind, stride, row_count, bucket_count
            )
    raise CfsdEncodingError("could not infer and validate the fixed root record stride")

