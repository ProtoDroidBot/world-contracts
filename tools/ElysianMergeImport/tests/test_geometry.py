from __future__ import annotations

import hashlib
from pathlib import Path

import yaml

from elysian_fsd.client_merge import ResourceAssetImport
from elysian_fsd.resource_index import ResourceIndex, ResourceRecord
from eve_online_importer import geometry as importer_geometry
from elysian_merge_import import geometry


GR2 = "res:/model/ship.gr2"
CMF = "res:/model/ship.cmf"
OBJECT = "res:/model/ship.black"


def _asset(tmp_path: Path, logical: str, payload: bytes) -> ResourceAssetImport:
    path = tmp_path / (Path(logical).name + ".bin")
    path.write_bytes(payload)
    md5 = hashlib.md5(payload).hexdigest()
    sha256 = hashlib.sha256(payload).hexdigest()
    record = ResourceRecord(logical, f"source/{Path(logical).name}", md5, len(payload), len(payload))
    return ResourceAssetImport(record, path, sha256)


def _row(logical: str, path: Path, payload: bytes, dependencies=None) -> dict:
    md5 = hashlib.md5(payload).hexdigest()
    record = ResourceRecord(logical, f"converted/{Path(logical).name}", md5, len(payload), len(payload))
    return {"path": logical, "action": "copy", "sourcePath": str(path),
            "size": len(payload), "md5": md5, "record": record.render(),
            "dependencies": list(dependencies or [])}


def test_merge_geometry_converts_rewrites_and_updates_dependencies(tmp_path, monkeypatch):
    target_root, source_root = tmp_path / "target", tmp_path / "source"
    for root in (target_root, source_root):
        (root / "ResFiles").mkdir(parents=True)
    target = ResourceIndex(target_root, target_root, [])
    source = ResourceIndex(source_root, source_root, [])
    gr2 = _asset(tmp_path, GR2, b"granny")
    object_asset = _asset(tmp_path, OBJECT, b"prefix res:/model/ship.gr2 suffix")
    assets = {GR2: gr2, OBJECT: object_asset}

    monkeypatch.setattr(
        geometry,
        "_graph",
        lambda index: {OBJECT: [GR2]} if index is source else {},
    )

    cmf_payload = b"cmff\x01\x00\x00\x00converted"
    rewritten_payload = b"rewritten black"
    progress_updates = []

    def convert(entries, _target, destination, policy, *, skip_failures, progress):
        assert policy == "keep-target"
        assert skip_failures is True
        assert progress is not None
        progress("Converting GR2: " + GR2, 0, 1)
        progress("Converted GR2: " + GR2, 1, 1)
        destination.mkdir(parents=True)
        cmf = destination / "output.cmf"
        cmf.write_bytes(cmf_payload)
        return entries + [_row(CMF, cmf, cmf_payload)], {
            "status": "converted",
            "mappings": {GR2: CMF},
            "conversions": [{"source": GR2, "target": CMF}],
            "warnings": [],
        }

    def native(
        _target,
        entries,
        destination,
        *,
        geometry_mapping,
        object_paths,
        progress,
        skip_geometry_rewrite_failures,
    ):
        assert geometry_mapping == {GR2: CMF}
        assert object_paths == {OBJECT}
        assert progress is not None
        assert skip_geometry_rewrite_failures is True
        assert {row["path"] for row in entries} == {CMF, OBJECT}
        progress("Natively validating object: " + OBJECT, 0, 1)
        progress("Natively validated object: " + OBJECT, 1, 1)
        destination.mkdir(parents=True)
        rewritten = destination / "ship.black"
        rewritten.write_bytes(rewritten_payload)
        return ([{"logicalPath": OBJECT, "stagedPath": str(rewritten)}], {
            "geometryRewrites": [{"path": OBJECT, "changedCount": 1}],
            "warnings": [],
        })

    monkeypatch.setattr(geometry, "convert_gr2", convert)
    monkeypatch.setattr(geometry, "_native_assets", native)

    result = geometry.convert_merge_geometry(
        target, source, tmp_path / "bundle", assets,
        progress_detail=lambda phase, current, total: progress_updates.append(
            (phase, current, total)
        ),
    )

    assert set(result.assets) == {GR2, CMF, OBJECT}
    assert result.assets[CMF].source_path.read_bytes() == cmf_payload
    assert result.assets[OBJECT].source_path.read_bytes() == rewritten_payload
    assert result.report["enabled"] is True
    assert result.report["rewrittenObjects"] == 1
    assert progress_updates[:2] == [
        ("Converting GR2: " + GR2, 0, 1),
        ("Converted GR2: " + GR2, 1, 1),
    ]
    assert progress_updates[-1] == ("Natively validated object: " + OBJECT, 1, 1)
    graph = yaml.safe_load(next(iter(result.index_files.values())))
    assert graph[OBJECT] == [CMF]


