"""The Serenity liveries for hulls the target already flies.

150 skins on build 3416949, and not one of them dresses a Serenity hull. They
are the first thing this import can carry that no hull drags in, so they need a
switch of their own -- and the switch has to survive `restrict_to`, which drops
a skin narrowed to no hull and would drop every one of these.

Two promises are being tested, and they are the whole feature:

- **Off is byte-identical.** With the switch clear, `skins_in_scope` cannot see
  a target-hull ground at all, so every compiler builds the pack it built
  before this existed.
- **On survives narrowing.** A target hull is not a Serenity type ID and can
  never be in a selection, so a skin standing only on that ground has to be
  kept by a rule rather than by a hull surviving.
"""

import unittest

from serenity_importer.models import (
    ImportAudit,
    ModelledTypeAudit,
    SkinAudit,
    SourceProfile,
    TargetProfile,
)
from serenity_importer.selection import TypeSelection
from serenity_importer.skins import audit_skins


HULL_A = 80983    # Dziewanna -- imported
HULL_B = 91901    # Physeter -- imported
ORCA = 28606      # the target has flown one all along
KEEPSTAR = 35834  # a structure, so its livery installs and cannot be worn


def _profile(cls):
    return cls(
        repository_root="",
        client_root="",
        export_root="",
        public_export_root="",
        version="",
        build=0,
        region="",
        index_sha256="",
        **({"resfiles_root": ""} if cls is SourceProfile else {}),
    )


class TargetHullGroundTests(unittest.TestCase):
    """Which skins `audit_skins` admits, and on which ground."""

    def setUp(self) -> None:
        self.source = {
            "skins": {
                10: {
                    "internalName": "Dziewanna Midnight",
                    "skinMaterialID": 3052,
                    "types": [HULL_A],
                },
                20: {
                    "internalName": "Orca Christmas",
                    "skinMaterialID": 3052,
                    "types": [ORCA],
                },
                21: {
                    "internalName": "Keepstar Dragon",
                    "skinMaterialID": 3052,
                    "types": [KEEPSTAR],
                    "isStructureSkin": True,
                },
                22: {
                    "internalName": "Orca And Physeter",
                    "skinMaterialID": 3052,
                    "types": [ORCA, HULL_B],
                },
                23: {
                    "internalName": "Orca Quafe",
                    "skinMaterialID": 3052,
                    "types": [ORCA],
                },
            },
            "skinMaterials": {3052: {"materialSetID": 900}},
            "skinLicenses": {
                50: {"skinID": 20, "licenseTypeID": 4020, "duration": -1},
            },
        }
        # The target already carries skin 23 -- one of the 667 Serenity-
        # exclusive rows the Tranquility SDE ships anyway.
        self.target = {
            "skins": {23: dict(self.source["skins"][23])},
            "skinMaterials": {},
            "skinLicenses": {},
        }

    def _run(self, **kwargs):
        options = {
            "source_tables": self.source,
            "target_tables": self.target,
            "hull_type_ids": {HULL_A, HULL_B},
            "target_material_set_ids": set(),
            "source_material_sets": {900: {"sofFactionName": "mordubase"}},
            "sof_faction_resolves": lambda name: True,
            "target_hull_type_ids": {ORCA, KEEPSTAR},
        }
        options.update(kwargs)
        return audit_skins(**options)

    def _by_id(self, **kwargs):
        return {skin.skin_id: skin for skin in self._run(**kwargs)}

    def test_a_livery_for_a_hull_the_target_has_is_admitted(self) -> None:
        skin = self._by_id()[20]
        self.assertEqual(skin.origins, ["target-hull"])
        self.assertEqual(skin.target_hull_type_ids, [ORCA])
        # It stands on no imported hull at all, which is exactly why
        # `restrict_to` had to learn about it.
        self.assertEqual(skin.ship_type_ids, [])

    def test_a_skin_the_target_already_has_is_not_admitted(self) -> None:
        """The gap is the skins the target lacks, not the skins it shares.

        Without this the 667 Serenity-exclusive rows the Tranquility SDE
        already ships would all come back through the target-hull door.
        """

        self.assertNotIn(23, self._by_id())

    def test_a_skin_can_stand_on_both_grounds_as_one_record(self) -> None:
        # One record, because one skin ID means one catalogue entry, one cache
        # row and one browse index. Two records would overwrite each other.
        skin = self._by_id()[22]
        self.assertEqual(skin.origins, ["imported-hull", "target-hull"])
        self.assertEqual(skin.ship_type_ids, [HULL_B])
        self.assertEqual(skin.target_hull_type_ids, [ORCA])

    def test_an_imported_hulls_livery_keeps_its_own_ground(self) -> None:
        self.assertEqual(self._by_id()[10].origins, ["imported-hull"])
        self.assertEqual(self._by_id()[10].target_hull_type_ids, [])

    def test_a_structure_livery_is_recorded_as_one(self) -> None:
        # Installed like any other and not known to be wearable, so it is
        # counted apart rather than described as working content.
        self.assertTrue(self._by_id()[21].is_structure_skin)
        self.assertFalse(self._by_id()[20].is_structure_skin)

    def test_no_target_hulls_means_the_feature_is_simply_absent(self) -> None:
        found = self._run(target_hull_type_ids=set())
        self.assertEqual([skin.skin_id for skin in found], [10, 22])
        self.assertEqual(found[1].target_hull_type_ids, [])


