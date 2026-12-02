"""The compile and deployment acceptance gates, unpinned from fixed counts.

Every gate here used to compare a count against a literal written the day the
import was ships-only. A literal like that asserts that this project still
imports exactly as many things as it did that day, which is not a property of a
healthy installation -- it is a property of the scope not having moved. These
tests pin the invariant each literal was standing in for instead, and each one
fails against the literal it replaced.
"""
from __future__ import annotations

import unittest

from serenity_importer.deployment import acceptance_gate_failures
from serenity_importer.server import (
    _add_manifest_items,
    is_market_seedable,
    market_parity,
    skill_parity,
)


def _type_row(type_id: int, **overrides) -> dict:
    row = {
        "typeID": type_id,
        "groupID": 900,
        "categoryID": 6,
        "name": f"Type {type_id}",
        "published": True,
        "marketGroupID": 4,
        "basePrice": 1000.0,
        "volume": 1.0,
        "portionSize": 1,
    }
    row.update(overrides)
    return row


def _market_item(type_id: int) -> dict:
    return {"typeID": type_id}


class ManifestGrantQuantityTests(unittest.TestCase):
    def test_ships_are_granted_one_at_a_time(self) -> None:
        document = {"items": []}

        _add_manifest_items(document, [_type_row(76009)], build=3416949)

        self.assertEqual(document["items"][0]["grantQuantity"], 1)

    def test_non_ship_items_are_granted_in_stacks_of_thirty(self) -> None:
        rows = [
            _type_row(77079, categoryID=7),
            _type_row(60845, categoryID=18),
            _type_row(77464, categoryID=22),
            _type_row(75993, categoryID=65),
            _type_row(77067, categoryID=87),
        ]
        document = {"items": []}

        _add_manifest_items(document, rows, build=3416949)

        self.assertEqual(
            {row["typeID"]: row["grantQuantity"] for row in document["items"]},
            {row["typeID"]: 30 for row in rows},
        )


class SkillParityTests(unittest.TestCase):
    """Replaces `len(skill_type_ids) == 4`.

    The scope adds Serenity-only skills 84223 Precursor Weapon Rigging, 84565
    Mech Drone Studies and 90329 Ancient Drone Studies, so the literal raises
    `Serenity server parity verification failed` on the first compile.
    """

    def test_every_skill_in_the_closure_gets_a_row(self) -> None:
        report = skill_parity([3424, 84223], [{"typeID": 3424}, {"typeID": 84223}])
        self.assertTrue(report["passed"])
        self.assertEqual(report["skillTypeIDs"], [3424, 84223])

    def test_a_skill_that_lost_its_row_fails(self) -> None:
        # The real failure the literal was blind to: a skill in the dependent
        # closure that `_build_skill_record` dropped.
        report = skill_parity([3424, 84223], [{"typeID": 3424}])
        self.assertFalse(report["passed"])
        self.assertEqual(report["missing"], [84223])

    def test_a_row_for_a_type_outside_the_closure_fails(self) -> None:
        report = skill_parity([3424], [{"typeID": 3424}, {"typeID": 99999}])
        self.assertFalse(report["passed"])
        self.assertEqual(report["unexpected"], [99999])

    def test_seven_skills_pass_where_the_literal_demanded_four(self) -> None:
        skills = [3424, 3436, 21611, 22551, 84223, 84565, 90329]
        report = skill_parity(skills, [{"typeID": value} for value in skills])
        self.assertTrue(report["passed"])

    def test_no_skills_at_all_still_passes(self) -> None:
        # A plan with no category-16 dependents is a legal plan.
        self.assertTrue(skill_parity([], [])["passed"])


