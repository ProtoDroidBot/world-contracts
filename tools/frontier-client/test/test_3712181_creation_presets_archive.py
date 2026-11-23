"""Verify the Presets patch against the actual build-3712181 archive."""

from hashlib import file_digest
from pathlib import Path
from shutil import copyfile
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import patch_3712181_creation_presets as patcher
from verify_3693609_stage import EXPECTED_PATCHED_MEMBERS, verify_archive


RETAIL = (Path(__file__).resolve().parents[3]
          / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp")


def archive_hash(archive):
    with archive.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(),
                     "Requires CPython 3.12 and the retail 3712181 archive")
class CreationPresetsArchiveTests(unittest.TestCase):
    def test_exact_view_only_patch_is_idempotent_and_keeps_retail_unchanged(self):
        retail_before = archive_hash(RETAIL)
        with tempfile.TemporaryDirectory() as scratch:
            candidate = Path(scratch) / "code.ccp"
            copyfile(RETAIL, candidate)
            self.assertEqual(patcher.inspect_archive(candidate)[0], "source")
            patcher.patch_archive(candidate)
            self.assertEqual(patcher.inspect_archive(candidate)[0], "patched")
            expected = {patcher.MEMBER: EXPECTED_PATCHED_MEMBERS[patcher.BUILD][patcher.MEMBER]}
            verify_archive(RETAIL, candidate, expected, patcher.BUILD)
            patched_hash = archive_hash(candidate)
            patcher.patch_archive(candidate)
            self.assertEqual(archive_hash(candidate), patched_hash)
        self.assertEqual(archive_hash(RETAIL), retail_before)
