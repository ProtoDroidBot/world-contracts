"""Native resource validation keeps warnings and reports failures without blocking."""
import hashlib
import json
from pathlib import Path

import pytest

from eve_online_importer.deployment import ImportBlockedError, _native_assets
from serenity_importer import native


def _entry(tmp_path, path="res:/fx/example.black"):
    source = tmp_path / "frozen.bin"
    source.write_bytes(b"frozen-resource")
    checksum = hashlib.md5(source.read_bytes()).hexdigest()
    return {"path": path, "action": "copy", "sourcePath": str(source), "md5": checksum,
            "size": source.stat().st_size,
            "record": f"{path},aa/payload,{checksum},{source.stat().st_size},{source.stat().st_size}"}


def test_native_validation_uses_private_verified_resources_and_retains_warnings(tmp_path, monkeypatch):
    destination = tmp_path / "native"
    warning = {"severity": 2, "message": "TriValueBinding: Destination attribute 'input1' not valid"}
    class Runner:
        def __init__(self, _repository, **kwargs):
            assert kwargs["resfiles"] == destination / "ResFiles"
            assert kwargs["resource_overlay"] == destination / "resources"
            assert (kwargs["resource_overlay"] / "fx/example.red").read_bytes() == b"frozen-resource"
        def inspect(self, *_args):
            return {"success": True, "blueType": "trinity.EveChildContainer", "diagnostics": [warning]}
    monkeypatch.setattr(native, "NativeSofRunner", Runner)
    replacements, report = _native_assets(Path("target"), [_entry(tmp_path)], destination)
    assert not replacements
    assert report["objects"][0]["diagnostics"] == [warning]
    assert "input1" in report["warnings"][0]
    assert json.loads((destination / "validation.json").read_text())["status"] == "native-objects-loaded"


def test_granny_deprecation_log_is_preserved_without_inventing_a_resource_failure(tmp_path, monkeypatch):
    class Runner:
        def __init__(self, *_args, **_kwargs): pass
        def inspect(self, *_args):
            return {"success": True, "blueType": "trinity.EveChildContainer", "diagnostics": [
                {"severity": 3, "message": "Don't load granny! Use CMF! Tried to load: res:/mesh.gr2"}]}
    monkeypatch.setattr(native, "NativeSofRunner", Runner)
    destination = tmp_path / "native"
    _native_assets(Path("target"), [_entry(tmp_path)], destination)
    report = json.loads((destination / "validation.json").read_text())
    assert report["status"] == "native-objects-loaded"
    assert "Don't load granny! Use CMF!" in report["warnings"][0]
    assert report["objects"][0]["path"] == "res:/fx/example.black"


def test_failed_asset_reports_logical_resource_name(tmp_path, monkeypatch):
    class Runner:
        def __init__(self, *_args, **_kwargs): pass
        def inspect(self, *_args):
            raise native.NativeSofError("native worker rejected data")
    monkeypatch.setattr(native, "NativeSofRunner", Runner)
    destination = tmp_path / "native"
    replacements, report = _native_assets(Path("target"), [_entry(tmp_path)], destination)
    assert replacements == []
    assert report["status"] == "native-verification-errors-reported"
    assert report["verificationErrors"] == [{
        "scope": "object",
        "path": "res:/fx/example.black",
        "message": "Native validation failed for res:/fx/example.black: native worker rejected data",
    }]
    assert json.loads((destination / "validation.json").read_text())["objects"][0]["success"] is False


def test_geometry_only_selection_is_prepared_and_retains_diagnostics(tmp_path, monkeypatch):
    geometry = "res:/ship/velator.gr2"
    cmf = "res:/ship/velator.cmf"
    diagnostic = {"severity": 3, "message": f"Don't load granny! Use CMF! Tried to load: {geometry}"}
    checked = []
    progress_updates = []
    class Runner:
        def __init__(self, *_args, **_kwargs): pass
        def inspect_geometry(self, output_path, paths, *, progress=None):
            checked.extend(paths)
            assert output_path == tmp_path / "native/geometry.json"
            assert progress is not None
            assert paths == [cmf, geometry]
            progress("Natively verifying geometry: " + geometry, 0, 2)
            progress("Natively verified geometry: " + geometry, 2, 2)
            return {"success": True, "geometries": [{"path": path, "isGood": True,
                    "isPrepared": True, "meshCount": 1} for path in paths], "diagnostics": [diagnostic]}
    monkeypatch.setattr(native, "NativeSofRunner", Runner)
    replacements, report = _native_assets(
        Path("target"), [_entry(tmp_path, geometry), _entry(tmp_path, cmf)], tmp_path / "native",
        progress=lambda phase, current, total: progress_updates.append((phase, current, total)),
    )
    assert checked == [cmf, geometry]
    assert not replacements
    assert report["objects"] == []
    assert report["geometries"]["success"] is True
    assert diagnostic["message"] in report["warnings"][0]
    assert progress_updates[-1] == (
        "Natively verified geometry: " + geometry, 2, 2
    )


