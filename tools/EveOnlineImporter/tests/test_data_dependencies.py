"""Dependency checks must survive valid native encoding of incomplete records."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from eve_online_importer import data


def test_effect_modifier_reaches_definitions_and_required_skill():
    # The donor's effect 11055 uses this OwnerRequiredSkillModifier shape.
    references = set(data._record_references("dogmaeffects", {
        "effectID": 11055,
        "durationAttributeID": 5657,
        "rangeAttributeID": 5658,
        "modifierInfo": [{
            "domain": "charID", "func": "OwnerRequiredSkillModifier",
            "modifiedAttributeID": 653, "modifyingAttributeID": 748,
            "operation": 6, "skillTypeID": 3324, "groupID": 76,
        }],
    }))
    assert {
        ("dogmaattributes", 5657), ("dogmaattributes", 5658),
        ("dogmaattributes", 653), ("dogmaattributes", 748),
        ("types", 3324), ("groups", 76),
    } <= references
    assert ("types", 6) not in references  # modifier operation is not an ID


@pytest.mark.parametrize("field,source,target", [
    ("guid", "effects.Laser", "effects.ProjectileFired"),
    ("rangeAttributeID", 54, 999),
    ("isOffensive", 0, 1),
    ("modifierInfo", [{"modifiedAttributeID": 653}], [{"modifiedAttributeID": 54}]),
])
def test_shared_effect_cannot_silently_change_behavior(field, source, target):
    before = {"effectName": "example", "effectCategory": 2, field: source}
    after = {"effectName": "example", "effectCategory": 2, field: target}
    assert data._gameplay_conflicts("dogmaeffects", before, after)


def test_shared_effect_can_reuse_target_localized_presentation():
    before = {"effectName": "example", "effectCategory": 2,
              "displayNameID": 100, "descriptionID": 200}
    after = {**before, "displayNameID": 300, "descriptionID": 400}
    assert not data._gameplay_conflicts("dogmaeffects", before, after)


@pytest.mark.parametrize("field,source,target", [
    ("unitID", 116, 115), ("stackable", 1, 0),
    ("dataType", 11, 5), ("name", "requiredSkill1", "unrelatedAttribute"),
])
def test_shared_attribute_must_preserve_reference_and_stacking_semantics(field, source, target):
    before = {"name": "example", "dataType": 5, field: source}
    after = {"name": "example", "dataType": 5, field: target}
    assert data._gameplay_conflicts("dogmaattributes", before, after)


def planner_with_tables(sources, targets=None):
    targets = targets or {}
    planner = object.__new__(data._Planner)
    planner.target_profile = SimpleNamespace(tables={name: object() for name in sources})
    planner.wanted, planner.blockers, planner.warnings, planner.resources = {}, [], [], set()
    planner.membership_updates, planner.conversions = {}, []
    planner.server_type_overrides, planner.source_keys, planner.type_id_map = {}, {}, {}
    planner.source_tables, planner.target_tables = sources, targets
    planner.source_index = planner.target_index = SimpleNamespace(records=[], get=lambda _path: None)
    planner.table = lambda name, *, source: (sources if source else targets).get(name, {})
    return planner


def test_missing_definition_inside_effect_blocks_whole_import():
    # A complete type+dogma pair can still name an effect whose indirect
    # attribute definition is absent. Native record roundtrips cannot catch it.
    planner = planner_with_tables({
        "types": {700: {"typeID": 700}},
        "typedogma": {700: {"dogmaAttributes": [],
                            "dogmaEffects": [{"effectID": 11055, "isDefault": 1}]}},
        "dogmaeffects": {11055: {"effectName": "example", "modifierInfo": [{
            "func": "ItemModifier", "modifiedAttributeID": 999999,
        }]}},
        "dogmaattributes": {},
    })
    planner.collect([700])
    assert any("999999" in blocker for blocker in planner.blockers)


@pytest.mark.parametrize("unit,table,key", [(116, "types", 3324), (115, "groups", 76)])
def test_dogma_reference_units_close_over_value_not_only_definition(unit, table, key):
    sources = {
        "types": {700: {"typeID": 700}}, "groups": {},
        "typedogma": {700: {"dogmaAttributes": [{"attributeID": 182, "value": float(key)}],
                            "dogmaEffects": []}},
        "dogmaattributes": {182: {"name": "reference", "unitID": unit}},
    }
    sources[table][key] = {"typeID" if table == "types" else "groupID": key}
    planner = planner_with_tables(sources, {"dogmaattributes": sources["dogmaattributes"]})
    planner.collect([700])
    assert key in planner.wanted[table]


def test_caldari_shuttle_stages_explicit_dungeon_spawn_membership():
    planner = planner_with_tables({
        "types": {672: {"typeID": 672}},
        "typelist": {250: {"name": "Allowed Real Item Dungeon Objects", "includedTypeIDs": [672]}},
    }, {"typelist": {250: {"name": "Allowed Real Item Dungeon Objects", "includedTypeIDs": []}}})
    planner.collect([672])
    assert planner.blockers == []
    assert planner.membership_updates == {250: {
        "name": "Allowed Real Item Dungeon Objects", "includedTypeIDs": [672],
    }}
    assert "typelist" not in planner.wanted
    assert planner.conversions == [{"table": "typelist", "listID": 250,
        "role": "Allowed Real Item Dungeon Objects", "field": "includedTypeIDs", "addedIDs": [672]}]


def test_existing_membership_is_reused_and_unrelated_types_are_not_imported():
    planner = planner_with_tables({
        "types": {672: {"typeID": 672}},
        "typelist": {250: {"name": "Allowed", "includedTypeIDs": [672, 601]}},
    }, {"typelist": {250: {"name": "Allowed", "includedTypeIDs": [672]}}})
    planner.collect([672])
    assert planner.blockers == []
    assert set(planner.wanted["types"]) == {672}
    assert planner.membership_updates == {}
    assert planner.conversions == []


@pytest.mark.parametrize("indirect,blocked", [(False, False), (True, True)])
def test_different_default_only_allowed_for_explicit_values_without_indirect_readers(indirect, blocked):
    source_attribute = {"name": "baseWarpSpeed", "dataType": 5, "defaultValue": 0.0}
    target_attribute = {**source_attribute, "defaultValue": 1.0}
    sources = {
        "types": {2078: {"typeID": 2078}},
        "typedogma": {2078: {"dogmaAttributes": [{"attributeID": 1281, "value": 1.0}],
                             "dogmaEffects": [{"effectID": 5, "isDefault": 0}] if indirect else []}},
        "dogmaattributes": {1281: source_attribute},
        "dogmaeffects": {5: {"modifierInfo": [{"modifyingAttributeID": 1281}]}},
    }
    planner = planner_with_tables(sources, {"dogmaattributes": {1281: target_attribute}})
    planner.collect([2078])
    assert bool(planner.blockers) is blocked


def test_remapped_types_rewrite_aligned_keys_and_linked_type_references():
    sources = {
        "types": {
            10: {"typeID": 10, "variationParentTypeID": 20},
            20: {"typeID": 20},
        },
        "typedogma": {
            10: {"dogmaAttributes": [{"attributeID": 182, "value": 20.0}], "dogmaEffects": []},
        },
        "dogmaattributes": {182: {"name": "requiredType", "unitID": 116}},
        "requiredskillsfortypes": {10: {"20": 1}},
        "spacecomponentsbytype": {10: {"cargoBay": {"acceptedTypeIDs": {"20": 0}}}},
        "typelist": {250: {"name": "Allowed", "includedTypeIDs": [10, 20]}},
    }
    targets = {
        "types": {10: {"typeID": 10}},
        "dogmaattributes": sources["dogmaattributes"],
        "typelist": {250: {"name": "Allowed", "includedTypeIDs": []}},
    }
    planner = planner_with_tables(sources, targets)
    planner.type_id_map = {10: 1000, 20: 1001}
    planner.collect([10, 20])
    assert planner.blockers == []
    assert set(planner.wanted["types"]) == {1000, 1001}
    assert planner.wanted["types"][1000] == {"typeID": 1000, "variationParentTypeID": 1001}
    assert planner.wanted["typedogma"][1000]["dogmaAttributes"][0]["value"] == 1001.0
    assert planner.wanted["requiredskillsfortypes"][1000] == {"1001": 1}
    assert planner.wanted["spacecomponentsbytype"][1000]["cargoBay"]["acceptedTypeIDs"] == {"1001": 0}
    assert planner.source_keys["types"] == {1000: 10, 1001: 20}
    assert planner.membership_updates[250]["includedTypeIDs"] == [1000, 1001]


@pytest.mark.parametrize("targets,mapping,message", [
    ({}, {10: 20}, "donor client"),
    ({"types": {1000: {"typeID": 1000}}}, {10: 1000}, "Frontier"),
])
def test_remapped_type_rejects_ids_already_used_by_either_client(targets, mapping, message):
    sources = {"types": {10: {"typeID": 10}, 20: {"typeID": 20}}, "typelist": {}}
    targets = {**targets, "typelist": {}}
    planner = planner_with_tables(sources, targets)
    planner.type_id_map = mapping
    with pytest.raises(data.DataConversionError, match=message):
        planner.collect([10])
