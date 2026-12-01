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
TARGET_BUILD = 3767371
DONOR = 2703993
CANDIDATE_ROOT = stage.REPO_ROOT / "_local/nebula-content-conversion"
CATALOG = stage.REPO_ROOT / "_local/frontier-catalogs/3712181"
TARGET_CLIENT = stage.REPO_ROOT / "clientbuilds/EF-3712181/EVE Frontier/stillness"
TARGET_3767371_CLIENT = stage.REPO_ROOT / "clientbuilds/EF-3767371-Staging"
TARGET_3767371_ARCHIVE = "7c43d81db6d05c3f3984fda56c896195687716734cd875b9691bba09ea18afc4"
ADAPTER = Path(__file__).with_name("nebula_items_3712181_adapter.py")
CHEMISTRY_ADAPTER = Path(__file__).with_name("nebula_chemistry_3712181_adapter.py")
MINERAL_PUBLICATION_ADAPTER = Path(__file__).with_name("nebula_mineral_publication_3712181_adapter.py")
TYPE_MEMBER = "evetypes/data.pyc"
RECIPE_MEMBER = "neotype/__init__.pyc"
MINERAL_ICONS = {78424: 25765, 78425: 25766}
OVERLAY_V1 = "evejs-nebula-3712181-recipe-overlay-v1"
OVERLAY_V2 = "evejs-nebula-3712181-recipe-overlay-v2"
OVERLAY_V3 = "evejs-nebula-3712181-recipe-overlay-v3"
TARGET_OVERLAY_V3 = "evejs-nebula-3767371-recipe-overlay-v3"
STAGE1_OVERLAY_VERSIONS = {OVERLAY_V2: 2, OVERLAY_V3: 3, TARGET_OVERLAY_V3: 3}
CATALYTIC_DUST_RECIPE_ID = 10083899
HEAVY_PRINTER_TYPE_ID = 87120
STAGE1_V2_REVIEW_SHA256 = "0c7271ac9da72fc21d3daa2a1d280126def5d0f2804d0d473f4f689ee02d221f"
MEMBERS = {
    TYPE_MEMBER: ("types", "a7cf0416a6dc1c0447a25f3edd39fd06632f20475bf2dbd2fcc93ad0e93cee55"),
    "evetypes/localizationUtils.pyc": ("labels", "e590584dc92c6e24c2f959f2c23d31e218fa7ed5ae104ba67b862ce2f4042052"),
    "dogma/__init__.pyc": ("dogma", "d1470809608d9bf6c6c32596f9a0e5f60c2ea6039adacba28b115ae3aa60829f"),
    RECIPE_MEMBER: ("recipes", "826f478f5fa265619247676014eb063bb13ea7f5eab0ce82689af8fdb558bd1e"),
}
TARGET_MEMBER_SHA256 = {
    TYPE_MEMBER: "8f37f75f73548b8135e6cf89040b7f50835fc0b067e124e47ce0e3e56ea9bba9",
    "evetypes/localizationUtils.pyc": "1e9c58fc604c31a74cd219b70806cdbef32248b6e26080ab1f446dc5f4c9e4da",
    "dogma/__init__.pyc": "589a315eedb75af8d6168937a929fb428f1ea95425c9823c0fefc1950dbd546b",
    RECIPE_MEMBER: "b615c610280b59a76f542d3f1a670b5c0f94437ef3f00949dbe046b0ae97ce4c",
}
LABEL_FIELDS = {
    "Types": ("name", "typeNameID", "GetLocalizedTypeName", 0),
    "Groups": ("name", "groupNameID", "GetLocalizedGroupName", 2),
    "Categories": ("name", "categoryNameID", "GetLocalizedCategoryName", 3),
}
RECEIPT = "nebulaContent3712181"
TARGET_RECEIPT = "nebulaContent3767371"


def unique_rows(rows, field):
    entries = {}
    for row in rows:
        key = row[field]
        if type(key) is not int or key < 0 or key in entries:
            raise ValueError(f"Invalid or duplicate {field} {key!r}")
        entries[key] = row
    return entries