class MarketParityTests(unittest.TestCase):
    """Replaces `len(market_plan) == len(plan.granted_type_ids)`.

    The grant set and the market set were only ever the same set because every
    ship has a market group. All eight Serenity structures have none, nor do 10
    of 28 charges, so the equality breaks the first time either is imported. A
    structure is not a thing you seed to market.
    """

    def test_a_grant_with_no_market_group_is_not_seeded(self) -> None:
        structure = _type_row(35832, categoryID=65, marketGroupID=None)
        report = market_parity([_type_row(77500), structure], [_market_item(77500)])
        self.assertTrue(report["passed"])
        self.assertEqual(report["grantedTypeCount"], 2)
        self.assertEqual(report["seededTypeCount"], 1)
        self.assertEqual(report["unseedableTypeIDs"], [35832])

    def test_an_unpublished_grant_is_not_seeded(self) -> None:
        hidden = _type_row(77501, published=False)
        report = market_parity([_type_row(77500), hidden], [_market_item(77500)])
        self.assertTrue(report["passed"])
        self.assertEqual(report["unseedableTypeIDs"], [77501])

    def test_a_seedable_grant_that_lost_its_row_fails(self) -> None:
        # This is what the equality was actually guarding, and it still holds.
        report = market_parity([_type_row(77500), _type_row(77501)], [_market_item(77500)])
        self.assertFalse(report["passed"])
        self.assertEqual(report["missing"], [77501])

    def test_a_market_row_for_a_type_nobody_granted_fails(self) -> None:
        report = market_parity([_type_row(77500)], [_market_item(77500), _market_item(4)])
        self.assertFalse(report["passed"])
        self.assertEqual(report["unexpected"], [4])

    def test_seedability_is_decided_in_one_place(self) -> None:
        # `_build_market_plan` and this gate must not drift apart on the rule.
        self.assertTrue(is_market_seedable(_type_row(77500)))
        self.assertFalse(is_market_seedable(_type_row(77500, marketGroupID=None)))
        self.assertFalse(is_market_seedable(_type_row(77500, published=False)))


