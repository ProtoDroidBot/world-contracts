from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
import yaml

from serenity_importer import sof_worker
from serenity_importer.native import (
    NativeSofError, NativeSofRunner, _geometry_mapping,
    _load_native_yaml, _serialized_geometry_graph,
)


OLD = "res:/ships/hull.gr2"
NEW = "res:/ships/hull.cmf"


def native_graph():
    mesh = {"type": "Tr2Mesh", "geometryResPath": "RES:\\Ships\\Hull.GR2",
            "serializedMorphAnimations": [{"type": "Morph", "weights": [1., 2., 3.]}]}
    root = {"type": "EveChildContainer", "objects": [mesh, mesh],
            "name": "mentions " + OLD, "otherGeometry": "res:/other.gr2"}
    root["owner"] = root
    return root


def test_serialized_rewrite_preserves_private_fields_cycles_and_aliases():
    root = native_graph()
    result = _serialized_geometry_graph(root, {OLD: NEW})
    assert len(result["changes"]) == 1
    assert root["objects"][0]["geometryResPath"] == NEW
    assert root["objects"][0]["serializedMorphAnimations"][0]["weights"] == [1., 2., 3.]
    assert root["objects"][0] is root["objects"][1]
    assert root["owner"] is root
    assert root["name"] == "mentions " + OLD
    assert root["otherGeometry"] == "res:/other.gr2"
    restored = yaml.safe_load(yaml.safe_dump(root, sort_keys=False))
    assert _serialized_geometry_graph(restored)["snapshot"] == result["snapshot"]


def test_serialized_reference_snapshot_detects_added_fields_and_alias_changes():
    original = native_graph()
    expected = _serialized_geometry_graph(original)["snapshot"]
    changed = copy.deepcopy(original)
    changed["objects"][1] = copy.deepcopy(changed["objects"][1])
    assert _serialized_geometry_graph(changed)["snapshot"] != expected
    changed = copy.deepcopy(original)
    changed["hiddenField"] = "res:/unrequested.cmf"
    assert _serialized_geometry_graph(changed)["snapshot"] != expected


@pytest.mark.parametrize("mapping", [
    {}, {"res:/../ships/hull.gr2": NEW}, {OLD: "res:/ships/hull.gr2"},
    {"res:/ships/hull.cmf": NEW}, {OLD: "https://example/hull.cmf"},
    {OLD: NEW, OLD.upper(): "res:/conflict.cmf"},
])
def test_rewrite_rejects_invalid_or_ambiguous_mapping(mapping):
    with pytest.raises(ValueError):
        _geometry_mapping(mapping)


def test_serialized_mapping_keys_cannot_be_rewritten_or_merged():
    with pytest.raises(NativeSofError, match="mapping key"):
        _serialized_geometry_graph({"type": "Root", "paths": {OLD: 1}}, {OLD: NEW})


def test_custom_yaml_constructors_are_rejected(tmp_path):
    path = tmp_path / "unsafe.red"
    path.write_text("type: Root\nx: !!python/object/apply:os.system ['unsafe']\n")
    with pytest.raises(NativeSofError, match="Unsupported native serialized YAML"):
        _load_native_yaml(path)


def fake_runner(graph, mutate=None):
    runner = object.__new__(NativeSofRunner)

    def inspect(output, resource_path, *, serialized_export_path, save_path=None, **kwargs):
        if save_path is None:
            value = copy.deepcopy(graph)
        else:
            value = yaml.safe_load(Path(resource_path).read_text())
            if mutate:
                mutate(value)
            save_path.write_bytes(b"native object bytes")
        serialized_export_path.write_text(yaml.safe_dump(value, sort_keys=False))
        result = {"success": True, "blueType": "trinity.EveChildContainer",
                  "reloadedBlueType": "trinity.EveChildContainer", "diagnostics": []}
        output.write_text(json.dumps(result))
        return result

    runner.inspect = Mock(side_effect=inspect)
    return runner


