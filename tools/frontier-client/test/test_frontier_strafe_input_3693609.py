"""Exact-source entry guard and disposable three-file stage transactions."""
import contextlib
import hashlib
import marshal
from pathlib import Path
import sys
import tempfile
import types
import unittest
import warnings
import zipfile
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_frontier_strafe_input_3693609 as patch
import prepare_frontier_xmpp_port_3693609 as xmpp
import frontier_windows_client as windows
import verify_3693609_stage as independent
from test_frontier_windows_client import manifest_bytes

ROOT = Path(__file__).resolve().parents[3]
ARCHIVE = ROOT / "clientbuilds/E6C7mc-Stillness-3693609/stillness/code.ccp"


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and ARCHIVE.is_file(), "Exact369 archive and CPython3.12 required")
class StrafeInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() == "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512"
        cls.member = patch.read_member(ARCHIVE)
        cls.xmpp_member = xmpp.read_member(ARCHIVE)

    def test_only_two_entry_bytes_change_and_original_body_flags_and_other_controls_remain(self):
        changed = patch.prepare_member(self.member)
        self.assertEqual(len(changed), len(self.member))
        self.assertEqual([i for i, (a, b) in enumerate(zip(self.member, changed)) if a != b], [32860, 32861])
        self.assertEqual(hashlib.sha256(changed).hexdigest(), "a1b3f1b9f6b130e41b8ddea84dffb2174f8ef0ac9ea6ac05d224ca2720c214c0")
        before = list(patch.walk(marshal.loads(self.member[16:])))
        after = list(patch.walk(marshal.loads(changed[16:])))
        self.assertEqual(len(before), len(after))
        for old, new in zip(before, after):
            for name in ("co_qualname", "co_flags", "co_argcount", "co_posonlyargcount", "co_kwonlyargcount", "co_names",
                         "co_varnames", "co_freevars", "co_cellvars", "co_stacksize", "co_linetable", "co_exceptiontable", "co_filename"):
                self.assertEqual(getattr(old, name), getattr(new, name))
            if old.co_qualname == patch.QUALNAME:
                self.assertEqual(old.co_code[:2], new.co_code[:2])
                self.assertEqual(old.co_code[4:], new.co_code[4:])
            else:
                self.assertEqual(old.co_code, new.co_code)
            self.assertEqual([v for v in old.co_consts if not isinstance(v, types.CodeType)],
                             [v for v in new.co_consts if not isinstance(v, types.CodeType)])
        self.assertEqual(patch.prepare_member(self.member, False), self.member)

    def test_disabled_handler_cannot_call_any_operation_while_unchanged_pitch_control_still_works(self):
        changed = patch.prepare_member(self.member)
        methods = {code.co_qualname: code for code in patch.walk(marshal.loads(changed[16:]))}
        def fail(*args):
            raise AssertionError("disabled strafe reached a client operation")
        disabled = types.FunctionType(methods[patch.QUALNAME], {"raise_if_throttled": fail})
        class UnusableServices:
            def __getattribute__(self, name):
                fail(name)
        self.assertIsNone(disabled(UnusableServices(), object()))
        calls = []
        pitch = types.FunctionType(methods["ShipNavigationIntegration._handle_pitch_rate_request"], {
            "raise_if_throttled": lambda _: None, "translate_throttle_errors": lambda _: contextlib.nullcontext()})
        instance = types.SimpleNamespace(_pitch_rate_request_throttler=object(), _request_interval=1,
            _get_remote_park=lambda: types.SimpleNamespace(CmdSetPitchRate=lambda value: calls.append(("rpc", value))),
            _get_ego_ball=lambda: types.SimpleNamespace(id=10),
            _command_interpolator=types.SimpleNamespace(park=types.SimpleNamespace(
                SetPitchRate=lambda identity, value: calls.append(("native", identity, value)))))
        pitch(instance, 0.25)
        self.assertEqual(calls, [("native", 10, 0.25), ("rpc", 0.25)])

    def test_wrong_source_build_selection_and_ambiguous_member_fail_without_candidate(self):
        for member, disabled, build in [(self.member + b"x", True, 3693609),
                (self.member, True, 3640684), (self.member, 1, 3693609)]:
            with self.assertRaises(ValueError):
                patch.prepare_member(member, disabled, build)
        with tempfile.TemporaryDirectory(prefix="strafe ambiguous ", dir=ROOT / "_local") as directory:
            source, candidate = Path(directory) / "source.ccp", Path(directory) / "candidate.ccp"
            with warnings.catch_warnings(), zipfile.ZipFile(source, "w") as archive:
                warnings.simplefilter("ignore", UserWarning)
                archive.writestr(patch.MEMBER, self.member)
                archive.writestr(patch.MEMBER, self.member)
            before = source.read_bytes()
            with self.assertRaises(ValueError):
                patch.prepare_archive(source, candidate)
            self.assertEqual(source.read_bytes(), before)
            self.assertFalse(candidate.exists())
            self.assertEqual(sorted(path.name for path in Path(directory).iterdir()), ["source.ccp"])

    def fixture(self, root):
        source, stage = root / "retail", root / "stages/3693609"
        source.mkdir(); stage.mkdir(parents=True)
        base = [(name, b"source-" + name.encode()) for name in sorted(independent.EXPECTED_MEMBERS)]
        common = [(patch.MEMBER, self.member), (xmpp.MEMBER, self.xmpp_member),
                  ("same.pyc", b"first duplicate"), ("same.pyc", b"second differing duplicate")]
        for path, rows in [(source / "code.ccp", common + base),
                           (stage / "code.ccp", common + [(name, b"patched-" + value) for name, value in base])]:
            with warnings.catch_warnings(), zipfile.ZipFile(path, "w") as archive:
                warnings.simplefilter("ignore", UserWarning)
                archive.comment = b"duplicate-preserving comment"
                for name, content in rows:
                    archive.writestr(name, content)
        (stage / "manifest.dat").write_bytes(manifest_bytes([(0, "root:\\code.ccp", bytes.fromhex(windows.sha256_file(stage / "code.ccp")))]))
        marker = {"format": windows.STAGE_FORMAT, "platform": "windows", "build": 3693609,
            "stagePath": str(stage), "stagingBase": str(stage.parent), "sourceRoot": str(source),
            "sourceSync": None, "nativeBlue": "blue.pyd", "patchState": "complete",
            "manifestTrailerSha256": windows.sha256_bytes(b"signed-trailer"),
            "currentHashes": {name: windows.sha256_file(stage / name) for name in ("code.ccp", "manifest.dat")}}
        windows.write_json_atomic(stage / windows.STAGE_MARKER_NAME, marker)
        return source, stage

    def checked(self, stage, **options):
        marker = windows.read_json(stage / windows.STAGE_MARKER_NAME)
        for name, expected in marker["currentHashes"].items():
            self.assertEqual(windows.sha256_file(stage / name), expected)
        self.assertTrue(windows.manifest_hashes_match(stage / "manifest.dat", stage, {"manifestTargets": ["root:\\code.ccp"]}))
        chat = windows.verify_xmpp_port_adapter(stage, marker)
        strafe = windows.verify_strafe_input_adapter(stage, marker)
        return {"valid": True, "xmppPort": chat["port"], "xmppPortAdapter": chat,
                "strafeInputDisabled": strafe["disabled"], "strafeInputAdapter": strafe}

    def mocks(self):
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(windows, "assert_xmpp_stage_stopped"))
        stack.enter_context(mock.patch.object(windows, "assert_strafe_stage_stopped"))
        stack.enter_context(mock.patch.object(windows, "check_stage", side_effect=self.checked))
        stack.enter_context(mock.patch.object(windows, "resolve_profile", return_value=(Path("fixture"), {"manifestTargets": ["root:\\code.ccp"]})))
        return stack

    def test_transaction_retains_four_prior_members_receipts_metadata_and_restores_source_handler(self):
        with tempfile.TemporaryDirectory(prefix="strafe stage transaction ", dir=ROOT / "_local") as directory:
            source, stage = self.fixture(Path(directory))
            source_hash = windows.sha256_file(source / "code.ccp")
            with self.mocks():
                windows.configure_xmpp_port(stage, 28605)
                before_chat = windows.read_json(stage / windows.STAGE_MARKER_NAME)["xmppPortAdapter"]
                result = windows.configure_strafe_input(stage, True)
                self.assertTrue(result["strafeInputDisabled"])
                marker = windows.read_json(stage / windows.STAGE_MARKER_NAME)
                self.assertEqual(marker["xmppPortAdapter"], before_chat)
                proof = independent.verify_optional_strafe_input(source / "code.ccp", stage / "code.ccp", stage, marker)
                self.assertTrue(proof["singleEntryGuardVerified"])
                self.assertTrue(proof["originalBodyRetained"])
                expected = independent.EXPECTED_MEMBERS | {xmpp.MEMBER, patch.MEMBER}
                changed = independent.compare_archive_occurrences(source / "code.ccp", stage / "code.ccp", expected)
                self.assertEqual(len(changed["changed"]), 5)
                old_marker = (stage / windows.STAGE_MARKER_NAME).read_bytes()
                windows.configure_strafe_input(stage, True)
                self.assertEqual((stage / windows.STAGE_MARKER_NAME).read_bytes(), old_marker)
                self.assertFalse(windows.configure_strafe_input(stage, False)["strafeInputDisabled"])
                self.assertEqual(patch.read_member(stage / "code.ccp"), self.member)
                self.assertEqual(windows.read_json(stage / windows.STAGE_MARKER_NAME)["xmppPortAdapter"], before_chat)
                independent.compare_archive_occurrences(source / "code.ccp", stage / "code.ccp",
                                                        independent.EXPECTED_MEMBERS | {xmpp.MEMBER})
            self.assertEqual(windows.sha256_file(source / "code.ccp"), source_hash)

    def test_manifest_or_final_check_failure_rolls_back_exactly_three_stage_files(self):
        for failure in ("manifest", "check"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory(prefix="strafe rollback ", dir=ROOT / "_local") as directory:
                _, stage = self.fixture(Path(directory))
                names = ("code.ccp", "manifest.dat", windows.STAGE_MARKER_NAME)
                before = {name: (stage / name).read_bytes() for name in names}
                calls = []
                def checked(stage, **options):
                    calls.append(True)
                    if failure == "check" and len(calls) > 1:
                        raise windows.FrontierWindowsError("injected final check failure")
                    return self.checked(stage, **options)
                with self.mocks(), mock.patch.object(windows, "check_stage", side_effect=checked):
                    if failure == "manifest":
                        with mock.patch.object(windows, "refresh_manifest_atomic", side_effect=RuntimeError("injected refresh failure")):
                            with self.assertRaisesRegex(windows.FrontierWindowsError, "rolled back"):
                                windows.configure_strafe_input(stage)
                    else:
                        with self.assertRaisesRegex(windows.FrontierWindowsError, "rolled back"):
                            windows.configure_strafe_input(stage)
                self.assertEqual({name: (stage / name).read_bytes() for name in names}, before)

    def test_running_client_and_receipt_tampering_fail_closed(self):
        with tempfile.TemporaryDirectory(prefix="strafe guard ", dir=ROOT / "_local") as directory:
            source, stage = self.fixture(Path(directory))
            before = (stage / windows.STAGE_MARKER_NAME).read_bytes()
            with mock.patch.object(windows, "assert_strafe_stage_stopped", side_effect=windows.FrontierWindowsError("running")):
                with self.assertRaisesRegex(windows.FrontierWindowsError, "running"):
                    windows.configure_strafe_input(stage)
            self.assertFalse((stage / ".evejs-backups").exists())
            self.assertEqual((stage / windows.STAGE_MARKER_NAME).read_bytes(), before)
            with self.mocks():
                windows.configure_strafe_input(stage)
            marker = windows.read_json(stage / windows.STAGE_MARKER_NAME)
            marker["strafeInputAdapter"]["disabled"] = False
            with self.assertRaisesRegex(windows.FrontierWindowsError, "differs"):
                windows.verify_strafe_input_adapter(stage, marker)
            with self.assertRaisesRegex(RuntimeError, "one audited entry guard"):
                independent.verify_optional_strafe_input(source / "code.ccp", stage / "code.ccp", stage, marker)
            with self.assertRaisesRegex(RuntimeError, "Unrelated archive"):
                independent.compare_archive_occurrences(source / "code.ccp", stage / "code.ccp", independent.EXPECTED_MEMBERS)

    def test_concurrent_precommit_change_is_not_overwritten(self):
        with tempfile.TemporaryDirectory(prefix="strafe concurrent ", dir=ROOT / "_local") as directory:
            _, stage = self.fixture(Path(directory))
            marker_before = (stage / windows.STAGE_MARKER_NAME).read_bytes()
            changed = (stage / "code.ccp").read_bytes() + b"concurrent edit"
            calls = []
            def stopped(_):
                calls.append(True)
                if len(calls) == 2:
                    (stage / "code.ccp").write_bytes(changed)
            with self.mocks(), mock.patch.object(windows, "assert_strafe_stage_stopped", side_effect=stopped):
                with self.assertRaisesRegex(windows.FrontierWindowsError, "stopped before stage writes"):
                    windows.configure_strafe_input(stage)
            self.assertEqual((stage / "code.ccp").read_bytes(), changed)
            self.assertEqual((stage / windows.STAGE_MARKER_NAME).read_bytes(), marker_before)


if __name__ == "__main__":
    unittest.main()
