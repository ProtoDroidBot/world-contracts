from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Callable, Iterable


HEADER_SIZE = 32
ROOT_HEADER_SIZE = 24


class CfsdEncodingError(RuntimeError):
    """The binary does not match the profiled build-3444265 cFSD layout."""


@dataclass(slots=True)
class ShadowContext:
    key: int | str
    record_offset: int
    bucket_offset: int
    bucket_count: int
    fixed_stride: int
    old_bucket_offset: int
    old_nested_start: int
    old_bucket_end: int
    nested_start: int
    nested_end: int
    relocated_pointers: list[tuple[int, int, int]] = field(default_factory=list)


Mutator = Callable[[bytearray, ShadowContext], None]


def cfsd_content_hash(body: bytes | bytearray) -> int:
    """Return the exact unsigned 64-bit cFSD content hash for this build."""
    value = 37
    for byte in body:
        value = ((value * 0xD32B) ^ (byte * 0x12CA3)) & 0xFFFFFFFFFFFFFFFF
    return value


def cfsd_string_key_hash(value: str | bytes) -> int:
    """Hash used by SemiFastStringLoadingHashedOffsetLookup.

    The loader samples at most ten-ish bytes for long keys. Characters are
    signed in the native routine; UTF-8 bytes >= 0x80 are sign-extended before
    the 32-bit XOR.
    """
    encoded = value.encode("utf-8") if isinstance(value, str) else bytes(value)
    result = 0x811C9DC5
    step = len(encoded) // 10 + 1
    for index in range(0, len(encoded), step):
        character = encoded[index]
        signed = character if character < 0x80 else character - 0x100
        result = ((result * 0x01000193) & 0xFFFFFFFF) ^ (signed & 0xFFFFFFFF)
    return result & 0xFFFFFFFF


def _u64(value: bytes | bytearray, offset: int) -> int:
    if offset < 0 or offset + 8 > len(value):
        raise CfsdEncodingError(f"uint64 read outside body at {offset}")
    return struct.unpack_from("<Q", value, offset)[0]


def _put_u64(value: bytearray, offset: int, number: int) -> None:
    if offset < 0 or offset + 8 > len(value):
        raise CfsdEncodingError(f"uint64 write outside body at {offset}")
    struct.pack_into("<Q", value, offset, number)


def _split(payload: bytes) -> tuple[bytearray, bytearray]:
    if len(payload) < HEADER_SIZE + ROOT_HEADER_SIZE:
        raise CfsdEncodingError("cFSD payload is shorter than its header")
    header = bytearray(payload[:HEADER_SIZE])
    body_length = _u64(header, 24)
    body = bytearray(payload[HEADER_SIZE:])
    if body_length != len(body):
        raise CfsdEncodingError(
            f"cFSD body length is {body_length}, physical length is {len(body)}"
        )
    root_offset, _row_count, bucket_count = struct.unpack_from("<QQQ", body, 0)
    if root_offset < ROOT_HEADER_SIZE or root_offset + bucket_count * 8 > len(body):
        raise CfsdEncodingError("root bucket index is outside the cFSD body")
    return header, body


def _finish(header: bytearray, body: bytearray) -> bytes:
    # Exact build-3444265 content hash recovered from generated loader code.
    # Arithmetic is unsigned 64-bit at each step.
    header[16:24] = struct.pack("<Q", cfsd_content_hash(body))
    _put_u64(header, 24, len(body))
    return bytes(header + body)


def _root(body: bytearray) -> tuple[int, int, int, list[int]]:
    root_offset, row_count, bucket_count = struct.unpack_from("<QQQ", body, 0)
    offsets = list(struct.unpack_from(f"<{bucket_count}Q", body, root_offset))
    for offset in offsets:
        if offset < 8 or offset > len(body):
            raise CfsdEncodingError(f"invalid root bucket offset {offset}")
        count = _u64(body, offset - 8)
        if count > row_count:
            raise CfsdEncodingError(
                f"bucket at {offset} has impossible count {count}/{row_count}"
            )
    return root_offset, row_count, bucket_count, offsets


def _bucket_end(body: bytearray, offsets: Iterable[int], pointer: int) -> int:
    # Shadow buckets are appended out of index order, so the next physical
    # bucket—not the next hash slot—is the correct boundary.
    greater = [value for value in offsets if value > pointer]
    return (min(greater) - 8) if greater else len(body)


def _find_record(
    body: bytearray,
    pointer: int,
    count: int,
    stride: int,
    key: int,
) -> int:
    if pointer + count * stride > len(body):
        raise CfsdEncodingError("fixed bucket records extend outside the body")
    for index in range(count):
        offset = pointer + index * stride
        if struct.unpack_from("<I", body, offset)[0] == key:
            return offset
    raise KeyError(key)


def integer_root_keys(payload: bytes, stride: int) -> tuple[int, ...]:
    """Return every key from a profiled integer-keyed optimized root."""
    _header, body = _split(payload)
    _root_offset, row_count, _bucket_count, offsets = _root(body)
    keys: list[int] = []
    for pointer in offsets:
        count = _u64(body, pointer - 8)
        if pointer + count * stride > len(body):
            raise CfsdEncodingError(
                "fixed bucket records extend outside the body"
            )
        keys.extend(
            struct.unpack_from("<I", body, pointer + index * stride)[0]
            for index in range(count)
        )
    if len(keys) != row_count or len(set(keys)) != row_count:
        raise CfsdEncodingError(
            "integer root row count or key uniqueness is invalid"
        )
    return tuple(sorted(keys))


def _record_string(body: bytearray, record: int) -> str:
    pointer = _u64(body, record)
    if pointer < 8 or pointer > len(body):
        raise CfsdEncodingError(f"string-key pointer is invalid: {pointer}")
    length = _u64(body, pointer - 8)
    if pointer + length > len(body):
        raise CfsdEncodingError("string key extends outside the body")
    try:
        return bytes(body[pointer:pointer + length]).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CfsdEncodingError("string root key is not UTF-8") from exc


def _find_string_record(
    body: bytearray,
    pointer: int,
    count: int,
    stride: int,
    key: str,
) -> int:
    if pointer + count * stride > len(body):
        raise CfsdEncodingError("fixed bucket records extend outside the body")
    for index in range(count):
        offset = pointer + index * stride
        if _record_string(body, offset) == key:
            return offset
    raise KeyError(key)


