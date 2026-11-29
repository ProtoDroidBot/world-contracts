#!/usr/bin/env python3
"""Inventory all Nebula 2703993 item types against the exact 3712181 baseline."""

import argparse
from collections import Counter, defaultdict, deque
from functools import cache
from hashlib import file_digest
import importlib
import json
import os
from pathlib import Path
import re
import struct
import sys

from dump_frontier_static import install_blue_stub, native_row
from export_frontier_catalogs_3693609 import read_localization

# The Stage 1 audit owns the client and target snapshot fingerprint checks.
pilot = importlib.import_module("audit-nebula-items")
ROOT = pilot.ROOT
REPORT_ROOT = ROOT / "_local/nebula-content-conversion"
TABLES = {
    **pilot.LOADERS,
    "graphics": "graphicIDsLoader", "groupGraphics": "groupGraphicsLoader",
    "graphicLocations": "graphicLocationsLoader", "graphicMaterialSets": "graphicMaterialSetsLoader",
    "dogmaEffects": "dogmaEffectsLoader", "dogmaUnits": "dogmaUnitsLoader",
    "requiredSkills": "requiredSkillsForTypesLoader", "metaGroups": "metaGroupsLoader",
    "races": "racesLoader", "factions": "factionsLoader",
}
SIDECARS = {
    "icons", "marketGroups", "groupGraphics", "graphicLocations", "graphicMaterialSets",
    "dogmaUnits", "requiredSkills", "metaGroups",
}
STAGE1 = {27039: "added", 27029: "reused-material", 27038: "reused-product"}
TYPE_FIELDS = {
    "variationParentTypeID", "wreckTypeID", "replacementTypeID", "materialTypeID",
}
SPACE_TYPE_FIELDS = {
    "typeid", "environmenttypeid", "hostilespawnertypeid", "constructionsite", "defaultturret",
}
SPACE_TYPE_MAPS = {
    "cargobay.acceptedtypeids", "itemtrader.inputitems", "itemtrader.outputitems",
    "smartdeployable.constructioncost", "smartdeployable.brokenstate.recoverycost",
}
SPACE_TYPE_LIST_FIELDS = {"acceptedtypelistid", "autofittabletypelistid", "typelistid"}
REQUIRED_SKILL_NAME = re.compile(r"requiredSkill[1-6]$")
DOGMA_ATTRIBUTE_LINKS = {
    "chargeRechargeRateID", "chargeRechargeTimeID", "maxAttributeID",
    "dischargeAttributeID", "durationAttributeID", "falloffAttributeID", "rangeAttributeID",
    "trackingSpeedAttributeID", "npcUsageChanceAttributeID", "npcActivationChanceAttributeID",
    "fittingUsageChanceAttributeID", "resistanceAttributeID", "powerAttributeID",
    "modifiedAttributeID", "modifyingAttributeID", "limitingAttributeID",
}


def _positive_id(value):
    if type(value) in (int, float) and value > 0 and value == int(value):
        return int(value)
    if type(value) is str and value.isascii() and value.isdecimal() and int(value) > 0:
        return int(value)
    return None


def _walk(row, path=""):
    if isinstance(row, dict):
        for field, value in row.items():
            child = f"{path}.{field}" if path else field
            yield child, field, value
            yield from _walk(value, child)
    elif isinstance(row, list):
        for index, value in enumerate(row):
            yield from _walk(value, f"{path}[{index}]")


def _normalize_skills(row):
    # The legacy native dictionary exposes its string-keyed entries on _items_.
    if "'_items_'" in row:
        return {"_key": row["_key"], **row["'_items_'"]}
    return row


