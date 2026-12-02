"""Removing a layer whose ownership record lives in another EveJS folder.

An installation owns three things and only one of them can be reached from
somewhere else. Its server source and its market database are inside its own
folder; the EVE client it writes FSD into is chosen by configuration, and two
EveJS folders can be pointed at the same one. When they are, the second folder
sees the layer in the client's bytes and can see no record of it anywhere it
looks, because `active_owner` resolves a record under the folder it is running
from. The audit then reads the imported types as content the target simply
has, reports the target unowned, and offers to stack a second layer over the
first.

What is asserted here is that pointing a rollback at the owning folder moves
where the record, the baseline and the lock are read from and nothing else,
and that the default -- every existing caller, including a first install --
still resolves exactly where it always did.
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
from elysian_fsd.bundle import BundleManifest, create_baseline_archive
from elysian_fsd.hashing import sha256_bytes
from elysian_fsd.ownership import active_owner, installation_dir, target_key

from serenity_importer import deployment


APPLICATION = "Elysian Serenity Importer"
PROJECT = "serenity-3416949-native-ships"
STOCK_INDEX = b"res:/staticdata/types.fsdbinary,ab/abcd,0" * 4
LAYERED_INDEX = b"res:/staticdata/types.fsdbinary,cd/cdef,1" * 4


def _client(root: Path) -> Path:
    """A directory shaped enough like an EVE client to be normalized."""

    tq = root / "tq"
    tq.mkdir(parents=True, exist_ok=True)
    (tq / "start.ini").write_text(
        "[main]\nversion = 24.01\nbuild = 3396210\nregion = ccp\n",
        encoding="utf-8",
    )
    (tq / "resfileindex.txt").write_bytes(STOCK_INDEX)
    (root / "ResFiles").mkdir(exist_ok=True)
    return root


class RecordLocationTests(unittest.TestCase):
    """Where a record is read from, and what the default still is."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="serenity-foreign-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.runtime = self.root / "here" / "tools" / ".elysian" / "runtime"
        patch = mock.patch.object(
            ownership, "SHARED_RUNTIME_ROOT", self.runtime
        )
        patch.start()
        self.addCleanup(patch.stop)
        self.other = self.root / "there"
        self.key = target_key(self.other / "server")

    def _write_record(self, state: dict) -> Path:
        folder = installation_dir(self.key, self.other)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "active-installation.json"
        path.write_text(json.dumps(state), encoding="utf-8")
        return path

    def test_the_default_root_is_the_running_installation(self) -> None:
        """The one call shape every existing caller uses, unchanged."""

        expected = self.runtime / "installations" / self.key
        self.assertEqual(installation_dir(self.key), expected)
        self.assertEqual(installation_dir(self.key, None), expected)

    def test_a_record_in_another_folder_is_invisible_by_default(self) -> None:
        """This is the whole problem, stated as a test."""

        self._write_record({"application": APPLICATION, "state": "active"})
        self.assertIsNone(active_owner(self.key))

    def test_naming_the_folder_finds_the_record(self) -> None:
        path = self._write_record(
            {"application": APPLICATION, "state": "active"}
        )
        found = active_owner(self.key, self.other)
        self.assertIsNotNone(found)
        self.assertEqual(found["application"], APPLICATION)
        # The state path is what `resolve_parent_installation` compares
        # against, so it has to name the record actually read.
        self.assertEqual(Path(found["_statePath"]), path)

    def test_the_lock_is_taken_where_the_record_lives(self) -> None:
        """A rollback driven from here must exclude the owning folder's tools.

        They only ever take the lock beside their own record, so a lock taken
        beside this folder's record would exclude nothing.
        """

        with ownership.operation_lock(self.key, APPLICATION, self.other):
            self.assertTrue(
                (installation_dir(self.key, self.other) / ".operation.lock")
                .is_file()
            )
        self.assertFalse(
            (installation_dir(self.key) / ".operation.lock").is_file()
        )


