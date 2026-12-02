from __future__ import annotations

import json
import os
import pickle
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from serenity_importer.auxiliary import _patch_language_payload
from serenity_importer import sof_worker
from serenity_importer.native import NativeSofRunner


class Python3SofTests(unittest.TestCase):
    def test_geometry_worker_checks_native_preparation_without_loading_objects(self):
        geometry = SimpleNamespace(isGood=True, isPrepared=True, meshCount=1,
                                   GetMeshName=lambda _: "hull", GetMeshAreaCount=lambda _: 2,
                                   GetBoundingBox=lambda _: ((-1., -2., -3.), (1., 2., 3.)),
                                   GetMeshVertexElements=lambda _: [(0, 0)])
        manager = SimpleNamespace(GetResource=Mock(return_value=geometry), Wait=Mock(),
                                  LoadObject=Mock(side_effect=AssertionError("wrong native loader")))
        blue = SimpleNamespace(resMan=manager)
        tri = SimpleNamespace(settings=SimpleNamespace(GetValue=Mock(return_value=2)))
        audio = SimpleNamespace(GetOrCreateManager=lambda: SimpleNamespace(Disable=Mock()))
        tasklet_timeouts = []

        def run_tasklet(_blue, action, timeout=90.0):
            tasklet_timeouts.append(timeout)
            return action()

        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "geometry.json"
            with patch.dict("sys.modules", {"blue": blue, "_trinity_dx11": tri, "_audio2": audio}), \
                 patch.dict(os.environ, {"ELYSIAN_SERENITY_GEOMETRY_PATHS": '["res:/hull.gr2"]'}, clear=True), \
                 patch.object(sof_worker.sys, "argv", ["worker", str(output)]), \
                 patch.object(sof_worker, "initialize_resource_cache"), \
                 patch.object(sof_worker, "initialize_graphics", return_value=(None, None)), \
                 patch.object(sof_worker, "run_in_tasklet", side_effect=run_tasklet):
                self.assertEqual(sof_worker.main(), 0)
                report = json.loads(output.read_text())
                self.assertEqual(report["geometrySettings"]["grannyDeprecationLevel"], 2)
                self.assertEqual(report["geometries"][0]["meshes"][0]["name"], "hull")
                geometry.isPrepared = False
                self.assertEqual(sof_worker.main(), 0)
                report = json.loads(output.read_text())
                self.assertTrue(report["success"])
                self.assertFalse(report["geometries"][0]["prepared"])
                self.assertEqual(report["geometryVerification"]["status"], "reported-errors")
                self.assertEqual(report["geometryVerification"]["failedPaths"], ["res:/hull.gr2"])
        manager.LoadObject.assert_not_called()
        self.assertEqual(tasklet_timeouts, [None, None])

    def test_geometry_worker_reports_loader_errors_and_continues_batch(self):
        geometry = SimpleNamespace(isGood=True, isPrepared=True, meshCount=1,
                                   GetMeshName=lambda _: "hull", GetMeshAreaCount=lambda _: 2,
                                   GetBoundingBox=lambda _: ((-1., -2., -3.), (1., 2., 3.)),
                                   GetMeshVertexElements=lambda _: [(0, 0)])
        manager = SimpleNamespace(
            GetResource=Mock(side_effect=[RuntimeError("bad CMF"), geometry]),
            Wait=Mock(),
        )

        rows = sof_worker.inspect_geometry_resources(
            SimpleNamespace(resMan=manager), ["res:/bad.cmf", "res:/good.cmf"]
        )
        verification = sof_worker.geometry_verification(rows)

        self.assertIn("bad CMF", rows[0]["error"])
        self.assertEqual(rows[1]["meshCount"], 1)
        self.assertEqual(verification["failedPaths"], ["res:/bad.cmf"])

    def test_native_load_requires_object_and_successful_wait(self):
        manager = SimpleNamespace(LoadObject=Mock(return_value=object()),
                                  Wait=Mock(side_effect=RuntimeError("child resource failed")))
        with self.assertRaisesRegex(RuntimeError, "child resource failed"):
            sof_worker.load_object(SimpleNamespace(resMan=manager), "res:/object.black")
        manager.Wait.side_effect = None
        manager.LoadObject.return_value = None
        with self.assertRaisesRegex(RuntimeError, "returned None"):
            sof_worker.load_object(SimpleNamespace(resMan=manager), "res:/object.black")

    def test_frontier_scheduler_runs_blocking_work_in_native_tasklet(self):
        task = SimpleNamespace(alive=True, kill=Mock())
        pending = []
        inside = []

        def create(function, args, kwargs):
            pending.append(lambda: function(*args, **kwargs))
            return task

        def pump():
            inside.append(True)
            pending.pop()()
            inside.pop()
            task.alive = False

        blue = SimpleNamespace(pyos=SimpleNamespace(CreateTasklet=create),
                               os=SimpleNamespace(Pump=pump))
        with patch.dict("sys.modules", {"stackless": None}):
            value = sof_worker.run_in_tasklet(blue, lambda: bool(inside))
        self.assertTrue(value)

    def test_legacy_stackless_scheduler_remains_supported(self):
        task = SimpleNamespace(alive=True, kill=Mock())
        pending = []

        def create(function):
            def schedule():
                pending.append(function)
                return task
            return schedule

        def pump():
            pending.pop()()
            task.alive = False

        blue = SimpleNamespace(os=SimpleNamespace(Pump=pump),
                               pyos=SimpleNamespace(CreateTasklet=Mock(side_effect=AssertionError("legacy path"))))
        with patch.dict("sys.modules", {"stackless": SimpleNamespace(tasklet=create)}), \
             patch.object(sof_worker.sys, "version_info", (2, 7, 1)):
            self.assertEqual(sof_worker.run_in_tasklet(blue, lambda: 42), 42)

    def test_resource_tasklet_timeout_kills_work_and_fails(self):
        task = SimpleNamespace(alive=True, kill=Mock())
        blue = SimpleNamespace(pyos=SimpleNamespace(CreateTasklet=lambda *args: task),
                               os=SimpleNamespace(Pump=Mock()))
        with patch.object(sof_worker.time, "monotonic", side_effect=[0, 91]):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                sof_worker.run_in_tasklet(blue, lambda: 42)
        task.kill.assert_called_once()

    def test_resource_overlay_is_local_first_and_disables_downloads(self):
        paths = SimpleNamespace(IsFileSystemRegistered=Mock(return_value=True),
                                SetSearchPath=Mock(), UnregisterFileSystem=Mock(),
                                RegisterFileSystemAfterLocal=Mock())
        cache = SimpleNamespace(cacheFolder="", server="live-server", backupServer="backup")
        with tempfile.TemporaryDirectory() as temporary:
            environment = {"ELYSIAN_SERENITY_RESOURCE_OVERLAY": temporary,
                           "ELYSIAN_SERENITY_TARGET_RESFILES": "private-cache",
                           "ELYSIAN_CLIENT_RESOURCE_SERVER": "override-server"}
            with patch.dict(os.environ, environment, clear=True), \
                 patch.object(sof_worker.os.path, "isfile", return_value=False):
                sof_worker.initialize_resource_cache(SimpleNamespace(paths=paths, remoteFileCache=cache))
            paths.SetSearchPath.assert_called_once_with("res", temporary)
        paths.UnregisterFileSystem.assert_called_once_with("Remote")
        paths.RegisterFileSystemAfterLocal.assert_called_once_with("Remote")
        self.assertEqual(cache.cacheFolder, "private-cache")
        self.assertEqual((cache.server, cache.backupServer), ("", ""))

    def test_safe_values_are_json_serializable(self):
        value = {b"name": b"Frontier", "number": 2 ** 65, "nested": [b"\xff", "東京"]}
        result = sof_worker.safe(value)
        self.assertEqual(json.loads(json.dumps(result))["name"], "Frontier")
        self.assertEqual(result["number"], 2 ** 65)

    def test_worker_writes_failure_report_as_utf8_text(self):
        with tempfile.TemporaryDirectory() as temporary:
            result_path = Path(temporary) / "result.json"
            with patch.object(sof_worker.sys, "argv", ["sof_worker.py", str(result_path)]), \
                 patch.dict("sys.modules", {"blue": None}):
                status = sof_worker.main()
            report = json.loads(result_path.read_text("utf-8"))
        self.assertEqual(status, 1)
        self.assertFalse(report["success"])
        self.assertEqual(report["pythonVersion"][0], 3)
        self.assertIn("blue", report["error"])

    def test_cache_initialization_preserves_frontier_resource_server(self):
        cache = SimpleNamespace(cacheFolder="", server="frontier-server", backupServer="backup")
        blue = SimpleNamespace(remoteFileCache=cache,
                               paths=SimpleNamespace(IsFileSystemRegistered=lambda _: True))
        with patch.dict(os.environ, {"ELYSIAN_SERENITY_TARGET_RESFILES": "cache"}, clear=True), \
             patch.object(sof_worker.os.path, "isfile", return_value=False):
            sof_worker.initialize_resource_cache(blue)
        self.assertEqual(cache.server, "frontier-server")
        self.assertEqual(cache.backupServer, "backup")

    def test_merge_request_does_not_mutate_process_environment(self):
        runner = NativeSofRunner.__new__(NativeSofRunner)
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "result.json"
            with patch.object(runner, "inspect", return_value={"merge": {"added": {}}, "reloadedNames": {}}) as inspect, \
                 patch.dict(os.environ, {"ELYSIAN_SERENITY_MERGE_REQUEST": "unrelated"}):
                runner.merge(output, Path(temporary) / "aggregate.black", {})
                self.assertEqual(os.environ["ELYSIAN_SERENITY_MERGE_REQUEST"], "unrelated")
            self.assertEqual(inspect.call_args.kwargs["merge_request"], output.with_suffix(".merge-request.json"))


class FrontierLocalizationTests(unittest.TestCase):
    def test_protocol_four_preserves_existing_message_metadata(self):
        original = {17: ("Existing", {"role": "type"}, None)}
        payload = pickle.dumps(("en-us", original), protocol=4)
        compiled = _patch_language_payload(payload, {42: "Frontier 東京"})
        self.assertEqual(compiled[:2], b"\x80\x04")
        language, messages = pickle.loads(compiled)
        self.assertEqual(language, "en-us")
        self.assertEqual(messages[17], original[17])
        self.assertEqual(messages[42], ("Frontier 東京", None, None))

    def test_protocol_zero_preserves_donor_placeholder_metadata(self):
        payload = pickle.dumps(("en-us", {17: ("Existing", None, None)}), protocol=0)
        addition = (
            "Donor {name}",
            None,
            {"{name}": {"variableType": 10, "args": 0}},
        )

        compiled = _patch_language_payload(payload, {42: addition})
        language, messages = pickle.loads(compiled)

        self.assertEqual(language, "en-us")
        self.assertEqual(messages[17], ("Existing", None, None))
        self.assertEqual(messages[42], addition)


if __name__ == "__main__":
    unittest.main()
