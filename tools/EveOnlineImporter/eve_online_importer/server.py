"""Stage Frontier server reference data from native-verified client conversions.

This adapter writes only into the requested staging directory. It never edits
the live authority and never falls back to EVE Online SDE or code extraction.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from elysian_fsd.hashing import sha256_file
from elysian_fsd.paths import REPO_ROOT
from elysian_fsd.resource_index import ResourceIndex
from serenity_importer.server import (
    _build_attribute_definition, _build_effect_definition, _build_movement_record,
    _build_ship_dogma_record, _build_skill_record, _build_type_dogma_record, _build_type_record,
)

from .core import client_info


SERVER_DOCUMENTS = ("itemTypes", "shipTypes", "movementAttributes", "shipDogmaAttributes", "typeDogma", "skillTypes")
LIST_FIELDS = {"itemTypes": "types", "shipTypes": "ships", "movementAttributes": "attributes", "skillTypes": "skills"}
MAP_FIELDS = {"shipDogmaAttributes": ("attributeTypesByID", "shipAttributesByTypeID"),
              "typeDogma": ("attributeTypesByID", "effectTypesByID", "typesByTypeID")}
TYPE_LIST_FIELDS = tuple(prefix + dimension + "IDs" for prefix in ("included", "excluded")
                         for dimension in ("Type", "Group", "Category"))


class ServerConversionError(RuntimeError):
    pass


def _read(path: Path) -> dict:
    value = json.loads(path.read_text("utf-8"))
    if not isinstance(value, dict):
        raise ServerConversionError(f"Expected a server document object: {path}")
    return value


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", "utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()


def _target_build(target: Path) -> int:
    info = client_info(ResourceIndex.load(target))
    if str(info.get("appName", "")).casefold() != "frontier":
        raise ServerConversionError("The server adapter requires an EVE Frontier target client.")
    try:
        return int(info["build"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ServerConversionError("The Frontier target build is missing.") from exc


def discover_server_data_root(target: Path, server_root: Path | None = None) -> Path:
    """Resolve an existing authority for this build, never create a default."""
    build = _target_build(target)
    if server_root is not None:
        root = Path(server_root).resolve()
    else:
        runtime = REPO_ROOT / "_local" / "frontier-runtime" / str(build)
        marker, manifest = runtime / ".evejs-frontier-runtime", runtime / "generated-manifest.json"
        if not marker.is_file() or not manifest.is_file():
            raise ServerConversionError(f"No initialized Frontier {build} server runtime exists at {runtime}; supply an existing server data authority.")
        metadata = _read(manifest)
        if metadata.get("profile") != "frontier" or int(metadata.get("build", 0)) != build:
            raise ServerConversionError("The Frontier runtime manifest does not match the target client build.")
        # outputDataDir in the generated manifest identifies the build source,
        # not the running server's writable authority.
        root = (runtime / "gameStore" / "data").resolve()
    if not root.is_dir():
        raise ServerConversionError(f"Server data authority does not exist: {root}")
    item_types = root / "itemTypes" / "data.json"
    source = _read(item_types).get("source", {})
    if source.get("profile") != "frontier" or int(source.get("buildNumber", 0)) != build:
        raise ServerConversionError(f"Server data authority is not Frontier build {build}: {root}")
    return root


def _messages(report: dict) -> dict[int, str]:
    result = {}
    for key, value in report.get("localizedMessages", {}).items():
        candidate = value[0] if isinstance(value, (tuple, list)) and value else value
        if isinstance(candidate, bytes):
            candidate = candidate.decode("utf-8", "replace")
        if isinstance(candidate, str) and candidate.strip():
            result[int(key)] = candidate
    return result


def _rows(report: dict, name: str) -> dict[int, dict]:
    records = report.get("convertedRecords", {}).get(name, {})
    if not isinstance(records, dict):
        raise ServerConversionError(f"Converted {name} records must be a mapping.")
    result = {}
    for key, row in records.items():
        if not isinstance(row, dict):
            raise ServerConversionError(f"Converted {name}[{key}] is not a record.")
        result[int(key)] = copy.deepcopy(row)
    return result


def _localized_definition(row: dict, messages: dict[int, str]) -> dict:
    result = copy.deepcopy(row)
    for field in ("displayName", "description"):
        value = messages.get(result.get(field + "ID"))
        if value:
            result[field] = value
    if "categoryID" in result:
        result["attributeCategoryID"] = result["categoryID"]
    return result


def _target_group_rows(target: Path, required: set[int]) -> dict[int, dict]:
    """Read shared groups that have no prior item in the server authority.

    The converter can legitimately reuse an empty Frontier group. Its label
    and category still come from the selected target's existing native export,
    whose source fingerprint must match this client. This never exports data.
    """
    from elysian_fsd.discovery import discover_build_profile
    from elysian_fsd.exports import discover_export_root, table_export_path
    from elysian_fsd.jsonlines import load_jsonl_table
    from elysian_fsd.native_export import export_is_current
    from .data import _primitive_pickle

    profile = discover_build_profile(target)
    exported = discover_export_root(profile.build)
    if exported is None or not export_is_current(profile, exported):
        raise ServerConversionError("A current target groups export is required to resolve shared groups with no existing server item.")
    path = table_export_path(exported, "groups")
    if path is None:
        raise ServerConversionError("The target groups export is missing.")
    rows = load_jsonl_table(path)
    index = ResourceIndex.load(target)
    localization = index.get("res:/localizationfsd/localization_fsd_en-us.pickle")
    messages = _primitive_pickle(index.read(localization, verify=True))[1] if localization is not None else {}
    result = {}
    for key in required:
        if key not in rows:
            continue
        row = copy.deepcopy(rows[key])
        value = messages.get(row.get("groupNameID", row.get("nameID")))
        name = value[0] if isinstance(value, (tuple, list)) and value else value
        if isinstance(name, bytes):
            name = name.decode("utf-8", "replace")
        if isinstance(name, str):
            row["name"] = name
        result[key] = row
    return result


def _list_records(document: dict, field: str) -> dict[int, dict]:
    rows = document.get(field)
    if not isinstance(rows, list) or any(not isinstance(row, dict) or "typeID" not in row for row in rows):
        raise ServerConversionError(f"Malformed server list {field}.")
    result = {int(row["typeID"]): row for row in rows}
    if len(result) != len(rows):
        raise ServerConversionError(f"Duplicate server type IDs in {field}.")
    return result


def _insert_list(document: dict, field: str, additions: list[dict]) -> None:
    existing = _list_records(document, field)
    for row in additions:
        key = int(row["typeID"])
        if key in existing and existing[key] != row:
            raise ServerConversionError(f"Server authority collision for type {key} in {field}; existing rows are preserved.")
        if key not in existing:
            document[field].append(row)
            existing[key] = row
    document["count"] = len(document[field])


def _insert_map(document: dict, field: str, key: int, row: dict) -> None:
    if not isinstance(document.get(field), dict):
        raise ServerConversionError(f"Malformed server mapping {field}.")
    key = str(key)
    current = document[field].get(key)
    if current is not None and current != row:
        raise ServerConversionError(f"Server authority collision for {field}[{key}]; existing rows are preserved.")
    document[field][key] = row


def _preservation(before: dict, after: dict, name: str) -> dict:
    fields = (LIST_FIELDS[name],) if name in LIST_FIELDS else MAP_FIELDS[name]
    proofs = {}
    for field in fields:
        if isinstance(before[field], list):
            original = _list_records(before, field)
            current = _list_records(after, field)
            preserved = {key: current.get(key) for key in original}
        else:
            original = before[field]
            preserved = {key: after[field].get(key) for key in original}
        if original != preserved:
            raise ServerConversionError(f"Existing server records changed in {name}.{field}.")
        proofs[field] = {"preservedRows": len(original), "sha256": _digest(original)}
    return {"document": name, "passed": True, "existingRecords": proofs}


def _type_list_record(key: int, row: dict) -> dict:
    if key <= 0:
        raise ServerConversionError("Client type list IDs must be positive integers.")
    unsupported = [field for field in ("includedTypeListIDs", "excludedTypeListIDs", "includedTags", "excludedTags", "filterByTags") if row.get(field)]
    if unsupported:
        raise ServerConversionError(f"Client type list {key} uses selectors unsupported by the server authority: {', '.join(unsupported)}.")
    result = {"listID": key}
    for field in TYPE_LIST_FIELDS:
        values = row.get(field, [])
        if not isinstance(values, list) or any(isinstance(value, bool) or not isinstance(value, int) or value <= 0 for value in values):
            raise ServerConversionError(f"Malformed client type list {key}.{field}.")
        result[field] = sorted(set(values))
    return result


def _type_list_rows(document: dict) -> dict[int, dict]:
    rows = document.get("typeLists")
    if not isinstance(rows, list):
        raise ServerConversionError("Malformed client type list authority.")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or isinstance(row.get("listID"), bool) or not isinstance(row.get("listID"), int):
            raise ServerConversionError("Malformed client type list authority record.")
        key = row["listID"]
        _type_list_record(key, row)
        if key in result:
            raise ServerConversionError(f"Duplicate server client type list {key}.")
        result[key] = row
    return result


def _merge_type_lists(document: dict, converted: dict[int, dict]) -> dict:
    """Project native-verified memberships without discarding server roles."""
    existing = _type_list_rows(document)
    before = copy.deepcopy(existing)
    for key, source in converted.items():
        projected = _type_list_record(key, source)
        current = existing.get(key)
        if current is None:
            document["typeLists"].append(projected)
            existing[key] = projected
            continue
        for field in TYPE_LIST_FIELDS:
            if not set(current.get(field, [])) <= set(projected[field]):
                raise ServerConversionError(f"Server client type list {key}.{field} has memberships absent from the verified client conversion; existing roles are preserved.")
        current.update({field: projected[field] for field in TYPE_LIST_FIELDS})
    unchanged = {key: row for key, row in before.items() if key not in converted}
    if any(existing[key] != row for key, row in unchanged.items()):
        raise ServerConversionError("Unrelated server client type list records changed.")
    document["count"] = len(document["typeLists"])
    document["counts"] = {"typeListCount": document["count"], **{
        field[:-3] + "ReferenceCount": sum(len(row.get(field, [])) for row in document["typeLists"])
        for field in TYPE_LIST_FIELDS}}
    return {"document": "clientTypeLists", "passed": True, "preservedRecords": len(unchanged),
            "preservedDigest": _digest(unchanged), "convertedListIDs": sorted(converted),
            "preservedMemberships": sum(len(row.get(field, [])) for row in before.values() for field in TYPE_LIST_FIELDS)}


def verify_server_resolution(data_root: Path, type_ids: list[int], ship_ids: list[int], *, repository_root: Path | None = None,
                             type_lists: dict[int, dict] | None = None) -> dict:
    """Run the real item/ship/reference resolvers against an isolated store."""
    repository = Path(repository_root or REPO_ROOT).resolve()
    executable = os.environ.get("ELYSIAN_NODE") or shutil.which("node")
    if not executable:
        raise ServerConversionError("Node.js is required to verify staged server item and ship resolution.")
    module_root = repository / "server" / "src"
    required = ("services/inventory/itemTypeRegistry.js", "services/chat/shipTypeRegistry.js", "services/_shared/referenceData.js")
    if type_lists:
        required += ("services/inventory/typeListAuthority.js",)
    if any(not (module_root / path).is_file() for path in required):
        raise ServerConversionError("Build the local server JavaScript (npm run build) before staging server imports.")
    script = r"""
