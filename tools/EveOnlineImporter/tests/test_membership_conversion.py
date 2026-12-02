"""A type-list conversion edits only verified memberships of existing roles."""
from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from eve_online_importer import data


def membership_planner(source_lists, target_lists, *, type_ids=(606,), group_ids=(), type_rows=None, group_rows=None):
    planner = data._Planner.__new__(data._Planner)
    planner.target_profile = SimpleNamespace(tables={"typelist": object()})
    planner.wanted = {"types": type_rows if type_rows is not None else {key: {"typeID": key} for key in type_ids},
                      "groups": group_rows if group_rows is not None else {key: {"groupID": key} for key in group_ids}}
    planner.membership_updates, planner.conversions = {}, []
    planner.blockers, planner.warnings = [], []
    planner.table = lambda name, *, source: (source_lists if source else target_lists) if name == "typelist" else planner.wanted.get(name, {})
    return planner


def target_role(name="Target role"):
    return {"name": name, "description": "Target description", "requireAllFilteredTags": 0,
            **{field: [] for field in (
                "includedTypeIDs", "excludedTypeIDs", "includedGroupIDs", "excludedGroupIDs",
                "includedCategoryIDs", "excludedCategoryIDs", "includedTypeListIDs", "excludedTypeListIDs",
                "includedTags", "excludedTags", "filterByTags",
            )}}


def test_role_edit_preserves_target_order_duplicates_metadata_and_unrelated_memberships():
    source = {232: {"name": "BasicCorvettes", "description": "Source description",
                    "includedTypeIDs": [608, 606, 999], "includedGroupIDs": [25]}}
    target = {232: {"name": "BasicCorvettes", "description": "Frontier description",
                    "includedTypeIDs": [100, 100, 12], "includedGroupIDs": [29],
                    "includedCategoryIDs": [6], "excludedTypeIDs": [13],
                    "includedTags": ["frontier"], "requireAllFilteredTags": 1}}
    original_source, original_target = copy.deepcopy(source), copy.deepcopy(target)
    planner = membership_planner(source, target, type_ids=(608, 606))
    planner._validate_type_memberships()
    assert planner.blockers == []
    assert planner.membership_updates == {232: {
        **target[232], "includedTypeIDs": [100, 100, 12, 606, 608],
    }}
    assert source == original_source and target == original_target
    assert planner.membership_updates[232]["includedTags"] is not target[232]["includedTags"]
    assert "typelist" not in planner.wanted
    assert set(planner.wanted["types"]) == {606, 608}
    assert planner.conversions == [{"table": "typelist", "listID": 232, "role": "BasicCorvettes",
                                   "field": "includedTypeIDs", "addedIDs": [606, 608]}]


def test_multiple_lists_and_fields_merge_without_importing_unselected_ids_or_shared_groups():
    source = {
        1: {"name": "First role", "includedTypeIDs": [606, 999], "excludedTypeIDs": [607],
            "includedGroupIDs": [29, 25]},
        2: {"name": "Second role", "excludedGroupIDs": [29, 25]},
        3: {"name": "Unrelated role", "includedTypeIDs": [999]},
    }
    target = {
        1: {"name": "First role", "includedTypeIDs": [1], "excludedTypeIDs": [9],
            "includedGroupIDs": []},
        2: {"name": "Second role", "excludedGroupIDs": [30], "description": "Retain"},
    }
    planner = membership_planner(source, target, type_ids=(606, 607), group_ids=(29,))
    planner._validate_type_memberships()
    assert planner.blockers == []
    assert planner.membership_updates == {
        1: {**target[1], "includedTypeIDs": [1, 606], "excludedTypeIDs": [9, 607],
            "includedGroupIDs": [29]},
        2: {**target[2], "excludedGroupIDs": [30, 29]},
    }
    assert {(row["listID"], row["field"], tuple(row["addedIDs"])) for row in planner.conversions} == {
        (1, "includedTypeIDs", (606,)), (1, "excludedTypeIDs", (607,)),
        (1, "includedGroupIDs", (29,)), (2, "excludedGroupIDs", (29,)),
    }