def test_unpaired_gr2_is_not_sent_to_native_validation(tmp_path, monkeypatch):
    geometry = "res:/ship/orphan.gr2"
    monkeypatch.setattr(
        native,
        "NativeSofRunner",
        lambda *_args, **_kwargs: pytest.fail("unpaired GR2 should not start the native runner"),
    )

    replacements, report = _native_assets(
        Path("target"), [_entry(tmp_path, geometry)], tmp_path / "native"
    )

    assert replacements == []
    assert report["status"] == "not-required"
    assert report["unpairedGr2"] == [geometry]


def test_failed_geometry_is_reported_without_blocking_the_bundle(tmp_path, monkeypatch):
    geometry = "res:/ship/velator.gr2"
    cmf = "res:/ship/velator.cmf"
    class Runner:
        def __init__(self, *_args, **_kwargs): pass
        def inspect_geometry(self, *_args):
            raise native.NativeSofError(f"Failed to prepare {geometry}")
    monkeypatch.setattr(native, "NativeSofRunner", Runner)
    destination = tmp_path / "native"
    replacements, report = _native_assets(
        Path("target"), [_entry(tmp_path, geometry), _entry(tmp_path, cmf)], destination
    )
    assert replacements == []
    assert report["status"] == "native-verification-errors-reported"
    assert report["geometries"]["success"] is False
    assert geometry in report["warnings"][0]
    assert json.loads((destination / "validation.json").read_text())["verificationErrors"]


def test_unusable_geometry_findings_are_promoted_to_report_warnings(tmp_path, monkeypatch):
    cmf = "res:/ship/animation-only.cmf"
    failure = {
        "path": cmf,
        "issues": ["resource contains no usable meshes"],
        "message": "resource contains no usable meshes",
    }
    class Runner:
        def __init__(self, *_args, **_kwargs): pass
        def inspect_geometry(self, *_args):
            return {
                "success": True,
                "geometries": [{"path": cmf, "good": True, "prepared": True,
                                "meshCount": 0, "meshes": []}],
                "geometryVerification": {
                    "status": "reported-errors",
                    "failureCount": 1,
                    "failedPaths": [cmf],
                    "failures": [failure],
                },
            }
    monkeypatch.setattr(native, "NativeSofRunner", Runner)

    replacements, report = _native_assets(
        Path("target"), [_entry(tmp_path, cmf)], tmp_path / "native"
    )

    assert replacements == []
    assert report["status"] == "native-verification-errors-reported"
    assert report["verificationErrors"][0]["path"] == cmf
    assert cmf in report["warnings"][0]


@pytest.mark.parametrize("extension", [".black", ".red"])
def test_rewritten_objects_are_loaded_from_the_final_private_overlay(tmp_path, monkeypatch, extension):
    entry = _entry(tmp_path, "res:/fx/example" + extension)
    destination = tmp_path / "native"
    mapping = {"res:/ship.gr2": "res:/ship.cmf"}
    overlays = []
    class Runner:
        def __init__(self, *_args, **kwargs):
            self.overlay = kwargs["resource_overlay"]
            overlays.append(self.overlay)
        def rewrite_geometry(self, _report, output, source, requested):
            assert source == entry["path"]
            assert (self.overlay / ("fx/example" + extension)).read_bytes() == b"frozen-resource"
            assert requested == mapping
            assert output.suffix == extension
            output.parent.mkdir(parents=True)
            output.write_bytes(b"converted-object")
            return {"success": True, "changedCount": 1}
        def inspect(self, _report, source):
            assert source == entry["path"]
            assert (self.overlay / ("fx/example" + extension)).read_bytes() == b"converted-object"
            assert (self.overlay / "fx/example.red").read_bytes() == b"converted-object"
            return {"success": True, "blueType": "trinity.EveChildContainer"}
    monkeypatch.setattr(native, "NativeSofRunner", Runner)
    replacements, report = _native_assets(Path("target"), [entry], destination, mapping)
    assert overlays == [destination / "resources", destination / "converted-resources"]
    assert len(replacements) == 1
    assert replacements[0]["logicalPath"] == entry["path"]
    assert report["geometryRewrites"][0]["changedCount"] == 1
    assert Path(entry["sourcePath"]).read_bytes() == b"frozen-resource"


