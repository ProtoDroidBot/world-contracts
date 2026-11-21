from pathlib import Path
import hashlib
import importlib.util
import os
import shutil
import struct
import tempfile
import unittest
import warnings
import zipfile


SPEC = importlib.util.spec_from_file_location("verify3693609", Path(__file__).resolve().parents[1] / "verify_3693609_stage.py")
verifier = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verifier)


def archive(path, rows):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(path, "w") as handle:
            for name, data in rows:
                handle.writestr(name, data)


def manifest(rows, trailer=b"signed trailer"):
    output = bytearray(struct.pack("<II", 4, len(rows)))
    for name, digest in rows:
        encoded = name.encode()
        output.extend(struct.pack("<II", 0, len(encoded)) + encoded)
        output.extend(struct.pack("<I", 32) + digest)
    return bytes(output) + trailer


class StageVerificationTests(unittest.TestCase):
    def test_report_output_cannot_write_retail_cache_or_completed_stage(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            retail, stage = root / "retail", root / "staging/3693609"
            (retail / "stillness").mkdir(parents=True)
            (retail / "stillness/start.ini").write_text("[main]\nbuild=3693609\n")
            stage.mkdir(parents=True)
            for destination in (retail / "receipt.json", retail / "stillness/receipt.json",
                                retail / "ResFiles/receipt.json", stage / "receipt.json"):
                with self.assertRaisesRegex(RuntimeError, "report must be outside"):
                    verifier.validate_report_path(destination, retail, stage)
            allowed = root / "_local/frontier-evidence/3693609/staging-receipt.json"
            self.assertEqual(verifier.validate_report_path(allowed, retail, stage), allowed.absolute())
            self.assertEqual(verifier.validate_report_path(allowed, retail / "stillness", stage), allowed.absolute())
            self.assertFalse(allowed.parent.exists(), "Output guard must not create directories")

    def test_report_output_rejects_existing_hardlink_alias(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            retail, stage = root / "retail", root / "staging/3693609"
            (retail / "stillness").mkdir(parents=True)
            source = retail / "stillness/start.ini"
            source.write_text("[main]\nbuild=3693609\n")
            stage.mkdir(parents=True)
            output = root / "receipt.json"
            os.link(source, output)
            with self.assertRaisesRegex(RuntimeError, "unshared file"):
                verifier.validate_report_path(output, retail, stage)
            self.assertEqual(source.read_text(), "[main]\nbuild=3693609\n")

    def test_unrelated_differing_duplicate_occurrence_is_not_hidden_by_name_lookup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, staged = root / "source.ccp", root / "stage.ccp"
            archive(source, [("duplicate.pyc", b"first"), ("duplicate.pyc", b"last"), ("patch.pyc", b"source")])
            archive(staged, [("duplicate.pyc", b"last"), ("duplicate.pyc", b"last"), ("patch.pyc", b"target")])
            with self.assertRaisesRegex(RuntimeError, "Unrelated archive occurrence changed"):
                verifier.compare_archive_occurrences(source, staged, {"patch.pyc"})

    def test_archive_preserves_each_duplicate_and_rejects_ambiguous_patch_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, staged = root / "source.ccp", root / "stage.ccp"
            archive(source, [("duplicate.pyc", b"first"), ("duplicate.pyc", b"last"), ("patch.pyc", b"source")])
            archive(staged, [("duplicate.pyc", b"first"), ("duplicate.pyc", b"last"), ("patch.pyc", b"target")])
            report = verifier.compare_archive_occurrences(source, staged, {"patch.pyc"})
            self.assertEqual(report["unchangedOccurrences"], 2)
            with self.assertRaisesRegex(RuntimeError, "Selected patch member is absent or duplicated"):
                verifier.compare_archive_occurrences(source, staged, {"patch.pyc", "duplicate.pyc"})

    def test_cache_copy_requires_independent_files_and_exact_indexed_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, staged = root / "source", root / "stage"
            source.mkdir()
            staged.mkdir()
            payload = b"cache payload"
            (source / "payload").write_bytes(payload)
            shutil.copy2(source / "payload", staged / "payload")
            index = root / "index.txt"
            index.write_text(f"res:/payload,payload,{hashlib.md5(payload).hexdigest()},{len(payload)},0\n")
            report = verifier.compare_cache(source, staged, [index])
            self.assertEqual(report["indexedMd5AndSizeVerified"], 1)
            (staged / "payload").unlink()
            os.link(source / "payload", staged / "payload")
            with self.assertRaisesRegex(RuntimeError, "shares a source file/hardlink"):
                verifier.compare_cache(source, staged, [index])

    def test_cache_rejects_corrupt_bytes_even_when_both_copies_match(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, staged = root / "source", root / "stage"
            source.mkdir()
            staged.mkdir()
            for directory in (source, staged):
                (directory / "payload").write_bytes(b"corrupt")
            index = root / "index.txt"
            index.write_text(f"res:/payload,payload,{'0' * 32},7,0\n")
            with self.assertRaisesRegex(RuntimeError, "Indexed cache MD5 differs"):
                verifier.compare_cache(source, staged, [index])

    def test_manifest_only_selected_digest_changes_and_preserves_signature_trailer(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original, updated = root / "source.dat", root / "stage.dat"
            payload = root / "payload"
            payload.write_bytes(b"patched")
            name = "root:/payload"
            original.write_bytes(manifest([(name, bytes(32))]))
            updated.write_bytes(manifest([(name, hashlib.sha256(b"patched").digest())]))
            report = verifier.verify_manifest(original, updated, root, [name])
            self.assertTrue(report["onlyTargetDigestSpansChanged"])
            updated.write_bytes(manifest([(name, hashlib.sha256(b"patched").digest())], b"altered trailer"))
            with self.assertRaisesRegex(RuntimeError, "Manifest.*changed"):
                verifier.verify_manifest(original, updated, root, [name])


if __name__ == "__main__":
    unittest.main()