@pytest.mark.parametrize("target", [
    {232: {"name": "A different role", "includedTypeIDs": []}},
    {232: {"name": "BasicCorvettes"}},
])
def test_mismatched_role_and_unavailable_target_field_block(target):
    planner = membership_planner({232: {"name": "BasicCorvettes", "includedTypeIDs": [606]}}, target)
    planner._validate_type_memberships()
    assert planner.blockers
    assert planner.membership_updates == {}
    assert planner.conversions == []


def test_new_source_role_is_scoped_to_imported_types_using_target_schema():
    source = {232: {"name": "Source-only role", "description": "Source description",
                    "includedTypeIDs": [606, 999]}}
    target = {100: target_role()}
    original = copy.deepcopy(target)
    planner = membership_planner(source, target)
    planner._validate_type_memberships()
    assert planner.blockers == []
    assert set(planner.membership_updates) == {232}
    row = planner.membership_updates[232]
    assert row["name"] == "Source-only role"
    assert row["description"] == "Source description"
    assert row["includedTypeIDs"] == [606]
    assert row["excludedTypeIDs"] == []
    for field in set(target[100]) - {"name", "description", "includedTypeIDs", "requireAllFilteredTags"}:
        assert row[field] == []
    assert target == original
    assert "typelist" not in planner.wanted


def test_new_role_flattens_group_and_category_selectors_without_broadening_to_target_types():
    source = {232: {"name": "Source-only role", "includedGroupIDs": [25],
                    "includedCategoryIDs": [6], "excludedGroupIDs": [31]}}
    planner = membership_planner(source, {100: target_role()},
        type_rows={606: {"typeID": 606, "groupID": 25}, 607: {"typeID": 607, "groupID": 31},
                   608: {"typeID": 608, "groupID": 53}},
        group_rows={25: {"categoryID": 6}, 31: {"categoryID": 6}, 53: {"categoryID": 7}})
    planner._validate_type_memberships()
    assert planner.blockers == []
    row = planner.membership_updates[232]
    assert set(row["includedTypeIDs"]) - set(row["excludedTypeIDs"]) == {606}
    assert set(row["includedTypeIDs"]) <= {606, 607}
    assert row["excludedTypeIDs"] == [607]
    assert all(row[field] == [] for field in (
        "includedGroupIDs", "excludedGroupIDs", "includedCategoryIDs", "excludedCategoryIDs"))


def test_new_role_cannot_reuse_name_owned_by_another_target_id():
    planner = membership_planner({232: {"name": "Existing target role", "includedTypeIDs": [606]}},
                                 {100: target_role("Existing target role")})
    planner._validate_type_memberships()
    assert planner.blockers
    assert planner.membership_updates == {}


@pytest.mark.parametrize("field,value", [
    ("includedTypeListIDs", [12]), ("excludedTypeListIDs", [13]),
    ("includedTags", ["tag"]), ("excludedTags", ["tag"]), ("filterByTags", ["tag"]),
])
def test_new_role_with_unverified_nested_or_tag_selectors_remains_blocked(field, value):
    planner = membership_planner({232: {"name": "Source-only role", "includedTypeIDs": [606], field: value}},
                                 {100: target_role()})
    planner._validate_type_memberships()
    assert planner.blockers
    assert planner.membership_updates == {}


@pytest.mark.parametrize("name", [None, "", "   "])
def test_an_unnamed_role_is_not_treated_as_a_cross_build_match(name):
    planner = membership_planner({232: {"name": name, "includedTypeIDs": [606]}},
                                 {232: {"name": name, "includedTypeIDs": []}})
    planner._validate_type_memberships()
    assert planner.blockers
    assert planner.membership_updates == {}


@pytest.mark.parametrize("field,opposite,identity,types,groups", [
    ("includedTypeIDs", "excludedTypeIDs", 606, (606,), ()),
    ("excludedTypeIDs", "includedTypeIDs", 606, (606,), ()),
    ("includedGroupIDs", "excludedGroupIDs", 29, (), (29,)),
    ("excludedGroupIDs", "includedGroupIDs", 29, (), (29,)),
])
def test_existing_opposite_membership_blocks_instead_of_changing_target_role(
    field, opposite, identity, types, groups,
):
    target = {232: {"name": "Role", field: [], opposite: [identity]}}
    planner = membership_planner({232: {"name": "Role", field: [identity]}}, target,
                                 type_ids=types, group_ids=groups)
    planner._validate_type_memberships()
    assert planner.blockers
    assert planner.membership_updates == {}
    assert target[232][opposite] == [identity]


