"""Two imported keys that hash to the same bucket.

`transplant_integer_records_bulk` inserts one key per pass. Each pass rebuilds
the whole bucket at the end of the body, so a second key landing in a bucket an
earlier pass already rebuilt moves that earlier record to a new address. The
final pointer relocation walks a list of record addresses recorded during the
loop; unless that list follows the move, it rebases the abandoned copy and the
live record keeps raw source-body offsets. The table still parses, and the
client's generated loader follows those offsets into an access violation.

Found on Serenity's `requiredskillsfortypes`: 16637 buckets, and the pair
61959 and 78596 both land in 12048. Either key alone imported cleanly, which
is why nothing before category 18 saw it.
"""
from __future__ import annotations

import struct
import unittest
from unittest import mock

from elysian_fsd.cfsd_shadow import (
    _relocate_external_region,
    transplant_integer_records_bulk,
)

FINGERPRINT = bytes(range(16))
STRIDE = 16
BUCKETS = 4
# 100 % 4 == 104 % 4 == 0, and the target's own record is in bucket 0 too.
FIRST = 100
SECOND = 104
EXISTING = 8
VECTOR_LENGTH = 2


def _payload(body: bytearray) -> bytes:
    header = bytearray(FINGERPRINT + bytes(8) + struct.pack("<Q", len(body)))
    return bytes(header + body)


def _record(key: int, tail: int) -> bytes:
    return struct.pack("<IIQ", key, 0, tail)


def _source() -> bytes:
    #  0 root header | 24 bucket offsets | 56 bucket 0 | 120 two vectors
    body = bytearray(struct.pack("<QQQ", 24, 2, BUCKETS))
    body.extend(struct.pack("<4Q", 64, 104, 112, 120))
    body.extend(struct.pack("<Q", 2))                  # bucket 0 count
    body.extend(_record(FIRST, 128))
    body.extend(_record(SECOND, 152))
    body.extend(struct.pack("<Q", 0))                  # bucket 1 count
    body.extend(struct.pack("<Q", 0))                  # bucket 2 count
    body.extend(struct.pack("<Q", 0))                  # bucket 3 count
    body.extend(struct.pack("<Q", VECTOR_LENGTH))      # vector A count
    body.extend(struct.pack("<QQ", 0xA1, 0xA2))        # vector A at 128
    body.extend(struct.pack("<Q", VECTOR_LENGTH))      # vector B count
    body.extend(struct.pack("<QQ", 0xB1, 0xB2))        # vector B at 152
    return _payload(body)


def _target() -> bytes:
    body = bytearray(struct.pack("<QQQ", 24, 1, BUCKETS))
    body.extend(struct.pack("<4Q", 64, 88, 96, 104))
    body.extend(struct.pack("<Q", 1))                  # bucket 0 count
    body.extend(_record(EXISTING, 0))
    body.extend(struct.pack("<Q", 0))                  # bucket 1 count
    body.extend(struct.pack("<Q", 0))                  # bucket 2 count
    body.extend(struct.pack("<Q", 0))                  # bucket 3 count
    return _payload(body)


def _records_by_key(payload: bytes) -> dict[int, int]:
    """Every live record's tail pointer, read back through the root index."""

    body = payload[32:]
    root_offset, _rows, buckets = struct.unpack_from("<QQQ", body, 0)
    offsets = struct.unpack_from(f"<{buckets}Q", body, root_offset)
    tails: dict[int, int] = {}
    for pointer in offsets:
        count = struct.unpack_from("<Q", body, pointer - 8)[0]
        for index in range(count):
            key, _pad, tail = struct.unpack_from(
                "<IIQ", body, pointer + index * STRIDE
            )
            tails[key] = tail
    return tails


class SameBucketTransplantTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source = _source()
        self.target = _target()
        self.vectors = {FIRST: (0xA1, 0xA2), SECOND: (0xB1, 0xB2)}

    def _transplant(self, keys):
        return transplant_integer_records_bulk(
            self.target,
            self.source,
            keys,
            STRIDE,
            record_vector_lengths={
                key: {VECTOR_LENGTH} for key in (FIRST, SECOND)
            },
        )

    def _assert_vector_reachable(self, payload: bytes, key: int) -> None:
        body = payload[32:]
        tail = _records_by_key(payload)[key]
        count = struct.unpack_from("<Q", body, tail - 8)[0]
        self.assertEqual(
            count,
            VECTOR_LENGTH,
            f"key {key} tail pointer {tail} does not name a relocated vector",
        )
        self.assertEqual(
            struct.unpack_from("<QQ", body, tail), self.vectors[key]
        )

    def test_one_key_lands(self) -> None:
        payload = self._transplant([FIRST])
        self.assertIn(FIRST, _records_by_key(payload))
        self._assert_vector_reachable(payload, FIRST)

    def test_both_keys_land_in_the_shared_bucket(self) -> None:
        payload = self._transplant([FIRST, SECOND])
        tails = _records_by_key(payload)
        self.assertIn(FIRST, tails)
        self.assertIn(SECOND, tails)
        self.assertIn(EXISTING, tails)

    def test_the_first_key_keeps_its_pointer_after_the_second_moves_it(
        self,
    ) -> None:
        # The regression. Before the fix the second pass copied this record to
        # a new address and the relocation rebased the address it left behind,
        # so this pointer stayed a raw source-body offset.
        payload = self._transplant([FIRST, SECOND])
        self._assert_vector_reachable(payload, FIRST)
        self._assert_vector_reachable(payload, SECOND)

    def test_insert_order_does_not_matter(self) -> None:
        payload = self._transplant([SECOND, FIRST])
        self._assert_vector_reachable(payload, FIRST)
        self._assert_vector_reachable(payload, SECOND)

    def test_the_target_s_own_record_survives(self) -> None:
        payload = self._transplant([FIRST, SECOND])
        self.assertEqual(_records_by_key(payload)[EXISTING], 0)

    def test_source_keys_can_land_under_different_target_keys(self) -> None:
        payload = transplant_integer_records_bulk(
            self.target,
            self.source,
            [FIRST, SECOND],
            STRIDE,
            key_map={FIRST: 101, SECOND: 105},
            record_vector_lengths={
                key: {VECTOR_LENGTH} for key in (FIRST, SECOND)
            },
        )
        tails = _records_by_key(payload)
        self.assertNotIn(FIRST, tails)
        self.assertNotIn(SECOND, tails)
        self.assertIn(101, tails)
        self.assertIn(105, tails)
        body = payload[32:]
        for stored, source in ((101, FIRST), (105, SECOND)):
            tail = tails[stored]
            self.assertEqual(struct.unpack_from("<Q", body, tail - 8)[0], VECTOR_LENGTH)
            self.assertEqual(struct.unpack_from("<QQ", body, tail), self.vectors[source])

    def test_one_source_template_can_fill_multiple_target_keys(self) -> None:
        payload = transplant_integer_records_bulk(
            self.target,
            self.source,
            [FIRST, FIRST],
            STRIDE,
            requested_target_keys=[101, 105],
            record_request_transform=lambda _source, target, fixed: (
                fixed[:4] + struct.pack("<I", target + 1_000) + fixed[8:]
            ),
            record_vector_lengths={FIRST: {VECTOR_LENGTH}},
        )
        tails = _records_by_key(payload)
        body = payload[32:]
        for target in (101, 105):
            self.assertIn(target, tails)
            pointer = tails[target]
            self.assertEqual(
                struct.unpack_from("<Q", body, pointer - 8)[0], VECTOR_LENGTH
            )
            self.assertEqual(
                struct.unpack_from("<QQ", body, pointer), self.vectors[FIRST]
            )
            root_offset = struct.unpack_from("<Q", body, 0)[0]
            bucket_pointer = struct.unpack_from(
                "<Q", body, root_offset + (target % BUCKETS) * 8
            )[0]
            count = struct.unpack_from("<Q", body, bucket_pointer - 8)[0]
            records = {
                struct.unpack_from("<I", body, bucket_pointer + index * STRIDE)[0]:
                struct.unpack_from("<I", body, bucket_pointer + index * STRIDE + 4)[0]
                for index in range(count)
            }
            self.assertEqual(records[target], target + 1_000)

    def test_destination_template_clones_relocate_their_graphs(self) -> None:
        payload = transplant_integer_records_bulk(
            self.source,
            self.source,
            [FIRST, FIRST],
            STRIDE,
            requested_target_keys=[101, 105],
            record_vector_lengths={FIRST: {VECTOR_LENGTH}},
        )
        tails = _records_by_key(payload)
        body = payload[32:]
        for target in (101, 105):
            pointer = tails[target]
            self.assertEqual(
                struct.unpack_from("<Q", body, pointer - 8)[0], VECTOR_LENGTH
            )
            self.assertEqual(
                struct.unpack_from("<QQ", body, pointer), self.vectors[FIRST]
            )

    def test_each_destination_clone_gets_a_private_nested_graph(self) -> None:
        body = bytearray(struct.pack("<QQQ", 24, 1, 1))
        body.extend(struct.pack("<Q", 40))
        body.extend(struct.pack("<Q", 1))
        body.extend(_record(FIRST, 64))
        body.extend(struct.pack("<Q", VECTOR_LENGTH))
        body.extend(struct.pack("<QQ", 0xA1, 0xA2))
        source = _payload(body)
        with mock.patch(
            "elysian_fsd.cfsd_shadow._relocate_external_region",
            wraps=_relocate_external_region,
        ) as relocate:
            payload = transplant_integer_records_bulk(
                source,
                source,
                [FIRST, FIRST],
                STRIDE,
                requested_target_keys=[101, 105],
                record_vector_lengths={FIRST: {VECTOR_LENGTH}},
                table_vector_lengths={VECTOR_LENGTH},
            )
        tails = _records_by_key(payload)
        self.assertNotEqual(tails[101], tails[105])
        graph_scans = [
            call
            for call in relocate.call_args_list
            if call.args[2] - call.args[1] > STRIDE
        ]
        self.assertEqual(len(graph_scans), 1)
        relocated = payload[32:]
        for target in (101, 105):
            pointer = tails[target]
            self.assertEqual(
                struct.unpack_from("<Q", relocated, pointer - 8)[0],
                VECTOR_LENGTH,
            )
            self.assertEqual(
                struct.unpack_from("<QQ", relocated, pointer), (0xA1, 0xA2)
            )

    def test_remapped_targets_must_be_unique_and_unoccupied(self) -> None:
        with self.assertRaisesRegex(KeyError, "duplicate target key"):
            transplant_integer_records_bulk(
                self.target, self.source, [FIRST, SECOND], STRIDE,
                key_map={FIRST: 101, SECOND: 101},
            )
        with self.assertRaisesRegex(KeyError, "target key already exists"):
            transplant_integer_records_bulk(
                self.target, self.source, [FIRST], STRIDE,
                key_map={FIRST: EXISTING},
            )

    def test_same_bucket_output_grows_linearly(self) -> None:
        # The bulk path must write one replacement bucket, not one abandoned
        # copy per key. This bound catches the historical quadratic behaviour.
        payload = self._transplant([FIRST, SECOND])
        self.assertLess(len(payload), len(self.target) + len(self.source) * 2)

    def test_fixed_record_transform_converts_a_wider_source_stride(self) -> None:
        source_stride = 24
        body = bytearray(struct.pack("<QQQ", 24, 1, BUCKETS))
        body.extend(struct.pack("<4Q", 64, 96, 104, 112))
        body.extend(struct.pack("<Q", 1))
        body.extend(struct.pack("<IIQQ", FIRST, 0, 0xDEADBEEF, 120))
        body.extend(struct.pack("<Q", 0))
        body.extend(struct.pack("<Q", 0))
        body.extend(struct.pack("<Q", 0))
        body.extend(struct.pack("<Q", VECTOR_LENGTH))
        body.extend(struct.pack("<QQ", 0xA1, 0xA2))

        payload = transplant_integer_records_bulk(
            self.target,
            _payload(body),
            [FIRST],
            STRIDE,
            source_stride=source_stride,
            record_transform=lambda _key, fixed: fixed[:8] + fixed[16:],
            record_vector_lengths={FIRST: {VECTOR_LENGTH}},
        )

        self.assertIn(FIRST, _records_by_key(payload))
        self._assert_vector_reachable(payload, FIRST)


