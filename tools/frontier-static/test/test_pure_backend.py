"""Run with unittest; no game modules or generated loaders are imported."""
import importlib.util
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location("frontier_dump", Path(__file__).parents[1] / "dump_frontier_static.py")
dump = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dump)


def resource(path, logical):
    data = path.read_bytes()
    return {"logicalPath": logical, "physicalPath": str(path),
            "unpackedSize": len(data), "sourceHash": hashlib.md5(data).hexdigest()}


class PureBackendTests(unittest.TestCase):
    def test_all_layout_failures_and_legacy_inputs_are_reported_before_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = Path(directory) / "payload"
            payload.write_bytes(b"bad-layout")
            request = {"resources": {
                key: resource(payload, f"res:/staticdata/{key}.fsdbinary")
                for key in {key for key, _module, _file in dump.NATIVE_TABLES} | {"landscapes", "ecosystems", "dungeons"}
            }}
            request["resources"]["systems"] = {"logicalPath": "res:/staticdata/systems.static", "physicalPath": str(payload)}
            seen = []

            def unsupported(data, registry=None):
                seen.append(data)
                raise ValueError("unknown fingerprint abc")

            with self.assertRaises(ValueError) as caught:
                dump.preflight_pure(request, decoder=unsupported)
            self.assertEqual(len(seen), len(request["resources"]) - 1)
            self.assertIn("types (res:/staticdata/types.fsdbinary): unknown fingerprint abc", str(caught.exception))
            self.assertIn("pure legacy/static decoding is unavailable", str(caught.exception))
            self.assertEqual(list(Path(directory).iterdir()), [payload])

    def test_plain_records_preserve_native_jsonl_projection_without_loader_imports(self):
        request = {"backend": "pure", "_decodedFsd": {
            "types": dump.plain_record({42: {"typeNameID": 7, "published": 1, "tags": [3]}}),
        }}
        with patch.object(dump.importlib, "import_module", side_effect=AssertionError("native import")):
            table = dump.load_fsd(request, "types", "typesLoader")
            row = dump.native_row("types", 42, table[42], {7: ("A ship",)})
        self.assertEqual(row, {"_key": 42, "typeNameID": 7, "name": {"en": "A ship"}, "published": True, "tags": [3]})
        self.assertEqual(table[42].typeNameID, 7)
        self.assertIsNone(dump.optional(table[42], "missing"))

    def test_scalar_map_values_use_the_existing_value_projection(self):
        self.assertEqual(dump.native_row("agentTypes", 1, "Agent", {}), {"_key": 1, "value": "Agent"})

    def test_direct_worker_rejects_unsupported_inputs_before_creating_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            request_path = root / "request.json"
            request_path.write_text(json.dumps({"backend": "pure", "resources": {}}))
            out = root / "out"
            with patch.object(dump.sys, "argv", ["dump", "--request", str(request_path), "--out", str(out)]):
                with self.assertRaisesRegex(ValueError, "required FSD resource is missing"):
                    dump.main()
            self.assertFalse(out.exists())

    def test_isolated_worker_reaches_layout_diagnostics_without_any_client_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = root / "unknown.fsdbinary"
            payload.write_bytes(b"\x11" * 16 + struct.pack("<QQ", 37, 0))
            request = {"backend": "pure", "resources": {
                key: resource(payload, f"res:/staticdata/{key}.fsdbinary")
                for key in {key for key, _module, _file in dump.NATIVE_TABLES} | {"landscapes", "ecosystems", "dungeons"}
            }}
            request_path = root / "request.json"
            request_path.write_text(json.dumps(request))
            out = root / "out"
            completed = subprocess.run(
                [sys.executable, "-I", str(Path(dump.__file__)), "--request", str(request_path), "--out", str(out), "--preflight"],
                text=True, capture_output=True, timeout=30,
            )
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("Pure snapshot preflight failed", completed.stderr)
            self.assertIn("11111111111111111111111111111111", completed.stderr)
            self.assertNotIn("No module named 'typesLoader'", completed.stderr)
            self.assertFalse(out.exists())

    def test_rehashed_same_size_binary_is_rejected_by_the_index_md5_before_decode(self):
        def binary(value):
            body = struct.pack("<Q", value)
            digest = 37
            for byte in body:
                digest = ((digest * 0xD32B) ^ (byte * 0x12CA3)) & ((1 << 64) - 1)
            return b"\x11" * 16 + struct.pack("<QQ", digest, len(body)) + body

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "payload.fsdbinary"
            path.write_bytes(binary(1))
            request = {"resources": {
                key: resource(path, f"res:/staticdata/{key}.fsdbinary")
                for key in {key for key, _module, _file in dump.NATIVE_TABLES} | {"landscapes", "ecosystems", "dungeons"}
            }}
            original_size = path.stat().st_size
            path.write_bytes(binary(2))
            self.assertEqual(path.stat().st_size, original_size)
            dump.pure_reader()
            from cfsd_reader.reader import inspect_payload
            self.assertTrue(inspect_payload(path.read_bytes())["hashValid"])
            decoder = unittest.mock.Mock(side_effect=AssertionError("decoder must not run"))
            with self.assertRaisesRegex(ValueError, "resource MD5 differs from the selected index"):
                dump.preflight_pure(request, decoder=decoder)
            decoder.assert_not_called()

    def test_index_receipts_require_size_and_md5_and_accept_uppercase_hashes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "payload"
            path.write_bytes(b"content")
            entry = resource(path, "res:/staticdata/test.fsdbinary")
            entry["sourceHash"] = entry["sourceHash"].upper()
            self.assertEqual(dump.read_pure_resource(entry), b"content")
            with self.assertRaisesRegex(ValueError, "indexed resource MD5"):
                dump.read_pure_resource({**entry, "sourceHash": "invalid"})
            with self.assertRaisesRegex(ValueError, "resource size differs"):
                dump.read_pure_resource({**entry, "unpackedSize": 1})


if __name__ == "__main__":
    unittest.main()