def read_target_tables(*, build=BUILD):
    catalog = CATALOG.with_name(str(build))
    manifest = stage.read_json(catalog / "manifest.json")
    if manifest["build"] != build or (
        build == TARGET_BUILD and manifest["archiveSHA256"] != TARGET_3767371_ARCHIVE
    ):
        raise ValueError(f"Expected the build {build} reference catalog")
    files = {
        "Types": "types.jsonl", "Groups": "groups.jsonl", "Categories": "categories.jsonl",
        "icons": "sidecars/native/iconids.jsonl", "dogma": "typeDogma.jsonl",
        "attributes": "dogmaAttributes.jsonl",
    }
    tables = {}
    for name, relative in files.items():
        data = (catalog / relative).read_bytes()
        if stage.sha256_bytes(data) != manifest["outputs"][relative]["sha256"]:
            raise ValueError(f"Target table receipt differs for {relative}")
        tables[name] = unique_rows(map(json.loads, data.splitlines()), "_key")
    return tables


def casefold_resource_index(stage_root, *, build=BUILD):
    result = {}
    source = TARGET_3767371_CLIENT if build == TARGET_BUILD else TARGET_CLIENT
    for index in ("resfileindex.txt", "resfileindex_Windows.txt", "resfileindex_prefetch.txt"):
        path = stage_root / index
        stage.assert_no_reparse_ancestors(stage_root, path)
        if stage.sha256_file(path) != stage.sha256_file(source / index):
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


def item_projection(evidence, selected, target, stage_root, *, build=BUILD):
    if (evidence["format"] != "evejs-nebula-pilot-item-evidence-v1"
            or (evidence["sourceBuild"], evidence["targetBuild"]) != (DONOR, build)):
        raise ValueError(f"Expected certified Nebula 2703993 item evidence for build {build}")
    rows = unique_rows(evidence["items"], "typeID")
    if not selected or len(selected) != len(set(selected)):
        raise ValueError("Select one or more unique certified item type IDs")
    types, labels, dogma, icons = {name: {} for name in LABEL_FIELDS}, {}, {}, {}
    native_fields = {name: set().union(*(row.keys() for row in target[name].values())) for name in LABEL_FIELDS}
    resource_index = casefold_resource_index(stage_root, build=build)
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


def recipe_projection(payload, types, target, evidence, stage_root, reused_icons, *, build=BUILD):
    if (payload["sourceBuild"], payload["targetBuild"]) != (DONOR, build) or payload["format"] != OVERLAY_V1:
        raise ValueError("Candidate manufacturing payload belongs to a different build")
    existing_ids = {row["recipe_id"] for row in stage.read_json(
        stage.REPO_ROOT / f"server/src/services/frontier/data/chemistry{build}.json")["recipes"]}
    existing_ids.update(key for recipes in local_recipe_catalog(build).values() for key in recipes)
    recipes = unique_rows(payload["recipes"], "recipeID")
    evidence_by_type = unique_rows(evidence["items"], "typeID")
    resource_index = casefold_resource_index(stage_root, build=build)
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
        if build == TARGET_BUILD:
            result[facility][key]["name"] = row["name"]
    return result


