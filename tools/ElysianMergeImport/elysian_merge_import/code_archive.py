"""Convert selected donor-only Python 2 ``code.ccp`` modules for Python 3.

The old EVE archive format stores zlib-wrapped Python 2 ``.pyc`` files as
``.pyj`` members.  A modern Frontier archive stores ordinary Python 3
``.pyc`` members.  Bytecode is tied to a CPython minor version, so the only
safe bridge is source-to-source:

``.pyj -> Python 2 .pyc -> decompiled source -> 2to3 -> target Python .pyc``

This module deliberately never replaces an existing target member.  Compiling
proves that the translated source is valid for the target ABI; it does not
claim that an old EVE API still exists in Frontier.
"""
from __future__ import annotations

import fnmatch
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize
import zipfile
import zlib
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable

from elysian_fsd.client_runtime import (
    ClientRuntimeError,
    detect_client_runtime,
    native_process_error,
    resolve_client_python,
)
from elysian_fsd.hashing import sha256_file
from elysian_fsd.models import BuildProfile


MAX_BYTECODE_MEMBER = 64 * 1024 * 1024
CODE_REPORT_FORMAT = "elysian-python2-code-archive-conversion-v1"


class CodeArchiveError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class CodeArchiveAnalysis:
    state: str = "not-analyzed"
    source_format: str = "unknown"
    target_format: str = "unknown"
    source_runtime: str = "unknown"
    target_runtime: str = "unknown"
    source_modules: int = 0
    target_modules: int = 0
    source_only_modules: int = 0
    colliding_modules: int = 0
    ambiguous_source_modules: int = 0
    reason: str = ""

    @property
    def can_convert(self) -> bool:
        return self.state == "convertible" and self.source_only_modules > 0


@dataclass(frozen=True, slots=True)
class ConvertedCodeModule:
    source_member: str
    target_member: str
    source_sha256: str
    translated_source_sha256: str
    compiled_sha256: str
    package_initializer: bool = False


@dataclass(slots=True)
class PreparedCodeArchive:
    target_path: Path
    staged_path: Path
    original_sha256: str
    replacement_sha256: str
    selected_patterns: tuple[str, ...]
    converted: list[ConvertedCodeModule] = field(default_factory=list)
    report_path: Path | None = None

    def report(self) -> dict:
        return {
            "format": CODE_REPORT_FORMAT,
            "status": "converted",
            "targetPath": str(self.target_path),
            "stagedPath": str(self.staged_path),
            "originalSha256": self.original_sha256,
            "replacementSha256": self.replacement_sha256,
            "selectedPatterns": list(self.selected_patterns),
            "convertedModules": len(self.converted),
            "modules": [asdict(item) for item in self.converted],
            "verification": {
                "targetMembersPreserved": True,
                "targetCollisionsOverwritten": 0,
                "targetBytecodeCompileVerified": True,
                "runtimeImportsExecuted": False,
            },
            "warning": (
                "Automatic translation verifies Python 3 syntax and bytecode only. "
                "It does not prove that the donor module's EVE APIs still exist in "
                "the target client."
            ),
        }


@dataclass(frozen=True, slots=True)
class _ArchiveInventory:
    path: Path
    format: str
    members: dict[str, zipfile.ZipInfo]
    ambiguous: frozenset[str]


def parse_code_module_patterns(
    value: str | Iterable[str] | None,
) -> tuple[str, ...]:
    """Normalize comma/semicolon/whitespace-separated archive module globs."""

    if value is None:
        return ()
    pieces = (
        re.split(r"[,;\s]+", value)
        if isinstance(value, str)
        else [str(item) for item in value]
    )
    result: list[str] = []
    seen: set[str] = set()
    for raw in pieces:
        pattern = raw.strip().replace("\\", "/").lstrip("/")
        if not pattern:
            continue
        if pattern.startswith("../") or "/../" in pattern or pattern == "..":
            raise ValueError(f"Module pattern escapes the archive: {raw!r}")
        folded = pattern.casefold()
        if folded not in seen:
            seen.add(folded)
            result.append(pattern)
    return tuple(result)


def _canonical_member(name: str) -> str | None:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        return None
    suffix = path.suffix.casefold()
    if suffix not in {".pyj", ".pyc"}:
        return None
    return (path.with_suffix(".pyc").as_posix()).casefold()


