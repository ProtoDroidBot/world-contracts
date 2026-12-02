from __future__ import annotations

import hashlib
import pickle
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from elysian_item_forge.catalog import ClientCatalog
from elysian_item_forge.allocation import allocate_pack
from elysian_item_forge.compiler import _native_values_match
from elysian_item_forge.deployment import prepare_item_bundle
from elysian_item_forge.localization import patch_language_payload, read_language_payload
from elysian_item_forge.models import CustomItem, ItemPack


class FrontierLocalizationTests(unittest.TestCase):
    def test_native_float32_rounding_and_dictionary_key_projection(self):
        self.assertTrue(_native_values_match({"i:54": 1.100000023841858}, {54: 1.1}))
        self.assertFalse(_native_values_match({"i:54": 1.2}, {54: 1.1}))
        self.assertTrue(_native_values_match({"s:literal": 1}, {"s:literal": 1}))

    def test_protocol_four_preserves_frames_language_and_original_messages(self):
        original = {1: ("Existing 東京", {"metadata": 4}, None), 2: (b"bytes", None, None)}
        payload = pickle.dumps(("en-us", original), protocol=4)
        pack = ItemPack.create("Frontier", 3502403)
        item = CustomItem.create(42, "Example")
        item.name = "Frontier 東京\nitem"
        item.description = "A description \\ with escapes"
        item.name_message_id, item.description_message_id = 2_000_000, 2_000_001
        pack.items.append(item)

        patched = patch_language_payload(payload, pack)

        self.assertEqual(patched[:2], b"\x80\x04")
        language, messages = read_language_payload(patched)
        self.assertEqual(language, "en-us")
        self.assertEqual({key: messages[key] for key in original}, original)
        self.assertEqual(messages[2_000_000][0], item.name)
        self.assertEqual(messages[2_000_001][0], item.description)

    def test_duplicate_allocated_localization_ids_are_refused(self):
        pack = ItemPack.create("Frontier", 3502403)
        item = CustomItem.create(42, "Example")
        item.name_message_id = item.description_message_id = 2_000_000
        pack.items.append(item)
        with self.assertRaisesRegex(ValueError, "collides"):
            patch_language_payload(pickle.dumps(("en-us", {}), protocol=4), pack)


class FrontierCatalogTests(unittest.TestCase):
    def test_native_rendered_icon_needs_no_custom_icon_allocation(self):
        item = CustomItem.create(91107, "Carom")
        item.inherit_no_icon = True
        pack = ItemPack.create("Carom clone", 3502403)
        pack.items.append(item)
        allocate_pack(pack, SimpleNamespace(types={91107: {}}, icons={}), set())
        self.assertIsNotNone(item.target_type_id)
        self.assertIsNone(item.target_icon_id)
        self.assertIsNone(item.effective_icon_id)
        self.assertTrue(CustomItem.from_dict(item.to_dict()).inherit_no_icon)

    def test_frontier_ids_never_resolve_against_legacy_server_authority(self):
        profile = SimpleNamespace(build=3502403, is_frontier=True, client_root=Path("client"), tq_root=Path("client/stillness"))
        localized = SimpleNamespace(logical_path="res:/localizationfsd/localization_fsd_en-us.pickle")
        index = SimpleNamespace(records=[localized], get=lambda _: None,
                                read=lambda _: pickle.dumps(("en-us", {
                                    50: ("Frontier module", None, None),
                                    60: ("Frontier group", None, None),
                                }), protocol=4))
        tables = {
            "types": {42: {"typeNameID": 50, "groupID": 7, "published": True}},
            "groups": {7: {"groupNameID": 60, "categoryID": 7}},
            "typedogma": {42: {"dogmaAttributes": [{"attributeID": 54, "value": 2.5}]}},
            "iconids": {}, "dogmaattributes": {},
        }
        with patch("elysian_item_forge.catalog.discover_build_profile", return_value=profile), \
             patch("elysian_item_forge.catalog.discover_export_root", return_value=Path("exports")), \
             patch("elysian_fsd.native_export.export_is_current", return_value=True), \
             patch("elysian_item_forge.catalog.table_export_path", side_effect=lambda _, name: Path(name)), \
             patch("elysian_item_forge.catalog.load_jsonl_table", side_effect=lambda path: tables[str(path)]), \
             patch("elysian_item_forge.catalog.ResourceIndex.load", return_value=index), \
             patch("elysian_item_forge.catalog.server_data_root", side_effect=AssertionError("Legacy server accessed")):
            catalog = ClientCatalog.load(Path("client"), Path("legacy-server"))
        item = catalog.by_type_id[42]
        self.assertEqual((item.name, item.group_name, item.category_id),
                         ("Frontier module", "Frontier group", 7))
        self.assertEqual(catalog.attributes_for(42), {54: 2.5})
        self.assertEqual(catalog.server_types, {})


class FrontierBundleTests(unittest.TestCase):
    def test_client_bundle_contains_no_server_or_market_artifacts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            client = root / "EVE Frontier"
            stillness = client / "stillness"
            stillness.mkdir(parents=True)
            source = client / "ResFiles" / "aa" / "old"
            source.parent.mkdir(parents=True)
            payload = b"baseline"
            source.write_bytes(payload)
            logical = "res:/staticdata/types.fsdbinary"
            index_path = stillness / "resfileindex.txt"
            index_path.write_text(f"{logical},aa/old,{hashlib.md5(payload).hexdigest()},8,8\n", encoding="utf-8")
            table = SimpleNamespace(name="types", schema_fingerprint="schema", logical_path=logical)
            profile = SimpleNamespace(is_frontier=True, build=3502403, client_root=client, tq_root=stillness,
                                      resource_index_path=index_path, tables={"types": table},
                                      table=lambda _: table)
            catalog = SimpleNamespace(profile=profile, server_root=root / "server")
            pack = ItemPack.create("Frontier", 3502403)
            item = CustomItem.create(42, "Source")
            item.target_type_id, item.native_icon_id = 340000, 100
            item.name_message_id, item.description_message_id = 2000000, 2000001
            pack.items.append(item)
            intent = SimpleNamespace(icons={}, server=None, parity=[], dependencies={})
            compiler = SimpleNamespace(build_intent=lambda *_a, **_k: intent,
                                       validate=lambda *_: SimpleNamespace(issues=[]),
                                       compile_verified_client=lambda _: {"types": b"compiled"})
            with patch("elysian_item_forge.deployment.ItemForgeCompiler", return_value=compiler), \
                 patch("elysian_item_forge.deployment.target_key", return_value="frontier-test"), \
                 patch("elysian_item_forge.deployment.server_data_root", side_effect=AssertionError("Legacy server accessed")):
                bundle = prepare_item_bundle(pack, catalog, root / "bundle")
            self.assertEqual({artifact.target_scope for artifact in bundle.artifacts}, {"client"})
            self.assertEqual(bundle.market_plan, {"items": []})
            self.assertEqual(bundle.manifest.required_restarts, ["EVE Frontier client"])
            self.assertEqual(source.read_bytes(), payload)
            self.assertFalse((root / "server").exists())


if __name__ == "__main__":
    unittest.main()
