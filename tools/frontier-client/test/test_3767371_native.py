from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock


HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
SPEC = importlib.util.spec_from_file_location("verify_3693609_native", HERE / "verify_3693609_native.py")
verification = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verification)
windows = verification.windows


class Native3767371Tests(unittest.TestCase):
    def test_profile_matches_exact_source_receipt_and_rejects_another_build(self):
        path, profile = windows.resolve_profile(3767371, "blue.pyd")
        receipt = json.loads((HERE.parents[1] / "docs/client-builds/E6C7mc-Stillness-3767371/source-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(profile["clientIdentity"]["build"], 3767371)
        self.assertEqual(profile["clientIdentity"]["sync"], 3767371)
        self.assertEqual(profile["source"]["sha256"], receipt["files"]["bin64/blue.pyd"]["sha256"])
        self.assertEqual(profile["source"]["size"], receipt["files"]["bin64/blue.pyd"]["bytes"])
        self.assertEqual(profile["sourceChannel"], "stillness")
        self.assertTrue(profile["isolation"]["requireCopiedResources"])
        for relative, source in profile["sourceFiles"].items():
            with self.subTest(relative=relative):
                self.assertEqual(source["sha256"], receipt["files"][relative]["sha256"])
                self.assertEqual(source["size"], receipt["files"][relative]["bytes"])
        with self.assertRaisesRegex(windows.FrontierWindowsError, "does not match staged build"):
            windows.resolve_profile(3712181, "blue.pyd", path)

    def test_evidence_from_another_build_or_source_is_rejected(self):
        profile = {"build": 3767371, "source": {"sha256": "expected"}}
        for evidence in [{"build": 3693609, "source": {"sha256": "expected"}},
                         {"build": 3767371, "source": {"sha256": "different"}}]:
            with self.subTest(evidence=evidence), \
                    mock.patch.object(windows, "inspect_blue_bytes", return_value="source"), \
                    mock.patch.object(windows, "read_json", return_value=evidence) as read:
                with self.assertRaisesRegex(windows.FrontierWindowsError, "exact profile build and source"):
                    verification.inspect_control_flow(b"", profile)
                read.assert_called_once_with(HERE.parents[1] / "docs/client-builds/E6C7mc-Stillness-3767371/native-pe-evidence.json")

    def test_unknown_build_is_rejected_before_reading_client_files(self):
        with mock.patch.object(windows, "resolve_profile") as resolve:
            with self.assertRaisesRegex(windows.FrontierWindowsError, "Unsupported exact native verification build"):
                verification.verify(Path("unused"), 3767372)
            resolve.assert_not_called()

    @unittest.skipUnless(os.environ.get("EVEJS_FRONTIER_3767371_CLIENT_ROOT"),
                         "Set EVEJS_FRONTIER_3767371_CLIENT_ROOT for real-input offline copy verification.")
    def test_real_pe_control_flow_patch_check_repeat_and_restore(self):
        report = verification.verify(Path(os.environ["EVEJS_FRONTIER_3767371_CLIENT_ROOT"]), 3767371)
        self.assertEqual(report["build"], 3767371)
        self.assertEqual(report["controlFlow"]["instructionReferencesVerified"], 19)
        self.assertEqual(report["controlFlow"]["functionBoundsAndHashesVerified"], 2)
        for key in ["copiedPairPatchCheckRestore", "idempotent", "tamperedSourceAndTargetRejected", "partialPatchRejected",
                    "onlyDeclaredPeChanges", "sourceInputsUnchanged", "sourceManifestTargetsMatch"]:
            self.assertTrue(report[key], key)
        self.assertFalse(report["sourceAuthenticodeTrustValidated"])
        self.assertFalse(report["fullClientStageValidated"])
        self.assertFalse(report["nativeLaunchValidated"])


if __name__ == "__main__":
    unittest.main()
