from pathlib import Path
import hashlib
import shutil

import pytest

from eve_online_importer import runtime_adapter as adapter


@pytest.mark.parametrize("extension,original", [(".ts", adapter._OLD_TS), (".js", adapter._OLD_JS)])
def test_only_known_capacitor_block_changes_and_repeat_is_idempotent(extension, original):
    payload = ("before\r\n" + original.replace("\n", "\r\n") + "\r\nafter").encode()
    patched, changed = adapter._patch_runtime(payload, extension)
    assert changed
    assert patched.startswith(b"before\r\n") and patched.endswith(b"\r\nafter")
    assert b"\n" not in patched.replace(b"\r\n", b"")
    assert adapter._patch_runtime(patched, extension) == (patched, False)


@pytest.mark.parametrize("payload", [b"unknown implementation", (adapter._OLD_JS * 2).encode()])
def test_changed_or_ambiguous_runtime_is_rejected(payload):
    with pytest.raises(ValueError, match="Unknown"):
        adapter._patch_runtime(payload, ".js")


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is required")
def test_stage_validates_real_javascript_branches_without_writing_sources(tmp_path):
    repository = tmp_path / "repository"
    runtime = repository / "server/src/space"
    runtime.mkdir(parents=True)
    before = {}
    for extension, body in [(".ts", adapter._OLD_TS), (".js", adapter._OLD_JS)]:
        path = runtime / ("runtime" + extension)
        payload = ("function update(entity, Cmax, capRatio, deltaSeconds) {\n" + body + "\n}\n").encode()
        path.write_bytes(payload)
        before[path] = payload
    result = adapter.stage_runtime_adapter(repository, tmp_path / "staged")
    assert result["blockers"] == []
    assert len(result["replacements"]) == 2
    assert result["proofs"][0]["checks"] == 18
    assert result["proofs"][0]["javascriptSyntax"]
    assert all(path.read_bytes() == payload for path, payload in before.items())
    assert all(Path(item["stagedPath"]).is_file() for item in result["replacements"])
    for item in result["replacements"]:
        assert item["beforeSha256"] == hashlib.sha256(before[Path(item["targetPath"])]).hexdigest()
        assert item["sha256"] == hashlib.sha256(Path(item["stagedPath"]).read_bytes()).hexdigest()


def test_unknown_runtime_has_no_installable_replacements(tmp_path):
    runtime = tmp_path / "repository/server/src/space"
    runtime.mkdir(parents=True)
    (runtime / "runtime.ts").write_text("unknown implementation", "utf-8")
    result = adapter.stage_runtime_adapter(tmp_path / "repository", tmp_path / "staged")
    assert result["blockers"]
    assert result["replacements"] == []


def test_actual_staged_runtime_survives_normal_typescript_build(tmp_path):
    repository = Path(__file__).resolve().parents[3]
    if shutil.which("node") is None or not (repository / "node_modules/typescript").is_dir():
        pytest.skip("The repository Node.js and TypeScript installation is required")
    originals = {repository / relative: (repository / relative).read_bytes() for relative in adapter.RUNTIME_PATHS}
    result = adapter.stage_runtime_adapter(repository, tmp_path / "staged")
    assert result["blockers"] == []
    assert result["proofs"][0]["typescriptEmission"] is True
    assert all(path.read_bytes() == payload for path, payload in originals.items())
