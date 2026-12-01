"""Actual target bytecode checks; no client module is imported or executed."""

import dis
import hashlib
import importlib.util
import marshal
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile


CLIENT_TOOLS = Path(__file__).resolve().parents[1]
ROOT = CLIENT_TOOLS.parents[1]


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name, CLIENT_TOOLS / (name + ".py"))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


features = load_tool("patch_frontier_features")
docking = load_tool("patch_frontier_docking")


def snapshot(path):
    with zipfile.ZipFile(path) as archive:
        return archive.comment, [(entry.filename, hashlib.sha256(archive.read(entry)).hexdigest(),
                                  entry.date_time, entry.compress_type, entry.comment, entry.extra,
                                  entry.internal_attr, entry.external_attr)
                                 for entry in archive.infolist()]


def bool_assignments(code):
    result = {}
    instructions = list(dis.get_instructions(code))
    for index, instruction in enumerate(instructions):
        if (index and instruction.opname == "STORE_NAME" and
                instructions[index - 1].opname == "LOAD_CONST" and
                isinstance(instructions[index - 1].argval, bool)):
            result[instruction.argval] = instructions[index - 1].argval
    return result


class Target3693609CodePatchTests(unittest.TestCase):
    build = 3693609
    archive_env = "FRONTIER_3693609_CLIENT_ARCHIVE"
    default_archive = ROOT / "clientbuilds/E6C7mc-Stillness-3693609/stillness/code.ccp"
    archive_sha256 = "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512"

    @classmethod
    def setUpClass(cls):
        if sys.version_info[:2] != (3, 12):
            raise unittest.SkipTest("Actual target bytecode requires CPython 3.12")
        cls.archive = Path(os.environ.get(cls.archive_env, cls.default_archive))
        if not cls.archive.is_file():
            raise unittest.SkipTest(f"Set {cls.archive_env} to the unmodified target archive")
        if hashlib.sha256(cls.archive.read_bytes()).hexdigest() != cls.archive_sha256:
            raise AssertionError(f"Target archive does not match the recorded {cls.build} source")

    def test_exact_profiles_change_only_audited_boolean_assignments(self):
        assignments = features.resolve_module_patches(self.build)
        modules = features.load_modules(self.archive, assignments)
        for name, (member, code) in modules.items():
            profile = features.resolve_build_profile(self.build)[name]
            self.assertEqual(features.inspect_module_state(name, member, code, profile, assignments), "source")
            patched = features.build_patched_member(name, member, code, profile, assignments)
            changed_code = marshal.loads(patched[16:])
            before, after = bool_assignments(code), bool_assignments(changed_code)
            changed = {key for key in before if before[key] != after[key]}
            self.assertEqual(changed, set(assignments[name]))
            self.assertTrue(all(after[key] is False for key in changed))
            self.assertEqual(patched[:16], member[:16])
        member, code = docking.load_module(self.archive)
        instruction = docking.find_docking_constant(code)
        self.assertIs(instruction.argval, True)
        uses = [item for item in dis.get_instructions(code)
                if item.opname == "LOAD_CONST" and item.arg == instruction.arg]
        self.assertEqual(len(uses), 1, "changing the constant must not affect another assignment")
        patched = docking.build_patched_member(member, code, docking.resolve_build_profile(self.build))
        self.assertIs(docking.find_docking_constant(marshal.loads(patched[16:])).argval, False)
        self.assertEqual(patched[:16], member[:16])

    def test_full_copy_patch_repeat_preserves_every_unrelated_zip_occurrence(self):
        before = snapshot(self.archive)
        with tempfile.TemporaryDirectory() as directory:
            staged = Path(directory) / "code.ccp"
            shutil.copyfile(self.archive, staged)
            for tool in ["patch_frontier_docking", "patch_frontier_features"]:
                command = [sys.executable, "-I", "-B", str(CLIENT_TOOLS / (tool + ".py")),
                           "--archive", str(staged), "--build", str(self.build)]
                first = subprocess.run(command, capture_output=True, text=True)
                self.assertEqual(first.returncode, 0, first.stderr)
                current_hash = hashlib.sha256(staged.read_bytes()).hexdigest()
                second = subprocess.run(command, capture_output=True, text=True)
                self.assertEqual(second.returncode, 0, second.stderr)
                self.assertEqual(hashlib.sha256(staged.read_bytes()).hexdigest(), current_hash)
            after = snapshot(staged)
            self.assertEqual(before[0], after[0])
            self.assertEqual(len(before[1]), len(after[1]))
            selected = set(features.resolve_module_patches(self.build)) | {docking.MODULE_NAME}
            changed = []
            for original, patched in zip(before[1], after[1]):
                if original[0] in selected:
                    self.assertEqual(original[0], patched[0])
                    self.assertEqual(original[2:], patched[2:])
                    self.assertNotEqual(original[1], patched[1])
                    changed.append(original[0])
                else:
                    self.assertEqual(original, patched, original[0])
            self.assertEqual(set(changed), selected)
        self.assertEqual(hashlib.sha256(self.archive.read_bytes()).hexdigest(), self.archive_sha256)

    def test_altered_member_and_ambiguous_selected_member_reject(self):
        name = "frontier/beta.pyc"
        assignments = features.resolve_module_patches(self.build)
        with zipfile.ZipFile(self.archive) as archive:
            original = archive.read(name)
        code = marshal.loads(original[16:])
        with self.assertRaises(features.FeaturePatchError):
            features.inspect_module_state(name, original + b"changed", code,
                features.resolve_build_profile(self.build)[name], assignments)
        with tempfile.TemporaryDirectory() as directory:
            ambiguous = Path(directory) / "ambiguous.ccp"
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                with zipfile.ZipFile(ambiguous, "w") as archive:
                    archive.writestr(name, original)
                    archive.writestr(name, original)
            with self.assertRaisesRegex(features.FeaturePatchError, "Expected one"):
                features.load_modules(ambiguous, {name: assignments[name]})
        with self.assertRaises(features.FeaturePatchError):
            features.resolve_build_profile(self.build + 1)
        with self.assertRaises(docking.DockingPatchError):
            docking.resolve_build_profile(self.build + 1)


class Target3767371CodePatchTests(Target3693609CodePatchTests):
    build = 3767371
    archive_env = "EVEJS_TEST_3767371_ARCHIVE"
    default_archive = ROOT.parent / "EveJS-Frontier/clientbuilds/EF-3767371/EVE Frontier/stillness/code.ccp"
    archive_sha256 = "7c43d81db6d05c3f3984fda56c896195687716734cd875b9691bba09ea18afc4"


if __name__ == "__main__":
    unittest.main()