def _append_padding_for_pointer(body: bytearray, pointer_modulo: int) -> int:
    pointer_modulo %= 8
    while (len(body) + 8) % 8 != pointer_modulo:
        body.append(0)
    return len(body) + 8


def append_vector(
    body: bytearray,
    payload: bytes,
    count: int,
    *,
    pointer_modulo: int = 0,
) -> int:
    """Append a cFSD vector and return the pointer to its first element."""
    pointer = _append_padding_for_pointer(body, pointer_modulo)
    body.extend(struct.pack("<Q", count))
    if len(body) != pointer:
        raise AssertionError("vector count/pointer layout drifted")
    body.extend(payload)
    return pointer


def _relocate(
    value: int,
    segments: list[tuple[int, int, int]],
) -> int | None:
    for old_start, old_end, new_start in segments:
        if old_start <= value < old_end:
            return new_start + value - old_start
    return None


def _relocate_region(
    body: bytearray,
    start: int,
    end: int,
    segments: list[tuple[int, int, int]],
    excluded_locations: set[int] | None = None,
    protected_values: set[int] | None = None,
) -> list[tuple[int, int, int]]:
    candidates: list[tuple[int, int, int]] = []
    excluded = excluded_locations or set()
    protected = protected_values or set()
    snapshot = bytes(body[start:end])
    # Build 3444265 generated layouts place all offsets on four-byte
    # boundaries, including packed objects whose QWORD is not 8-byte aligned.
    for location in range(start, end - 7, 4):
        if location in excluded:
            continue
        old = struct.unpack_from("<Q", snapshot, location - start)[0]
        if old in protected:
            continue
        # All observed generated-loader offsets in build 3444265 are
        # four-byte aligned. Without this guard, a trailing ASCII byte plus
        # zero padding (for example ``b"s\0\0..."`` == 115) can look like a
        # small in-range pointer and corrupt copied string payloads.
        if old % 4:
            continue
        # Generated-loader references point at cFSD vectors whose element or
        # byte count is stored in the preceding QWORD. Scalar values can
        # coincidentally be aligned and fall inside the copied source range
        # (billboards contains a literal 52, for example); the preceding bytes
        # then cannot be a plausible vector count.
        if old < 8 or old > len(body) or _u64(body, old - 8) > len(body):
            continue
        new = _relocate(old, segments)
        if new is not None and new != old:
            candidates.append((location, old, new))
    # Every cFSD vector stores its count immediately before its data pointer.
    # Counts are copied into the same region as their payload and can
    # themselves resemble offsets (clientLocationLists has a list length of
    # 112, for example). A true relocated pointer tells us exactly where that
    # copied count lives, so never rewrite those QWORDs as references.
    copied_count_locations = {
        new - 8
        for _location, _old, new in candidates
        if start <= new - 8 < end
    }
    changes = [
        candidate
        for candidate in candidates
        if candidate[0] not in copied_count_locations
    ]
    for location, _old, new in changes:
        _put_u64(body, location, new)
    return changes


def _opaque_string_locations(
    body: bytearray,
    start: int,
    end: int,
    strings: set[bytes] | None,
) -> set[int]:
    """Exclude decoded, length-prefixed text from opaque pointer discovery."""
    if not strings:
        return set()
    lengths = {len(value) for value in strings if value}
    excluded: set[int] = set()
    for count_location in range(start, end - 7, 4):
        length = _u64(body, count_location)
        pointer = count_location + 8
        if length not in lengths or pointer + length > end:
            continue
        if bytes(body[pointer:pointer + length]) not in strings:
            continue
        # A QWORD that overlaps string bytes is data even when a padded ASCII
        # suffix happens to equal a valid aligned offset ("t" is 116).
        excluded.update(range(max(start, pointer - 4), pointer + length, 4))
    return excluded


def _relocate_external_region(
    body: bytearray,
    start: int,
    end: int,
    source_body: bytes | bytearray,
    segments: list[tuple[int, int, int]],
    excluded_locations: set[int] | None = None,
    protected_values: set[int] | None = None,
    vector_lengths: set[int] | None = None,
) -> list[tuple[int, int, int]]:
    """Relocate copied pointers whose original graph lives in another cFSD.

    The ordinary relocator validates vector pointers against ``body``. During
    a schema-identical cross-build transplant the copied QWORDs still point
    into ``source_body``, so their vector counts must be validated there until
    they are rewritten into the target append region.
    """
    candidates: list[tuple[int, int, int]] = []
    excluded = excluded_locations or set()
    protected = protected_values or set()
    snapshot = bytes(body[start:end])
    for location in range(start, end - 7, 4):
        if location in excluded:
            continue
        old = struct.unpack_from("<Q", snapshot, location - start)[0]
        if old in protected or old % 4:
            continue
        if (
            old < 8
            or old > len(source_body)
            or _u64(source_body, old - 8) > len(source_body)
        ):
            continue
        new = _relocate(old, segments)
        if new is not None and new != old:
            candidates.append((location, old, new))
    # A candidate vetoes the QWORD before its data, because that QWORD is the
    # vector's count and a count can itself look like an offset. Over a whole
    # embedded table most candidates are false -- any aligned scalar in range
    # qualifies -- and a false one vetoing a true pointer is silent corruption
    # the client only reports as an access violation. So when the caller can
    # say which counts this table actually contains, a candidate only gets a
    # veto if its own count is one of them.
    #
    # `requiredskillsindex` 90329 is the case that found this: the scalar
    # 20280 at offset 235744 read as a pointer, and vetoed the real pointer at
    # 20272 on a claimed count of 20392 -- a vector length no record in the
    # table has.
    copied_count_locations = {
        new - 8
        for _location, old, new in candidates
        if start <= new - 8 < end
        and (
            vector_lengths is None
            or _u64(source_body, old - 8) in vector_lengths
        )
    }
    changes = [
        candidate
        for candidate in candidates
        if candidate[0] not in copied_count_locations
    ]
    for location, _old, new in changes:
        _put_u64(body, location, new)
    return changes