def _inventory(path: Path) -> _ArchiveInventory:
    path = Path(path).resolve()
    if not path.is_file():
        raise CodeArchiveError(f"code.ccp is missing: {path}")
    members: dict[str, zipfile.ZipInfo] = {}
    ambiguous: set[str] = set()
    suffixes: set[str] = set()
    try:
        with zipfile.ZipFile(path, "r") as archive:
            for info in archive.infolist():
                canonical = _canonical_member(info.filename)
                if canonical is None:
                    continue
                suffixes.add(PurePosixPath(info.filename).suffix.casefold())
                if canonical in members:
                    ambiguous.add(canonical)
                    continue
                members[canonical] = info
    except (OSError, zipfile.BadZipFile) as exc:
        raise CodeArchiveError(f"Cannot read {path}: {exc}") from exc
    if not members:
        raise CodeArchiveError(f"{path} has no Python bytecode members")
    archive_format = (
        "pyj-zlib"
        if suffixes == {".pyj"}
        else "pyc"
        if suffixes == {".pyc"}
        else "mixed"
    )
    return _ArchiveInventory(path, archive_format, members, frozenset(ambiguous))


def _runtime_label(profile: BuildProfile) -> tuple[str, tuple[int, int]]:
    runtime = detect_client_runtime(profile.bin_root)
    return runtime.label, runtime.version


def analyze_code_archives(
    target: BuildProfile,
    source: BuildProfile,
) -> CodeArchiveAnalysis:
    """Describe a potential Python 2 donor -> Python 3 target conversion."""

    target_path = Path(target.tq_root) / "code.ccp"
    source_path = Path(source.tq_root) / "code.ccp"
    if not target_path.is_file() or not source_path.is_file():
        missing = [
            str(path)
            for path in (target_path, source_path)
            if not path.is_file()
        ]
        return CodeArchiveAnalysis(
            "unavailable", reason="Missing " + ", ".join(missing)
        )
    try:
        target_inventory = _inventory(target_path)
        source_inventory = _inventory(source_path)
        target_label, target_version = _runtime_label(target)
        source_label, source_version = _runtime_label(source)
    except (CodeArchiveError, ClientRuntimeError) as exc:
        return CodeArchiveAnalysis("unavailable", reason=str(exc))

    source_names = set(source_inventory.members) - set(source_inventory.ambiguous)
    target_names = set(target_inventory.members)
    source_only = source_names - target_names
    collisions = source_names & target_names
    state = "unsupported"
    reason = (
        "Only a Python 2 donor and Python 3 target are accepted by the legacy "
        "source conversion path"
    )
    if source_inventory.format not in {"pyj-zlib", "pyc"}:
        reason = "The donor archive mixes .pyj and .pyc members"
    elif target_inventory.format != "pyc":
        reason = "The target archive is not a Python 3 .pyc archive"
    elif source_version[0] == 2 and target_version[0] == 3:
        state = "convertible" if source_only else "not-required"
        reason = (
            "Selected donor-only modules can be decompiled, translated, and "
            "compiled with the target interpreter; existing target modules win"
        )
    return CodeArchiveAnalysis(
        state=state,
        source_format=source_inventory.format,
        target_format=target_inventory.format,
        source_runtime=source_label,
        target_runtime=target_label,
        source_modules=len(source_names),
        target_modules=len(target_names),
        source_only_modules=len(source_only),
        colliding_modules=len(collisions),
        ambiguous_source_modules=len(source_inventory.ambiguous),
        reason=reason,
    )


def _pattern_matches(name: str, pattern: str) -> bool:
    candidate = name.casefold()
    stem = candidate.removesuffix(".pyc")
    normalized = pattern.casefold().replace("\\", "/").lstrip("/")
    alternatives = {normalized}
    if "." in normalized and "/" not in normalized and not any(
        token in normalized for token in "*?[]"
    ):
        alternatives.add(normalized.replace(".", "/") + ".pyc")
    if not PurePosixPath(normalized).suffix and not normalized.endswith("/"): 
        alternatives.add(normalized + ".pyc")
    return any(
        fnmatch.fnmatchcase(candidate, item)
        or fnmatch.fnmatchcase(stem, item.removesuffix(".pyc"))
        for item in alternatives
    )


