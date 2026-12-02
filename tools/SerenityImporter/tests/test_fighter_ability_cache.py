"""The half of a fighter's abilities the player actually sees.

`fighterAbilities` is the server document, and on its own it produces a
squadron that launches, obeys movement commands and shows an empty ability
bar. EveJS transmits only remaining charges and cooldown end times, both keyed
by slot ID (`fighterRuntime.js::buildFighterAbilitySlotStatesPayload`), and
never says which abilities a squadron has -- the client reads that from its own
`res:/staticdata/fighterabilitiesbytype.static`, keyed by typeID.

Measured against the target client at build 3396210: 94 fighter rows, highest
ID 83594, none of Serenity's. So the import stages that file too, through the
same `.static` merge the Info Bubbles cache already uses.

The merge is whole rows rather than keys inside one row, which is the one
difference from Info Bubbles and the reason for the tests below: the source
JSON is carried verbatim, and only the timestamp is authored.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from serenity_importer.auxiliary import (
    _merge_fighter_abilities_once,
    _sqlite_cache_rows,
)

SHRIKE = 77067
PHOENICURUS = 77068

# Spacing and key order as SQLite hands them back from a real client cache --
# deliberately not what `json.dumps` would produce, so a round trip shows up.
PHOENICURUS_VALUE = (
    '{"abilitySlot2": {"abilityID": 35, "charges": {"chargeCount": 18, '
    '"rearmTimeSeconds": 4.0}}, "abilitySlot0": {"abilityID": 44}, '
    '"abilitySlot1": {"abilityID": 4, "cooldownSeconds": 60.0}}'
)
SHRIKE_VALUE = (
    '{"abilitySlot0": {"abilityID": 22}, '
    '"abilitySlot1": {"abilityID": 4, "cooldownSeconds": 60.0}}'
)


def _write_cache(path: Path, rows: dict[str, tuple[str, float]]) -> bytes:
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "CREATE TABLE cache (key TEXT PRIMARY KEY, value TEXT, time FLOAT)"
        )
        connection.execute("CREATE TABLE indexes (key TEXT, value TEXT)")
        connection.executemany(
            "INSERT INTO cache (key, value, time) VALUES (?, ?, ?)",
            [(key, value, time) for key, (value, time) in rows.items()],
        )
        connection.commit()
    finally:
        connection.close()
    return path.read_bytes()


class FighterAbilityCacheMergeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory(
            prefix="elysian-fighter-cache-test-"
        )
        self.root = Path(self._temporary.name)
        self.addCleanup(self._temporary.cleanup)
        self.target_payload = _write_cache(
            self.root / "target.static",
            {
                "40556": ('{"abilitySlot0": {"abilityID": 22}}', 100.0),
                "40557": ('{"abilitySlot0": {"abilityID": 44}}', 250.0),
                "40558": ('{"abilitySlot0": {"abilityID": 2}}', 175.0),
            },
        )
        self.source_rows = {
            str(PHOENICURUS): (PHOENICURUS_VALUE, 9.0),
            str(SHRIKE): (SHRIKE_VALUE, 9.0),
            "40556": ('{"abilitySlot0": {"abilityID": 99}}', 9.0),
        }

    def _merge(self, type_ids, row_time=250.0, name="compiled.static"):
        return _sqlite_cache_rows(
            self._merge_path(type_ids, row_time, name)
        )

    def _merge_path(self, type_ids, row_time=250.0, name="compiled.static"):
        path = self.root / name
        _merge_fighter_abilities_once(
            self.target_payload,
            self.source_rows,
            list(type_ids),
            row_time,
            path,
        )
        return path

    def test_the_fighter_gains_a_row_the_target_did_not_have(self) -> None:
        rows = self._merge([PHOENICURUS])
        self.assertIn(str(PHOENICURUS), rows)
        self.assertEqual(len(rows), 4)

    def test_the_source_json_is_carried_verbatim(self) -> None:
        # A decode/encode round trip would reorder the keys and respell the
        # floats. The client parses either, but the value it reads should be
        # the value Serenity shipped rather than this tool's rendering of it.
        rows = self._merge([PHOENICURUS])
        self.assertEqual(rows[str(PHOENICURUS)][0], PHOENICURUS_VALUE)

    def test_the_row_still_parses_as_the_client_will_read_it(self) -> None:
        rows = self._merge([PHOENICURUS])
        self.assertEqual(
            json.loads(rows[str(PHOENICURUS)][0])["abilitySlot0"],
            {"abilityID": 44},
        )

    def test_an_inserted_row_takes_the_target_timestamp(self) -> None:
        # Not Serenity's 9.0. The row should be indistinguishable from one the
        # target build generated.
        rows = self._merge([PHOENICURUS])
        self.assertEqual(rows[str(PHOENICURUS)][1], 250.0)

    def test_every_existing_row_is_untouched(self) -> None:
        rows = self._merge([PHOENICURUS, SHRIKE])
        self.assertEqual(
            rows["40556"], ('{"abilitySlot0": {"abilityID": 22}}', 100.0)
        )
        self.assertEqual(
            rows["40557"], ('{"abilitySlot0": {"abilityID": 44}}', 250.0)
        )

    def test_a_row_the_target_already_has_is_refused(self) -> None:
        # Serenity carries its own 40556 and it differs. Overwriting a row the
        # target owns would change fitting on a Tranquility fighter to fix a
        # Serenity one, which is the trade this suite never makes.
        with self.assertRaises(ValueError):
            self._merge([40556])

    def test_a_row_serenity_does_not_carry_is_refused(self) -> None:
        with self.assertRaises(KeyError):
            self._merge([99999])

    def test_a_refused_merge_leaves_no_partial_write(self) -> None:
        # 77068 inserts before 99999 fails, and the file must not ship with
        # one of the two fighters in it.
        with self.assertRaises(KeyError):
            self._merge([PHOENICURUS, 99999])
        rows = _sqlite_cache_rows(self.root / "compiled.static")
        self.assertNotIn(str(PHOENICURUS), rows)

    def test_the_merge_is_byte_for_byte_deterministic(self) -> None:
        # What the compiler's double-compile check is asserting. A SQLite
        # write that varied would make the bundle's own checksum unusable.
        first = self._merge_path([PHOENICURUS, SHRIKE], name="a.static")
        second = self._merge_path([PHOENICURUS, SHRIKE], name="b.static")
        self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_insert_order_does_not_change_the_bytes(self) -> None:
        first = self._merge_path([PHOENICURUS, SHRIKE], name="c.static")
        second = self._merge_path([SHRIKE, PHOENICURUS], name="d.static")
        self.assertEqual(
            _sqlite_cache_rows(first), _sqlite_cache_rows(second)
        )

    def test_no_fighters_leaves_the_file_as_it_was(self) -> None:
        path = self._merge_path([], name="empty.static")
        self.assertEqual(
            _sqlite_cache_rows(path), _sqlite_cache_rows(
                self.root / "target.static"
            )
        )


if __name__ == "__main__":
    unittest.main()
