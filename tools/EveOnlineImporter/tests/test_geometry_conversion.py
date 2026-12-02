from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from elysian_fsd.resource_index import ResourceIndex, ResourceRecord
from eve_online_importer import geometry


CMF = b"cmff\x01\x00\x00\x00verified mesh"


def entry(tmp_path, logical="res:/geometry/ship.gr2", payload=b"donor mesh", action="copy"):
    source = tmp_path / (hashlib.sha256(payload).hexdigest() + ".bin")
    source.write_bytes(payload)
    digest = hashlib.md5(payload).hexdigest()
    record = ResourceRecord(logical, "aa/cache", digest, len(payload), len(payload))
    return {"path": logical, "action": action, "sourcePath": str(source), "md5": digest,
            "size": len(payload), "record": record.render(), "dependencies": [], "selected": True}


def target(tmp_path, payload=None):
    root = tmp_path / "target"
    channel = root / "stillness"
    channel.mkdir(parents=True)
    records = []
    if payload is not None:
        resource = root / "ResFiles/aa/target"
        resource.parent.mkdir(parents=True)
        resource.write_bytes(payload)
        records.append(ResourceRecord("res:/geometry/ship.cmf", "aa/target", hashlib.md5(payload).hexdigest(), len(payload), len(payload)))
    return ResourceIndex(root, channel, records)


def converter(monkeypatch, *, output=CMF, mutate=None, failed=False):
    calls = []
    monkeypatch.setattr(geometry, "_converter", lambda: ("node", Path(__file__).parent / "cli.mjs"))

    def run(args, **kwargs):
        calls.append((args, kwargs))
        if failed:
            return SimpleNamespace(returncode=1, stdout="", stderr="Unsupported morph targets")
        source, result, report_path = Path(args[2]), Path(args[3]), Path(args[5])
        payload = source.read_bytes()
        result.write_bytes(output)
        report = {"converter": "eo-gr2-to-ef-cmf", "version": "1.0.0", "options": {"dropMorphTargets": False},
                  "succeeded": [{"source": "input.gr2", "sourceSha256": hashlib.sha256(payload).hexdigest(),
                    "outputSha256": hashlib.sha256(output).hexdigest(), "inputBytes": len(payload), "outputBytes": len(output),
                    "input": str(source), "output": str(result), "cmfVersion": 1,
                    "verification": "CRC and decoded geometry, areas, skeletons, and animation curves passed",
                    "meshes": [{"name": "ship", "lods": [1, 2]}], "skeletons": [], "animations": [],
                    "warnings": ["Animation curves were resampled"]}], "failed": []}
        if mutate:
            mutate(report)
        report_path.write_text(json.dumps(report), encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="OK", stderr="")

    monkeypatch.setattr(geometry.subprocess, "run", run)
    return calls


def test_adds_verified_cmf_keeps_original_gr2_and_reports_warning(tmp_path, monkeypatch):
    calls = converter(monkeypatch)
    original = entry(tmp_path)
    progress = []
    rows, report = geometry.convert_gr2(
        [original], target(tmp_path), tmp_path / "conversion",
        progress=lambda phase, current, total: progress.append((phase, current, total)),
    )
    assert rows[0] == original
    assert original["path"].endswith(".gr2")
    assert Path(original["sourcePath"]).read_bytes() == b"donor mesh"
    assert len(rows) == 2 and rows[1]["path"] == "res:/geometry/ship.cmf"
    assert rows[1]["action"] == "copy" and rows[1]["geometryConversion"]
    assert Path(rows[1]["sourcePath"]).read_bytes() == CMF
    assert report["mappings"] == {original["path"]: rows[1]["path"]}
    assert report["conversions"][0]["source"] == original["path"]
    assert "resampled" in report["warnings"][0]
    assert "--force" not in calls[0][0] and "--drop-morph-targets" not in calls[0][0]
    assert calls[0][1].get("shell") is not True
    assert progress == [
        (f"Converting GR2: {original['path']}", 0, 1),
        (f"Converted GR2: {original['path']}", 1, 1),
    ]


