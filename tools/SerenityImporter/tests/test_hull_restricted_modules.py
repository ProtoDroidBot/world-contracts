from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from serenity_importer.audit import hull_restricted_type_ids
from serenity_importer.data import build_data_migration_plan


def _write_table(root: Path, name: str, rows: dict[int, dict]) -> None:
    with (root / f"{name}.jsonl").open("w", encoding="utf-8") as stream:
        for key, value in rows.items():
            stream.write(
                json.dumps({"_key": key, **value}, ensure_ascii=False) + "\n"
            )


# Serenity's Sacribis and its Bastion in miniature. Nothing in the hull's own
# record names the module; the only link is the module's canFitShipType1.
CAN_FIT_SHIP_TYPE_1 = 1302
CAN_FIT_SHIP_GROUP_01 = 1298

HULL = 77500            # Serenity-only marauder, imported
HULL_GROUP = 900
SIBLING_HULL = 76009    # Serenity-only carrier, imported
CARRIER_GROUP = 547
TQ_HULL = 28710         # exists on the target

BASTION = 77501         # locked to HULL by type
FIGHTER_SUPPORT = 77079  # locked to CARRIER_GROUP, which TQ carriers share
TQ_LOCKED = 77502       # Serenity-only, but only fits a Tranquility hull
UNRESTRICTED = 77503    # Serenity-only, fits anything
UNPUBLISHED = 77504     # locked to HULL but unpublished
SHARED_MODULE = 2048    # locked to HULL but the target already has it

CITADEL = 75849         # Serenity-only category-65 structure, imported
CITADEL_GROUP = 1657    # a group the target has too
SERVICE_MODULE = 77505  # Serenity-only, locked to CITADEL by type


class HullRestrictedSelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source_types = {
            HULL: {"groupID": HULL_GROUP, "published": True},
            SIBLING_HULL: {"groupID": CARRIER_GROUP, "published": True},
            BASTION: {"groupID": 515, "published": True},
            FIGHTER_SUPPORT: {"groupID": 407, "published": True},
            TQ_LOCKED: {"groupID": 515, "published": True},
            UNRESTRICTED: {"groupID": 60, "published": True},
            UNPUBLISHED: {"groupID": 515, "published": False},
            SHARED_MODULE: {"groupID": 515, "published": True},
            CITADEL: {"groupID": CITADEL_GROUP, "published": True},
            SERVICE_MODULE: {"groupID": 1321, "published": True},
        }
        self.source_groups = {
            HULL_GROUP: {"categoryID": 6},
            CARRIER_GROUP: {"categoryID": 6},
            CITADEL_GROUP: {"categoryID": 65},
            515: {"categoryID": 7},
            407: {"categoryID": 7},
            60: {"categoryID": 7},
            1321: {"categoryID": 7},
        }
        self.source_dogma = {
            BASTION: {
                "dogmaAttributes": [
                    {"attributeID": CAN_FIT_SHIP_TYPE_1, "value": float(HULL)}
                ]
            },
            FIGHTER_SUPPORT: {
                "dogmaAttributes": [
                    {
                        "attributeID": CAN_FIT_SHIP_GROUP_01,
                        "value": float(CARRIER_GROUP),
                    }
                ]
            },
            TQ_LOCKED: {
                "dogmaAttributes": [
                    {"attributeID": CAN_FIT_SHIP_TYPE_1, "value": float(TQ_HULL)}
                ]
            },
            UNRESTRICTED: {"dogmaAttributes": []},
            UNPUBLISHED: {
                "dogmaAttributes": [
                    {"attributeID": CAN_FIT_SHIP_TYPE_1, "value": float(HULL)}
                ]
            },
            SHARED_MODULE: {
                "dogmaAttributes": [
                    {"attributeID": CAN_FIT_SHIP_TYPE_1, "value": float(HULL)}
                ]
            },
            SERVICE_MODULE: {
                "dogmaAttributes": [
                    {
                        "attributeID": CAN_FIT_SHIP_TYPE_1,
                        "value": float(CITADEL),
                    }
                ]
            },
            CITADEL: {"dogmaAttributes": []},
        }
        self.target_types = {TQ_HULL: {}, SHARED_MODULE: {}}

    def _select(self) -> dict[int, tuple[str, list[int]]]:
        return hull_restricted_type_ids(
            self.source_types,
            self.source_groups,
            self.source_dogma,
            self.target_types,
            {HULL, SIBLING_HULL, CITADEL},
            {HULL_GROUP, CARRIER_GROUP, CITADEL_GROUP},
        )

    def test_a_module_locked_to_an_imported_hull_is_selected(self) -> None:
        self.assertEqual(self._select()[BASTION], ("type", [HULL]))

    def test_a_group_restriction_is_selected_and_labelled(self) -> None:
        # The weaker rule: this fits Tranquility carriers too, so the caller
        # can tell the two apart and warn.
        self.assertEqual(
            self._select()[FIGHTER_SUPPORT], ("group", [SIBLING_HULL])
        )

    def test_a_module_locked_to_a_tranquility_hull_is_ignored(self) -> None:
        # This is the line between a companion import and a category-7 port.
        self.assertNotIn(TQ_LOCKED, self._select())

    def test_an_unrestricted_module_is_ignored(self) -> None:
        self.assertNotIn(UNRESTRICTED, self._select())

    def test_unpublished_and_shared_types_are_ignored(self) -> None:
        selected = self._select()
        self.assertNotIn(UNPUBLISHED, selected)
        self.assertNotIn(SHARED_MODULE, selected)

    def test_a_module_locked_to_an_imported_structure_is_selected(self) -> None:
        # A `canFitShipType` slot on an Upwell service module names a citadel,
        # and EveJS reads it with the same function it reads a turret's with.
        # Category 65 is a hull for this rule, or the structures import with
        # nothing that fits them.
        self.assertEqual(self._select()[SERVICE_MODULE], ("type", [CITADEL]))

    def test_hulls_are_never_selected_as_their_own_companions(self) -> None:
        selected = self._select()
        self.assertNotIn(HULL, selected)
        self.assertNotIn(SIBLING_HULL, selected)
        self.assertNotIn(CITADEL, selected)

    def test_no_hulls_means_no_modules(self) -> None:
        self.assertEqual(
            hull_restricted_type_ids(
                self.source_types,
                self.source_groups,
                self.source_dogma,
                self.target_types,
                set(),
                set(),
            ),
            {},
        )


