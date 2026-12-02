from __future__ import annotations

import importlib.util
import json
import marshal
import py_compile
import sys
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from elysian_merge_import import code_archive
from elysian_merge_import.code_archive import (
    CodeArchiveAnalysis,
    CodeArchiveError,
    analyze_code_archives,
    parse_code_module_patterns,
    prepare_code_archive_conversion,
)


def _pyc(tmp_path: Path, name: str, source: str = "target = True\n") -> bytes:
    source_path = tmp_path / f"{name}.py"
    output_path = tmp_path / f"{name}.pyc"
    source_path.write_text(source, "utf-8")
    py_compile.compile(str(source_path), cfile=str(output_path), doraise=True)
    return output_path.read_bytes()


def _archive(path: Path, members: dict[str, bytes]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, payload in members.items():
            archive.writestr(name, payload)


def _profiles(tmp_path: Path):
    target = SimpleNamespace(tq_root=tmp_path / "target", bin_root=tmp_path / "target/bin64")
    source = SimpleNamespace(tq_root=tmp_path / "source", bin_root=tmp_path / "source/bin64")
    target.bin_root.mkdir(parents=True)
    source.bin_root.mkdir(parents=True)
    return target, source


def test_module_patterns_normalize_and_reject_archive_escape():
    assert parse_code_module_patterns("abyss/**, foo.bar;FOO.BAR") == (
        "abyss/**",
        "foo.bar",
    )
    assert parse_code_module_patterns("  ") == ()
    with pytest.raises(ValueError, match="escapes the archive"):
        parse_code_module_patterns("../outside.pyc")


def test_analysis_identifies_python2_to_python3_source_only_modules(tmp_path, monkeypatch):
    target, source = _profiles(tmp_path)
    _archive(
        target.tq_root / "code.ccp",
        {"existing.pyc": _pyc(tmp_path, "existing")},
    )
    _archive(
        source.tq_root / "code.ccp",
        {
            "existing.pyj": zlib.compress(b"python2-existing"),
            "new.pyj": zlib.compress(b"python2-new"),
        },
    )

    runtimes = iter(
        (
            SimpleNamespace(label="CPython 3.12 (64-bit)", version=(3, 12)),
            SimpleNamespace(label="CPython 2.7 (64-bit)", version=(2, 7)),
        )
    )
    monkeypatch.setattr(code_archive, "detect_client_runtime", lambda _path: next(runtimes))

    analysis = analyze_code_archives(target, source)

    assert analysis.state == "convertible"
    assert analysis.source_format == "pyj-zlib"
    assert analysis.target_format == "pyc"
    assert analysis.source_only_modules == 1
    assert analysis.colliding_modules == 1


def test_conversion_adds_only_selected_source_module_and_package_init(
    tmp_path, monkeypatch
):
    target, source = _profiles(tmp_path)
    existing_payload = _pyc(tmp_path, "existing")
    _archive(target.tq_root / "code.ccp", {"existing.pyc": existing_payload})
    _archive(
        source.tq_root / "code.ccp",
        {
            "existing.pyj": zlib.compress(b"old-existing"),
            "pkg/__init__.pyj": zlib.compress(b"old-init"),
            "pkg/new.pyj": zlib.compress(b"old-new"),
            "unselected.pyj": zlib.compress(b"old-unselected"),
        },
    )
    monkeypatch.setattr(
        code_archive,
        "analyze_code_archives",
        lambda *_args: CodeArchiveAnalysis(
            state="convertible",
            source_format="pyj-zlib",
            target_format="pyc",
            source_runtime="CPython 2.7 (64-bit)",
            target_runtime="CPython 3.12 (64-bit)",
            source_only_modules=3,
        ),
    )
    monkeypatch.setattr(
        code_archive, "resolve_client_python", lambda *_args, **_kwargs: Path(sys.executable)
    )

    def decompile(_pyc_path: Path, output: Path, member: str) -> None:
        if member.endswith("__init__.pyj"):
            output.write_text("package_name = 'legacy'\nreturn\n", "utf-8")
        else:
            output.write_text("print 'legacy'\nvalues = xrange(3)\nreturn\n", "utf-8")

    prepared = prepare_code_archive_conversion(
        target,
        source,
        tmp_path / "stage",
        "pkg/new.pyc",
        target_python=Path(sys.executable),
        decompiler=decompile,
    )

    assert len(prepared.converted) == 2
    assert {item.target_member for item in prepared.converted} == {
        "pkg/__init__.pyc",
        "pkg/new.pyc",
    }
    assert sum(item.package_initializer for item in prepared.converted) == 1
    with zipfile.ZipFile(prepared.staged_path) as archive:
        assert archive.read("existing.pyc") == existing_payload
        assert "unselected.pyc" not in archive.namelist()
        converted = archive.read("pkg/new.pyc")
        assert converted[:4] == importlib.util.MAGIC_NUMBER
        assert marshal.loads(converted[16:]).co_name == "<module>"
    report = json.loads(prepared.report_path.read_text("utf-8"))
    assert report["convertedModules"] == 2
    assert report["verification"]["targetCollisionsOverwritten"] == 0
    assert report["verification"]["runtimeImportsExecuted"] is False


def test_conversion_rejects_patterns_without_source_only_matches(tmp_path, monkeypatch):
    target, source = _profiles(tmp_path)
    existing = _pyc(tmp_path, "existing")
    _archive(target.tq_root / "code.ccp", {"existing.pyc": existing})
    _archive(source.tq_root / "code.ccp", {"existing.pyj": zlib.compress(b"old")})
    monkeypatch.setattr(
        code_archive,
        "analyze_code_archives",
        lambda *_args: CodeArchiveAnalysis(
            state="convertible", source_only_modules=1
        ),
    )

    with pytest.raises(CodeArchiveError, match="matched no donor-only modules"):
        prepare_code_archive_conversion(
            target,
            source,
            tmp_path / "stage",
            "existing.pyc",
            target_python=Path(sys.executable),
            decompiler=lambda *_args: None,
        )