const path = require('path');
const request = JSON.parse(process.argv[1]);
const root = request.moduleRoot;
const database = require(path.join(root, 'gameStore'));
const items = require(path.join(root, 'services/inventory/itemTypeRegistry'));
const ships = require(path.join(root, 'services/chat/shipTypeRegistry'));
const reference = require(path.join(root, 'services/_shared/referenceData'));
const dogma = reference.readStaticTable(reference.TABLE.TYPE_DOGMA);
const shipDogma = reference.readStaticTable(reference.TABLE.SHIP_DOGMA_ATTRIBUTES);
const movement = reference.readStaticRows(reference.TABLE.MOVEMENT_ATTRIBUTES);
const results = request.typeIDs.map(id => {
    const item = items.resolveItemByTypeID(id);
    const isShip = request.shipIDs.includes(id);
    const ship = isShip ? ships.resolveShipByTypeID(id) : null;
    const profile = movement.find(row => Number(row.typeID) === id);
    const typeDogma = dogma.typesByTypeID && dogma.typesByTypeID[String(id)];
    const attributes = shipDogma.shipAttributesByTypeID && shipDogma.shipAttributesByTypeID[String(id)];
    return {typeID:id, name:item && item.name, itemResolved:Boolean(item && item.name),
        capacitorRechargeModel:item && item.capacitorRechargeModel,
        dogmaResolved:Boolean(typeDogma), shipRequired:isShip,
        shipResolved:!isShip || Boolean(ship && ship.name),
        movementResolved:!isShip || Boolean(profile),
        shipDogmaResolved:!isShip || Boolean(attributes)};
});
const listResults = Object.entries(request.typeLists || {}).map(([key, expected]) => {
    const authority = require(path.join(root, 'services/inventory/typeListAuthority'));
    const actual = authority.getTypeList(Number(key));
    const same = actual && Object.entries(expected).filter(([field]) => field !== 'listID').every(([field, values]) =>
        JSON.stringify([...actual[field]].sort((a,b) => a-b)) === JSON.stringify([...new Set(values)].sort((a,b) => a-b)));
    const memberships = request.typeIDs.map(typeID => {
        const context = items.resolveItemByTypeID(typeID);
        const contains = prefix => ['Type', 'Group', 'Category'].some(dimension =>
            (expected[prefix + dimension + 'IDs'] || []).includes(Number(context && context[dimension.toLowerCase() + 'ID'])));
        const expectedMatch = contains('included') && !contains('excluded');
        const matched = authority.matchesTypeList({typeID}, Number(key));
        return {typeID, matched, expected:expectedMatch, passed:matched === expectedMatch};
    });
    return {listID:Number(key), passed:Boolean(same) && memberships.every(row => row.passed), memberships};
});
const passed = results.every(row => row.itemResolved && row.dogmaResolved && row.shipResolved && row.movementResolved && row.shipDogmaResolved) && listResults.every(row => row.passed);
database._closeSqliteForTests();
console.log('ELYSIAN_SERVER_PROOF=' + JSON.stringify({kind:'server-resolver',passed,types:results,typeLists:listResults,dataRoot:database._dataDir}));
process.exit(passed ? 0 : 2);
"""
    environment = os.environ.copy()
    environment.pop("NODE_OPTIONS", None)
    environment.pop("NODE_PATH", None)
    environment["EVEJS_GAMESTORE_DATA_DIR"] = str(Path(data_root).resolve())
    environment["EVEJS_PERSISTENCE_WORKER"] = "0"
    request = {"moduleRoot": str(module_root), "typeIDs": type_ids, "shipIDs": ship_ids,
               "typeLists": {str(key): _type_list_record(key, row) for key, row in (type_lists or {}).items()}}
    process = subprocess.run([str(executable), "-e", script, json.dumps(request)], cwd=repository,
                             env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    lines = [line for line in process.stdout.splitlines() if line.startswith("ELYSIAN_SERVER_PROOF=")]
    if not lines:
        raise ServerConversionError("Server resolver verification failed: " + (process.stderr or process.stdout).strip()[-2000:])
    report = json.loads(lines[-1].split("=", 1)[1])
    if process.returncode or not report.get("passed"):
        raise ServerConversionError("Staged server item/ship resolution failed: " + json.dumps(report))
    return report


def plan_server(source: Path, target: Path, type_ids: list[int], data_report: dict,
                destination: Path, server_root: Path | None = None) -> dict:
    result = {"replacements": [], "blockers": [], "warnings": [], "proofs": [], "targetRoot": None}
    try:
        if data_report.get("blockers"):
            raise ServerConversionError("Native client data conversion must pass before server data is staged.")
        build = _target_build(target)
        if int(data_report.get("targetBuild", 0)) != build:
            raise ServerConversionError("Converted client data belongs to a different target build.")
        source_info = client_info(ResourceIndex.load(source))
        if int(data_report.get("sourceBuild", 0)) != int(source_info["build"]):
            raise ServerConversionError("Converted client data belongs to a different source build.")
        root = discover_server_data_root(target, server_root)
        result["targetRoot"] = str(root)
        stage = Path(destination).resolve()
        if stage == root or stage.is_relative_to(root) or root.is_relative_to(stage):
            raise ServerConversionError("Stage server documents outside the active server authority.")
        clients = [ResourceIndex.load(path).client_root for path in (source, target)]
        if any(stage.is_relative_to(path) for path in clients):
            raise ServerConversionError("Stage server documents outside both client installations.")
        if stage.exists() and any(stage.iterdir()):
            raise ServerConversionError(f"Server staging destination must be empty: {stage}")
        type_lists = _rows(data_report, "typelist")
        if type_lists and not any(proof.get("table") == "typelist" and proof.get("success") for proof in data_report.get("proofs", [])):
            raise ServerConversionError("Native-verified client type list conversion is required before projecting server memberships.")
        original, baseline_hashes = {}, {}
        required_documents = SERVER_DOCUMENTS + (("clientTypeLists",) if type_lists else ())
        for name in required_documents:
            path = root / name / "data.json"
            if not path.resolve().is_relative_to(root):
                raise ServerConversionError(f"Server document escapes its authority: {path}")
            if name == "skillTypes" and not path.is_file():
                continue
            payload = path.read_bytes()
            document = json.loads(payload)
            if not isinstance(document, dict):
                raise ServerConversionError(f"Expected a server document object: {path}")
            baseline_hashes[name] = hashlib.sha256(payload).hexdigest()
            metadata = document.get("source", {})
            if metadata.get("profile") != "frontier" or int(metadata.get("buildNumber", 0)) != build:
                raise ServerConversionError(f"Server document {name} does not match Frontier build {build}.")
            original[name] = document
        documents = copy.deepcopy(original)
        if type_lists:
            result["proofs"].append(_merge_type_lists(documents["clientTypeLists"], type_lists))
        types = _rows(data_report, "types")
        imported = sorted({int(key) for key in data_report.get("importedRecords", {}).get("types", [])})
        type_id_map = {int(source): int(stored) for source, stored in data_report.get("typeIdMap", {}).items()}
        selected = set(map(int, type_ids))
        if set(map(int, data_report.get("selectedTypeIDs", type_ids))) != selected:
            raise ServerConversionError("Converted client data belongs to a different source type selection.")
        selected_stored = {type_id_map.get(key, key) for key in selected}
        if not imported or set(types) != set(imported) or not selected_stored <= set(imported):
            raise ServerConversionError("Native-verified converted records for every selected and dependent type are required.")
        messages = _messages(data_report)
        groups = _rows(data_report, "groups")
        for key, row in data_report.get("serverReferenceGroups", {}).items():
            if not isinstance(row, dict):
                raise ServerConversionError(f"The target reference group {key} is not a record.")
            groups.setdefault(int(key), copy.deepcopy(row))
        # Existing authority rows identify shared groups without reintroducing
        # unconverted source labels or loading another native client process.
        for row in original["itemTypes"]["types"]:
            group_id = row.get("groupID")
            if group_id is not None:
                groups.setdefault(int(group_id), {"categoryID": row.get("categoryID"), "name": row.get("groupName")})
        missing_groups = {int(row.get("groupID", 0)) for row in types.values()} - set(groups)
        if missing_groups:
            groups.update(_target_group_rows(target, missing_groups))
        dogma = _rows(data_report, "typedogma")
        attributes = _rows(data_report, "dogmaattributes")
        effects = _rows(data_report, "dogmaeffects")
        ship_ids, skill_ids, item_rows, ship_rows, skill_rows, movement_rows = [], [], [], [], [], []
        for key in imported:
            row = types[key]
            group = groups.get(int(row.get("groupID", 0)))
            if not group or not group.get("categoryID"):
                raise ServerConversionError(f"The converted group for type {key} is missing from the Frontier authority.")
            item = _build_type_record(key, row, group, messages)
            if not item.get("name"):
                raise ServerConversionError(f"The converted English name for type {key} is missing.")
            if item["categoryID"] == 6:
                recharge = next((entry.get("value") for entry in (dogma.get(key) or {}).get("dogmaAttributes", [])
                                 if entry.get("attributeID") == 55), None)
                definition = documents["typeDogma"]["attributeTypesByID"].get("55", attributes.get(55, {}))
                valid_rate = isinstance(recharge, (int, float)) and not isinstance(recharge, bool) and math.isfinite(recharge) and recharge >= 0
                overrides = data_report.get("serverTypeOverrides", {})
                override = overrides.get(str(key), overrides.get(key, {})).get("capacitorRechargeModel")
                if override is not None:
                    if override != "frontier-linear" or not valid_rate or definition.get("unitID") != 207:
                        raise ServerConversionError(f"The server capacitor model for type {key} does not match the converted Frontier recharge units.")
                    item["capacitorRechargeModel"] = override
                elif valid_rate and recharge > 0 and definition.get("unitID") == 207:
                    item["capacitorRechargeModel"] = "frontier-linear"
            item_rows.append(item)
            _insert_map(documents["typeDogma"], "typesByTypeID", key, _build_type_dogma_record(key, row, dogma.get(key), messages))
            if item["categoryID"] == 6:
                ship_ids.append(key)
                ship_rows.append(copy.deepcopy(item))
                movement_rows.append(_build_movement_record(key, row, dogma.get(key), group, messages))
                _insert_map(documents["shipDogmaAttributes"], "shipAttributesByTypeID", key, _build_ship_dogma_record(key, row, dogma.get(key), messages))
            elif item["categoryID"] == 16:
                skill_ids.append(key)
                skill_rows.append(_build_skill_record(key, row, group, messages))
        _insert_list(documents["itemTypes"], "types", item_rows)
        _insert_list(documents["shipTypes"], "ships", ship_rows)
        _insert_list(documents["movementAttributes"], "attributes", movement_rows)
        if skill_rows:
            if "skillTypes" not in documents:
                raise ServerConversionError("The Frontier authority is missing the skillTypes document required by this import.")
            _insert_list(documents["skillTypes"], "skills", skill_rows)
        for key, row in attributes.items():
            definition = _build_attribute_definition(key, _localized_definition(row, messages))
            _insert_map(documents["typeDogma"], "attributeTypesByID", key, definition)
            _insert_map(documents["shipDogmaAttributes"], "attributeTypesByID", key, copy.deepcopy(definition))
        for key, row in effects.items():
            _insert_map(documents["typeDogma"], "effectTypesByID", key, _build_effect_definition(key, _localized_definition(row, messages)))
        typed = documents["typeDogma"]
        for key in imported:
            row = typed["typesByTypeID"][str(key)]
            missing_attributes = set(row["attributes"]) - set(typed["attributeTypesByID"])
            missing_effects = set(map(str, row["effects"])) - set(typed["effectTypesByID"])
            if missing_attributes or missing_effects:
                raise ServerConversionError(f"Server dogma for type {key} has missing attributes {sorted(missing_attributes)} or effects {sorted(missing_effects)}.")
        typed["counts"] = {"types": len(typed["typesByTypeID"]), "attributeTypes": len(typed["attributeTypesByID"]),
                           "effectTypes": len(typed["effectTypesByID"]),
                           "totalAttributes": sum(len(row.get("attributes", {})) for row in typed["typesByTypeID"].values()),
                           "totalEffects": sum(len(row.get("effects", [])) for row in typed["typesByTypeID"].values())}
        ship_dogma = documents["shipDogmaAttributes"]
        ship_dogma["counts"] = {"shipTypes": len(ship_dogma["shipAttributesByTypeID"]), "attributeTypes": len(ship_dogma["attributeTypesByID"]),
                                "totalAttributes": sum(len(row.get("attributes", {})) for row in ship_dogma["shipAttributesByTypeID"].values())}
        metadata = {"sourceBuild": int(source_info["build"]), "targetBuild": build,
                    "typeIDs": imported}
        if type_id_map:
            metadata["typeIdMap"] = {str(key): value for key, value in sorted(type_id_map.items())}
        changed = []
        for name, document in documents.items():
            if name != "clientTypeLists":
                result["proofs"].append(_preservation(original[name], document, name))
            if document != original[name]:
                document.setdefault("elysianEveOnlineImports", []).append(metadata)
                changed.append(name)
            _write(stage / "data" / name / "data.json", document)
        resolver = (verify_server_resolution(stage / "data", imported, ship_ids, type_lists=type_lists) if type_lists
                    else verify_server_resolution(stage / "data", imported, ship_ids))
        result["proofs"].append(resolver)
        for name, expected in baseline_hashes.items():
            if sha256_file(root / name / "data.json") != expected:
                raise ServerConversionError(f"Server authority changed while staging {name}; prepare a new bundle.")
        result["replacements"] = [{"targetPath": str(root / name / "data.json"), "stagedPath": str(stage / "data" / name / "data.json"),
                                   "document": name, "beforeSha256": baseline_hashes[name]} for name in changed]
        result["retainedDocuments"] = [{"targetPath": str(root / name / "data.json"), "sha256": baseline_hashes[name], "document": name}
                                       for name in documents if name not in changed]
        result.update(typeIDs=imported, shipTypeIDs=ship_ids, skillTypeIDs=skill_ids,
                      needsRuntimeAdapter=any(row.get("capacitorRechargeModel") == "frontier-linear" for row in ship_rows))
        result["warnings"].append("Server reference resolution is verified; live ship spawning and module behavior still require an in-game check after installation.")
    except Exception as exc:
        result["blockers"].append(str(exc))
        result["replacements"] = []
    return result
