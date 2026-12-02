import pickle
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from eve_online_importer import data


def test_projection_never_invents_optional_source_metadata():
    source = {"typeID": 2078, "mass": 5.0, "certificateTemplate": 9}
    desired, template, omitted = data._project_record("types", source, {
        1: {"typeID": 1, "mass": 10.0, "platforms": 0, "metaGroupID": 1},
        2: {"typeID": 2, "mass": 20.0, "platforms": 0, "metaGroupID": 1, "radius": 3.0},
    })
    assert template == 1
    assert desired == {"typeID": 2078, "mass": 5.0, "platforms": 0}
    assert omitted == ["certificateTemplate"]


def test_unknown_schema_field_blocks_instead_of_disappearing():
    with pytest.raises(data.DataConversionError, match="has no fields"):
        data._project_record("graphicids", {"unknownBehavior": 3}, {1: {"graphicFile": "res:/x"}})


@pytest.mark.parametrize("payload", [
    b"cos\nsystem\n.", b"(ios\nsystem\n.", b"\x80\x02\x82\x01.",
    b"\x80\x02\x83\x01\x00.", b"\x80\x02\x84\x01\x00\x00\x00.", b"Panything\n.",
])
def test_legacy_pickle_execution_opcodes_are_rejected(payload):
    with pytest.raises(data.DataConversionError, match="nonprimitive"):
        data._primitive_pickle(payload)


def test_primitive_localization_protocol4_roundtrip():
    value = ("en-us", {42: ("Zephyr", None, {"tokens": []})})
    assert data._primitive_pickle(pickle.dumps(value, protocol=4)) == value


def test_native_semantic_equality_never_rounds_identifiers():
    assert not data._native_equal({"typeID": 1000000}, {"typeID": 1000001})
    assert not data._native_equal(True, 1)
    assert data._native_equal({"mass": 0.10000000149}, {"mass": 0.1})


def test_type_reference_remap_only_changes_explicit_type_fields():
    source = {"typeID": 10, "ordinaryID": 10, "nested": {
        "requiredSkillTypeID": 10, "acceptedTypeIDs": {"10": 0}, "values": [10]}}
    assert data._remap_type_references(source, {10: 1000}) == {
        "typeID": 1000, "ordinaryID": 10, "nested": {
            "requiredSkillTypeID": 1000, "acceptedTypeIDs": {"1000": 0}, "values": [10]}}


def test_stored_type_id_map_requires_distinct_unique_uint32_ids():
    assert data.normalize_type_id_map({10: 1000}) == {10: 1000}
    with pytest.raises(data.DataConversionError, match="different"):
        data.normalize_type_id_map({10: 10})
    with pytest.raises(data.DataConversionError, match="unique"):
        data.normalize_type_id_map({10: 1000, 20: 1000})
    with pytest.raises(data.DataConversionError, match="32-bit"):
        data.normalize_type_id_map({10: 0})


def test_presence_candidates_must_correlate_with_all_existing_records(monkeypatch):
    body = bytearray(32)
    struct.pack_into("<Q", body, 8, 2)
    struct.pack_into("<I", body, 16, 1)
    struct.pack_into("<I", body, 24, 2)
    body[20] = 1
    monkeypatch.setattr(data, "CfsdHeader", SimpleNamespace(parse=lambda _: None))
    monkeypatch.setattr(data, "CfsdRootIndex", SimpleNamespace(parse=lambda *_: SimpleNamespace(bucket_offsets=[16])))
    assert data._optional_presence_bits(bytes(32) + bytes(body), 8,
        {1: {"optional": 9}, 2: {}}, {"optional"}) == [(4, 0)]
    assert data._optional_presence_bits(bytes(32) + bytes(body), 8,
        {1: {"required": 9}, 2: {"required": 1}}, {"required"}) == []


def test_optional_presence_patch_must_preserve_every_remaining_field(tmp_path, monkeypatch):
    planner = data._Planner.__new__(data._Planner)
    planner.destination = tmp_path
    original = tmp_path / "original"
    original.write_bytes(b"original")
    planner.target_profile = SimpleNamespace(table=lambda name: SimpleNamespace(resource_path=original))
    payload = bytearray(64)
    payload[36] = 1
    layout = SimpleNamespace(stride=16)
    general = SimpleNamespace(layout=lambda *args: layout,
        _private_record=lambda *args: (bytes(payload), SimpleNamespace(record_offset=0)))
    class Native:
        def __init__(self, _profile): pass
        def verify_table(self, _name, resource_path, **kwargs):
            candidate = resource_path.read_bytes()
            value = {"typeID": 7, "mass": 4.0}
            if candidate[36] & 1: value["metaGroupID"] = 1
            return SimpleNamespace(success=True, probes=[{"value": value}])
    monkeypatch.setattr(data, "NativeLoaderHost", Native)
    monkeypatch.setattr(data, "finalize_cfsd_payload", bytes)
    monkeypatch.setattr(data, "_optional_presence_bits", lambda *args: [(4, 0)])
    actual = planner._remove_optional_fields(general, "types", payload, 7,
        {"typeID": 7, "mass": 4.0, "metaGroupID": 1}, {"typeID": 7, "mass": 4.0}, {})
    assert actual[36] == 0
    assert not list(tmp_path.glob("*probe*"))


