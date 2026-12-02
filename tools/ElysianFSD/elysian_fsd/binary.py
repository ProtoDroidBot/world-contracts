from __future__ import annotations

import struct
from dataclasses import dataclass


class CfsdFormatError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CfsdHeader:
    schema_fingerprint: bytes
    data_hash: bytes
    body_length: int
    file_length: int

    @classmethod
    def parse(cls, payload: bytes) -> "CfsdHeader":
        if len(payload) < 32:
            raise CfsdFormatError("A cFSD resource must contain the 32-byte modern header")
        body_length = struct.unpack_from("<Q", payload, 24)[0]
        if body_length != len(payload) - 32:
            raise CfsdFormatError(
                f"Header declares {body_length} body bytes, file contains {len(payload) - 32}"
            )
        return cls(payload[:16], payload[16:24], body_length, len(payload))


@dataclass(frozen=True, slots=True)
class CfsdRootIndex:
    bucket_array_offset: int
    row_count: int
    bucket_count: int
    bucket_offsets: tuple[int, ...]

    @classmethod
    def parse(cls, payload: bytes, header: CfsdHeader | None = None) -> "CfsdRootIndex":
        header = header or CfsdHeader.parse(payload)
        body_start = 32
        if header.body_length < 24:
            raise CfsdFormatError("Root body is too short for the optimized map header")
        bucket_array_offset, row_count, bucket_count = struct.unpack_from(
            "<QQQ", payload, body_start
        )
        if bucket_count > 100_000_000:
            raise CfsdFormatError(f"Implausible bucket count: {bucket_count}")
        array_start = body_start + bucket_array_offset
        array_end = array_start + bucket_count * 8
        if bucket_array_offset < 24 or array_end > len(payload):
            raise CfsdFormatError("Optimized root lookup index points outside the resource")
        offsets = struct.unpack_from(f"<{bucket_count}Q", payload, array_start) if bucket_count else ()
        return cls(bucket_array_offset, row_count, bucket_count, tuple(offsets))


def describe_binary(payload: bytes) -> dict:
    header = CfsdHeader.parse(payload)
    value = {
        "fileLength": header.file_length,
        "headerLength": 32,
        "bodyLength": header.body_length,
        "schemaFingerprint": header.schema_fingerprint.hex(),
        "dataHash": header.data_hash.hex(),
    }
    try:
        root = CfsdRootIndex.parse(payload, header)
        value["optimizedRoot"] = {
            "bucketArrayOffset": root.bucket_array_offset,
            "rowCount": root.row_count,
            "bucketCount": root.bucket_count,
            "nonEmptyBuckets": sum(1 for offset in root.bucket_offsets if offset),
            "firstBucketOffsets": list(root.bucket_offsets[:16]),
        }
    except CfsdFormatError as exc:
        value["optimizedRootError"] = str(exc)
    return value
