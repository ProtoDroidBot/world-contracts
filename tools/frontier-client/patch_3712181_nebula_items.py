#!/usr/bin/env python3
"""Install the additive Nebula pilot in an already patched, isolated Windows stage."""

import argparse
import csv
import hashlib
import importlib.util
import json
import marshal
from pathlib import Path
import sys
import zipfile

import frontier_windows_client as stage
from patch_frontier_features import rewrite_archive
from patch_3712181_legacy_chemistry import local_recipe_catalog


BUILD = 3712181
DONOR = 2703993
CANDIDATE_ROOT = stage.REPO_ROOT / "_local/nebula-content-conversion"
CATALOG = stage.REPO_ROOT / "_local/frontier-catalogs/3712181"
TARGET_CLIENT = stage.REPO_ROOT / "clientbuilds/EF-3712181/EVE Frontier/stillness"
ADAPTER = Path(__file__).with_name("nebula_items_3712181_adapter.py")
CHEMISTRY_ADAPTER = Path(__file__).with_name("nebula_chemistry_3712181_adapter.py")
RECIPE_MEMBER = "neotype/__init__.pyc"
OVERLAY_V1 = "evejs-nebula-3712181-recipe-overlay-v1"
OVERLAY_V2 = "evejs-nebula-3712181-recipe-overlay-v2"
MEMBERS = {
    "evetypes/data.pyc": ("types", "a7cf0416a6dc1c0447a25f3edd39fd06632f20475bf2dbd2fcc93ad0e93cee55"),
    "evetypes/localizationUtils.pyc": ("labels", "e590584dc92c6e24c2f959f2c23d31e218fa7ed5ae104ba67b862ce2f4042052"),
    "dogma/__init__.pyc": ("dogma", "d1470809608d9bf6c6c32596f9a0e5f60c2ea6039adacba28b115ae3aa60829f"),
    RECIPE_MEMBER: ("recipes", "826f478f5fa265619247676014eb063bb13ea7f5eab0ce82689af8fdb558bd1e"),
}
LABEL_FIELDS = {
    "Types": ("name", "typeNameID", "GetLocalizedTypeName", 0),
    "Groups": ("name", "groupNameID", "GetLocalizedGroupName", 2),
    "Categories": ("name", "categoryNameID", "GetLocalizedCategoryName", 3),
}
RECEIPT = "nebulaContent3712181"


def unique_rows(rows, field):
    entries = {}
    for row in rows:
        key = row[field]
        if type(key) is not int or key < 0 or key in entries:
            raise ValueError(f"Invalid or duplicate {field} {key!r}")
        entries[key] = row
    return entries


def read_target_tables():
    manifest = stage.read_json(CATALOG / "manifest.json")
    if manifest["build"] != BUILD:
        raise ValueError("Expected the build 3712181 reference catalog")
    files = {
        "Types": "types.jsonl", "Groups": "groups.jsonl", "Categories": "categories.jsonl",
        "icons": "sidecars/native/iconids.jsonl", "dogma": "typeDogma.jsonl",
        "attributes": "dogmaAttributes.jsonl",
    }
    tables = {}
    for name, relative in files.items():
        data = (CATALOG / relative).read_bytes()
        if stage.sha256_bytes(data) != manifest["outputs"][relative]["sha256"]:
            raise ValueError(f"Target table receipt differs for {relative}")
        tables[name] = unique_rows(map(json.loads, data.splitlines()), "_key")
    return tables


def casefold_resource_index(stage_root):
    result = {}
    for index in ("resfileindex.txt", "resfileindex_Windows.txt", "resfileindex_prefetch.txt"):
        path = stage_root / index
        stage.assert_no_reparse_ancestors(stage_root, path)
        if stage.sha256_file(path) != stage.sha256_file(TARGET_CLIENT / index):
            raise ValueError(f"Stage resource index differs from the original {index}")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for logical, cache, md5, size, _ in csv.reader(stream):
                key = logical.casefold()
                row = (cache.casefold(), md5.casefold(), int(size))
                if result.setdefault(key, row) != row:
                    raise ValueError(f"Ambiguous existing resource path {logical}")
    return result