class AcceptanceGateTests(unittest.TestCase):
    """Replaces `tableCount == 13` and `nativeModelMatrix.count == 31`.

    `tableCount` is `len(plan.records)`, so a new record table trips it; the
    model count is ships plus wrecks, so every new SOF category trips it. Both
    reported the same opaque "gates are incomplete" for either cause.
    """

    def _reports(self, **overrides):
        reports = {
            "fsd_report": {
                "summary": {"tableCount": 13},
                "tables": {
                    f"table{index}": {"compiledSha256": "a" * 64}
                    for index in range(13)
                },
            },
            "auxiliary_report": {
                "summary": {"resourceCount": 10, "languageCount": 9},
                "localization": {
                    name: {}
                    for name in (
                        "de", "en-us", "es", "fr", "it",
                        "ja", "ko", "ru", "zh",
                    )
                },
            },
            "sof_report": {
                "nativeModelMatrix": {
                    "count": 31,
                    "models": [{"typeID": 77500}, {"typeID": 76009}],
                }
            },
            "server_report": {"passed": True},
            "expected_model_type_ids": {77500, 76009},
        }
        reports.update(overrides)
        return reports

    def _with_skin_caches(self, reports, skin_ids, staged=3):
        """Give a fixture the client half of its skins.

        A skin lands in three compilers, not two: the server's catalogue entry,
        the FSD `graphicmaterialsets` row, and the client `.static` cache row
        without which `cosmeticsSvc` raises rather than omitting a row. `staged`
        is how many of the three caches actually changed, because a table whose
        every row the target already has produces a report entry and no payload.
        """

        tables = {}
        for index, table in enumerate(("skins", "skinLicenses", "skinMaterials")):
            tables[table] = {
                "logicalPath": f"res:/staticdata/{table.lower()}.static",
                **({"compiledSha256": "b" * 64} if index < staged else {}),
            }
        reports["auxiliary_report"]["skinStaticCaches"] = {
            "skinIDs": sorted(skin_ids),
            "tables": tables,
        }
        reports["auxiliary_report"]["summary"]["resourceCount"] = 10 + staged
        return reports

    def test_a_healthy_set_of_reports_passes(self) -> None:
        self.assertEqual(acceptance_gate_failures(**self._reports()), [])

    def test_a_fourteenth_table_is_not_a_failure(self) -> None:
        reports = self._reports()
        reports["fsd_report"] = {
            "summary": {"tableCount": 14},
            "tables": {
                f"table{index}": {"compiledSha256": "a" * 64}
                for index in range(14)
            },
        }
        self.assertEqual(acceptance_gate_failures(**reports), [])

    def test_a_table_that_did_not_compile_is_a_failure_by_name(self) -> None:
        reports = self._reports()
        reports["fsd_report"]["tables"]["table7"] = {}
        failures = acceptance_gate_failures(**reports)
        self.assertEqual(len(failures), 1)
        self.assertIn("table7", failures[0])

    def test_no_tables_at_all_is_a_failure(self) -> None:
        reports = self._reports()
        reports["fsd_report"] = {"summary": {"tableCount": 0}, "tables": {}}
        self.assertTrue(acceptance_gate_failures(**reports))

    def test_more_models_than_thirty_one_is_not_a_failure(self) -> None:
        reports = self._reports()
        reports["sof_report"]["nativeModelMatrix"]["count"] = 94
        self.assertEqual(acceptance_gate_failures(**reports), [])

    def test_a_ship_with_no_built_model_is_a_failure_by_type_id(self) -> None:
        # What the count was standing in for, and could not actually see: a
        # type the plan asked for that the matrix never built.
        reports = self._reports()
        reports["sof_report"]["nativeModelMatrix"]["models"] = [{"typeID": 77500}]
        failures = acceptance_gate_failures(**reports)
        self.assertEqual(len(failures), 1)
        self.assertIn("76009", failures[0])

    def test_a_missing_localization_language_is_a_failure(self) -> None:
        reports = self._reports()
        reports["auxiliary_report"]["summary"]["resourceCount"] = 9
        self.assertTrue(acceptance_gate_failures(**reports))

    def test_the_language_count_is_read_from_the_report_not_assumed(self) -> None:
        # A release that ships a tenth language must not fail this gate.
        reports = self._reports()
        reports["auxiliary_report"]["summary"] = {
            "resourceCount": 11,
            "languageCount": 10,
        }
        self.assertEqual(acceptance_gate_failures(**reports), [])

    def test_no_languages_at_all_is_a_failure(self) -> None:
        reports = self._reports()
        reports["auxiliary_report"] = {"summary": {"resourceCount": 1}}
        self.assertTrue(acceptance_gate_failures(**reports))

    def test_a_failed_server_compile_is_a_failure(self) -> None:
        reports = self._reports()
        reports["server_report"] = {"passed": False}
        self.assertTrue(acceptance_gate_failures(**reports))

    def test_matching_fitting_repairs_on_both_halves_pass(self) -> None:
        reports = self._reports()
        slots = {"92456": {"2488": 91901}}
        reports["server_report"]["dogmaAttributeOverlays"] = slots
        reports["fsd_report"]["dogmaAttributeOverlays"] = dict(slots)
        self.assertEqual(acceptance_gate_failures(**reports), [])

    def test_a_fitting_repair_on_one_half_only_is_a_failure_by_type_id(self) -> None:
        # The server would accept the fit and the client would refuse the
        # drag, or the reverse. Either way the module is broken in a way no
        # single compiler can see.
        reports = self._reports()
        reports["server_report"]["dogmaAttributeOverlays"] = {
            "92456": {"2488": 91901},
            "62625": {"1302": 91901},
        }
        reports["fsd_report"]["dogmaAttributeOverlays"] = {
            "62625": {"1302": 91901},
        }
        failures = acceptance_gate_failures(**reports)
        self.assertEqual(len(failures), 1)
        self.assertIn("92456", failures[0])
        self.assertNotIn("62625", failures[0])

    def test_every_distinct_failure_is_named_separately(self) -> None:
        reports = self._reports()
        reports["fsd_report"]["tables"]["table7"] = {}
        reports["server_report"] = {"passed": False}
        reports["sof_report"]["nativeModelMatrix"]["models"] = []
        self.assertEqual(len(acceptance_gate_failures(**reports)), 3)

    def test_a_module_the_compiler_skipped_is_a_failure_by_type_id(self) -> None:
        # A module has no native model, so the matrix cannot speak for one.
        # Its proof is a `types` row in the compiled table -- which is what a
        # selection naming a module is asking for, and what a stage that
        # re-seeded independently would get wrong.
        reports = self._reports()
        reports["fsd_report"]["tables"]["types"] = {
            "compiledSha256": "a" * 64,
            "keys": [77500, 76009, 84222],
        }
        reports["expected_module_type_ids"] = {84222, 84225}
        failures = acceptance_gate_failures(**reports)
        self.assertEqual(len(failures), 1)
        self.assertIn("84225", failures[0])
        self.assertNotIn("84222", failures[0])

    def test_every_expected_module_compiled_passes(self) -> None:
        reports = self._reports()
        reports["fsd_report"]["tables"]["types"] = {
            "compiledSha256": "a" * 64,
            "keys": [84222, 84225],
        }
        reports["expected_module_type_ids"] = {84222, 84225}
        self.assertEqual(acceptance_gate_failures(**reports), [])

    def test_a_skin_the_server_compiler_skipped_is_named(self) -> None:
        # A skin has neither a native model nor a `types` row, so the two
        # checks above are both blind to one. This is the half the server
        # compiler owns.
        reports = self._reports()
        reports["server_report"] = {"passed": True, "skinIDs": [11743]}
        reports["expected_skin_ids"] = {11743, 12235}
        self._with_skin_caches(reports, {11743, 12235})
        failures = acceptance_gate_failures(**reports)
        self.assertEqual(len(failures), 1)
        self.assertIn("12235", failures[0])
        self.assertNotIn("11743", failures[0])

    def test_a_skin_material_set_the_fsd_compiler_skipped_is_named(self) -> None:
        # The other half. A catalogue entry whose material set never compiled
        # indexes colours the client does not have, and the two halves are
        # written by two different compilers -- which is the whole reason this
        # gate cross-checks them.
        reports = self._reports()
        reports["server_report"] = {
            "passed": True,
            "skinIDs": [11743],
            "skinMaterialSetIDs": [3211, 3212],
        }
        reports["fsd_report"]["tables"]["graphicmaterialsets"] = {
            "compiledSha256": "a" * 64,
            "keys": [3211],
        }
        reports["expected_skin_ids"] = {11743}
        self._with_skin_caches(reports, {11743})
        failures = acceptance_gate_failures(**reports)
        self.assertEqual(len(failures), 1)
        self.assertIn("3212", failures[0])

    def test_a_bundle_carrying_every_skin_and_its_material_sets_passes(self) -> None:
        reports = self._reports()
        reports["server_report"] = {
            "passed": True,
            "skinIDs": [11743, 12235],
            "skinMaterialSetIDs": [3211, 3054],
        }
        reports["fsd_report"]["tables"]["graphicmaterialsets"] = {
            "compiledSha256": "a" * 64,
            "keys": [3211, 3054],
        }
        reports["expected_skin_ids"] = {11743, 12235}
        self._with_skin_caches(reports, {11743, 12235})
        self.assertEqual(acceptance_gate_failures(**reports), [])

    def test_a_skin_with_no_client_cache_row_is_named(self) -> None:
        # The third half, and the one that fails loudest in the wild: the
        # client resolves every skin ID it is handed against its own
        # `skins.static` and raises `KeyError: 'No Static Data'` on a miss,
        # taking the whole Personalization panel down rather than omitting one
        # row. A bundle that wrote only the server half shipped exactly that.
        reports = self._reports()
        reports["server_report"] = {
            "passed": True,
            "skinIDs": [11743, 12235],
            "skinMaterialSetIDs": [3211, 3054],
        }
        reports["fsd_report"]["tables"]["graphicmaterialsets"] = {
            "compiledSha256": "a" * 64,
            "keys": [3211, 3054],
        }
        reports["expected_skin_ids"] = {11743, 12235}
        self._with_skin_caches(reports, {11743})
        failures = acceptance_gate_failures(**reports)
        self.assertEqual(len(failures), 1)
        self.assertIn("12235", failures[0])
        self.assertIn("client cache row", failures[0])

    def test_a_bundle_whose_skin_rows_the_target_already_had_passes(self) -> None:
        # Nothing staged is a success, not a gap: the resource count is read
        # off what the compiler reports writing rather than off the presence of
        # skins, so a selection whose every row the target carries is silent.
        reports = self._reports()
        reports["server_report"] = {
            "passed": True,
            "skinIDs": [11743],
            "skinMaterialSetIDs": [3211],
        }
        reports["fsd_report"]["tables"]["graphicmaterialsets"] = {
            "compiledSha256": "a" * 64,
            "keys": [3211],
        }
        reports["expected_skin_ids"] = {11743}
        self._with_skin_caches(reports, {11743}, staged=0)
        self.assertEqual(acceptance_gate_failures(**reports), [])

    def test_a_staged_skin_cache_is_counted_as_a_resource(self) -> None:
        # The count has to move with the caches, or a bundle that staged all
        # three would be reported as having staged too many resources.
        reports = self._reports()
        reports["server_report"] = {"passed": True, "skinIDs": [11743]}
        reports["expected_skin_ids"] = {11743}
        self._with_skin_caches(reports, {11743})
        reports["auxiliary_report"]["summary"]["resourceCount"] = 10
        failures = acceptance_gate_failures(**reports)
        self.assertEqual(len(failures), 1)
        self.assertIn("3 skin caches", failures[0])

    def test_a_bundle_with_no_skins_is_unaffected(self) -> None:
        # Most imports carry none, and the gate has to stay silent for them.
        self.assertEqual(acceptance_gate_failures(**self._reports()), [])

    def test_a_bundle_with_no_modules_is_not_asked_to_prove_any(self) -> None:
        self.assertEqual(acceptance_gate_failures(**self._reports()), [])

    def _fighter_reports(self, server_ids, client_ids):
        reports = self._reports()
        reports["server_report"] = {
            "passed": True,
            "fighterAbilityParity": {"fighterTypeIDs": list(server_ids)},
        }
        if client_ids is not None:
            reports["auxiliary_report"]["fighterAbilitiesByType"] = {
                "logicalPath": "res:/staticdata/fighterabilitiesbytype.static",
                "fighterTypeIDs": list(client_ids),
            }
            reports["auxiliary_report"]["summary"]["resourceCount"] = 11
        return reports

    def test_a_fighter_with_both_halves_passes(self) -> None:
        self.assertEqual(
            acceptance_gate_failures(
                **self._fighter_reports([77068, 81830], [77068, 81830])
            ),
            [],
        )

    def test_a_fighter_with_no_client_ability_row_is_named(self) -> None:
        # The server document alone is a squadron that launches with an empty
        # ability bar: EveJS sends only charges and cooldowns keyed by slot
        # ID, so the client draws its buttons from its own static cache.
        failures = acceptance_gate_failures(
            **self._fighter_reports([77068, 81830], [77068])
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("81830", failures[0])
        self.assertIn("client ability row", failures[0])

    def test_a_fighter_the_server_compiler_missed_is_named(self) -> None:
        failures = acceptance_gate_failures(
            **self._fighter_reports([77068], [77068, 81830])
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("81830", failures[0])
        self.assertIn("fighterAbilities record", failures[0])

    def test_a_fighter_bundle_with_no_client_cache_at_all_fails(self) -> None:
        # The state this whole path was added for. Note that the resource
        # count is *consistent* here -- nine languages plus Info Bubbles is
        # ten, and expecting an eleventh only follows from the cache being in
        # the report. So the count cannot see this and the cross-check is the
        # only thing that does.
        failures = acceptance_gate_failures(
            **self._fighter_reports([77068], None)
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("77068", failures[0])
        self.assertIn("client ability row", failures[0])

    def test_the_extra_resource_is_counted_only_when_present(self) -> None:
        # Ten resources is right for a ships-only bundle and wrong for one
        # carrying a fighter, so the expected count is derived rather than
        # written down.
        reports = self._fighter_reports([77068], [77068])
        reports["auxiliary_report"]["summary"]["resourceCount"] = 10
        failures = acceptance_gate_failures(**reports)
        self.assertEqual(len(failures), 1)
        self.assertIn("fighter ability cache", failures[0])

    def test_a_bundle_with_no_fighters_is_unaffected(self) -> None:
        self.assertEqual(acceptance_gate_failures(**self._reports()), [])


if __name__ == "__main__":
    unittest.main()