class ModulePlanSeedingTests(unittest.TestCase):
    """A selected module is a closure ROOT, not a dependent."""

    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        root = Path(self._temporary.name)
        self.source_root = root / "source"
        self.target_root = root / "target"
        self.source_root.mkdir()
        self.target_root.mkdir()

        SIEGE_SKILL = 3424
        BASTION_EFFECT = 11692
        BASTION_ATTRIBUTE = 5411

        _write_table(
            self.source_root,
            "types",
            {
                HULL: {"groupID": HULL_GROUP, "published": True},
                BASTION: {"groupID": 515, "published": True},
                SIEGE_SKILL: {"groupID": 257, "published": True},
            },
        )
        _write_table(
            self.source_root,
            "groups",
            {
                HULL_GROUP: {"categoryID": 6},
                515: {"categoryID": 7},
                257: {"categoryID": 16},
            },
        )
        _write_table(
            self.source_root,
            "typedogma",
            {
                HULL: {"dogmaAttributes": [], "dogmaEffects": []},
                BASTION: {
                    "dogmaAttributes": [
                        {"attributeID": BASTION_ATTRIBUTE, "value": 1.0}
                    ],
                    "dogmaEffects": [{"effectID": BASTION_EFFECT}],
                },
            },
        )
        _write_table(
            self.source_root,
            "dogmaeffects",
            {BASTION_EFFECT: {"modifierInfo": []}},
        )
        _write_table(
            self.source_root, "dogmaattributes", {BASTION_ATTRIBUTE: {}}
        )
        _write_table(
            self.source_root,
            "requiredskillsfortypes",
            {BASTION: {str(SIEGE_SKILL): 1}},
        )

        _write_table(self.target_root, "types", {})
        _write_table(self.target_root, "groups", {})
        _write_table(self.target_root, "typedogma", {})
        _write_table(self.target_root, "dogmaeffects", {})
        _write_table(self.target_root, "dogmaattributes", {})

        self.skill = SIEGE_SKILL
        self.effect = BASTION_EFFECT
        self.attribute = BASTION_ATTRIBUTE
        self.audit = SimpleNamespace(
            source=SimpleNamespace(
                export_root=str(self.source_root), build=3416949
            ),
            target=SimpleNamespace(
                export_root=str(self.target_root), build=3396210
            ),
            modelled=[
                SimpleNamespace(source_type_id=HULL, category_id=6)
            ],
            ships=[SimpleNamespace(source_type_id=HULL, category_id=6)],
            skins=[],
            skins_in_scope=[],
            compatible_modules=[SimpleNamespace(source_type_id=BASTION)],
        )
        self.target_profile = SimpleNamespace(
            tables={
                name.casefold(): SimpleNamespace(name=name)
                for name in (
                    "types",
                    "typedogma",
                    "dogmaattributes",
                    "dogmaeffects",
                    "groups",
                    "requiredskillsfortypes",
                )
            }
        )

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def _plan(self):
        return build_data_migration_plan(self.audit, self.target_profile)

    def test_the_module_is_a_root_not_a_dependent(self) -> None:
        plan = self._plan()
        self.assertEqual(plan.module_type_ids, [BASTION])
        self.assertNotIn(BASTION, plan.dependent_type_ids)
        self.assertNotIn(BASTION, plan.ship_type_ids)
        self.assertIn(BASTION, plan.all_type_ids)

    def test_the_module_drags_its_own_closure_in(self) -> None:
        plan = self._plan()
        self.assertIn(BASTION, {int(v) for v in plan.records["types"]})
        self.assertIn(
            self.effect, {int(v) for v in plan.records["dogmaeffects"]}
        )
        self.assertIn(
            self.attribute,
            {int(v) for v in plan.records["dogmaattributes"]},
        )
        # Its required skill arrives as a dependent of the module, exactly as a
        # hull's would.
        self.assertIn(self.skill, plan.dependent_type_ids)

    def test_modules_are_granted_and_seeded_but_hulls_stay_hulls(self) -> None:
        plan = self._plan()
        self.assertEqual(plan.granted_type_ids, [HULL, BASTION])
        self.assertEqual(plan.ship_type_ids, [HULL])


if __name__ == "__main__":
    unittest.main()