def _native_fixture(tmp_path, monkeypatch, *, defect=None, new_role=False):
    original = {232: {"name": "BasicCorvettes", "includedTypeIDs": [],
                       "description": "Preserve this metadata", "excludedTypeIDs": [99]},
                999: {"name": "Untouched", "includedTypeIDs": [1, 2]}}
    desired = {232: {**copy.deepcopy(original[232]), "includedTypeIDs": [606]}}
    if new_role:
        desired[333] = {**target_role("New scoped role"), "includedTypeIDs": [606]}
    payload = tmp_path / "typelist.fsdbinary"
    payload.write_bytes(b"already staged candidate")
    calls = []

    class Native:
        def __init__(self, _profile):
            pass

        def verify_table(self, table, resource_path=None, **kwargs):
            calls.append((table, resource_path, kwargs))
            candidate = resource_path is not None
            digest = "corrupted" if candidate and defect == "unrelated-record" else "preserved"
            probes = [{"keysDigestSha256": digest}]
            if candidate:
                row = copy.deepcopy(desired[232])
                if defect == "metadata":
                    row["description"] = "Unexpected change"
                if defect == "membership":
                    row["includedTypeIDs"] = [606, 777]
                if defect == "removed-field":
                    del row["excludedTypeIDs"]
                if defect != "missing-probe":
                    probes.append({"present": defect != "absent-record", "value": row})
                if new_role:
                    probes.append({"present": True, "value": copy.deepcopy(desired[333])})
            return SimpleNamespace(success=not (candidate and defect == "native-failure"),
                error="native reader failed" if defect == "native-failure" else None,
                row_count=len(original) + (1 if candidate and new_role else 0)
                    + (1 if candidate and defect == "row-count" else 0), probes=probes)

    planner = data._Planner.__new__(data._Planner)
    planner.target_profile, planner.proofs = object(), []
    monkeypatch.setattr(data, "NativeLoaderHost", Native)
    return planner, payload, desired, original, calls


def test_native_membership_proof_preserves_untouched_rows_and_checks_full_edited_row(tmp_path, monkeypatch):
    planner, payload, desired, original, calls = _native_fixture(tmp_path, monkeypatch)
    planner._check_membership_payload(payload, desired, original)
    assert calls[0][0] == calls[1][0] == "typelist"
    assert calls[0][1] is None and calls[1][1] == payload
    assert calls[0][2]["probes"] == [{"keysDigest": [999]}]
    assert calls[1][2]["probes"] == [{"keysDigest": [999]}, {"key": 232}]
    assert planner.proofs and planner.proofs[-1]["success"] is True


def test_native_membership_proof_accounts_for_new_and_edited_roles_separately(tmp_path, monkeypatch):
    planner, payload, desired, original, calls = _native_fixture(tmp_path, monkeypatch, new_role=True)
    planner._check_membership_payload(payload, desired, original)
    assert calls[0][2]["probes"] == [{"keysDigest": [999]}]
    assert calls[1][2]["probes"] == [{"keysDigest": [999]}, {"key": 232}, {"key": 333}]
    assert planner.proofs and planner.proofs[-1]["success"] is True


@pytest.mark.parametrize("defect", [
    "row-count", "unrelated-record", "metadata", "membership", "removed-field",
    "absent-record", "missing-probe", "native-failure",
])
def test_native_membership_proof_rejects_corruption_in_existing_staged_payload(tmp_path, monkeypatch, defect):
    planner, payload, desired, original, _calls = _native_fixture(tmp_path, monkeypatch, defect=defect)
    with pytest.raises(data.DataConversionError):
        planner._check_membership_payload(payload, desired, original)
    assert planner.proofs == []
