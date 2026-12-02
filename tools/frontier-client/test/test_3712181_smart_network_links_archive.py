"""Verify older tactical adapters upgrade while unknown wrappers are rejected."""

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
import patch_3712181_smart_network_links as patcher


@unittest.skipUnless(sys.version_info[:2] == (3, 12), "Requires CPython 3.12")
class SmartNetworkLinksArchiveTests(unittest.TestCase):
    def test_upgrade_recognized_wrappers_only(self):
        for build, profile in patcher.PROFILES.items():
            with self.subTest(build=build), TemporaryDirectory() as directory:
                scratch = Path(directory)
                archive = scratch / "code.ccp"
                adapter = scratch / profile[1].name
                original_code = compile(f"build = {build}", "tactical/grid/overlay.py", "exec")
                original = MAGIC_NUMBER + bytes(12) + marshal.dumps(original_code)
                test_profile = (sha256(original).hexdigest(), adapter, *profile[2:])
                adapter.write_text("legacy = True\n", encoding="utf-8")
                legacy = patcher.patched_member(original, *test_profile[1:])
                adapter.write_text("previous = True\n", encoding="utf-8")
                previous = patcher.patched_member(original, *test_profile[1:])
                adapter.write_text("unknown = True\n", encoding="utf-8")
                unknown = patcher.patched_member(original, *test_profile[1:])
                adapter.write_text("updated = True\n", encoding="utf-8")
                previous_hashes = tuple(sha256(member).hexdigest() for member in (legacy, previous))

                with (
                    patch.dict(patcher.PROFILES, {build: test_profile}),
                    patch.dict(patcher.PREVIOUS_WRAPPER_HASHES, {build: previous_hashes}),
                ):
                    with ZipFile(archive, "w") as output:
                        output.writestr(patcher.MEMBER, unknown)
                        output.writestr("other.pyc", b"untouched")
                    before = archive.read_bytes()
                    with self.assertRaisesRegex(patcher.CreationTransformPatchError, "differs"):
                        patcher.patch_archive(archive, build)
                    self.assertEqual(archive.read_bytes(), before)

                    for member in (legacy, previous):
                        patcher.rewrite_archive(archive, {patcher.MEMBER: member})
                        self.assertEqual(patcher.inspect_archive(archive, build), ("outdated", original))
                        patcher.patch_archive(archive, build)
                        self.assertEqual(patcher.inspect_archive(archive, build), ("patched", original))
                        with ZipFile(archive) as source:
                            self.assertEqual(source.read("other.pyc"), b"untouched")

                    upgraded = archive.read_bytes()
                    patcher.patch_archive(archive, build)
                    self.assertEqual(archive.read_bytes(), upgraded)


if __name__ == "__main__":
    unittest.main()