def _shadow_existing_bucket(
    header: bytearray,
    body: bytearray,
    key: int,
    stride: int,
    protected_values: set[int] | None = None,
) -> ShadowContext:
    root_offset, _row_count, bucket_count, offsets = _root(body)
    bucket = key % bucket_count
    old_pointer = offsets[bucket]
    count = _u64(body, old_pointer - 8)
    record = _find_record(body, old_pointer, count, stride, key)
    old_nested = old_pointer + count * stride
    old_end = _bucket_end(body, offsets, old_pointer)
    if old_nested > old_end:
        raise CfsdEncodingError("fixed records overlap the next bucket")

    new_pointer = append_vector(
        body,
        bytes(body[old_pointer:old_end]),
        count,
        pointer_modulo=old_pointer % 8,
    )
    new_record = new_pointer + (record - old_pointer)
    new_nested = new_pointer + (old_nested - old_pointer)
    new_end = new_pointer + (old_end - old_pointer)
    segments = [
        (old_nested, old_end, new_nested),
    ]
    fixed_changes = _relocate_region(
        body,
        new_pointer,
        new_nested,
        segments,
        {
            new_pointer + index * stride
            for index in range(count)
        },
    )
    graph_changes = _relocate_region(
        body,
        new_nested,
        new_end,
        segments,
        {
            new - 8
            for _location, _old, new in fixed_changes
        },
        protected_values,
    )
    relocated = [*fixed_changes, *graph_changes]
    _put_u64(body, root_offset + bucket * 8, new_pointer)
    return ShadowContext(
        key=key,
        record_offset=new_record,
        bucket_offset=new_pointer,
        bucket_count=count,
        fixed_stride=stride,
        old_bucket_offset=old_pointer,
        old_nested_start=old_nested,
        old_bucket_end=old_end,
        nested_start=new_nested,
        nested_end=new_end,
        relocated_pointers=relocated,
    )


def rewrite_integer_record(
    payload: bytes,
    key: int,
    stride: int,
    mutator: Mutator,
    *,
    protected_values: set[int] | None = None,
) -> bytes:
    """Privatize one root bucket, mutate its selected record, and finalize."""
    header, body = _split(payload)
    context = _shadow_existing_bucket(
        header,
        body,
        key,
        stride,
        protected_values,
    )
    mutator(body, context)
    return _finish(header, body)


def rewrite_integer_records_bulk(
    payload: bytes,
    keys: Iterable[int],
    stride: int,
    mutator: Callable[[bytearray, dict[int, ShadowContext]], None],
    *,
    record_protected_values: dict[int, set[int]] | None = None,
) -> bytes:
    """Privatize and mutate every requested record one bucket at a time.

    Rewriting one record per pass repeatedly copies and hashes the complete
    payload. That becomes quadratic for table-wide maintenance operations.
    Records that share a hash bucket can safely share one replacement bucket,
    so copy each affected bucket once and finalize the payload once.
    """
    requested = tuple(int(key) for key in keys)
    if not requested:
        return payload
    if len(set(requested)) != len(requested):
        raise KeyError("duplicate integer record requested")

    header, body = _split(payload)
    _root_offset, _row_count, bucket_count, _offsets = _root(body)
    grouped: dict[int, list[int]] = {}
    for key in requested:
        if not 0 <= key <= 0xFFFFFFFF:
            raise CfsdEncodingError(
                "profiled integer keys are unsigned 32-bit"
            )
        grouped.setdefault(key % bucket_count, []).append(key)

    for bucket, bucket_keys in sorted(grouped.items()):
        root_offset, _row_count, _bucket_count, offsets = _root(body)
        old_pointer = offsets[bucket]
        count = _u64(body, old_pointer - 8)
        old_records = {
            key: _find_record(body, old_pointer, count, stride, key)
            for key in bucket_keys
        }
        old_nested = old_pointer + count * stride
        old_end = _bucket_end(body, offsets, old_pointer)
        if old_nested > old_end:
            raise CfsdEncodingError(
                "fixed records overlap the next bucket"
            )

        new_pointer = append_vector(
            body,
            bytes(body[old_pointer:old_end]),
            count,
            pointer_modulo=old_pointer % 8,
        )
        new_nested = new_pointer + old_nested - old_pointer
        new_end = new_pointer + old_end - old_pointer
        segments = [(old_nested, old_end, new_nested)]
        fixed_changes = _relocate_region(
            body,
            new_pointer,
            new_nested,
            segments,
            {
                new_pointer + index * stride
                for index in range(count)
            },
        )
        protected: set[int] = set()
        for key in bucket_keys:
            protected.update(
                (record_protected_values or {}).get(key, set())
            )
        graph_changes = _relocate_region(
            body,
            new_nested,
            new_end,
            segments,
            {
                new - 8
                for _location, _old, new in fixed_changes
            },
            protected,
        )
        relocated = [*fixed_changes, *graph_changes]
        _put_u64(body, root_offset + bucket * 8, new_pointer)
        contexts = {
            key: ShadowContext(
                key=key,
                record_offset=(
                    new_pointer + old_records[key] - old_pointer
                ),
                bucket_offset=new_pointer,
                bucket_count=count,
                fixed_stride=stride,
                old_bucket_offset=old_pointer,
                old_nested_start=old_nested,
                old_bucket_end=old_end,
                nested_start=new_nested,
                nested_end=new_end,
                relocated_pointers=relocated,
            )
            for key in bucket_keys
        }
        mutator(body, contexts)

    return _finish(header, body)