def _hull(type_id: int) -> ModelledTypeAudit:
    return ModelledTypeAudit(
        source_type_id=type_id,
        category_id=6,
        name=f"Hull {type_id}",
        group_id=900,
        group_name="Battleship",
        market_group_id=None,
        graphic_id=type_id,
        sof_hull_name="",
        sof_faction_name="",
        sof_race_name="",
        sof_material_set_id=None,
        published=True,
    )


def _audit(**kwargs) -> ImportAudit:
    values = {
        "format": "serenity-import-audit",
        "version": 1,
        "source": _profile(SourceProfile),
        "target": _profile(TargetProfile),
        "modelled": [_hull(HULL_A), _hull(HULL_B)],
        "unpublished_ship_ids": [],
        "shared_ship_changes": [],
        "skins": [
            SkinAudit(
                skin_id=10,
                internal_name="Dziewanna Midnight",
                skin_material_id=1,
                material_set_id=900,
                ship_type_ids=[HULL_A],
                origins=["imported-hull"],
            ),
            SkinAudit(
                skin_id=20,
                internal_name="Orca Christmas",
                skin_material_id=2,
                material_set_id=901,
                target_hull_type_ids=[ORCA],
                target_hull_names={ORCA: "Orca"},
                origins=["target-hull"],
            ),
            SkinAudit(
                skin_id=21,
                internal_name="Keepstar Dragon",
                skin_material_id=3,
                material_set_id=902,
                target_hull_type_ids=[KEEPSTAR],
                is_structure_skin=True,
                origins=["target-hull"],
            ),
            SkinAudit(
                skin_id=22,
                internal_name="Orca And Physeter",
                skin_material_id=4,
                material_set_id=903,
                ship_type_ids=[HULL_B],
                target_hull_type_ids=[ORCA],
                origins=["imported-hull", "target-hull"],
            ),
        ],
    }
    values.update(kwargs)
    return ImportAudit(**values)


