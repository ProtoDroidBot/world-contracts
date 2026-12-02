"""Item Forge's behaviour on a target the Serenity Importer already owns.

Serenity has always been able to layer over an active Item Forge bundle. The
reverse used to be a flat refusal, so any Serenity import locked Item Forge out
of the target completely, and Serenity's imported hulls were invisible to the
catalog besides. These cover both halves.

Item Forge now defers to the suite-wide policy, so what it accepts underneath is
no longer a Serenity import specifically — these check that this tool's wrapper
still hands its callers a ``DeploymentBlockedError`` and still strips the
provenance key. The policy's own rules are covered in the FSD suite.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from elysian_item_forge.catalog import (
    client_record_from_server,
    dogma_record_from_server,
    server_only_items,
)
from elysian_item_forge.deployment import (
    APPLICATION,
    SERENITY_APPLICATION,
    DeploymentBlockedError,
    resolve_parent_installation,
)

STATE_TARGET = Path("C:/suite/installations/abc/active-installation.json")
PROJECT = "item-forge-pack"


def _owner(**overrides):
    owner = {
        "application": SERENITY_APPLICATION,
        "state": "active",
        "bundleId": "serenity-1",
        "projectId": "serenity-import",
        "_statePath": str(STATE_TARGET),
    }
    owner.update(overrides)
    return owner


class ParentInstallationTests(unittest.TestCase):
    def test_unowned_target_has_no_parent(self) -> None:
        self.assertIsNone(
            resolve_parent_installation(None, STATE_TARGET, PROJECT)
        )

    def test_layers_over_active_serenity_import(self) -> None:
        parent = resolve_parent_installation(_owner(), STATE_TARGET, PROJECT)
        self.assertIsNotNone(parent)
        self.assertEqual(parent["application"], SERENITY_APPLICATION)
        self.assertEqual(parent["bundleId"], "serenity-1")
        # The provenance key is bookkeeping from active_owner, not bundle state.
        self.assertNotIn("_statePath", parent)

    def test_layers_over_a_different_item_forge_pack(self) -> None:
        # This was the flat refusal: one Item Forge pack could not sit on
        # another even though the unwind never had a problem with it.
        parent = resolve_parent_installation(
            _owner(application=APPLICATION, projectId="some-other-pack"),
            STATE_TARGET,
            PROJECT,
        )
        self.assertEqual(parent["application"], APPLICATION)

    def test_refuses_this_pack_layering_over_itself(self) -> None:
        with self.assertRaises(DeploymentBlockedError) as raised:
            resolve_parent_installation(
                _owner(application=APPLICATION, projectId=PROJECT),
                STATE_TARGET,
                PROJECT,
            )
        self.assertIn("cannot layer over", str(raised.exception))

    def test_refuses_serenity_mid_apply(self) -> None:
        with self.assertRaises(DeploymentBlockedError):
            resolve_parent_installation(
                _owner(state="applying"), STATE_TARGET, PROJECT
            )

    def test_refuses_owner_from_a_legacy_state_path(self) -> None:
        # active_owner also reads ElysianRegion's own runtime directory. Only
        # the shared record can be layered over, because only that one is the
        # file this bundle's baseline captures and restores.
        with self.assertRaises(DeploymentBlockedError):
            resolve_parent_installation(
                _owner(_statePath="C:/repo/tools/ElysianRegion/V2/x.json"),
                STATE_TARGET,
                PROJECT,
            )


SERENITY_HULL = {
    "typeID": 4_000_101,
    "name": "Colossus",
    "groupID": 30,
    "categoryID": 6,
    "groupName": "Titan",
    "mass": 2_430_000_000.0,
    "volume": 93_000_000.0,
    "capacity": 15_000.0,
    "portionSize": 1,
    "raceID": 1,
    "basePrice": 80_000_000_000.0,
    "marketGroupID": 1_376,
    "iconID": 8_888,
    "graphicID": 55_555,
    "radius": 17_500.0,
    "published": True,
}

SERENITY_DOGMA = {
    "4000101": {
        "typeID": 4_000_101,
        "typeName": "Colossus",
        "attributes": {"11": 18_443.75, "9": 232_632.0, "48": 718.6},
        "effects": [11, 2_663],
    }
}


class ServerOnlyCatalogTests(unittest.TestCase):
    def test_imported_hull_is_recovered_from_server_authority(self) -> None:
        items = server_only_items({587, 588}, {4_000_101: SERENITY_HULL}, SERENITY_DOGMA)
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item.type_id, 4_000_101)
        self.assertEqual(item.name, "Colossus")
        self.assertEqual(item.group_id, 30)
        self.assertEqual(item.category_id, 6)
        self.assertEqual(item.icon_id, 8_888)
        self.assertEqual(item.market_group_id, 1_376)
        self.assertTrue(item.server_only)

    def test_types_already_in_the_client_export_are_not_duplicated(self) -> None:
        items = server_only_items(
            {4_000_101}, {4_000_101: SERENITY_HULL}, SERENITY_DOGMA
        )
        self.assertEqual(items, [])

    def test_unpublished_server_types_stay_out_of_the_catalog(self) -> None:
        hidden = {**SERENITY_HULL, "published": False}
        self.assertEqual(
            server_only_items(set(), {4_000_101: hidden}, SERENITY_DOGMA), []
        )

    def test_reconstructed_client_record_drops_server_only_fields(self) -> None:
        record = client_record_from_server(4_000_101, SERENITY_HULL)
        # categoryID lives on the client's groups table, and identity comes
        # through message IDs the compiler assigns itself.
        self.assertNotIn("categoryID", record)
        self.assertNotIn("groupName", record)
        self.assertNotIn("name", record)
        self.assertEqual(record["typeID"], 4_000_101)
        self.assertEqual(record["groupID"], 30)
        self.assertEqual(record["graphicID"], 55_555)
        # The client table stores published as an integer, not a bool.
        self.assertEqual(record["published"], 1)

    def test_reconstructed_client_record_omits_absent_fields(self) -> None:
        record = client_record_from_server(
            7, {"typeID": 7, "groupID": 30, "mass": None, "published": True}
        )
        self.assertNotIn("mass", record)
        self.assertNotIn("radius", record)

    def test_dogma_is_carried_across_so_a_clone_keeps_its_fitting_profile(
        self,
    ) -> None:
        record = dogma_record_from_server(4_000_101, SERENITY_DOGMA)
        self.assertEqual(
            record["dogmaAttributes"],
            [
                {"attributeID": 9, "value": 232_632.0},
                {"attributeID": 11, "value": 18_443.75},
                {"attributeID": 48, "value": 718.6},
            ],
        )
        self.assertEqual(
            record["dogmaEffects"],
            [
                {"effectID": 11, "isDefault": False},
                {"effectID": 2_663, "isDefault": False},
            ],
        )

    def test_dogma_is_none_when_the_server_has_no_row(self) -> None:
        self.assertIsNone(dogma_record_from_server(999, SERENITY_DOGMA))


if __name__ == "__main__":
    unittest.main()