def test_accepts_verified_animation_only_cmf(tmp_path, monkeypatch):
    def animation_only(report):
        converted = report["succeeded"][0]
        converted["meshes"] = []
        converted["skeletons"] = [{"name": "camera", "bones": 1}]
        converted["animations"] = [{"name": "camera pan", "duration": 2.0, "channels": 2}]

    converter(monkeypatch, mutate=animation_only)
    original = entry(tmp_path, "res:/animation/cameraanimation/fixedbehindship_camera.gr2")
    rows, report = geometry.convert_gr2([original], target(tmp_path), tmp_path / "conversion")

    assert rows[-1]["path"] == "res:/animation/cameraanimation/fixedbehindship_camera.cmf"
    assert report["mappings"] == {original["path"]: rows[-1]["path"]}
    assert report["conversions"][0]["meshes"] == []
    assert report["conversions"][0]["animations"][0]["name"] == "camera pan"


@pytest.mark.parametrize("action", ["reuse", "keep-target"])
def test_retained_gr2_never_requires_converter(tmp_path, monkeypatch, action):
    monkeypatch.setattr(geometry, "_converter", lambda: pytest.fail("retained geometry should not run converter"))
    original = entry(tmp_path, action=action)
    rows, report = geometry.convert_gr2([original], target(tmp_path), tmp_path / "conversion")
    assert rows == [original] and report["status"] == "not-required"
    assert report["mappings"] == {}
    assert not (tmp_path / "conversion").exists()


@pytest.mark.parametrize("policy", ["keep-target", "replace", "error"])
def test_existing_target_cmf_is_reused_without_conversion(tmp_path, monkeypatch, policy):
    monkeypatch.setattr(
        geometry,
        "_converter",
        lambda: pytest.fail("an indexed target CMF must prevent GR2 conversion"),
    )
    existing = CMF + b"target"
    index = target(tmp_path, existing)
    original = entry(tmp_path)

    rows, report = geometry.convert_gr2(
        [original], index, tmp_path / "conversion", policy
    )

    assert rows[0] == original
    assert rows[1]["path"] == "res:/geometry/ship.cmf"
    assert rows[1]["action"] == "reuse"
    assert Path(rows[1]["sourcePath"]).read_bytes() == existing
    assert report["status"] == "already-converted"
    assert report["mappings"] == {original["path"]: rows[1]["path"]}
    assert report["conversions"] == []
    assert report["reused"] == [
        {
            "source": original["path"],
            "target": rows[1]["path"],
            "status": "target-cmf",
        }
    ]
    assert index.read(index.records[0]) == existing
    assert not (tmp_path / "conversion").exists()


@pytest.mark.parametrize("policy", ["keep-target", "replace", "error"])
def test_existing_gr2_cmf_pair_is_not_reconverted(tmp_path, monkeypatch, policy):
    monkeypatch.setattr(geometry, "_converter", lambda: pytest.fail("existing CMF pair must not run converter"))
    original = entry(tmp_path)
    planned = entry(tmp_path, "res:/geometry/ship.cmf", CMF + b"planned")
    rows, report = geometry.convert_gr2([original, planned], target(tmp_path), tmp_path / "conversion", policy)
    assert len(rows) == 2
    assert Path(rows[1]["sourcePath"]).read_bytes() == CMF + b"planned"
    assert rows[1]["action"] == "copy"
    assert report["status"] == "already-converted"
    assert report["mappings"] == {original["path"]: planned["path"]}
    assert report["reused"] == [{"source": original["path"], "target": planned["path"],
                                  "status": "existing-cmf"}]
    assert not (tmp_path / "conversion").exists()


@pytest.mark.parametrize("mutation, match", [
    (lambda row: row.update(size=99), "index size"),
    (lambda row: row.update(md5="0" * 32), "index MD5"),
    (lambda row: row.update(path="res:/other.gr2"), "index path"),
    (lambda row: Path(row["sourcePath"]).write_bytes(b"bad"), "Size mismatch"),
    (lambda row: Path(row["sourcePath"]).write_bytes(b"tampermesh"), "MD5 mismatch"),
])
def test_tampered_source_is_rejected_before_converter(tmp_path, monkeypatch, mutation, match):
    monkeypatch.setattr(geometry, "_converter", lambda: pytest.fail("must verify before invoking converter"))
    original = entry(tmp_path)
    mutation(original)
    with pytest.raises(geometry.GeometryConversionError, match=match):
        geometry.convert_gr2([original], target(tmp_path), tmp_path / "conversion")


