"""Exercise fail-open staging and upgrade of the existing Stillness map adapter."""

from hashlib import sha256
from importlib.util import MAGIC_NUMBER
import marshal
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import patch_stillness_map_channels as patcher


def bytecode(text, name):
    return MAGIC_NUMBER + bytes(12) + marshal.dumps(compile(text, name, "exec"))


@unittest.skipUnless(sys.version_info[:2] == (3, 12), "Requires CPython 3.12")
class SolarSystemMapArchiveTests(unittest.TestCase):
    def test_verified_predecessor_upgrades_and_failed_installer_keeps_stock(self):
        build = 3767371
        native = 'class SystemViewLayer:\n    def open(self):\n        return "native"\n'
        original = {member: bytecode(native, member) for member in patcher.ADAPTERS}
        fingerprints = {member: sha256(payload).hexdigest() for member, payload in original.items()}
        with TemporaryDirectory() as folder:
            folder = Path(folder)
            source = folder / "retail.ccp"
            candidate = folder / "candidate.ccp"
            support = folder / "fixture_adapter.py"
            support.write_text('def install(namespace):\n    raise RuntimeError("fixture unavailable")\n', encoding="utf-8")
            adapters = {name: (support, "install", *cfg[2:]) for name, cfg in patcher.ADAPTERS.items()}
            with ZipFile(source, "w") as archive:
                for member, payload in original.items():
                    archive.writestr(member, payload)
            previous = patcher.patched_member(original[patcher.SYSTEM_MEMBER], *adapters[patcher.SYSTEM_MEMBER])
            with ZipFile(candidate, "w") as archive:
                archive.writestr(patcher.GALAXY_MEMBER, original[patcher.GALAXY_MEMBER])
                archive.writestr(patcher.SYSTEM_MEMBER, previous)
                archive.writestr("unrelated", b"unchanged")
            with (patch.dict(patcher.SOURCE_HASHES, {build: fingerprints}),
                  patch.dict(patcher.PREVIOUS_SYSTEM_HASHES, {build: sha256(previous).hexdigest()}),
                  patch.dict(patcher.ADAPTERS, adapters)):
                self.assertEqual(patcher.inspect_archive(candidate, build)[0], "outdated")
                expected = patcher.expected_member_hashes(source, build)
                patcher.patch_archive(candidate, build)
                self.assertEqual(patcher.inspect_archive(candidate, build)[0], "patched")
                with ZipFile(candidate) as archive:
                    payload = archive.read(patcher.SYSTEM_MEMBER)
                    self.assertEqual(sha256(payload).hexdigest(), expected[patcher.SYSTEM_MEMBER])
                    self.assertEqual(archive.read("unrelated"), b"unchanged")
                namespace = {}
                exec(marshal.loads(payload[16:]), namespace)
                self.assertEqual(namespace["SystemViewLayer"]().open(), "native")
                stable = candidate.read_bytes()
                patcher.patch_archive(candidate, build)
                self.assertEqual(candidate.read_bytes(), stable)
                with ZipFile(candidate, "w") as archive:
                    archive.writestr(patcher.GALAXY_MEMBER, original[patcher.GALAXY_MEMBER])
                    archive.writestr(patcher.SYSTEM_MEMBER, previous + b"altered")
                with self.assertRaises(patcher.CreationTransformPatchError):
                    patcher.patch_archive(candidate, build)


if __name__ == "__main__":
    unittest.main()
