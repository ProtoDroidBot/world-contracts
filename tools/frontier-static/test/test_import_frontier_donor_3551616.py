import copy
import importlib.util
import json
import math
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("donor355", Path(__file__).resolve().parents[1] / "import_frontier_donor_3551616.py")
donor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(donor)


def geography():
    regions = [{"_key": 10, "center": [0, 0, 0]}]
    constellations = [{"_key": 20, "regionID": 10, "center": [0, 0, 0]}]
    systems, content = [], []
    for sid, star, pid, gid, destination, lid, other in [(30, 100, 200, 300, 301, 400, 31), (31, 101, 201, 301, 300, 401, 30)]:
        systems.append({"_key": sid, "center": [sid, 0, 0], "regionID": 10, "constellationID": 20,
                        "neighbours": [{"solarSystemID": other}], "planetItemIDs": [pid]})
        content.append({"_key": sid, "solarSystemID": sid, "center": [sid, 0, 0], "radius": 100,
                        "star": {"id": star, "radius": 1, "statistics": {"mass": {"$float": "inf"}}},
                        "planets": {str(pid): {"solarSystemID": sid, "position": [1, 2, 3], "radius": 1,
                            "lagrangePoints": {str(lid): [2, 3, 4]}, "moons": {}, "npcStations": {}}},
                        "stargates": {str(gid): {"destination": destination, "planetID": pid,
                            "lagrangePoint": lid, "position": [2, 3, 4]}}})
    jumps = [{"_key": 0, "jumpID": 0, "fromSystemID": 30, "toSystemID": 31,
              "stargateID": 300, "fromCoordinate": [30, 0, 0], "toCoordinate": [31, 0, 0]}]
    locations = [{"_key": 200, "_value": 30}]
    return regions, constellations, systems, content, jumps, locations


def validate(tables):
    regions, constellations, systems, content, jumps, locations = tables
    validator = donor.GeographyValidator(regions, constellations, systems, jumps, locations)
    for row in content:
        validator.content(row)
    return validator.finish()


