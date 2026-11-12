import importlib.util
from pathlib import Path
import tempfile
import unittest
import warnings
import zipfile


MODULE_PATH = Path(__file__).resolve().parents[1] / "inspect_frontier_source.py"
SPEC = importlib.util.spec_from_file_location("source_evidence", MODULE_PATH)
evidence = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evidence)


class SourceEvidenceTests(unittest.TestCase):
    def test_differing_duplicate_member_fails_instead_of_selecting_last(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive_path = Path(temporary) / "code.ccp"
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                with zipfile.ZipFile(archive_path, "w") as archive:
                    archive.writestr("const.pyc", b"first")
                    archive.writestr("const.pyc", b"last")
                    archive.writestr("unique.pyc", b"unique")
            with zipfile.ZipFile(archive_path) as archive:
                with self.assertRaisesRegex(ValueError, "Ambiguous differing duplicate"):
                    evidence.unique_member(archive, "const.pyc")
                self.assertEqual(evidence.unique_member(archive, "unique.pyc"), b"unique")

    def test_identical_duplicates_have_no_selection_ambiguity(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive_path = Path(temporary) / "code.ccp"
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                with zipfile.ZipFile(archive_path, "w") as archive:
                    archive.writestr("same.pyc", b"same")
                    archive.writestr("same.pyc", b"same")
            with zipfile.ZipFile(archive_path) as archive:
                self.assertEqual(evidence.unique_member(archive, "same.pyc"), b"same")

    def test_constant_presence_does_not_prove_assignment(self):
        code = compile("unrelated = 489\nmachoVersion = computed()\n", "fixture", "exec")
        with self.assertRaisesRegex(ValueError, "Expected one literal assignment"):
            evidence.literal_assignment(code, "<module>", "machoVersion")
        exact = compile("machoVersion = 489\n", "fixture", "exec")
        self.assertEqual(evidence.literal_assignment(exact, "<module>", "machoVersion")["value"], 489)

    def test_missing_or_corrupt_indexed_resource_is_not_verified(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            row = ["res:/staticdata/test.static", "payload", "0" * 32, "7"]
            self.assertFalse(evidence.indexed_receipt(row, root)["verified"])
            (root / "payload").write_bytes(b"corrupt")
            self.assertFalse(evidence.indexed_receipt(row, root)["verified"])

    def test_index_cannot_escape_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, "escapes resource root"):
                evidence.indexed_receipt(["res:/staticdata/test", "../secret", "0" * 32, "7"], Path(temporary))

    def test_saved_module_hashes_include_only_explicit_client_receipts(self):
        rows = evidence.saved_module_hashes({
            "members": [{"member": "client.pyc", "sha256": "a"}],
            "gateway": {"memberSha256": {"client.pyc": "b", "other.pyc": "c"}},
            "serverSourceSHA256": {"server.ts": "d"},
            "detail": {"memberSha256": "scalar is not a receipt map"},
        })
        self.assertEqual(dict(rows), {"client.pyc": {"a", "b"}, "other.pyc": {"c"}})


if __name__ == "__main__":
    unittest.main()
