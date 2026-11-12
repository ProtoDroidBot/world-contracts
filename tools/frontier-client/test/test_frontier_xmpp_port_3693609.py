"""Read-only source evidence and small candidate fixtures; no client execution."""
import dis
import hashlib
import marshal
from pathlib import Path
import sys
import tempfile
import unittest
import warnings
import zipfile
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_frontier_xmpp_port_3693609 as patch
import frontier_windows_client as windows
import verify_3693609_stage as independent
from test_frontier_windows_client import manifest_bytes

ROOT = Path(__file__).resolve().parents[3]
ARCHIVE = ROOT / "clientbuilds/E6C7mc-Stillness-3693609/stillness/code.ccp"
ARCHIVE_SHA256 = "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512"


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and ARCHIVE.is_file(), "Exact source archive and CPython3.12 required")
class XmppPortTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() == ARCHIVE_SHA256
        with zipfile.ZipFile(ARCHIVE) as archive:
            entries = [item for item in archive.infolist() if item.filename == patch.MEMBER]
            assert len(entries) == 1
            cls.member = archive.read(entries[0])

    def test_exact_constructor_has_only_the_fixed_5222_port_assignment(self):
        self.assertEqual(patch.prepare_member(self.member, 5222), self.member)
        root = marshal.loads(self.member[16:])
        stores = [(code.co_qualname, instruction.offset) for code in patch.walk(root)
                  for instruction in dis.get_instructions(code)
                  if instruction.opname == "STORE_ATTR" and instruction.argval == "port"]
        self.assertEqual(stores, [(patch.QUALNAME, 120)])

    def test_candidate_changes_only_one_constructor_constant_and_keeps_all_bytecode(self):
        changed = patch.prepare_member(self.member, 28605)
        self.assertEqual(changed[:16], self.member[:16])
        self.assertTrue(all(i in range(2279, 2283) for i, (old, new) in enumerate(zip(self.member, changed)) if old != new))
        self.assertEqual(len(changed), len(self.member))
        before, after = list(patch.walk(marshal.loads(self.member[16:]))), list(patch.walk(marshal.loads(changed[16:])))
        self.assertEqual(len(before), len(after))
        differences = []
        for old, new in zip(before, after):
            for attribute in ["co_code", "co_names", "co_varnames", "co_exceptiontable", "co_linetable", "co_flags", "co_argcount", "co_filename"]:
                self.assertEqual(getattr(old, attribute), getattr(new, attribute))
            old_values = [value for value in old.co_consts if not isinstance(value, type(old))]
            new_values = [value for value in new.co_consts if not isinstance(value, type(new))]
            if old_values != new_values:
                differences.append(old.co_qualname)
                self.assertEqual([(a, b) for a, b in zip(old_values, new_values) if a != b], [(5222, 28605)])
        self.assertEqual(differences, [patch.QUALNAME])

    def test_unknown_sources_builds_and_invalid_ports_fail_closed(self):
        for member, port, build in [(self.member + b"x", 28605, 3693609),
                                    (self.member, 28605, 3640684), (self.member, True, 3693609),
                                    (self.member, 0, 3693609), (self.member, 65536, 3693609)]:
            with self.assertRaises(ValueError):
                patch.prepare_member(member, port, build)

    def test_candidate_preserves_every_duplicate_occurrence_and_input_then_refuses_overwrite(self):
        with tempfile.TemporaryDirectory(prefix="frontier xmpp port ", dir=ROOT / "_local") as directory:
            source, output = Path(directory) / "source.ccp", Path(directory) / "candidate.ccp"
            with warnings.catch_warnings(), zipfile.ZipFile(source, "w") as archive:
                warnings.simplefilter("ignore", UserWarning)
                archive.comment = b"archive comment"
                archive.writestr("same.pyc", b"first differing duplicate")
                archive.writestr(patch.MEMBER, self.member)
                archive.writestr("same.pyc", b"second differing duplicate")
                archive.writestr("other/resource", b"unrelated bytes")
            source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
            receipt = patch.prepare_archive(source, output, 28605)
            self.assertFalse(receipt["activated"])
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), source_hash)
            with zipfile.ZipFile(source) as old, zipfile.ZipFile(output) as new:
                self.assertEqual(old.comment, new.comment)
                self.assertEqual(old.namelist(), new.namelist())
                for before, after in zip(old.infolist(), new.infolist()):
                    if before.filename != patch.MEMBER:
                        self.assertEqual(old.read(before), new.read(after))
            with self.assertRaises(ValueError):
                patch.prepare_archive(source, output, 28605)

    def test_duplicate_selected_member_is_rejected_without_publishing(self):
        with tempfile.TemporaryDirectory(prefix="frontier xmpp ambiguous ", dir=ROOT / "_local") as directory:
            source, output = Path(directory) / "source.ccp", Path(directory) / "candidate.ccp"
            with warnings.catch_warnings(), zipfile.ZipFile(source, "w") as archive:
                warnings.simplefilter("ignore", UserWarning)
                archive.writestr(patch.MEMBER, self.member)
                archive.writestr(patch.MEMBER, self.member)
            with self.assertRaises(ValueError):
                patch.prepare_archive(source, output, 28605)
            self.assertFalse(output.exists())
            self.assertEqual(sorted(path.name for path in Path(directory).iterdir()), ["source.ccp"])

    def fixture(self, root):
        source, stage = root / "retail", root / "stages/3693609"
        source.mkdir(); stage.mkdir(parents=True)
        with zipfile.ZipFile(source / "code.ccp", "w") as archive:
            archive.writestr(patch.MEMBER, self.member)
            archive.writestr("other", b"unchanged")
        (stage / "code.ccp").write_bytes((source / "code.ccp").read_bytes())
        manifest = manifest_bytes([(0, "root:\\code.ccp", bytes.fromhex(windows.sha256_file(stage / "code.ccp")))])
        (stage / "manifest.dat").write_bytes(manifest)
        marker = {"format": windows.STAGE_FORMAT, "platform": "windows", "build": 3693609,
            "stagePath": str(stage), "stagingBase": str(stage.parent), "sourceRoot": str(source),
            "sourceSync": None, "nativeBlue": "blue.pyd", "patchState": "complete",
            "manifestTrailerSha256": windows.sha256_bytes(b"signed-trailer"),
            "currentHashes": {name: windows.sha256_file(stage / name) for name in ["code.ccp", "manifest.dat"]}}
        windows.write_json_atomic(stage / windows.STAGE_MARKER_NAME, marker)
        return source, stage

    def checked(self, stage, **options):
        marker = windows.read_json(stage / windows.STAGE_MARKER_NAME)
        for name, expected in marker["currentHashes"].items():
            self.assertEqual(windows.sha256_file(stage / name), expected)
        self.assertTrue(windows.manifest_hashes_match(stage / "manifest.dat", stage,
            {"manifestTargets": ["root:\\code.ccp"]}))
        result = windows.verify_xmpp_port_adapter(stage, marker)
        return {"valid": True, "xmppPort": result["port"], "xmppPortAdapter": result}

    def test_owned_stage_transaction_backup_manifest_receipt_idempotence_and_restore_5222(self):
        with tempfile.TemporaryDirectory(prefix="xmpp stage transaction ", dir=ROOT / "_local") as directory:
            source, stage = self.fixture(Path(directory))
            source_hash = windows.sha256_file(source / "code.ccp")
            with mock.patch.object(windows, "assert_xmpp_stage_stopped") as stopped, \
                    mock.patch.object(windows, "check_stage", side_effect=self.checked), \
                    mock.patch.object(windows, "resolve_profile", return_value=(Path("fixture"), {"manifestTargets": ["root:\\code.ccp"]})):
                receipt = windows.configure_xmpp_port(stage, 28605)
                self.assertEqual(receipt["xmppPort"], 28605)
                marker = windows.read_json(stage / windows.STAGE_MARKER_NAME)
                backup = Path(marker["xmppPortAdapter"]["backup"])
                self.assertEqual((backup / "code.ccp").read_bytes(), (source / "code.ccp").read_bytes())
                proof = independent.verify_optional_xmpp_port(source / "code.ccp", stage / "code.ccp", stage, marker)
                self.assertTrue(proof["singleConstantRewriteVerified"])
                self.assertEqual(proof["backupFilesVerified"], 3)
                old_marker = (stage / windows.STAGE_MARKER_NAME).read_bytes()
                windows.configure_xmpp_port(stage, 28605)
                self.assertEqual((stage / windows.STAGE_MARKER_NAME).read_bytes(), old_marker)
                self.assertEqual(windows.configure_xmpp_port(stage, 5222)["xmppPort"], 5222)
                self.assertEqual(patch.read_member(stage / "code.ccp"), self.member)
                self.assertGreaterEqual(stopped.call_count, 5)
            self.assertEqual(windows.sha256_file(source / "code.ccp"), source_hash)

    def test_failed_manifest_or_final_check_restores_all_three_stage_files(self):
        for failure in ["manifest", "check"]:
            with self.subTest(failure=failure), tempfile.TemporaryDirectory(prefix="xmpp stage rollback ", dir=ROOT / "_local") as directory:
                _, stage = self.fixture(Path(directory))
                names = ["code.ccp", "manifest.dat", windows.STAGE_MARKER_NAME]
                before = {name: (stage / name).read_bytes() for name in names}
                calls = []
                def checked(stage, **options):
                    calls.append(True)
                    if failure == "check" and len(calls) > 1:
                        raise windows.FrontierWindowsError("injected final check failure")
                    return self.checked(stage, **options)
                with mock.patch.object(windows, "assert_xmpp_stage_stopped"), \
                        mock.patch.object(windows, "check_stage", side_effect=checked), \
                        mock.patch.object(windows, "resolve_profile", return_value=(Path("fixture"), {"manifestTargets": ["root:\\code.ccp"]})):
                    if failure == "manifest":
                        with mock.patch.object(windows, "refresh_manifest_atomic", side_effect=RuntimeError("injected refresh failure")):
                            with self.assertRaisesRegex(windows.FrontierWindowsError, "rolled back"):
                                windows.configure_xmpp_port(stage, 28605)
                    else:
                        with self.assertRaisesRegex(windows.FrontierWindowsError, "rolled back"):
                            windows.configure_xmpp_port(stage, 28605)
                self.assertEqual({name: (stage / name).read_bytes() for name in names}, before)

    def test_running_client_and_unknown_build_refuse_before_backups_or_mutation(self):
        with tempfile.TemporaryDirectory(prefix="xmpp stage stopped guard ", dir=ROOT / "_local") as directory:
            _, stage = self.fixture(Path(directory))
            before = (stage / windows.STAGE_MARKER_NAME).read_bytes()
            with mock.patch.object(windows, "assert_xmpp_stage_stopped", side_effect=windows.FrontierWindowsError("running")):
                with self.assertRaisesRegex(windows.FrontierWindowsError, "running"):
                    windows.configure_xmpp_port(stage, 28605)
            self.assertFalse((stage / ".evejs-backups").exists())
            self.assertEqual((stage / windows.STAGE_MARKER_NAME).read_bytes(), before)
            marker = windows.read_json(stage / windows.STAGE_MARKER_NAME)
            marker["build"] = 3640684
            with mock.patch.object(windows, "load_stage", return_value=(stage / windows.STAGE_MARKER_NAME, marker)):
                with self.assertRaisesRegex(windows.FrontierWindowsError, "exact3693609"):
                    windows.configure_xmpp_port(stage, 28605)

    def test_concurrent_precommit_change_is_not_overwritten_by_rollback(self):
        with tempfile.TemporaryDirectory(prefix="xmpp stage concurrent ", dir=ROOT / "_local") as directory:
            _, stage = self.fixture(Path(directory))
            marker_before = (stage / windows.STAGE_MARKER_NAME).read_bytes()
            changed = (stage / "code.ccp").read_bytes() + b"external concurrent edit"
            calls = []
            def stopped(_):
                calls.append(True)
                if len(calls) == 2:
                    (stage / "code.ccp").write_bytes(changed)
            with mock.patch.object(windows, "assert_xmpp_stage_stopped", side_effect=stopped), \
                    mock.patch.object(windows, "check_stage", side_effect=self.checked):
                with self.assertRaisesRegex(windows.FrontierWindowsError, "stopped before stage writes"):
                    windows.configure_xmpp_port(stage, 28605)
            self.assertEqual((stage / "code.ccp").read_bytes(), changed)
            self.assertEqual((stage / windows.STAGE_MARKER_NAME).read_bytes(), marker_before)

    def test_independent_verifier_rejects_unreceipted_or_extra_member_edits(self):
        with tempfile.TemporaryDirectory(prefix="xmpp independent guard ", dir=ROOT / "_local") as directory:
            source, stage = self.fixture(Path(directory))
            with mock.patch.object(windows, "assert_xmpp_stage_stopped"), \
                    mock.patch.object(windows, "check_stage", side_effect=self.checked), \
                    mock.patch.object(windows, "resolve_profile", return_value=(Path("fixture"), {"manifestTargets": ["root:\\code.ccp"]})):
                windows.configure_xmpp_port(stage, 28605)
            marker = windows.read_json(stage / windows.STAGE_MARKER_NAME)
            with self.assertRaisesRegex(RuntimeError, "Unrelated archive"):
                independent.compare_archive_occurrences(source / "code.ccp", stage / "code.ccp", ())
            marker["xmppPortAdapter"]["port"] = 28606
            with self.assertRaisesRegex(RuntimeError, "one audited constant"):
                independent.verify_optional_xmpp_port(source / "code.ccp", stage / "code.ccp", stage, marker)

    @unittest.skipUnless(sys.platform == "win32", "Windows process boundary")
    def test_real_process_guard_accepts_no_matching_fixture_and_reports_child_exit(self):
        # Queries native process metadata only; never launches the fixture exe.
        windows.assert_xmpp_stage_stopped(ROOT / "_local/nonexistent-xmpp-process-guard-fixture")
        with mock.patch.object(windows.subprocess, "run", return_value=SimpleNamespace(returncode=9, stderr="", stdout="")):
            with self.assertRaisesRegex(windows.FrontierWindowsError, "exit 9.*no diagnostic output"):
                windows.assert_xmpp_stage_stopped(ROOT / "_local/nonexistent-xmpp-process-guard-fixture")


if __name__ == "__main__":
    unittest.main()