class DonorImportTests(unittest.TestCase):
    def test_complete_fsd_graph_allows_zero_jump_id_and_tagged_nonfinite_metadata(self):
        report = validate(geography())
        self.assertEqual(report["status"], "source-graph-validated")
        self.assertEqual(report["counts"]["planets"], 2)
        self.assertEqual(report["counts"]["stargates"], 2)
        self.assertFalse(report["sqliteJoins"])
        self.assertFalse(report["geometryComplete"])
        self.assertEqual(report["missingAuthoredGeometry"]["primaryStars.position"], 2)

    def test_hierarchy_geometry_planets_and_reciprocal_gate_errors_reject(self):
        cases = []
        tables = geography(); tables[2][0]["regionID"] = 99; cases.append(tables)
        tables = geography(); tables[3][0]["center"][0] = math.inf; cases.append(tables)
        tables = geography(); tables[2][0]["planetItemIDs"] = [999]; cases.append(tables)
        tables = geography(); tables[3][0]["stargates"]["300"]["destination"] = 999; cases.append(tables)
        tables = geography(); tables[4][0]["toSystemID"] = 30; cases.append(tables)
        tables = geography(); tables[3][0]["planets"]["200"]["hostCelestialID"] = 999; cases.append(tables)
        for tables in cases:
            with self.assertRaises(ValueError):
                validate(tables)

    def test_conflicting_location_cache_is_preserved_as_quarantined_diagnostics(self):
        tables = geography()
        tables[5][:] = [{"_key": 200, "_value": 31}, {"_key": 201, "_value": 31},
                        {"_key": 999, "_value": 9999}]
        report = validate(tables)
        self.assertEqual(report["locationCacheDiagnostics"]["counts"], {
            "rows": 3, "unknownSystemReferences": 1, "matchingObjectOwners": 1,
            "conflictingObjectOwners": 1, "entriesOutsideExportedObjects": 1})
        self.assertEqual(report["counts"]["planets"], 2)

    def test_missing_stellar_host_metadata_prevents_a_geometry_complete_claim(self):
        tables = geography()
        for row in tables[3]:
            row["star"]["position"] = [0, 0, 0]
            for gate in row["stargates"].values():
                gate["radius"] = 1
        report = validate(tables)
        self.assertEqual(report["missingAuthoredGeometry"], {})
        self.assertEqual(report["missingParentMetadata"], {"planets.hostCelestialID": 2})
        self.assertFalse(report["geometryComplete"])
        for row in tables[3]:
            for planet in row["planets"].values():
                planet["hostCelestialID"] = row["star"]["id"]
        self.assertTrue(validate(tables)["geometryComplete"])
        self.assertFalse(validate(tables)["renderableWorldAccepted"])

    def test_nonfinite_values_are_preserved_explicitly_and_never_admitted_as_geometry(self):
        result = donor.normalize({"mass": math.inf, "lower": -math.inf, "unknown": math.nan})
        self.assertEqual(result, {"mass": {"$float": "inf"}, "lower": {"$float": "-inf"}, "unknown": {"$float": "nan"}})
        with self.assertRaises(ValueError):
            donor.vector([result["mass"], 0, 0], "position")

    def test_resource_and_app_indexes_keep_distinct_exact_field_counts(self):
        row = "res:/staticdata/systems.static,ab/abcdef," + "a" * 32 + ",12,8\n"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "index.txt"
            path.write_text(row)
            self.assertEqual(len(donor.index_rows(path)), 1)
            app = row.replace("res:/staticdata/systems.static", "app:/bin64/typesLoader.pyd").rstrip() + ",33188\n"
            path.write_text(app)
            self.assertEqual(len(donor.index_rows(path, app=True)), 1)
            with self.assertRaises(ValueError): donor.index_rows(path)
            path.write_text(app + app)
            with self.assertRaises(ValueError): donor.index_rows(path, app=True)

    def test_output_dot_segments_cannot_bypass_source_overlap_or_unowned_replacement(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "EVE Frontier"
            root.mkdir()
            for output in [root, root / "output", root.parent, base / "unused" / ".." / "EVE Frontier" / "output"]:
                with self.assertRaisesRegex(ValueError, "overlap"):
                    donor.validate_output(root, output)
            output = base / "candidate"
            output.mkdir(); (output / "user.txt").write_text("keep")
            with self.assertRaisesRegex(ValueError, "unowned"):
                donor.validate_output(root, output, True)
            self.assertEqual((output / "user.txt").read_text(), "keep")

    def test_atomic_publish_restores_previous_snapshot_after_injected_rename_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, work = root / "candidate", root / "new"
            output.mkdir(); work.mkdir()
            (output / "data").write_text("old"); (work / "data").write_text("new")
            real_replace = donor.os.replace
            def rename(source, target):
                if source == work:
                    raise OSError("injected publication failure")
                real_replace(source, target)
            with self.assertRaisesRegex(OSError, "injected publication failure"):
                donor.publish(work, output, rename)
            self.assertEqual((output / "data").read_text(), "old")
            self.assertEqual((work / "data").read_text(), "new")

    def test_sqlite_is_exported_readonly_as_a_quarantined_independent_id_space(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "mapObjects.db"
            connection = sqlite3.connect(database)
            connection.execute("CREATE TABLE celestials (itemID INTEGER, solarSystemID INTEGER, x REAL)")
            connection.execute("INSERT INTO celestials VALUES (200, 31, 999)")
            connection.commit(); connection.close()
            before = donor.fingerprint(database)
            outputs = {}
            donor.export_sqlite(database, root / "candidate", outputs, {})
            row = json.loads((root / "candidate/sidecars/sqlite/celestials.jsonl").read_text())
            self.assertEqual(row, {"itemID": 200, "solarSystemID": 31, "x": 999.0})
            self.assertEqual(donor.fingerprint(database), before)
            self.assertFalse((root / "mapObjects.db-wal").exists())
            self.assertEqual(validate(geography())["counts"]["planets"], 2)


if __name__ == "__main__":
    unittest.main()
