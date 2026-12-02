"""The server patches installed on their own, and taken back off again.

The rules normally ride inside a Serenity bundle. This is the other way round:
no ships, no market rows, no client resources -- just the server sources, under
an ownership record of their own so the layer can be removed the same way
everything else in the suite is.

Nothing here is mocked except the shared runtime root, so the record and the
baseline land in a temporary directory rather than the machine's, and the
running-process probe, which shells out to PowerShell and has nothing to say
about a scratch directory.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from elysian_fsd import ownership, transaction

from serenity_importer import deployment, fitting_runtime, server_patches

from test_fitting_runtime import (
    DRONE_DOGMA_SOURCE,
    STOCK_SOURCE,
    STRUCTURE_STATE_SOURCE,
)


ITEM_FORGE = "Elysian Item Forge"


class ServerPatchLayerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="serenity-patch-layer-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        runtime = self.root / "runtime"
        for module in (ownership, transaction):
            patch = mock.patch.object(module, "SHARED_RUNTIME_ROOT", runtime)
            patch.start()
            self.addCleanup(patch.stop)
        # A developer machine with a real EveJS tree has this set, which would
        # point the public-layout check away from the repository below.
        environment = mock.patch.dict(os.environ, {}, clear=False)
        environment.start()
        os.environ.pop("EVEJS_GAMESTORE_DATA_DIR", None)
        self.addCleanup(environment.stop)
        processes = mock.patch.object(
            server_patches, "running_target_processes", return_value=[]
        )
        processes.start()
        self.addCleanup(processes.stop)

        self.repository = self.root / "evejs"
        self.server_root = self.repository / "server"
        self.server_root.mkdir(parents=True)
        self.fitting = fitting_runtime.fitting_module_path(self.server_root)
        self.fitting.parent.mkdir(parents=True, exist_ok=True)
        self.fitting.write_bytes(STOCK_SOURCE)
        self.drone = fitting_runtime.drone_dogma_path(self.server_root)
        self.drone.parent.mkdir(parents=True, exist_ok=True)
        self.drone.write_bytes(DRONE_DOGMA_SOURCE)
        self.structure = fitting_runtime.structure_state_path(self.server_root)
        self.structure.parent.mkdir(parents=True, exist_ok=True)
        self.structure.write_bytes(STRUCTURE_STATE_SOURCE)
        # Item Forge's hook site, which this layer must not touch.
        self.item_forge_target = self.server_root / "src" / "space" / "runtime.js"
        self.item_forge_target.parent.mkdir(parents=True, exist_ok=True)
        self.item_forge_target.write_bytes(b"// item manifest hook site\n")

        self.key = ownership.target_key(self.server_root)
        self.state_path = (
            ownership.installation_dir(self.key) / "active-installation.json"
        )

    def _apply(self) -> dict:
        return server_patches.apply_server_patches(
            self.repository, runtime_root=self.root / "tool-runtime"
        )

    def _state(self) -> dict:
        return json.loads(self.state_path.read_text("utf-8"))

    def _write_foreign_owner(self) -> bytes:
        transaction.atomic_write_json(
            self.state_path,
            {
                "application": ITEM_FORGE,
                "projectId": "item-forge-pack",
                "bundleId": "item-forge-bundle",
                "state": "active",
                "artifacts": [],
            },
        )
        return self.state_path.read_bytes()

    def _statuses(self) -> dict[str, str]:
        return {
            patch["key"]: patch["status"]
            for patch in fitting_runtime.fitting_runtime_status(
                self.server_root
            )
        }

    def test_the_plan_names_only_what_is_missing(self) -> None:
        plan = server_patches.plan_server_patches(self.repository)
        self.assertEqual(
            set(plan.payloads), {self.fitting, self.drone, self.structure}
        )
        self.assertEqual(plan.unchanged, [])

        # The off-grid consumer rule applied by hand, the way a fork carries
        # one of these already. The adapter declines to rebuild it at all, so
        # it drops out of the plan entirely rather than being offered.
        self.drone.write_bytes(
            fitting_runtime._patch_drone_dogma(self.drone.read_bytes())
        )
        plan = server_patches.plan_server_patches(self.repository)
        self.assertEqual(set(plan.payloads), {self.fitting, self.structure})
        self.assertEqual(plan.unchanged, [])

        # The main rules by hand: rebuilt, identical, and not offered either.
        self.fitting.write_bytes(
            fitting_runtime._patch_fitting_state(self.fitting.read_bytes())
        )
        self.structure.write_bytes(
            fitting_runtime._patch_structure_catalogue(
                self.structure.read_bytes()
            )
        )
        plan = server_patches.plan_server_patches(self.repository)
        self.assertEqual(plan.payloads, {})
        # The catalogue sweep drops out the way the off-grid hook does: the
        # adapter declines to rebuild a file that already carries the rule, so
        # it is neither offered nor reported as unchanged. Only the fitting
        # module is rebuilt unconditionally and so can land in `unchanged`.
        self.assertEqual(plan.unchanged, [self.fitting])

    def test_apply_installs_the_rules_and_records_ownership(self) -> None:
        report = self._apply()

        self.assertTrue(report["applied"])
        self.assertEqual(
            self._statuses(),
            {
                "turret-fitting": "Applied",
                "stellian-drone-cap": "Applied",
                "off-grid-drone-cap": "Applied",
                "structure-catalogue": "Applied",
                "fit-slot-range": "Applied",
            },
        )
        state = self._state()
        self.assertEqual(state["state"], "active")
        self.assertEqual(state["application"], deployment.APPLICATION)
        self.assertEqual(
            state["projectId"], server_patches.SERVER_PATCH_PROJECT_ID
        )
        self.assertEqual(len(state["artifacts"]), 3)
        self.assertIsNone(state["parentInstallation"])

    def test_it_installs_no_item_forge_payload(self) -> None:
        before = self.item_forge_target.read_bytes()
        self._apply()
        self.assertEqual(self.item_forge_target.read_bytes(), before)

    def test_rollback_restores_the_source_byte_for_byte(self) -> None:
        self._apply()
        report = server_patches.rollback_server_patches(self.repository)

        self.assertTrue(report["passed"])
        self.assertEqual(self.fitting.read_bytes(), STOCK_SOURCE)
        self.assertEqual(self.drone.read_bytes(), DRONE_DOGMA_SOURCE)
        self.assertEqual(self.structure.read_bytes(), STRUCTURE_STATE_SOURCE)
        self.assertFalse(self.state_path.exists())
        self.assertEqual(
            list(ownership.installation_dir(self.key).glob("baseline-*.zip")),
            [],
        )

    def test_it_layers_over_another_tool_and_hands_ownership_back(self) -> None:
        parent_bytes = self._write_foreign_owner()

        self._apply()
        self.assertEqual(
            self._state()["parentInstallation"]["application"], ITEM_FORGE
        )

        server_patches.rollback_server_patches(self.repository)
        self.assertEqual(self.state_path.read_bytes(), parent_bytes)
        self.assertEqual(self.fitting.read_bytes(), STOCK_SOURCE)

    def test_a_target_with_nothing_missing_is_not_owned(self) -> None:
        """The one outcome worse than doing nothing is owning a target for it."""

        self.fitting.write_bytes(
            fitting_runtime._patch_fitting_state(self.fitting.read_bytes())
        )
        self.drone.write_bytes(
            fitting_runtime._patch_drone_dogma(self.drone.read_bytes())
        )
        self.structure.write_bytes(
            fitting_runtime._patch_structure_catalogue(
                self.structure.read_bytes()
            )
        )
        patched = self.fitting.read_bytes()

        report = self._apply()
        self.assertFalse(report["applied"])
        self.assertIn("already present", report["reason"])
        self.assertFalse(self.state_path.exists())
        self.assertEqual(self.fitting.read_bytes(), patched)

    def test_a_second_apply_over_a_complete_layer_changes_nothing(self) -> None:
        """Nothing missing means nothing to replace, so nothing is taken apart.

        The layer is only popped when the pop buys something. Rebuilding a
        target that already carries every patch, to put it back exactly as it
        was, is churn with a failure mode and no upside.
        """
        self._apply()
        first = self._state()

        report = self._apply()
        self.assertFalse(report["applied"])
        self.assertIsNone(report["replacedBundleID"])
        self.assertEqual(self._state(), first)

    def test_an_apply_that_adds_a_patch_replaces_the_layer_in_place(
        self,
    ) -> None:
        """The upgrade path: a tool that learns a patch after someone applied.

        Simulated the way it actually happens — the layer goes on while the
        adapter cannot see `structureState.js` at all, and the file appears
        afterwards. Before the replacement rule this raised "a project cannot
        layer over itself" and left the operator with a row reading *Not
        applied yet* beside a button that only offered to remove things.
        """
        self.structure.unlink()
        first = self._apply()
        self.assertTrue(first["applied"])
        self.assertEqual(len(self._state()["artifacts"]), 2)

        # The tool learns about the file the earlier version never read.
        self.structure.write_bytes(STRUCTURE_STATE_SOURCE)

        second = self._apply()
        self.assertTrue(second["applied"])
        self.assertEqual(second["replacedBundleID"], first["bundleID"])
        self.assertNotEqual(second["bundleID"], first["bundleID"])
        # One layer, not two: the old record is gone rather than buried, and
        # the new baseline covers all three files from one pre-patch state.
        state = self._state()
        self.assertEqual(len(state["artifacts"]), 3)
        self.assertIsNone(state["parentInstallation"])
        self.assertEqual(
            self._statuses(),
            {
                "turret-fitting": "Applied",
                "stellian-drone-cap": "Applied",
                "off-grid-drone-cap": "Applied",
                "structure-catalogue": "Applied",
                "fit-slot-range": "Applied",
            },
        )
        # Exactly one baseline: the popped layer's was consumed by its own
        # rollback, not left stranded under the new one.
        self.assertEqual(
            len(list(ownership.installation_dir(self.key).glob("baseline-*.zip"))),
            1,
        )

        # And the replacement comes apart in one step, all the way to stock.
        self.assertTrue(
            server_patches.rollback_server_patches(self.repository)["passed"]
        )
        self.assertEqual(self.fitting.read_bytes(), STOCK_SOURCE)
        self.assertEqual(self.drone.read_bytes(), DRONE_DOGMA_SOURCE)
        self.assertEqual(self.structure.read_bytes(), STRUCTURE_STATE_SOURCE)
        self.assertFalse(self.state_path.exists())

    def test_a_replacement_keeps_the_layer_underneath(self) -> None:
        """Replacing this layer must not disturb whoever it was sitting on."""
        parent_bytes = self._write_foreign_owner()
        self.structure.unlink()
        self._apply()
        self.structure.write_bytes(STRUCTURE_STATE_SOURCE)

        report = self._apply()
        self.assertTrue(report["applied"])
        self.assertEqual(
            self._state()["parentInstallation"]["application"], ITEM_FORGE
        )

        server_patches.rollback_server_patches(self.repository)
        self.assertEqual(self.state_path.read_bytes(), parent_bytes)
        self.assertEqual(self.fitting.read_bytes(), STOCK_SOURCE)

    def test_a_foreign_owner_is_never_popped(self) -> None:
        """The replacement rule reads its own project and only its own."""
        self._write_foreign_owner()
        self.structure.unlink()
        self.assertIsNone(
            server_patches._pop_own_active_layer(self.repository)
        )
        self.assertEqual(self._state()["application"], ITEM_FORGE)

    def test_a_server_no_rule_can_be_built_for_reports_why(self) -> None:
        self.fitting.write_bytes(
            STOCK_SOURCE.replace(b"DOGMA_OP_MOD_ADD\n", b"DOGMA_OP_NOPE\n")
        )
        report = self._apply()

        self.assertFalse(report["applied"])
        self.assertEqual(len(report["warnings"]), 1)
        self.assertIn("full powergrid", report["warnings"][0])
        self.assertFalse(self.state_path.exists())

    def test_a_file_edited_since_the_apply_refuses_to_roll_back(self) -> None:
        self._apply()
        self.drone.write_bytes(b"// content from a newer EveJS\n")

        with self.assertRaises(deployment.DeploymentBlockedError) as raised:
            server_patches.rollback_server_patches(self.repository)
        self.assertIn("upgraded EveJS", str(raised.exception))
        self.assertEqual(
            self.drone.read_bytes(), b"// content from a newer EveJS\n"
        )
        self.assertEqual(self._state()["state"], "active")

    def test_the_patch_rollback_refuses_a_record_it_did_not_write(
        self,
    ) -> None:
        self._write_foreign_owner()
        with self.assertRaises(deployment.DeploymentBlockedError) as raised:
            server_patches.rollback_server_patches(self.repository)
        self.assertIn(ITEM_FORGE, str(raised.exception))

    def test_the_import_rollback_refuses_the_patch_record(self) -> None:
        """Same application, different project: the two paths are not one path.

        A full-import rollback reading this record would look for a client
        index and a market plan that a patch layer never had, and fail
        somewhere far less informative than here.
        """

        self._apply()
        with self.assertRaises(deployment.DeploymentBlockedError) as raised:
            deployment.rollback_active_bundle(self.repository)
        self.assertIn("server-patch layer", str(raised.exception))
        # Refused before anything moved.
        self.assertEqual(self._state()["state"], "active")
        self.assertEqual(self._statuses()["turret-fitting"], "Applied")

    def test_the_import_verification_refuses_the_patch_record(self) -> None:
        self._apply()
        with self.assertRaises(deployment.DeploymentBlockedError):
            deployment.verify_active_installation(self.repository)


if __name__ == "__main__":
    unittest.main()
