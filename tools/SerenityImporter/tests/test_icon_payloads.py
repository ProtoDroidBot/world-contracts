"""An `iconids` row and the file it names, carried as one thing.

The plan has copied `iconids` rows since the first import -- for groups,
effects and attributes -- with nothing staging the art behind them. The module
path's blanket refusal of any absent icon is what kept that from mattering, and
it is also what kept the twenty-one precursor rigs out: all of them name one
row, `res:/ui/texture/icons/68_64_17.png`, which the target does not have.

So the row is followed to its file. Three outcomes, one refusal.
"""
from __future__ import annotations

import unittest

from serenity_importer.data import (
    DataMigrationPlan,
    IconClosureError,
    IconPayload,
    resolve_icon_payloads,
)

SHARED = 370          # both clients have the art
SERENITY_ONLY = 26249  # the precursor rig icon
ORPHAN = 99999        # a row naming art nothing carries
BARE = 24150          # a row with no iconFile at all

ICONS = {
    SHARED: {"iconFile": "res:/ui/texture/icons/22_64_1.png"},
    SERENITY_ONLY: {"iconFile": "res:/ui/texture/icons/68_64_17.png"},
    ORPHAN: {"iconFile": "res:/ui/texture/icons/gone.png"},
    BARE: {"iconSuffix": "t2"},
}

ON_SOURCE = {
    "res:/ui/texture/icons/22_64_1.png",
    "res:/ui/texture/icons/68_64_17.png",
}
ON_TARGET = {"res:/ui/texture/icons/22_64_1.png"}


def _lookup(present: set[str]):
    return lambda path: path if path in present else None


def _resolve(*icon_ids: int) -> list[IconPayload]:
    return resolve_icon_payloads(
        icon_ids, ICONS, _lookup(ON_SOURCE), _lookup(ON_TARGET)
    )


class IconPayloadTests(unittest.TestCase):
    def test_art_the_target_already_has_is_not_staged(self) -> None:
        payload, = _resolve(SHARED)
        self.assertFalse(payload.staged)
        self.assertEqual(payload.logical_path, ICONS[SHARED]["iconFile"])

    def test_art_only_serenity_has_is_staged(self) -> None:
        payload, = _resolve(SERENITY_ONLY)
        self.assertTrue(payload.staged)
        self.assertEqual(
            payload.logical_path, ICONS[SERENITY_ONLY]["iconFile"]
        )

    def test_art_neither_client_has_is_refused(self) -> None:
        with self.assertRaises(IconClosureError) as caught:
            _resolve(ORPHAN)
        self.assertIn(str(ORPHAN), str(caught.exception))
        self.assertIn("gone.png", str(caught.exception))

    def test_a_row_naming_no_file_is_carried_not_refused(self) -> None:
        # It labels nothing, so there is nothing to prove. Refusing it would
        # block rows the target's own build already carries.
        payload, = _resolve(BARE)
        self.assertFalse(payload.staged)
        self.assertIsNone(payload.logical_path)

    def test_the_refusal_names_every_unresolved_row_at_once(self) -> None:
        ICONS[ORPHAN + 1] = {"iconFile": "res:/ui/texture/icons/also-gone.png"}
        try:
            with self.assertRaises(IconClosureError) as caught:
                _resolve(ORPHAN, ORPHAN + 1)
            self.assertIn("gone.png", str(caught.exception))
            self.assertIn("also-gone.png", str(caught.exception))
        finally:
            del ICONS[ORPHAN + 1]

    def test_the_payload_list_deduplicates_by_path(self) -> None:
        # Twenty-one rigs and four market groups name one file. The bundle
        # stages it once.
        icons = {
            index: {"iconFile": "res:/ui/texture/icons/68_64_17.png"}
            for index in range(10)
        }
        plan = DataMigrationPlan(
            source_build=1,
            target_build=2,
            ship_type_ids=[],
            dependent_type_ids=[],
            records={},
            sqlite_records={},
            icon_payloads=resolve_icon_payloads(
                icons, icons, _lookup(ON_SOURCE), _lookup(ON_TARGET)
            ),
        )
        self.assertEqual(len(plan.icon_payloads), 10)
        self.assertEqual(
            plan.staged_icon_paths, ["res:/ui/texture/icons/68_64_17.png"]
        )

    def test_a_plan_with_no_client_at_hand_stages_nothing(self) -> None:
        # A synthetic audit has no ResourceIndex on either side. It resolves
        # nothing rather than declaring everything present from one side --
        # but a row it cannot place is still a row it must refuse.
        with self.assertRaises(IconClosureError):
            resolve_icon_payloads(
                [SHARED], ICONS, lambda path: None, lambda path: None
            )


if __name__ == "__main__":
    unittest.main()