def rewrite_string_record(
    payload: bytes,
    key: str,
    stride: int,
    mutator: Mutator,
    *,
    protected_values: set[int] | None = None,
) -> bytes:
    """Privatize one string-keyed root bucket, mutate its record, and finalize."""
    header, body = _split(payload)
    root_offset, _row_count, bucket_count, offsets = _root(body)
    bucket = cfsd_string_key_hash(key) % bucket_count
    old_pointer = offsets[bucket]
    count = _u64(body, old_pointer - 8)
    record = _find_string_record(body, old_pointer, count, stride, key)
    old_nested = old_pointer + count * stride
    old_end = _bucket_end(body, offsets, old_pointer)
    new_pointer = append_vector(
        body,
        bytes(body[old_pointer:old_end]),
        count,
        pointer_modulo=old_pointer % 8,
    )
    new_record = new_pointer + record - old_pointer
    new_nested = new_pointer + old_nested - old_pointer
    new_end = new_pointer + old_end - old_pointer
    fixed_changes = _relocate_region(
        body,
        new_pointer,
        new_nested,
        [
            (old_nested, old_end, new_nested),
        ],
    )
    graph_changes = _relocate_region(
        body,
        new_nested,
        new_end,
        [(old_nested, old_end, new_nested)],
        {
            new - 8
            for _location, _old, new in fixed_changes
        },
        protected_values,
    )
    relocated = [*fixed_changes, *graph_changes]
    _put_u64(body, root_offset + bucket * 8, new_pointer)
    context = ShadowContext(
        key=key,
        record_offset=new_record,
        bucket_offset=new_pointer,
        bucket_count=count,
        fixed_stride=stride,
        old_bucket_offset=old_pointer,
        old_nested_start=old_nested,
        old_bucket_end=old_end,
        nested_start=new_nested,
        nested_end=new_end,
        relocated_pointers=relocated,
    )
    mutator(body, context)
    return _finish(header, body)


def finalize_cfsd_payload(payload: bytes | bytearray) -> bytes:
    raw = bytes(payload)
    if len(raw) < HEADER_SIZE + ROOT_HEADER_SIZE:
        raise CfsdEncodingError("cFSD payload is shorter than its header")
    # Candidate writers may append a replacement vector before the header's
    # body-length field can be refreshed.  _finish is the canonical point that
    # recalculates both that length and the build-3444265 content hash.
    header = bytearray(raw[:HEADER_SIZE])
    body = bytearray(raw[HEADER_SIZE:])
    return _finish(header, body)


def clone_integer_record(
    payload: bytes,
    source_key: int,
    target_key: int,
    stride: int,
    mutator: Mutator | None = None,
    *,
    protected_values: set[int] | None = None,
    protected_strings: set[bytes] | None = None,
) -> bytes:
    """Clone an integer-keyed root record into an append-only shadow bucket.

    Both the target bucket and the source record's nested graph become private.
    No baseline byte is shifted, and the only original index mutation is the
    target bucket pointer plus the root row count.
    """
    header, body = _split(payload)
    root_offset, row_count, bucket_count, offsets = _root(body)
    if not (0 <= source_key <= 0xFFFFFFFF and 0 <= target_key <= 0xFFFFFFFF):
        raise CfsdEncodingError("profiled integer keys are unsigned 32-bit")
    try:
        target_pointer = offsets[target_key % bucket_count]
        target_count = _u64(body, target_pointer - 8)
        _find_record(body, target_pointer, target_count, stride, target_key)
    except KeyError:
        pass
    else:
        raise KeyError(f"target key already exists: {target_key}")

    source_pointer = offsets[source_key % bucket_count]
    source_count = _u64(body, source_pointer - 8)
    source_record = _find_record(
        body, source_pointer, source_count, stride, source_key
    )
    source_nested = source_pointer + source_count * stride
    source_end = _bucket_end(body, offsets, source_pointer)
    if source_nested > source_end:
        raise CfsdEncodingError("source fixed records overlap the next bucket")

    target_nested = target_pointer + target_count * stride
    target_end = _bucket_end(body, offsets, target_pointer)
    if target_nested > target_end:
        raise CfsdEncodingError("target fixed records overlap the next bucket")

    target_fixed = bytes(body[target_pointer:target_nested])
    source_fixed = bytes(body[source_record:source_record + stride])
    target_graph = bytes(body[target_nested:target_end])
    source_graph = bytes(body[source_nested:source_end])

    new_pointer = _append_padding_for_pointer(body, target_pointer % 8)
    body.extend(struct.pack("<Q", target_count + 1))
    if len(body) != new_pointer:
        raise AssertionError("shadow bucket pointer drifted")
    body.extend(target_fixed)
    new_record = len(body)
    body.extend(source_fixed)
    new_target_nested = len(body)
    body.extend(target_graph)
    new_target_end = len(body)

    while len(body) % 8 != source_nested % 8:
        body.append(0)
    new_source_nested = len(body)
    body.extend(source_graph)
    new_end = len(body)

    target_segments = [
        (target_nested, target_end, new_target_nested),
    ]
    source_segments = [
        (source_nested, source_end, new_source_nested),
    ]
    target_fixed_changes = _relocate_region(
        body,
        new_pointer,
        new_record,
        target_segments,
        {
            new_pointer + index * stride
            for index in range(target_count)
        },
    )
    source_fixed_changes = _relocate_region(
        body,
        new_record,
        new_target_nested,
        source_segments,
        {new_record},
    )
    target_count_locations = {
        new - 8 for _location, _old, new in target_fixed_changes
    }
    source_count_locations = {
        new - 8 for _location, _old, new in source_fixed_changes
    }
    target_graph_changes = _relocate_region(
        body,
        new_target_nested,
        new_target_end,
        target_segments,
        target_count_locations | _opaque_string_locations(
            body, new_target_nested, new_target_end, protected_strings
        ),
        protected_values,
    )
    source_graph_changes = _relocate_region(
        body,
        new_source_nested,
        new_end,
        source_segments,
        source_count_locations | _opaque_string_locations(
            body, new_source_nested, new_end, protected_strings
        ),
        protected_values,
    )
    relocated = [
        *target_fixed_changes,
        *source_fixed_changes,
        *target_graph_changes,
        *source_graph_changes,
    ]
    struct.pack_into("<I", body, new_record, target_key)
    _put_u64(body, root_offset + (target_key % bucket_count) * 8, new_pointer)
    _put_u64(body, 8, row_count + 1)

    context = ShadowContext(
        key=target_key,
        record_offset=new_record,
        bucket_offset=new_pointer,
        bucket_count=target_count + 1,
        fixed_stride=stride,
        old_bucket_offset=source_pointer,
        old_nested_start=source_nested,
        old_bucket_end=source_end,
        nested_start=new_source_nested,
        nested_end=new_end,
        relocated_pointers=relocated,
    )
    if mutator:
        mutator(body, context)
    return _finish(header, body)