def verified_icon(binding, target, stage_root, resource_index):
    icon_id = binding["iconID"]
    donor = binding["sourceDefinition"]
    existing = target["icons"].get(icon_id)
    if (binding["kind"] != "icon" or binding["disposition"] != "reuse" or donor != existing
            or existing != binding["targetDefinition"]):
        raise ValueError(f"Only verified in-place icon reuse is enabled for {icon_id}")
    path = existing["iconFile"]
    if not path.casefold().startswith("res:/"):
        raise ValueError(f"Unindexed target icon {path}")
    source_proof, target_proof = binding["sourceResource"], binding["targetResource"]
    cache, md5, size = resource_index[path.casefold()]
    if (source_proof != target_proof or target_proof["path"].casefold() != path.casefold()
            or target_proof["md5"].casefold() != md5 or target_proof["bytes"] != size):
        raise ValueError(f"Donor and target icon proofs differ for {icon_id}")
    file = stage.safe_relative_path(stage_root / "ResFiles", cache)
    stage.assert_no_reparse_ancestors(stage_root, file)
    if stage.sha256_file(file) != target_proof["sha256"] or file.stat().st_size != size:
        raise ValueError(f"Target icon cache bytes differ for {path}")
    return {"iconID": icon_id, "resource": path, "sha256": target_proof["sha256"]}


def verified_target_icon(icon_id, target, stage_root, resource_index):
    path = target["icons"][icon_id]["iconFile"]
    cache, md5, size = resource_index[path.casefold()]
    file = stage.safe_relative_path(stage_root / "ResFiles", cache)
    stage.assert_no_reparse_ancestors(stage_root, file)
    with file.open("rb") as stream:
        digest = hashlib.file_digest(stream, "md5").hexdigest()
    if digest != md5 or file.stat().st_size != size:
        raise ValueError(f"Target icon cache bytes differ for {path}")
    return {"iconID": icon_id, "resource": path, "sha256": stage.sha256_file(file)}


def localized_row(row, key, loader, labels, native_fields):
    field, id_field, lookup, offset = LABEL_FIELDS[loader]
    if row["_key"] != key:
        raise ValueError(f"Invalid {loader} key {key}")
    name_id = -(key * 4 + offset)
    label = row[field]["en"]
    if not isinstance(label, str) or not label or name_id >= 0:
        raise ValueError(f"Invalid label for {loader} key {key}")
    labels.setdefault(lookup, {})[name_id] = label
    # Missing optional fields of a native row return None from the FSD accessor.
    native = {k: row.get(k) for k in sorted(native_fields | row.keys()) if k not in ("_key", field, "description")}
    native[id_field] = name_id
    if "description" in row:
        description_id = -(key * 4 + 1)
        native["descriptionID"] = description_id
        labels.setdefault("GetLocalizedTypeDescription", {})[description_id] = row["description"]["en"]
    return native


def no_target_label_overlap(tables, labels):
    for loader, (_, id_field, lookup, _) in LABEL_FIELDS.items():
        if any(row.get(id_field) in labels.get(lookup, {}) for row in tables[loader].values()):
            raise ValueError(f"Existing localization message definition in {loader}")
    descriptions = labels.get("GetLocalizedTypeDescription", {})
    if any(row.get("descriptionID") in descriptions for row in tables["Types"].values()):
        raise ValueError("Existing localization message definition for a description")