def stage1_recipe_projection(payload, types, target, evidence, stage_root, reused_icons, *, build=BUILD):
    chemistry_root = stage.REPO_ROOT / "server/src/services/frontier"
    approved = stage.read_json(chemistry_root / "data/nebulaStage1Recipes3712181.json")["recipes"]
    overlay_v3 = TARGET_OVERLAY_V3 if build == TARGET_BUILD else OVERLAY_V3
    if build == BUILD and payload["format"] == OVERLAY_V2:
        approved = heavy_printer_profile(approved)
    elif payload["format"] != overlay_v3:
        raise ValueError("Unsupported Stage 1 Chemistry overlay version")
    if (payload["sourceBuild"], payload["targetBuild"]) != (DONOR, build) or (
            json.dumps(payload["recipes"], sort_keys=True) != json.dumps(approved, sort_keys=True)):
        raise ValueError("Expected the reviewed Stage 1 Chemistry recipes")

    clay = approved[0]
    pilot = recipe_projection({**payload, "format": OVERLAY_V1, "recipes": [clay]},
                              types, target, evidence, stage_root, reused_icons, build=build)
    result = {facility: dict(recipes) for facility, recipes in pilot.items()}

    retail = stage.read_json(chemistry_root / f"data/chemistry{build}.json")
    historical = stage.read_json(chemistry_root / "industryStaticData.json")
    local = local_recipe_catalog(build)
    reserved = {r["recipe_id"] for r in retail["recipes"]} | set(map(int, historical["blueprints"]))
    reserved.update(key for entries in local.values() for key in entries)
    occupied_outputs = {slot["typeID"] for row in retail["recipes"] for slot in row["outputs"]}
    occupied_outputs.update(slot["typeID"] for entries in local.values() for row in entries.values()
                            for slot in row["outputs"])
    resource_index = casefold_resource_index(stage_root, build=build)
    verified = {icon["iconID"] for icon in reused_icons}
    for row in approved[1:]:
        recipe_id = row["recipeID"]
        facilities = row["facilityTypeIDs"] if "facilityTypeIDs" in row else [row["facilityTypeID"]]
        output_id = row["outputs"][0]["typeID"]
        output = target["Types"][output_id]
        if (recipe_id in reserved or recipe_id in target["Types"] or recipe_id == row["sourceBlueprintTypeID"]
                or output_id in occupied_outputs or output["typeNameID"] != row["nameID"]
                or output["name"]["en"] != row["name"] or not facilities
                or len(facilities) != len(set(facilities))
                or any(facility not in target["Types"] or str(facility) not in retail["facilities"]
                       for facility in facilities)):
            raise ValueError(f"Stage 1 recipe {recipe_id} conflicts with the target catalog")
        for slot in (*row["inputs"], *row["outputs"]):
            item = target["Types"][slot["typeID"]]
            icon_id = item.get("iconID")
            if icon_id is not None and icon_id not in verified:
                reused_icons.append(verified_target_icon(icon_id, target, stage_root, resource_index))
                verified.add(icon_id)
        reserved.add(recipe_id)
        occupied_outputs.add(output_id)
        entry = {
            "recipeType": "manufacturing", "duration": row["duration"], "nameID": row["nameID"],
            "maxMultiplier": row["maxMultiplier"], "inputs": row["inputs"], "outputs": row["outputs"],
            "inputTraits": row.get("inputTraits", []), "transforms": row.get("transforms", []),
        }
        if build == TARGET_BUILD:
            entry["name"] = row["name"]
        for facility in facilities:
            result.setdefault(facility, {})[recipe_id] = entry
    return result, pilot


def heavy_printer_profile(approved):
    recipes = []
    for row in approved:
        if row["recipeID"] == CATALYTIC_DUST_RECIPE_ID:
            row = {key: value for key, value in row.items() if key != "facilityTypeIDs"}
            row["facilityTypeID"] = HEAVY_PRINTER_TYPE_ID
        recipes.append(row)
    serialized = json.dumps(recipes, sort_keys=True, separators=(",", ":")).encode()
    if stage.sha256_bytes(serialized) != STAGE1_V2_REVIEW_SHA256:
        raise ValueError("The Heavy Printer predecessor differs from the reviewed Stage 1 profile")
    return recipes


def heavy_printer_catalog(catalog):
    previous = {}
    dust = None
    for facility, recipes in catalog.items():
        if CATALYTIC_DUST_RECIPE_ID in recipes:
            dust = recipes[CATALYTIC_DUST_RECIPE_ID]
        remaining = {key: row for key, row in recipes.items() if key != CATALYTIC_DUST_RECIPE_ID}
        if remaining:
            previous[facility] = remaining
    if dust is None:
        raise ValueError("The Stage 1 catalog has no Catalytic Dust recipe")
    previous.setdefault(HEAVY_PRINTER_TYPE_ID, {})[CATALYTIC_DUST_RECIPE_ID] = dust
    return previous