class ScopeTests(unittest.TestCase):
    """`skins_in_scope` is the one place the switch is read."""

    def test_the_switch_is_off_by_default(self) -> None:
        self.assertFalse(_audit().target_hull_liveries)

    def test_off_hides_the_target_hull_ground_entirely(self) -> None:
        scoped = _audit().skins_in_scope
        self.assertEqual([skin.skin_id for skin in scoped], [10, 22])
        # The dual-origin skin is in scope, but only for its imported hull.
        self.assertEqual(scoped[1].ship_type_ids, [HULL_B])

    def test_on_carries_them_and_merges_the_hull_lists(self) -> None:
        scoped = _audit(target_hull_liveries=True).skins_in_scope
        self.assertEqual([skin.skin_id for skin in scoped], [10, 20, 21, 22])
        by_id = {skin.skin_id: skin for skin in scoped}
        self.assertEqual(by_id[20].ship_type_ids, [ORCA])
        # One list per skin ID, because that is what the catalogue, the client
        # cache row and the browse index each write once.
        self.assertEqual(sorted(by_id[22].ship_type_ids), sorted([ORCA, HULL_B]))

    def test_scoping_does_not_mutate_the_measured_audit(self) -> None:
        audit = _audit(target_hull_liveries=True)
        audit.skins_in_scope
        self.assertEqual(audit.skins[1].ship_type_ids, [])

    def test_compatible_skins_reads_the_same_scope(self) -> None:
        audit = _audit()
        self.assertEqual(
            [skin.skin_id for skin in audit.compatible_skins], [10, 22]
        )
        audit.target_hull_liveries = True
        self.assertEqual(
            [skin.skin_id for skin in audit.compatible_skins],
            [10, 20, 21, 22],
        )

    def test_a_blocked_livery_is_out_of_scope_like_any_other(self) -> None:
        audit = _audit(target_hull_liveries=True)
        audit.skins[1].blockers = ["skin material 2 is missing"]
        self.assertNotIn(
            20, [skin.skin_id for skin in audit.compatible_skins]
        )


class RestrictToTests(unittest.TestCase):
    """The crux: narrowing must not drop a skin with no hull in `wanted`."""

    def test_a_target_hull_livery_survives_any_selection(self) -> None:
        narrowed = _audit().restrict_to([HULL_A])
        self.assertEqual(
            [skin.skin_id for skin in narrowed.skins], [10, 20, 21, 22]
        )

    def test_it_survives_with_its_hull_list_intact(self) -> None:
        # These hulls do not vary with the selection: the target has them
        # whatever this import carries.
        narrowed = _audit().restrict_to([HULL_A])
        self.assertEqual(narrowed.skins[1].target_hull_type_ids, [ORCA])

    def test_a_dual_origin_skin_loses_only_its_imported_hull(self) -> None:
        narrowed = _audit(target_hull_liveries=True).restrict_to([HULL_A])
        dual = next(skin for skin in narrowed.skins if skin.skin_id == 22)
        self.assertEqual(dual.ship_type_ids, [])
        self.assertEqual(dual.target_hull_type_ids, [ORCA])
        # And still reaches the plan, on the ground that did not move.
        self.assertEqual(
            [skin.skin_id for skin in narrowed.skins_in_scope],
            [10, 20, 21, 22],
        )

    def test_an_imported_only_skin_still_leaves_with_its_hull(self) -> None:
        narrowed = _audit().restrict_to([HULL_B])
        self.assertNotIn(10, [skin.skin_id for skin in narrowed.skins])

    def test_the_switch_travels_through_narrowing(self) -> None:
        self.assertTrue(
            _audit().restrict_to([HULL_A], target_hull_liveries=True)
            .target_hull_liveries
        )

    def test_narrowing_twice_does_not_quietly_clear_it(self) -> None:
        once = _audit().restrict_to([HULL_A], target_hull_liveries=True)
        self.assertTrue(once.restrict_to([HULL_A]).target_hull_liveries)

    def test_a_target_hull_is_not_a_type_a_selection_may_name(self) -> None:
        # Widening `wanted` to admit one would change what the modelled and
        # module filters mean, so it is refused like any unknown ID.
        with self.assertRaises(ValueError):
            _audit().restrict_to([ORCA])