def item_projection(evidence, selected, target, stage_root):
    if (evidence["format"] != "evejs-nebula-pilot-item-evidence-v1"
            or (evidence["sourceBuild"], evidence["targetBuild"]) != (DONOR, BUILD)):
        raise ValueError("Expected certified Nebula 2703993 item evidence for build 3712181")
    rows = unique_rows(evidence["items"], "typeID")
    if not selected or len(selected) != len(set(selected)):
        raise ValueError("Select one or more unique certified item type IDs")
    types, labels, dogma, icons = {name: {} for name in LABEL_FIELDS}, {}, {}, {}
    native_fields = {name: set().union(*(row.keys() for row in target[name].values())) for name in LABEL_FIELDS}
    resource_index = casefold_resource_index(stage_root)
    for type_id in selected:
        entry = rows[type_id]
        item, group, category = (entry["sourceType"], entry["sourceGroup"], entry["sourceCategory"])
        group_id, category_id = item["groupID"], group["categoryID"]
        if (type_id not in evidence["certifiedTypeIDs"] or entry["disposition"] != "add" or entry["blockers"]
                or entry["targetType"] is not None or entry["targetRuntimeType"] is not None or type_id in target["Types"]
                or entry["sourceSpaceComponents"] is not None or entry["sourceTypeMaterials"] is not None
                or item["typeID"] != type_id or item["published"] is not False
                or item.get("graphicID") or category_id != 9 or group_id != 356):
            raise ValueError(f"Type {type_id} is ineligible for the inventory-only blueprint pilot")
        allowed_icons = {row["iconID"] for row in (item, group, category) if "iconID" in row}
        supplied = unique_rows(entry["assetBindings"], "iconID")
        if allowed_icons != supplied.keys():
            raise ValueError(f"Incomplete icon proofs for type {type_id}")
        icons.update({key: verified_icon(row, target, stage_root, resource_index) for key, row in supplied.items()})

        for loader, key, row in (("Types", type_id, item), ("Groups", group_id, group),
                                 ("Categories", category_id, category)):
            if key in target[loader]:
                if row != target[loader][key]:
                    raise ValueError(f"Conflicting pre-existing {loader} definition {key}")
                continue
            addition = localized_row(row, key, loader, labels, native_fields[loader])
            if types[loader].setdefault(key, addition) != addition:
                raise ValueError(f"Conflicting selected {loader} definitions for {key}")

        source_dogma = entry["sourceDogma"]
        if source_dogma:
            attributes = source_dogma.get("dogmaAttributes", [])
            if (source_dogma["_key"] != type_id or type_id in target["dogma"] or source_dogma.get("dogmaEffects")
                    or any(row["attributeID"] not in {9, 1955} or row["attributeID"] not in target["attributes"]
                           or row["value"] != 1 for row in attributes)):
                raise ValueError(f"Unsupported Dogma dependency for type {type_id}")
            dogma[type_id] = attributes
    no_target_label_overlap(target, labels)
    return {"types": types, "labels": labels, "dogma": dogma}, list(icons.values())


def recipe_projection(payload, types, target, evidence, stage_root, reused_icons):
    if (payload["sourceBuild"], payload["targetBuild"]) != (DONOR, BUILD) or payload["format"] != OVERLAY_V1:
        raise ValueError("Candidate manufacturing payload belongs to a different build")
    existing_ids = {row["recipe_id"] for row in stage.read_json(
        stage.REPO_ROOT / "server/src/services/frontier/data/chemistry3712181.json")["recipes"]}
    existing_ids.update(key for recipes in local_recipe_catalog().values() for key in recipes)
    recipes = unique_rows(payload["recipes"], "recipeID")
    evidence_by_type = unique_rows(evidence["items"], "typeID")
    resource_index = casefold_resource_index(stage_root)
    result = {}
    for key, row in recipes.items():
        facility = row["facilityTypeID"]
        if (key in existing_ids or key != row["sourceBlueprintTypeID"] or key not in types
                or facility not in target["Types"] or row["maxMultiplier"] != 1
                or type(row["duration"]) is not int or row["duration"] <= 0):
            raise ValueError(f"Ineligible candidate recipe {key}")
        for slots in (row["inputs"], row["outputs"]):
            if not slots:
                raise ValueError(f"Unsupported item slot in candidate recipe {key}")
            for slot in slots:
                type_id = slot["typeID"]
                proof = evidence_by_type[type_id]
                if (proof["disposition"] != "reuse" or proof["blockers"] or type_id not in evidence["certifiedTypeIDs"]
                        or target["Types"].get(type_id) != proof["targetType"]
                        or proof["targetType"] != proof["sourceType"]
                        or type(slot["quantity"]) is not int or slot["quantity"] <= 0):
                    raise ValueError(f"Unverified input or output type {type_id} for recipe {key}")
                for asset in proof["assetBindings"]:
                    icon = verified_icon(asset, target, stage_root, resource_index)
                    if icon not in reused_icons:
                        reused_icons.append(icon)
        output = target["Types"][row["outputs"][0]["typeID"]]
        if output.get("typeNameID") != row["nameID"]:
            raise ValueError(f"Target localization proof differs for recipe {key}")
        result.setdefault(facility, {})[key] = {
            "recipeType": "manufacturing", "duration": row["duration"], "nameID": row["nameID"],
            "maxMultiplier": 1, "inputs": row["inputs"], "outputs": row["outputs"], "transforms": [],
        }
    return result


