"""Check the Creation and fitting wrappers against exact target bytecode."""

from pathlib import Path
import os
import sys
import tempfile
import unittest
from zipfile import ZipFile

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import patch_3712181_creation_presets as presets
import patch_3712181_reflex_creation as reflex
import patch_3712181_smart_assembly_fitting as fitting
from patch_frontier_creation_transform import CreationTransformPatchError


BUILD = 3767371
STOCK = Path(os.environ.get("EVEJS_TEST_3767371_ARCHIVE", TOOLS.parents[1] /
                            "clientbuilds/EF-3767371-Staging/code.ccp"))
MEMBERS = {*presets.MEMBERS, fitting.MEMBER, *reflex.MODULES}


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and STOCK.is_file(),
                     "Requires CPython 3.12 and the retail 3767371 archive")
class CreationAdaptersArchiveTests(unittest.TestCase):
    def test_exact_target_adapters_compose_and_repatch_is_idempotent(self):
        with tempfile.TemporaryDirectory() as scratch, ZipFile(STOCK) as stock:
            candidate = Path(scratch) / "code.ccp"
            with ZipFile(candidate, "w") as archive:
                for name in sorted(MEMBERS):
                    archive.writestr(name, stock.read(name))
                archive.writestr("unrelated.pyc", b"unrelated bytes")

            for patcher in (presets, fitting, reflex):
                with self.subTest(patcher=patcher.__name__):
                    state = patcher.inspect_archive(candidate, build=BUILD)
                    self.assertEqual(state if patcher is reflex else state[0], "source")
                    with self.assertRaises(CreationTransformPatchError):
                        patcher.inspect_archive(candidate, build=3712181)
                    patcher.patch_archive(candidate, build=BUILD)

            with ZipFile(candidate) as archive:
                for name in MEMBERS:
                    self.assertNotEqual(archive.read(name), stock.read(name))
                self.assertEqual(archive.read("unrelated.pyc"), b"unrelated bytes")
            expected = candidate.read_bytes()
            for patcher in (presets, fitting, reflex):
                with self.subTest(patcher=patcher.__name__):
                    state = patcher.inspect_archive(candidate, build=BUILD)
                    self.assertEqual(state if patcher is reflex else state[0], "patched")
                    patcher.patch_archive(candidate, build=BUILD)
            self.assertEqual(candidate.read_bytes(), expected)

    def test_legacy_ship_creation_receipt_binds_target_build(self):
        donor = reflex.catalog_identity()
        self.assertNotIn("clientBuild", donor)
        self.assertEqual(reflex.catalog_identity(BUILD), {**donor, "clientBuild": BUILD})