def test_merge_geometry_preserves_gr2_when_object_rewrite_is_incompatible(
    tmp_path,
    monkeypatch,
):
    target_root, source_root = tmp_path / "target", tmp_path / "source"
    for root in (target_root, source_root):
        (root / "ResFiles").mkdir(parents=True)
    target = ResourceIndex(target_root, target_root, [])
    source = ResourceIndex(source_root, source_root, [])
    gr2 = _asset(tmp_path, GR2, b"granny")
    object_asset = _asset(tmp_path, OBJECT, b"prefix res:/model/ship.gr2 suffix")
    monkeypatch.setattr(
        geometry,
        "_graph",
        lambda index: {OBJECT: [GR2]} if index is source else {},
    )

    cmf_payload = b"cmff\x01\x00\x00\x00converted"

    def convert(entries, _target, destination, _policy, **_kwargs):
        destination.mkdir(parents=True)
        cmf = destination / "output.cmf"
        cmf.write_bytes(cmf_payload)
        return entries + [_row(CMF, cmf, cmf_payload)], {
            "status": "converted",
            "mappings": {GR2: CMF},
            "conversions": [{"source": GR2, "target": CMF}],
            "skipped": [],
            "warnings": [],
        }

    def native(*_args, skip_geometry_rewrite_failures, **_kwargs):
        assert skip_geometry_rewrite_failures is True
        return [], {
            "geometryRewrites": [{
                "path": OBJECT,
                "changedCount": 0,
                "retainedOriginalReferences": True,
            }],
            "warnings": ["retained original references"],
            "status": "native-verification-errors-reported",
        }

    monkeypatch.setattr(geometry, "convert_gr2", convert)
    monkeypatch.setattr(geometry, "_native_assets", native)

    result = geometry.convert_merge_geometry(
        target,
        source,
        tmp_path / "bundle",
        {GR2: gr2, OBJECT: object_asset},
    )

    assert set(result.assets) == {GR2, CMF, OBJECT}
    assert result.assets[GR2] is gr2
    assert result.assets[OBJECT] is object_asset
    assert result.report["rewrittenObjects"] == 0
    assert result.report["nativeAssets"]["status"] == (
        "native-verification-errors-reported"
    )
    graph = yaml.safe_load(next(iter(result.index_files.values())))
    assert graph[OBJECT] == [GR2]


def test_merge_geometry_is_noop_when_plan_has_no_gr2(tmp_path, monkeypatch):
    root = tmp_path / "client"
    (root / "ResFiles").mkdir(parents=True)
    index = ResourceIndex(root, root, [])
    asset = _asset(tmp_path, "res:/texture/test.dds", b"texture")
    monkeypatch.setattr(geometry, "_graph", lambda _index: {})
    monkeypatch.setattr(geometry, "convert_gr2", lambda *_args: (_ for _ in ()).throw(AssertionError()))

    result = geometry.convert_merge_geometry(
        index, index, tmp_path / "bundle", {asset.record.logical_path: asset}
    )

    assert result.assets == {asset.record.logical_path: asset}
    assert result.report["status"] == "not-required"
    assert result.report["enabled"] is True