def stage1_recipe_projection(payload, types, target, evidence, stage_root, reused_icons):
    chemistry_root = stage.REPO_ROOT / "server/src/services/frontier"
    approved = stage.read_json(chemistry_root / "data/nebulaStage1Recipes3712181.json")["recipes"]
    if (payload["sourceBuild"], payload["targetBuild"]) != (DONOR, BUILD) or (
            json.dumps(payload["recipes"], sort_keys=True) != json.dumps(approved, sort_keys=True)):
        raise ValueError("Expected the reviewed Stage 1 Chemistry recipes")

    clay = approved[0]
    pilot = recipe_projection({**payload, "format": OVERLAY_V1, "recipes": [clay]},
                              types, target, evidence, stage_root, reused_icons)
    result = {facility: dict(recipes) for facility, recipes in pilot.items()}

    retail = stage.read_json(chemistry_root / "data/chemistry3712181.json")
    historical = stage.read_json(chemistry_root / "industryStaticData.json")
    local = local_recipe_catalog()
    reserved = {r["recipe_id"] for r in retail["recipes"]} | set(map(int, historical["blueprints"]))
    reserved.update(key for entries in local.values() for key in entries)
    occupied_outputs = {slot["typeID"] for row in retail["recipes"] for slot in row["outputs"]}
    occupied_outputs.update(slot["typeID"] for entries in local.values() for row in entries.values()
                            for slot in row["outputs"])
    resource_index = casefold_resource_index(stage_root)
    verified = {icon["iconID"] for icon in reused_icons}
    for row in approved[1:]:
        recipe_id, facility = row["recipeID"], row["facilityTypeID"]
        output_id = row["outputs"][0]["typeID"]
        output = target["Types"][output_id]
        if (recipe_id in reserved or recipe_id in target["Types"] or recipe_id == row["sourceBlueprintTypeID"]
                or output_id in occupied_outputs or output["typeNameID"] != row["nameID"]
                or output["name"]["en"] != row["name"] or facility not in target["Types"]
                or str(facility) not in retail["facilities"]):
            raise ValueError(f"Stage 1 recipe {recipe_id} conflicts with the target catalog")
        for slot in (*row["inputs"], *row["outputs"]):
            item = target["Types"][slot["typeID"]]
            icon_id = item.get("iconID")
            if icon_id is not None and icon_id not in verified:
                reused_icons.append(verified_target_icon(icon_id, target, stage_root, resource_index))
                verified.add(icon_id)
        reserved.add(recipe_id)
        occupied_outputs.add(output_id)
        result.setdefault(facility, {})[recipe_id] = {
            "recipeType": "manufacturing", "duration": row["duration"], "nameID": row["nameID"],
            "maxMultiplier": row["maxMultiplier"], "inputs": row["inputs"], "outputs": row["outputs"],
            "inputTraits": row.get("inputTraits", []), "transforms": row.get("transforms", []),
        }
    return result, pilot


