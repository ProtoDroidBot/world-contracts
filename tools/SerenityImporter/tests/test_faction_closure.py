"""A hull's `factionID` names a record, and the client reads it on every draw.

`characterdata/factions.py::get_faction_data` is not an info-window nicety. The
ship hangar list calls it through `itemShip.py::Load` every time it renders,
sorts or scrolls, and the active-ship handler calls it again on undock. A
`factionID` the target's `factions` table does not have therefore does not
break one panel -- it breaks the hangar, which is what "the ships are glitchy"
turned out to mean on build 3416949.

The plan already noticed the faction. It put it in `infoBubbleFactions`, the
ISIS store, which is a different file from `res:/staticdata/factions.fsdbinary`
and is not what `factions.py` reads. Eight hulls carried Serenity's own faction
500034; the other fifteen name stock factions the target already has, which is
why only eight of twenty-three misbehaved.

A faction row points outward -- at an NPC corporation, an icon, member races --
and inserting one whose references the target lacks would trade this crash for
a quieter one. Those get refused rather than carried, the same way the module
path refuses a type whose art the target has no gate for.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from serenity_importer.data import (
    FactionClosureError,
    build_data_migration_plan,
)

HULL = 62915
STOCK_HULL = 89107
SERENITY_FACTION = 500034
STOCK_FACTION = 500003
CORPORATION = 1000084
ICON = 1442
RACE = 4


def _write_table(root: Path, name: str, rows: dict) -> None:
    with (root / f"{name}.jsonl").open("w", encoding="utf-8") as stream:
        for key, value in rows.items():
            stream.write(
                json.dumps({"_key": key, **value}, ensure_ascii=False) + "\n"
            )


def _faction(**overrides) -> dict:
    # Serenity's 500034 to the field. Note the absent `flatLogo`: nine of the
    # target's own twenty-seven factions have none either, so its absence is
    # ordinary and not something to close over.
    return {
        "corporationID": CORPORATION,
        "descriptionID": 596482,
        "iconID": ICON,
        "memberRaces": [RACE],
        "nameID": 596483,
        "sizeFactor": 5.0,
        "solarSystemID": 30002187,
        "uniqueName": 1,
        **overrides,
    }


class FactionClosureTests(unittest.TestCase):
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
                HULL: {"groupID": 25, "factionID": SERENITY_FACTION},
                STOCK_HULL: {"groupID": 25, "factionID": STOCK_FACTION},
            },
        )
        _write_table(self.source_root, "groups", {25: {"categoryID": 6}})
        _write_table(
            self.source_root,
            "factions",
            {
                SERENITY_FACTION: _faction(),
                STOCK_FACTION: _faction(corporationID=1000098),
            },
        )
        _write_table(
            self.source_root, "npccorporations", {CORPORATION: {"raceID": RACE}}
        )
        _write_table(
            self.source_root, "iconids", {ICON: {"iconFile": "res:/icon.png"}}
        )
        _write_table(self.source_root, "races", {RACE: {"nameID": 1}})
        _write_table(
            self.source_root,
            "infobubbles__infobubblefactions",
            {SERENITY_FACTION: {"nameID": 596483}},
        )

        _write_table(self.target_root, "types", {})
        _write_table(self.target_root, "groups", {25: {"categoryID": 6}})
        _write_table(
            self.target_root,
            "factions",
            {STOCK_FACTION: _faction(corporationID=1000098)},
        )
        _write_table(
            self.target_root, "npccorporations", {CORPORATION: {"raceID": RACE}}
        )
        _write_table(
            self.target_root, "iconids", {ICON: {"iconFile": "res:/icon.png"}}
        )
        _write_table(self.target_root, "races", {RACE: {"nameID": 1}})

        self.audit = SimpleNamespace(
            source=SimpleNamespace(
                export_root=str(self.source_root), build=3416949
            ),
            target=SimpleNamespace(
                export_root=str(self.target_root), build=3396210
            ),
            modelled=[
                SimpleNamespace(source_type_id=HULL, category_id=6),
                SimpleNamespace(source_type_id=STOCK_HULL, category_id=6),
            ],
            ships=[
                SimpleNamespace(source_type_id=HULL, category_id=6),
                SimpleNamespace(source_type_id=STOCK_HULL, category_id=6),
            ],
            skins=[],
            skins_in_scope=[],
            compatible_modules=[],
        )
        self.target_profile = SimpleNamespace(
            tables={
                name.casefold(): SimpleNamespace(name=name)
                for name in (
                    "types",
                    "groups",
                    "factions",
                    "npccorporations",
                    "iconids",
                    "races",
                )
            }
        )

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def _plan(self):
        return build_data_migration_plan(self.audit, self.target_profile)

    def test_a_faction_the_target_lacks_is_imported(self) -> None:
        self.assertIn(
            SERENITY_FACTION, self._plan().records.get("factions", [])
        )

    def test_a_faction_the_target_has_is_left_alone(self) -> None:
        # Overwriting a stock faction with Serenity's copy would replace a
        # record the target owns for no gain.
        self.assertNotIn(
            STOCK_FACTION, self._plan().records.get("factions", [])
        )

    def test_the_isis_store_still_gets_it_too(self) -> None:
        # Two stores, two readers. Carrying it in `factions` does not excuse
        # the ISIS row, which is what draws the faction inside the info window.
        self.assertIn(
            SERENITY_FACTION,
            self._plan().sqlite_records.get(
                "infobubbles__infobubblefactions", []
            ),
        )

    def test_its_localized_name_comes_with_it(self) -> None:
        # The hangar wants a name, not just a row.
        plan = build_data_migration_plan(
            self.audit, self.target_profile, {596482, 596483}
        )
        self.assertIn(596483, plan.message_ids)

    def test_an_absent_corporation_is_refused(self) -> None:
        _write_table(self.target_root, "npccorporations", {})
        with self.assertRaises(FactionClosureError) as caught:
            self._plan()
        self.assertIn(str(SERENITY_FACTION), str(caught.exception))
        self.assertIn("corporationID", str(caught.exception))

    def test_an_absent_icon_is_refused(self) -> None:
        _write_table(self.target_root, "iconids", {})
        with self.assertRaises(FactionClosureError) as caught:
            self._plan()
        self.assertIn("iconID", str(caught.exception))

    def test_an_absent_member_race_is_refused(self) -> None:
        _write_table(self.target_root, "races", {})
        with self.assertRaises(FactionClosureError) as caught:
            self._plan()
        self.assertIn("memberRaces", str(caught.exception))

    def test_a_stock_faction_is_not_reference_checked(self) -> None:
        # Nothing is inserted for it, so its references are the target's own
        # problem and were satisfied long before this import.
        _write_table(
            self.source_root,
            "factions",
            {
                SERENITY_FACTION: _faction(),
                STOCK_FACTION: _faction(corporationID=999999),
            },
        )
        self.assertIn(
            SERENITY_FACTION, self._plan().records.get("factions", [])
        )

    def test_a_target_without_the_table_is_refused_while_planning(self) -> None:
        # The compile would meet this as a KeyError halfway through a table
        # walk. Planning is where it can still be named.
        self.target_profile.tables.pop("factions")
        with self.assertRaises(FactionClosureError) as caught:
            self._plan()
        self.assertIn("factions", str(caught.exception))
        self.assertIn(str(SERENITY_FACTION), str(caught.exception))

    def test_a_hull_with_no_faction_still_plans(self) -> None:
        _write_table(
            self.source_root, "types", {HULL: {"groupID": 25}}
        )
        self.audit.modelled = [
            SimpleNamespace(source_type_id=HULL, category_id=6)
        ]
        self.audit.ships = list(self.audit.modelled)
        plan = self._plan()
        self.assertIn(HULL, plan.all_type_ids)
        self.assertEqual(plan.records.get("factions", []), [])


if __name__ == "__main__":
    unittest.main()