def test_native_proof_rejects_changed_original_record_digest(tmp_path, monkeypatch):
    planner = data._Planner.__new__(data._Planner)
    planner.target_profile = object()
    planner.proofs = []
    class Native:
        def __init__(self, _profile): pass
        def verify_table(self, _name, resource_path=None, **kwargs):
            return SimpleNamespace(success=True, error=None, row_count=2,
                probes=[{"keysDigestSha256": "changed" if resource_path else "original"},
                        {"present": True, "value": {"mass": 3.0}}])
    monkeypatch.setattr(data, "NativeLoaderHost", Native)
    with pytest.raises(data.DataConversionError, match="changed existing Frontier"):
        planner._check_payload("types", tmp_path / "candidate", {2: {"mass": 3.0}}, {1: {"mass": 1.0}})
    assert planner.proofs == []


def test_blocked_plan_never_exposes_partial_replacements(tmp_path, monkeypatch):
    class Planner:
        def __init__(self, *_):
            self.source_profile = SimpleNamespace(build=1)
            self.target_profile = SimpleNamespace(build=2)
            self.blockers, self.warnings, self.proofs, self.resources = [], [], [], set()
            self.replacements, self.wanted = [{"logicalPath": "res:/types", "stagedPath": "partial"}], {}
            self.localized_ids, self.target_messages, self.converted_records = {}, {}, {}
            self.server_type_overrides, self.conversions = {}, []
        def collect(self, _ids): pass
        def compile(self): raise data.DataConversionError("native parity failed")
    monkeypatch.setattr(data, "_Planner", Planner)
    result = data.plan_types(Path("source"), Path("target"), [2078], tmp_path)
    assert result["blockers"] == ["native parity failed"]
    assert result["replacements"] == []
    assert result["serverReferenceGroups"] == {}
    assert (tmp_path / "data-plan.json").is_file()


def test_recharge_conversion_uses_declared_units_and_capacity():
    original = {"dogmaAttributes": [{"attributeID": 55, "value": 375000.0},
                                   {"attributeID": 482, "value": 250.0}]}
    actual, metadata = data._convert_recharge(original, {55: {"unitID": 101}}, {55: {"unitID": 207}})
    assert actual["dogmaAttributes"][0]["value"] == pytest.approx(2.0 / 3.0)
    assert original["dogmaAttributes"][0]["value"] == 375000.0
    assert metadata["capacitorRechargeModel"] == "frontier-linear"
    assert data._convert_recharge(original, {55: {"unitID": 101}}, {55: {"unitID": 101}}) == (original, None)


def test_recharge_conversion_rejects_missing_capacity():
    with pytest.raises(data.DataConversionError, match="positive capacity"):
        data._convert_recharge({"dogmaAttributes": [{"attributeID": 55, "value": 375000.0}]},
                               {55: {"unitID": 101}}, {55: {"unitID": 207}})


def test_fresh_same_schema_numeric_conversion_writes_output_path(tmp_path, monkeypatch):
    source = tmp_path / "source"
    target = tmp_path / "target"
    source.write_bytes(b"source")
    target.write_bytes(b"target")
    source_table = SimpleNamespace(schema_fingerprint="same", resource_path=source)
    target_table = SimpleNamespace(schema_fingerprint="same", resource_path=target, logical_path="res:/typedogma")
    planner = data._Planner.__new__(data._Planner)
    planner.source_profile = SimpleNamespace(table=lambda _: source_table)
    planner.target_profile = SimpleNamespace(table=lambda _: target_table)
    planner.target_exports = None
    planner.destination = tmp_path
    planner.wanted = {"typedogma": {2: {"value": 2.0 / 3.0}}}
    planner.membership_updates = {}
    planner.converted_records, planner.replacements, planner.warnings = {}, [], []
    planner.table = lambda name, source: {2: {"value": 375000.0}} if source else {1: {"value": 1.0}}
    planner.localize = lambda row: row
    planner._stage_localization = lambda: None
    checked = []
    planner._check_payload = lambda table, path, *args: checked.append((table, path, path.read_bytes()))
    monkeypatch.setattr(data, "FsdCompiler", lambda _: object())
    monkeypatch.setattr(data, "DocumentLoader", lambda *_: object())
    monkeypatch.setattr(data, "transplant_integer_records", lambda *args, **kwargs: SimpleNamespace(payload=b"cloned"))
    class General:
        def __init__(self, *_): pass
        def layout(self, *_): return object()
        def _patch_leaf(self, table, payload, layout, key, leaf_path, old, new, *_):
            assert leaf_path == ("value",)
            assert old == 375000.0 and new == 2.0 / 3.0
            return b"converted"
    monkeypatch.setattr(data, "GeneralCfsdDocumentEncoder", General)
    planner.compile()
    assert checked == [("typedogma", tmp_path / "typedogma.fsdbinary", b"converted")]
    assert planner.replacements[0]["stagedPath"] == str(tmp_path / "typedogma.fsdbinary")