def patched_member(source, role, rows, adapter_path=ADAPTER):
    if source[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Unexpected 3712181 client bytecode header")
    filename = marshal.loads(source[16:]).co_filename
    wrapper = compile(
        "import marshal as _evejs_nebula_marshal\n"
        "exec(_evejs_nebula_marshal.loads(b'NEBULA_ORIGINAL'[16:]))\n"
        "exec(_evejs_nebula_marshal.loads(b'NEBULA_ADAPTER'))\n"
        f"_evejs_install_nebula_{role}(globals(), _evejs_nebula_marshal.loads(b'NEBULA_ROWS'))\n"
        "del _evejs_nebula_marshal\n", filename, "exec", dont_inherit=True,
    )
    adapter = compile(adapter_path.read_text(encoding="utf-8"), "evejs/" + adapter_path.name, "exec",
                      dont_inherit=True)
    # Marshal 2 avoids reference-count-dependent bytes in the v2 receipt.
    marshal_version = 2 if adapter_path == CHEMISTRY_ADAPTER else marshal.version
    replacements = {b"NEBULA_ORIGINAL": source, b"NEBULA_ADAPTER": marshal.dumps(adapter, marshal_version),
                    b"NEBULA_ROWS": marshal.dumps(rows, marshal_version)}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return source[:16] + marshal.dumps(wrapper.replace(co_consts=constants), marshal_version)


def matches_v1_recipe_member(actual, expected):
    if actual[:16] != expected[:16]:
        return False
    # v1 marshal streams can encode equal objects with different sharing.
    # Verify the rest of the wrapper, including both executable payloads,
    # without executing any code from the candidate archive.
    try:
        actual_wrapper = marshal.loads(actual[16:])
        expected_wrapper = marshal.loads(expected[16:])
        actual_rows = marshal.loads(actual_wrapper.co_consts[-1])
        expected_rows = marshal.loads(expected_wrapper.co_consts[-1])
        constants = (*actual_wrapper.co_consts[:-1], expected_wrapper.co_consts[-1])
        return (actual_wrapper.co_filename == expected_wrapper.co_filename
                and actual_wrapper.replace(co_consts=constants) == expected_wrapper
                and actual_rows == expected_rows)
    except (AttributeError, EOFError, TypeError, ValueError):
        return False


def archive_members(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if any(names.count(name) != 1 for name in MEMBERS):
            raise ValueError("Expected one copy of each audited 3712181 archive member")
        return {name: archive.read(name) for name in MEMBERS}


def apply(stage_root, catalog_path, selected, recipes_path=None, *, check=False):
    stage.assert_no_reparse_ancestors(CANDIDATE_ROOT, stage_root)
    stage_root = stage_root.resolve()
    marker_path, marker = stage.load_stage(stage_root)
    if (marker["build"] != BUILD or Path(marker["sourceRoot"]).resolve() != TARGET_CLIENT.resolve()
            or marker["resFiles"]["mode"] != "copy" or marker.get("sourceSync")
            or marker.get("patchState") != "complete"):
        raise ValueError("Expected an isolated, fully patched Stillness 3712181 stage with a copied cache")
    marker_hash = stage.sha256_file(marker_path)
    report = stage.check_stage(stage_root)
    paths = stage.stage_paths(stage_root, marker)
    target = read_target_tables()
    evidence_data = catalog_path.read_bytes()
    evidence = json.loads(evidence_data)
    rows, icons = item_projection(evidence, selected, target, stage_root)
    recipes = recipes_path.read_bytes() if recipes_path else None
    payload = json.loads(recipes) if recipes else None
    stage1 = payload is not None and payload.get("format") == OVERLAY_V2
    pilot_recipes = None
    if stage1:
        rows["recipes"], pilot_recipes = stage1_recipe_projection(
            payload, rows["types"]["Types"], target, evidence, stage_root, icons)
    else:
        rows["recipes"] = recipe_projection(
            payload, rows["types"]["Types"], target, evidence, stage_root, icons) if payload is not None else {}

    stock = archive_members(Path(marker["sourceRoot"]) / "code.ccp")
    actual = archive_members(paths["code"])
    expected = {}
    for name, (role, sha256) in MEMBERS.items():
        if stage.sha256_bytes(stock[name]) != sha256:
            raise ValueError(f"Retail input differs for {name}")
        adapter = CHEMISTRY_ADAPTER if stage1 and name == RECIPE_MEMBER else ADAPTER
        expected[name] = patched_member(stock[name], role, rows[role], adapter) if rows[role] else stock[name]
    receipt = {
        "build": BUILD, "sourceBuild": DONOR, "sourceTypeIDs": sorted(selected), "reusedIcons": icons,
        "itemEvidenceSha256": stage.sha256_bytes(evidence_data),
        "recipeOverlaySha256": stage.sha256_bytes(recipes) if recipes else None,
        "members": {name: stage.sha256_bytes(data) for name, data in expected.items()},
    }
    if stage1:
        receipt["recipeOverlayVersion"] = 2
    current = marker.get(RECEIPT)
    touched = [paths["code"], paths["manifest"], marker_path]
    if current is not None:
        stage.verify_backup(stage_root, current, touched)
        if actual == expected and all(current.get(key) == value for key, value in receipt.items()):
            return current
        if check or pilot_recipes is None or current.get("recipeOverlayVersion", 1) != 1:
            raise ValueError("Existing Nebula candidate stage differs from the selected content")
        pilot = patched_member(stock[RECIPE_MEMBER], "recipes", pilot_recipes)
        prior_code = Path(current["clientPatchBackup"]) / paths["code"].relative_to(stage_root)
        if (current.get("members") != {key: stage.sha256_bytes(value) for key, value in actual.items()}
                or archive_members(prior_code) != stock
                or any(actual[name] != expected[name] for name in MEMBERS if name != RECIPE_MEMBER)
                or not matches_v1_recipe_member(actual[RECIPE_MEMBER], pilot)
                or any(current.get(key) != receipt[key] for key in ("build", "sourceBuild", "sourceTypeIDs", "itemEvidenceSha256"))):
            raise ValueError("Existing Nebula candidate stage differs from the selected content")
    elif check or actual != stock:
        raise ValueError("No matching Nebula candidate stage receipt")

    stage.assert_stage_stopped(stage_root, "Nebula content")
    _, profile = stage.resolve_profile(BUILD, marker["nativeBlue"], None)
    verified_hashes = dict(zip(touched, (report["codeCcpSha256"], report["manifestSha256"], marker_hash)))
    if any(stage.sha256_file(path) != digest for path, digest in verified_hashes.items()):
        raise ValueError("Stage changed during Nebula recipe verification")
    backup, hashes = stage.backup_transaction_files(stage_root, touched)
    if any(hashes[path.relative_to(stage_root).as_posix()] != digest or stage.sha256_file(path) != digest
           for path, digest in verified_hashes.items()):
        raise ValueError("Stage changed during Nebula recipe backup")
    stage.assert_stage_stopped(stage_root, "Nebula content")
    receipt.update(clientPatchBackup=str(backup), prePatchHashes=hashes)
    try:
        rewrite_archive(paths["code"], {name: value for name, value in expected.items() if actual[name] != value})
        stage.refresh_manifest_atomic(paths["manifest"], stage_root, profile)
        for path in touched[:-1]:
            marker["currentHashes"][path.relative_to(stage_root).as_posix()] = stage.sha256_file(path)
        marker[RECEIPT] = receipt
        stage.write_json_atomic(marker_path, marker)
        stage.check_stage(stage_root)
        if archive_members(paths["code"]) != expected:
            raise ValueError("Staged Nebula archive member validation failed")
    except Exception:
        stage.restore_transaction_files(stage_root, backup, touched, hashes)
        raise
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged-root", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--type-id", action="append", type=int, required=True)
    parser.add_argument("--recipes", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        parser.error("Python 3.12 is required for client bytecode")
    print(json.dumps(apply(args.staged_root.absolute(), args.catalog, args.type_id, args.recipes, check=args.check),
                     indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile, stage.FrontierWindowsError) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
