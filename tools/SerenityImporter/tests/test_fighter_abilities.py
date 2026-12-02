"""The third document a fighter needs, and what it refuses.

`itemTypes` plus `typeDogma` is enough for every other type this import
carries. A fighter also needs `fighterAbilities.fighterTypesByID[typeID]`,
because `buildAbilitySlotMeta` returns null without it and the squadron
launches with no abilities at all -- no error, no warning, nothing in a log.
That silence is why the compile checks it rather than leaving it to the live
target.

The transform is read off build 3416949: the client cache stores a sparse
`abilitySlot0..2` mapping with whole numbers as floats and omits fields it has
no value for, and the document stores a slot-ordered array with every field
present, nulls where the cache was silent, and integers.
"""
from __future__ import annotations

import unittest

from serenity_importer.fighter_abilities import (
    FighterAbilityError,
    ability_blockers,
    ability_slots,
    fighter_ability_parity,
    imported_fighter_type_ids,
    install_fighter_slots,
)

SHRIKE = 77067
PHOENICURUS = 77068

# 77068 verbatim from `res:/staticdata/fighterabilitiesbytype.static`.
RAW = {
    "abilitySlot2": {
        "abilityID": 35,
        "charges": {"chargeCount": 18, "rearmTimeSeconds": 4.0},
    },
    "abilitySlot0": {"abilityID": 44},
    "abilitySlot1": {"abilityID": 4, "cooldownSeconds": 60.0},
}
SLOTS = [
    {"slotID": 0, "abilityID": 44, "cooldownSeconds": None, "charges": None},
    {"slotID": 1, "abilityID": 4, "cooldownSeconds": 60, "charges": None},
    {
        "slotID": 2,
        "abilityID": 35,
        "cooldownSeconds": None,
        "charges": {"chargeCount": 18, "rearmTimeSeconds": 4},
    },
]


class AbilitySlotTests(unittest.TestCase):
    def test_the_cache_row_becomes_the_document_array(self) -> None:
        self.assertEqual(ability_slots(RAW), SLOTS)

    def test_slots_come_out_in_slot_order(self) -> None:
        # The cache is a mapping and arrives in whatever order SQLite gives,
        # while the document is an array the server indexes by position.
        self.assertEqual(
            [slot["slotID"] for slot in ability_slots(RAW)], [0, 1, 2]
        )

    def test_whole_floats_become_integers(self) -> None:
        # The client stores a 60-second cooldown as 60.0. A rebuild writes 60,
        # so an imported row that wrote 60.0 would differ from a regenerated
        # one over nothing.
        slots = ability_slots(RAW)
        self.assertIsInstance(slots[1]["cooldownSeconds"], int)
        self.assertIsInstance(slots[2]["charges"]["rearmTimeSeconds"], int)

    def test_a_field_the_cache_omits_becomes_null(self) -> None:
        self.assertIsNone(ability_slots(RAW)[0]["cooldownSeconds"])
        self.assertIsNone(ability_slots(RAW)[0]["charges"])

    def test_a_fractional_value_is_left_alone(self) -> None:
        row = {"abilitySlot0": {"abilityID": 44, "cooldownSeconds": 2.5}}
        self.assertEqual(ability_slots(row)[0]["cooldownSeconds"], 2.5)

    def test_a_non_slot_field_is_ignored(self) -> None:
        self.assertEqual(
            ability_slots({**RAW, "somethingElse": {"abilityID": 1}}), SLOTS
        )

    def test_an_empty_row_has_no_slots(self) -> None:
        self.assertEqual(ability_slots({}), [])


class AbilityBlockerTests(unittest.TestCase):
    """Ability definitions are not imported, so they have to already fit."""

    def setUp(self) -> None:
        self.source = {
            "4": {"effectFamily": "fighterAbilityMissiles"},
            "35": {"effectFamily": "fighterAbilityLaunchBomb"},
            "44": {"effectFamily": "fighterAbilityAttackTurret"},
        }
        self.slots = {PHOENICURUS: SLOTS}

    def test_abilities_the_target_already_defines_pass(self) -> None:
        self.assertEqual(
            ability_blockers(self.slots, self.source, dict(self.source)), []
        )

    def test_an_ability_the_target_lacks_is_refused(self) -> None:
        target = {key: value for key, value in self.source.items()
                  if key != "35"}
        blockers = ability_blockers(self.slots, self.source, target)
        self.assertEqual(len(blockers), 1)
        self.assertIn("35", blockers[0])
        self.assertIn(str(PHOENICURUS), blockers[0])

    def test_an_ability_the_builds_disagree_about_is_refused(self) -> None:
        # Same species as the graphic collision: the fighter names the ID and
        # the target's own record decides what it does, so a disagreement
        # mis-fires silently.
        target = dict(
            self.source, **{"44": {"effectFamily": "fighterAbilityEvasion"}}
        )
        blockers = ability_blockers(self.slots, self.source, target)
        self.assertEqual(len(blockers), 1)
        self.assertIn("effectFamily", blockers[0])


class InstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self.document = {
            "counts": {"abilityCount": 36, "fighterTypeCount": 1},
            "types": [{"typeID": 90000, "abilitySlots": []}],
            "fighterTypesByID": {
                "90000": {"typeID": 90000, "abilitySlots": []}
            },
        }

    def test_the_fighter_lands_in_both_shapes(self) -> None:
        install_fighter_slots(self.document, {PHOENICURUS: SLOTS})
        record = self.document["fighterTypesByID"][str(PHOENICURUS)]
        self.assertEqual(record, {"typeID": PHOENICURUS,
                                  "abilitySlots": SLOTS})
        self.assertIn(record, self.document["types"])

    def test_the_array_stays_the_map_in_type_id_order(self) -> None:
        # A rebuild writes both, sorted numerically and identical. Leaving the
        # array behind, or ordering it differently, would make the imported
        # document differ from a regenerated one for no reason.
        install_fighter_slots(self.document, {PHOENICURUS: SLOTS})
        self.assertEqual(
            self.document["types"],
            list(self.document["fighterTypesByID"].values()),
        )
        self.assertEqual(
            [row["typeID"] for row in self.document["types"]],
            [PHOENICURUS, 90000],
        )

    def test_the_count_follows_the_document(self) -> None:
        install_fighter_slots(self.document, {PHOENICURUS: SLOTS})
        self.assertEqual(self.document["counts"]["fighterTypeCount"], 2)
        self.assertEqual(self.document["counts"]["abilityCount"], 36)

    def test_a_fighter_the_target_already_has_differently_collides(
        self,
    ) -> None:
        self.document["fighterTypesByID"][str(PHOENICURUS)] = {
            "typeID": PHOENICURUS,
            "abilitySlots": [],
        }
        with self.assertRaises(FighterAbilityError):
            install_fighter_slots(self.document, {PHOENICURUS: SLOTS})


class ParityTests(unittest.TestCase):
    def test_an_installed_fighter_passes(self) -> None:
        document = {"counts": {}, "types": [], "fighterTypesByID": {}}
        install_fighter_slots(document, {PHOENICURUS: SLOTS})
        report = fighter_ability_parity(document, {PHOENICURUS: SLOTS})
        self.assertTrue(report["passed"])
        self.assertEqual(report["fighterTypeIDs"], [PHOENICURUS])
        self.assertEqual(report["fighters"][0]["abilityIDs"], [44, 4, 35])

    def test_a_dropped_record_fails(self) -> None:
        report = fighter_ability_parity(
            {"types": [], "fighterTypesByID": {}}, {PHOENICURUS: SLOTS}
        )
        self.assertFalse(report["passed"])
        self.assertFalse(report["fighters"][0]["checks"]["record"])

    def test_a_bundle_with_no_fighters_passes_vacuously(self) -> None:
        # Every existing ships-only bundle takes this path, and must not start
        # writing or owning the document.
        report = fighter_ability_parity({}, {})
        self.assertTrue(report["passed"])
        self.assertEqual(report["fighters"], [])


class FighterTypeIDTests(unittest.TestCase):
    """One answer to "which of these are fighters", for two compilers.

    The server document and the client cache are halves of one fighter, and
    a compiler that derived the list its own way could disagree with the
    other. That is what the acceptance gate catches; this is what makes it
    not happen.
    """

    TYPES = {
        PHOENICURUS: {"groupID": 1652},
        SHRIKE: {"groupID": 1652},
        77500: {"groupID": 4594},
        84222: {"groupID": "4784"},
    }
    GROUPS = {
        1652: {"categoryID": 87},
        4594: {"categoryID": 6},
        4784: {"categoryID": 7},
    }

    def test_only_category_eighty_seven_comes_back(self) -> None:
        self.assertEqual(
            imported_fighter_type_ids(
                [77500, PHOENICURUS, 84222, SHRIKE], self.TYPES, self.GROUPS
            ),
            [SHRIKE, PHOENICURUS],
        )

    def test_a_type_the_source_tables_do_not_carry_is_not_a_fighter(
        self,
    ) -> None:
        self.assertEqual(
            imported_fighter_type_ids([999999], self.TYPES, self.GROUPS), []
        )

    def test_a_group_id_stored_as_text_still_resolves(self) -> None:
        # The JSONL export is not consistent about this, and reading a
        # fighter's group as a string would silently drop it from both halves.
        types = {PHOENICURUS: {"groupID": "1652"}}
        self.assertEqual(
            imported_fighter_type_ids([PHOENICURUS], types, self.GROUPS),
            [PHOENICURUS],
        )

    def test_a_ships_only_selection_answers_with_nothing(self) -> None:
        self.assertEqual(
            imported_fighter_type_ids([77500], self.TYPES, self.GROUPS), []
        )


if __name__ == "__main__":
    unittest.main()
