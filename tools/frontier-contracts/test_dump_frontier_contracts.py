import contextlib
import importlib.util
import io
import json
import marshal
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

from google.protobuf import descriptor_pb2


SPEC = importlib.util.spec_from_file_location(
    "dump_frontier_contracts", Path(__file__).with_name("dump_frontier_contracts.py"))
exporter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(exporter)


def descriptor(name, package, dependency=()):
    result = descriptor_pb2.FileDescriptorProto(name=name, package=package, syntax="proto3")
    result.dependency.extend(dependency)
    result.message_type.add(name="Identifier")
    return result


def bytecode(value):
    source = "DESCRIPTOR = " + repr(value.SerializeToString(deterministic=True))
    return importlib.util.MAGIC_NUMBER + bytes(12) + marshal.dumps(compile(source, "fixture.py", "exec"))


class ContractExportTests(unittest.TestCase):
    def run_export(self, root, entries, suffix="result"):
        archive_path = root / "code.ccp"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(archive_path, "w") as archive:
                for name, payload in entries:
                    archive.writestr(name, payload)
        request = root / "request.json"
        request.write_text(json.dumps({"build": 3693609, "codePath": str(archive_path),
                                       "clientModulePrefixes": ["frontier/"]}), encoding="utf-8")
        output = root / suffix
        with patch.object(sys, "argv", ["export", "--request", str(request), "--out", str(output)]):
            with contextlib.redirect_stdout(io.StringIO()):
                exporter.main()
        return output

    def test_full_export_is_deterministic_and_includes_public_dependency_closure(self):
        common = descriptor("eve/common.proto", "eve.common")
        public = descriptor("eve_public/api.proto", "eve_public.api", [common.name])
        internal = descriptor("eve/internal.proto", "eve.internal", [common.name])
        entries = [("eveProto/generated/eve_public/api_pb2.pyc", bytecode(public)),
                   ("eveProto/generated/eve/common_pb2.pyc", bytecode(common)),
                   ("eveProto/generated/eve/internal_pb2.pyc", bytecode(internal))]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = self.run_export(root, entries)
            second = self.run_export(root, list(reversed(entries)), "repeat")
            for path in first.iterdir():
                self.assertEqual(path.read_bytes(), (second / path.name).read_bytes())
            full = descriptor_pb2.FileDescriptorSet.FromString((first / "frontier-protos.pb").read_bytes())
            scoped = descriptor_pb2.FileDescriptorSet.FromString((first / "frontier-public-protos.pb").read_bytes())
            self.assertEqual({item.name for item in full.file}, {common.name, public.name, internal.name})
            self.assertEqual({item.name for item in scoped.file}, {common.name, public.name})
            index = json.loads((first / "frontier-contract-index.json").read_text())
            self.assertTrue(index["dependencyClosureVerified"])
            self.assertEqual(index["failures"], [])

    def test_differing_duplicate_selected_member_rejects_before_writing(self):
        public = bytecode(descriptor("eve_public/api.proto", "eve_public.api"))
        for duplicate_name in ["frontier/service.pyc", "eveProto/generated/eve_public/api_pb2.pyc"]:
            with self.subTest(member=duplicate_name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                entries = [("eveProto/generated/eve_public/api_pb2.pyc", public),
                           (duplicate_name, public), (duplicate_name, b"different")]
                with self.assertRaisesRegex(ValueError, "ambiguous differing ZIP members"):
                    self.run_export(root, entries)
                self.assertFalse((root / "result").exists())

    def test_identical_duplicates_are_explicitly_accepted_once(self):
        public = bytecode(descriptor("eve_public/api.proto", "eve_public.api"))
        entry = ("eveProto/generated/eve_public/api_pb2.pyc", public)
        with tempfile.TemporaryDirectory() as directory:
            output = self.run_export(Path(directory), [entry, entry])
            index = json.loads((output / "frontier-contract-index.json").read_text())
            self.assertEqual(len(index["protoMembersScanned"]), 1)

    def test_missing_dependency_and_invalid_references_fail(self):
        missing = descriptor("api.proto", "eve_public.api", ["missing.proto"])
        with self.assertRaisesRegex(ValueError, "dependency closure is incomplete"):
            exporter.validate_descriptor_closure({missing.name: missing})
        invalid = descriptor("bad.proto", "eve_public.bad")
        field = invalid.message_type[0].field.add(name="unknown", number=1)
        field.type = descriptor_pb2.FieldDescriptorProto.TYPE_MESSAGE
        field.type_name = ".eve_public.Absent"
        with self.assertRaises(Exception):
            exporter.validate_descriptor_closure({invalid.name: invalid})

    def test_malformed_or_wrong_interpreter_bytecode_fails(self):
        public = bytecode(descriptor("eve_public/api.proto", "eve_public.api"))
        for payload in [b"bad", b"XXXX" + public[4:], importlib.util.MAGIC_NUMBER + bytes(12) + b"bad"]:
            with self.subTest(payload=payload[:16]), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                with self.assertRaisesRegex(ValueError, "descriptor extraction failed"):
                    self.run_export(root, [("eveProto/generated/eve_public/api_pb2.pyc", payload)])
                self.assertFalse((root / "result").exists())

    def test_conflicting_descriptor_names_fail(self):
        original = descriptor("same.proto", "eve_public.api")
        changed = descriptor("same.proto", "eve.other")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(ValueError, "conflicting descriptors declare same.proto"):
                self.run_export(root, [("first_pb2.pyc", bytecode(original)),
                                       ("second_pb2.pyc", bytecode(changed))])
            self.assertFalse((root / "result").exists())


if __name__ == "__main__":
    unittest.main()
