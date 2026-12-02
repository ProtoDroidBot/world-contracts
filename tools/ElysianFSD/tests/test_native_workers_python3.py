from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from elysian_fsd.client_runtime import native_worker_environment
from elysian_fsd.native_export import WORKER_SOURCE as EXPORT_WORKER
from elysian_fsd.native_loader import NativeLoaderHost, WORKER_SOURCE as VERIFY_WORKER
from test_client_runtime import write_python_dll


class Python3NativeWorkerTests(unittest.TestCase):
    def test_empty_native_layouts_and_unordered_sets_have_stable_semantic_hashes(self) -> None:
        loader = ("class emptyLayout(object):\n    pass\n"
                  "def load(_path):\n"
                  "    return {1: emptyLayout(), 2: set(['red','green','blue'])}\n")
        first, _ = self.run_worker(VERIFY_WORKER, loader,
                                  {"probes": [{"keysDigest": [1, 2]}, {"key": 1}]})
        second, _ = self.run_worker(VERIFY_WORKER, loader,
                                   {"probes": [{"keysDigest": [1, 2]}, {"key": 1}]})
        self.assertEqual(first["semanticSha256"], second["semanticSha256"])
        self.assertEqual(first["probes"][0], second["probes"][0])
        self.assertEqual(first["probes"][1]["value"], {})

    def test_unknown_opaque_values_fail_instead_of_hiding_semantic_state(self) -> None:
        report, _ = self.run_worker(VERIFY_WORKER, "def load(_path):\n    return {1: object()}\n",
                                    {}, expected_success=False)
        self.assertIn("Cannot deterministically normalize opaque value", report["error"])
        export, _ = self.run_worker(EXPORT_WORKER, "def load(_path):\n    return {1: object()}\n",
                                    {}, expected_success=False)
        self.assertIn("Cannot export opaque value", export["error"])

    @unittest.skipUnless(os.name == "nt", "Windows native worker exit codes")
    def test_abrupt_worker_exit_reports_access_violation_without_result_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_python_dll(root, tuple(sys.version_info[:2]), struct.calcsize("P") * 8)
            (root / "CrashLoader.py").write_text(
                "import ctypes\n"
                "kernel = ctypes.windll.kernel32\n"
                "kernel.GetCurrentProcess.restype = ctypes.c_void_p\n"
                "kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]\n"
                "kernel.TerminateProcess(kernel.GetCurrentProcess(), 0xC0000005)\n", "utf-8")
            resource = root / "crash.fsdbinary"
            resource.write_bytes(b"test")
            table = SimpleNamespace(name="crash", loader_module="CrashLoader", resource_path=resource)
            profile = SimpleNamespace(bin_root=root, table=lambda _name: table)
            report = NativeLoaderHost(profile, python_executable=Path(sys.executable)).verify_table(
                "crash", persist=False, timeout=15,
            )
            self.assertFalse(report.success)
            self.assertIn("crash: native loader CrashLoader", report.error)
            self.assertIn("0xC0000005", report.error)
            self.assertIn("access violation", report.error)

    def run_worker(self, source: str, loader: str, task_values: dict,
                   *, expected_success: bool = True) -> tuple[dict, Path]:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        (root / "SampleLoader.py").write_text(loader, "utf-8")
        worker = root / "worker.py"
        worker.write_text(source, "utf-8")
        task = root / "task.json"
        result = root / "result.json"
        output = root / "table.jsonl"
        task.write_text(json.dumps({
            "tableName": "sample", "loaderModule": "SampleLoader",
            "resourcePath": str(root / "ignored.fsdbinary"),
            "outputPath": str(output), **task_values,
        }), "utf-8")
        process = subprocess.run(
            [sys.executable, str(worker), str(task), str(result)],
            env=native_worker_environment(root), capture_output=True,
            check=False, timeout=30,
        )
        self.assertTrue(result.is_file(), process.stderr)
        report = json.loads(result.read_text("utf-8"))
        self.assertEqual(process.returncode == 0, expected_success, report)
        self.assertEqual(report["success"], expected_success, report)
        return report, output

    def test_python3_probe_unicode_hashes_and_explicit_byte_keys(self) -> None:
        report, _ = self.run_worker(
            VERIFY_WORKER,
            "def load(_path):\n"
            "    return {u'caf\\u00e9': {'name': u'\\u96ea', 'ids': [1, 2]}, b'raw': b'\\xff', 9: 2**50}\n",
            {"probes": [
                {"key": "café", "keyBytes": True, "path": ["ids"], "pathLengthOnly": True},
                {"key": "raw", "keyBytes": True},
                {"keysDigest": ["café"], "recordFields": ["name"]},
                {"valuesDigest": ["café"], "recordFields": ["name"]},
            ]},
        )
        self.assertEqual(report["rowCount"], 3)
        self.assertEqual(report["probes"][0]["pathLength"], 2)
        self.assertEqual(report["probes"][1]["value"], {"$bytes": "ff"})
        digest = hashlib.sha256(json.dumps(
            {"s:café": {"name": "雪"}}, sort_keys=True,
            ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        self.assertEqual(report["probes"][2]["keysDigestSha256"], digest)
        self.assertEqual(report["probes"][3]["valuesDigestCount"], 1)
        self.assertEqual(len(report["semanticSha256"]), 64)

    def test_python3_export_keeps_text_bytes_and_large_integers(self) -> None:
        report, output = self.run_worker(
            EXPORT_WORKER,
            "def load(_path):\n"
            "    return {1: {'caption': u'\\u96ea', 'textBytes': b'caf\\xc3\\xa9', 'binary': b'\\xff', 'number': 2**50}}\n",
            {},
        )
        self.assertEqual(report["rowCount"], 1)
        self.assertEqual(json.loads(output.read_text("utf-8")), {
            "_key": 1, "caption": "雪", "textBytes": "café",
            "binary": {"$bytes": "ff"}, "number": 2**50,
        })

    def test_loader_failure_is_a_machine_readable_worker_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker = root / "worker.py"
            worker.write_text(VERIFY_WORKER, "utf-8")
            task = root / "task.json"
            result = root / "result.json"
            task.write_text(json.dumps({"tableName": "missing", "loaderModule": "MissingLoader",
                                        "resourcePath": "missing.fsdbinary"}), "utf-8")
            completed = subprocess.run([sys.executable, str(worker), str(task), str(result)],
                                       capture_output=True, check=False, timeout=30)
            self.assertNotEqual(completed.returncode, 0)
            report = json.loads(result.read_text("utf-8"))
            self.assertFalse(report["success"])
            self.assertIn("MissingLoader", report["error"])


if __name__ == "__main__":
    unittest.main()
