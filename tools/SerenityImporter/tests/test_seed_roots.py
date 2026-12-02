"""What the plan seeds from, and the ship/modelled split underneath it.

The import used to seed from `categoryID == 6` alone, and one set of type IDs
served two jobs that happened to coincide: which types get client art staged
through the SOF path, and which types get a row in the three ship-only server
documents. Drones, fighters, structures and MTUs carry `graphicids` rows
structurally identical to a ship's -- SOF hull, faction, race, material set and
an icon folder -- so they belong in the first set. EveJS reads `shipTypes`,
`shipDogmaAttributes` and `movementAttributes` for category 6 only and falls
back to `typeDogma` for everything else, so they must stay out of the second.
"""
from __future__ import annotations

import unittest

from serenity_importer.audit import SEED_CATEGORIES, seed_roots

SHIP = 77500
DRONE = 84565
FIGHTER = 91801
STRUCTURE = 35832
MTU = 33475
MODULE = 77501
CHARGE = 24473
SKIN = 46000
TQ_SHIP = 638

GROUPS = {
    900: {"categoryID": 6},    # Marauder
    100: {"categoryID": 18},   # Combat Drone
    101: {"categoryID": 87},   # Light Fighter
    102: {"categoryID": 65},   # Citadel
    103: {"categoryID": 22},   # Mobile Tractor Unit
    515: {"categoryID": 7},    # Siege Module
    83: {"categoryID": 8},     # Hybrid Charge
    104: {"categoryID": 91},   # SKIN
}


class SeedRootTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source_types = {
            SHIP: {"groupID": 900, "published": True},
            DRONE: {"groupID": 100, "published": True},
            FIGHTER: {"groupID": 101, "published": True},
            STRUCTURE: {"groupID": 102, "published": True},
            MTU: {"groupID": 103, "published": True},
            MODULE: {"groupID": 515, "published": True},
            CHARGE: {"groupID": 83, "published": True},
            SKIN: {"groupID": 104, "published": True},
            TQ_SHIP: {"groupID": 900, "published": True},
        }
        self.target_types = {TQ_SHIP: {}}

    def _roots(self, categories=None):
        return seed_roots(
            self.source_types,
            GROUPS,
            self.target_types,
            categories if categories is not None else SEED_CATEGORIES,
        )

    def test_every_modelled_category_is_seeded(self) -> None:
        self.assertEqual(
            self._roots(),
            {SHIP: 6, DRONE: 18, MTU: 22, STRUCTURE: 65, FIGHTER: 87},
        )

    def test_a_type_the_target_already_has_is_not_seeded(self) -> None:
        # The audit seeds from what the target LACKS, which is why it returns
        # nothing against an already-imported tree.
        self.assertNotIn(TQ_SHIP, self._roots())

    def test_an_unpublished_type_is_not_seeded(self) -> None:
        self.source_types[DRONE]["published"] = False
        self.assertNotIn(DRONE, self._roots())

    def test_a_module_is_not_a_modelled_seed_root(self) -> None:
        # Category 7 has no SOF model, so it is not seeded here. Its own two
        # rules live in `hull_restricted_type_ids` and
        # `seeded_module_type_ids`; see `test_seeded_modules.py`.
        self.assertNotIn(MODULE, self._roots())

    def test_charges_and_skins_are_not_seeded_yet(self) -> None:
        # Charges wait on the icon staging path. SKINs are inert as item rows
        # because nothing indexes them: EveJS reads its catalogue from a
        # generated `shipCosmeticsCatalog` root, and the three tables behind
        # it are not client FSD. Activation itself works -- see the note on
        # `SEED_CATEGORIES`.
        self.assertNotIn(CHARGE, self._roots())
        self.assertNotIn(SKIN, self._roots())

    def test_the_category_set_is_a_parameter_not_a_constant(self) -> None:
        self.assertEqual(self._roots({6: "ship"}), {SHIP: 6})

    def test_every_seed_category_is_named(self) -> None:
        # Each entry is a scope decision, so none of them is a bare number.
        for category_id, name in SEED_CATEGORIES.items():
            self.assertIsInstance(category_id, int)
            self.assertTrue(name)


if __name__ == "__main__":
    unittest.main()
