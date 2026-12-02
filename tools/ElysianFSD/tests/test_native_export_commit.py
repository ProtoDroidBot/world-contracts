from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from elysian_fsd.native_export import NativeExportError, export_client_tables


class NativeExportCommitTests(unittest.TestCase):
    def profile(self, root: Path):
        tables = {
            name: SimpleNamespace(name=name, loader_module=f"{name}Loader",
                                  resource_path=root / f"{name}.fsdbinary")
            for name in ("one", "two")
        }
        return SimpleNamespace(bin_root=root, tables=tables, table=lambda name: tables[name])

    def worker(self, success: bool):
        def run(command, **_kwargs):
            task = json.loads(Path(command[2]).read_text("utf-8"))
            self.assertTrue(Path(command[1]).is_absolute())
            self.assertTrue(Path(command[2]).is_absolute())
            self.assertTrue(Path(command[3]).is_absolute())
            self.assertTrue(Path(task["outputPath"]).is_absolute())
            Path(task["outputPath"]).write_text('{"new":true}\n', "utf-8")
            Path(command[3]).write_text(json.dumps({"success": success}), "utf-8")
            return subprocess.CompletedProcess(command, 0 if success else 0xC0000005, b"", b"")
        return run

    def test_relative_destination_is_resolved_before_changing_worker_directory(self) -> None:
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            relative = root.relative_to(Path.cwd())
            with patch("elysian_fsd.native_export.resolve_client_python", return_value=Path(sys.executable)), \
                    patch("elysian_fsd.native_export._profile_overrides", return_value={}), \
                    patch("elysian_fsd.native_export.subprocess.run", side_effect=self.worker(True)):
                result = export_client_tables(self.profile(root), ["one"], destination=relative)
            self.assertEqual(result, root)
            self.assertEqual((root / "one.jsonl").read_text("utf-8"), '{"new":true}\n')

    def test_failed_worker_preserves_previous_cache_even_if_it_wrote_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            existing = root / "one.jsonl"
            existing.write_text('{"old":true}\n', "utf-8")
            metadata = root / "_elysian_export.json"
            metadata.write_text('{"previous":true}', "utf-8")
            with patch("elysian_fsd.native_export.resolve_client_python", return_value=Path(sys.executable)), \
                    patch("elysian_fsd.native_export._profile_overrides", return_value={}), \
                    patch("elysian_fsd.native_export.subprocess.run", side_effect=self.worker(False)):
                with self.assertRaisesRegex(NativeExportError, "0xC0000005"):
                    export_client_tables(self.profile(root), ["one"], destination=root)
            self.assertEqual(existing.read_text("utf-8"), '{"old":true}\n')
            self.assertEqual(metadata.read_text("utf-8"), '{"previous":true}')
            self.assertFalse(list(root.glob(".elysian-fsd-export-*")))

    def test_repeated_table_names_do_not_mark_incomplete_export_complete(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch("elysian_fsd.native_export.resolve_client_python", return_value=Path(sys.executable)), \
                    patch("elysian_fsd.native_export._profile_overrides", return_value={}), \
                    patch("elysian_fsd.native_export.subprocess.run", side_effect=self.worker(True)), \
                    patch("elysian_fsd.native_export.export_info_bubble_tables") as static_export:
                export_client_tables(self.profile(root), ["one", "one"], destination=root)
            self.assertEqual((root / "one.jsonl").read_text("utf-8"), '{"new":true}\n')
            self.assertFalse((root / "two.jsonl").exists())
            self.assertFalse((root / "_elysian_export.json").exists())
            static_export.assert_not_called()


if __name__ == "__main__":
    unittest.main()
