from __future__ import annotations

import hashlib

import pytest

from eve_online_importer.resource_overlay import build_resource_overlay


def _entry(tmp_path, logical="res:/graphics/child.black", payload=b"object", action="copy"):
    source = tmp_path / (hashlib.sha256(payload).hexdigest() + ".bin")
    source.write_bytes(payload)
    digest = hashlib.md5(payload).hexdigest()
    return {"path": logical, "sourcePath": str(source), "record": f"{logical},aa/cache,{digest},{len(payload)},1",
            "size": len(payload), "md5": digest, "action": action}


def test_overlay_copies_effective_source_and_target_bytes_without_changing_sources(tmp_path):
    donor = _entry(tmp_path)
    target = _entry(tmp_path, "res:/graphics/texture.dds", b"target bytes", "keep-target")
    root = build_resource_overlay([donor, target], tmp_path / "overlay")
    assert (root / "graphics/child.black").read_bytes() == b"object"
    assert (root / "graphics/texture.dds").read_bytes() == b"target bytes"
    assert not (root / "graphics/child.red").exists()
    (root / "graphics/child.black").write_bytes(b"changed isolated copy")
    assert _source_bytes(donor) == b"object"


def _source_bytes(row):
    from pathlib import Path
    return Path(row["sourcePath"]).read_bytes()


def test_optional_aliases_preserve_explicit_authored_resource(tmp_path):
    black = _entry(tmp_path)
    red = _entry(tmp_path, "res:/graphics/child.red", b"explicit authored resource")
    root = build_resource_overlay([black, red], tmp_path / "overlay", aliases=True)
    assert (root / "graphics/child.red").read_bytes() == b"explicit authored resource"


def test_optional_alias_is_an_independent_copy(tmp_path):
    row = _entry(tmp_path)
    root = build_resource_overlay([row], tmp_path / "overlay", aliases=True)
    assert (root / "graphics/child.red").read_bytes() == b"object"
    (root / "graphics/child.red").write_bytes(b"edited")
    assert (root / "graphics/child.black").read_bytes() == b"object"
    assert _source_bytes(row) == b"object"


def test_overlay_reports_each_verified_copy(tmp_path):
    entries = [
        _entry(tmp_path, "res:/graphics/first.black", b"first"),
        _entry(tmp_path, "res:/graphics/second.black", b"second"),
    ]
    updates = []

    build_resource_overlay(
        entries,
        tmp_path / "overlay",
        progress=lambda phase, current, total: updates.append(
            (phase, current, total)
        ),
    )

    assert updates == [
        ("Preparing native resource overlay", 0, 2),
        ("Preparing native resource overlay", 1, 2),
        ("Preparing native resource overlay", 2, 2),
    ]


@pytest.mark.parametrize("logical", ["res:/../escape.black", "res:/x:y.black", "res:/graphics/con.black",
                                    "res:/graphics/name./child.black", "res:/graphics/*.black", "res:/"])
def test_overlay_rejects_unsafe_logical_paths_before_writing(tmp_path, logical):
    row = _entry(tmp_path, logical)
    with pytest.raises(ValueError):
        build_resource_overlay([row], tmp_path / "overlay")
    assert not (tmp_path / "overlay").exists()


@pytest.mark.parametrize("mutation, message", [
    (lambda row: row.update(size=999), "index size"),
    (lambda row: row.update(md5="0" * 32), "index MD5"),
    (lambda row: row.update(path="res:/graphics/different.black"), "index path"),
    (lambda row: row.update(action="blocked"), "blocked or unknown"),
])
def test_overlay_rejects_plan_and_index_disagreement(tmp_path, mutation, message):
    row = _entry(tmp_path)
    mutation(row)
    with pytest.raises(ValueError, match=message):
        build_resource_overlay([row], tmp_path / "overlay")
    assert not (tmp_path / "overlay").exists()


@pytest.mark.parametrize("payload, message", [(b"tamper", "MD5 mismatch"), (b"changed size", "Size mismatch")])
def test_overlay_rejects_changed_payload_before_copy(tmp_path, payload, message):
    from pathlib import Path
    row = _entry(tmp_path)
    Path(row["sourcePath"]).write_bytes(payload)
    with pytest.raises(ValueError, match=message):
        build_resource_overlay([row], tmp_path / "overlay")
    assert not (tmp_path / "overlay/graphics/child.black").exists()


def test_overlay_refuses_existing_files_and_duplicate_destinations(tmp_path):
    row = _entry(tmp_path)
    with pytest.raises(ValueError, match="Duplicate"):
        build_resource_overlay([row, row], tmp_path / "overlay")
    root = build_resource_overlay([row], tmp_path / "overlay")
    with pytest.raises(ValueError, match="must be empty"):
        build_resource_overlay([row], root)
