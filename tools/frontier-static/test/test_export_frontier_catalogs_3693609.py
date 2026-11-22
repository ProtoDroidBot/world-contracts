import importlib.util
import json
from pathlib import Path
import pickle
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest

SPEC = importlib.util.spec_from_file_location("catalog369", Path(__file__).resolve().parents[1] / "export_frontier_catalogs_3693609.py")
catalog = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(catalog)


class CatalogExportTests(unittest.TestCase):
    def test_normalized_tables_use_established_creator_names_and_target_only_industry(self):
        self.assertEqual(catalog.NORMALIZED["types"], ("types", "types.jsonl"))
        self.assertEqual(catalog.NORMALIZED["typedogma"], ("typeDogma", "typeDogma.jsonl"))
        self.assertEqual(catalog.NORMALIZED["graphicids"], ("graphics", "graphics.jsonl"))
        self.assertEqual(catalog.NORMALIZED["industry_blueprints"][1], "frontierIndustryBlueprints.jsonl")
        self.assertFalse(any(name == "blueprints.jsonl" for _, name in catalog.NORMALIZED.values()))
        self.assertNotIn("landscape", catalog.REQUIRED_NATIVE)
        self.assertTrue({"dungeons", "ecosystem"}.issubset(catalog.REQUIRED_NATIVE))

    def test_source_identity_rejects_other_build_before_any_loader_or_output_work(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "stillness").mkdir()
            (root / "stillness/start.ini").write_text("[main]\nbuild=3640684\n")
            with self.assertRaisesRegex(ValueError, "exact Stillness 3693609"):
                catalog.source_receipts(root)
            with self.assertRaisesRegex(ValueError, "exact Stillness 3712181"):
                catalog.source_receipts(root, 3712181)

    def test_data_only_localization_accepts_values_and_rejects_globals(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "localization.pickle"
            path.write_bytes(pickle.dumps(("en-us", {12: ("Target name", None)})))
            self.assertEqual(catalog.read_localization(path), ("en-us", {12: ("Target name", None)}))
            path.write_bytes(pickle.dumps(("en-us", {12: str})))
            with self.assertRaisesRegex(ValueError, "data-only"):
                catalog.read_localization(path)

    def test_output_overlap_dot_segments_and_foreign_ownership_reject(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "retail"
            root.mkdir()
            for output in [root / "out", base / "unused" / ".." / "retail" / "out"]:
                with self.assertRaisesRegex(ValueError, "overlap"):
                    catalog.validate_output(root, output)
            output = base / "candidate"
            output.mkdir()
            (output / "manifest.json").write_text(json.dumps({"format": catalog.FORMAT, "build": 3640684}))
            with self.assertRaisesRegex(ValueError, "another catalog"):
                catalog.validate_output(root, output, True)

    def test_dbuff_cache_is_query_only_and_rejects_colliding_numeric_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "dbuffs.static"
            connection = sqlite3.connect(path)
            connection.execute("CREATE TABLE cache (key TEXT, value TEXT)")
            connection.execute("INSERT INTO cache VALUES ('1', '{\"name\":\"Target\"}')")
            connection.commit(); connection.close()
            before = catalog.helpers.fingerprint(path)
            self.assertEqual(list(catalog.dbuff_rows(path)), [{"_key": 1, "name": "Target"}])
            self.assertEqual(catalog.helpers.fingerprint(path), before)
            connection = sqlite3.connect(path)
            connection.execute("INSERT INTO cache VALUES ('01', '{}')")
            connection.commit(); connection.close()
            with self.assertRaisesRegex(ValueError, "duplicate"):
                list(catalog.dbuff_rows(path))

    def test_target_catalog_reference_closure_rejects_missing_group_or_category(self):
        source = {"types": {1: SimpleNamespace(groupID=2)}, "groups": {2: SimpleNamespace(categoryID=3)}, "categories": {3: object()}}
        self.assertTrue(catalog.catalog_reference_report(source)["typeGroupCategoryClosure"])
        del source["categories"][3]
        with self.assertRaisesRegex(ValueError, "closure is incomplete"):
            catalog.catalog_reference_report(source)

    def test_ecosystem_projection_needs_no_landscape_placements(self):
        source = SimpleNamespace(name="Target ecosystem", entryPattern=SimpleNamespace(dungeonID=4),
            naturalWorldPatterns=[SimpleNamespace(dungeonID=5, weight=0.5, minOccurrences=1, maxOccurrences=2)])
        row = catalog.ecosystem_row(8, source)
        self.assertEqual(row["entryDungeonID"], 4)
        self.assertEqual(row["naturalWorldPatterns"][0]["dungeonID"], 5)
        self.assertNotIn("solarSystemID", row)

    def test_supplemental_singleton_roots_are_preserved_without_fabricating_table_ids(self):
        rows = list(catalog.raw_native_rows("audiometadata", SimpleNamespace(version=3), {}))
        self.assertEqual(rows, [{"_key": "root", "_rootKind": "singleton", "value": {"version": 3}}])
        with self.assertRaisesRegex(ValueError, "not a mapping"):
            list(catalog.raw_native_rows("types", SimpleNamespace(version=3), {}))


if __name__ == "__main__":
    unittest.main()