def load_catalogs(evidence):
    """Return source and target catalogs, generated store rows, and overlay IDs."""
    pinned = {name: evidence.checked_bytes(pilot.DONOR / name, sha=pin)
              for name, pin in pilot.SOURCE_PINS.items()}
    index = pilot.parse_index(pinned["nebula/resfileindex.txt"])
    app_index = pilot.parse_index(pinned["index_nebula.txt"])
    bin_root = pilot.DONOR / "nebula/bin64"
    for name in ("_pyfsd.pyd", "blue.pyd", "python312.dll", *(m + ".pyd" for m in TABLES.values())):
        evidence.checked_bytes(bin_root / name, index_row=app_index["app:/bin64/" + name.lower()])
    localization, _ = evidence.resource(pilot.DONOR / "ResFiles", index, "res:/localizationfsd/localization_fsd_en-us.pickle")
    language, messages = read_localization(localization)
    pilot.require(language == "en-us", "Expected Nebula English localization")
    source = {}
    install_blue_stub()
    sys.path.append(str(bin_root))
    try:
        with os.add_dll_directory(str(bin_root)):
            for table, name in TABLES.items():
                logical = "res:/staticdata/" + name.removesuffix("Loader").lower() + ".fsdbinary"
                path, _ = evidence.resource(pilot.DONOR / "ResFiles", index, logical)
                module = importlib.import_module(name)
                pilot.require(Path(module.__file__).resolve() == (bin_root / (name + ".pyd")).resolve(),
                              f"Unexpected native origin for {name}")
                raw = module.load(str(path))
                keys = list(raw.keys())
                pilot.require(len(keys) == len(raw) == len(set(keys)), f"Duplicate donor IDs in {table}")
                rows = (native_row(table, key, raw[key], messages) for key in keys)
                if table == "requiredSkills":
                    rows = map(_normalize_skills, rows)
                source[table] = pilot.rows_by_key(rows)
    finally:
        sys.path.remove(str(bin_root))

    composition = evidence.json(pilot.SDE / "composition-manifest.json")
    catalog = evidence.json(pilot.CATALOG / "manifest.json")
    store = evidence.json(pilot.STORE / "manifest.json")
    pilot.require((composition["targetBuild"], catalog["build"], store["build"]) == (3712181,) * 3,
                  "Expected Stillness 3712181 catalogs and generated store")
    catalog_relative = (pilot.CATALOG / "manifest.json").relative_to(ROOT).as_posix()
    pilot.require(composition["catalogManifestSHA256"] == evidence.inputs[catalog_relative]["sha256"],
                  "Native and composed target catalog manifests differ")
    target = {}
    for table, name in TABLES.items():
        if table in SIDECARS:
            filename = "sidecars/native/" + name.removesuffix("Loader").lower() + ".jsonl"
            folder, manifest = pilot.CATALOG, catalog["outputs"]
        else:
            filename = table + ".jsonl"
            folder, manifest = pilot.SDE, composition["files"]
        payload = evidence.checked_bytes(folder / filename, sha=manifest[filename]["sha256"])
        target[table] = pilot.rows_by_key(json.loads(line) for line in payload.splitlines())

    def generated(table):
        name = table + "/data.json"
        return json.loads(evidence.checked_bytes(pilot.STORE / "data" / name, sha=store["dataFiles"][name]["sha256"]))

    runtime = {
        "types": pilot.rows_by_key(generated("itemTypes")["types"], "typeID"),
        "typeDogma": {int(key): row for key, row in generated("typeDogma")["typesByTypeID"].items()},
    }
    overlay_ids = defaultdict(list)
    for name, member in (
        ("chemistry3712181.json", "types"), ("remoteRepair3712181.json", "inventoryTypes"),
        ("heavyCreationModules3712181.json", None), ("chemistryCycleController3712181.json", None),
    ):
        data = evidence.json(pilot.OVERLAYS / name)
        rows = data[member] if member else data if isinstance(data, list) else [data]
        for row in rows:
            overlay_ids[row["typeID"]].append(name)
    return source, target, runtime, dict(overlay_ids)


def _different_fields(left, right):
    return sorted(key for key in left.keys() | right.keys()
                  if key not in left or key not in right or left[key] != right[key])


def _reason(code, table, key, **details):
    return {"code": code, "table": table, "key": key, **details}