def test_merge_geometry_reuses_target_cmf_without_rewriting_references(
    tmp_path,
    monkeypatch,
):
    target_root, source_root = tmp_path / "target", tmp_path / "source"
    for root in (target_root, source_root):
        (root / "ResFiles").mkdir(parents=True)
    cmf_payload = b"cmff\x01\x00\x00\x00target mesh"
    cmf_path = target_root / "ResFiles" / "aa" / "target-ship"
    cmf_path.parent.mkdir(parents=True)
    cmf_path.write_bytes(cmf_payload)
    cmf_record = ResourceRecord(
        CMF,
        "aa/target-ship",
        hashlib.md5(cmf_payload).hexdigest(),
        len(cmf_payload),
        len(cmf_payload),
    )
    target = ResourceIndex(target_root, target_root, [cmf_record])
    source = ResourceIndex(source_root, source_root, [])
    gr2 = _asset(tmp_path, GR2, b"granny")
    object_asset = _asset(tmp_path, OBJECT, b"prefix res:/model/ship.gr2 suffix")

    monkeypatch.setattr(
        geometry,
        "_graph",
        lambda index: {OBJECT: [GR2]} if index is source else {},
    )
    monkeypatch.setattr(
        importer_geometry,
        "_converter",
        lambda: (_ for _ in ()).throw(
            AssertionError("existing target CMF must prevent conversion")
        ),
    )

    monkeypatch.setattr(
        geometry,
        "_native_assets",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("unchanged geometry must not enter native verification")
        ),
    )
    progress = []

    result = geometry.convert_merge_geometry(
        target,
        source,
        tmp_path / "bundle",
        {GR2: gr2, OBJECT: object_asset},
        progress=progress.append,
    )

    assert result.assets == {GR2: gr2, OBJECT: object_asset}
    assert result.report["status"] == "already-converted"
    assert result.report["mappings"] == {GR2: CMF}
    assert result.report["conversions"] == []
    assert result.report["reused"] == [
        {"source": GR2, "target": CMF, "status": "target-cmf"}
    ]
    assert progress[0] == (
        "Reusing 1 existing CMF pair(s); no GR2 conversion required"
    )
    assert progress[-1] == "No changed geometry requires native verification"
    assert result.report["nativeAssets"]["status"] == "not-required"
    assert not (tmp_path / "bundle" / "geometry-conversion").exists()
    graph = yaml.safe_load(next(iter(result.index_files.values())))
    assert graph[OBJECT] == [GR2]


def test_merge_geometry_omits_gr2_skipped_by_best_effort_conversion(tmp_path, monkeypatch):
    root = tmp_path / "client"
    (root / "ResFiles").mkdir(parents=True)
    index = ResourceIndex(root, root, [])
    failed = _asset(tmp_path, GR2, b"unsupported granny")
    monkeypatch.setattr(geometry, "_graph", lambda _index: {})

    def convert(entries, _target, _destination, policy, *, skip_failures, progress):
        assert entries[0]["path"] == GR2
        assert policy == "keep-target"
        assert skip_failures is True
        assert progress is None
        return [], {
            "status": "skipped",
            "mappings": {},
            "conversions": [],
            "skipped": [{"source": GR2, "reason": "unsupported"}],
            "warnings": ["skipped"],
        }

    monkeypatch.setattr(geometry, "convert_gr2", convert)
    monkeypatch.setattr(
        geometry,
        "_native_assets",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("skipped geometry must not enter native verification")
        ),
    )

    result = geometry.convert_merge_geometry(
        index, index, tmp_path / "bundle", {GR2: failed}
    )

    assert result.assets == {}
    assert result.report["status"] == "skipped"
    assert result.report["skipped"][0]["source"] == GR2