def transplant_integer_record(
    target_payload: bytes,
    source_payload: bytes,
    source_key: int,
    target_key: int,
    stride: int,
    *,
    protected_values: set[int] | None = None,
) -> bytes:
    """Import one encoded record from a schema-identical cFSD payload.

    This is the build-migration counterpart to :func:`clone_integer_record`.
    It preserves the source record and its nested graph byte-for-byte apart
    from relocating offsets into a private target shadow bucket. The target's
    existing rows and nested graphs remain untouched.
    """
    if target_payload[:16] != source_payload[:16]:
        raise CfsdEncodingError(
            "cross-build transplant requires identical schema fingerprints"
        )
    target_header, body = _split(target_payload)
    _source_header, source_body = _split(source_payload)
    (
        target_root_offset,
        target_row_count,
        target_bucket_count,
        target_offsets,
    ) = _root(body)
    (
        _source_root_offset,
        _source_row_count,
        source_bucket_count,
        source_offsets,
    ) = _root(source_body)
    if not (
        0 <= source_key <= 0xFFFFFFFF
        and 0 <= target_key <= 0xFFFFFFFF
    ):
        raise CfsdEncodingError("profiled integer keys are unsigned 32-bit")

    target_bucket = target_key % target_bucket_count
    target_pointer = target_offsets[target_bucket]
    target_count = _u64(body, target_pointer - 8)
    try:
        _find_record(
            body, target_pointer, target_count, stride, target_key
        )
    except KeyError:
        pass
    else:
        raise KeyError(f"target key already exists: {target_key}")

    source_pointer = source_offsets[source_key % source_bucket_count]
    source_count = _u64(source_body, source_pointer - 8)
    source_record = _find_record(
        source_body, source_pointer, source_count, stride, source_key
    )
    source_nested = source_pointer + source_count * stride
    source_end = _bucket_end(
        source_body, source_offsets, source_pointer
    )
    target_nested = target_pointer + target_count * stride
    target_end = _bucket_end(body, target_offsets, target_pointer)
    if source_nested > source_end or target_nested > target_end:
        raise CfsdEncodingError("fixed records overlap a neighboring bucket")

    new_pointer = _append_padding_for_pointer(
        body, target_pointer % 8
    )
    body.extend(struct.pack("<Q", target_count + 1))
    body.extend(bytes(body[target_pointer:target_nested]))
    new_record = len(body)
    body.extend(
        bytes(source_body[source_record:source_record + stride])
    )
    new_target_nested = len(body)
    body.extend(bytes(body[target_nested:target_end]))
    new_target_end = len(body)
    while len(body) % 8 != source_nested % 8:
        body.append(0)
    new_source_nested = len(body)
    body.extend(bytes(source_body[source_nested:source_end]))
    new_end = len(body)

    target_segments = [
        (target_nested, target_end, new_target_nested),
    ]
    source_segments = [
        (source_nested, source_end, new_source_nested),
    ]
    target_fixed_changes = _relocate_region(
        body,
        new_pointer,
        new_record,
        target_segments,
        {
            new_pointer + index * stride
            for index in range(target_count)
        },
    )
    source_fixed_changes = _relocate_external_region(
        body,
        new_record,
        new_target_nested,
        source_body,
        source_segments,
        {new_record},
        protected_values,
    )
    _relocate_region(
        body,
        new_target_nested,
        new_target_end,
        target_segments,
        {
            new - 8
            for _location, _old, new in target_fixed_changes
        },
        protected_values,
    )
    _relocate_external_region(
        body,
        new_source_nested,
        new_end,
        source_body,
        source_segments,
        {
            new - 8
            for _location, _old, new in source_fixed_changes
        },
        protected_values,
    )
    struct.pack_into("<I", body, new_record, target_key)
    _put_u64(
        body,
        target_root_offset + target_bucket * 8,
        new_pointer,
    )
    _put_u64(body, 8, target_row_count + 1)
    return _finish(target_header, body)


