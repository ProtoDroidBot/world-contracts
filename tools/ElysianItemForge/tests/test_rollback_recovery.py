"""What a rollback leaves behind when part of it does not work.

A rollback touches two stores that cannot be one transaction: the market rows
live in SQLite, the target files go through the file journal. The rows are put
back first. If the files then fail to restore, the journal returns them to their
installed state — so without a compensating step the target keeps the pack's
files and loses the market that goes with them.

The other half is about evidence. When a rollback finishes but the layer beneath
did not come back byte for byte, the baseline archive is the only remaining copy
of what the target held before the apply, and it has to survive the complaint.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from elysian_item_forge.deployment import (
    APPLICATION,
    DeploymentBlockedError,
    _rollback_locked,
)

MARKET_PLAN = {"items": [{"typeID": 4_000_101, "stationID": 60_003_760}]}
MARKET_ROLLBACK = {
    "databasePath": "C:/evejs/server/market.db",
    "typeIDs": [4_000_101],
    "tables": {},
}


class RollbackRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="elysian-rollback-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.state_path = self.root / "active-installation.json"
        self.baseline = self.root / "baseline-pack-1.zip"
        self.baseline.write_bytes(b"a baseline archive")

        self.restore_market = mock.Mock()
        self.apply_market = mock.Mock()
        self.restore_files = mock.Mock()
        patches = {
            "installation_dir": mock.Mock(return_value=self.root),
            "extract_baseline": mock.Mock(return_value=[]),
            "restore_market_baseline": self.restore_market,
            "apply_market_plan": self.apply_market,
            "restore_artifacts": self.restore_files,
            "default_market_database": mock.Mock(
                return_value=Path(MARKET_ROLLBACK["databasePath"])
            ),
        }
        for name, replacement in patches.items():
            patch = mock.patch(
                f"elysian_item_forge.deployment.{name}", replacement
            )
            patch.start()
            self.addCleanup(patch.stop)

    def _write_state(self, **overrides) -> None:
        state = {
            "application": APPLICATION,
            "bundleId": "pack-1",
            "projectId": "a-pack",
            "baselineArchive": self.baseline.name,
            "artifacts": [],
            "marketPlan": MARKET_PLAN,
            "marketRollback": MARKET_ROLLBACK,
            "parentInstallation": None,
        }
        state.update(overrides)
        self.state_path.write_text(json.dumps(state), encoding="utf-8")

    def _rollback(self) -> None:
        _rollback_locked("abc", Path("C:/evejs/server"), self.state_path)

    def test_a_clean_rollback_consumes_its_baseline(self) -> None:
        self._write_state()
        self._rollback()
        self.restore_market.assert_called_once_with(MARKET_ROLLBACK)
        self.apply_market.assert_not_called()
        self.assertFalse(self.baseline.exists())

    def test_a_failed_file_restore_puts_the_market_rows_back(self) -> None:
        self._write_state()
        self.restore_files.side_effect = RuntimeError("a target was locked")
        with self.assertRaises(RuntimeError):
            self._rollback()
        # The files are still installed, so the market has to describe them.
        self.apply_market.assert_called_once_with(
            Path(MARKET_ROLLBACK["databasePath"]), MARKET_PLAN
        )
        # Nothing was consumed: the rollback can be attempted again.
        self.assertTrue(self.baseline.exists())

    def test_nothing_is_re_applied_when_the_rows_never_moved(self) -> None:
        # A bundle with no market plan has no rows to compensate for.
        self._write_state(marketRollback=None, marketPlan=None)
        self.restore_files.side_effect = RuntimeError("a target was locked")
        with self.assertRaises(RuntimeError):
            self._rollback()
        self.restore_market.assert_not_called()
        self.apply_market.assert_not_called()

    def test_a_drifted_target_is_refused_before_anything_moves(self) -> None:
        # The guard has to run ahead of the market restore, or a refusal still
        # leaves the rows reverted under files it never touched.
        target = self.root / "runtime.js"
        target.write_bytes(b"content from a newer EveJS")
        self._write_state(
            artifacts=[
                {
                    "logicalName": "server-source:runtime",
                    "targetPath": str(target),
                    "replacementSha256": "0" * 64,
                }
            ]
        )
        with self.assertRaises(DeploymentBlockedError) as raised:
            self._rollback()
        self.assertIn(str(target), str(raised.exception))
        self.restore_market.assert_not_called()
        self.restore_files.assert_not_called()
        self.assertTrue(self.baseline.exists())

    def test_an_unrestored_parent_keeps_the_baseline_for_somebody_to_read(
        self,
    ) -> None:
        # The restore is mocked out, so the parent record never comes back and
        # the digest check fails — which is the state this is here to describe.
        self._write_state(
            parentInstallation={
                "application": "Elysian Serenity Importer",
                "bundleId": "serenity-1",
                "projectId": "serenity-import",
                "stateSha256": "0" * 64,
            }
        )
        with self.assertRaises(DeploymentBlockedError) as raised:
            self._rollback()
        self.assertIn(str(self.baseline), str(raised.exception))
        self.assertTrue(self.baseline.exists())


if __name__ == "__main__":
    unittest.main()