DEEP_KEY = 100
LEAF = (0xC1, 0xC2)


def _deep_source() -> bytes:
    """One record whose vector points at a second vector, plus a decoy.

    The decoy is an ordinary scalar whose value happens to be eight past the
    location of the real second-level pointer. Read as a pointer it claims
    that location holds a vector count, which vetoes the real pointer there --
    unless the relocator can see that the count it claims, 128, is a vector
    length no record in this table has.
    """

    body = bytearray(struct.pack("<QQQ", 24, 1, BUCKETS))
    body.extend(struct.pack("<4Q", 64, 88, 96, 104))
    body.extend(struct.pack("<Q", 1))                  # bucket 0 count
    body.extend(_record(DEEP_KEY, 112))
    body.extend(struct.pack("<Q", 0))                  # bucket 1 count
    body.extend(struct.pack("<Q", 0))                  # bucket 2 count
    body.extend(struct.pack("<Q", 0))                  # bucket 3 count
    body.extend(struct.pack("<Q", 1))                  # level-1 count
    body.extend(struct.pack("<Q", 128))                # level-1 data at 112
    body.extend(struct.pack("<Q", 2))                  # level-2 count
    body.extend(struct.pack("<QQ", *LEAF))             # level-2 data at 128
    body.extend(struct.pack("<Q", 120))                # the decoy, at 144
    return _payload(body)


