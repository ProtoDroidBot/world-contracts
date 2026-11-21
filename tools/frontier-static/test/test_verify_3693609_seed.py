import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "verify_3693609_seed.py"
SPEC = importlib.util.spec_from_file_location("verify_seed", SCRIPT)
verify = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verify)


class SeedVerificationTests(unittest.TestCase):
    def test_streamed_table_crosses_chunk_boundaries_without_loading_whole_array(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "table.json"
            rows = [{"id": 1, "name": 'quoted { " } ' * 110000}, {"id": 2, "position": {"x": 1.123456789012345}}]
            file.write_text(json.dumps({"source": {}, "celestials": rows}, indent=2))
            self.assertEqual(list(verify.table_rows(file, "celestials")), rows)

    def test_exact_celestial_precision_radius_name_and_parent_validation(self):
        source = {"id": 101, "typeId": 10, "position": {"x": 1.123456789012345, "y": -2, "z": 3}, "radiusM": 7.000000000000001, "name": "Authored body", "celestialIndex": 2}
        expected = {101: (source, {"id": 3, "name": "Source system"}, 100, "planet")}
        types, groups = {10: {"groupID": 7, "radius": 1}}, {7: {"categoryID": 2}}
        row = {"itemID": 101, "solarSystemID": 3, "orbitID": 100, "typeID": 10, "groupID": 7, "categoryID": 2, "position": dict(source["position"]),
               "radius": source["radiusM"], "itemName": source["name"], "celestialIndex": 2, "explorationWorldRevision": "revision"}
        self.assertEqual(verify.validate_celestials([row], expected, types, groups, "revision"), {"planet": 1})
        for field, value in (("orbitID", 105), ("radius", 7), ("typeID", 11), ("itemName", "Old name"), ("explorationWorldRevision", "old")):
            with self.assertRaises(ValueError):
                verify.validate_celestials([{**row, field: value}], expected, types, groups, "revision")
        with self.assertRaises(ValueError):
            verify.validate_celestials([{**row, "position": {**source["position"], "x": 1.123}}], expected, types, groups, "revision")
        with self.assertRaises(ValueError):
            verify.validate_celestials([row, row], expected, types, groups, "revision")

    def test_report_cannot_modify_immutable_input_tree_or_ancestor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            verify.output_guard(root / "receipts/report.json", [source])
            for file in (source / "report.json", source, root):
                with self.assertRaises(ValueError):
                    verify.output_guard(file, [source])

    def test_declared_paths_and_hashes_are_checked(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "table.json").write_text("{}")
            receipt = verify.fingerprint(root / "table.json")
            self.assertEqual(verify.check_receipt(root, "table.json", receipt), receipt)
            with self.assertRaises(ValueError):
                verify.check_receipt(root, "table.json", {**receipt, "sha256": "a" * 64})
            with self.assertRaises(ValueError):
                verify.safe_file(root, "../table.json")

    def test_large_integer_json_spelling_preserves_the_same_binary64_coordinate(self):
        verify.position({"x": -5103797143377435000, "y": 0, "z": 0}, {"x": -5.103797143377435e18, "y": 0.0, "z": 0.0}, "galaxy")

    def test_bootstrap_requires_owned_existing_capsule_and_exact_local_credential(self):
        characters = {"140000001": {"stationID": 64000001, "homeStationID": 64000001, "cloneStationID": 64000001, "solarSystemID": 30000004,
                                    "typeID": 1380, "shipTypeID": 670, "shipID": 123, "factionID": 0, "empireID": 0, "schoolID": 0}}
        items = {"123": {"ownerID": 140000001, "typeID": 670, "categoryID": 6, "locationID": 64000001}}
        accounts = {"test": {"id": 1, "passwordhash": verify.LOCAL_TEST_PASSWORD_HASH}}
        arguments = [characters, items, accounts, {670, 1380}, {"id": 64000001, "solarSystemID": 30000004}, {"factionID": 0, "schoolID": 0}]
        verify.validate_bootstrap(*arguments)
        for invalid_items in ({}, {"123": {**items["123"], "ownerID": 140000002}}, {"123": {**items["123"], "typeID": 606}}):
            with self.assertRaisesRegex(ValueError, "active ship"):
                verify.validate_bootstrap(characters, invalid_items, *arguments[2:])
        with self.assertRaisesRegex(ValueError, "password contract"):
            verify.validate_bootstrap(characters, items, {"test": {"id": 1, "passwordhash": "legacy"}}, *arguments[3:])


if __name__ == "__main__":
    unittest.main()