def test_geometry_rewrite_failure_blocks_with_resource_context(tmp_path, monkeypatch):
    class Runner:
        def __init__(self, *_args, **_kwargs): pass
        def rewrite_geometry(self, *_args):
            raise native.NativeSofError("reloaded references differ")
    monkeypatch.setattr(native, "NativeSofRunner", Runner)
    with pytest.raises(ImportBlockedError, match="Geometry reference conversion failed for res:/fx/example.black"):
        _native_assets(Path("target"), [_entry(tmp_path)], tmp_path / "native",
                       {"res:/ship.gr2": "res:/ship.cmf"})


def test_bulk_geometry_rewrite_failure_retains_original_references(tmp_path, monkeypatch):
    entry = _entry(tmp_path)
    progress_updates = []

    class Runner:
        def __init__(self, *_args, **_kwargs):
            pass

        def rewrite_geometry(self, *_args):
            raise native.NativeSofError("target runtime rejected the donor object")

        def inspect(self, *_args):
            return {
                "success": True,
                "blueType": "trinity.EveChildContainer",
                "diagnostics": [],
            }

    monkeypatch.setattr(native, "NativeSofRunner", Runner)
    replacements, report = _native_assets(
        Path("target"),
        [entry],
        tmp_path / "native",
        {"res:/ship.gr2": "res:/ship.cmf"},
        progress=lambda phase, current, total: progress_updates.append(
            (phase, current, total)
        ),
        skip_geometry_rewrite_failures=True,
    )

    assert replacements == []
    assert report["status"] == "native-verification-errors-reported"
    assert report["geometryRewrites"] == [{
        "path": entry["path"],
        "success": False,
        "changedCount": 0,
        "saved": False,
        "error": "target runtime rejected the donor object",
        "retainedOriginalReferences": True,
    }]
    assert report["verificationErrors"][0]["scope"] == "geometry-rewrite"
    assert "retaining its original geometry references" in report["warnings"][0]
    assert progress_updates[-1] == (
        f"Natively validated object: {entry['path']}",
        2,
        2,
    )


@pytest.mark.parametrize("extension", [".black", ".red"])
def test_sof_merge_uses_rewritten_authored_or_compiled_definition(tmp_path, monkeypatch, extension):
    from eve_online_importer import deployment
    from elysian_fsd.resource_index import ResourceRecord

    logical = "res:/dx9/model/spaceobjectfactory/hulls/velator" + extension
    entry = _entry(tmp_path, logical)
    base = tmp_path / "base.black"
    base.write_bytes(b"original-target-aggregate")
    digest = hashlib.md5(base.read_bytes()).hexdigest()
    record = ResourceRecord("res:/dx9/model/spaceobjectfactory/data.black", "aa/base", digest,
                            base.stat().st_size, base.stat().st_size)
    class Index:
        def get(self, path):
            assert path == record.logical_path
            return record
    monkeypatch.setattr(deployment.ResourceIndex, "load", lambda _path: Index())
    monkeypatch.setattr(deployment, "resource_file", lambda _index, _record: base)
    class Runner:
        def __init__(self, *_args, **_kwargs): pass
        def rewrite_geometry(self, _report, output, *_args):
            output.parent.mkdir(parents=True)
            output.write_bytes(b"converted-hull")
            return {"success": True, "changedCount": 1}
        def inspect(self, *_args):
            return {"success": True, "blueType": "trinity.EveSOFDataHull"}
        def merge(self, _report, output, definitions):
            assert set(definitions) == {"hull"}
            assert len(definitions["hull"]) == 1
            hull = definitions["hull"][0]
            assert hull.suffix == extension
            assert hull.read_bytes() == b"converted-hull"
            output.write_bytes(b"target-plus-converted-hull")
            return {"success": True}
    monkeypatch.setattr(native, "NativeSofRunner", Runner)
    replacements, report = _native_assets(Path("target"), [entry], tmp_path / "native",
        {"res:/ship.gr2": "res:/ship.cmf"})
    assert [row["logicalPath"] for row in replacements] == [logical, record.logical_path]
    assert report["sofMerge"]["success"] is True
    assert base.read_bytes() == b"original-target-aggregate"
