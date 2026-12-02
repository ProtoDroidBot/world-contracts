from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from elysian_fsd import ownership, transaction
from eve_online_importer import core, deployment


def _client(root: Path, resources: dict[str, bytes]) -> Path:
    channel = root / "tq"
    channel.mkdir(parents=True)
    records = []
    for number, (name, payload) in enumerate(resources.items()):
        digest = hashlib.md5(payload).hexdigest()
        relative = f"aa/{number:04d}_{digest}"
        physical = root / "ResFiles" / relative
        physical.parent.mkdir(parents=True, exist_ok=True)
        physical.write_bytes(payload)
        records.append(f"{name},{relative},{digest},{len(payload)},{len(payload)}")
    (channel / "resfileindex.txt").write_text("\n".join(records) + "\n", "utf-8")
    (channel / "start.ini").write_text("[main]\nbuild=123\nappname=TEST\n", "utf-8")
    (channel / "resfiledependencies.yaml").write_text("{}\n", "utf-8")
    return root


@pytest.fixture
def installations(tmp_path, monkeypatch):
    repository = tmp_path / "repository"
    runtime = repository / "tools" / ".elysian" / "runtime"
    monkeypatch.setattr(ownership, "REPO_ROOT", repository)
    monkeypatch.setattr(ownership, "SHARED_RUNTIME_ROOT", runtime)
    monkeypatch.setattr(transaction, "SHARED_RUNTIME_ROOT", runtime)
    monkeypatch.setattr(deployment, "REPO_ROOT", repository)
    monkeypatch.setattr(deployment, "_check_stopped", lambda index: None)
    source = _client(tmp_path / "source", {"res:/a.png": b"verified original A", "res:/b.png": b"verified original B"})
    target = _client(tmp_path / "target", {"res:/existing.png": b"original target"})
    return source, target


def _snapshot(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def test_source_mutation_during_native_validation_uses_frozen_verified_bytes(installations, tmp_path, monkeypatch):
    source, target = installations
    original_path = core.ResourceIndex.load(source).physical_path("res:/a.png")
    original = original_path.read_bytes()
    before = _snapshot(target)
    bundle = tmp_path / "bundle"

    def mutate_source(_target, entries, _destination):
        original_path.write_bytes(b"changed while native validation runs")
        selected = next(row for row in entries if row["path"] == "res:/a.png")
        frozen = Path(selected["sourcePath"])
        assert frozen.is_relative_to(bundle / "verified-resources")
        assert frozen != original_path
        assert frozen.read_bytes() == original
        return [], {"status": "test-native-validation"}

    monkeypatch.setattr(deployment, "_native_assets", mutate_source)
    manifest = deployment.prepare_bundle(source, target, ["res:/a.png"], bundle)
    artifact = next(row for row in manifest["artifacts"] if row["logicalName"] == "res:/a.png")
    assert (bundle / artifact["stagedRelative"]).read_bytes() == original
    assert deployment.verify_bundle(bundle)["passed"]
    assert _snapshot(target) == before
    assert original_path.read_bytes() != original


def test_rollback_rejects_receipt_for_another_bundle_without_mutation(installations, tmp_path):
    source, target = installations
    bundle = tmp_path / "bundle"
    deployment.prepare_bundle(source, target, ["res:/a.png"], bundle)
    deployment.apply_bundle(bundle)
    before = _snapshot(target)
    receipt_path = bundle / "receipt.json"
    receipt = json.loads(receipt_path.read_text("utf-8"))
    receipt["bundleId"] = "another-bundle"
    receipt_path.write_text(json.dumps(receipt), "utf-8")
    with pytest.raises(deployment.ImportBlockedError, match="different bundle"):
        deployment.rollback_bundle(bundle)
    assert _snapshot(target) == before
    assert json.loads(receipt_path.read_text("utf-8"))["state"] == "active"


def test_newer_active_layer_blocks_rollback_then_unwinds_exactly(installations, tmp_path):
    source, target = installations
    original = _snapshot(target)
    lower, upper = tmp_path / "lower", tmp_path / "upper"
    lower_manifest = deployment.prepare_bundle(source, target, ["res:/a.png"], lower)
    deployment.apply_bundle(lower)
    after_lower = _snapshot(target)
    deployment.prepare_bundle(source, target, ["res:/b.png"], upper)
    deployment.apply_bundle(upper)
    after_upper = _snapshot(target)
    state_path = deployment.installation_dir(ownership.target_key(deployment.REPO_ROOT / "server")) / "active-installation.json"
    active = json.loads(state_path.read_text("utf-8"))
    assert active["parentInstallation"]["bundleId"] == lower_manifest["bundleId"]
    with pytest.raises(deployment.ImportBlockedError, match="no longer the active layer"):
        deployment.rollback_bundle(lower)
    assert _snapshot(target) == after_upper
    deployment.rollback_bundle(upper)
    assert _snapshot(target) == after_lower
    assert json.loads(state_path.read_text("utf-8"))["bundleId"] == lower_manifest["bundleId"]
    deployment.rollback_bundle(lower)
    assert _snapshot(target) == original
    assert not state_path.exists()


def test_missing_original_replaced_cache_file_blocks_rollback(installations, tmp_path):
    source, target = installations
    target_index = core.ResourceIndex.load(target)
    original_record = target_index.require("res:/existing.png")
    original_path = core.resource_file(target_index, original_record)
    # Replace an existing target logical path while keeping its original cache
    # entry available for restoring the old index during rollback.
    source_index_path = source / "tq" / "resfileindex.txt"
    source_index_path.write_text(source_index_path.read_text("utf-8").replace("res:/a.png", "res:/existing.png"), "utf-8")
    bundle = tmp_path / "bundle"
    deployment.prepare_bundle(source, target, ["res:/existing.png"], bundle, conflict_policy="replace")
    deployment.apply_bundle(bundle)
    original_path.unlink()
    before = _snapshot(target)
    with pytest.raises(deployment.ImportBlockedError, match="Original resource required for rollback changed"):
        deployment.rollback_bundle(bundle)
    assert _snapshot(target) == before
