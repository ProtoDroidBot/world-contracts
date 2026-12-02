"""The skill a hull's trait text is grouped under is a reference too.

A hull's ISIS record groups its trait bonuses by the skill that grants each
one, and `traits.py` asks the client for that skill's NAME. The grouping key is
the only place the skill is named: it is not a required skill, and no dogma
attribute holds its ID. So none of the closure walk's three routes -- `*typeID`
fields, skill-valued dogma attributes, `requiredSkillsForTypes` -- can reach it.

Build 3416949 pays for that. Eight Serenity hulls group their traits under
63025 or 63026, the plan imported neither, and opening the info window on any
of the eight killed the tab with `TypeNotFoundException: 'key not found'`. The
sibling skills 63022 and 63023 came across only because they are *also*
required skills, which is what made the gap look like it was not there.

The row is followed only when the plan inserts it. Where the target already has
a bonus row for a type, it already has whatever that row names.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from serenity_importer.data import build_data_migration_plan

BONUSES = "infobubbles__infobubbletypebonuses"

HULL = 62915
TRAIT_SKILL = 63025       # Serenity-only, named by the bonus row alone
REQUIRED_SKILL = 63022    # Serenity-only, and a required skill as well
SHARED_SKILL = 3331       # the target has this one already


def _write_table(root: Path, name: str, rows: dict) -> None:
    with (root / f"{name}.jsonl").open("w", encoding="utf-8") as stream:
        for key, value in rows.items():
            stream.write(
                json.dumps({"_key": key, **value}, ensure_ascii=False) + "\n"
            )


def _bonus_row(*skill_ids: int) -> dict:
    # SQLite stores the grouping keys as JSON object keys, so they come back as
    # strings -- which is exactly what the client hands to `evetypes.GetName`.
    return {
        "types": {
            str(skill_id): [{"bonus": 10.0, "importance": 1, "nameID": 596521}]
            for skill_id in skill_ids
        },
        "roleBonuses": [],
        "miscBonuses": [],
    }


class TraitSkillClosureTests(unittest.TestCase):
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
                HULL: {"groupID": 25, "published": True},
                TRAIT_SKILL: {"groupID": 257, "published": True},
                REQUIRED_SKILL: {"groupID": 257, "published": True},
                SHARED_SKILL: {"groupID": 257, "published": True},
            },
        )
        _write_table(
            self.source_root,
            "groups",
            {25: {"categoryID": 6}, 257: {"categoryID": 16}},
        )
        _write_table(
            self.source_root,
            "requiredskillsfortypes",
            {HULL: {str(REQUIRED_SKILL): 1}},
        )
        _write_table(
            self.source_root,
            BONUSES,
            {HULL: _bonus_row(TRAIT_SKILL, REQUIRED_SKILL, SHARED_SKILL)},
        )

        _write_table(
            self.target_root,
            "types",
            {SHARED_SKILL: {"groupID": 257, "published": True}},
        )
        _write_table(self.target_root, "groups", {257: {"categoryID": 16}})
        _write_table(self.target_root, BONUSES, {})

        self.audit = SimpleNamespace(
            source=SimpleNamespace(
                export_root=str(self.source_root), build=3416949
            ),
            target=SimpleNamespace(
                export_root=str(self.target_root), build=3396210
            ),
            modelled=[SimpleNamespace(source_type_id=HULL, category_id=6)],
            ships=[SimpleNamespace(source_type_id=HULL, category_id=6)],
            skins=[],
            skins_in_scope=[],
            compatible_modules=[],
        )
        self.target_profile = SimpleNamespace(
            tables={
                name.casefold(): SimpleNamespace(name=name)
                for name in ("types", "groups", "requiredskillsfortypes")
            }
        )

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def _plan(self):
        return build_data_migration_plan(self.audit, self.target_profile)

    def test_a_skill_named_only_by_the_trait_text_is_imported(self) -> None:
        self.assertIn(TRAIT_SKILL, self._plan().all_type_ids)

    def test_it_arrives_as_a_dependent_not_a_root(self) -> None:
        # Nothing about it is modelled and nothing grants it; it is reached by
        # following the hull, exactly like the required skill beside it.
        plan = self._plan()
        self.assertIn(TRAIT_SKILL, plan.dependent_type_ids)
        self.assertNotIn(TRAIT_SKILL, plan.granted_type_ids)

    def test_it_gets_the_itemtypes_row_the_client_looks_up(self) -> None:
        # `GetName` reads `types`. A skill the plan follows but never inserts
        # would leave the info window failing in the same place.
        self.assertIn(TRAIT_SKILL, self._plan().records.get("types", []))

    def test_a_skill_the_target_has_is_not_imported(self) -> None:
        self.assertNotIn(SHARED_SKILL, self._plan().all_type_ids)

    def test_a_skill_reached_twice_is_imported_once(self) -> None:
        plan = self._plan()
        rows = plan.records.get("types", [])
        self.assertEqual(rows.count(REQUIRED_SKILL), 1)

    def test_a_bonus_row_the_target_already_has_is_not_followed(self) -> None:
        # The plan inserts nothing for this type, so it introduces no reference
        # the target has not already satisfied.
        _write_table(
            self.target_root, BONUSES, {HULL: _bonus_row(TRAIT_SKILL)}
        )
        self.assertNotIn(TRAIT_SKILL, self._plan().all_type_ids)

    def test_a_hull_with_no_bonus_row_still_plans(self) -> None:
        _write_table(self.source_root, BONUSES, {})
        self.assertIn(HULL, self._plan().all_type_ids)

    def test_a_non_numeric_grouping_key_is_ignored(self) -> None:
        _write_table(
            self.source_root,
            BONUSES,
            {HULL: {"types": {"roleBonuses": []}, "miscBonuses": []}},
        )
        self.assertIn(HULL, self._plan().all_type_ids)


if __name__ == "__main__":
    unittest.main()
