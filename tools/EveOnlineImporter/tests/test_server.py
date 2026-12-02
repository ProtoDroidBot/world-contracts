from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from eve_online_importer import server


REAL_REPOSITORY = server.REPO_ROOT
REAL_RESOLVER = server.verify_server_resolution


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), "utf-8")


def _client(path: Path, build: int, product: str) -> Path:
    channel = path / "tq"
    channel.mkdir(parents=True)
    (channel / "start.ini").write_text(f"[main]\nappname={product}\nbuild={build}\n", "utf-8")
    (channel / "resfileindex.txt").write_text("res:/dummy.png,aa/dummy,9dd4e461268c8034f5c8564e155c67a6,1,1\n", "utf-8")
    (path / "ResFiles" / "aa").mkdir(parents=True)
    (path / "ResFiles" / "aa" / "dummy").write_bytes(b"x")
    return path


def _documents(root: Path, build: int = 3502403) -> dict:
    source = {"provider": "EVE Frontier installed client cache", "profile": "frontier", "buildNumber": build}
    existing = {"typeID": 34, "groupID": 18, "categoryID": 4, "groupName": "Mineral", "name": "Tritanium", "published": True}
    definition = {"attributeID": 55, "name": "rechargeRate", "unitID": 207, "categoryID": 7}
    documents = {
        "itemTypes": {"source": source, "count": 1, "types": [existing]},
        "shipTypes": {"source": source, "count": 0, "ships": []},
        "movementAttributes": {"source": source, "count": 0, "attributes": []},
        "skillTypes": {"source": source, "count": 0, "skills": []},
        "typeDogma": {"source": source, "attributeTypesByID": {"55": definition}, "effectTypesByID": {},
                      "typesByTypeID": {"34": {"typeID": 34, "attributes": {}, "effects": [], "attributeCount": 0, "effectCount": 0}},
                      "counts": {"types": 1, "attributeTypes": 1, "effectTypes": 0, "totalAttributes": 0, "totalEffects": 0}},
        "shipDogmaAttributes": {"source": source, "attributeTypesByID": {"55": definition}, "shipAttributesByTypeID": {},
                                "counts": {"shipTypes": 0, "attributeTypes": 1, "totalAttributes": 0}},
    }
    for name, document in documents.items():
        _write(root / name / "data.json", document)
    return documents


def _report() -> dict:
    return {"sourceBuild": 3503375, "targetBuild": 3502403, "blockers": [], "importedRecords": {"types": [2078]},
            "localizedMessages": {"100": ["Zephyr", {}], "101": ["Prototype Exploration Ship", {}], "102": ["Native capacitor rate", {}]},
            "convertedRecords": {
                "types": {"2078": {"typeNameID": 100, "groupID": 31, "mass": 5000, "capacity": 10, "published": True}},
                "groups": {"31": {"categoryID": 6, "groupNameID": 101}},
                "typedogma": {"2078": {"dogmaAttributes": [{"attributeID": 55, "value": 2 / 3}, {"attributeID": 5796, "value": 1.5}],
                                       "dogmaEffects": [{"effectID": 60001}]}},
                "dogmaattributes": {"5796": {"name": "frontierAttribute", "categoryID": 11, "displayNameID": 102, "unitID": 207}},
                "dogmaeffects": {"60001": {"effectName": "newPassiveEffect", "effectCategory": 0, "modifierInfo": []}},
            }}


@pytest.fixture
def authority(tmp_path, monkeypatch):
    source = _client(tmp_path / "source", 3503375, "EVE")
    target = _client(tmp_path / "target", 3502403, "FRONTIER")
    repository = tmp_path / "repository"
    runtime = repository / "_local" / "frontier-runtime" / "3502403"
    root = runtime / "gameStore" / "data"
    documents = _documents(root)
    (runtime / ".evejs-frontier-runtime").write_text("frontier", "utf-8")
    _write(runtime / "generated-manifest.json", {"profile": "frontier", "build": 3502403,
                                                "outputDataDir": str(tmp_path / "wrong-generated-baseline")})
    monkeypatch.setattr(server, "REPO_ROOT", repository)
    monkeypatch.setattr(server, "verify_server_resolution", lambda root, ids, ships: {"kind": "server-resolver", "passed": True, "typeIDs": ids})
    return source, target, root, documents


def _snapshot(root: Path) -> dict[str, str]:
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest() for path in root.rglob("*") if path.is_file()}


def _staged(result: dict, document: str) -> dict:
    row = next(row for row in result["replacements"] if row["document"] == document)
    return json.loads(Path(row["stagedPath"]).read_text("utf-8"))


def test_default_uses_runtime_authority_not_generated_manifest_output(authority):
    _source, target, root, _documents = authority
    assert server.discover_server_data_root(target) == root.resolve()


def test_missing_runtime_never_creates_or_uses_baseline(authority):
    _source, target, root, _documents = authority
    (root.parents[1] / ".evejs-frontier-runtime").unlink()
    with pytest.raises(server.ServerConversionError, match="No initialized Frontier"):
        server.discover_server_data_root(target)


