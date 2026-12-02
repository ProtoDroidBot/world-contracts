from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml

from eve_online_importer import core, deployment
from elysian_fsd import transaction


def client(root: Path, files: dict[str, bytes], graph: dict | None = None) -> Path:
    channel = root / "tq"
    channel.mkdir(parents=True)
    (root / "ResFiles").mkdir()
    lines = []
    for number, (name, payload) in enumerate(files.items()):
        path = f"aa/{number:04d}_{hashlib.md5(payload).hexdigest()}"
        disk = root / "ResFiles" / path
        disk.parent.mkdir(exist_ok=True)
        disk.write_bytes(payload)
        lines.append(f"{name},{path},{hashlib.md5(payload).hexdigest()},{len(payload)},{len(payload)}")
    (channel / "resfileindex.txt").write_text("\n".join(lines) + "\n", "utf-8")
    (channel / "start.ini").write_text("[main]\nbuild=123\nappname=TEST\n", "utf-8")
    if graph is not None:
        (channel / "resfiledependencies.yaml").write_text(yaml.safe_dump(graph), "utf-8")
    return root


@pytest.fixture
def clients(tmp_path, monkeypatch):
    source = client(tmp_path / "source", {
        "res:/model.red": b"source model", "res:/texture.dds": b"source texture",
        "res:/leaf.png": b"image", "res:/staticdata/types.fsdbinary": b"data",
    }, {"res:/model.red": ["res:/texture.dds"], "res:/unrelated.red": ["res:/bad.tga,"]})
    target = client(tmp_path / "target", {"res:/texture.dds": b"target texture"})
    monkeypatch.setattr(deployment, "REPO_ROOT", tmp_path / "repository")
    monkeypatch.setattr(deployment, "installation_dir", lambda key: tmp_path / "state" / key)
    monkeypatch.setattr(deployment, "active_owner", lambda key: None)
    monkeypatch.setattr(deployment, "_check_stopped", lambda index: None)
    monkeypatch.setattr(transaction, "SHARED_RUNTIME_ROOT", tmp_path / "transactions")
    return source, target


def test_closure_conflict_policy_uses_retained_target(clients):
    source, target = clients
    plan = core.plan_import(source, target, ["res:/model.red"])
    assert plan["blockers"] == []
    assert [(row["path"], row["action"]) for row in plan["entries"]] == [
        ("res:/model.red", "copy"), ("res:/texture.dds", "keep-target")]
    replace = core.plan_import(source, target, ["res:/model.red"], "replace")
    assert replace["summary"]["replace"] == 1
    assert core.plan_import(source, target, ["res:/model.red"], "error")["blockers"]


def test_missing_selected_dependency_blocks_but_unrelated_bad_graph_does_not(clients):
    source, target = clients
    assert not core.plan_import(source, target, ["res:/leaf.png"])["blockers"]
    path = source / "tq" / "resfiledependencies.yaml"
    path.write_text(yaml.safe_dump({"res:/leaf.png": ["res:/absent.dds"]}), "utf-8")
    assert "Missing dependency" in core.plan_import(source, target, ["res:/leaf.png"])["blockers"][0]


def test_protected_data_and_code_are_not_raw_resources(clients):
    source, target = clients
    assert core.plan_import(source, target, ["res:/staticdata/types.fsdbinary"])["blockers"]
    assert core.blocked_reason("res:/code.ccp")
    assert core.blocked_reason("res:/dx9/model/spaceobjectfactory/data.black")


def test_plan_records_stored_id_map_and_rejects_unselected_sources(clients):
    source, target = clients
    plan = core.plan_import(source, target, [], type_ids=[2078], type_id_map={2078: 900000})
    assert plan["blockers"] == []
    assert plan["typeIdMap"] == {"2078": 900000}
    assert any("rewritten" in warning for warning in plan["warnings"])
    blocked = core.plan_import(source, target, [], type_ids=[2078], type_id_map={587: 900000})
    assert any("unselected" in reason for reason in blocked["blockers"])


def test_prepare_rejects_mapping_for_unselected_source_before_touching_clients(tmp_path):
    with pytest.raises(deployment.ImportBlockedError, match="unselected"):
        deployment.prepare_bundle(Path("missing-source"), Path("missing-target"), [],
                                  tmp_path / "bundle", type_ids=[2078],
                                  type_id_map={587: 900000})


