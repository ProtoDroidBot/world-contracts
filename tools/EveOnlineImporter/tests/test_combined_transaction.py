import hashlib
from pathlib import Path

import pytest

from eve_online_importer import data, deployment, runtime_adapter, server
from elysian_fsd import transaction
from test_resources import client


@pytest.fixture
def combined(tmp_path, monkeypatch):
    source = client(tmp_path / "source", {"res:/leaf.png": b"image"}, {})
    target = client(tmp_path / "target", {"res:/existing.png": b"existing"})
    repository = tmp_path / "repository"
    authority = repository / "_local" / "frontier-runtime" / "123" / "gameStore" / "data"
    server_file = authority / "itemTypes" / "data.json"
    dependency_file = authority / "skillTypes" / "data.json"
    for path in (server_file, dependency_file):
        path.parent.mkdir(parents=True)
        path.write_bytes(b'{"original":true}')
    runtime_files = [repository / "server" / "src" / "space" / name for name in ("runtime.ts", "runtime.js")]
    for path in runtime_files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"original runtime")
    monkeypatch.setattr(deployment, "REPO_ROOT", repository)
    monkeypatch.setattr(deployment, "installation_dir", lambda key: tmp_path / "state" / key)
    monkeypatch.setattr(deployment, "active_owner", lambda key: None)
    monkeypatch.setattr(deployment, "_check_stopped", lambda index: None)
    monkeypatch.setattr(transaction, "SHARED_RUNTIME_ROOT", tmp_path / "transactions")
    monkeypatch.setattr(data, "plan_types", lambda *args: {
        "resources": ["res:/leaf.png"], "replacements": [], "blockers": [], "warnings": [],
    })

    def server_plan(source, target, ids, report, destination, server_root=None):
        destination.mkdir(parents=True)
        staged = destination / "data.json"
        staged.write_bytes(b'{"imported":true}')
        return {"blockers": [], "warnings": [], "proofs": [], "targetRoot": str(authority),
                "needsRuntimeAdapter": True,
                "retainedDocuments": [{"targetPath": str(dependency_file), "sha256": hashlib.sha256(dependency_file.read_bytes()).hexdigest()}],
                "replacements": [{"targetPath": str(server_file), "stagedPath": str(staged),
                                  "beforeSha256": hashlib.sha256(server_file.read_bytes()).hexdigest()}]}

    def runtime_plan(repository, destination):
        destination.mkdir(parents=True)
        rows = []
        for path in runtime_files:
            staged = destination / path.name
            staged.write_bytes(b"adapted runtime")
            rows.append({"targetPath": str(path), "stagedPath": str(staged),
                         "beforeSha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        return {"replacements": rows, "proofs": [], "blockers": []}

    monkeypatch.setattr(server, "plan_server", server_plan)
    monkeypatch.setattr(runtime_adapter, "stage_runtime_adapter", runtime_plan)
    bundle = tmp_path / "bundle"
    deployment.prepare_bundle(source, target, [], bundle, type_ids=[2078])
    return bundle, target, server_file, dependency_file, runtime_files


def test_client_server_and_runtime_apply_and_rollback_together(combined):
    bundle, target, server_file, dependency, runtime_files = combined
    index = target / "tq" / "resfileindex.txt"
    before = index.read_bytes()
    assert deployment.apply_bundle(bundle)["passed"]
    assert server_file.read_bytes() == b'{"imported":true}'
    assert all(path.read_bytes() == b"adapted runtime" for path in runtime_files)
    assert deployment.rollback_bundle(bundle)["passed"]
    assert index.read_bytes() == before
    assert server_file.read_bytes() == b'{"original":true}'
    assert all(path.read_bytes() == b"original runtime" for path in runtime_files)


def test_combined_failure_restores_every_scope(combined, monkeypatch):
    bundle, target, server_file, dependency, runtime_files = combined
    index = target / "tq" / "resfileindex.txt"
    before = index.read_bytes()

    def fail_at_index(number, artifact):
        if artifact.index_file:
            raise RuntimeError("simulated interrupted installation")

    monkeypatch.setattr(deployment, "apply_artifacts", lambda artifacts: transaction.apply_artifacts(artifacts, failure_injector=fail_at_index))
    with pytest.raises(RuntimeError, match="simulated"):
        deployment.apply_bundle(bundle)
    assert index.read_bytes() == before
    assert server_file.read_bytes() == b'{"original":true}'
    assert all(path.read_bytes() == b"original runtime" for path in runtime_files)
    assert not (bundle / "receipt.json").exists()


def test_retained_server_dependency_drift_blocks_apply(combined):
    bundle, target, server_file, dependency, runtime_files = combined
    dependency.write_bytes(b"changed definition")
    with pytest.raises(deployment.ImportBlockedError, match="Retained server definition"):
        deployment.apply_bundle(bundle)
    assert server_file.read_bytes() == b'{"original":true}'
    assert all(path.read_bytes() == b"original runtime" for path in runtime_files)
