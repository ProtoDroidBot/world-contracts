from __future__ import annotations

import contextlib
import io
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from elysian_fsd import cli
from test_client_runtime import write_python_dll


class RuntimeCliTests(unittest.TestCase):
    def test_client_merge_commands_parse_explicit_runtimes_and_apply_gate(self) -> None:
        args = cli.build_parser().parse_args(
            [
                "--client",
                "root-client",
                "merge-client",
                "source-client",
                "--root-python",
                "root-python",
                "--source-python",
                "source-python",
                "--table",
                "types",
                "--table",
                "groups",
                "--compare-matching-values",
                "--apply",
            ]
        )
        self.assertEqual(args.client, "root-client")
        self.assertEqual(args.source, "source-client")
        self.assertEqual(args.table, ["types", "groups"])
        self.assertTrue(args.apply)
        self.assertTrue(args.compare_matching_values)
        self.assertEqual(args.root_python, "root-python")
        self.assertEqual(args.source_python, "source-python")
        rollback = cli.build_parser().parse_args(["rollback-client-merge"])
        self.assertIs(rollback.handler, cli._rollback_client_merge_command)

    def test_native_commands_accept_explicit_python_and_legacy_alias(self) -> None:
        for command in ("runtime", "verify", "prove", "extract"):
            for option in ("--native-python", "--python27"):
                with self.subTest(command=command, option=option):
                    args = cli.build_parser().parse_args([command, option, sys.executable])
                    self.assertEqual(args.native_python, sys.executable)

    def test_runtime_command_emits_validated_machine_readable_abi(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_python_dll(root, tuple(sys.version_info[:2]), struct.calcsize("P") * 8)
            profile = SimpleNamespace(bin_root=root, tq_root=root.parent, build=3502403)
            output = io.StringIO()
            with patch.object(cli, "discover_build_profile", return_value=profile), \
                    patch.object(cli, "ensure_local_directories"), \
                    patch.object(cli, "save_suite_config") as save, \
                    contextlib.redirect_stdout(output):
                result = cli.main(["--client", str(root), "runtime", "--native-python",
                                   sys.executable, "--json", "--save"])
            self.assertEqual(result, 0)
            value = json.loads(output.getvalue())
            self.assertEqual(value["build"], 3502403)
            self.assertEqual(value["version"], list(sys.version_info[:2]))
            self.assertEqual(value["bits"], struct.calcsize("P") * 8)
            self.assertEqual(Path(value["executable"]), Path(sys.executable).resolve())
            self.assertEqual(save.call_args.args[1]["nativePython"], value["executable"])

    def test_runtime_mismatch_fails_without_saving_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_python_dll(root, (2, 7), struct.calcsize("P") * 8)
            profile = SimpleNamespace(bin_root=root, tq_root=root.parent, build=3444265)
            errors = io.StringIO()
            with patch.object(cli, "discover_build_profile", return_value=profile), \
                    patch.object(cli, "ensure_local_directories"), \
                    patch.object(cli, "save_suite_config") as save, \
                    contextlib.redirect_stderr(errors):
                result = cli.main(["runtime", "--native-python", sys.executable, "--save"])
            self.assertEqual(result, 1)
            self.assertIn("Client loaders require CPython 2.7", errors.getvalue())
            self.assertNotIn("Traceback", errors.getvalue())
            save.assert_not_called()


if __name__ == "__main__":
    unittest.main()
