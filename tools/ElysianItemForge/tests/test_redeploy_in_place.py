"""Deploying a pack that is already deployed replaces it instead of refusing.

Editing an item and deploying again is the ordinary authoring loop, and it used
to be refused outright: the owner was an Item Forge bundle, the layering rule
allows only a Serenity import underneath, so every iteration cost a manual
rollback first. A pack may now replace its own active bundle.

What must not change is everything else the refusal was protecting. A different
pack, another tool's bundle, and a record left behind by an operation that did
not finish all still block, because a replacement pops a baseline and only the
bundle that put one there may take it off.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from elysian_item_forge.deployment import (
    APPLICATION,
    SERENITY_APPLICATION,
    active_own_bundle,
    is_own_active_bundle,
    pop_own_active_bundle,
)

STATE_TARGET = Path("C:/suite/installations/abc/active-installation.json")
PROJECT = "8b1f0c62-0d5c-4f4a-9a1e-1f2f3a4b5c6d"


def _owner(**overrides):
    owner = {
        "application": APPLICATION,
        "state": "active",
        "bundleId": "item-forge-1",
        "projectId": PROJECT,
        "build": 3_396_210,
        "_statePath": str(STATE_TARGET),
    }
    owner.update(overrides)
    return owner


class OwnActiveBundleTests(unittest.TestCase):
    def test_the_same_project_owns_its_own_bundle(self) -> None:
        self.assertTrue(is_own_active_bundle(_owner(), PROJECT, STATE_TARGET))

    def test_an_unowned_target_is_not_a_replacement(self) -> None:
        self.assertFalse(is_own_active_bundle(None, PROJECT, STATE_TARGET))

    def test_another_pack_is_not_replaced_silently(self) -> None:
        # Two projects deployed from the same tool: replacing one with the other
        # would roll back a bundle its author never asked about.
        self.assertFalse(
            is_own_active_bundle(_owner(projectId="a-different-pack"), PROJECT, STATE_TARGET)
        )

    def test_another_tools_bundle_is_not_replaced(self) -> None:
        self.assertFalse(
            is_own_active_bundle(
                _owner(application=SERENITY_APPLICATION), PROJECT, STATE_TARGET
            )
        )

    def test_a_record_mid_operation_is_left_for_somebody_to_look_at(self) -> None:
        self.assertFalse(is_own_active_bundle(_owner(state="applying"), PROJECT, STATE_TARGET))

    def test_only_the_shared_record_can_be_popped(self) -> None:
        # active_owner also reads ElysianRegion's own runtime directory, and a
        # baseline only ever captures and restores the shared file.
        self.assertFalse(
            is_own_active_bundle(
                _owner(_statePath="C:/repo/tools/ElysianRegion/V2/x.json"),
                PROJECT,
                STATE_TARGET,
            )
        )


class PopOwnActiveBundleTests(unittest.TestCase):
    """The decision wired to the rollback, with the target itself stubbed out."""

    def setUp(self) -> None:
        self.rollback = mock.Mock()
        patches = [
            mock.patch("elysian_item_forge.deployment.target_key", return_value="abc"),
            mock.patch(
                "elysian_item_forge.deployment.installation_dir",
                return_value=STATE_TARGET.parent,
            ),
            mock.patch("elysian_item_forge.deployment.operation_lock", mock.MagicMock()),
            mock.patch("elysian_item_forge.deployment._rollback_locked", self.rollback),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def _pop(self, owner):
        with mock.patch("elysian_item_forge.deployment.active_owner", return_value=owner):
            return pop_own_active_bundle(Path("C:/evejs/server"), PROJECT)

    def test_this_projects_bundle_is_rolled_back_and_reported(self) -> None:
        popped = self._pop(_owner())
        self.rollback.assert_called_once()
        self.assertEqual(popped["bundleId"], "item-forge-1")
        self.assertEqual(popped["build"], 3_396_210)
        # Provenance from active_owner, not part of the bundle record.
        self.assertNotIn("_statePath", popped)

    def test_somebody_elses_bundle_is_left_alone(self) -> None:
        # No exception here: popping is only for replacing your own bundle, so
        # the caller goes on to apply and layers over this one instead.
        self.assertIsNone(self._pop(_owner(application=SERENITY_APPLICATION)))
        self.rollback.assert_not_called()

    def test_an_unowned_target_is_left_alone(self) -> None:
        self.assertIsNone(self._pop(None))
        self.rollback.assert_not_called()

    def test_a_peek_reports_without_rolling_anything_back(self) -> None:
        with mock.patch(
            "elysian_item_forge.deployment.active_owner", return_value=_owner()
        ):
            seen = active_own_bundle(Path("C:/evejs/server"), PROJECT)
        self.assertEqual(seen["bundleId"], "item-forge-1")
        self.rollback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
