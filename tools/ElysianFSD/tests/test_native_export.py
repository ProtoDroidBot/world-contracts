from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from elysian_fsd.native_export import WORKER_SOURCE


class NativeExportWorkerTests(unittest.TestCase):
    def test_non_iterable_layout_root_is_exported_as_singleton(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_name:
            root = Path(temporary_name)
            (root / "SingletonLoader.py").write_text(
                "class layout(object):\n"
                "    def __init__(self):\n"
                "        self.enabled = True\n"
                "        self.caption = 'activities'\n"
                "def load(_path):\n"
                "    return layout()\n",
                "utf-8",
            )
            worker = root / "worker.py"
            worker.write_text(WORKER_SOURCE, "utf-8")
            output = root / "singleton.jsonl"
            task = root / "task.json"
            result = root / "result.json"
            task.write_text(
                json.dumps(
                    {
                        "tableName": "singleton",
                        "loaderModule": "SingletonLoader",
                        "resourcePath": str(root / "ignored.fsdbinary"),
                        "outputPath": str(output),
                        "rootValueProjection": False,
                        "singletonObjectRoot": False,
                    }
                ),
                "utf-8",
            )
            environment = os.environ.copy()
            environment["PYTHONPATH"] = str(root)
            completed = subprocess.run(
                [sys.executable, str(worker), str(task), str(result)],
                env=environment,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            report = json.loads(result.read_text("utf-8"))
            self.assertTrue(report["success"])
            self.assertEqual(report["rowCount"], 1)
            self.assertEqual(
                json.loads(output.read_text("utf-8")),
                {"caption": "activities", "enabled": True},
            )


if __name__ == "__main__":
    unittest.main()
