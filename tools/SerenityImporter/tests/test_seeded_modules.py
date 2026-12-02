"""Modules chosen in their own right, beside the ones that follow a hull.

Category 7 has no SOF model, so "everything Serenity-only and published" would
be 233 types gated on nothing but an icon. Two rules draw the line instead --
faction meta group, and the two precursor rig groups the target does not have
at all -- and they are rules rather than a curated ID list so that the audit
stays the one place scope is decided.

The interesting case is a module both rules reach. Mordu's Legion Rapid Torpedo
Launcher is faction AND fits an imported hull; it is one record with two
origins, it can be chosen on its own, and it still arrives with its hull when
it is not.
"""
from __future__ import annotations

import unittest

from serenity_importer.audit import (
    EXCLUDED_MODULE_TYPE_IDS,
    META_GROUP_ATTRIBUTE,
    SEED_MODULE_GROUPS,
    graphic_stages_art,
    seeded_module_type_ids,
)
from serenity_importer.models import ImportAudit, ModuleAudit

FACTION_TURRET = 60930
RIG = 84222
OVERHEAT_RIG = 84225
UNUSED_RIG = 84237
TECH_TWO_MODULE = 77501
DUAL_ORIGIN = 85048
HULL = 84925
TQ_MODULE = 519
DRONE = 84566
CHARGE = 60824
TECH_TWO_CHARGE = 60836

GROUPS = {
    55: {"categoryID": 7},     # Projectile Weapon
    4784: {"categoryID": 7},   # Rig Precursor Weapon
    4789: {"categoryID": 7},   # Rig Overheat Remover Precursor
    1673: {"categoryID": 7},   # Missile Launcher Rapid Torpedo
    85: {"categoryID": 8},     # Hybrid Charge
    86: {"categoryID": 8},     # Frequency Crystal
    900: {"categoryID": 6},    # Marauder
    100: {"categoryID": 18},   # Combat Drone
}


def _meta(value: int) -> dict[str, list[dict[str, float]]]:
    return {
        "dogmaAttributes": [
            {"attributeID": META_GROUP_ATTRIBUTE, "value": float(value)}
        ]
    }


def _module(type_id: int, origins: list[str], fits: list[int]) -> ModuleAudit:
    return ModuleAudit(
        source_type_id=type_id,
        name=f"Module {type_id}",
        group_id=55,
        group_name="Projectile Weapon",
        market_group_id=None,
        icon_id=None,
        graphic_id=None,
        fits_type_ids=fits,
        origins=origins,
    )


class SeededModuleRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source_types = {
            FACTION_TURRET: {"groupID": 55, "published": True},
            RIG: {"groupID": 4784, "published": True},
            OVERHEAT_RIG: {"groupID": 4789, "published": True},
            UNUSED_RIG: {"groupID": 4784, "published": True},
            TECH_TWO_MODULE: {"groupID": 55, "published": True},
            DUAL_ORIGIN: {"groupID": 1673, "published": True},
            TQ_MODULE: {"groupID": 55, "published": True},
            DRONE: {"groupID": 100, "published": True},
            CHARGE: {"groupID": 85, "published": True},
            TECH_TWO_CHARGE: {"groupID": 86, "published": True},
        }
        self.source_dogma = {
            FACTION_TURRET: _meta(4),
            TECH_TWO_MODULE: _meta(2),
            DUAL_ORIGIN: _meta(4),
            TQ_MODULE: _meta(4),
            DRONE: _meta(4),
        }
        self.target_types = {TQ_MODULE: {}}

    def _seeded(self) -> dict[int, str]:
        return seeded_module_type_ids(
            self.source_types,
            GROUPS,
            self.source_dogma,
            self.target_types,
        )

    def test_a_faction_module_is_seeded_and_says_so(self) -> None:
        self.assertEqual(self._seeded()[FACTION_TURRET], "faction")

    def test_both_precursor_rig_groups_are_seeded(self) -> None:
        seeded = self._seeded()
        self.assertEqual(seeded[RIG], "precursor-rig")
        self.assertEqual(seeded[OVERHEAT_RIG], "precursor-rig")
        self.assertEqual(SEED_MODULE_GROUPS, frozenset({4784, 4789}))

    def test_a_rig_needs_no_meta_group_to_qualify(self) -> None:
        # The precursor rigs carry no metaGroupID attribute at all. Their
        # groups are absent from the target outright, which is the whole
        # qualification -- nothing in a group the target lacks can be a
        # variant of something it has.
        self.assertNotIn(RIG, self.source_dogma)
        self.assertIn(RIG, self._seeded())

    def test_a_tech_two_module_is_not_seeded(self) -> None:
        self.assertNotIn(TECH_TWO_MODULE, self._seeded())

    def test_the_unused_rig_is_excluded_by_name(self) -> None:
        # Serenity publishes it, in a seeded group, with no market group and
        # borrowed dogma. The exclusion is written down rather than left to
        # the operator because it is not a judgement about usefulness.
        self.assertIn(UNUSED_RIG, EXCLUDED_MODULE_TYPE_IDS)
        self.assertNotIn(UNUSED_RIG, self._seeded())

    def test_a_type_the_target_already_has_is_not_seeded(self) -> None:
        self.assertNotIn(TQ_MODULE, self._seeded())

    def test_an_unpublished_module_is_not_seeded(self) -> None:
        self.source_types[FACTION_TURRET]["published"] = False
        self.assertNotIn(FACTION_TURRET, self._seeded())

    def test_a_faction_drone_is_not_a_module(self) -> None:
        # Category 18 is seeded as a modelled type, with art and a render
        # gate. Reaching it here as well would import it twice.
        self.assertNotIn(DRONE, self._seeded())

    def test_every_published_charge_is_seeded(self) -> None:
        # Category 8 is not narrowed. Every Serenity charge is ammunition with
        # no counterpart in the target, and between them they bring no new
        # group, no new market group and no new effect.
        seeded = self._seeded()
        self.assertEqual(seeded[CHARGE], "charge")
        self.assertEqual(seeded[TECH_TWO_CHARGE], "charge")

    def test_a_charge_needs_no_meta_group(self) -> None:
        self.assertNotIn(CHARGE, self.source_dogma)
        self.assertIn(CHARGE, self._seeded())

    def test_an_unpublished_charge_is_not_seeded(self) -> None:
        self.source_types[CHARGE]["published"] = False
        self.assertNotIn(CHARGE, self._seeded())