def _definition_links(table, row):
    """Links between non-type dependency definitions."""
    if table == "marketGroups":
        yield "marketGroups", row.get("parentGroupID"), "parentGroupID"
    elif table == "dogmaAttributes":
        yield "dogmaUnits", row.get("unitID"), "unitID"
    elif table == "typeLists":
        for field in ("includedTypeListIDs", "excludedTypeListIDs"):
            for key in row.get(field, []):
                yield "typeLists", key, field
        for dependency, fields in (("groups", ("includedGroupIDs", "excludedGroupIDs")),
                                   ("categories", ("includedCategoryIDs", "excludedCategoryIDs"))):
            for field in fields:
                for index, key in enumerate(row.get(field, [])):
                    yield dependency, key, f"{field}[{index}]"
    if table in {"dogmaAttributes", "dogmaEffects"}:
        for path, field, value in _walk(row):
            if field in DOGMA_ATTRIBUTE_LINKS:
                yield "dogmaAttributes", value, path
            elif table == "dogmaEffects" and path.startswith("modifierInfo["):
                if field == "effectID":
                    yield "dogmaEffects", value, path
                elif field == "groupID":
                    yield "groups", value, path


def _inventory_checks(source, target):
    @cache
    def definition_state(table, key):
        donor, current = source[table].get(key), target[table].get(key)
        if donor is None:
            return _reason("missing-donor-definition", table, key)
        if donor.get("_unreadableFields"):
            return _reason("unreadable-donor-definition", table, key, fields=donor["_unreadableFields"])
        if current is None:
            return _reason("definition-needs-addition", table, key)
        if fields := _different_fields(donor, current):
            return _reason("definition-conflict", table, key, fields=fields)
        return None

    @cache
    def definition_closure(table, key):
        visited = set()
        remaining = deque([(table, key, [])])
        issues = []
        while remaining:
            current_table, current_key, path = remaining.popleft()
            node = (current_table, current_key)
            if node in visited:
                continue
            visited.add(node)
            if issue := definition_state(*node):
                issues.append({**issue, "via": path})
            donor = source[current_table].get(current_key)
            if donor is None:
                continue
            for next_table, value, field in _definition_links(current_table, donor):
                if next_key := _positive_id(value):
                    remaining.append((next_table, next_key, [*path, field]))
        return issues

    return definition_closure


def _item_dependencies(key, row, source, group, category):
    """Gather donor references with schema-derived paths and explicit namespaces."""
    definitions = [
        ("groups", row.get("groupID"), "types.groupID"),
        ("categories", group.get("categoryID"), "groups.categoryID"),
    ]
    refs = []

    def refer(value, path):
        if parsed := _positive_id(value):
            refs.append((parsed, path))

    for field, table in (("marketGroupID", "marketGroups"), ("metaGroupID", "metaGroups"),
                         ("raceID", "races"), ("factionID", "factions")):
        if row.get(field):
            definitions.append((table, row[field], "types." + field))
    for field in sorted(TYPE_FIELDS):
        refer(row.get(field), "types." + field)
    for index, material in enumerate(source["typeMaterials"].get(key, {}).get("materials", [])):
        refer(material.get("materialTypeID"), f"typeMaterials.materials[{index}].materialTypeID")
    for skill in source["requiredSkills"].get(key, {}):
        refer(skill, f"requiredSkills.{skill}")

    dogma = source["typeDogma"].get(key, {})
    for index, attr in enumerate(dogma.get("dogmaAttributes", [])):
        attr_id = attr["attributeID"]
        path = f"typeDogma.dogmaAttributes[{index}]"
        definitions.append(("dogmaAttributes", attr_id, path + ".attributeID"))
        meta = source["dogmaAttributes"].get(attr_id, {})
        unit = source["dogmaUnits"].get(meta.get("unitID"), {})
        if unit.get("name") == "typeID" or REQUIRED_SKILL_NAME.fullmatch(meta.get("name") or ""):
            refer(attr.get("value"), path + ".value")
    seen_effects = set()
    pending_effects = deque()
    for index, effect in enumerate(dogma.get("dogmaEffects", [])):
        effect_id = effect["effectID"]
        path = f"typeDogma.dogmaEffects[{index}].effectID"
        definitions.append(("dogmaEffects", effect_id, path))
        pending_effects.append((effect_id, path))
    while pending_effects:
        effect_id, path = pending_effects.popleft()
        if effect_id in seen_effects:
            continue
        seen_effects.add(effect_id)
        for mod_path, field, value in _walk(source["dogmaEffects"].get(effect_id, {}).get("modifierInfo", []), "modifierInfo"):
            if field == "skillTypeID":
                refer(value, f"{path}.{mod_path}")
            if field == "effectID" and (next_id := _positive_id(value)):
                pending_effects.append((next_id, f"{path}.{mod_path}"))

    pending_lists = deque()
    for path, field, value in _walk(source["spaceComponentsByType"].get(key, {})):
        token = field.lower()
        location = "spaceComponentsByType." + path
        if token in SPACE_TYPE_FIELDS:
            refer(value, location)
        if path.lower() in SPACE_TYPE_MAPS and isinstance(value, dict):
            for item_id in value:
                refer(item_id, f"{location}.{item_id}")
        if isinstance(value, list) and token in {"acceptedtypeids", "typeids"}:
            for index, item_id in enumerate(value):
                refer(item_id, f"{location}[{index}]")
        if token in {"shipgroupid", "weapongroupid"} and (group_id := _positive_id(value)):
            definitions.append(("groups", group_id, location))
        if path.lower() == "smarthangar.acceptedgroupids" and isinstance(value, dict):
            for group_key in value:
                if group_id := _positive_id(group_key):
                    definitions.append(("groups", group_id, f"{location}.{group_key}"))
        if token.endswith("typelistid") or token in SPACE_TYPE_LIST_FIELDS:
            if list_id := _positive_id(value):
                definitions.append(("typeLists", list_id, location))
                pending_lists.append((list_id, location))
    seen_lists = set()
    while pending_lists:
        list_id, path = pending_lists.popleft()
        if list_id in seen_lists:
            continue
        seen_lists.add(list_id)
        table = source["typeLists"].get(list_id, {})
        for field in ("includedTypeIDs", "excludedTypeIDs"):
            for index, member in enumerate(table.get(field, [])):
                refer(member, f"{path}.{field}[{index}]")
        for field in ("includedTypeListIDs", "excludedTypeListIDs"):
            for index, member in enumerate(table.get(field, [])):
                if child := _positive_id(member):
                    pending_lists.append((child, f"{path}.{field}[{index}]"))
    return definitions, sorted(set(refs))


