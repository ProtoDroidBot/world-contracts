"""The suite-wide layering policy, and a stack that actually unwinds.

Ownership used to be a hand-written allowlist of application-name pairs, written
out three times: FSD refused every owner outright, Item Forge accepted only a
Serenity import underneath, Serenity accepted only an Item Forge pack. One
policy replaces all three, and the rule it enforces is about the unwind rather
than about who wrote what — anything may sit on anything, last in is first out.

The second half of this file is the part that had never been run. Layering was
only ever exercised one deep and between two fixed tools, so "arbitrary depth
would unwind correctly" was an argument, not a result. These build a three-layer
stack on a scratch target and take it apart again, checking at every step that
the record underneath comes back byte for byte.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from elysian_fsd import ownership
from elysian_fsd import transaction
from elysian_fsd.bundle import BundleArtifact, BundleManifest
from elysian_fsd.deployment import (
    APPLICATION_NAME,
    FsdDeploymentBlocked,
    PreparedFsdBundle,
    apply_prepared_fsd_bundle,
    rollback_active_fsd_bundle,
)
from elysian_fsd.hashing import sha256_file
from elysian_fsd.ownership import (
    OwnershipBlockedError,
    parent_installation_record,
    parent_was_restored,
    resolve_parent_installation,
)
from elysian_fsd.transaction import StagedArtifact

STATE_TARGET = Path("C:/suite/installations/abc/active-installation.json")
SERENITY = "Elysian Serenity Importer"
ITEM_FORGE = "Elysian Item Forge"


def _owner(**overrides):
    owner = {
        "application": SERENITY,
        "state": "active",
        "bundleId": "serenity-1",
        "projectId": "serenity-import",
        "_statePath": str(STATE_TARGET),
    }
    owner.update(overrides)
    return owner


def _resolve(owner, application=APPLICATION_NAME, project_id="fsd-project"):
    return resolve_parent_installation(
        owner, STATE_TARGET, application=application, project_id=project_id
    )


class PolicyTests(unittest.TestCase):
    def test_an_unowned_target_has_no_parent(self) -> None:
        self.assertIsNone(_resolve(None))

    def test_anything_may_layer_over_anything(self) -> None:
        # The three pairs that used to be hardcoded, plus the six that were not.
        applications = [APPLICATION_NAME, ITEM_FORGE, SERENITY]
        for under in applications:
            for over in applications:
                with self.subTest(over=over, under=under):
                    parent = _resolve(
                        _owner(application=under, projectId="beneath"),
                        application=over,
                        project_id="above",
                    )
                    self.assertEqual(parent["application"], under)

    def test_fsd_may_now_layer_at_all(self) -> None:
        # The narrowest statement of the change: FSD refused every owner.
        self.assertIsNotNone(_resolve(_owner(), application=APPLICATION_NAME))

    def test_the_provenance_key_is_not_carried_into_the_record(self) -> None:
        # _statePath is bookkeeping active_owner adds, not bundle state.
        self.assertNotIn("_statePath", _resolve(_owner()))

    def test_the_parent_record_is_a_copy(self) -> None:
        owner = _owner(artifacts=[{"targetPath": "x"}])
        parent = _resolve(owner)
        parent["artifacts"][0]["targetPath"] = "mutated"
        self.assertEqual(owner["artifacts"][0]["targetPath"], "x")

    def test_a_project_may_not_layer_over_itself(self) -> None:
        # A replacement, not a layer: both builds write the same files, so the
        # lower baseline would be stranded under the upper one.
        with self.assertRaises(OwnershipBlockedError) as raised:
            _resolve(_owner(application=APPLICATION_NAME, projectId="mine"),
                     project_id="mine")
        self.assertIn("cannot layer over", str(raised.exception))

    def test_the_same_project_id_under_a_different_tool_still_layers(self) -> None:
        parent = _resolve(
            _owner(application=SERENITY, projectId="mine"), project_id="mine"
        )
        self.assertEqual(parent["application"], SERENITY)

    def test_an_unfinished_operation_blocks(self) -> None:
        for state in ("applying", "rolling-back", None):
            with self.subTest(state=state):
                with self.assertRaises(OwnershipBlockedError):
                    _resolve(_owner(state=state))

    def test_only_the_shared_record_can_be_layered_over(self) -> None:
        # active_owner also reads ElysianRegion's own runtime directory, and a
        # record there is not the file a baseline captures and restores.
        with self.assertRaises(OwnershipBlockedError):
            _resolve(_owner(_statePath="C:/repo/tools/ElysianRegion/V2/x.json"))

    def test_the_refusal_names_the_owner(self) -> None:
        with self.assertRaises(OwnershipBlockedError) as raised:
            _resolve(_owner(state="applying"))
        self.assertIn(SERENITY, str(raised.exception))

    def test_an_owner_with_no_application_still_gets_a_readable_refusal(self) -> None:
        owner = {"state": "applying", "_statePath": str(STATE_TARGET)}
        with self.assertRaises(OwnershipBlockedError) as raised:
            _resolve(owner)
        self.assertIn("another Elysian bundle", str(raised.exception))


class ParentRecordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="elysian-parent-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.state = self.root / "active-installation.json"

    def test_an_unlayered_bundle_records_no_parent(self) -> None:
        self.assertIsNone(parent_installation_record(None, self.state))

    def test_the_record_digests_the_parent_as_it_stands_now(self) -> None:
        self.state.write_text('{"application": "x"}', encoding="utf-8")
        record = parent_installation_record(_owner(), self.state)
        self.assertEqual(record["application"], SERENITY)
        self.assertEqual(record["bundleId"], "serenity-1")
        self.assertEqual(record["stateSha256"], sha256_file(self.state))

    def test_an_unlayered_rollback_wants_the_record_gone(self) -> None:
        state = {"parentInstallation": None}
        self.assertTrue(parent_was_restored(state, self.state))
        self.state.write_text("{}", encoding="utf-8")
        self.assertFalse(parent_was_restored(state, self.state))

    def test_a_layered_rollback_wants_the_parent_back_byte_for_byte(self) -> None:
        self.state.write_text('{"application": "parent"}', encoding="utf-8")
        state = {"parentInstallation": parent_installation_record(_owner(), self.state)}
        self.assertTrue(parent_was_restored(state, self.state))
        self.state.write_text('{"application": "parent" }', encoding="utf-8")
        self.assertFalse(parent_was_restored(state, self.state))
        self.state.unlink()
        self.assertFalse(parent_was_restored(state, self.state))


class StackTests(unittest.TestCase):
    """Apply and unwind a real stack of FSD bundles on a scratch target.

    Nothing here mocks the deployment: bundles are staged on disk, applied
    through the transaction journal, and rolled back through their baselines.
    Only the shared runtime root is redirected, so the installation record and
    the baseline archives land in a temporary directory instead of the machine's.
    """

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="elysian-stack-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        runtime = self.root / "runtime"
        for module in (ownership, transaction):
            patch = mock.patch.object(module, "SHARED_RUNTIME_ROOT", runtime)
            patch.start()
            self.addCleanup(patch.stop)
        self.server_root = self.root / "evejs" / "server"
        self.server_root.mkdir(parents=True)
        self.key = ownership.target_key(self.server_root)
        self.state_path = ownership.installation_dir(self.key) / "active-installation.json"
        self.target = self.server_root / "shared-table.bin"
        self.target.write_bytes(b"original client content")
        self.original = self.target.read_bytes()

    def _bundle(self, project_id: str, payload: bytes) -> PreparedFsdBundle:
        """Stage a one-artifact bundle over whatever the target holds now."""
        staging = self.root / "bundles" / uuid.uuid4().hex
        staging.mkdir(parents=True)
        staged = staging / "shared-table.bin"
        staged.write_bytes(payload)
        artifact = StagedArtifact(
            "server-table:shared",
            self.target,
            staged,
            sha256_file(staged),
            "server",
        )
        manifest = BundleManifest(
            bundle_id=uuid.uuid4().hex,
            application=APPLICATION_NAME,
            project_id=project_id,
            target_key=self.key,
            build=3_396_210,
            build_fingerprints={},
            allocated_ids={},
            dependencies=[],
            artifacts=[
                BundleArtifact(
                    "server-table:shared",
                    str(self.target),
                    "server",
                    sha256_file(self.target),
                    sha256_file(staged),
                )
            ],
        )
        return PreparedFsdBundle(
            staging, manifest, [artifact], staging / "manifest.json"
        )

    def _write_foreign_owner(self, application: str, project_id: str) -> None:
        """A record from a tool this test does not run, applied by hand."""
        transaction.atomic_write_json(
            self.state_path,
            {
                "application": application,
                "projectId": project_id,
                "bundleId": f"{project_id}-bundle",
                "state": "active",
                "artifacts": [],
            },
        )

    def _state(self) -> dict:
        return json.loads(self.state_path.read_text("utf-8"))

    def test_a_root_layer_applies_and_rolls_back_to_nothing(self) -> None:
        bundle = self._bundle("project-a", b"layer a")
        apply_prepared_fsd_bundle(bundle, server_root=self.server_root)
        self.assertEqual(self.target.read_bytes(), b"layer a")
        self.assertIsNone(self._state()["parentInstallation"])

        rollback_active_fsd_bundle(server_root=self.server_root)
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertFalse(self.state_path.exists())

    def test_rollback_reports_each_target_with_count_and_total(self) -> None:
        bundle = self._bundle("project-a", b"layer a")
        apply_prepared_fsd_bundle(bundle, server_root=self.server_root)
        events: list[tuple[str, int, int]] = []

        rollback_active_fsd_bundle(
            server_root=self.server_root,
            progress_detail=lambda phase, current, total: events.append(
                (phase, current, total)
            ),
        )

        rollback_events = [
            event for event in events if event[0].startswith("Rolling back ")
        ]
        self.assertEqual(
            [(current, total) for _phase, current, total in rollback_events],
            [(1, 2), (2, 2)],
        )
        self.assertIn("server-table:shared", rollback_events[0][0])
        self.assertIn("merge installation state", rollback_events[1][0])

    def test_fsd_layers_over_another_tool_and_hands_ownership_back(self) -> None:
        # The case FSD refused outright: an owner it did not write.
        self._write_foreign_owner(SERENITY, "serenity-import")
        parent_bytes = self.state_path.read_bytes()

        bundle = self._bundle("project-a", b"layer a")
        apply_prepared_fsd_bundle(bundle, server_root=self.server_root)
        state = self._state()
        self.assertEqual(state["application"], APPLICATION_NAME)
        self.assertEqual(state["parentInstallation"]["application"], SERENITY)

        rollback_active_fsd_bundle(server_root=self.server_root)
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.state_path.read_bytes(), parent_bytes)

    def test_three_layers_unwind_in_reverse(self) -> None:
        self._write_foreign_owner(ITEM_FORGE, "item-forge-pack")
        bottom = self.state_path.read_bytes()

        first = self._bundle("project-a", b"layer a")
        apply_prepared_fsd_bundle(first, server_root=self.server_root)
        middle_target = self.target.read_bytes()
        middle_state = self.state_path.read_bytes()

        # Built against the target as the layer below left it, which is what a
        # real second bundle would have compiled from.
        second = self._bundle("project-b", b"layer b")
        apply_prepared_fsd_bundle(second, server_root=self.server_root)
        self.assertEqual(self.target.read_bytes(), b"layer b")
        self.assertEqual(
            self._state()["parentInstallation"]["projectId"], "project-a"
        )

        rollback_active_fsd_bundle(server_root=self.server_root)
        self.assertEqual(self.target.read_bytes(), middle_target)
        self.assertEqual(self.state_path.read_bytes(), middle_state)

        rollback_active_fsd_bundle(server_root=self.server_root)
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.state_path.read_bytes(), bottom)

    def test_the_bottom_layer_is_left_for_the_tool_that_applied_it(self) -> None:
        # What keeps the unwind in order: no tool rolls back a record it did
        # not write, so the stack can only come apart from the top.
        self._write_foreign_owner(SERENITY, "serenity-import")
        apply_prepared_fsd_bundle(
            self._bundle("project-a", b"layer a"), server_root=self.server_root
        )
        rollback_active_fsd_bundle(server_root=self.server_root)
        with self.assertRaises(FsdDeploymentBlocked) as raised:
            rollback_active_fsd_bundle(server_root=self.server_root)
        self.assertIn(SERENITY, str(raised.exception))

    def test_a_project_cannot_stack_on_its_own_applied_bundle(self) -> None:
        apply_prepared_fsd_bundle(
            self._bundle("project-a", b"layer a"), server_root=self.server_root
        )
        with self.assertRaises(FsdDeploymentBlocked):
            apply_prepared_fsd_bundle(
                self._bundle("project-a", b"layer a again"),
                server_root=self.server_root,
            )
        # The refusal changed nothing.
        self.assertEqual(self.target.read_bytes(), b"layer a")

    def test_an_unrestored_layer_keeps_the_baseline_for_somebody_to_read(
        self,
    ) -> None:
        # The archive is the only remaining copy of what the target held before
        # the apply, so the complaint must not consume it.
        self._write_foreign_owner(SERENITY, "serenity-import")
        apply_prepared_fsd_bundle(
            self._bundle("project-a", b"layer a"), server_root=self.server_root
        )
        archives = list(ownership.installation_dir(self.key).glob("baseline-*.zip"))
        self.assertEqual(len(archives), 1)

        with mock.patch(
            "elysian_fsd.deployment.parent_was_restored", return_value=False
        ):
            with self.assertRaises(FsdDeploymentBlocked) as raised:
                rollback_active_fsd_bundle(server_root=self.server_root)
        self.assertIn(str(archives[0]), str(raised.exception))
        self.assertTrue(archives[0].is_file())

    def test_a_target_edited_since_the_apply_refuses_to_roll_back(self) -> None:
        # The EveJS upgrade case. The baseline holds the content from before the
        # apply, which is now older than what is on disk, so restoring it would
        # revert whoever wrote last and report success.
        apply_prepared_fsd_bundle(
            self._bundle("project-a", b"layer a"), server_root=self.server_root
        )
        self.target.write_bytes(b"content from a newer EveJS")

        with self.assertRaises(FsdDeploymentBlocked) as raised:
            rollback_active_fsd_bundle(server_root=self.server_root)
        self.assertIn(str(self.target), str(raised.exception))
        self.assertIn("upgraded EveJS", str(raised.exception))
        # Refused before anything moved: the file and the record are untouched.
        self.assertEqual(self.target.read_bytes(), b"content from a newer EveJS")
        self.assertEqual(self._state()["application"], APPLICATION_NAME)

    def test_a_deleted_target_refuses_to_roll_back(self) -> None:
        apply_prepared_fsd_bundle(
            self._bundle("project-a", b"layer a"), server_root=self.server_root
        )
        self.target.unlink()
        with self.assertRaises(FsdDeploymentBlocked):
            rollback_active_fsd_bundle(server_root=self.server_root)

    def test_an_untouched_target_rolls_back_normally(self) -> None:
        # The guard must not refuse the ordinary case.
        apply_prepared_fsd_bundle(
            self._bundle("project-a", b"layer a"), server_root=self.server_root
        )
        rollback_active_fsd_bundle(server_root=self.server_root)
        self.assertEqual(self.target.read_bytes(), self.original)

    def test_a_layer_over_an_unfinished_operation_is_refused(self) -> None:
        self._write_foreign_owner(SERENITY, "serenity-import")
        state = self._state()
        state["state"] = "applying"
        transaction.atomic_write_json(self.state_path, state)
        untouched = self.state_path.read_bytes()

        with self.assertRaises(FsdDeploymentBlocked):
            apply_prepared_fsd_bundle(
                self._bundle("project-a", b"layer a"), server_root=self.server_root
            )
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.state_path.read_bytes(), untouched)


if __name__ == "__main__":
    unittest.main()