class ColourOnlyGraphicTests(unittest.TestCase):
    """A `graphicids` row is not always art.

    Every Serenity charge names one that is four floats of tracer colour and
    nothing else. Refusing those would refuse nineteen of the twenty-eight
    charges over a data row -- but the two firework charges name a real model
    file, and those still have to be refused, because this path stages no 3D
    art and has no render gate to catch the miss.
    """

    def test_a_colour_only_row_stages_nothing(self) -> None:
        self.assertFalse(
            graphic_stages_art(
                {"_key": 25169, "ammoColor": {"a": 1.0, "r": 0.2}}
            )
        )

    def test_a_row_naming_a_model_file_is_art(self) -> None:
        self.assertTrue(
            graphic_stages_art(
                {
                    "_key": 34661,
                    "graphicFile": (
                        "res:/dx9/model/turret/launcher/holiday/"
                        "holiday_impact_20years.red"
                    ),
                    "sofLayout": [],
                    "sofRaceName": "amarr",
                }
            )
        )

    def test_a_hull_row_is_art(self) -> None:
        self.assertTrue(graphic_stages_art({"sofHullName": "cf5_t1"}))

    def test_an_unrecognised_field_is_treated_as_art(self) -> None:
        # Read as "anything but a colour", so a field this tool has never seen
        # is refused rather than waved through.
        self.assertTrue(graphic_stages_art({"someFutureArtField": "x"}))

    def test_an_absent_row_stages_nothing(self) -> None:
        self.assertFalse(graphic_stages_art(None))
        self.assertFalse(graphic_stages_art({}))


class SelectableModuleTests(unittest.TestCase):
    """What a partial import may name, and what merely follows."""

    def setUp(self) -> None:
        self.audit = ImportAudit(
            format="elysian-serenity-import-audit",
            version=1,
            source=None,
            target=None,
            modelled=[],
            unpublished_ship_ids=[],
            shared_ship_changes=[],
            modules=[
                _module(RIG, ["precursor-rig"], []),
                _module(TECH_TWO_MODULE, ["hull-restricted"], [HULL]),
                _module(DUAL_ORIGIN, ["faction", "hull-restricted"], [HULL]),
            ],
        )

    def _by_id(self, audit: ImportAudit) -> set[int]:
        return {module.source_type_id for module in audit.modules}

    def test_a_seeded_module_is_selectable(self) -> None:
        self.assertTrue(self.audit.modules[0].selectable)

    def test_a_hull_restricted_module_is_not_selectable(self) -> None:
        self.assertFalse(self.audit.modules[1].selectable)

    def test_a_module_with_both_origins_is_selectable(self) -> None:
        self.assertTrue(self.audit.modules[2].selectable)

    def test_naming_a_seeded_module_keeps_only_it(self) -> None:
        self.assertEqual(self._by_id(self.audit.restrict_to([RIG])), {RIG})

    def test_a_hull_restricted_module_cannot_be_named(self) -> None:
        with self.assertRaises(ValueError):
            self.audit.restrict_to([TECH_TWO_MODULE])

    def test_a_dual_origin_module_survives_on_its_own_name(self) -> None:
        kept = self._by_id(self.audit.restrict_to([DUAL_ORIGIN]))
        self.assertEqual(kept, {DUAL_ORIGIN})

    def test_a_dual_origin_module_also_survives_through_its_hull(self) -> None:
        # Selecting the hull is enough. The module was never required to be
        # named for the hull's fitting restriction to stay honest.
        audit = self.audit.restrict_to([RIG])
        self.assertNotIn(DUAL_ORIGIN, self._by_id(audit))
        self.audit.modules[2].fits_type_ids = [RIG]
        self.assertIn(
            DUAL_ORIGIN, self._by_id(self.audit.restrict_to([RIG]))
        )

    def test_the_summary_counts_both_kinds_apart(self) -> None:
        summary = self.audit.to_dict()["summary"]
        self.assertEqual(summary["modules"], 3)
        self.assertEqual(summary["seededModules"], 2)
        self.assertEqual(summary["hullRestrictedModules"], 2)
        self.assertEqual(
            summary["modulesByOrigin"],
            {"faction": 1, "hull-restricted": 2, "precursor-rig": 1},
        )


if __name__ == "__main__":
    unittest.main()