def mineral_publication(payload, recipes_path, stage_root, target, reused_icons):
    store = stage_root.parent.parent / "store"
    if recipes_path.resolve() != store / "nebula-recipe-overlay.json":
        return None
    manifest_path = store / "manifest.json"
    stage.assert_no_reparse_ancestors(CANDIDATE_ROOT, manifest_path)
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    content = manifest.get("nebulaContent", {})
    if "publishedMineralTypeIDs" not in content:
        return None
    mineral_ids = list(MINERAL_ICONS)
    mining = content["voxelMining"]
    prior_overlay = content["previousRecipeOverlaySHA256"]
    if (manifest.get("build") != BUILD or manifest.get("profile") != "frontier"
            or Path(manifest["outputDataDir"]).resolve() != store / "data"
            or content.get("candidate") is not True or content.get("sourceBuild") != DONOR
            or content.get("targetBuild") != BUILD or content.get("recipeOverlayVersion") != 3
            or content["publishedMineralTypeIDs"] != mineral_ids or mining["oreTypeIDs"] != mineral_ids
            or mining["version"] != 1 or not isinstance(prior_overlay, str) or len(prior_overlay) != 64
            or any(char not in "0123456789abcdef" for char in prior_overlay)
            or stage.sha256_bytes(manifest_bytes) != payload["storeManifestSHA256"]):
        raise ValueError("The candidate mineral publication receipt differs from the reviewed profile")

    item_path = store / "data/itemTypes/data.json"
    belt_path = store / "data/asteroidBelts/data.json"
    for path in (item_path, belt_path):
        stage.assert_no_reparse_ancestors(CANDIDATE_ROOT, path)
    candidate_bytes = item_path.read_bytes()
    if (stage.sha256_bytes(candidate_bytes) != payload["itemTypesSHA256"]
            or stage.sha256_file(belt_path) != mining["asteroidBeltsSHA256"]):
        raise ValueError("The candidate mineral publication data differs from its receipt")
    baseline = stage.REPO_ROOT / "_local/frontier-gameStore/3712181"
    baseline_manifest = (baseline / "manifest.json").read_bytes()
    baseline_items = (baseline / "data/itemTypes/data.json").read_bytes()
    if (stage.sha256_bytes(baseline_manifest) != content["baselineManifest"]["sha256"]
            or stage.sha256_bytes(baseline_items) != json.loads(baseline_manifest)["dataFiles"]["itemTypes/data.json"]["sha256"]):
        raise ValueError("The mineral publication baseline differs from its receipt")
    expected = unique_rows(json.loads(baseline_items)["types"], "typeID")
    candidate = unique_rows(json.loads(candidate_bytes)["types"], "typeID")
    for mineral_id, icon_id in MINERAL_ICONS.items():
        native = target["Types"][mineral_id]
        if native.get("published") is not False or native.get("iconID") != icon_id or native.get("groupID") != 18:
            raise ValueError(f"Unexpected native mineral definition {mineral_id}")
        expected[mineral_id] = {**expected[mineral_id], "published": True}
    if (candidate.keys() - expected.keys() != set(content["itemTypesAdded"])
            or any(candidate.get(key) != row for key, row in expected.items())):
        raise ValueError("Mineral publication changes additional target item definitions")
    resource_index = casefold_resource_index(stage_root)
    reused_icons.extend(verified_target_icon(icon, target, stage_root, resource_index) for icon in MINERAL_ICONS.values())
    return prior_overlay


