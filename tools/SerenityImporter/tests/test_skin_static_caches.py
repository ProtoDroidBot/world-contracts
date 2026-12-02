"""The client half of a skin, and why the server half is not enough.

`shipCosmeticsCatalog` tells EveJS a licence exists and which hull it dresses.
It does not put the skin in front of the player and it cannot: the client keeps
its own copy of `skins`, `skinlicenses` and `skinmaterials` as
`res:/staticdata/*.static` caches and resolves every skin ID it is handed
against them. A miss is not a missing row in the panel --
`cosmeticsSvc._CreateFirstPartySkinDataFromID` raises `KeyError: 'No Static
Data'` and the whole Personalization tab dies with it. That is what an import
carrying only the server half shipped, and the crash is reachable the moment
anything grants one of those licences.

The browse list under *Other available SKINs for the <hull>* is one bucket of
`skins.static`'s `indexes` table, `typeID.<hull> -> <skinID>`, which is why the
index rows matter as much as the cache rows and get their own tests here.

Measured against the target client at build 3396210: 6955 skins, 11784
licences, 859 materials, and 35869 index rows that `static_cache_index_rows`
reproduces exactly.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from serenity_importer.auxiliary import (
    _merge_skin_cache_once,
    _sqlite_cache_rows,
    _sqlite_index_rows,
)
from serenity_importer.models import SkinAudit
from serenity_importer.skins import (
    SkinImportError,
    client_cache_rows,
    rows_to_write,
    static_cache_index_rows,
    verify_static_cache_indexes,
)

CRESCENT = 89107
DZIEWANNA = 91901
CRESCENT_KHANID = 12557

# Shaped as a real client row is: Serenity's own flags, and a `types` list that
# names more hulls than a partial import necessarily installs.
SOURCE_SKIN = {
    "internalName": "Crescent Khanid",
    "skinMaterialID": 4,
    "visibleTranquility": False,
    "skinID": CRESCENT_KHANID,
    "allowCCPDevs": True,
    "visibleSerenity": True,
    "types": [CRESCENT, DZIEWANNA],
}
TARGET_SKIN = {
    "internalName": "Muninn Aurora Universalis",
    "skinMaterialID": 2572,
    "visibleTranquility": True,
    "skinDescription": 639779,
    "skinID": 11542,
    "allowCCPDevs": True,
    "visibleSerenity": False,
    "types": [12015],
}


def _skin(**overrides) -> SkinAudit:
    fields = {
        "skin_id": CRESCENT_KHANID,
        "internal_name": "Crescent Khanid",
        "skin_material_id": 4,
        "material_set_id": 449,
        "ship_type_ids": [CRESCENT],
        "license_type_ids": [89682],
    }
    fields.update(overrides)
    return SkinAudit(**fields)


def _source_tables() -> dict[str, dict[int, dict]]:
    return {
        "skins": {CRESCENT_KHANID: dict(SOURCE_SKIN)},
        "skinLicenses": {
            89682: {
                "duration": -1,
                "skinID": CRESCENT_KHANID,
                "licenseTypeID": 89682,
            }
        },
        "skinMaterials": {
            4: {"materialSetID": 449, "displayNameID": 544062, "skinMaterialID": 4}
        },
    }


def _write_cache(path: Path, rows: dict[str, dict], table: str) -> bytes:
    """A cache file with its index table derived the way the client's is."""

    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "CREATE TABLE cache (key TEXT PRIMARY KEY, value TEXT, time FLOAT)"
        )
        connection.execute("CREATE TABLE indexes (key TEXT, value TEXT)")
        for key, row in rows.items():
            connection.execute(
                "INSERT INTO cache (key, value, time) VALUES (?, ?, ?)",
                (key, json.dumps(row), 1700000000.0),
            )
            connection.executemany(
                "INSERT INTO indexes (key, value) VALUES (?, ?)",
                static_cache_index_rows(table, key, row),
            )
        connection.commit()
    finally:
        connection.close()
    return path.read_bytes()