def test_same_schema_remap_transplants_source_under_stored_key(tmp_path, monkeypatch):
    source = tmp_path / "source"
    target = tmp_path / "target"
    source.write_bytes(b"source")
    target.write_bytes(b"target")
    source_table = SimpleNamespace(schema_fingerprint="same", resource_path=source)
    target_table = SimpleNamespace(schema_fingerprint="same", resource_path=target, logical_path="res:/types")
    planner = data._Planner.__new__(data._Planner)
    planner.source_profile = SimpleNamespace(table=lambda _: source_table)
    planner.target_profile = SimpleNamespace(table=lambda _: target_table)
    planner.target_exports = None
    planner.destination = tmp_path
    planner.wanted = {"types": {1000: {"typeID": 1000, "mass": 4.0}}}
    planner.source_keys = {"types": {1000: 10}}
    planner.type_id_map = {10: 1000}
    planner.membership_updates = {}
    planner.converted_records, planner.replacements, planner.warnings = {}, [], []
    planner.table = lambda name, source: ({10: {"typeID": 10, "mass": 4.0}}
                                          if source else {1: {"typeID": 1, "mass": 1.0}})
    planner.localize = lambda row: row
    planner._stage_localization = lambda: None
    planner._check_payload = lambda *args: None
    monkeypatch.setattr(data, "FsdCompiler", lambda _: object())
    monkeypatch.setattr(data, "DocumentLoader", lambda *_: object())
    calls = []
    def transplant(*args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(payload=b"cloned")
    monkeypatch.setattr(data, "transplant_integer_records", transplant)
    class General:
        def __init__(self, *_): pass
        def layout(self, *_): return object()
        def _patch_leaf(self, table, payload, layout, key, leaf_path, old, new, *_):
            assert (key, leaf_path, old, new) == (1000, ("typeID",), 10, 1000)
            return b"remapped"
    monkeypatch.setattr(data, "GeneralCfsdDocumentEncoder", General)
    planner.compile()
    assert list(calls[0][0][3]) == [10]
    assert calls[0][1]["key_map"] == {10: 1000}
    assert (tmp_path / "types.fsdbinary").read_bytes() == b"remapped"


@pytest.mark.parametrize("ids", [[], [False], [0], [-1], [1.2], ["2078", 2078]])
def test_invalid_type_selections_are_reviewable_blocked_plans(tmp_path, monkeypatch, ids):
    def unexpected(*_): raise AssertionError("Invalid selection must not read a client")
    monkeypatch.setattr(data, "_Planner", unexpected)
    report = data.plan_types(Path("source"), Path("target"), ids, tmp_path)
    assert report["blockers"] == ["Select positive source type IDs"]
    assert report["replacements"] == []


def test_shared_server_groups_use_cached_target_localization_only():
    converted = {"types": {1: {"groupID": 1022}, 2: {"groupID": 9}, 3: {"groupID": 1023}},
                 "groups": {9: {"categoryID": 6}}}
    tables = {"groups": {1022: {"categoryID": 6, "groupNameID": 20},
                         9: {"categoryID": 6, "groupNameID": 21},
                         1023: {"categoryID": 7, "nameID": 22},
                         99: {"categoryID": 1, "groupNameID": 23}}}
    messages = {"res:/localizationfsd/localization_fsd_en-us.pickle": ("en-us", {
        20: (b"Prototype Exploration Ship", None, {}), 21: ("Ignored imported group",),
        22: "Another required group", 23: ("Ignored unreferenced group",)}, object())}
    assert data._server_reference_groups(converted, tables, messages) == {
        "1022": {"categoryID": 6, "name": "Prototype Exploration Ship"},
        "1023": {"categoryID": 7, "name": "Another required group"},
    }