def _summary(row, tables):
    if row is None:
        return None
    group = tables["groups"].get(row.get("groupID"), {})
    category = tables["categories"].get(group.get("categoryID"), {})
    return {
        "name": row.get("name", {}).get("en") or None,
        "published": row.get("published"), "groupID": row.get("groupID"),
        "groupName": group.get("name", {}).get("en") or None,
        "categoryID": group.get("categoryID"), "categoryName": category.get("name", {}).get("en") or None,
        "graphicID": row.get("graphicID"), "iconID": row.get("iconID"),
        "rowSha256": pilot.sha256(pilot.canonical(row)),
    }


def _asset_bindings(asset_inventory, row, group, category):
    if asset_inventory is None:
        return []
    return asset_inventory.item_bindings(row, group, category)


def build_inventory(source, target, runtime, overlay_ids, asset_inventory):
    """Inventory all source rows and propagate holds over the full discovered graph."""
    source_types, target_types = source["types"], target["types"]
    closure = _inventory_checks(source, target)
    inventory = {}
    reverse = defaultdict(list)
    for key, row in sorted(source_types.items()):
        current = target_types.get(key)
        group = source["groups"].get(row.get("groupID"), {})
        category = source["categories"].get(group.get("categoryID"), {})
        reasons, pending = [], []
        if key == 0:
            reasons.append(_reason("non-item-sentinel", "types", key))
        if row.get("typeID", key) != key or row.get("_unreadableFields"):
            reasons.append(_reason("ambiguous-donor-type", "types", key, unreadableFields=row.get("_unreadableFields", [])))
        label = (row.get("name") or {}).get("en", "")
        if key and (not label.strip() or label == f"Type {key}"):
            reasons.append(_reason("missing-donor-name", "types", key))
        if current is not None:
            if fields := _different_fields(row, current):
                reasons.append(_reason("type-row-conflict", "types", key, fields=fields))
        elif any(key in runtime[table] for table in ("types", "typeDogma")):
            reasons.append(_reason("occupied-runtime-id", "types", key))
        if key in overlay_ids:
            reasons.append(_reason("target-registry-overlay", "types", key, authorities=overlay_ids[key]))
        for table in ("typeDogma", "typeMaterials", "spaceComponentsByType", "requiredSkills"):
            before, after = source[table].get(key), target[table].get(key)
            if current is not None and before != after:
                fields = _different_fields(before, after) if before is not None and after is not None else []
                reasons.append(_reason("attached-row-conflict", table, key, fields=fields,
                                       donorPresent=before is not None, targetPresent=after is not None))
            unreadable_paths = sorted(path for path, field, value in _walk(before)
                                      if field == "_unreadableFields" and value)
            if unreadable_paths:
                reasons.append(_reason("unreadable-donor-attachment", table, key, paths=unreadable_paths))

        definitions, refs = _item_dependencies(key, row, source, group, category)
        for table, dependency, field in definitions:
            if dependency is None:
                reasons.append(_reason("missing-donor-definition-key", table, None, path=field))
                continue
            for issue in closure(table, dependency):
                entry = {**issue, "path": ".".join([field, *issue["via"]])}
                entry.pop("via")
                (pending if entry["code"] == "definition-needs-addition" else reasons).append(entry)
        for dependency, field in refs:
            if dependency not in source_types:
                reasons.append(_reason("missing-donor-type-reference", "types", dependency, path=field))
            elif dependency != key:
                reverse[dependency].append((key, field))

        assets = _asset_bindings(asset_inventory, row, group, category)
        for asset in assets:
            state = asset["disposition"]
            if state != "reuse":
                reason = _reason("asset-" + state, "assets", asset.get("assetKey"), path=asset.get("field"))
                (pending if state == "new-candidate" else reasons).append(reason)
        source_summary = _summary(row, source)
        inventory[key] = {
            "typeID": key, "name": source_summary["name"], "published": source_summary["published"],
            "groupID": source_summary["groupID"], "categoryID": source_summary["categoryID"],
            "idDisposition": "source-only" if current is None else "shared",
            "stage1Role": STAGE1.get(key),
            "targetHasRuntimeReservation": key in overlay_ids or any(key in runtime[table] for table in runtime),
            "source": source_summary, "target": _summary(current, target),
            "directReasons": _unique_reasons(reasons),
            "pendingDependencies": _unique_reasons(pending),
            "typeReferences": [{"typeID": dependency, "path": field} for dependency, field in refs],
            "assetBindings": assets,
            "inheritedHolds": [],
        }

    # Keep the complete edge graph on disk, with one deterministic shortest
    # witness for each transitively held row instead of enumerating every path.
    roots = {key for key, row in inventory.items() if row["directReasons"]}
    held = set(roots)
    next_step = {}
    nodes = deque(sorted(roots))
    while nodes:
        dependency = nodes.popleft()
        for parent, field in sorted(reverse[dependency]):
            if parent not in held:
                held.add(parent)
                next_step[parent] = (dependency, field)
                nodes.append(parent)
    for key, row in inventory.items():
        if key in next_step:
            chain = []
            cursor = key
            while cursor in next_step:
                dependency, field = next_step[cursor]
                chain.append({"typeID": dependency, "path": field})
                cursor = dependency
            row["inheritedHolds"] = [{"originTypeID": cursor, "path": chain}]
        row["disposition"] = ("held" if key in held else "source-only"
                              if row["idDisposition"] == "source-only" else "same-id-no-observed-conflict")
        for ref in row["typeReferences"]:
            dependency = ref["typeID"]
            ref["disposition"] = ("missing-donor-type" if dependency not in inventory else "held" if dependency in held
                                  else "source-only" if dependency not in target_types else "same-id-no-observed-conflict")
    return inventory


