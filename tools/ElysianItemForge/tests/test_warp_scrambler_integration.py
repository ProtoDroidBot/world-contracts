from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from elysian_fsd.discovery import discover_build_profile

from elysian_item_forge.catalog import ClientCatalog
from elysian_item_forge.compiler import ItemForgeCompiler
from elysian_item_forge.icons import forge_icon
from elysian_item_forge.market_adapter import default_market_database
from elysian_item_forge.models import CustomItem, ItemPack
from elysian_item_forge.paths import default_client_root, default_server_root


class WarpScramblerAcceptanceIntent(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        profile = discover_build_profile(default_client_root())
        if profile.build != 3444265 or profile.is_frontier:
            raise unittest.SkipTest("Requires the legacy EVE Online build 3444265 fixture")
        cls.catalog = ClientCatalog.load(
            default_client_root(), default_server_root()
        )

    def test_clone_preserves_effects_and_matches_server(self) -> None:
        pack = ItemPack.create(
            "Warp Scrambler acceptance", self.catalog.profile.build
        )
        item = CustomItem.create(447, "Warp Scrambler I")
        item.name = "Elysian Warp Scrambler"
        item.dogma_overrides = {54: 9000.0, 105: 3.0}
        item.required_skills = {9955: 5}
        pack.items.append(item)
        compiler = ItemForgeCompiler(self.catalog)
        with tempfile.TemporaryDirectory() as temporary:
            master = Path(temporary) / "scrambler.png"
            master.write_bytes(
                forge_icon(
                    self.catalog.icon_payload(447),
                    tint="#36d8ff",
                    tint_strength=0.45,
                    frame_color="#9ff7ff",
                )
            )
            item.icon_master = str(master)
            intent = compiler.build_intent(pack, scan_dependencies=True)
        server = intent.server.type_dogma["typesByTypeID"][str(item.target_type_id)]
        self.assertEqual(server["effects"], [13, 16, 3174, 5934])
        self.assertEqual(server["attributes"]["54"], 9000.0)
        self.assertEqual(server["attributes"]["105"], 3.0)
        self.assertEqual(server["attributes"]["182"], 9955.0)
        self.assertEqual(server["attributes"]["183"], 0.0)
        self.assertEqual(server["attributes"]["277"], 5.0)
        self.assertEqual(server["attributes"]["278"], 0.0)
        self.assertEqual(
            {
                int(skill_id): int(level)
                for skill_id, level in intent.documents[
                    "requiredskillsfortypes"
                ].records[item.target_type_id].items()
            },
            {9955: 5},
        )
        changes = {name: len(doc.change_set.changes) for name, doc in intent.documents.items()}
        self.assertEqual(changes["types"], 1)
        self.assertEqual(changes["typedogma"], 1)
        self.assertEqual(changes["iconids"], 1)
        self.assertEqual(changes["requiredskillsfortypes"], 1)
        self.assertEqual(changes["typematerials"], 1)
        self.assertGreater(changes["dynamicitemattributes"], 0)
        self.assertEqual(changes["manufacturableitems"], 1)
        report = compiler.validate(pack, intent)
        blocking_codes = {
            issue.code for issue in report.issues if issue.blocking
        }
        expected_environment_gates = set()
        if self.catalog.profile.compatibility.value != "supported":
            # A currently installed bundle intentionally differs from the
            # clean, fingerprinted baseline.
            expected_environment_gates.add("build")
        if compiler.fsd_compiler.release_gate_issues():
            expected_environment_gates.add("fsd-release-gate")
        if not default_market_database(self.catalog.server_root).is_file():
            expected_environment_gates.add("market-database")
        self.assertEqual(blocking_codes, expected_environment_gates)
        self.assertEqual(report.packageable, not blocking_codes)


if __name__ == "__main__":
    unittest.main()