def test_server_projection_preserves_authority_and_converted_units(authority, tmp_path):
    source, target, root, original = authority
    before = _snapshot(root)
    result = server.plan_server(source, target, [2078], _report(), tmp_path / "staged")
    assert result["blockers"] == []
    assert {row["document"] for row in result["replacements"]} == {"itemTypes", "shipTypes", "movementAttributes", "shipDogmaAttributes", "typeDogma"}
    assert _snapshot(root) == before
    assert result["shipTypeIDs"] == [2078]
    assert result["needsRuntimeAdapter"]
    assert result["retainedDocuments"] == [{"targetPath": str(root / "skillTypes" / "data.json"),
                                            "sha256": before[str(Path("skillTypes/data.json"))], "document": "skillTypes"}]
    item_types = _staged(result, "itemTypes")
    assert item_types["types"][0] == original["itemTypes"]["types"][0]
    assert item_types["types"][1]["name"] == "Zephyr"
    assert item_types["types"][1]["capacitorRechargeModel"] == "frontier-linear"
    assert _staged(result, "shipTypes")["ships"][0]["capacitorRechargeModel"] == "frontier-linear"
    dogma = _staged(result, "typeDogma")
    assert dogma["typesByTypeID"]["2078"]["attributes"]["55"] == pytest.approx(2 / 3)
    assert dogma["attributeTypesByID"]["55"] == original["typeDogma"]["attributeTypesByID"]["55"]
    assert dogma["attributeTypesByID"]["5796"]["categoryID"] == 11
    assert dogma["attributeTypesByID"]["5796"]["displayName"] == "Native capacitor rate"
    assert dogma["effectTypesByID"]["60001"]["name"] == "newPassiveEffect"
    assert all(proof["passed"] for proof in result["proofs"])


def test_server_projection_uses_stored_type_id_in_every_authority(authority, tmp_path):
    source, target, _root, _original = authority
    report = _report()
    report["selectedTypeIDs"] = [2078]
    report["storedTypeIDs"] = [900000]
    report["typeIdMap"] = {"2078": 900000}
    report["importedRecords"]["types"] = [900000]
    report["convertedRecords"]["types"] = {"900000": report["convertedRecords"]["types"].pop("2078")}
    report["convertedRecords"]["typedogma"] = {"900000": report["convertedRecords"]["typedogma"].pop("2078")}
    result = server.plan_server(source, target, [2078], report, tmp_path / "staged")
    assert result["blockers"] == []
    assert result["typeIDs"] == [900000]
    assert result["shipTypeIDs"] == [900000]
    assert _staged(result, "itemTypes")["types"][-1]["typeID"] == 900000
    assert "900000" in _staged(result, "typeDogma")["typesByTypeID"]
    assert _staged(result, "itemTypes")["elysianEveOnlineImports"][-1]["typeIdMap"] == {"2078": 900000}


def test_selected_dependency_skill_is_staged(authority, tmp_path):
    source, target, _root, _documents = authority
    report = _report()
    report["importedRecords"]["types"].append(3328)
    report["convertedRecords"]["types"]["3328"] = {"typeNameID": 103, "groupID": 256, "published": True}
    report["convertedRecords"]["groups"]["256"] = {"categoryID": 16, "name": "Spaceship Command"}
    report["localizedMessages"]["103"] = ["Imported piloting skill", {}]
    result = server.plan_server(source, target, [2078], report, tmp_path / "staged")
    assert not result["blockers"]
    assert result["skillTypeIDs"] == [3328]
    assert _staged(result, "skillTypes")["skills"][0]["name"] == "Imported piloting skill"


def test_shared_target_group_without_existing_item_uses_target_group_metadata(authority, tmp_path, monkeypatch):
    source, target, _root, _documents = authority
    report = _report()
    report["convertedRecords"]["groups"] = {}
    calls = []
    def groups(client, required):
        calls.append((client, required))
        return {31: {"categoryID": 6, "name": "Shared native target group"}}
    monkeypatch.setattr(server, "_target_group_rows", groups)
    result = server.plan_server(source, target, [2078], report, tmp_path / "staged")
    assert not result["blockers"]
    assert calls == [(target, {31})]
    assert _staged(result, "itemTypes")["types"][1]["groupName"] == "Shared native target group"


def test_converter_reference_groups_do_not_require_full_cached_exports(authority, tmp_path, monkeypatch):
    source, target, _root, _documents = authority
    report = _report()
    report["convertedRecords"]["groups"] = {}
    report["serverReferenceGroups"] = {31: {"categoryID": 6, "name": "Native shared group"}}
    def no_cache(*args):
        raise AssertionError("Fresh standalone conversion already supplied its target group metadata")
    monkeypatch.setattr(server, "_target_group_rows", no_cache)
    result = server.plan_server(source, target, [2078], report, tmp_path / "staged")
    assert not result["blockers"]
    assert _staged(result, "itemTypes")["types"][1]["groupName"] == "Native shared group"


