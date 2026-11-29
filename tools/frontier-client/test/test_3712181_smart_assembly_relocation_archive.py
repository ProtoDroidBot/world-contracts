"""Verify that only the exact 3712181 menu archive member is patched."""

from hashlib import file_digest
from pathlib import Path
from shutil import copyfile
import sys
import tempfile
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import patch_3712181_smart_assembly_relocation as patcher  # noqa: E402
from verify_3693609_stage import EXPECTED_PATCHED_MEMBERS, verify_archive  # noqa: E402


RETAIL = (Path(__file__).resolve().parents[3]
          / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp")


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(),
                     "Requires CPython 3.12 and the retail 3712181 archive")
class RelocationArchiveTests(unittest.TestCase):
    def test_patch_preserves_every_other_member_and_is_idempotent(self):
        original_hash = digest(RETAIL)
        with tempfile.TemporaryDirectory() as folder:
            candidate = Path(folder) / "code.ccp"
            copyfile(RETAIL, candidate)
            self.assertEqual(patcher.inspect_archive(candidate)[0], "source")
            patcher.patch_archive(candidate)
            self.assertEqual(patcher.inspect_archive(candidate)[0], "patched")
            with ZipFile(candidate) as source:
                menu = source.read(patcher.MEMBER)
                self.assertIn(b"OnSmartAssemblyRelocationChanged", menu)
                self.assertIn(b"OfferOpenSmartAssembly", menu)
                self.assertIn(b"Delink from Network", menu)
                self.assertIn(b"Link to Network", menu)
            expected = EXPECTED_PATCHED_MEMBERS[patcher.BUILD][patcher.MEMBER]
            verify_archive(RETAIL, candidate, {patcher.MEMBER: expected}, patcher.BUILD)
            patched_hash = digest(candidate)
            patcher.patch_archive(candidate)
            self.assertEqual(digest(candidate), patched_hash)
        self.assertEqual(digest(RETAIL), original_hash)

    def test_unknown_source_is_rejected_without_modifying_the_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            candidate = Path(folder) / "code.ccp"
            with ZipFile(RETAIL) as source, ZipFile(candidate, "w") as output:
                output.writestr(patcher.MEMBER, source.read(patcher.MEMBER)[:16] + b"unknown")
            original_hash = digest(candidate)
            with self.assertRaisesRegex(patcher.CreationTransformPatchError, "differs"):
                patcher.patch_archive(candidate)
            self.assertEqual(digest(candidate), original_hash)


if __name__ == "__main__":
    unittest.main()