def transplant_integer_records_bulk(
    target_payload: bytes,
    source_payload: bytes,
    keys: Iterable[int],
    stride: int,
    *,
    protected_values: set[int] | None = None,
    record_protected_values: dict[int, set[int]] | None = None,
    record_request_protected_values: dict[int, set[int]] | None = None,
    protected_strings: set[bytes] | None = None,
    record_vector_lengths: dict[int, set[int]] | None = None,
    table_vector_lengths: set[int] | None = None,
    source_stride: int | None = None,
    record_transform: Callable[[int, bytes], bytes] | None = None,
    key_map: dict[int, int] | None = None,
    requested_target_keys: Iterable[int] | None = None,
    record_request_transform: Callable[[int, int, bytes], bytes] | None = None,
) -> bytes:
    """Import records while retaining one relocated shared source graph.

    ``key_map`` optionally places a source row under another integer key while
    retaining source-key ownership for protected-value and vector metadata.
    ``requested_target_keys`` is the parallel form used when one proven source
    template must be cloned to several distinct destination keys.
    ``record_request_protected_values`` supplies per-clone scalar values keyed
    by those destination keys; unlike source-key metadata, it does not combine
    unrelated projected records that happened to use the same template.
    Some generated tables pool optional strings outside the physical hash
    bucket that owns a record. Embedding the complete source body once keeps
    those shared references exact without duplicating the source payload for
    every imported key.
    """
    if target_payload[:16] != source_payload[:16]:
        raise CfsdEncodingError(
            "cross-build transplant requires identical schema fingerprints"
        )
    target_stride = int(stride)
    source_stride = int(source_stride or target_stride)
    shares_target_graph = (
        target_stride == source_stride and target_payload == source_payload
    )
    requested = tuple(int(key) for key in keys)
    explicit_targets = (
        tuple(int(key) for key in requested_target_keys)
        if requested_target_keys is not None
        else None
    )
    if explicit_targets is not None:
        if key_map:
            raise CfsdEncodingError(
                "use key_map or requested_target_keys, not both"
            )
        if len(explicit_targets) != len(requested):
            raise CfsdEncodingError(
                "requested_target_keys must parallel the requested source keys"
            )
    target_header, body = _split(target_payload)
    _source_header, source_body = _split(source_payload)
    (
        _source_root_offset,
        _source_row_count,
        source_bucket_count,
        source_offsets,
    ) = _root(source_body)
    imported_records: list[tuple[int, int, int, int, bool]] = []
    (
        target_root_offset,
        _target_row_count,
        target_bucket_count,
        target_offsets,
    ) = _root(body)
    grouped: dict[int, list[tuple[int, int, bytes, bool]]] = {}
    source_graph_relocations: dict[
        int, tuple[tuple[int, int], ...]
    ] = {}
    seen: set[int] = set()
    seen_targets: set[int] = set()
    for request_index, key in enumerate(requested):
        target_key = (
            explicit_targets[request_index]
            if explicit_targets is not None
            else int((key_map or {}).get(key, key))
        )
        if not 0 <= key <= 0xFFFFFFFF or not 0 <= target_key <= 0xFFFFFFFF:
            raise CfsdEncodingError(
                "profiled integer keys are unsigned 32-bit"
            )
        if key in seen and explicit_targets is None:
            raise KeyError(f"duplicate source key requested: {key}")
        if target_key in seen_targets:
            raise KeyError(f"duplicate target key requested: {target_key}")
        seen.add(key)
        seen_targets.add(target_key)
        target_bucket = target_key % target_bucket_count
        target_pointer = target_offsets[target_bucket]
        target_count = _u64(body, target_pointer - 8)
        try:
            _find_record(
                body, target_pointer, target_count, target_stride, target_key
            )
        except KeyError:
            pass
        else:
            raise KeyError(f"target key already exists: {target_key}")

        source_pointer = source_offsets[key % source_bucket_count]
        source_count = _u64(source_body, source_pointer - 8)
        source_record = _find_record(
            source_body, source_pointer, source_count, source_stride, key
        )
        fixed_record = bytes(
            source_body[source_record:source_record + source_stride]
        )
        if record_transform is not None:
            fixed_record = bytes(record_transform(key, fixed_record))
        if record_request_transform is not None:
            fixed_record = bytes(
                record_request_transform(key, target_key, fixed_record)
            )
        if len(fixed_record) != target_stride:
            raise CfsdEncodingError(
                f"converted source record {key} has {len(fixed_record)} fixed "
                f"bytes; destination requires {target_stride}"
            )
        tail_value = _u64(fixed_record, target_stride - 8)
        tail_is_decoded_vector = False
        if 8 <= tail_value <= len(source_body):
            tail_count = _u64(source_body, tail_value - 8)
            tail_is_decoded_vector = tail_count in (
                record_vector_lengths or {}
            ).get(key, set())
        grouped.setdefault(target_bucket, []).append(
            (key, target_key, fixed_record, tail_is_decoded_vector)
        )

    # Rewrite each affected target bucket once. The former one-key-at-a-time
    # loop copied an ever-growing live bucket for every colliding key. A source
    # with hundreds of rows and a tiny target hash index therefore produced a
    # quadratic shadow body (and repeatedly scanned it for relocations). The
    # generated root format permits all new fixed records to be appended in a
    # single replacement bucket, so batching is both equivalent and bounded.
    for target_bucket, converted_records in sorted(grouped.items()):
        imported_start = len(imported_records)
        (
            target_root_offset,
            target_row_count,
            target_bucket_count,
            target_offsets,
        ) = _root(body)
        target_pointer = target_offsets[target_bucket]
        target_count = _u64(body, target_pointer - 8)
        target_nested = target_pointer + target_count * target_stride
        target_end = _bucket_end(body, target_offsets, target_pointer)
        if target_nested > target_end:
            raise CfsdEncodingError(
                "target fixed records overlap a neighboring bucket"
            )

        new_pointer = _append_padding_for_pointer(
            body, target_pointer % 8
        )
        body.extend(struct.pack("<Q", target_count + len(converted_records)))
        body.extend(bytes(body[target_pointer:target_nested]))
        first_imported = len(body)
        for source_key, target_key, fixed_record, tail_is_decoded_vector in converted_records:
            new_record = len(body)
            body.extend(fixed_record)
            struct.pack_into("<I", body, new_record, target_key)
            imported_records.append(
                (
                    source_key,
                    target_key,
                    new_record,
                    new_record + target_stride,
                    tail_is_decoded_vector,
                )
            )
        new_nested = len(body)
        body.extend(bytes(body[target_nested:target_end]))
        new_end = len(body)
        segments = [
            (target_nested, target_end, new_nested),
        ]
        fixed_changes = _relocate_region(
            body,
            new_pointer,
            first_imported,
            segments,
            {
                new_pointer + index * target_stride
                for index in range(target_count)
            },
        )
        _relocate_region(
            body,
            new_nested,
            new_end,
            segments,
            {
                new - 8
                for _location, _old, new in fixed_changes
            }
            | _opaque_string_locations(
                body,
                new_nested,
                new_end,
                protected_strings,
            ),
            protected_values,
        )
        if shares_target_graph:
            for (
                source_key,
                target_key,
                start,
                end,
                tail_is_decoded_vector,
            ) in imported_records[imported_start:]:
                source_pointer = source_offsets[source_key % source_bucket_count]
                source_count = _u64(source_body, source_pointer - 8)
                source_nested = source_pointer + source_count * source_stride
                source_end = _bucket_end(
                    source_body, source_offsets, source_pointer
                )
                while len(body) % 8 != source_nested % 8:
                    body.append(0)
                copied_start = len(body)
                body.extend(source_body[source_nested:source_end])
                copied_end = len(body)
                segments = [(source_nested, source_end, copied_start)]
                relocation_recipe = source_graph_relocations.get(
                    source_pointer
                )
                if relocation_recipe is None:
                    graph_changes = _relocate_external_region(
                        body,
                        copied_start,
                        copied_end,
                        source_body,
                        segments,
                        _opaque_string_locations(
                            body,
                            copied_start,
                            copied_end,
                            protected_strings,
                        ),
                        protected_values,
                        vector_lengths=table_vector_lengths,
                    )
                    relocation_recipe = tuple(
                        (location - copied_start, old)
                        for location, old, _new in graph_changes
                    )
                    source_graph_relocations[source_pointer] = (
                        relocation_recipe
                    )
                else:
                    # The private graph is a byte-for-byte copy of the same
                    # source bucket. Its pointer positions were already
                    # proven on the first copy, so replay that relocation
                    # recipe instead of rescanning every four-byte window.
                    for relative_location, old in relocation_recipe:
                        _put_u64(
                            body,
                            copied_start + relative_location,
                            copied_start + old - source_nested,
                        )
                excluded = {start}
                if not tail_is_decoded_vector:
                    excluded.add(end - 8)
                _relocate_external_region(
                    body,
                    start,
                    end,
                    source_body,
                    segments,
                    excluded,
                    (protected_values or set())
                    | (record_protected_values or {}).get(source_key, set())
                    | (record_request_protected_values or {}).get(
                        target_key, set()
                    ),
                )
        _put_u64(
            body,
            target_root_offset + target_bucket * 8,
            new_pointer,
        )
        _put_u64(body, 8, target_row_count + len(converted_records))

    # Destination-template graphs were copied inside each replacement bucket,
    # where generated loaders require their nested offsets to remain bounded.
    # Sharing one graph after all buckets is unsafe for layouts such as
    # ``dungeons`` whose loader treats the next bucket as the graph boundary.
    if shares_target_graph:
        return _finish(target_header, body)

    while len(body) % 8:
        body.append(0)
    source_graph_base = len(body)
    body.extend(source_body)
    source_graph_end = len(body)
    source_segments = [
        (0, len(source_body), source_graph_base),
    ]
    # Pointer discovery works on generated layouts without a separately
    # published schema, so mark every decoded string payload as opaque data.
    # Otherwise aligned characters can masquerade as a valid offset (the
    # literal suffix ``PG`` is 0x4750, for example).
    protected_graph_locations: set[int] = set()
    for encoded in protected_strings or set():
        if len(encoded) < 4:
            continue
        search_at = 0
        while True:
            found = source_body.find(encoded, search_at)
            if found < 0:
                break
            lowest = max(0, found - 7)
            highest = found + len(encoded) - 1
            first = ((lowest + 3) // 4) * 4
            protected_graph_locations.update(
                source_graph_base + location
                for location in range(first, highest + 1, 4)
            )
            search_at = found + 1
    _relocate_external_region(
        body,
        source_graph_base,
        source_graph_end,
        source_body,
        source_segments,
        protected_graph_locations,
        protected_values=protected_values,
        vector_lengths=table_vector_lengths,
    )
    for source_key, _target_key, start, end, tail_is_decoded_vector in imported_records:
        excluded = {start}
        if not tail_is_decoded_vector:
            excluded.add(end - 8)
        _relocate_external_region(
            body,
            start,
            end,
            source_body,
            source_segments,
            # Generated optimized-object records keep their key in the first
            # QWORD. Many keep an optional-field presence mask in the final
            # QWORD, while sequence-backed records such as typeDogma use that
            # final QWORD as a real vector. Decoded vector lengths distinguish
            # the two without table-name special cases.
            excluded,
            (protected_values or set())
            | (record_protected_values or {}).get(source_key, set())
            | (record_request_protected_values or {}).get(target_key, set()),
        )
    return _finish(target_header, body)


def clone_string_record(
    payload: bytes,
    source_key: str,
    target_key: str,
    stride: int,
    mutator: Mutator | None = None,
    *,
    protected_values: set[int] | None = None,
    protected_strings: set[bytes] | None = None,
) -> bytes:
    """Clone a UTF-8 string-keyed root record using the native sampled hash."""
    header, body = _split(payload)
    root_offset, row_count, bucket_count, offsets = _root(body)
    source_bucket = cfsd_string_key_hash(source_key) % bucket_count
    target_bucket = cfsd_string_key_hash(target_key) % bucket_count
    target_pointer = offsets[target_bucket]
    target_count = _u64(body, target_pointer - 8)
    try:
        _find_string_record(
            body, target_pointer, target_count, stride, target_key
        )
    except KeyError:
        pass
    else:
        raise KeyError(f"target key already exists: {target_key}")

    source_pointer = offsets[source_bucket]
    source_count = _u64(body, source_pointer - 8)
    source_record = _find_string_record(
        body, source_pointer, source_count, stride, source_key
    )
    source_nested = source_pointer + source_count * stride
    source_end = _bucket_end(body, offsets, source_pointer)
    target_nested = target_pointer + target_count * stride
    target_end = _bucket_end(body, offsets, target_pointer)
    if source_nested > source_end or target_nested > target_end:
        raise CfsdEncodingError("fixed records overlap a neighboring bucket")

    new_pointer = _append_padding_for_pointer(body, target_pointer % 8)
    body.extend(struct.pack("<Q", target_count + 1))
    body.extend(body[target_pointer:target_nested])
    new_record = len(body)
    body.extend(body[source_record:source_record + stride])
    new_target_nested = len(body)
    body.extend(body[target_nested:target_end])
    new_target_end = len(body)
    while len(body) % 8 != source_nested % 8:
        body.append(0)
    new_source_nested = len(body)
    body.extend(body[source_nested:source_end])
    new_end = len(body)
    target_segments = [
        (target_nested, target_end, new_target_nested),
    ]
    source_segments = [
        (source_nested, source_end, new_source_nested),
    ]
    target_fixed_changes = _relocate_region(
        body,
        new_pointer,
        new_record,
        target_segments,
    )
    source_fixed_changes = _relocate_region(
        body,
        new_record,
        new_target_nested,
        source_segments,
    )
    target_graph_changes = _relocate_region(
        body,
        new_target_nested,
        new_target_end,
        target_segments,
        {
            new - 8
            for _location, _old, new in target_fixed_changes
        } | _opaque_string_locations(
            body, new_target_nested, new_target_end, protected_strings
        ),
        protected_values,
    )
    source_graph_changes = _relocate_region(
        body,
        new_source_nested,
        new_end,
        source_segments,
        {
            new - 8
            for _location, _old, new in source_fixed_changes
        } | _opaque_string_locations(
            body, new_source_nested, new_end, protected_strings
        ),
        protected_values,
    )
    relocated = [
        *target_fixed_changes,
        *source_fixed_changes,
        *target_graph_changes,
        *source_graph_changes,
    ]
    key_pointer = append_vector(
        body,
        target_key.encode("utf-8") + b"\0",
        len(target_key.encode("utf-8")),
        pointer_modulo=_u64(body, new_record) % 8,
    )
    _put_u64(body, new_record, key_pointer)
    _put_u64(body, root_offset + target_bucket * 8, new_pointer)
    _put_u64(body, 8, row_count + 1)
    context = ShadowContext(
        key=target_key,
        record_offset=new_record,
        bucket_offset=new_pointer,
        bucket_count=target_count + 1,
        fixed_stride=stride,
        old_bucket_offset=source_pointer,
        old_nested_start=source_nested,
        old_bucket_end=source_end,
        nested_start=new_source_nested,
        nested_end=new_end,
        relocated_pointers=relocated,
    )
    if mutator:
        mutator(body, context)
    return _finish(header, body)


def clone_integer_record_shallow(
    payload: bytes,
    source_key: int,
    target_key: int,
    stride: int,
) -> bytes:
    """Clone a record while sharing its immutable baseline nested graph.

    This is the safest schema-agnostic insertion primitive: no opaque payload
    bytes are scanned as possible offsets. Explicit profiled encoders use the
    deep clone above when they need copy-on-write nested mutations.
    """
    header, body = _split(payload)
    root_offset, row_count, bucket_count, offsets = _root(body)
    source_pointer = offsets[source_key % bucket_count]
    source_count = _u64(body, source_pointer - 8)
    source_record = _find_record(
        body, source_pointer, source_count, stride, source_key
    )
    target_bucket = target_key % bucket_count
    target_pointer = offsets[target_bucket]
    target_count = _u64(body, target_pointer - 8)
    try:
        _find_record(body, target_pointer, target_count, stride, target_key)
    except KeyError:
        pass
    else:
        raise KeyError(f"target key already exists: {target_key}")
    target_fixed_end = target_pointer + target_count * stride
    target_end = _bucket_end(body, offsets, target_pointer)
    new_pointer = _append_padding_for_pointer(body, target_pointer % 8)
    body.extend(struct.pack("<Q", target_count + 1))
    body.extend(bytes(body[target_pointer:target_fixed_end]))
    new_record = len(body)
    body.extend(bytes(body[source_record:source_record + stride]))
    body.extend(bytes(body[target_fixed_end:target_end]))
    struct.pack_into("<I", body, new_record, target_key)
    _put_u64(
        body, root_offset + target_bucket * 8, new_pointer
    )
    _put_u64(body, 8, row_count + 1)
    return _finish(header, body)


def clone_string_record_shallow(
    payload: bytes,
    source_key: str,
    target_key: str,
    stride: int,
) -> bytes:
    """String-keyed counterpart to clone_integer_record_shallow."""
    header, body = _split(payload)
    root_offset, row_count, bucket_count, offsets = _root(body)
    source_bucket = cfsd_string_key_hash(source_key) % bucket_count
    source_pointer = offsets[source_bucket]
    source_count = _u64(body, source_pointer - 8)
    source_record = _find_string_record(
        body, source_pointer, source_count, stride, source_key
    )
    target_bucket = cfsd_string_key_hash(target_key) % bucket_count
    target_pointer = offsets[target_bucket]
    target_count = _u64(body, target_pointer - 8)
    try:
        _find_string_record(
            body, target_pointer, target_count, stride, target_key
        )
    except KeyError:
        pass
    else:
        raise KeyError(f"target key already exists: {target_key}")
    target_fixed_end = target_pointer + target_count * stride
    target_end = _bucket_end(body, offsets, target_pointer)
    new_pointer = _append_padding_for_pointer(body, target_pointer % 8)
    body.extend(struct.pack("<Q", target_count + 1))
    body.extend(bytes(body[target_pointer:target_fixed_end]))
    new_record = len(body)
    body.extend(bytes(body[source_record:source_record + stride]))
    body.extend(bytes(body[target_fixed_end:target_end]))
    key_pointer = append_vector(
        body,
        target_key.encode("utf-8") + b"\0",
        len(target_key.encode("utf-8")),
        pointer_modulo=_u64(body, new_record) % 8,
    )
    _put_u64(body, new_record, key_pointer)
    _put_u64(
        body, root_offset + target_bucket * 8, new_pointer
    )
    _put_u64(body, 8, row_count + 1)
    return _finish(header, body)


def delete_root_record(
    payload: bytes,
    key: int | str,
    stride: int,
    *,
    protected_values: set[int] | None = None,
) -> bytes:
    """Delete an integer- or UTF-8-keyed root record with a private bucket."""
    header, body = _split(payload)
    root_offset, row_count, bucket_count, offsets = _root(body)
    if isinstance(key, int):
        bucket = key % bucket_count
        find = lambda pointer, count: _find_record(
            body, pointer, count, stride, key
        )
    else:
        bucket = cfsd_string_key_hash(key) % bucket_count
        find = lambda pointer, count: _find_string_record(
            body, pointer, count, stride, key
        )
    old_pointer = offsets[bucket]
    old_count = _u64(body, old_pointer - 8)
    record = find(old_pointer, old_count)
    old_nested = old_pointer + old_count * stride
    old_end = _bucket_end(body, offsets, old_pointer)
    before = bytes(body[old_pointer:record])
    after = bytes(body[record + stride:old_nested])
    graph = bytes(body[old_nested:old_end])
    new_pointer = _append_padding_for_pointer(body, old_pointer % 8)
    body.extend(struct.pack("<Q", old_count - 1))
    body.extend(before)
    body.extend(after)
    new_nested = len(body)
    body.extend(graph)
    new_end = len(body)
    segments = [
        (old_nested, old_end, new_nested),
    ]
    fixed_changes = _relocate_region(
        body,
        new_pointer,
        new_nested,
        segments,
        (
            {
                new_pointer + index * stride
                for index in range(old_count - 1)
            }
            if isinstance(key, int)
            else None
        ),
    )
    _relocate_region(
        body,
        new_nested,
        new_end,
        segments,
        {
            new - 8
            for _location, _old, new in fixed_changes
        },
        protected_values,
    )
    _put_u64(body, root_offset + bucket * 8, new_pointer)
    _put_u64(body, 8, row_count - 1)
    return _finish(header, body)