def patched_member(source, role, rows, adapter_path=ADAPTER):
    if source[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Unexpected Stillness client bytecode header")
    filename = marshal.loads(source[16:]).co_filename
    wrapper = compile(
        "import marshal as _evejs_nebula_marshal\n"
        "exec(_evejs_nebula_marshal.loads(b'NEBULA_ORIGINAL'[16:]))\n"
        "exec(_evejs_nebula_marshal.loads(b'NEBULA_ADAPTER'))\n"
        f"_evejs_install_nebula_{role}(globals(), _evejs_nebula_marshal.loads(b'NEBULA_ROWS'))\n"
        "del _evejs_nebula_marshal\n", filename, "exec", dont_inherit=True,
    )
    adapter_text = adapter_path.read_text(encoding="utf-8")
    if adapter_path == MINERAL_PUBLICATION_ADAPTER:
        adapter_text = ADAPTER.read_text(encoding="utf-8") + "\n" + adapter_text
    adapter = compile(adapter_text, "evejs/" + adapter_path.name, "exec", dont_inherit=True)
    # Marshal 2 avoids reference-count-dependent bytes in newer receipts.
    marshal_version = 2 if adapter_path in (CHEMISTRY_ADAPTER, MINERAL_PUBLICATION_ADAPTER) else marshal.version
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
            raise ValueError("Expected one copy of each audited Stillness archive member")
        return {name: archive.read(name) for name in MEMBERS}


def read_target_candidate(stage_root, catalog_path, recipes_path, selected):
    candidate = stage_root.parent.parent
    store = candidate / "store"
    item_path = store / "data/itemTypes/data.json"
    manifest_path = store / "manifest.json"
    if (stage_root.parent.name != "stage" or candidate.parent != CANDIDATE_ROOT
            or list(selected) != [27039] or catalog_path.absolute() != store / "nebula-item-evidence.json"
            or recipes_path is None or recipes_path.absolute() != store / "nebula-recipe-overlay.json"):
        raise ValueError("Expected the 3767371 Stage 1 store and stage in the same isolated candidate")
    for path in (catalog_path, recipes_path, manifest_path, item_path):
        stage.assert_no_reparse_ancestors(CANDIDATE_ROOT, path.absolute())

    evidence = catalog_path.read_bytes()
    recipes = recipes_path.read_bytes()
    inputs = json.loads(evidence)
    overlay = json.loads(recipes)
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    content = manifest["nebulaContent"]
    manifest_sha = stage.sha256_bytes(manifest_bytes)
    types_sha = stage.sha256_file(item_path)
    if ((manifest["build"], manifest["profile"], content["candidate"], content["sourceBuild"],
         content["targetBuild"], content["recipeOverlayVersion"]) != (TARGET_BUILD, "frontier", True, DONOR, TARGET_BUILD, 3)
            or manifest["targetCatalog"]["archiveSHA256"] != TARGET_3767371_ARCHIVE
            or Path(manifest["outputDataDir"]).resolve() != store / "data"
            or content["itemTypesAdded"] != [27039] or content["assetPayloadsAdded"]
            or "publishedMineralTypeIDs" in content or "voxelMining" in content
            or content["itemEvidence"] != {"sha256": stage.sha256_bytes(evidence), "bytes": len(evidence)}
            or manifest["dataFiles"]["itemTypes/data.json"] != {"sha256": types_sha, "bytes": item_path.stat().st_size}
            or overlay["format"] != TARGET_OVERLAY_V3 or overlay["storeManifestSHA256"] != manifest_sha
            or overlay["itemTypesSHA256"] != types_sha
            or content["recipeIDsAdded"] != [row["recipeID"] for row in overlay["recipes"]]
            or content["recipeIDsAdded"] != inputs["stage1Recipes"]["recipeIDs"]):
        raise ValueError("The 3767371 Stage 1 store differs from the reviewed content receipts")
    return evidence, recipes, {"storeManifestSha256": manifest_sha, "itemTypesSha256": types_sha}


def apply(stage_root, catalog_path, selected, recipes_path=None, *, check=False, build=BUILD):
    if build not in (BUILD, TARGET_BUILD):
        raise ValueError(f"Unsupported exact Stillness build {build}")
    target_build = build == TARGET_BUILD
    source = TARGET_3767371_CLIENT if target_build else TARGET_CLIENT
    receipt_key = TARGET_RECEIPT if target_build else RECEIPT
    stage.assert_no_reparse_ancestors(CANDIDATE_ROOT, stage_root)
    stage_root = stage_root.resolve()
    marker_path, marker = stage.load_stage(stage_root)
    if (marker["build"] != build or Path(marker["sourceRoot"]).resolve() != source.resolve()
            or marker["resFiles"]["mode"] != "copy" or marker.get("sourceSync")
            or marker.get("patchState") != "complete"):
        raise ValueError(f"Expected an isolated, fully patched Stillness {build} stage with a copied cache")
    if target_build:
        evidence_data, recipes, store_receipt = read_target_candidate(stage_root, catalog_path, recipes_path, selected)
    else:
        evidence_data = catalog_path.read_bytes()
        recipes = recipes_path.read_bytes() if recipes_path else None
        store_receipt = {}
    marker_hash = stage.sha256_file(marker_path)
    report = stage.check_stage(stage_root)
    paths = stage.stage_paths(stage_root, marker)
    target = read_target_tables(build=build)
    evidence = json.loads(evidence_data)
    rows, icons = item_projection(evidence, selected, target, stage_root, build=build)
    payload = json.loads(recipes) if recipes else None
    overlay_version = STAGE1_OVERLAY_VERSIONS.get(payload.get("format")) if payload is not None else None
    pilot_recipes = None
    if overlay_version is not None:
        rows["recipes"], pilot_recipes = stage1_recipe_projection(
            payload, rows["types"]["Types"], target, evidence, stage_root, icons, build=build)
    else:
        rows["recipes"] = recipe_projection(
            payload, rows["types"]["Types"], target, evidence, stage_root, icons, build=build) if payload is not None else {}
    pre_publication_icons = icons[:]
    publication_predecessor = mineral_publication(payload, recipes_path, stage_root, target, icons) if (
        build == BUILD and overlay_version == 3
    ) else None

    stock = archive_members(Path(marker["sourceRoot"]) / "code.ccp")
    actual = archive_members(paths["code"])
    expected = {}
    for name, (role, sha256) in MEMBERS.items():
        if target_build:
            sha256 = TARGET_MEMBER_SHA256[name]
        if stage.sha256_bytes(stock[name]) != sha256:
            raise ValueError(f"Retail input differs for {name}")
        adapter = CHEMISTRY_ADAPTER if overlay_version is not None and name == RECIPE_MEMBER else ADAPTER
        expected[name] = patched_member(stock[name], role, rows[role], adapter) if rows[role] else stock[name]
    before_publication = dict(expected)
    if publication_predecessor is not None:
        expected[TYPE_MEMBER] = patched_member(stock[TYPE_MEMBER], "published_types",
                                              {"types": rows["types"], "mineralIcons": MINERAL_ICONS},
                                              MINERAL_PUBLICATION_ADAPTER)
    receipt = {
        "build": build, "sourceBuild": DONOR, "sourceTypeIDs": sorted(selected), "reusedIcons": icons,
        "itemEvidenceSha256": stage.sha256_bytes(evidence_data),
        "recipeOverlaySha256": stage.sha256_bytes(recipes) if recipes else None,
        "members": {name: stage.sha256_bytes(data) for name, data in expected.items()},
        **store_receipt,
    }
    if overlay_version is not None:
        receipt["recipeOverlayVersion"] = overlay_version
    if publication_predecessor is not None:
        receipt["publishedMineralTypeIDs"] = list(MINERAL_ICONS)
    current = marker.get(receipt_key)
    touched = [paths["code"], paths["manifest"], marker_path]
    if current is not None:
        stage.verify_backup(stage_root, current, touched)
        if actual == expected and all(current.get(key) == value for key, value in receipt.items()):
            return current
        previous_version = current.get("recipeOverlayVersion", 1)
        publication_upgrade = (previous_version == 3 and publication_predecessor is not None
                               and current.get("publishedMineralTypeIDs") is None)
        if target_build or check or (
            not publication_upgrade and (previous_version, overlay_version) not in {(1, 2), (1, 3), (2, 3)}
        ):
            raise ValueError("Existing Nebula candidate stage differs from the selected content")
        if (current.get("members") != {key: stage.sha256_bytes(value) for key, value in actual.items()}
                or any(actual[name] != before_publication[name] for name in MEMBERS if name != RECIPE_MEMBER)
                or any(current.get(key) != receipt[key] for key in ("build", "sourceBuild", "sourceTypeIDs", "itemEvidenceSha256"))):
            raise ValueError("Existing Nebula candidate stage differs from the selected content")
        if publication_upgrade:
            if (actual != before_publication or current.get("recipeOverlaySha256") != publication_predecessor
                    or current.get("reusedIcons") != pre_publication_icons):
                raise ValueError("Existing Nebula stage differs from its pre-publication recipe receipt")
        else:
            validate_predecessor(stock, actual, before_publication, current, paths["code"].relative_to(stage_root),
                                 previous_version, pilot_recipes, rows["recipes"], pre_publication_icons)
    elif check or actual != stock:
        raise ValueError("No matching Nebula candidate stage receipt")

    stage.assert_stage_stopped(stage_root, "Nebula content")
    _, profile = stage.resolve_profile(build, marker["nativeBlue"], None)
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
        marker[receipt_key] = receipt
        stage.write_stage_marker(marker_path, marker)
        stage.check_stage(stage_root)
        if archive_members(paths["code"]) != expected:
            raise ValueError("Staged Nebula archive member validation failed")
        if target_build and read_target_candidate(stage_root, catalog_path, recipes_path, selected) != (
            evidence_data, recipes, store_receipt
        ):
            raise ValueError("The 3767371 candidate store changed during client patching")
    except Exception:
        stage.restore_transaction_files(stage_root, backup, touched, hashes)
        raise
    return receipt


def validate_predecessor(stock, actual, expected, current, archive_relative, version, pilot_recipes, recipes, icons):
    pilot = patched_member(stock[RECIPE_MEMBER], "recipes", pilot_recipes)
    prior_code = Path(current["clientPatchBackup"]) / archive_relative
    backup_members = archive_members(prior_code)
    if version == 1:
        if backup_members != stock or not matches_v1_recipe_member(actual[RECIPE_MEMBER], pilot):
            raise ValueError("Existing Nebula pilot differs from the reviewed content")
        return
    approved = stage.read_json(stage.REPO_ROOT / "server/src/services/frontier/data/nebulaStage1Recipes3712181.json")["recipes"]
    heavy_printer_profile(approved)
    previous = patched_member(stock[RECIPE_MEMBER], "recipes", heavy_printer_catalog(recipes), CHEMISTRY_ADAPTER)
    backup_is_pilot = (all(backup_members[name] == expected[name] for name in MEMBERS if name != RECIPE_MEMBER)
                       and matches_v1_recipe_member(backup_members[RECIPE_MEMBER], pilot))
    if (actual[RECIPE_MEMBER] != previous or (backup_members != stock and not backup_is_pilot)
            or current.get("reusedIcons") != icons):
        raise ValueError("Existing Nebula Heavy Printer stage differs from the reviewed content")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=int, choices=(BUILD, TARGET_BUILD), default=BUILD)
    parser.add_argument("--staged-root", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--type-id", action="append", type=int, required=True)
    parser.add_argument("--recipes", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        parser.error("Python 3.12 is required for client bytecode")
    print(json.dumps(apply(args.staged_root.absolute(), args.catalog, args.type_id, args.recipes,
                           check=args.check, build=args.build),
                     indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile, stage.FrontierWindowsError) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
