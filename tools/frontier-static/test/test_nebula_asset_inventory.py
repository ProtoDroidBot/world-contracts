import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nebula_asset_inventory import AssetInventory, DONOR, INDEXES, PINS, TARGET, index_resources


class NebulaAssetInventoryTests(unittest.TestCase):
    def make_inventory(self, donor_rows, target_rows, source, target, graph=b"", extra_cache=()):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        pins = {}
        for channel, rows in ((DONOR, donor_rows), (TARGET, target_rows)):
            index = []
            for logical, physical, payload in rows:
                resource = root / channel.parent / "ResFiles" / physical
                resource.parent.mkdir(parents=True, exist_ok=True)
                resource.write_bytes(payload)
                digest = hashlib.md5(payload).hexdigest()
                index.append(f"{logical},{physical},{digest},{len(payload)},{len(payload)}\n")
            (root / channel).mkdir(parents=True, exist_ok=True)
            for index_name in INDEXES:
                relative = channel / index_name
                payload = "".join(index).encode() if index_name == INDEXES[0] else b""
                (root / relative).write_bytes(payload)
                pins[relative] = hashlib.sha256(payload).hexdigest()
        graph_path = DONOR / "resfiledependencies.yaml"
        (root / graph_path).write_bytes(graph)
        pins[graph_path] = hashlib.sha256(graph).hexdigest()
        for physical, payload in extra_cache:
            resource = root / TARGET.parent / "ResFiles" / physical
            resource.parent.mkdir(parents=True, exist_ok=True)
            resource.write_bytes(payload)
        with patch.dict(PINS, pins, clear=True):
            return AssetInventory(root, source, target)

    def test_reuses_verified_bitmap_and_classifies_genuinely_new_icon(self):
        shared = {"_key": 22, "iconFile": "res:/UI/foo.png"}
        added = {"_key": 31, "iconFile": "res:/UI/nebula.png"}
        inventory = self.make_inventory(
            [("res:/UI/foo.png", "ab/ab1", b"same"), ("res:/ui/nebula.png", "cd/cd2", b"source")],
            [("res:/ui/foo.png", "ef/ef3", b"same")], {"icons": {22: shared, 31: added}}, {"icons": {22: shared}},
        )
        bindings = inventory.item_bindings({"iconID": 22}, {"iconID": 31})
        self.assertEqual([row["disposition"] for row in bindings], ["reuse", "new-candidate"])
        proof = inventory.resources()[0]
        self.assertEqual(proof["sourceSha256"], proof["targetSha256"])
        self.assertEqual(proof["sourceSha256"], hashlib.sha256(b"same").hexdigest())

    def test_occupied_logical_path_holds_new_icon(self):
        icon = {"_key": 31, "iconFile": "res:/UI/nebula.png"}
        inventory = self.make_inventory(
            [("res:/UI/nebula.png", "ab/ab1", b"new bytes")],
            [("res:/ui/NEBULA.png", "cd/cd2", b"old bytes")], {"icons": {31: icon}}, {"icons": {}},
        )
        self.assertEqual(inventory.item_bindings({"iconID": 31})[0]["disposition"], "conflict")
        self.assertEqual(inventory.resources()[0]["status"], "occupied-logical-path-with-different-payload")

    def test_unindexed_existing_target_cache_destination_is_occupied(self):
        icon = {"_key": 31, "iconFile": "res:/ui/nebula.png"}
        inventory = self.make_inventory(
            [("res:/ui/nebula.png", "ab/ab1", b"x")], [], {"icons": {31: icon}}, {"icons": {}},
            extra_cache=[("ab/ab1", b"x")],
        )
        self.assertEqual(inventory.item_bindings({"iconID": 31})[0]["disposition"], "unresolved")
        self.assertEqual(inventory.resources()[0]["status"], "occupied-target-cache-path")

    def test_binary_graph_resolves_aliases_and_holds_unverified_native_closure(self):
        graphic = {"_key": 8, "graphicFile": "res:/model/object.black"}
        mesh = "res:/model/object.gr2"
        root = "res:/model/object.black"
        graph = b"? res:/model/object.red\n:\n- res:/model/object.gr2\n"
        rows = [(root, "ab/ab1", b"root"), (mesh, "cd/cd2", b"mesh")]
        tables = {"graphics": {8: graphic}}
        inventory = self.make_inventory(rows, rows, tables, tables, graph)
        self.assertEqual(inventory.item_bindings({"graphicID": 8})[0]["disposition"], "unresolved")
        self.assertEqual(inventory.definitions()[0]["resourcePaths"], [root, mesh])
        self.assertIn("requires-native-asset-closure", inventory.definitions()[0]["reasons"])
        self.assertTrue(all(proof["status"] == "same-indexed-payload" for proof in inventory.resources()))

    def test_duplicate_windows_path_is_rejected(self):
        rows = b"res:/a.png,ab/ab1,0123456789abcdef0123456789abcdef,3,3\nres:/A.png,cd/cd2,0123456789abcdef0123456789abcdef,3,3\n"
        with self.assertRaisesRegex(ValueError, "Invalid or duplicate resource index"):
            index_resources([(INDEXES[0], rows)])


if __name__ == "__main__":
    unittest.main()