class DecoyCountVetoTests(unittest.TestCase):
    """A false pointer candidate must not veto a true one.

    Any four-byte-aligned scalar that lands in range reads as a pointer, and
    over a whole embedded table most of them are false. Each candidate vetoes
    the QWORD before its data, on the grounds that a vector's count can itself
    look like an offset -- so one false candidate silently leaves a real
    pointer holding a raw source offset. `requiredskillsindex` 90329 found it;
    the client's loader reports it as an access violation and nothing else.
    """

    def _transplant(self, **overrides):
        arguments = {
            "record_vector_lengths": {DEEP_KEY: {1, 2}},
            "table_vector_lengths": {1, 2},
        }
        arguments.update(overrides)
        return transplant_integer_records_bulk(
            _target(), _deep_source(), [DEEP_KEY], STRIDE, **arguments
        )

    def _leaf(self, payload: bytes) -> tuple[int, ...]:
        body = payload[32:]
        level_one = _records_by_key(payload)[DEEP_KEY]
        self.assertEqual(
            struct.unpack_from("<Q", body, level_one - 8)[0],
            1,
            "the record's own vector pointer did not relocate",
        )
        level_two = struct.unpack_from("<Q", body, level_one)[0]
        self.assertEqual(
            struct.unpack_from("<Q", body, level_two - 8)[0],
            2,
            f"the second-level pointer {level_two} is not a relocated vector",
        )
        return struct.unpack_from("<QQ", body, level_two)

    def test_the_second_level_pointer_survives_the_decoy(self) -> None:
        self.assertEqual(self._leaf(self._transplant()), LEAF)

    def test_without_the_table_s_lengths_the_veto_still_applies(self) -> None:
        # The parameter is what makes the distinction possible, so a caller
        # that cannot supply it keeps the old behaviour rather than a guess.
        with self.assertRaises(AssertionError):
            self._leaf(self._transplant(table_vector_lengths=None))


if __name__ == "__main__":
    unittest.main()
