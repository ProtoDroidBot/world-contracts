"""The shared check that a target still holds what a bundle installed.

Every tool restores whole files from a baseline, which is only correct while the
target has not moved since the apply. Serenity has always checked; Item Forge
and FSD Workbench did not, and would have restored the older content over the
newer without saying anything. The case that made this worth fixing is an EveJS
upgrade with a layer still applied — rolling it back afterwards reverts the
upgrade's own changes to the server sources the suite patches.
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from elysian_fsd.bundle import describe_drift, drifted_targets
from elysian_fsd.hashing import sha256_file


class DriftedTargetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="elysian-drift-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.target = self.root / "runtime.js"
        self.target.write_bytes(b"what the bundle installed")

    def _state(self, **overrides):
        artifact = {
            "logicalName": "server-source:runtime",
            "targetPath": str(self.target),
            "replacementSha256": sha256_file(self.target),
        }
        artifact.update(overrides)
        return {"artifacts": [artifact]}

    def test_an_untouched_target_has_not_drifted(self) -> None:
        self.assertEqual(drifted_targets(self._state()), [])

    def test_a_bundle_with_no_artifacts_has_not_drifted(self) -> None:
        self.assertEqual(drifted_targets({}), [])

    def test_an_edited_target_has_drifted(self) -> None:
        state = self._state()
        self.target.write_bytes(b"what an upgrade wrote afterwards")
        self.assertEqual(drifted_targets(state), [self.target])

    def test_a_deleted_target_has_drifted(self) -> None:
        state = self._state()
        self.target.unlink()
        self.assertEqual(drifted_targets(state), [self.target])

    def test_an_artifact_with_no_recorded_digest_is_skipped(self) -> None:
        # Records written by older versions of these tools stay rollback-able
        # rather than becoming permanently stuck.
        self.assertEqual(drifted_targets(self._state(replacementSha256=None)), [])

    def test_a_one_byte_change_is_drift(self) -> None:
        # A whole-file restore does not care how small the edit was.
        state = self._state()
        self.target.write_bytes(b"what the bundle installed\n")
        self.assertEqual(drifted_targets(state), [self.target])

    def test_only_the_targets_that_moved_are_reported(self) -> None:
        second = self.root / "chatCommands.js"
        second.write_bytes(b"untouched")
        state = self._state()
        state["artifacts"].append(
            {
                "targetPath": str(second),
                "replacementSha256": sha256_file(second),
            }
        )
        self.target.write_bytes(b"changed")
        self.assertEqual(drifted_targets(state), [self.target])


class DriftDescriptionTests(unittest.TestCase):
    def test_every_path_is_listed_when_there_are_few(self) -> None:
        paths = [Path(f"C:/evejs/server/src/file{n}.js") for n in range(3)]
        described = describe_drift(paths)
        for path in paths:
            self.assertIn(str(path), described)
        self.assertNotIn("more", described)

    def test_a_long_list_is_summarised(self) -> None:
        paths = [Path(f"C:/evejs/server/src/file{n}.js") for n in range(9)]
        described = describe_drift(paths)
        self.assertIn(str(paths[0]), described)
        self.assertNotIn(str(paths[8]), described)
        self.assertIn("… and 4 more", described)


if __name__ == "__main__":
    unittest.main()