class SelectionFileTests(unittest.TestCase):
    """The switch travels beside the type IDs, never inside them."""

    def test_it_round_trips_through_the_file(self) -> None:
        selection = TypeSelection.of(
            _audit(), [HULL_A], target_hull_liveries=True
        )
        reloaded = TypeSelection.from_dict(selection.to_dict())
        self.assertTrue(reloaded.target_hull_liveries)
        self.assertEqual(reloaded.type_ids, frozenset({HULL_A}))

    def test_a_file_written_before_this_feature_reads_as_off(self) -> None:
        payload = TypeSelection.of(_audit(), [HULL_A]).to_dict()
        del payload["targetHullLiveries"]
        self.assertFalse(
            TypeSelection.from_dict(payload).target_hull_liveries
        )

    def test_the_hull_ids_never_enter_the_type_list(self) -> None:
        payload = TypeSelection.of(
            _audit(), [HULL_A], target_hull_liveries=True
        ).to_dict()
        self.assertEqual(payload["typeIDs"], [HULL_A])

    def test_restricting_by_the_file_sets_the_switch(self) -> None:
        selection = TypeSelection.of(
            _audit(), [HULL_A], target_hull_liveries=True
        )
        narrowed = selection.restrict(_audit())
        self.assertTrue(narrowed.target_hull_liveries)
        self.assertEqual(
            [skin.skin_id for skin in narrowed.skins_in_scope],
            [10, 20, 21, 22],
        )

    def test_a_file_with_the_switch_off_builds_the_old_pack(self) -> None:
        narrowed = TypeSelection.of(_audit(), [HULL_A]).restrict(_audit())
        self.assertEqual(
            [skin.skin_id for skin in narrowed.skins_in_scope], [10]
        )


class SummaryTests(unittest.TestCase):
    """What the audit says about a switch nobody has touched yet."""

    def test_the_measurement_is_reported_even_when_out_of_scope(self) -> None:
        # "150 available, none taken" and "no such skins exist" are different
        # answers, and a window that cannot tell them apart cannot offer the
        # switch.
        summary = _audit().to_dict()["summary"]
        self.assertEqual(summary["targetHullLiveriesAvailable"], 3)
        self.assertFalse(summary["targetHullLiveries"])
        self.assertEqual(summary["skins"], 2)

    def test_the_counts_follow_the_switch(self) -> None:
        summary = _audit(target_hull_liveries=True).to_dict()["summary"]
        self.assertEqual(summary["skins"], 4)
        self.assertEqual(summary["structureSkins"], 1)
        self.assertEqual(summary["shipSkins"], 3)
        self.assertEqual(
            summary["skinsByOrigin"],
            {"imported-hull": 2, "target-hull": 3},
        )


if __name__ == "__main__":
    unittest.main()


class CommandLineTests(unittest.TestCase):
    """The flag exists for a run with no selection file, and only for that."""

    def _args(self, **kwargs):
        import argparse

        values = {
            "source": ".",
            "target": ".",
            "selection": None,
            "type_ids": None,
            "target_hull_liveries": False,
        }
        values.update(kwargs)
        return argparse.Namespace(**values)

    def test_the_flag_and_a_selection_file_are_refused_together(self) -> None:
        """Two places deciding one scope, and only one of them travels.

        Refused before the audit runs, because it is a statement about the
        arguments and nothing else -- failing after several seconds of audit
        would be the same refusal, later.
        """
        from serenity_importer import cli

        with self.assertRaises(SystemExit) as raised:
            cli._audit_for(
                self._args(selection="sel.json", target_hull_liveries=True)
            )
        self.assertIn("--target-hull-liveries", str(raised.exception))

    def test_the_existing_refusal_still_stands(self) -> None:
        from serenity_importer import cli

        with self.assertRaises(SystemExit) as raised:
            cli._audit_for(self._args(selection="sel.json", type_ids=[HULL_A]))
        self.assertIn("--type-id", str(raised.exception))