def test_resource_alias_and_glob(clients):
    source, target = clients
    assert core.plan_import(source, target, ["res:/model.black"])["summary"]["copy"] == 1
    plan = core.plan_import(source, target, ["res:/leaf.*"])
    assert plan["roots"] == ["res:/leaf.png"]
    index = core.ResourceIndex.load(source)
    physical = index.physical_path("res:/leaf.png")
    assert core.expand_resources(index, [str(physical)]) == ["res:/leaf.png"]


def test_cache_traversal_rejected(clients):
    source, _target = clients
    index = core.ResourceIndex.load(source)
    record = core.ResourceRecord("res:/bad", "../../escape", "0" * 32, 0, 0)
    with pytest.raises(ValueError, match="Unsafe cache"):
        core.resource_file(index, record)


def test_prepare_apply_verify_rollback_exact(clients, tmp_path):
    source, target = clients
    index_path = target / "tq" / "resfileindex.txt"
    before = index_path.read_bytes()
    bundle = tmp_path / "bundle"
    manifest = deployment.prepare_bundle(source, target, ["res:/leaf.png"], bundle)
    assert index_path.read_bytes() == before
    assert deployment.verify_bundle(bundle)["passed"]
    assert deployment.apply_bundle(bundle)["passed"]
    assert deployment.verify_bundle(bundle, installed=True)["passed"]
    index = core.ResourceIndex.load(target)
    assert index.read("res:/leaf.png") == b"image"
    assert deployment.rollback_bundle(bundle)["passed"]
    assert index_path.read_bytes() == before
    assert not (target / "tq" / "resfiledependencies.yaml").exists()
    for row in manifest["artifacts"]:
        if row["beforeSha256"] is None:
            assert not (target / row["targetRelative"]).exists()


def test_target_drift_refuses_apply(clients, tmp_path):
    source, target = clients
    bundle = tmp_path / "bundle"
    deployment.prepare_bundle(source, target, ["res:/leaf.png"], bundle)
    with (target / "tq" / "resfileindex.txt").open("a") as stream:
        stream.write("\n")
    with pytest.raises(deployment.ImportBlockedError, match="index changed"):
        deployment.apply_bundle(bundle)


def test_staged_tamper_and_rollback_drift_are_refused(clients, tmp_path):
    source, target = clients
    bundle = tmp_path / "bundle"
    manifest = deployment.prepare_bundle(source, target, ["res:/leaf.png"], bundle)
    payload = bundle / manifest["artifacts"][0]["stagedRelative"]
    payload.write_bytes(b"tampered")
    with pytest.raises(deployment.ImportBlockedError, match="staged"):
        deployment.apply_bundle(bundle)


def test_bundle_target_escape_is_rejected(clients, tmp_path):
    source, target = clients
    bundle = tmp_path / "bundle"
    deployment.prepare_bundle(source, target, ["res:/leaf.png"], bundle)
    file = bundle / "manifest.json"
    manifest = json.loads(file.read_text())
    manifest["artifacts"][0]["targetRelative"] = "../outside.txt"
    file.write_text(json.dumps(manifest))
    with pytest.raises(deployment.ImportBlockedError, match="escapes"):
        deployment.verify_bundle(bundle)


def test_checksum_mismatch_preserves_client(clients, tmp_path):
    source, target = clients
    index = core.ResourceIndex.load(source)
    index.physical_path("res:/leaf.png").write_bytes(b"BROKEN")
    before = (target / "tq" / "resfileindex.txt").read_bytes()
    with pytest.raises(ValueError, match="mismatch"):
        deployment.prepare_bundle(source, target, ["res:/leaf.png"], tmp_path / "bundle")
    assert (target / "tq" / "resfileindex.txt").read_bytes() == before


def test_native_failure_never_installs(clients, tmp_path, monkeypatch):
    source, target = clients
    def fail(*args):
        raise RuntimeError("native validation failed")
    monkeypatch.setattr(deployment, "_native_assets", fail)
    before = (target / "tq" / "resfileindex.txt").read_bytes()
    with pytest.raises(RuntimeError, match="native validation"):
        deployment.prepare_bundle(source, target, ["res:/leaf.png"], tmp_path / "bundle")
    assert (target / "tq" / "resfileindex.txt").read_bytes() == before


