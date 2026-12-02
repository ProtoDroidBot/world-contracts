from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from elysian_fsd import client_runtime
from elysian_fsd.client_runtime import (
    ClientRuntime, ClientRuntimeError, WORKER_BOOTSTRAP, detect_client_runtime, native_worker_environment,
    resolve_client_python,
)


def write_python_dll(root: Path, version: tuple[int, int], bits: int) -> Path:
    payload = bytearray(134)
    payload[:2] = b"MZ"
    struct.pack_into("<I", payload, 60, 128)
    payload[128:132] = b"PE\0\0"
    struct.pack_into("<H", payload, 132, 0x8664 if bits == 64 else 0x14C)
    path = root / f"python{version[0]}{version[1]}.dll"
    path.write_bytes(payload)
    return path


class ClientRuntimeTests(unittest.TestCase):
    def test_discovers_python27_when_path_only_has_incompatible_store_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            write_python_dll(root, (2, 7), 64)
            installed = root / "Python27" / "python.exe"
            store = str(root / "WindowsApps" / "python.exe")
            stack.enter_context(patch.dict(os.environ, {"PATH": str(Path(store).parent)}, clear=True))
            stack.enter_context(patch("elysian_fsd.evejs.load_suite_config", return_value={}))
            stack.enter_context(patch("elysian_fsd.paths.REPO_ROOT", root / "repo"))
            stack.enter_context(patch("elysian_fsd.paths.default_python27", return_value=root / "missing.exe"))
            discovery = stack.enter_context(patch.object(
                client_runtime, "_windows_python_candidates", return_value=[installed]))
            stack.enter_context(patch.object(client_runtime.shutil, "which", side_effect=
                lambda name: store if name in {"python", "python3"} else None))

            def probe(command, **kwargs):
                version = [2, 7] if command[0] == str(installed) else [3, 14]
                payload = {"version": version, "bits": 64, "implementation": "cpython",
                           "executable": command[0]}
                return subprocess.CompletedProcess(command, 0, json.dumps(payload).encode(), b"")

            run = stack.enter_context(patch.object(client_runtime.subprocess, "run", side_effect=probe))
            self.assertEqual(resolve_client_python(root), installed.resolve())
            discovery.assert_called_once_with(detect_client_runtime(root))
            self.assertNotIn(store, [call.args[0][0] for call in run.call_args_list])

    def test_discovered_python27_is_probed_for_bitness_before_selection(self) -> None:
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            write_python_dll(root, (2, 7), 64)
            wrong = root / "Python27-32" / "python.exe"
            matching = root / "Python27-64" / "python.exe"
            stack.enter_context(patch.dict(os.environ, {}, clear=True))
            stack.enter_context(patch("elysian_fsd.evejs.load_suite_config", return_value={}))
            stack.enter_context(patch("elysian_fsd.paths.REPO_ROOT", root / "repo"))
            stack.enter_context(patch("elysian_fsd.paths.default_python27", return_value=root / "missing.exe"))
            stack.enter_context(patch.object(client_runtime, "_windows_python_candidates",
                                            return_value=[wrong, matching]))
            stack.enter_context(patch.object(client_runtime.shutil, "which", return_value=None))

            def probe(command, **kwargs):
                candidate = command[0]
                payload = {"version": [2, 7] if candidate in {str(wrong), str(matching)} else [3, 14],
                           "bits": 32 if candidate == str(wrong) else 64,
                           "implementation": "cpython", "executable": candidate}
                return subprocess.CompletedProcess(command, 0, json.dumps(payload).encode(), b"")

            run = stack.enter_context(patch.object(client_runtime.subprocess, "run", side_effect=probe))
            self.assertEqual(resolve_client_python(root), matching.resolve())
            candidates = [call.args[0][0] for call in run.call_args_list]
            self.assertIn(str(wrong), candidates)
            self.assertLess(candidates.index(str(wrong)), candidates.index(str(matching)))

    def test_invalid_explicit_runtime_does_not_fall_back_to_discovery(self) -> None:
        for use_environment in (False, True):
            with self.subTest(environment=use_environment), tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
                root = Path(directory)
                write_python_dll(root, (2, 7), 64)
                override = root / "chosen-python314.exe"
                environment = {"ELYSIAN_NATIVE_PYTHON": str(override)} if use_environment else {}
                stack.enter_context(patch.dict(os.environ, environment, clear=True))
                discovery = stack.enter_context(patch.object(client_runtime, "_windows_python_candidates"))
                which = stack.enter_context(patch.object(client_runtime.shutil, "which"))
                payload = {"version": [3, 14], "bits": 64, "implementation": "cpython",
                           "executable": str(override)}
                run = stack.enter_context(patch.object(client_runtime.subprocess, "run", return_value=
                    subprocess.CompletedProcess([], 0, json.dumps(payload).encode(), b"")))
                with self.assertRaisesRegex(ClientRuntimeError, r"require CPython 2\.7 .*found cpython 3\.14"):
                    resolve_client_python(root, None if use_environment else override)
                self.assertEqual(run.call_count, 1)
                self.assertEqual(run.call_args.args[0][0], str(override))
                discovery.assert_not_called()
                which.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows conventional install discovery")
    def test_windows_discovery_finds_system_and_per_user_installs_without_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            system_drive = root / "system-drive"
            local_appdata = root / "local-appdata"
            expected = [system_drive / "Python27" / "python.exe",
                        local_appdata / "Programs" / "Python" / "Python27" / "python.exe"]
            for path in expected:
                path.parent.mkdir(parents=True)
                path.write_bytes(b"candidate; must be ABI-probed before use")
            runtime = ClientRuntime((2, 7), 64, root / "python27.dll")
            with patch.dict(os.environ, {"SystemDrive": str(system_drive),
                                         "LOCALAPPDATA": str(local_appdata)}, clear=True), patch.object(
                client_runtime, "_registered_python_candidates", return_value=[]
            ):
                found = client_runtime._windows_python_candidates(runtime)
            self.assertCountEqual(found, expected)

    @unittest.skipUnless(os.name == "nt", "Windows installation discovery")
    def test_windows_discovery_skips_inaccessible_registered_installation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            denied = root / "Other User" / "Python312" / "python.exe"
            available = root / "Available Python312" / "python.exe"
            available.parent.mkdir()
            available.write_bytes(b"candidate; must be ABI-probed before use")
            runtime = ClientRuntime((3, 12), 64, root / "python312.dll")
            original_is_file = Path.is_file

            def is_file(path):
                if path == denied:
                    raise PermissionError("The registered installation is inaccessible")
                return original_is_file(path)

            with patch.dict(os.environ, {"SystemDrive": str(root)}, clear=True), patch.object(
                client_runtime, "_registered_python_candidates", return_value=[denied, available]
            ), patch.object(Path, "is_file", autospec=True, side_effect=is_file):
                found = client_runtime._windows_python_candidates(runtime)
            self.assertEqual(found, [available])

    def test_registry_discovery_reads_user_and_machine_views_and_ignores_missing_keys(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            per_user = root / "User Python" / "python.exe"
            machine_install = root / "Machine Python"
            opened = []

            class Key:
                def __init__(self, values):
                    self.values = values

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

            def open_key(hive, key, reserved, access):
                opened.append((hive, access))
                if hive == "user" and access == 0x101 and key.endswith("2.7\\InstallPath"):
                    return Key({"ExecutablePath": f'"{per_user}"'})
                if hive == "machine" and access == 0x201 and key.endswith("2.7-64\\InstallPath"):
                    return Key({"": str(machine_install)})
                raise FileNotFoundError(key)

            def query_value(key, name):
                if name not in key.values:
                    raise FileNotFoundError(name)
                return key.values[name], 1

            registry = SimpleNamespace(HKEY_CURRENT_USER="user", HKEY_LOCAL_MACHINE="machine",
                KEY_READ=1, KEY_WOW64_64KEY=0x100, KEY_WOW64_32KEY=0x200,
                OpenKey=open_key, QueryValueEx=query_value)
            runtime = ClientRuntime((2, 7), 64, root / "python27.dll")
            with patch.dict(sys.modules, {"winreg": registry}):
                found = client_runtime._registered_python_candidates(runtime)
            self.assertCountEqual(found, [per_user, machine_install / "python.exe"])
            self.assertEqual(set(opened), {("user", 0x101), ("user", 0x201),
                                           ("machine", 0x101), ("machine", 0x201)})

    @unittest.skipUnless(os.name == "nt", "Windows worker error-mode contract")
    def test_worker_disables_windows_crash_dialogs_before_importing_loaders(self) -> None:
        source = WORKER_BOOTSTRAP + '''
from ctypes import wintypes
kernel = ctypes.windll.kernel32
kernel.GetCurrentProcess.restype = wintypes.HANDLE
kernel.WerGetFlags.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
flags = wintypes.DWORD()
result = kernel.WerGetFlags(kernel.GetCurrentProcess(), ctypes.byref(flags))
print(json.dumps({"errorMode": kernel.GetErrorMode(), "werResult": result, "werFlags": flags.value}))
'''
        process = subprocess.run([sys.executable, "-c", source], capture_output=True,
                                 check=False, timeout=15)
        self.assertEqual(process.returncode, 0, process.stderr)
        value = json.loads(process.stdout)
        self.assertEqual(value["errorMode"] & 0x8003, 0x8003)
        self.assertEqual(value["werResult"], 0)
        self.assertEqual(value["werFlags"] & 0x20, 0x20)

    def test_detects_frontier_minor_abi_and_ignores_stable_abi_dll(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dll = write_python_dll(root, (3, 12), 64)
            (root / "python3.dll").write_bytes(b"not the versioned runtime")
            runtime = detect_client_runtime(root)
            self.assertEqual(runtime.version, (3, 12))
            self.assertEqual(runtime.bits, 64)
            self.assertEqual(runtime.dll_path, dll)

    def test_rejects_placeholder_or_ambiguous_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "python312.dll").write_bytes(b"\0")
            with self.assertRaisesRegex(ClientRuntimeError, "Cannot inspect"):
                detect_client_runtime(root)
            write_python_dll(root, (3, 12), 64)
            write_python_dll(root, (2, 7), 64)
            with self.assertRaisesRegex(ClientRuntimeError, "Expected one"):
                detect_client_runtime(root)

    def test_explicit_interpreter_is_validated_before_client_imports(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_python_dll(root, tuple(sys.version_info[:2]), struct.calcsize("P") * 8)
            self.assertEqual(resolve_client_python(root, Path(sys.executable)),
                             Path(sys.executable).resolve())

    def test_rejects_minor_version_and_bitness_mismatches(self) -> None:
        for version, bits in [((2, 7), struct.calcsize("P") * 8),
                              (tuple(sys.version_info[:2]), 32 if struct.calcsize("P") == 8 else 64)]:
            with self.subTest(version=version, bits=bits), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                write_python_dll(root, version, bits)
                with self.assertRaisesRegex(ClientRuntimeError, "Set ELYSIAN_NATIVE_PYTHON"):
                    resolve_client_python(root, Path(sys.executable))

    def test_environment_does_not_shadow_worker_standard_library(self) -> None:
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ, {"PYTHONHOME": "old-python27", "PYTHONPATH": "old-code.ccp"}
        ):
            root = Path(directory)
            bin_root = root / "bin64"
            bin_root.mkdir()
            (root / "code.ccp").write_bytes(b"archive")
            environment = native_worker_environment(bin_root)
            self.assertNotIn("PYTHONHOME", environment)
            self.assertNotIn("PYTHONPATH", environment)
            self.assertEqual(json.loads(environment["ELYSIAN_CLIENT_DLL_DIRS"]), [str(bin_root)])
            self.assertEqual(json.loads(environment["ELYSIAN_CLIENT_IMPORT_PATHS"]),
                             [str(bin_root), str(root / "code.ccp")])


if __name__ == "__main__":
    unittest.main()