@pytest.mark.parametrize("extension", [".black", ".red"])
def test_native_rewrite_only_publishes_after_full_graph_verification(tmp_path, extension):
    runner = fake_runner(native_graph())
    output = tmp_path / ("rewritten" + extension)
    result = runner.rewrite_geometry(tmp_path / "report.json", output, "res:/ship.black", {OLD: NEW})
    assert result["changedCount"] == 1
    assert result["remainingMappedReferences"] == 0
    assert result["serializedVerification"]["passed"]
    assert output.read_bytes() == b"native object bytes"
    assert runner.inspect.call_count == 2
    assert not output.with_name(output.stem + ".candidate" + extension).exists()


def test_unchanged_object_is_never_reserialized_or_replaced(tmp_path):
    runner = fake_runner(native_graph())
    output = tmp_path / "keep.black"
    output.write_bytes(b"existing bytes")
    result = runner.rewrite_geometry(tmp_path / "report.json", output, "res:/ship.black",
                                     {"res:/unrelated.gr2": "res:/unrelated.cmf"})
    assert result["changedCount"] == 0
    assert not result["saved"]
    assert output.read_bytes() == b"existing bytes"
    assert runner.inspect.call_count == 1


@pytest.mark.parametrize("mutation", [
    lambda value: value.update(unexpected="res:/injected.cmf"),
    lambda value: value["objects"][0].pop("serializedMorphAnimations"),
    lambda value: value["objects"][0].update(geometryResPath=OLD),
    lambda value: value["objects"].__setitem__(1, copy.deepcopy(value["objects"][1])),
])
def test_changed_native_graph_blocks_and_preserves_previous_output(tmp_path, mutation):
    runner = fake_runner(native_graph(), mutation)
    output = tmp_path / "keep.black"
    output.write_bytes(b"existing bytes")
    with pytest.raises(NativeSofError, match="changed the serialized object graph"):
        runner.rewrite_geometry(tmp_path / "report.json", output, "res:/ship.black", {OLD: NEW})
    assert output.read_bytes() == b"existing bytes"
    assert not (tmp_path / "keep.candidate.black").exists()


def test_rewrite_cannot_clobber_a_local_input_through_candidate_name(tmp_path):
    runner = fake_runner(native_graph())
    source = tmp_path / "keep.candidate.black"
    source.write_bytes(b"source bytes")
    with pytest.raises(ValueError, match="separate staged output"):
        runner.rewrite_geometry(tmp_path / "report.json", tmp_path / "keep.black", str(source), {OLD: NEW})
    assert source.read_bytes() == b"source bytes"
    runner.inspect.assert_not_called()


def test_worker_exports_native_serialized_graph_from_reloaded_object(tmp_path):
    original, reloaded = SimpleNamespace(), SimpleNamespace()
    saved = tmp_path / "saved.black"
    serialized = tmp_path / "serialized.red"
    manager = SimpleNamespace(Wait=Mock(), SaveObject=Mock(side_effect=lambda _, path: Path(path).write_bytes(b"native")),
                              SaveObjectToYamlString=Mock(return_value="type: Root\n"))
    blue = SimpleNamespace(resMan=manager)
    audio = SimpleNamespace(GetOrCreateManager=lambda: SimpleNamespace(Disable=Mock()))
    with patch.dict("sys.modules", {"blue": blue, "_trinity_dx11": SimpleNamespace(), "_audio2": audio}), \
         patch.dict(os.environ, {"ELYSIAN_SERENITY_SAVE_PATH": str(saved),
                                 "ELYSIAN_SERENITY_SERIALIZED_EXPORT_PATH": str(serialized)}, clear=True), \
         patch.object(sof_worker.sys, "argv", ["worker", str(tmp_path / "report.json"), "res:/old.black"]), \
         patch.object(sof_worker, "initialize_resource_cache"), \
         patch.object(sof_worker, "initialize_graphics", return_value=(None, None)), \
         patch.object(sof_worker, "load_object", side_effect=[original, reloaded]), \
         patch.object(sof_worker, "inspect_object", return_value={}), \
         patch.object(sof_worker, "run_in_tasklet", side_effect=lambda _, action: action()):
        assert sof_worker.main() == 0
    manager.SaveObjectToYamlString.assert_called_once_with(reloaded)
    assert serialized.read_text() == "type: Root\n"