@pytest.mark.parametrize("key", [2078, "2078"])
@pytest.mark.parametrize("rate", [0, 2 / 3])
def test_explicit_capacitor_marker_supports_memory_and_json_keys_and_zero_rate(authority, tmp_path, key, rate):
    source, target, _root, _documents = authority
    report = _report()
    report["convertedRecords"]["typedogma"]["2078"]["dogmaAttributes"][0]["value"] = rate
    report["serverTypeOverrides"] = {key: {"capacitorRechargeModel": "frontier-linear"}}
    result = server.plan_server(source, target, [2078], report, tmp_path / "staged")
    assert not result["blockers"]
    assert result["needsRuntimeAdapter"]
    assert _staged(result, "itemTypes")["types"][1]["capacitorRechargeModel"] == "frontier-linear"


def test_explicit_capacitor_marker_rejects_incompatible_server_units(authority, tmp_path):
    source, target, root, documents = authority
    documents["typeDogma"]["attributeTypesByID"]["55"]["unitID"] = 101
    _write(root / "typeDogma" / "data.json", documents["typeDogma"])
    report = _report()
    report["serverTypeOverrides"] = {2078: {"capacitorRechargeModel": "frontier-linear"}}
    result = server.plan_server(source, target, [2078], report, tmp_path / "staged")
    assert "does not match the converted Frontier recharge units" in " ".join(result["blockers"])
    assert not result["replacements"]


@pytest.mark.parametrize("mutation, message", [
    (lambda report: report["convertedRecords"]["dogmaattributes"].clear(), "missing attributes"),
    (lambda report: report["convertedRecords"]["dogmaeffects"].clear(), "missing attributes"),
    (lambda report: report["localizedMessages"].pop("100"), "English name"),
    (lambda report: report.update(targetBuild=9), "different target build"),
    (lambda report: report.update(blockers=["native conversion failed"]), "Native client data conversion must pass"),
    (lambda report: report["convertedRecords"]["types"].clear(), "converted records"),
])
def test_invalid_conversion_never_publishes_server_replacements(authority, tmp_path, mutation, message):
    source, target, root, _documents = authority
    before = _snapshot(root)
    report = _report()
    mutation(report)
    result = server.plan_server(source, target, [2078], report, tmp_path / "staged")
    assert message in " ".join(result["blockers"])
    assert result["replacements"] == []
    assert _snapshot(root) == before


def test_server_type_collision_preserves_existing_row(authority, tmp_path):
    source, target, root, documents = authority
    documents["itemTypes"]["types"].append({"typeID": 2078, "name": "Existing custom item"})
    _write(root / "itemTypes" / "data.json", documents["itemTypes"])
    before = _snapshot(root)
    result = server.plan_server(source, target, [2078], _report(), tmp_path / "staged")
    assert "collision" in " ".join(result["blockers"])
    assert not result["replacements"]
    assert _snapshot(root) == before


def test_explicit_wrong_build_authority_is_rejected(authority, tmp_path):
    source, target, _root, _original = authority
    override = tmp_path / "other-authority"
    _documents(override, build=99)
    result = server.plan_server(source, target, [2078], _report(), tmp_path / "staged", server_root=override)
    assert "not Frontier build" in " ".join(result["blockers"])
    assert not result["replacements"]


def test_live_authority_cannot_be_used_as_staging_folder(authority):
    source, target, root, _documents = authority
    result = server.plan_server(source, target, [2078], _report(), root / "import-stage")
    assert "outside the active server authority" in " ".join(result["blockers"])
    assert not (root / "import-stage").exists()


def test_authority_changed_during_resolver_check_is_rejected(authority, tmp_path, monkeypatch):
    source, target, root, documents = authority
    def change_authority(*args):
        document = documents["itemTypes"]
        document["newerChange"] = "preserve this edit"
        _write(root / "itemTypes" / "data.json", document)
        return {"passed": True}
    monkeypatch.setattr(server, "verify_server_resolution", change_authority)
    result = server.plan_server(source, target, [2078], _report(), tmp_path / "staged")
    assert "authority changed while staging itemTypes" in " ".join(result["blockers"])
    assert not result["replacements"]
    assert json.loads((root / "itemTypes" / "data.json").read_text("utf-8"))["newerChange"] == "preserve this edit"


@pytest.mark.skipif(shutil.which("node") is None or not (REAL_REPOSITORY / "server/src/services/inventory/itemTypeRegistry.js").is_file(), reason="Built Node.js server required")
def test_staged_data_resolves_through_actual_server_modules(authority, tmp_path):
    source, target, root, _documents = authority
    before = _snapshot(root)
    result = server.plan_server(source, target, [2078], _report(), tmp_path / "staged")
    assert not result["blockers"]
    report = REAL_RESOLVER(tmp_path / "staged" / "data", [2078], [2078], repository_root=REAL_REPOSITORY)
    assert report["passed"]
    assert report["types"][0]["name"] == "Zephyr"
    assert report["types"][0]["capacitorRechargeModel"] == "frontier-linear"
    assert report["types"][0]["shipResolved"]
    assert report["types"][0]["movementResolved"]
    assert report["types"][0]["shipDogmaResolved"]
    assert _snapshot(root) == before
