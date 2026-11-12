from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import unittest


HERE = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("verify_3693609_native", HERE / "verify_3693609_native.py")
verification = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verification)
windows = verification.windows


class Native3693609Tests(unittest.TestCase):
    def test_profile_has_exact_target_identity_and_independent_native_offsets(self):
        path, profile = windows.resolve_profile(3693609, "blue.pyd")
        self.assertEqual(path.name, "blue-pyd.3693609.patch.json")
        self.assertEqual(profile["source"]["sha256"], "d07af4826292d545ebc3d51a96d386eab29e78ed7d78f4e46bd5b6bbd7127797")
        self.assertEqual(profile["target"]["sha256"], "8d17dba6c0f7317e0a241eb89cb90032fda5ea847452a7b18dafd79b5f45823c")
        self.assertEqual(profile["patches"][0]["fileOffset"], 0x1c81c1)
        self.assertEqual(profile["clientIdentity"]["branch"], "//frontier/cycle-7")
        self.assertEqual(profile["sourceChannel"], "stillness")
        self.assertTrue(profile["isolation"]["requireCopiedResources"])
        self.assertEqual(profile["sourceFiles"]["code.ccp"]["sha256"], "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512")
        self.assertEqual(len(profile["sourceFiles"]), 8)
        self.assertEqual(profile["sourceFiles"]["resfileindex.txt"]["sha256"], "fd4a7510072cb403358f388d830c96f41404c764e15cf0577a5198786a4a4cc4")
        _, older = windows.resolve_profile(3640684, "blue.pyd")
        self.assertNotEqual(profile["patches"][0]["fileOffset"], older["patches"][0]["fileOffset"])
        with self.assertRaisesRegex(windows.FrontierWindowsError, "does not match staged build"):
            windows.resolve_profile(3640684, "blue.pyd", path)

    @unittest.skipUnless(os.environ.get("EVEJS_FRONTIER_3693609_CLIENT_ROOT"), "Set EVEJS_FRONTIER_3693609_CLIENT_ROOT for real-input offline copy verification.")
    def test_real_pe_control_flow_patch_check_repeat_and_restore(self):
        report = verification.verify(Path(os.environ["EVEJS_FRONTIER_3693609_CLIENT_ROOT"]))
        self.assertEqual(report["controlFlow"]["instructionReferencesVerified"], 19)
        self.assertEqual(report["controlFlow"]["functionBoundsAndHashesVerified"], 2)
        self.assertEqual(report["sourceFilesVerified"], 8)
        for key in ["copiedPairPatchCheckRestore", "idempotent", "tamperedSourceAndTargetRejected", "partialPatchRejected",
                    "onlyDeclaredPeChanges", "sourceInputsUnchanged", "sourceManifestTargetsMatch"]:
            self.assertTrue(report[key], key)
        self.assertFalse(report["sourceAuthenticodeTrustValidated"])
        self.assertFalse(report["fullClientStageValidated"])
        self.assertFalse(report["nativeLaunchValidated"])


if __name__ == "__main__":
    unittest.main()