def _selected_members(
    source: _ArchiveInventory,
    target: _ArchiveInventory,
    patterns: tuple[str, ...],
) -> tuple[list[tuple[str, zipfile.ZipInfo, bool]], int]:
    source_only = {
        name: info
        for name, info in source.members.items()
        if name not in target.members and name not in source.ambiguous
    }
    selected = {
        name
        for name in source_only
        if any(_pattern_matches(name, pattern) for pattern in patterns)
    }
    if not selected:
        raise CodeArchiveError(
            "The legacy code module patterns matched no donor-only modules: "
            + ", ".join(patterns)
        )
    explicit = set(selected)
    # Python packages need their initializers. Add only donor-only parents;
    # target package initializers remain authoritative.
    for name in tuple(selected):
        parent = PurePosixPath(name).parent
        while parent != PurePosixPath("."):
            initializer = (parent / "__init__.pyc").as_posix().casefold()
            if initializer in source_only:
                selected.add(initializer)
            parent = parent.parent
    rows = [
        (name, source_only[name], name not in explicit)
        for name in sorted(selected)
    ]
    return rows, len(explicit)


def _decode_source(path: Path) -> str:
    payload = path.read_bytes()
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(payload).readline)
    except (SyntaxError, UnicodeDecodeError):
        encoding = "utf-8"
    return payload.decode(encoding, "replace")


def _decompiler_executable(explicit: Path | None = None) -> Path:
    candidates: list[Path] = []
    configured = explicit or os.environ.get("ELYSIAN_UNCOMPYLE6")
    if configured:
        candidates.append(Path(configured))
    scripts = Path(sys.executable).resolve().parent
    candidates.extend(
        scripts / name
        for name in ("uncompyle6.exe", "uncompyle6", "uncompyle6.cmd")
    )
    discovered = shutil.which("uncompyle6")
    if discovered:
        candidates.append(Path(discovered))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise CodeArchiveError(
        "uncompyle6 is required to read Python 2 bytecode. Relaunch through "
        "Launch-Elysian-Merge-Import.bat so the suite installs its declared "
        "dependencies, or set ELYSIAN_UNCOMPYLE6 to the executable."
    )


Decompiler = Callable[[Path, Path, str], None]


