from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from serenity_importer.data import build_data_migration_plan


def _read_table(root: Path, name: str) -> dict[int, dict]:
    rows: dict[int, dict] = {}
    with (root / f"{name}.jsonl").open("r", encoding="utf-8") as stream:
        for line in stream:
            value = json.loads(line)
            rows[value.pop("_key")] = value
    return rows


def _write_table(root: Path, name: str, rows: dict[int, dict]) -> None:
    path = root / f"{name}.jsonl"
    with path.open("w", encoding="utf-8") as stream:
        for key, value in rows.items():
            stream.write(
                json.dumps({"_key": key, **value}, ensure_ascii=False) + "\n"
            )


# A Serenity Colossus in miniature. The hull carries an effect that WRITES a
# Serenity-only attribute onto whatever is fitted to it; a separate effect on
# the turret READS that attribute to discount its own powergrid. Nothing in the
# hull's record names the turret, so only the attribute link joins them.
SPRINGBOARD_WRITE = 1000
SPRINGBOARD_READ = 1001
SHARED_WRITE = 1002
SHARED_READ = 1003
SPRINGBOARD_ATTRIBUTE = 5550
POWER = 30
CAN_FIT_SHIP_GROUP01 = 1298
CAN_FIT_SHIP_GROUP04 = 1301
CAN_FIT_SHIP_TYPE1 = 1302
# Serenity widened the slot range with attribute IDs Tranquility never defined.
# 5405 is `canFitShipType20`, a name the target has no attribute for at all, so
# the import carries the definition and the value stays where Serenity put it.
CAN_FIT_SHIP_TYPE20 = 5405
# 5293 is Serenity's SECOND `canFitShipType12`, beside Tranquility's own 5948.
# One name cannot mean two IDs, so this one is never imported and a value
# parked in it is re-homed.
SERENITY_CAN_FIT_SHIP_TYPE12 = 5293
TQ_CAN_FIT_SHIP_TYPE12 = 5948

HULL = 900
TURRET = 800            # exists on the target
UNRELATED = 810         # exists on the target, reads a shared attribute
LARGE_MICRO_JUMP_DRIVE = 820  # shared record names the Serenity-only hull group
PRESIDENTIAL = 830      # shared record, names no imported hull on either build
SOURCE_ONLY_TURRET = 850  # Serenity-only, carries the overlay effect
OTHER_HULL = 910        # a second Serenity-only hull no module names


class DogmaOverlayClosureTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        root = Path(self._temporary.name)
        self.source_root = root / "source"
        self.target_root = root / "target"
        self.source_root.mkdir()
        self.target_root.mkdir()

        _write_table(
            self.source_root,
            "types",
            {
                HULL: {"groupID": 60, "published": True},
                TURRET: {"groupID": 55, "published": True},
                UNRELATED: {"groupID": 55, "published": True},
                LARGE_MICRO_JUMP_DRIVE: {"groupID": 55, "published": True},
                SOURCE_ONLY_TURRET: {"groupID": 55, "published": True},
            },
        )
        _write_table(
            self.source_root,
            "groups",
            {60: {"categoryID": 6}, 55: {"categoryID": 7}},
        )
        _write_table(
            self.source_root,
            "typedogma",
            {
                HULL: {
                    "dogmaAttributes": [
                        {"attributeID": SPRINGBOARD_ATTRIBUTE, "value": -99.0}
                    ],
                    "dogmaEffects": [
                        {"effectID": SPRINGBOARD_WRITE},
                        {"effectID": SHARED_WRITE},
                    ],
                },
                TURRET: {
                    "dogmaAttributes": [
                        {"attributeID": POWER, "value": 137500.0},
                        {"attributeID": SPRINGBOARD_ATTRIBUTE, "value": 0.0},
                    ],
                    "dogmaEffects": [{"effectID": SPRINGBOARD_READ}],
                },
                UNRELATED: {
                    "dogmaAttributes": [{"attributeID": POWER, "value": 100.0}],
                    "dogmaEffects": [{"effectID": SHARED_READ}],
                },
                LARGE_MICRO_JUMP_DRIVE: {
                    "dogmaAttributes": [
                        {"attributeID": CAN_FIT_SHIP_GROUP04, "value": 60.0}
                    ],
                    "dogmaEffects": [],
                },
                SOURCE_ONLY_TURRET: {
                    "dogmaAttributes": [{"attributeID": POWER, "value": 90000.0}],
                    "dogmaEffects": [{"effectID": SPRINGBOARD_READ}],
                },
            },
        )
        _write_table(
            self.source_root,
            "dogmaeffects",
            {
                SPRINGBOARD_WRITE: {
                    "modifierInfo": [
                        {
                            "func": "LocationRequiredSkillModifier",
                            "domain": "shipID",
                            "modifiedAttributeID": SPRINGBOARD_ATTRIBUTE,
                            "modifyingAttributeID": SPRINGBOARD_ATTRIBUTE,
                            "operation": -1,
                        }
                    ]
                },
                SPRINGBOARD_READ: {
                    "modifierInfo": [
                        {
                            "func": "ItemModifier",
                            "domain": "itemID",
                            "modifiedAttributeID": POWER,
                            "modifyingAttributeID": SPRINGBOARD_ATTRIBUTE,
                            "operation": 6,
                        }
                    ]
                },
                SHARED_WRITE: {
                    "modifierInfo": [
                        {
                            "func": "LocationGroupModifier",
                            "domain": "shipID",
                            "modifiedAttributeID": POWER,
                            "modifyingAttributeID": POWER,
                            "operation": 6,
                        }
                    ]
                },
                SHARED_READ: {
                    "modifierInfo": [
                        {
                            "func": "ItemModifier",
                            "domain": "itemID",
                            "modifiedAttributeID": POWER,
                            "modifyingAttributeID": POWER,
                            "operation": 6,
                        }
                    ]
                },
            },
        )
        _write_table(
            self.source_root,
            "dogmaattributes",
            {
                SPRINGBOARD_ATTRIBUTE: {"name": "ColossusRoleBonus1Springboard"},
                POWER: {"name": "power"},
                CAN_FIT_SHIP_GROUP01: {"name": "canFitShipGroup01"},
                CAN_FIT_SHIP_GROUP04: {"name": "canFitShipGroup04"},
                CAN_FIT_SHIP_TYPE1: {"name": "canFitShipType1"},
                CAN_FIT_SHIP_TYPE20: {"name": "canFitShipType20"},
            },
        )

        # The target has the turrets and the shared attribute, but neither the
        # Serenity-only attribute nor any of the four effects.
        _write_table(
            self.target_root,
            "types",
            {
                TURRET: {"groupID": 55, "published": True},
                UNRELATED: {"groupID": 55, "published": True},
                LARGE_MICRO_JUMP_DRIVE: {"groupID": 55, "published": True},
            },
        )
        _write_table(
            self.target_root,
            "dogmaattributes",
            {
                POWER: {"name": "power"},
                CAN_FIT_SHIP_GROUP01: {"name": "canFitShipGroup01"},
                CAN_FIT_SHIP_GROUP04: {"name": "canFitShipGroup04"},
                CAN_FIT_SHIP_TYPE1: {"name": "canFitShipType1"},
                TQ_CAN_FIT_SHIP_TYPE12: {"name": "canFitShipType12"},
            },
        )
        _write_table(self.target_root, "dogmaeffects", {})
        _write_table(self.target_root, "groups", {55: {"categoryID": 7}})
        # The target's own dogma. The turret does NOT declare the springboard
        # reader; the unrelated module DOES declare the shared one, which is
        # what makes it an effect-definition overlay rather than a type one.
        _write_table(
            self.target_root,
            "typedogma",
            {
                TURRET: {
                    "dogmaAttributes": [
                        {"attributeID": POWER, "value": 137500.0}
                    ],
                    "dogmaEffects": [],
                },
                UNRELATED: {
                    "dogmaAttributes": [{"attributeID": POWER, "value": 100.0}],
                    "dogmaEffects": [{"effectID": SHARED_READ}],
                },
                LARGE_MICRO_JUMP_DRIVE: {
                    "dogmaAttributes": [
                        {"attributeID": CAN_FIT_SHIP_GROUP04, "value": 60.0}
                    ],
                    "dogmaEffects": [],
                },
            },
        )

        self.audit = SimpleNamespace(
            source=SimpleNamespace(
                export_root=str(self.source_root),
                build=3416949,
            ),
            target=SimpleNamespace(
                export_root=str(self.target_root),
                build=3396210,
            ),
            modelled=[
                SimpleNamespace(source_type_id=HULL, category_id=6)
            ],
            ships=[SimpleNamespace(source_type_id=HULL, category_id=6)],
            skins=[],
            skins_in_scope=[],
            compatible_modules=[],
        )
        self.target_profile = SimpleNamespace(
            tables={
                name.casefold(): SimpleNamespace(name=name)
                for name in ("types", "typedogma", "dogmaattributes", "dogmaeffects", "groups")
            }
        )

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def _plan(self):
        return build_data_migration_plan(self.audit, self.target_profile)

    def test_springboard_reaches_the_turret_the_hull_never_names(self) -> None:
        plan = self._plan()
        self.assertEqual(plan.dogma_overlays, [TURRET])

    def test_a_shared_attribute_does_not_drag_in_its_readers(self) -> None:
        # The target already has `power` and everything that reads it. Following
        # that link too is what turns a 27-type closure into a 4,138-type one.
        plan = self._plan()
        self.assertNotIn(UNRELATED, plan.dogma_overlays)

    def test_serenity_only_carriers_are_reported_not_imported(self) -> None:
        plan = self._plan()
        self.assertEqual(plan.overlay_blocked_type_ids, [SOURCE_ONLY_TURRET])
        self.assertNotIn(SOURCE_ONLY_TURRET, plan.all_type_ids)

    def test_both_springboard_effects_are_defined_on_the_target(self) -> None:
        plan = self._plan()
        effects = {int(value) for value in plan.records.get("dogmaeffects", [])}
        self.assertIn(SPRINGBOARD_WRITE, effects)
        self.assertIn(SPRINGBOARD_READ, effects)

    def test_only_the_missing_attribute_is_imported(self) -> None:
        plan = self._plan()
        attributes = {
            int(value) for value in plan.records.get("dogmaattributes", [])
        }
        self.assertIn(SPRINGBOARD_ATTRIBUTE, attributes)
        self.assertNotIn(POWER, attributes)

    def test_an_overlay_never_becomes_an_imported_identity(self) -> None:
        # The turret keeps the target's own itemTypes, market and graphics rows.
        # Only its dogma record is replaced.
        plan = self._plan()
        self.assertNotIn(TURRET, plan.all_type_ids)

    def test_shared_module_gets_server_fitting_repair(self) -> None:
        plan = self._plan()

        self.assertEqual(plan.server_dogma_overlays, [LARGE_MICRO_JUMP_DRIVE])
        self.assertNotIn(LARGE_MICRO_JUMP_DRIVE, plan.dogma_overlays)
        self.assertEqual(
            plan.to_dict()["serverDogmaOverlayTypeIDs"],
            [LARGE_MICRO_JUMP_DRIVE],
        )

    def test_a_restriction_the_target_lacks_is_overlaid_on_both_halves(self) -> None:
        # The target's row is short only in the fitting slot. Serenity's whole
        # row can replace it, so the client's fitting window agrees with EveJS
        # instead of refusing a fit the server would allow.
        target_dogma = _read_table(self.target_root, "typedogma")
        target_dogma[LARGE_MICRO_JUMP_DRIVE]["dogmaAttributes"] = []
        _write_table(self.target_root, "typedogma", target_dogma)

        plan = self._plan()

        self.assertIn(LARGE_MICRO_JUMP_DRIVE, plan.dogma_overlays)
        self.assertNotIn(LARGE_MICRO_JUMP_DRIVE, plan.server_dogma_overlays)
        self.assertEqual(plan.dogma_attribute_overlays, {})

    def test_a_row_that_diverges_further_gets_the_restriction_alone(self) -> None:
        # Transplanting this row would carry Serenity's powergrid across under
        # a change about what fits where, so only the restriction crosses --
        # as one attribute grown onto the target's own row, on both halves.
        target_dogma = _read_table(self.target_root, "typedogma")
        target_dogma[LARGE_MICRO_JUMP_DRIVE]["dogmaAttributes"] = [
            {"attributeID": POWER, "value": 42.0}
        ]
        _write_table(self.target_root, "typedogma", target_dogma)

        plan = self._plan()

        self.assertNotIn(LARGE_MICRO_JUMP_DRIVE, plan.dogma_overlays)
        self.assertEqual(
            plan.dogma_attribute_overlays,
            {LARGE_MICRO_JUMP_DRIVE: {CAN_FIT_SHIP_GROUP04: 60}},
        )
        self.assertEqual(
            plan.to_dict()["dogmaAttributeOverlays"],
            {LARGE_MICRO_JUMP_DRIVE: {CAN_FIT_SHIP_GROUP04: 60}},
        )
        self.assertEqual(plan.authored_fit_restrictions, [])

    def test_a_restriction_only_the_target_has_is_never_evicted(self) -> None:
        # Tranquility wrote group 5120 onto every command burst after
        # Serenity's build. Serenity's whole row lacks it, so transplanting
        # that row would take the restriction away from four Tranquility
        # hulls; the row grows by the hull's slot instead and keeps its own.
        target_dogma = _read_table(self.target_root, "typedogma")
        target_dogma[LARGE_MICRO_JUMP_DRIVE]["dogmaAttributes"] = [
            {"attributeID": CAN_FIT_SHIP_GROUP01, "value": 5120.0}
        ]
        _write_table(self.target_root, "typedogma", target_dogma)

        plan = self._plan()

        self.assertNotIn(LARGE_MICRO_JUMP_DRIVE, plan.dogma_overlays)
        self.assertEqual(
            plan.dogma_attribute_overlays,
            {LARGE_MICRO_JUMP_DRIVE: {CAN_FIT_SHIP_GROUP04: 60}},
        )

    def test_a_slot_serenity_widened_the_range_with_is_carried(self) -> None:
        # Serenity's `canFitShipType20` is attribute 5405, which Tranquility
        # does not define. The import brings the definition across, so the
        # value stays where Serenity put it and the slot becomes one the
        # target can name -- which is what the extended range is for.
        source_dogma = _read_table(self.source_root, "typedogma")
        source_dogma[LARGE_MICRO_JUMP_DRIVE]["dogmaAttributes"] = [
            {"attributeID": CAN_FIT_SHIP_TYPE20, "value": float(HULL)}
        ]
        _write_table(self.source_root, "typedogma", source_dogma)

        plan = self._plan()

        self.assertNotIn(LARGE_MICRO_JUMP_DRIVE, plan.dogma_overlays)
        self.assertEqual(
            plan.dogma_attribute_overlays,
            {LARGE_MICRO_JUMP_DRIVE: {CAN_FIT_SHIP_TYPE20: HULL}},
        )
        self.assertEqual(plan.unreachable_fit_restrictions, [])
        # The definition rides along, or EveJS resolves the name to nothing
        # and the restriction is written where nobody reads it.
        self.assertIn(
            CAN_FIT_SHIP_TYPE20, plan.records.get("dogmaattributes", [])
        )

    def test_a_structure_drives_the_repair_the_way_a_ship_does(self) -> None:
        # An Upwell service module names the citadel it fits by TYPE, and the
        # target's copy of that module names Tranquility's citadels and not
        # Serenity's. Category 65 is a hull for this rule; it is not one for
        # `ImportAudit.ships`, which every ship table is keyed on, so the two
        # lists differ and this is the one that matters here.
        self.audit.modelled = [
            SimpleNamespace(source_type_id=HULL, category_id=65)
        ]
        self.audit.ships = []
        source_groups = _read_table(self.source_root, "groups")
        source_groups[60] = {"categoryID": 65}
        _write_table(self.source_root, "groups", source_groups)
        source_dogma = _read_table(self.source_root, "typedogma")
        source_dogma[LARGE_MICRO_JUMP_DRIVE]["dogmaAttributes"] = [
            {"attributeID": CAN_FIT_SHIP_TYPE20, "value": float(HULL)}
        ]
        _write_table(self.source_root, "typedogma", source_dogma)

        plan = self._plan()

        self.assertEqual(
            plan.dogma_attribute_overlays,
            {LARGE_MICRO_JUMP_DRIVE: {CAN_FIT_SHIP_TYPE20: HULL}},
        )

    def test_a_slot_neither_build_can_name_is_rehomed(self) -> None:
        # Serenity's 5293 is named `canFitShipType12`, which Tranquility
        # already defines as 5948, so 5293 is not a slot the target gains --
        # admitting it would give one name two IDs. The value moves to a slot
        # the target reads instead, and no definition is imported.
        source_attributes = _read_table(self.source_root, "dogmaattributes")
        source_attributes[SERENITY_CAN_FIT_SHIP_TYPE12] = {
            "name": "canFitShipType12"
        }
        _write_table(self.source_root, "dogmaattributes", source_attributes)
        source_dogma = _read_table(self.source_root, "typedogma")
        source_dogma[LARGE_MICRO_JUMP_DRIVE]["dogmaAttributes"] = [
            {
                "attributeID": SERENITY_CAN_FIT_SHIP_TYPE12,
                "value": float(HULL),
            }
        ]
        _write_table(self.source_root, "typedogma", source_dogma)

        plan = self._plan()

        self.assertEqual(
            plan.dogma_attribute_overlays,
            {LARGE_MICRO_JUMP_DRIVE: {CAN_FIT_SHIP_TYPE1: HULL}},
        )
        self.assertNotIn(
            SERENITY_CAN_FIT_SHIP_TYPE12,
            plan.records.get("dogmaattributes", []),
        )

    def test_a_rehomed_restriction_never_evicts_the_target_s_own(self) -> None:
        source_dogma = _read_table(self.source_root, "typedogma")
        source_dogma[LARGE_MICRO_JUMP_DRIVE]["dogmaAttributes"] = [
            {"attributeID": POWER, "value": 1.0},
            {"attributeID": CAN_FIT_SHIP_GROUP04, "value": 60.0},
        ]
        _write_table(self.source_root, "typedogma", source_dogma)
        target_dogma = _read_table(self.target_root, "typedogma")
        target_dogma[LARGE_MICRO_JUMP_DRIVE]["dogmaAttributes"] = [
            {"attributeID": CAN_FIT_SHIP_GROUP04, "value": 77.0}
        ]
        _write_table(self.target_root, "typedogma", target_dogma)

        plan = self._plan()

        # 1301 is spoken for by the target's own restriction, so the hull's
        # group takes the next slot the target defines rather than group 77's.
        self.assertEqual(
            plan.dogma_attribute_overlays,
            {LARGE_MICRO_JUMP_DRIVE: {CAN_FIT_SHIP_GROUP01: 60}},
        )

    def test_a_restriction_the_target_already_reads_needs_no_slot(self) -> None:
        source_dogma = _read_table(self.source_root, "typedogma")
        source_dogma[LARGE_MICRO_JUMP_DRIVE]["dogmaAttributes"] = [
            {"attributeID": POWER, "value": 1.0},
            {"attributeID": CAN_FIT_SHIP_GROUP04, "value": 60.0},
        ]
        _write_table(self.source_root, "typedogma", source_dogma)
        target_dogma = _read_table(self.target_root, "typedogma")
        target_dogma[LARGE_MICRO_JUMP_DRIVE]["dogmaAttributes"] = [
            {"attributeID": CAN_FIT_SHIP_GROUP01, "value": 60.0}
        ]
        _write_table(self.target_root, "typedogma", target_dogma)

        plan = self._plan()

        self.assertEqual(plan.dogma_attribute_overlays, {})
        self.assertEqual(plan.unreachable_fit_restrictions, [])

    # -- Authored restrictions --------------------------------------------
    #
    # The Presidential command bursts in miniature: a shared module whose
    # Serenity row names no imported hull, paired with a sibling whose row
    # does. The value is still read off Serenity's data, but off the peer's
    # row, and the plan says so.

    def _add_presidential_pair(self) -> None:
        for root in (self.source_root, self.target_root):
            types = _read_table(root, "types")
            types[PRESIDENTIAL] = {"groupID": 55, "published": True}
            _write_table(root, "types", types)
            dogma = _read_table(root, "typedogma")
            dogma[PRESIDENTIAL] = {
                "dogmaAttributes": [{"attributeID": POWER, "value": 7.0}],
                "dogmaEffects": [],
            }
            _write_table(root, "typedogma", dogma)
        # The peer: the Tech II burst, which Serenity did give the hull.
        source_dogma = _read_table(self.source_root, "typedogma")
        source_dogma[LARGE_MICRO_JUMP_DRIVE]["dogmaAttributes"] = [
            {"attributeID": CAN_FIT_SHIP_TYPE1, "value": float(HULL)},
            {"attributeID": CAN_FIT_SHIP_GROUP04, "value": 60.0},
        ]
        _write_table(self.source_root, "typedogma", source_dogma)

    def test_nothing_is_authored_unless_asked_for(self) -> None:
        self._add_presidential_pair()

        plan = build_data_migration_plan(
            self.audit, self.target_profile, authored_fit_peers={}
        )

        self.assertNotIn(PRESIDENTIAL, plan.dogma_attribute_overlays)
        self.assertEqual(plan.authored_fit_restrictions, [])

    def test_a_named_peer_lends_its_hulls(self) -> None:
        self._add_presidential_pair()

        plan = build_data_migration_plan(
            self.audit,
            self.target_profile,
            authored_fit_peers={PRESIDENTIAL: LARGE_MICRO_JUMP_DRIVE},
        )

        # Both records agree, so EveJS's projection gets the full-row repair
        # it would get anyway; the peer's slot then grows onto that row and
        # onto the client's, which no whole-row transplant could carry.
        self.assertIn(PRESIDENTIAL, plan.server_dogma_overlays)
        self.assertNotIn(PRESIDENTIAL, plan.dogma_overlays)
        self.assertEqual(
            plan.dogma_attribute_overlays[PRESIDENTIAL],
            {CAN_FIT_SHIP_TYPE1: HULL, CAN_FIT_SHIP_GROUP04: 60},
        )
        self.assertEqual(
            plan.authored_fit_restrictions,
            [
                {
                    "typeID": PRESIDENTIAL,
                    "peerTypeID": LARGE_MICRO_JUMP_DRIVE,
                    "attributeID": CAN_FIT_SHIP_GROUP04,
                    "value": 60,
                },
                {
                    "typeID": PRESIDENTIAL,
                    "peerTypeID": LARGE_MICRO_JUMP_DRIVE,
                    "attributeID": CAN_FIT_SHIP_TYPE1,
                    "value": HULL,
                },
            ],
        )
        self.assertEqual(
            plan.to_dict()["authoredFitRestrictions"],
            plan.authored_fit_restrictions,
        )

    def test_an_authored_hull_follows_the_selection(self) -> None:
        # Nothing is authored for a hull the import does not install. The
        # peer names HULL; import only a different hull and nothing lends.
        self._add_presidential_pair()
        source_types = _read_table(self.source_root, "types")
        source_types[OTHER_HULL] = {"groupID": 61, "published": True}
        _write_table(self.source_root, "types", source_types)
        source_groups = _read_table(self.source_root, "groups")
        source_groups[61] = {"categoryID": 6}
        _write_table(self.source_root, "groups", source_groups)
        source_dogma = _read_table(self.source_root, "typedogma")
        source_dogma[OTHER_HULL] = {"dogmaAttributes": [], "dogmaEffects": []}
        _write_table(self.source_root, "typedogma", source_dogma)
        self.audit.modelled = [
            SimpleNamespace(source_type_id=OTHER_HULL, category_id=6)
        ]
        self.audit.ships = [
            SimpleNamespace(source_type_id=OTHER_HULL, category_id=6)
        ]

        plan = build_data_migration_plan(
            self.audit,
            self.target_profile,
            authored_fit_peers={PRESIDENTIAL: LARGE_MICRO_JUMP_DRIVE},
        )

        self.assertNotIn(PRESIDENTIAL, plan.dogma_attribute_overlays)
        self.assertEqual(plan.authored_fit_restrictions, [])

    def test_the_peer_s_own_repair_is_unchanged_by_lending(self) -> None:
        self._add_presidential_pair()

        with_peer = build_data_migration_plan(
            self.audit,
            self.target_profile,
            authored_fit_peers={PRESIDENTIAL: LARGE_MICRO_JUMP_DRIVE},
        )
        without = build_data_migration_plan(
            self.audit, self.target_profile, authored_fit_peers={}
        )

        for plan in (with_peer, without):
            self.assertIn(LARGE_MICRO_JUMP_DRIVE, plan.dogma_overlays)
        self.assertEqual(
            {k: v for k, v in with_peer.dogma_attribute_overlays.items() if k != PRESIDENTIAL},
            without.dogma_attribute_overlays,
        )

    def test_a_shared_effect_that_gained_a_modifier_is_overlaid(self) -> None:
        # Serenity's 6848/6849 in miniature: both builds have SHARED_READ, but
        # only Serenity's copy reads the Serenity-only attribute. The insert
        # path skips it because the ID is not missing, so without an effect
        # overlay the imported attribute would have nothing reading it.
        _write_table(
            self.target_root,
            "dogmaeffects",
            {
                SHARED_READ: {
                    "modifierInfo": [
                        {
                            "func": "ItemModifier",
                            "domain": "itemID",
                            "modifiedAttributeID": POWER,
                            "modifyingAttributeID": POWER,
                            "operation": 6,
                        }
                    ]
                }
            },
        )
        _write_table(
            self.source_root,
            "dogmaeffects",
            {
                **{
                    key: value
                    for key, value in _read_table(
                        self.source_root, "dogmaeffects"
                    ).items()
                },
                SHARED_READ: {
                    "modifierInfo": [
                        {
                            "func": "ItemModifier",
                            "domain": "itemID",
                            "modifiedAttributeID": POWER,
                            "modifyingAttributeID": POWER,
                            "operation": 6,
                        },
                        {
                            "func": "ItemModifier",
                            "domain": "itemID",
                            "modifiedAttributeID": POWER,
                            "modifyingAttributeID": SPRINGBOARD_ATTRIBUTE,
                            "operation": 6,
                        },
                    ]
                },
            },
        )
        plan = self._plan()
        self.assertIn(SHARED_READ, plan.effect_overlays)
        # UNRELATED carries SHARED_READ on both builds, so the effect
        # definition is what changes -- not the type's dogma record.
        self.assertNotIn(UNRELATED, plan.dogma_overlays)


if __name__ == "__main__":
    unittest.main()
