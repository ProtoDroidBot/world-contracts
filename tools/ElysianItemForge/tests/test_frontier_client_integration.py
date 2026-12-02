"""Opt-in, read-only native proofs against Frontier build 3502403.

Set ELYSIAN_FRONTIER_TEST_CLIENT to the client/cache/channel directory. All
compiled resources go to a temporary bundle; the installed client is unchanged.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from elysian_item_forge.catalog import ClientCatalog
from elysian_item_forge.deployment import prepare_item_bundle
from elysian_item_forge.models import CustomItem, ItemPack


@unittest.skipUnless(os.environ.get("ELYSIAN_FRONTIER_TEST_CLIENT"), "Set ELYSIAN_FRONTIER_TEST_CLIENT for native integration proofs")
class FrontierClientIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = ClientCatalog.load(Path(os.environ["ELYSIAN_FRONTIER_TEST_CLIENT"]), Path("server"))
        if not cls.catalog.profile.is_frontier or cls.catalog.profile.build != 3502403:
            raise unittest.SkipTest("Requires Frontier build 3502403")

    def bundle(self, source_type, *, custom_icon=False):
        catalog = self.catalog
        source = catalog.by_type_id[source_type]
        pack = ItemPack.create("Frontier native compatibility proof", catalog.profile.build)
        item = CustomItem.create(source_type, source.name)
        if source_type == 83441:
            item.dogma_overrides = {30: 9.5}
        pack.items.append(item)
        original_index = catalog.profile.resource_index_path.read_bytes()
        with tempfile.TemporaryDirectory(prefix="elysian-frontier-proof-") as temporary:
            root = Path(temporary)
            if custom_icon:
                icon = root / "icon.png"
                Image.new("RGBA", (64, 64), "#4cadff").save(icon)
                item.icon_master = str(icon)
            bundle = prepare_item_bundle(pack, catalog, root / "bundle", scan_dependencies=True)
            self.assertTrue(bundle.artifacts)
            self.assertEqual({artifact.target_scope for artifact in bundle.artifacts}, {"client"})
            self.assertEqual(bundle.market_plan, {"items": []})
            parity = json.loads((bundle.root / "parity-report.json").read_text("utf-8"))
            self.assertTrue(all(row["nativeValuesMatch"] and row["preservedRows"] > 0 for row in parity))
            names = {row["table"] for row in parity}
            self.assertTrue({"types", "typedogma"}.issubset(names))
            if source_type == 83441:
                self.assertIn("typelist", names)
            if custom_icon:
                self.assertIn("iconids", names)
            elif source.icon_id is None:
                self.assertTrue(item.inherit_no_icon)
                self.assertIsNone(item.effective_icon_id)
                self.assertNotIn("iconids", names)
        self.assertEqual(catalog.profile.resource_index_path.read_bytes(), original_index)

    def test_module_clone_with_dogma_and_typelist_membership(self):
        self.bundle(83441)

    def test_ship_clone_preserves_native_rendered_icon(self):
        self.bundle(91107)

    def test_custom_icon_uses_the_frontier_icon_schema(self):
        self.bundle(83441, custom_icon=True)


if __name__ == "__main__":
    unittest.main()
