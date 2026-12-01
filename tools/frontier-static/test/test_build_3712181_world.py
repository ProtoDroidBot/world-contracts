import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


SPEC = importlib.util.spec_from_file_location("world371", Path(__file__).resolve().parents[1] / "build-3712181-world.py")
world371 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(world371)


class World3712181Tests(unittest.TestCase):
    def test_recovered_world_rejects_different_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "world.json"
            path.write_text('{"targetBuild":3693609}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "historical world receipt"):
                world371.read_donor_world(path)
            with self.assertRaisesRegex(ValueError, "historical world receipt"):
                world371.read_donor_world(path, 3767371)

    def test_target_catalog_claims_are_bound_to_exact_file_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            catalog = Path(directory)
            archive = world371.TARGET_ARCHIVES[3712181]
            source_files = {"files": {"stillness/code.ccp": {"sha256": archive}}}
            manifest = {
                "format": "evejs-frontier-native-catalogs-v1", "build": 3712181, "archiveSHA256": archive,
                "decoder": {"bits": 64}, "source": {"before": source_files, "after": source_files},
                "catalogFiles": list(world371.CATALOG_FILES), "outputs": {},
            }
            payload = b'{"_key":1}\n'
            for name in world371.CATALOG_FILES:
                (catalog / name).write_bytes(payload)
                manifest["outputs"][name] = {"sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload), "rows": 1}
            (catalog / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            proof, tables = world371.read_target_catalog(catalog)
            self.assertEqual(proof["outputs"]["types.jsonl"]["bytes"], len(payload))
            self.assertEqual(tables[0][1], {"_key": 1})
            with self.assertRaisesRegex(ValueError, "Exact 3767371"):
                world371.read_target_catalog(catalog, 3767371)
            (catalog / "graphics.jsonl").write_bytes(b'{"_key":2}\n')
            with self.assertRaisesRegex(ValueError, "graphics.jsonl"):
                world371.read_target_catalog(catalog)

    def test_crosswalk_preserves_source_identity_and_accepts_target_radius(self):
        source = {"85226": {"sourceGroupID": 15, "sourceGraphicID": 27819, "targetCategoryID": 3}}
        types = {85226: {"groupID": 15, "graphicID": 27819, "radius": 35500}}
        groups, categories, graphics = {15: {"categoryID": 3}}, {3: {}}, {27819: {}}
        walk = world371.crosswalk(source, [types, groups, categories, graphics])
        self.assertEqual(walk["85226"]["targetRadius"], 35500)
        self.assertEqual(walk["85226"]["targetGraphicID"], 27819)
        with self.assertRaisesRegex(ValueError, "Incompatible 3712181"):
            world371.crosswalk(source, [types, groups, categories, {}])


if __name__ == "__main__":
    unittest.main()
