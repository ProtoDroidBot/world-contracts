"""Check the Mini Printer editor against the exact retail archive."""

from hashlib import file_digest
from pathlib import Path
from shutil import copyfile
import sys
import tempfile
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import patch_3712181_smart_assembly_fitting as patcher
from verify_3693609_stage import EXPECTED_PATCHED_MEMBERS, verify_archive


RETAIL = (Path(__file__).resolve().parents[3]
          / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp")


def archive_hash(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(),
                     "Requires CPython 3.12 and the retail 3712181 archive")
class SmartAssemblyFittingArchiveTests(unittest.TestCase):
    def test_only_the_assembly_window_changes_and_repatch_is_idempotent(self):
        original_hash = archive_hash(RETAIL)
        with tempfile.TemporaryDirectory() as scratch:
            candidate = Path(scratch) / "code.ccp"
            copyfile(RETAIL, candidate)
            self.assertEqual(patcher.inspect_archive(candidate)[0], "source")
            patcher.patch_archive(candidate)
            self.assertEqual(patcher.inspect_archive(candidate)[0], "patched")
            expected = EXPECTED_PATCHED_MEMBERS[patcher.BUILD][patcher.MEMBER]
            verify_archive(RETAIL, candidate, {patcher.MEMBER: expected}, patcher.BUILD)
            patched_hash = archive_hash(candidate)
            patcher.patch_archive(candidate)
            self.assertEqual(archive_hash(candidate), patched_hash)
        self.assertEqual(archive_hash(RETAIL), original_hash)

    def test_unknown_assembly_window_is_rejected_without_rewriting(self):
        with tempfile.TemporaryDirectory() as scratch:
            candidate = Path(scratch) / "code.ccp"
            with ZipFile(candidate, "w") as output, ZipFile(RETAIL) as source:
                member = source.read(patcher.MEMBER)
                output.writestr(patcher.MEMBER, member[:16] + b"unrecognized module")
            original_hash = archive_hash(candidate)
            with self.assertRaisesRegex(patcher.CreationTransformPatchError, "differs"):
                patcher.patch_archive(candidate)
            self.assertEqual(archive_hash(candidate), original_hash)