@pytest.mark.parametrize("mutation", [
    lambda report: report.update(failed=[{"error": "failure"}]),
    lambda report: report["succeeded"][0].update(outputSha256="0" * 64),
    lambda report: report["succeeded"][0].update(sourceSha256="0" * 64),
    lambda report: report["succeeded"][0].update(verification="unchecked"),
    lambda report: report["succeeded"][0].update(cmfVersion=2),
    lambda report: report["succeeded"][0].update(output="somewhere-else.cmf"),
    lambda report: report["options"].update(dropMorphTargets=True),
    lambda report: report["succeeded"][0].update(meshes=[]),
])
def test_invalid_converter_proof_blocks_output(tmp_path, monkeypatch, mutation):
    converter(monkeypatch, mutate=mutation)
    with pytest.raises(geometry.GeometryConversionError, match="Invalid GR2-to-CMF output"):
        geometry.convert_gr2([entry(tmp_path)], target(tmp_path), tmp_path / "conversion")


def test_renamed_gr2_cannot_pass_as_cmf(tmp_path, monkeypatch):
    converter(monkeypatch, output=b"not a binary CMF")
    with pytest.raises(geometry.GeometryConversionError, match="Expected binary CMF"):
        geometry.convert_gr2([entry(tmp_path)], target(tmp_path), tmp_path / "conversion")


def test_converter_failure_keeps_original_source(tmp_path, monkeypatch):
    converter(monkeypatch, failed=True)
    original = entry(tmp_path)
    with pytest.raises(geometry.GeometryConversionError, match="Unsupported morph targets"):
        geometry.convert_gr2([original], target(tmp_path), tmp_path / "conversion")
    assert Path(original["sourcePath"]).read_bytes() == b"donor mesh"


def test_best_effort_conversion_skips_any_failed_gr2(tmp_path, monkeypatch):
    converter(monkeypatch, failed=True)
    original = entry(tmp_path, "res:/geometry/ship.gr2")
    progress = []

    rows, report = geometry.convert_gr2(
        [original], target(tmp_path), tmp_path / "conversion", skip_failures=True,
        progress=lambda phase, current, total: progress.append((phase, current, total)),
    )

    assert rows == []
    assert report["status"] == "skipped"
    assert report["mappings"] == {}
    assert report["conversions"] == []
    assert report["skipped"][0]["source"] == original["path"]
    assert "will not be imported" in report["warnings"][0]
    assert progress[-1] == (f"Skipped GR2: {original['path']}", 1, 1)


def test_converter_timeout_is_explicit(tmp_path, monkeypatch):
    converter(monkeypatch)
    monkeypatch.setattr(geometry.subprocess, "run", lambda *args, **kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired(args[0], 180)))
    with pytest.raises(geometry.GeometryConversionError, match="timed out"):
        geometry.convert_gr2([entry(tmp_path)], target(tmp_path), tmp_path / "conversion")


def test_target_integrity_is_verified_before_reuse(tmp_path, monkeypatch):
    converter(monkeypatch)
    index = target(tmp_path, CMF)
    index.physical_path(index.records[0]).write_bytes(b"tampered")
    with pytest.raises(geometry.GeometryConversionError, match="Size mismatch"):
        geometry.convert_gr2([entry(tmp_path)], index, tmp_path / "conversion")


def test_duplicate_logical_inputs_and_existing_destination_block(tmp_path, monkeypatch):
    converter(monkeypatch)
    original = entry(tmp_path)
    index = target(tmp_path)
    with pytest.raises(geometry.GeometryConversionError, match="Duplicate"):
        geometry.convert_gr2([original, original], index, tmp_path / "conversion")
    root = tmp_path / "conversion"
    root.mkdir()
    (root / "keep.txt").write_text("keep")
    with pytest.raises(geometry.GeometryConversionError, match="must be empty"):
        geometry.convert_gr2([original], index, root)
    assert (root / "keep.txt").read_text() == "keep"


def test_runtime_discovery_checks_node_version_and_explicit_paths(tmp_path, monkeypatch):
    cli = tmp_path / "converter/cli.mjs"
    cli.parent.mkdir()
    cli.write_text("// converter")
    monkeypatch.setenv("ELYSIAN_GR2_TO_CMF", str(cli.parent))
    monkeypatch.setenv("ELYSIAN_NODE", "custom-node")
    monkeypatch.setattr(geometry.shutil, "which", lambda value: "custom-node.exe" if value == "custom-node" else None)
    monkeypatch.setattr(geometry.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="v24.20.0\n", stderr=""))
    assert geometry._converter() == ("custom-node.exe", cli)
    monkeypatch.setattr(geometry.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="v20.1.0\n", stderr=""))
    with pytest.raises(geometry.GeometryConversionError, match="22 or newer"):
        geometry._converter()
