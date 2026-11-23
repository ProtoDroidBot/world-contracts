"""Exact identity and source-isolation policy; no client modules are executed."""

import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import frontier_windows_client as windows


class ExactStagePolicyTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="3693609-stage-policy-")
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.source = root / "retail"
        self.stage = root / "stage" / "3693609"
        self.source.mkdir()
        self.stage.mkdir(parents=True)
        self.identity = {"appname": "FRONTIER", "build": 3693609, "sync": 3693609,
                         "version": "20.04", "branch": "//frontier/cycle-7",
                         "codename": "cycle-7", "region": "ccp"}
        ini = "[main]\n" + "".join(f"{key}={value}\n" for key, value in self.identity.items())
        for root in (self.source, self.stage):
            (root / "start.ini").write_text(ini, encoding="utf-8")
            (root / "code.ccp").write_bytes(b"known-archive-fixture")
        self.marker = {"build": 3693609, "nativeBlue": "blue.pyd", "sourceRoot": str(self.source),
                       "sourceChannel": "stillness", "resFiles": {"mode": "copy"}, "patchState": "unpatched"}
        self.profile = {"clientIdentity": self.identity, "sourceChannel": "stillness", "isolation": {"requireCopiedResources": True},
                        "sourceFiles": {relative: {"size": (self.source / relative).stat().st_size,
                            "sha256": windows.sha256_file(self.source / relative)}
                            for relative in ("start.ini", "code.ccp")}}

    def test_known_distinct_copy_is_accepted_and_legacy_profile_remains_unchanged(self):
        windows.verify_profile_sources(self.stage, self.marker, self.profile)
        windows.verify_profile_sources(self.stage, {**self.marker, "resFiles": {"mode": "junction"}}, {})
        windows.verify_profile_sources(self.stage, {}, {})

    def test_wrong_branch_channel_identity_and_duplicate_ini_keys_reject(self):
        for content in (
            "[main]\nappname=FRONTIER\nbuild=3693609\nbranch=//frontier/master\n",
            "[main]\nbuild=3693609\nbuild=3693609\n",
        ):
            with self.subTest(content=content):
                (self.stage / "start.ini").write_text(content, encoding="utf-8")
                with self.assertRaises(windows.FrontierWindowsError):
                    windows.verify_profile_sources(self.stage, self.marker, self.profile)

    def test_shared_resource_cache_is_rejected(self):
        self.marker["resFiles"]["mode"] = "junction"
        with self.assertRaisesRegex(windows.FrontierWindowsError, "isolated copied"):
            windows.verify_profile_sources(self.stage, self.marker, self.profile)

    def test_wrong_channel_is_rejected(self):
        self.marker["sourceChannel"] = "utopia"
        with self.assertRaisesRegex(windows.FrontierWindowsError, "source channel"):
            windows.verify_profile_sources(self.stage, self.marker, self.profile)

    def test_modified_retail_archive_cannot_be_blessed_by_marker_hash(self):
        (self.source / "code.ccp").write_bytes(b"altered-archive-input")
        self.marker["retailHashesBefore"] = {"code.ccp": windows.sha256_file(self.source / "code.ccp")}
        with self.assertRaisesRegex(windows.FrontierWindowsError, "Official client differs"):
            windows.verify_profile_sources(self.stage, self.marker, self.profile)

    def test_mutable_completed_stage_files_can_differ_but_identity_cannot(self):
        self.marker["patchState"] = "complete"
        (self.stage / "code.ccp").write_bytes(b"patched-archive-fixture")
        windows.verify_profile_sources(self.stage, self.marker, self.profile)
        (self.stage / "start.ini").write_text("[main]\nappname=FRONTIER\nbuild=3693608\n", encoding="utf-8")
        with self.assertRaises(windows.FrontierWindowsError):
            windows.verify_profile_sources(self.stage, self.marker, self.profile)

    def test_source_hard_link_rejects_before_writing(self):
        destination = self.stage / "code.ccp"
        destination.unlink()
        os.link(self.source / "code.ccp", destination)
        before = hashlib.sha256((self.source / "code.ccp").read_bytes()).hexdigest()
        with self.assertRaisesRegex(windows.FrontierWindowsError, "shares the source file identity"):
            windows.verify_profile_sources(self.stage, self.marker, self.profile)
        self.assertEqual(windows.sha256_file(self.source / "code.ccp"), before)

    def test_3712181_named_stage_can_share_a_parent_with_the_retail_installation(self):
        stage_base = self.source.parent.resolve()
        stage = stage_base / "EF-Staging-3712181"
        stage.mkdir()
        marker = {**self.marker, "format": windows.STAGE_FORMAT, "platform": "windows",
                  "build": 3712181, "stagePath": str(stage), "stagingBase": str(stage_base)}
        marker_path = stage / windows.STAGE_MARKER_NAME
        windows.write_json_atomic(marker_path, marker)
        self.assertEqual(windows.load_stage(stage), (marker_path, marker))

        wrong_build = {**marker, "build": 3693609}
        windows.write_json_atomic(marker_path, wrong_build)
        with self.assertRaisesRegex(windows.FrontierWindowsError, "build-numbered path"):
            windows.load_stage(stage)

        overlaps_source = {**marker, "sourceRoot": str(stage)}
        windows.write_json_atomic(marker_path, overlaps_source)
        with self.assertRaisesRegex(windows.FrontierWindowsError, "overlaps staging"):
            windows.load_stage(stage)


if __name__ == "__main__":
    unittest.main()
