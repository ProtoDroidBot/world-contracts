from __future__ import annotations

import copy
import shutil

import pytest

from eve_online_importer import server
from test_server import REAL_REPOSITORY, REAL_RESOLVER, _report, _snapshot, _staged, _write, authority


def _memberships():
    return {
        232: {"name": "Rookie ships", "includedTypeIDs": [2078, 5000], "excludedTypeIDs": [],
              "includedGroupIDs": [], "excludedGroupIDs": [], "includedCategoryIDs": [], "excludedCategoryIDs": []},
        250: {"name": "Excluded beginner ships", "includedTypeIDs": [], "excludedTypeIDs": [2078],
              "includedGroupIDs": [], "excludedGroupIDs": [], "includedCategoryIDs": [6], "excludedCategoryIDs": []},
    }


@pytest.fixture
def membership_authority(authority, monkeypatch):
    source, target, root, documents = authority
    rows = [{"listID": 232, "note": "Keep authority metadata", "includedTypeIDs": [5000]},
            {"listID": 999, "includedTypeIDs": [34], "note": "Keep unrelated role"}]
    document = {"source": copy.deepcopy(documents["itemTypes"]["source"]), "typeLists": rows, "count": len(rows)}
    _write(root / "clientTypeLists/data.json", document)
    report = _report()
    report["convertedRecords"]["typelist"] = _memberships()
    report["proofs"] = [{"table": "typelist", "success": True}]
    monkeypatch.setattr(server, "verify_server_resolution", lambda root, ids, ships, **kwargs: {"passed": True, "typeLists": sorted(kwargs.get("type_lists", {}))})
    return source, target, root, document, report


def test_verified_membership_projection_preserves_roles_and_stages_only(authority, membership_authority, tmp_path):
    source, target, root, original, report = membership_authority
    before = _snapshot(root)
    result = server.plan_server(source, target, [2078], report, tmp_path / "stage")
    assert not result["blockers"]
    assert _snapshot(root) == before
    staged = _staged(result, "clientTypeLists")
    by_id = {row["listID"]: row for row in staged["typeLists"]}
    assert by_id[232]["includedTypeIDs"] == [2078, 5000]
    assert by_id[232]["note"] == "Keep authority metadata"
    assert by_id[999] == original["typeLists"][1]
    assert by_id[250]["excludedTypeIDs"] == [2078]
    assert staged["counts"] == {"typeListCount": 3, "includedTypeReferenceCount": 3,
                                "excludedTypeReferenceCount": 1, "includedCategoryReferenceCount": 1,
                                "excludedCategoryReferenceCount": 0, "includedGroupReferenceCount": 0,
                                "excludedGroupReferenceCount": 0}
    proof = next(row for row in result["proofs"] if row.get("document") == "clientTypeLists")
    assert proof["passed"] and proof["preservedRecords"] == 1 and proof["preservedMemberships"] == 2
    assert result["proofs"][-1]["typeLists"] == [232, 250]


def test_empty_authority_receives_full_native_converted_list(membership_authority, tmp_path):
    source, target, root, document, report = membership_authority
    document["typeLists"] = []
    _write(root / "clientTypeLists/data.json", document)
    result = server.plan_server(source, target, [2078], report, tmp_path / "stage")
    assert not result["blockers"]
    assert _staged(result, "clientTypeLists")["typeLists"][0]["includedTypeIDs"] == [2078, 5000]


@pytest.mark.parametrize("mutation, expected", [
    (lambda report: report.update(proofs=[]), "Native-verified client type list conversion"),
    (lambda report: report["convertedRecords"]["typelist"][232].update(includedTypeIDs=[2078]), "memberships absent"),
    (lambda report: report["convertedRecords"]["typelist"][232].update(includedTypeIDs=[True]), "Malformed client type list"),
    (lambda report: report["convertedRecords"]["typelist"][232].update(includedTypeListIDs=[5]), "selectors unsupported"),
])
def test_unverified_or_destructive_membership_projection_is_rejected(membership_authority, tmp_path, mutation, expected):
    source, target, root, document, report = membership_authority
    before = _snapshot(root)
    mutation(report)
    result = server.plan_server(source, target, [2078], report, tmp_path / "stage")
    assert expected in " ".join(result["blockers"])
    assert not result["replacements"]
    assert _snapshot(root) == before


def test_wrong_build_type_list_authority_is_rejected(membership_authority, tmp_path):
    source, target, root, document, report = membership_authority
    document["source"]["buildNumber"] = 99
    _write(root / "clientTypeLists/data.json", document)
    result = server.plan_server(source, target, [2078], report, tmp_path / "stage")
    assert "clientTypeLists does not match Frontier build" in " ".join(result["blockers"])
    assert not result["replacements"]


@pytest.mark.skipif(shutil.which("node") is None or not (REAL_REPOSITORY / "server/src/services/inventory/typeListAuthority.js").is_file(), reason="Built Node.js server required")
def test_actual_server_resolves_included_and_excluded_memberships(membership_authority, tmp_path):
    source, target, root, document, report = membership_authority
    result = server.plan_server(source, target, [2078], report, tmp_path / "stage")
    assert not result["blockers"]
    proof = REAL_RESOLVER(tmp_path / "stage/data", [2078], [2078], repository_root=REAL_REPOSITORY,
                          type_lists=report["convertedRecords"]["typelist"])
    assert proof["passed"]
    rows = {row["listID"]: row for row in proof["typeLists"]}
    assert rows[232]["memberships"] == [{"typeID": 2078, "matched": True, "expected": True, "passed": True}]
    assert rows[250]["memberships"] == [{"typeID": 2078, "matched": False, "expected": False, "passed": True}]
