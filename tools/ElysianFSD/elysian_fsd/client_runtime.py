"""Run generated client extensions in a matching, isolated Python process.

The desktop tools' Python version is independent of the client's extension ABI.
In particular Frontier 3502403 ships 64-bit CPython 3.12 extensions. Never import
those into an arbitrary Python 3 interpreter (or the former Python 2.7 worker).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


class ClientRuntimeError(RuntimeError):
    pass


@dataclass(frozen=True)
class ClientRuntime:
    version: tuple[int, int]
    bits: int
    dll_path: Path

    @property
    def label(self) -> str:
        return f"CPython {self.version[0]}.{self.version[1]} ({self.bits}-bit)"


def detect_client_runtime(bin_root: Path) -> ClientRuntime:
    """Inspect the versioned Python DLL and its PE machine without loading it."""
    bin_root = Path(bin_root)
    candidates = []
    for path in bin_root.glob("*.dll"):
        match = re.fullmatch(r"python([23])(\d+)(_d)?\.dll", path.name, re.I)
        if match:
            if match[3]:
                raise ClientRuntimeError(f"Debug Python client runtime is unsupported: {path}")
            candidates.append((path, (int(match[1]), int(match[2]))))
    if len(candidates) != 1:
        detail = ", ".join(path.name for path, _ in candidates) or "none found"
        raise ClientRuntimeError(
            f"Expected one versioned client Python DLL in {bin_root}; {detail}"
        )
    path, version = candidates[0]
    try:
        with path.open("rb") as stream:
            header = stream.read(64)
            if len(header) != 64 or header[:2] != b"MZ":
                raise ValueError("missing DOS header")
            stream.seek(struct.unpack_from("<I", header, 60)[0])
            pe = stream.read(6)
            if pe[:4] != b"PE\0\0":
                raise ValueError("missing PE header")
            machine = struct.unpack_from("<H", pe, 4)[0]
            if machine not in (0x14C, 0x8664):
                raise ValueError(f"unsupported machine 0x{machine:04x}")
    except (OSError, ValueError, struct.error) as exc:
        raise ClientRuntimeError(f"Cannot inspect client Python DLL {path}: {exc}") from exc
    return ClientRuntime(version, 64 if machine == 0x8664 else 32, path)


def _clean_environment() -> dict[str, str]:
    blocked = {"PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONEXECUTABLE",
               "__PYVENV_LAUNCHER__"}
    return {key: value for key, value in os.environ.items() if key.upper() not in blocked}


def native_worker_environment(bin_root: Path) -> dict[str, str]:
    """Keep the interpreter's stdlib intact and register client paths after startup.

    Loading code.ccp through PYTHONPATH can shadow an external interpreter's
    standard library before the worker starts. The bootstrap instead appends
    client paths explicitly, which also works for Python's embeddable ._pth mode.
    """
    bin_root = Path(bin_root).resolve()
    environment = _clean_environment()
    import_paths = [bin_root, bin_root.parent / "code.ccp", bin_root / "packages"]
    environment["ELYSIAN_CLIENT_IMPORT_PATHS"] = json.dumps(
        [str(path) for path in import_paths if path.exists()]
    )
    environment["ELYSIAN_CLIENT_DLL_DIRS"] = json.dumps([str(bin_root)])
    environment["PATH"] = str(bin_root) + os.pathsep + environment.get("PATH", "")
    environment["PYTHONNOUSERSITE"] = "1"
    environment["PYTHONUTF8"] = "1"
    return environment


# Kept Python 2.7 compatible for older clients. Handles must remain alive until
# all native objects have been finalized; a with-block closes DLL paths too soon.
WORKER_BOOTSTRAP = r'''
import json
import os
import sys
if os.name == "nt":
    import ctypes
    _elysian_kernel32 = ctypes.windll.kernel32
    # SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX.
    # Install before importing client extensions so a rejected binary returns
    # an exit status instead of blocking the entire batch on a Windows dialog.
    _elysian_previous_error_mode = _elysian_kernel32.SetErrorMode(0x8003)
    _elysian_kernel32.SetErrorMode(_elysian_previous_error_mode | 0x8003)
    try:
        # WER_FAULT_REPORTING_NO_UI; this setting affects only this worker.
        _elysian_kernel32.WerSetFlags(0x0020)
    except (AttributeError, OSError):
        pass
_elysian_dll_handles = []
for _elysian_path in json.loads(os.environ.get("ELYSIAN_CLIENT_DLL_DIRS", "[]")):
    if hasattr(os, "add_dll_directory"):
        _elysian_dll_handles.append(os.add_dll_directory(_elysian_path))
for _elysian_path in json.loads(os.environ.get("ELYSIAN_CLIENT_IMPORT_PATHS", "[]")):
    if _elysian_path not in sys.path:
        sys.path.append(_elysian_path)
'''


def native_process_error(completed: subprocess.CompletedProcess, context: str) -> str:
    """Describe abrupt worker exits even when a native crash cannot write JSON."""
    code = int(completed.returncode)
    status = code & 0xFFFFFFFF
    reason = {
        0xC0000005: "access violation",
        0xC000001D: "illegal instruction",
        0xC000007B: "invalid image / incompatible architecture",
        0xC0000135: "required DLL missing",
        0xC0000409: "native fail-fast / stack buffer overrun",
    }.get(status)
    message = f"{context} exited {code} (0x{status:08X}"
    message += f": {reason})" if reason else ")"
    stderr = completed.stderr or b""
    detail = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else str(stderr)
    return message + (f": {detail.strip()}" if detail.strip() else "")


_PROBE_SOURCE = (
    "import json,struct,sys; print(json.dumps({'version':list(sys.version_info[:2]),"
    "'bits':struct.calcsize('P')*8,'executable':sys.executable,"
    "'implementation':getattr(getattr(sys,'implementation',None),'name','cpython')}))"
)


def _registered_python_candidates(runtime: ClientRuntime) -> list[Path]:
    """Read CPython installations from both Windows registry views.

    The GUI inherits Explorer's PATH, which can contain only Store aliases even
    when a matching interpreter is installed. Registry entries are candidates,
    not proof of their version or architecture; the subprocess probe checks both.
    """
    try:
        import winreg
    except ImportError:
        return []
    version = ".".join(map(str, runtime.version))
    candidates = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            for tag in (version, f"{version}-{runtime.bits}"):
                try:
                    with winreg.OpenKey(hive, rf"Software\Python\PythonCore\{tag}\InstallPath",
                                        0, winreg.KEY_READ | view) as key:
                        for value_name in ("ExecutablePath", ""):
                            try:
                                value, _kind = winreg.QueryValueEx(key, value_name)
                            except OSError:
                                continue
                            if isinstance(value, str) and value.strip():
                                path = Path(os.path.expandvars(value.strip().strip('"')))
                                candidates.append(path if value_name else path / "python.exe")
                except OSError:
                    continue
    return candidates


def _windows_python_candidates(runtime: ClientRuntime) -> list[Path]:
    """Find registered and conventional installs without depending on PATH."""
    if os.name != "nt":
        return []
    candidates = _registered_python_candidates(runtime)
    tag = "".join(map(str, runtime.version))
    folders = (f"Python{tag}", f"Python{tag}-{runtime.bits}")
    drive = os.environ.get("SystemDrive") or Path(sys.executable).anchor
    if drive:
        root = Path(drive + os.sep) if drive.endswith(":") else Path(drive)
        candidates.extend(root / folder / "python.exe" for folder in folders)
    for variable in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        if os.environ.get(variable):
            root = Path(os.environ[variable])
            candidates.extend(root / folder / "python.exe" for folder in folders)
    if os.environ.get("LOCALAPPDATA"):
        local = Path(os.environ["LOCALAPPDATA"])
        candidates.extend(local / "Programs" / "Python" / folder / "python.exe" for folder in folders)
        version = ".".join(map(str, runtime.version))
        candidates.append(local / "Python" / f"pythoncore-{version}-{runtime.bits}" / "python.exe")
    available = []
    for path in candidates:
        try:
            if path.is_file():
                available.append(path)
        except OSError:
            # Stale registrations and installations owned by another account
            # must not prevent trying other valid interpreters.
            continue
    return available


def resolve_client_python(bin_root: Path, executable: Path | None = None) -> Path:
    """Find and validate a CPython executable with the client's exact minor ABI.

    Explicit arguments and ELYSIAN_NATIVE_PYTHON are authoritative: an invalid
    override produces a useful error rather than silently selecting another ABI.
    """
    runtime = detect_client_runtime(bin_root)
    from .evejs import load_suite_config
    from .paths import REPO_ROOT

    override = executable or os.environ.get("ELYSIAN_NATIVE_PYTHON")
    candidates: list[tuple[str, list[str]]] = []
    if override:
        candidates.append((str(override), []))
    else:
        configured = load_suite_config(REPO_ROOT).get("nativePython")
        if configured:
            candidates.append((str(configured), []))
        tag = "".join(map(str, runtime.version))
        for variable in (f"ELYSIAN_PYTHON{tag}", f"EVEJS_FRONTIER_PYTHON{tag}"):
            if os.environ.get(variable):
                candidates.append((os.environ[variable], []))
        if not getattr(sys, "frozen", False):
            candidates.append((sys.executable, []))
        root = REPO_ROOT / "tools" / ".elysian-suite" / "runtime"
        for candidate in (
            root / f"python{tag}" / "python.exe",
            root / "python3" / "python.exe",
            root / "venv" / "Scripts" / "python.exe",
            root.parent / "venv" / "Scripts" / "python.exe",
            REPO_ROOT / "_local" / f"frontier-python{tag}" / "Scripts" / "python.exe",
        ):
            if candidate.is_file():
                candidates.append((str(candidate), []))
        if runtime.version == (2, 7):
            from .paths import default_python27

            candidates.append((str(default_python27()), []))
        candidates.extend((str(path), []) for path in _windows_python_candidates(runtime))
        launcher = shutil.which("py.exe") or shutil.which("py")
        if launcher:
            candidates.append((launcher, [f"-{runtime.version[0]}.{runtime.version[1]}"]))
        for name in (f"python{runtime.version[0]}.{runtime.version[1]}", "python3", "python"):
            candidate = shutil.which(name)
            if candidate:
                candidates.append((candidate, []))
    failures = []
    seen = set()
    for command, arguments in candidates:
        identity = (command.casefold(), tuple(arguments))
        if identity in seen:
            continue
        seen.add(identity)
        try:
            result = subprocess.run(
                [command, *arguments, "-E", "-s", "-c", _PROBE_SOURCE],
                env=_clean_environment(), capture_output=True, timeout=15,
                check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode:
                raise ValueError(result.stderr.decode("utf-8", "replace").strip() or
                                 f"exit {result.returncode}")
            value = json.loads(result.stdout.decode("utf-8"))
            if (tuple(value["version"]) != runtime.version or value["bits"] != runtime.bits
                    or value["implementation"] != "cpython"):
                raise ValueError(
                    f"found {value['implementation']} {'.'.join(map(str, value['version']))} "
                    f"({value['bits']}-bit)"
                )
            return Path(value["executable"]).resolve()
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            failures.append(f"{command}: {exc}")
    raise ClientRuntimeError(
        f"Client loaders require {runtime.label} ({runtime.dll_path.name}). "
        f"Install a matching interpreter or set ELYSIAN_PYTHON{''.join(map(str, runtime.version))} "
        "to its python.exe. Set ELYSIAN_NATIVE_PYTHON only to force one interpreter "
        "for every client; importing between different Python versions needs separate runtimes. "
        + " | ".join(failures)
    )