def _run_decompiler(
    pyc_path: Path,
    source_path: Path,
    member_name: str,
    *,
    executable: Path | None = None,
) -> None:
    command = _decompiler_executable(executable)
    output_root = source_path.parent / "decompiled"
    output_root.mkdir()
    completed = subprocess.run(
        [str(command), "-o", str(output_root), str(pyc_path)],
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    candidates = list(output_root.rglob(pyc_path.with_suffix(".py").name))
    if completed.returncode or len(candidates) != 1:
        detail = (completed.stderr or completed.stdout).strip()
        raise CodeArchiveError(
            f"{member_name}: uncompyle6 failed"
            + (f": {detail}" if detail else "")
        )
    source_path.write_bytes(candidates[0].read_bytes())


@lru_cache(maxsize=1)
def _refactoring_tool():
    try:
        from fissix.refactor import RefactoringTool, get_fixers_from_package

        package = "fissix.fixes"
    except Exception:  # Python 3.11/3.12 fallback for read-only cache locations.
        from lib2to3.refactor import RefactoringTool, get_fixers_from_package

        package = "lib2to3.fixes"
    return RefactoringTool(get_fixers_from_package(package))


def translate_python2_source(source: str, filename: str) -> str:
    # uncompyle6 represents the module code object's terminal RETURN_VALUE as
    # a bare, column-zero ``return`` for some late Python 2.7 builds. Such a
    # statement can never be legal source at module scope; indented returns
    # inside functions are left untouched.
    source = "\n".join(
        line for line in source.splitlines() if line.strip() != "return" or line[:1].isspace()
    )
    if not source.endswith("\n"):
        source += "\n"
    try:
        translated = str(_refactoring_tool().refactor_string(source, filename))
    except Exception as exc:
        raise CodeArchiveError(f"{filename}: Python 2 source translation failed: {exc}") from exc
    return (
        "# Converted from Python 2 bytecode by Elysian Merge & Import.\n"
        "# Compilation proves syntax/ABI compatibility, not Frontier API parity.\n"
        + translated
    )


COMPILE_WORKER = r'''
from __future__ import print_function
import importlib.util
import json
import marshal
import py_compile
import sys

task_path, result_path = sys.argv[1:3]
tasks = json.load(open(task_path, "r", encoding="utf-8"))
result = {"success": False, "modules": []}
try:
    for task in tasks:
        py_compile.compile(
            task["sourcePath"],
            cfile=task["outputPath"],
            dfile=task["displayPath"],
            doraise=True,
            optimize=0,
        )
        payload = open(task["outputPath"], "rb").read()
        if payload[:4] != importlib.util.MAGIC_NUMBER:
            raise RuntimeError("compiled bytecode magic does not match target interpreter")
        header_size = 16 if sys.version_info >= (3, 7) else 12
        marshal.loads(payload[header_size:])
        result["modules"].append({
            "targetMember": task["targetMember"],
            "magic": payload[:4].hex(),
            "size": len(payload),
        })
    result["success"] = True
    result["version"] = list(sys.version_info[:2])
except Exception as exc:
    import traceback
    result["error"] = traceback.format_exc()
with open(result_path, "w", encoding="utf-8") as stream:
    json.dump(result, stream, sort_keys=True)
raise SystemExit(0 if result["success"] else 1)
'''


def _clean_environment() -> dict[str, str]:
    blocked = {
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "PYTHONEXECUTABLE",
        "__PYVENV_LAUNCHER__",
    }
    result = {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in blocked
    }
    result["PYTHONNOUSERSITE"] = "1"
    result["PYTHONUTF8"] = "1"
    return result


def _target_magic(inventory: _ArchiveInventory) -> bytes:
    observed: set[bytes] = set()
    with zipfile.ZipFile(inventory.path, "r") as archive:
        for info in list(inventory.members.values())[:64]:
            with archive.open(info, "r") as stream:
                observed.add(stream.read(4))
    if len(observed) != 1:
        raise CodeArchiveError(
            "The target archive does not have one consistent Python bytecode magic"
        )
    return next(iter(observed))


def _compile_sources(
    profile: BuildProfile,
    tasks: list[dict],
    work: Path,
    *,
    python_executable: Path | None,
) -> None:
    executable = resolve_client_python(profile.bin_root, python_executable)
    worker = work / "compile_worker.py"
    task_path = work / "compile_tasks.json"
    result_path = work / "compile_result.json"
    worker.write_text(COMPILE_WORKER, "utf-8")
    task_path.write_text(json.dumps(tasks), "utf-8")
    completed = subprocess.run(
        [str(executable), "-E", "-s", str(worker), str(task_path), str(result_path)],
        cwd=work,
        env=_clean_environment(),
        capture_output=True,
        timeout=max(180, len(tasks) * 10),
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    result = json.loads(result_path.read_text("utf-8")) if result_path.is_file() else {}
    if completed.returncode or not result.get("success"):
        detail = result.get("error") or native_process_error(
            completed, "target code compiler"
        )
        raise CodeArchiveError(str(detail))


def _source_pyc(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    if info.file_size > MAX_BYTECODE_MEMBER:
        raise CodeArchiveError(f"Bytecode member is too large: {info.filename}")
    payload = archive.read(info)
    if PurePosixPath(info.filename).suffix.casefold() == ".pyj":
        try:
            payload = zlib.decompress(payload)
        except zlib.error as exc:
            raise CodeArchiveError(f"{info.filename}: invalid .pyj payload: {exc}") from exc
    if len(payload) > MAX_BYTECODE_MEMBER:
        raise CodeArchiveError(f"Expanded bytecode member is too large: {info.filename}")
    return payload


def _write_report(path: Path, report: dict) -> None:
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", "utf-8")


def prepare_code_archive_conversion(
    target: BuildProfile,
    source: BuildProfile,
    destination: Path,
    module_patterns: str | Iterable[str],
    *,
    target_python: Path | None = None,
    decompiler: Decompiler | None = None,
    decompiler_executable: Path | None = None,
    progress: Callable[[str], None] | None = None,
    progress_detail: Callable[[str, int, int], None] | None = None,
) -> PreparedCodeArchive:
    """Build a verified target archive containing translated donor-only modules."""

    patterns = parse_code_module_patterns(module_patterns)
    if not patterns:
        raise CodeArchiveError("Choose at least one legacy code module or glob")
    analysis = analyze_code_archives(target, source)
    if not analysis.can_convert:
        raise CodeArchiveError(analysis.reason or "Legacy code conversion is unavailable")
    target_inventory = _inventory(Path(target.tq_root) / "code.ccp")
    source_inventory = _inventory(Path(source.tq_root) / "code.ccp")
    selected, explicitly_selected = _selected_members(
        source_inventory, target_inventory, patterns
    )
    target_magic = _target_magic(target_inventory)
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    if progress:
        progress(
            f"Converting {explicitly_selected:,} selected Python 2 module(s) "
            f"and {len(selected) - explicitly_selected:,} package initializer(s)"
        )
    if progress_detail:
        progress_detail("Decompiling Python 2 modules", 0, len(selected))

    converted: list[ConvertedCodeModule] = []
    compiled: dict[str, Path] = {}
    with tempfile.TemporaryDirectory(prefix="elysian-code-convert-", dir=destination) as name:
        work = Path(name)
        sources = work / "sources"
        outputs = work / "compiled"
        sources.mkdir()
        outputs.mkdir()
        compile_tasks: list[dict] = []
        source_metadata: dict[str, tuple[str, str, str, bool]] = {}
        with zipfile.ZipFile(source_inventory.path, "r") as archive:
            for position, (canonical, info, package_initializer) in enumerate(selected, 1):
                module_work = work / f"module-{position:06d}"
                module_work.mkdir()
                pyc_path = module_work / "input.pyc"
                decompiled_path = module_work / "input.py"
                pyc_payload = _source_pyc(archive, info)
                pyc_path.write_bytes(pyc_payload)
                if decompiler is None:
                    _run_decompiler(
                        pyc_path,
                        decompiled_path,
                        info.filename,
                        executable=decompiler_executable,
                    )
                else:
                    decompiler(pyc_path, decompiled_path, info.filename)
                if not decompiled_path.is_file():
                    raise CodeArchiveError(
                        f"{info.filename}: decompiler did not produce source"
                    )
                translated = translate_python2_source(
                    _decode_source(decompiled_path), info.filename
                )
                source_path = sources / f"{position:06d}.py"
                output_path = outputs / f"{position:06d}.pyc"
                source_path.write_text(translated, "utf-8", newline="\n")
                target_member = PurePosixPath(info.filename).with_suffix(".pyc").as_posix()
                compile_tasks.append(
                    {
                        "sourcePath": str(source_path),
                        "outputPath": str(output_path),
                        "displayPath": f"ElysianMergeImport/{target_member.removesuffix('.pyc')}.py",
                        "targetMember": target_member,
                    }
                )
                source_metadata[target_member] = (
                    info.filename,
                    hashlib.sha256(pyc_payload).hexdigest(),
                    hashlib.sha256(translated.encode("utf-8")).hexdigest(),
                    package_initializer,
                )
                compiled[target_member] = output_path
                if progress_detail:
                    progress_detail(
                        "Decompiling Python 2 modules", position, len(selected)
                    )

        if progress_detail:
            progress_detail("Compiling with target Python", 0, len(compile_tasks))
        _compile_sources(
            target,
            compile_tasks,
            work,
            python_executable=target_python,
        )
        for position, task in enumerate(compile_tasks, 1):
            target_member = task["targetMember"]
            output = Path(task["outputPath"])
            payload = output.read_bytes()
            if payload[:4] != target_magic:
                raise CodeArchiveError(
                    f"{target_member}: compiled magic {payload[:4].hex()} does not "
                    f"match the target archive {target_magic.hex()}"
                )
            source_member, source_sha, translated_sha, package_initializer = (
                source_metadata[target_member]
            )
            converted.append(
                ConvertedCodeModule(
                    source_member,
                    target_member,
                    source_sha,
                    translated_sha,
                    hashlib.sha256(payload).hexdigest(),
                    package_initializer,
                )
            )
            if progress_detail:
                progress_detail("Compiling with target Python", position, len(compile_tasks))

        staged = destination / "code.ccp"
        shutil.copy2(target_inventory.path, staged)
        with zipfile.ZipFile(staged, "a", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
            for item in converted:
                if item.target_member.casefold() in target_inventory.members:
                    raise CodeArchiveError(
                        f"Refusing to replace target module {item.target_member}"
                    )
                info = zipfile.ZipInfo(item.target_member, (1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_STORED
                info.create_system = 0
                info.external_attr = 0
                archive.writestr(info, compiled[item.target_member].read_bytes())

    with zipfile.ZipFile(staged, "r") as archive:
        if archive.testzip() is not None:
            raise CodeArchiveError("The staged code.ccp failed its ZIP CRC check")
        names = {
            canonical
            for name in archive.namelist()
            if (canonical := _canonical_member(name)) is not None
        }
        missing = [
            item.target_member
            for item in converted
            if item.target_member.casefold() not in names
        ]
        if missing:
            raise CodeArchiveError(
                "The staged archive is missing converted modules: " + ", ".join(missing)
            )

    prepared = PreparedCodeArchive(
        target_path=target_inventory.path,
        staged_path=staged,
        original_sha256=sha256_file(target_inventory.path),
        replacement_sha256=sha256_file(staged),
        selected_patterns=patterns,
        converted=converted,
        report_path=destination / "legacy-code-report.json",
    )
    _write_report(prepared.report_path, prepared.report())
    return prepared
