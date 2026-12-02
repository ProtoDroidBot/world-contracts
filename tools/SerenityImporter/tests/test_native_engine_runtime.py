from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from serenity_importer.native import NativeSofError, NativeSofRunner, _run_client_process


class NativeEngineRuntimeTests(unittest.TestCase):
    def runner(self, root: Path) -> NativeSofRunner:
        runner = object.__new__(NativeSofRunner)
        runner.client_root = root
        runner.exefile = root / "bin64" / "exefile.exe"
        runner.exefile.parent.mkdir(exist_ok=True)
        runner.resfiles = root / "ResFiles"
        runner.python_home = None
        runner.python_executable = Path(sys.executable)
        runner.resource_overlay = None
        return runner

    def test_engine_gets_matching_stdlib_without_inherited_mutation_requests(self) -> None:
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            "PYTHONHOME": "wrong-python27",
            "PYTHONPATH": "old-client-code.ccp",
            "ELYSIAN_SERENITY_SAVE_PATH": "must-not-write.black",
            "ELYSIAN_SERENITY_MERGE_REQUEST": "must-not-merge.json",
            "ELYSIAN_SERENITY_RESOURCE_OVERLAY": "unrelated-overlay",
            "ELYSIAN_SERENITY_GEOMETRY_PATHS": '["unrelated.gr2"]',
            "ELYSIAN_SERENITY_SERIALIZED_EXPORT_PATH": "must-not-export.red",
        }):
            root = Path(directory)
            runner = self.runner(root)
            with patch("serenity_importer.native.resolve_client_python", return_value=Path(sys.executable)):
                environment = runner._environment()
            self.assertEqual(environment["PYTHONHOME"], sys.base_prefix)
            paths = environment["PYTHONPATH"].split(os.pathsep)
            self.assertGreater(len(paths), 1)
            self.assertEqual(paths[-1], str(root / "code.ccp"))
            self.assertTrue(any("python" in path.casefold() for path in paths[:-1]))
            self.assertFalse(any("site-packages" in path.casefold() for path in paths))
            self.assertNotIn("ELYSIAN_SERENITY_SAVE_PATH", environment)
            self.assertNotIn("ELYSIAN_SERENITY_MERGE_REQUEST", environment)
            self.assertNotIn("ELYSIAN_SERENITY_RESOURCE_OVERLAY", environment)
            self.assertNotIn("ELYSIAN_SERENITY_GEOMETRY_PATHS", environment)
            self.assertNotIn("ELYSIAN_SERENITY_SERIALIZED_EXPORT_PATH", environment)

    def test_geometry_inspection_passes_only_explicit_paths_to_worker(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            runner = self.runner(Path(directory))
            output = Path(directory) / "geometry.json"
            updates = []

            def run(command, **kwargs):
                self.assertEqual(json.loads(kwargs["env"]["ELYSIAN_SERENITY_GEOMETRY_PATHS"]), ["res:/hull.gr2"])
                self.assertEqual(
                    kwargs["env"]["ELYSIAN_SERENITY_PROGRESS_PATH"],
                    str(output.with_suffix(".progress.json")),
                )
                kwargs["progress"]("Natively verified geometry: res:/hull.gr2", 1, 1)
                output.write_text(json.dumps({"success": True, "geometries": []}))
                return subprocess.CompletedProcess(command, 0, "", "")

            with patch.object(runner, "_environment", return_value={}), \
                 patch("serenity_importer.native._run_client_process", side_effect=run):
                self.assertTrue(runner.inspect_geometry(
                    output, ["res:/hull.gr2", "res:/hull.gr2"],
                    progress=lambda phase, current, total: updates.append((phase, current, total)),
                )["success"])
                self.assertEqual(updates[-1], ("Natively verified geometry: res:/hull.gr2", 1, 1))
                with self.assertRaisesRegex(ValueError, "at least one"):
                    runner.inspect_geometry(output, [])

    def test_geometry_activity_renews_worker_deadline_without_a_ui_callback(self) -> None:
        class ActiveProcess:
            returncode = 0

            def __init__(self, progress_path: Path, clock: list[float]) -> None:
                self.progress_path = progress_path
                self.clock = clock
                self.calls = 0
                self.killed = False

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def communicate(self, timeout=None):
                self.calls += 1
                if self.calls < 3:
                    self.progress_path.write_text(json.dumps({
                        "phase": f"geometry-{self.calls}",
                        "current": self.calls,
                        "total": 2,
                    }))
                    self.clock[0] += 0.06
                    raise subprocess.TimeoutExpired(["worker"], timeout)
                self.clock[0] += 0.06
                return "", ""

            def kill(self):
                self.killed = True

        with tempfile.TemporaryDirectory() as directory:
            progress_path = Path(directory) / "geometry.progress.json"
            clock = [0.0]
            process = ActiveProcess(progress_path, clock)
            with patch("serenity_importer.native.subprocess.Popen", return_value=process), \
                    patch("serenity_importer.native.time.monotonic", side_effect=lambda: clock[0]):
                completed = _run_client_process(
                    ["worker"], cwd=Path(directory), env={}, timeout=0.1,
                    progress_path=progress_path,
                )
            self.assertEqual(completed.returncode, 0)
            self.assertFalse(process.killed)

    @unittest.skipUnless(os.name == "nt", "Windows process error mode")
    def test_engine_inherits_no_dialog_mode_before_worker_starts(self) -> None:
        import ctypes

        previous = ctypes.windll.kernel32.GetErrorMode()
        completed = _run_client_process(
            [sys.executable, "-E", "-c", "import ctypes; print(ctypes.windll.kernel32.GetErrorMode())"],
            cwd=Path.cwd(), env=os.environ.copy(), timeout=15,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(int(completed.stdout) & 0x8003, 0x8003)
        self.assertEqual(ctypes.windll.kernel32.GetErrorMode(), previous)

    def test_engine_timeout_terminates_process_and_reports_failure(self) -> None:
        with self.assertRaisesRegex(NativeSofError, "timed out"):
            _run_client_process([sys.executable, "-c", "import time; time.sleep(10)"],
                                cwd=Path.cwd(), env=os.environ.copy(), timeout=0.1)

    def test_nonzero_exit_cannot_be_mistaken_for_a_successful_saved_result(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runner = self.runner(root)
            output = root / "probe.json"

            def run(command, **_kwargs):
                output.write_text(json.dumps({"success": True}), "utf-8")
                return subprocess.CompletedProcess(command, 0xC0000005, "", "")

            with patch.object(runner, "_environment", return_value={}), \
                    patch("serenity_importer.native._run_client_process", side_effect=run):
                with self.assertRaisesRegex(NativeSofError, "0xC0000005.*access violation"):
                    runner.inspect(output)


if __name__ == "__main__":
    unittest.main()