class IndexDerivationTests(unittest.TestCase):
    def test_a_skin_row_indexes_one_bucket_per_hull(self) -> None:
        # This bucket is the browse list. A staged row with no `typeID` entry
        # is a skin the hull's Personalization panel will never offer.
        rows = static_cache_index_rows("skins", "12557", SOURCE_SKIN)
        self.assertIn((f"typeID.{CRESCENT}", "12557"), rows)
        self.assertIn((f"typeID.{DZIEWANNA}", "12557"), rows)

    def test_the_three_flags_are_spelled_the_way_the_client_writes_them(self) -> None:
        # Python's `str(True)`, not JSON's `true`, and bucket names that are
        # not the field names.
        rows = dict(static_cache_index_rows("skins", "12557", SOURCE_SKIN))
        self.assertEqual(rows["CCP.True"], "12557")
        self.assertEqual(rows["SERENITY.True"], "12557")
        self.assertEqual(rows["TRANQUILITY.False"], "12557")

    def test_a_field_the_row_omits_contributes_no_bucket(self) -> None:
        # Only 987 of the target's 6955 skins carry `isStructureSkin`, so an
        # absent field has to mean no entry rather than a `False` one.
        rows = dict(static_cache_index_rows("skins", "12557", SOURCE_SKIN))
        self.assertNotIn("isStructureSkin.False", rows)
        structure = {**SOURCE_SKIN, "isStructureSkin": True}
        self.assertIn(
            "isStructureSkin.True",
            dict(static_cache_index_rows("skins", "12557", structure)),
        )

    def test_the_other_two_tables_index_a_single_bucket_each(self) -> None:
        licence = {"duration": -1, "skinID": CRESCENT_KHANID, "licenseTypeID": 89682}
        self.assertEqual(
            static_cache_index_rows("skinLicenses", "89682", licence),
            [(f"skinID.{CRESCENT_KHANID}", "89682")],
        )
        material = {"materialSetID": 449, "displayNameID": 1, "skinMaterialID": 4}
        self.assertEqual(
            static_cache_index_rows("skinMaterials", "4", material),
            [("skinMaterialID.4", "4")],
        )

    def test_a_client_that_indexes_differently_is_refused(self) -> None:
        # The spec was read off one build's files. Nothing writes a bucket
        # until it has been shown to reproduce the buckets already there, so a
        # build that changed the scheme fails the compile instead of shipping a
        # skin the browse list cannot find.
        rows = {"11542": TARGET_SKIN}
        actual = static_cache_index_rows("skins", "11542", TARGET_SKIN)
        verify_static_cache_indexes("skins", rows, actual)
        with self.assertRaises(SkinImportError):
            verify_static_cache_indexes(
                "skins", rows, [*actual, ("hullID.12015", "11542")]
            )


