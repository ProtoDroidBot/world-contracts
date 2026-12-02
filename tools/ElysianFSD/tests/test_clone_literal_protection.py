"""An aligned ASCII suffix must not become a pointer during a bucket clone.

Frontier objectivechains contains the string ``build_printed_circuit``. Its
padded final ``t`` is 116, which also passes the opaque vector-pointer checks.
Cloning another record into that bucket used to rewrite an untouched name.
"""
from __future__ import annotations

import struct
import unittest

from elysian_fsd.cfsd_shadow import clone_integer_record


NAME = b"build_printed_circuit"


def source_payload() -> bytes:
    body = bytearray(168)
    struct.pack_into("<QQQQQ", body, 0, 24, 2, 2, 48, 88)
    struct.pack_into("<QIIQ", body, 40, 1, 10, 0, 72)
    struct.pack_into("<Q", body, 64, 6)
    body[72:78] = b"source"
    struct.pack_into("<QIIQ", body, 80, 1, 11, 0, 132)
    struct.pack_into("<Q", body, 108, 1)  # 116 appears to be a vector pointer.
    struct.pack_into("<Q", body, 124, len(NAME))
    body[132:132 + len(NAME)] = NAME
    return bytes(range(16)) + bytes(8) + struct.pack("<Q", len(body)) + body


def read_names(payload: bytes) -> dict[int, bytes]:
    body = payload[32:]
    result = {}
    for bucket in struct.unpack_from("<QQ", body, 24):
        count = struct.unpack_from("<Q", body, bucket - 8)[0]
        for row in range(count):
            key, _pad, pointer = struct.unpack_from("<IIQ", body, bucket + row * 16)
            length = struct.unpack_from("<Q", body, pointer - 8)[0]
            result[key] = body[pointer:pointer + length]
    return result


class CloneLiteralProtectionTests(unittest.TestCase):
    def test_inserting_into_another_bucket_preserves_its_literal_text(self) -> None:
        source = source_payload()
        self.assertEqual(read_names(source), {10: b"source", 11: NAME})
        cloned = clone_integer_record(
            source, 10, 13, 16,
            protected_strings={b"source", NAME},
        )
        self.assertEqual(read_names(cloned), {10: b"source", 11: NAME, 13: b"source"})

    def test_length_prefix_must_match_before_text_is_treated_as_opaque(self) -> None:
        # A shorter substring is not a decoded vector and must not suppress
        # relocation of an otherwise valid pointer candidate.
        cloned = clone_integer_record(
            source_payload(), 10, 13, 16,
            protected_strings={b"printed_circuit"},
        )
        self.assertNotEqual(read_names(cloned)[11], NAME)


if __name__ == "__main__":
    unittest.main()