def _unique_reasons(rows):
    return [json.loads(encoded) for encoded in sorted({pilot.canonical(row) for row in rows})]


def _write_jsonl(path, rows):
    with path.open("xb") as stream:
        for row in rows:
            stream.write(pilot.canonical(row) + b"\n")


def write_inventory(out):
    from nebula_asset_inventory import AssetInventory

    report = Path(out).resolve()
    if (REPORT_ROOT.resolve() != REPORT_ROOT or REPORT_ROOT not in report.parents
            or report.is_relative_to(REPORT_ROOT / "candidate")):
        raise ValueError(f"Inventory output must be a dedicated directory under {REPORT_ROOT}")
    item_path = report / "items.jsonl"
    asset_path = report / "item-asset-definitions.jsonl"
    resource_path = report / "item-asset-resources.jsonl"
    summary_path = report / "item-inventory-summary.json"
    if any(path.exists() or path.is_symlink() for path in (item_path, asset_path, resource_path, summary_path)):
        raise FileExistsError("Use a fresh inventory output directory")
    evidence = pilot.Evidence()
    source, target, runtime, overlays = load_catalogs(evidence)
    assets = AssetInventory(ROOT, source, target, evidence=evidence)
    inventory = build_inventory(source, target, runtime, overlays, assets)
    report.mkdir(parents=True, exist_ok=True)
    _write_jsonl(item_path, inventory.values())
    definitions = assets.definitions()
    _write_jsonl(asset_path, definitions.values() if isinstance(definitions, dict) else definitions)
    resources = assets.resources()
    _write_jsonl(resource_path, resources.values() if isinstance(resources, dict) else resources)
    counts = Counter(row["disposition"] for row in inventory.values())
    follow_on = Counter(row["disposition"] for row in inventory.values() if row["stage1Role"] is None)
    status_by_origin = defaultdict(Counter)
    for row in inventory.values():
        status_by_origin[row["idDisposition"]].update([row["disposition"]])
    reason_counts = Counter(reason["code"] for row in inventory.values() for reason in row["directReasons"])
    pending_counts = Counter(reason["code"] for row in inventory.values() for reason in row["pendingDependencies"])
    output_info = {}
    for path in (item_path, asset_path, resource_path):
        with path.open("rb") as stream:
            output_info[path.name] = {"bytes": path.stat().st_size, "sha256": file_digest(stream, "sha256").hexdigest()}
    summary = {
        "format": "evejs-nebula-type-inventory-v1", "sourceBuild": 2703993, "targetBuild": 3712181,
        "counts": dict(counts), "followOnCounts": dict(follow_on),
        "countsByKeyOrigin": {origin: dict(statuses) for origin, statuses in status_by_origin.items()},
        "keyCoverage": {
            "donorRows": len(source["types"]), "targetRows": len(target["types"]),
            "sharedIDs": len(source["types"].keys() & target["types"].keys()),
            "sourceOnlyIDs": len(source["types"].keys() - target["types"].keys()),
            "targetOnlyIDs": len(target["types"].keys() - source["types"].keys()),
            "directHoldRows": sum(bool(row["directReasons"]) for row in inventory.values()),
            "inheritedHoldRows": sum(bool(row["inheritedHolds"]) for row in inventory.values()),
            "rowsWithPendingDependencies": sum(bool(row["pendingDependencies"]) for row in inventory.values()),
        },
        "stage1": {key: inventory[key]["stage1Role"] for key in STAGE1},
        "directReasonCounts": dict(reason_counts), "pendingDependencyCounts": dict(pending_counts),
        "tableCoverage": {table: {"source": len(rows), "target": len(target[table])} for table, rows in source.items()},
        "scope": {
            "dispositions": "Audit dispositions identify checked conflicts and free IDs; none constitute release or gameplay qualification.",
            "typeGraph": "Type row references, material yields, skill requirements, type-valued Dogma attributes and effect skill modifiers, and recognized space component references and attached typelists.",
            "limit": "Reverse market, raffle and typelist activations, runtime behavior, undocumented binary references and native asset rendering are not admitted by this audit.",
        },
        "inputFingerprints": {**evidence.inputs, **assets.input_fingerprints},
        "outputs": output_info,
    }
    with summary_path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    pilot.require(os.name == "nt" and sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12)
                  and struct.calcsize("P") == 8, "Run with Windows CPython 3.12 x64")
    summary = write_inventory(args.out)
    print(json.dumps({"counts": summary["counts"], "followOnCounts": summary["followOnCounts"]}, sort_keys=True))


if __name__ == "__main__":
    main()

