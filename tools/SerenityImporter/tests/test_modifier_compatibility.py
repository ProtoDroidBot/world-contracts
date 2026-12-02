"""Whose dead modifier is it.

EveJS's dogma engine matches a modifier's `func` and `domain` against fixed
sets and silently skips the rest, so a modifier outside them is a bonus that
does not happen. The compile refuses those -- and while the import was ships
only, everything it touched it also wrote, so "an unsupported modifier is in
the compile" and "this import wrote an unsupported modifier" were the same
statement.

Category 65 separates them. Serenity's Astrahus, Fortizar, Azbel and Keepstar
variants ride effects the target already has, byte for byte: 6568, 6759, 7008,
7030, 7039, 7040. Their modifiers use the `structureID` domain, which EveJS
ignores -- and so do the target's own Astrahus and Fortizar, from the same
records. Build 3396210 carries 177 `structureID` modifiers, 47 `targetID` and
10 `EffectStopper` across 115 effects that 1,543 of its own types use.

Refusing there would refuse Serenity content for a property of the target's
data that no import can fix and that the target's own content already has. So
the refusal is scoped to the definitions this import writes, and the rest is
reported instead.
"""
from __future__ import annotations

import unittest

from serenity_importer.server import modifier_report

STRUCTURE_FUEL_BONUS = 6568
SERENITY_SPRINGBOARD = 90001


def _effect(
    effect_id: int,
    function: str,
    domain: str,
    *,
    modified_attribute_id: int = 1,
) -> dict:
    return {
        "effectID": effect_id,
        "modifierInfo": [
            {
                "func": function,
                "domain": domain,
                "modifiedAttributeID": modified_attribute_id,
                "modifyingAttributeID": 2,
            }
        ],
    }


class ModifierReportTests(unittest.TestCase):
    def test_a_supported_modifier_passes(self) -> None:
        report = modifier_report(
            [_effect(1816, "ItemModifier", "shipID")], written_effect_ids=[1816]
        )
        self.assertTrue(report["runtimeCompatible"])
        self.assertEqual(report["modifierCount"], 1)

    def test_an_unsupported_modifier_this_import_writes_refuses(self) -> None:
        report = modifier_report(
            [_effect(SERENITY_SPRINGBOARD, "ItemModifier", "structureID")],
            written_effect_ids=[SERENITY_SPRINGBOARD],
        )
        self.assertFalse(report["runtimeCompatible"])
        self.assertEqual(len(report["unsupportedWritten"]), 1)

    def test_the_patched_active_drone_char_modifier_passes(self) -> None:
        report = modifier_report(
            [
                _effect(
                    8150,
                    "ItemModifier",
                    "charID",
                    modified_attribute_id=352,
                )
            ],
            written_effect_ids=[8150],
        )
        self.assertTrue(report["runtimeCompatible"])

    def test_existing_drone_range_char_modifier_still_passes(self) -> None:
        report = modifier_report(
            [
                _effect(
                    11685,
                    "ItemModifier",
                    "charID",
                    modified_attribute_id=458,
                )
            ],
            written_effect_ids=[11685],
        )
        self.assertTrue(report["runtimeCompatible"])

    def test_character_skill_modifier_still_passes(self) -> None:
        report = modifier_report(
            [
                _effect(
                    90003,
                    "OwnerRequiredSkillModifier",
                    "charID",
                )
            ],
            written_effect_ids=[90003],
        )
        self.assertTrue(report["runtimeCompatible"])

    def test_an_unrelated_char_modifier_does_not_pass_by_domain(self) -> None:
        report = modifier_report(
            [
                _effect(
                    90002,
                    "ItemModifier",
                    "charID",
                    modified_attribute_id=999,
                )
            ],
            written_effect_ids=[90002],
        )
        self.assertFalse(report["runtimeCompatible"])
        self.assertEqual(len(report["unsupportedWritten"]), 1)

    def test_an_unsupported_modifier_the_target_already_owns_does_not(
        self,
    ) -> None:
        # The Astrahus case. The record is the target's, the target's own
        # structures ride it, and this import neither inserts nor overlays it.
        report = modifier_report(
            [_effect(STRUCTURE_FUEL_BONUS, "LocationGroupModifier",
                     "structureID")],
            written_effect_ids=[],
        )
        self.assertTrue(report["runtimeCompatible"])
        self.assertEqual(report["unsupportedWritten"], [])
        self.assertEqual(len(report["unsupportedPreexisting"]), 1)

    def test_a_pre_existing_dead_modifier_is_still_reported(self) -> None:
        # Not refused is not the same as not said. The bonus really is dead.
        report = modifier_report(
            [_effect(STRUCTURE_FUEL_BONUS, "EffectStopper", "target")],
            written_effect_ids=[],
        )
        self.assertEqual(len(report["unsupported"]), 1)
        self.assertFalse(report["unsupported"][0]["written"])

    def test_writing_and_not_writing_are_told_apart_in_one_report(
        self,
    ) -> None:
        report = modifier_report(
            [
                _effect(STRUCTURE_FUEL_BONUS, "ItemModifier", "structureID"),
                _effect(SERENITY_SPRINGBOARD, "ItemModifier", "targetID"),
            ],
            written_effect_ids=[SERENITY_SPRINGBOARD],
        )
        self.assertFalse(report["runtimeCompatible"])
        self.assertEqual(
            [entry["effectID"] for entry in report["unsupportedWritten"]],
            [SERENITY_SPRINGBOARD],
        )
        self.assertEqual(
            [entry["effectID"] for entry in report["unsupportedPreexisting"]],
            [STRUCTURE_FUEL_BONUS],
        )

    def test_an_overlaid_effect_counts_as_written(self) -> None:
        # An overlay replaces the target's record with Serenity's, so the
        # result is this import's to answer for.
        report = modifier_report(
            [_effect(STRUCTURE_FUEL_BONUS, "ItemModifier", "structureID")],
            written_effect_ids=[STRUCTURE_FUEL_BONUS],
        )
        self.assertFalse(report["runtimeCompatible"])

    def test_the_function_and_domain_pairs_are_counted(self) -> None:
        report = modifier_report(
            [
                _effect(1, "ItemModifier", "shipID"),
                _effect(2, "ItemModifier", "shipID"),
                _effect(3, "LocationGroupModifier", "structureID"),
            ]
        )
        self.assertIn(
            {"function": "ItemModifier", "domain": "shipID", "count": 2},
            report["pairs"],
        )


if __name__ == "__main__":
    unittest.main()