def test_interrupted_index_write_recovers_before_drift_check(clients, tmp_path):
    source, target = clients
    bundle = tmp_path / "bundle"
    manifest = deployment.prepare_bundle(source, target, ["res:/leaf.png"], bundle)
    index_path = target / "tq" / "resfileindex.txt"
    before = index_path.read_bytes()
    root, journal = transaction._new_journal("apply")
    backup = root / "0000.backup"
    backup.write_bytes(before)
    transaction._record(root, journal, {"target": str(index_path), "backup": backup.name,
                        "beforeExisted": True, "beforeSha256": hashlib.sha256(before).hexdigest(),
                        "pending": None})
    index_row = next(row for row in manifest["artifacts"] if row["logicalName"] == "client-index:resfileindex.txt")
    index_path.write_bytes((bundle / index_row["stagedRelative"]).read_bytes())
    assert deployment.apply_bundle(bundle)["passed"]
    assert deployment.rollback_bundle(bundle)["passed"]
    assert index_path.read_bytes() == before


def test_rollback_refuses_modified_installed_file(clients, tmp_path):
    source, target = clients
    bundle = tmp_path / "bundle"
    manifest = deployment.prepare_bundle(source, target, ["res:/leaf.png"], bundle)
    deployment.apply_bundle(bundle)
    installed = target / manifest["artifacts"][0]["targetRelative"]
    installed.write_bytes(b"changed after apply")
    with pytest.raises(deployment.ImportBlockedError, match="installed file"):
        deployment.rollback_bundle(bundle)
    assert installed.read_bytes() == b"changed after apply"


@pytest.mark.parametrize("convert_geometry", [True, False])
def test_geometry_conversion_resources_references_and_graph_apply_and_rollback(clients, tmp_path, monkeypatch, convert_geometry):
    from eve_online_importer import geometry

    _source, target = clients
    old, new, model = "res:/ship.gr2", "res:/ship.cmf", "res:/ship.black"
    source = client(tmp_path / "mesh-source", {old: b"granny", model: old.encode()}, {model: [old]})
    before = {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}
    bundle = tmp_path / "geometry-bundle"

    def convert(entries, _target, output, _policy):
        assert convert_geometry
        assert all(Path(row["sourcePath"]).is_relative_to(bundle / "verified-resources") for row in entries)
        output.mkdir()
        path = output / "ship.cmf"
        payload = b"cmff\x01\x00\x00\x00verified"
        path.write_bytes(payload)
        digest = hashlib.md5(payload).hexdigest()
        row = {"path": new, "action": "copy", "size": len(payload), "md5": digest,
               "sourcePath": str(path), "record": f"{new},converted/mesh,{digest},{len(payload)},{len(payload)}",
               "dependencies": []}
        return entries + [row], {"status": "converted", "mappings": {old: new},
                                 "conversions": [{"source": old, "target": new}], "warnings": []}

    def inspect(_target, entries, output, **options):
        if not convert_geometry:
            assert not options
            return [], {"status": "native-objects-loaded"}
        assert options == {"geometry_mapping": {old: new}}
        assert any(row["path"] == new for row in entries)
        output.mkdir()
        path = output / "ship.black"
        path.write_bytes(new.encode())
        return [{"logicalPath": model, "stagedPath": str(path)}], {
            "status": "native-objects-loaded", "geometryRewrites": [{"path": model, "changedCount": 1}]}

    monkeypatch.setattr(geometry, "convert_gr2", convert)
    monkeypatch.setattr(deployment, "_native_assets", inspect)
    manifest = deployment.prepare_bundle(source, target, [model], bundle, convert_geometry=convert_geometry)
    assert manifest["geometryConversion"]["enabled"] is convert_geometry
    assert {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()} == before
    assert deployment.verify_bundle(bundle)["passed"]
    assert deployment.apply_bundle(bundle)["passed"]
    index = core.ResourceIndex.load(target)
    assert index.read(model) == (new if convert_geometry else old).encode()
    assert index.read(old) == b"granny"
    assert bool(index.get(new)) is convert_geometry
    assert core.dependency_graph(index)[model] == [new if convert_geometry else old]
    assert deployment.verify_bundle(bundle, installed=True)["passed"]
    assert deployment.rollback_bundle(bundle)["passed"]
    assert {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()} == before