class ClientRowTests(unittest.TestCase):
    def test_types_is_the_narrowed_list_not_the_source_row(self) -> None:
        # A partial import installs some of a skin's hulls, and this list is
        # what the browse panel reads. The catalogue narrows it for the same
        # reason.
        rows = client_cache_rows([_skin()], _source_tables())
        self.assertEqual(rows["skins"]["12557"]["types"], [CRESCENT])

    def test_visible_on_tranquility_is_authored(self) -> None:
        # The one authored value on this path. Every Serenity skin ships
        # `visibleTranquility: false`, and a Tranquility client files those
        # into a bucket it never reads -- so copying the flag verbatim stages
        # all four records correctly and still shows the player nothing.
        self.assertFalse(SOURCE_SKIN["visibleTranquility"])
        rows = client_cache_rows([_skin()], _source_tables())
        self.assertTrue(rows["skins"]["12557"]["visibleTranquility"])

    def test_where_the_row_came_from_is_left_alone(self) -> None:
        rows = client_cache_rows([_skin()], _source_tables())
        self.assertTrue(rows["skins"]["12557"]["visibleSerenity"])

    def test_the_licence_and_material_are_carried_verbatim(self) -> None:
        rows = client_cache_rows([_skin()], _source_tables())
        self.assertEqual(rows["skinLicenses"]["89682"]["skinID"], CRESCENT_KHANID)
        self.assertEqual(rows["skinMaterials"]["4"]["materialSetID"], 449)

    def test_a_skin_whose_source_row_is_gone_is_refused(self) -> None:
        with self.assertRaises(SkinImportError):
            client_cache_rows([_skin(skin_id=99999)], _source_tables())

    def test_a_material_the_target_has_is_reuse_not_a_collision(self) -> None:
        # Material 4 is stock, shared with the target's own skins. Rewriting it
        # would repaint them to fix ours.
        wanted = {"4": {"skinMaterialID": 4}, "3157": {"skinMaterialID": 3157}}
        self.assertEqual(
            sorted(rows_to_write("skinMaterials", wanted, {"4"})), ["3157"]
        )

    def test_a_skin_the_target_has_is_replaced(self) -> None:
        # The audit has already declared this and warned about it, and only
        # this import's copy carries the narrowed `types` list.
        wanted = {"12557": SOURCE_SKIN}
        self.assertEqual(sorted(rows_to_write("skins", wanted, {"12557"})), ["12557"])


class MergeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory(prefix="elysian-skin-cache-")
        self.root = Path(self._temporary.name)
        self.addCleanup(self._temporary.cleanup)
        self.target = _write_cache(
            self.root / "target.static", {"11542": TARGET_SKIN}, "skins"
        )

    def _merge(self, rows, name="a"):
        payload = _merge_skin_cache_once(
            self.target, "skins", rows, 1700000000.0, self.root / f"{name}.static"
        )
        return payload, self.root / f"{name}.static"

    def test_an_inserted_skin_brings_its_browse_bucket(self) -> None:
        new = client_cache_rows([_skin()], _source_tables())["skins"]
        _payload, path = self._merge(new)
        self.assertIn(
            (f"typeID.{CRESCENT}", "12557"), _sqlite_index_rows(path)
        )
        self.assertEqual(len(_sqlite_cache_rows(path)), 2)

    def test_the_targets_own_rows_and_buckets_survive(self) -> None:
        new = client_cache_rows([_skin()], _source_tables())["skins"]
        _payload, path = self._merge(new)
        self.assertIn("11542", _sqlite_cache_rows(path))
        self.assertIn(("typeID.12015", "11542"), _sqlite_index_rows(path))

    def test_replacing_a_row_takes_its_stale_buckets_with_it(self) -> None:
        # A narrowed selection must not leave a hull pointing at a skin whose
        # `types` list no longer names it.
        widened = {"11542": {**TARGET_SKIN, "types": [12015, 12016]}}
        payload, _path = self._merge(widened, "wide")
        second = _merge_skin_cache_once(
            payload,
            "skins",
            {"11542": {**TARGET_SKIN, "types": [12015]}},
            1700000000.0,
            self.root / "narrow.static",
        )
        self.assertTrue(second)
        rows = _sqlite_index_rows(self.root / "narrow.static")
        self.assertIn(("typeID.12015", "11542"), rows)
        self.assertNotIn(("typeID.12016", "11542"), rows)

    def test_the_merge_is_deterministic(self) -> None:
        new = client_cache_rows([_skin()], _source_tables())["skins"]
        first, _ = self._merge(new, "first")
        second, _ = self._merge(new, "second")
        self.assertEqual(first, second)

    def test_the_merged_file_still_satisfies_the_index_rule(self) -> None:
        new = client_cache_rows([_skin()], _source_tables())["skins"]
        _payload, path = self._merge(new)
        verify_static_cache_indexes(
            "skins",
            {
                key: json.loads(value)
                for key, (value, _time) in _sqlite_cache_rows(path).items()
            },
            _sqlite_index_rows(path),
        )


if __name__ == "__main__":
    unittest.main()
