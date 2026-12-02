"""Growing a typeDogma record by an attribute it does not have.

`_patch_dogma` overrides a value a record already carries and refuses one it
does not, because the item cloner inherits a base type's shape. A fitting
restriction authored onto a Tranquility module is the other case: the target's
row has no `canFitShipType*` slot at all, so the attributes vector has to grow.
`append_type_dogma_attributes` rewrites that one vector, sorted by attribute
ID the way the generated rows are, and leaves every other record where it was.
"""
from __future__ import annotations

import struct
import unittest

from elysian_fsd.cfsd_shadow import CfsdEncodingError, integer_root_keys
from elysian_fsd.item_encoding import append_type_dogma_attributes

FINGERPRINT = bytes(range(16))
STRIDE = 24
BUCKETS = 4
BURST = 100      # bucket 0
OTHER = 5        # bucket 1

BURST_ATTRIBUTES = [(1534.0, 1298), (5120.0, 2477)]
OTHER_ATTRIBUTES = [(25.0, 6)]


def _payload(body: bytearray) -> bytes:
    header = bytearray(FINGERPRINT + bytes(8) + struct.pack("<Q", len(body)))
    return bytes(header + body)


def _vector(entries: list[tuple[float, int]]) -> bytes:
    return struct.pack("<Q", len(entries)) + b"".join(
        struct.pack("<dII", value, attribute_id, 0)
        for value, attribute_id in entries
    )


def _table() -> bytes:
    # Each bucket is its count, its fixed records, then their nested vectors,
    # exactly as the generated files lay them out. The two empty buckets sit
    # at the end so `_bucket_end` finds every boundary.
    body = bytearray(struct.pack("<QQQ", 24, 2, BUCKETS))
    body.extend(struct.pack("<4Q", 64, 144, 208, 216))
    body.extend(struct.pack("<Q", 1))                        # 56 bucket 0
    body.extend(struct.pack("<IIQQ", BURST, 0, 96, 136))     # 64 record
    body.extend(_vector(BURST_ATTRIBUTES))                   # 88 count, 96 data
    body.extend(struct.pack("<Q", 0))                        # 128 effects
    body.extend(struct.pack("<Q", 1))                        # 136 bucket 1
    body.extend(struct.pack("<IIQQ", OTHER, 0, 176, 200))    # 144 record
    body.extend(_vector(OTHER_ATTRIBUTES))                   # 168 count, 176 data
    body.extend(struct.pack("<Q", 0))                        # 192 effects
    body.extend(struct.pack("<Q", 0))                        # 200 bucket 2
    body.extend(struct.pack("<Q", 0))                        # 208 bucket 3
    assert len(body) == 216
    return _payload(body)


def _attributes(payload: bytes, key: int) -> list[tuple[float, int]]:
    """One record's attributes, read back through the root index."""

    body = payload[32:]
    root_offset, _rows, buckets = struct.unpack_from("<QQQ", body, 0)
    pointer = struct.unpack_from("<Q", body, root_offset + (key % buckets) * 8)[0]
    count = struct.unpack_from("<Q", body, pointer - 8)[0]
    for index in range(count):
        record = pointer + index * STRIDE
        if struct.unpack_from("<I", body, record)[0] == key:
            break
    else:
        raise KeyError(key)
    attributes = struct.unpack_from("<Q", body, record + 8)[0]
    length = struct.unpack_from("<Q", body, attributes - 8)[0]
    entries = []
    for index in range(length):
        value, attribute_id, pad = struct.unpack_from(
            "<dII", body, attributes + index * 16
        )
        assert pad == 0
        entries.append((value, attribute_id))
    return entries


class AppendTypeDogmaAttributesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.table = _table()

    def test_the_fixture_reads_back(self) -> None:
        self.assertEqual(_attributes(self.table, BURST), BURST_ATTRIBUTES)
        self.assertEqual(_attributes(self.table, OTHER), OTHER_ATTRIBUTES)

    def test_an_added_slot_lands_in_attribute_order(self) -> None:
        payload = append_type_dogma_attributes(self.table, BURST, {1302: 91901})

        self.assertEqual(
            _attributes(payload, BURST),
            [(1534.0, 1298), (91901.0, 1302), (5120.0, 2477)],
        )

    def test_the_rest_of_the_table_is_untouched(self) -> None:
        payload = append_type_dogma_attributes(self.table, BURST, {1302: 91901})

        self.assertEqual(integer_root_keys(payload, STRIDE), (OTHER, BURST))
        self.assertEqual(_attributes(payload, OTHER), OTHER_ATTRIBUTES)
        # The header's body length follows the growth.
        self.assertEqual(
            struct.unpack_from("<Q", payload, 24)[0], len(payload) - 32
        )

    def test_several_slots_land_together(self) -> None:
        payload = append_type_dogma_attributes(
            self.table, BURST, {1304: 86485, 1303: 84925, 1302: 91901}
        )

        self.assertEqual(
            [attribute_id for _value, attribute_id in _attributes(payload, BURST)],
            [1298, 1302, 1303, 1304, 2477],
        )

    def test_an_attribute_the_record_already_has_is_refused(self) -> None:
        # Overriding is `_patch_dogma`'s job. Writing the ID twice would leave
        # the client to pick one, and this is not the place to decide which.
        with self.assertRaises(CfsdEncodingError):
            append_type_dogma_attributes(self.table, BURST, {2477: 4622})
        self.assertEqual(_attributes(self.table, BURST), BURST_ATTRIBUTES)

    def test_nothing_to_add_is_the_same_bytes(self) -> None:
        self.assertEqual(
            append_type_dogma_attributes(self.table, BURST, {}), self.table
        )

    def test_a_second_record_can_grow_after_the_first(self) -> None:
        payload = append_type_dogma_attributes(self.table, BURST, {1302: 91901})
        payload = append_type_dogma_attributes(payload, OTHER, {1298: 4622})

        self.assertEqual(
            _attributes(payload, BURST),
            [(1534.0, 1298), (91901.0, 1302), (5120.0, 2477)],
        )
        self.assertEqual(_attributes(payload, OTHER), [(25.0, 6), (4622.0, 1298)])


if __name__ == "__main__":
    unittest.main()