class SharedClientGuardTests(unittest.TestCase):
    """The check that licenses reading someone else's record at all."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="serenity-guard-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.here = self.root / "here"
        self.here.mkdir()
        self.shared = _client(self.root / "shared-client")
        self.elsewhere = _client(self.root / "other-client")
        environment = mock.patch.dict(os.environ, {}, clear=False)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ["EVEJS_CLIENT_PATH"] = str(self.shared / "tq")

    def test_a_layer_on_the_shared_client_is_accepted(self) -> None:
        deployment._refuse_unshared_client(
            self.here, self.root / "there", self.shared
        )

    def test_a_layer_on_some_other_client_is_refused(self) -> None:
        with self.assertRaises(deployment.DeploymentBlockedError) as caught:
            deployment._refuse_unshared_client(
                self.here, self.root / "there", self.elsewhere
            )
        message = str(caught.exception)
        self.assertIn(str(self.elsewhere), message)
        self.assertIn(str(self.shared), message)


class ForeignRollbackTests(unittest.TestCase):
    """The rollback itself, run from a folder that holds no record."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="serenity-foreign-run-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.here = self.root / "here"
        (self.here / "server").mkdir(parents=True)
        self.there = self.root / "there"
        (self.there / "server").mkdir(parents=True)
        self.runtime = self.here / "tools" / ".elysian" / "runtime"
        for module in (ownership, transaction):
            patch = mock.patch.object(
                module, "SHARED_RUNTIME_ROOT", self.runtime
            )
            patch.start()
            self.addCleanup(patch.stop)
        processes = mock.patch.object(
            deployment, "running_target_processes", return_value=[]
        )
        processes.start()
        self.addCleanup(processes.stop)
        environment = mock.patch.dict(os.environ, {}, clear=False)
        environment.start()
        self.addCleanup(environment.stop)

        self.client = _client(self.root / "shared-client")
        os.environ["EVEJS_CLIENT_PATH"] = str(self.client / "tq")
        self.index = self.client / "tq" / "resfileindex.txt"
        self.key = target_key(self.there / "server")
        self.state_path = (
            installation_dir(self.key, self.there) / "active-installation.json"
        )

    def _apply(self, *, client_root: Path | None = None) -> None:
        """Everything an apply leaves behind, without running one.

        The baseline is captured before the target is written and includes the
        record's own path, which is the invariant the whole unwind rests on:
        restoring it is what hands ownership back to the layer underneath, and
        here there is none, so the record has to end up gone.
        """

        index = (client_root or self.client) / "tq" / "resfileindex.txt"
        manifest = BundleManifest(
            bundle_id="c9e57b82c67245f8bf8af275d0d41e59",
            application=APPLICATION,
            project_id=PROJECT,
            target_key=self.key,
            build=3396210,
            build_fingerprints={},
            allocated_ids={"serenity:type:60824": 60824},
            dependencies=[],
            artifacts=[],
        )
        # `create_baseline_archive` writes beside the record, which for an
        # apply is always the folder it runs in -- so it is pointed at the
        # owning folder here the same way that apply would have.
        with mock.patch.object(
            ownership,
            "SHARED_RUNTIME_ROOT",
            self.there / "tools" / ".elysian" / "runtime",
        ):
            create_baseline_archive(manifest, [index, self.state_path])
        index.write_bytes(LAYERED_INDEX)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(
            json.dumps(
                {
                    **manifest.to_dict(),
                    "state": "active",
                    "baselineArchive": f"baseline-{manifest.bundle_id}.zip",
                    "parentInstallation": None,
                    "marketRollback": {
                        "databasePath": str(
                            self.there / "market.sqlite"
                        ),
                        "typeIDs": [],
                        "tables": {},
                    },
                    "marketPlan": {"items": []},
                    "artifacts": [
                        {
                            "logicalName": (
                                "client-index:res:/staticdata/resfileindex"
                            ),
                            "targetPath": str(index),
                            "replacementSha256": sha256_bytes(LAYERED_INDEX),
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

    def test_the_layer_comes_off_from_the_other_folder(self) -> None:
        self._apply()
        report = deployment.rollback_active_bundle(self.here, self.there)
        self.assertTrue(report["passed"])
        self.assertTrue(report["removedFromAnotherInstallation"])
        self.assertEqual(Path(report["ownerRoot"]), self.there)
        self.assertEqual(self.index.read_bytes(), STOCK_INDEX)
        # The record and its baseline are the owning folder's, and both are
        # gone: leaving either would leave a layer nothing can remove twice.
        self.assertFalse(self.state_path.is_file())
        self.assertFalse(
            list(installation_dir(self.key, self.there).glob("baseline-*.zip"))
        )

    def test_the_same_run_without_the_folder_finds_nothing(self) -> None:
        """The default path is untouched: no record here means no rollback."""

        self._apply()
        with self.assertRaises(FileNotFoundError):
            deployment.rollback_active_bundle(self.here)

    def test_a_folder_with_no_record_names_itself_in_the_error(self) -> None:
        with self.assertRaises(FileNotFoundError) as caught:
            deployment.rollback_active_bundle(self.here, self.there)
        self.assertIn(str(self.there), str(caught.exception))

    def test_a_layer_on_an_unshared_client_is_refused(self) -> None:
        """Reaching into a target this window was never opened against."""

        other_client = _client(self.root / "other-client")
        self._apply(client_root=other_client)
        with self.assertRaises(deployment.DeploymentBlockedError):
            deployment.rollback_active_bundle(self.here, self.there)
        # Refused before anything moved, and the record still stands.
        self.assertEqual(
            (other_client / "tq" / "resfileindex.txt").read_bytes(),
            LAYERED_INDEX,
        )
        self.assertTrue(self.state_path.is_file())

    def test_another_tool_s_record_is_still_refused(self) -> None:
        """Naming the folder is not a way past `application`."""

        self._apply()
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        state["application"] = "Elysian Item Forge"
        self.state_path.write_text(json.dumps(state), encoding="utf-8")
        with self.assertRaises(deployment.DeploymentBlockedError):
            deployment.rollback_active_bundle(self.here, self.there)

    def test_the_patch_only_layer_is_still_refused(self) -> None:
        self._apply()
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        state["projectId"] = deployment.SERVER_PATCH_PROJECT_ID
        self.state_path.write_text(json.dumps(state), encoding="utf-8")
        with self.assertRaises(deployment.DeploymentBlockedError):
            deployment.rollback_active_bundle(self.here, self.there)

    def test_drift_is_still_checked_against_the_shared_client(self) -> None:
        """The rule that outranks removal: never restore over newer bytes."""

        self._apply()
        self.index.write_bytes(LAYERED_INDEX + b"\nsomeone else wrote here\n")
        with self.assertRaises(deployment.DeploymentBlockedError):
            deployment.rollback_active_bundle(self.here, self.there)


if __name__ == "__main__":
    unittest.main()
