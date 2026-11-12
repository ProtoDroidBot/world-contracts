import importlib.util
import json
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest
from unittest import mock


SPEC = importlib.util.spec_from_file_location("verify_donor", Path(__file__).resolve().parents[1] / "verify_frontier_donor_3551616.py")
verifier = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verifier)


class DonorVerificationTests(unittest.TestCase):
    def test_nonfinite_metadata_tags_are_distinct_from_invalid_json_and_geometry(self):
        self.assertEqual(verifier.strict_json('{"mass":{"$float":"inf"}}'), {"mass": {"$float": "inf"}})
        for data in ('{"mass":Infinity}', '{"id":1,"id":2}'):
            with self.assertRaises(ValueError):
                verifier.strict_json(data)
        with self.assertRaisesRegex(ValueError, "geometry vector"):
            verifier.vector([{"$float": "inf"}, 0, 0], "position")

    def test_jump_zero_is_valid_and_every_fixed_source_record_is_read(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "ResFiles").mkdir()
            payload = struct.pack("<I", 3536) + b"".join(
                struct.pack("<IIIIBdddddd", i, 60000001 + i * 2, 30000001, 30000002, i % 3,
                            1., 2., 3., 4., 5., 6.) for i in reversed(range(3536)))
            path = root / "ResFiles/jumps.bin"
            path.write_bytes(payload)
            source = {"resources": {"res:/staticdata/jumps.static": {"cachePath": "jumps.bin"}}}
            values = verifier.fixed_jump_source(root, source)
            self.assertEqual(set(values), set(range(3536)))
            self.assertEqual(values[0]["jumpID"], 0)
            self.assertEqual(values[0]["fromCoordinate"], [1., 2., 3.])
            path.write_bytes(payload[:-1])
            with self.assertRaisesRegex(ValueError, "jump layout"):
                verifier.fixed_jump_source(root, source)

    def test_output_verification_rejects_changed_bytes_and_wrong_row_counts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / "table.jsonl"
            output.write_text('{"_key":1}\n')
            receipt = {"rows": 1, **verifier.fingerprint(output)}
            with mock.patch.dict(verifier.EXPECTED_ROWS, {}, clear=True):
                self.assertEqual(verifier.verify_outputs(root, {"table.jsonl": receipt})["table.jsonl"]["rows"], 1)
                with self.assertRaisesRegex(ValueError, "row count"):
                    verifier.verify_outputs(root, {"table.jsonl": {**receipt, "rows": 2}})
                output.write_text('{"_key":2}\n')
                with self.assertRaisesRegex(ValueError, "fingerprint differs"):
                    verifier.verify_outputs(root, {"table.jsonl": receipt})

    def test_undeclared_files_and_escaping_paths_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "unexpected.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "undeclared"):
                verifier.verify_outputs(root, {})
            with self.assertRaisesRegex(ValueError, "Unsafe declared relative"):
                verifier.safe_file(root, "../outside.json")

    def test_report_output_guard_preserves_both_read_only_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            donor, artifact = root / "donor", root / "artifact"
            for output in (donor / "receipt.json", donor / "ResFiles/receipt.json", artifact / "receipt.json"):
                with self.assertRaisesRegex(ValueError, "outside donor"):
                    verifier.report_path(output, donor, artifact)
            accepted = root / "docs/receipt.json"
            self.assertEqual(verifier.report_path(accepted, donor, artifact), accepted.absolute())
            self.assertFalse(accepted.parent.exists())

    def test_sqlite_sidecar_rejects_changed_original_columns(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / "donor/stillness/bin64/staticdata/mapObjects.db"
            database.parent.mkdir(parents=True)
            artifact = root / "artifact/sidecars/sqlite"
            artifact.mkdir(parents=True)
            with sqlite3.connect(database) as connection:
                connection.execute("CREATE TABLE celestials(celestialID INTEGER PRIMARY KEY,solarSystemID INTEGER,x REAL)")
                connection.execute("CREATE TABLE npcStations(stationID INTEGER PRIMARY KEY)")
                connection.execute("INSERT INTO celestials VALUES(1,30000001,2.0)")
                connection.commit()
                connection.row_factory = sqlite3.Row
                schema = [dict(row) for row in connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name")]
            connection.close()
            (artifact / "schema.json").write_text(json.dumps(schema))
            (artifact / "celestials.jsonl").write_text('{"celestialID":1,"solarSystemID":30000001,"x":3.0}\n')
            with self.assertRaisesRegex(ValueError, "changed original row"):
                verifier.verify_sqlite(root / "artifact", root / "donor")


if __name__ == "__main__":
    unittest.main()
