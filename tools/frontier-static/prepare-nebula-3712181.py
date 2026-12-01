#!/usr/bin/env python3
"""Prepare an isolated Stillness store for the audited Nebula Stage 1."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "_local/frontier-gameStore/3712181"
CANDIDATES = ROOT / "_local/nebula-content-conversion"
DONOR = ROOT / "clientbuilds/EVE Frontier Phase 4 Closed Alpha - Mod"
SOURCE_BUILD = 2703993
TARGET_BUILD = 3712181
TARGET_3767371 = 3767371
BLUEPRINT_TYPE = 27039
MATERIAL_TYPE = 27029
PRODUCT_TYPE = 27038
FACILITY_TYPE = 87119
BLUEPRINT_CACHE_SHA256 = "6b080d43a27cb13f792dc450a8f632e520367e4a131bb3b5fea1c7f1cc8a40c6"
ITEM_TYPES = "itemTypes/data.json"
TYPE_DOGMA = "typeDogma/data.json"
RECIPE_CATALOG = ROOT / "server/src/services/frontier/data/nebulaStage1Recipes3712181.json"
VOXEL_BELT = ROOT / "server/src/space/nebulaVoxelStage1Belt3712181.json"
ASTEROID_BELTS = "asteroidBelts/data.json"
STAGE1_VEIN_TYPES = (78424, 78425)
RECIPE_OVERLAY = "nebula-recipe-overlay.json"
OVERLAY_V1 = "evejs-nebula-3712181-recipe-overlay-v1"
OVERLAY_V2 = "evejs-nebula-3712181-recipe-overlay-v2"
OVERLAY_V3 = "evejs-nebula-3712181-recipe-overlay-v3"
TARGET_3767371_OVERLAY = "evejs-nebula-3767371-recipe-overlay-v3"
CATALYTIC_DUST_RECIPE = 10083899
HEAVY_PRINTER_TYPE = 87120


def file_receipt(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": digest, "bytes": path.stat().st_size}


def bytes_receipt(data):
    return {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def read_json(path):
    return json.loads(path.read_bytes())


def json_bytes(value):
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def write_json(path, value):
    path.write_bytes(json_bytes(value))


def replace_bytes(path, data):
    with tempfile.TemporaryDirectory(prefix="nebula-manifest-", dir=path.parent) as scratch:
        pending = Path(scratch) / path.name
        pending.write_bytes(data)
        pending.replace(path)


def relative_path(value):
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or ".." in path.parts or "\\" in value or ":" in value:
        raise ValueError(f"Unsafe manifest path {value!r}")
    return Path(*path.parts)


def copy_verified(source, target, expected):
    if source.is_symlink() or source.resolve() != source or not source.is_file():
        raise ValueError(f"Expected owned baseline file {source}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as before, target.open("xb") as after:
        shutil.copyfileobj(before, after)
    actual = file_receipt(target)
    if actual != {"sha256": expected["sha256"], "bytes": expected.get("bytes", expected.get("size"))}:
        raise ValueError(f"Baseline file differs from its manifest: {source}")


def copy_baseline(work, manifest, baseline=BASELINE, target_build=TARGET_BUILD):
    if (manifest["build"], manifest["profile"], manifest["targetCatalog"]["build"]) != (
        target_build, "frontier", target_build
    ) or "nebulaContent" in manifest:
        raise ValueError(f"Expected a generated Stillness {target_build} baseline")
    for entry, receipt in manifest["dataFiles"].items():
        name = relative_path(entry)
        copy_verified(baseline / "data" / name, work / "data" / name, receipt)
    collision = manifest["assets"]["collisionBundle"]
    name = relative_path(collision["path"])
    copy_verified(baseline / name, work / name, collision)


def local_label(row, field="name"):
    return (row.get(field) or {}).get("en", "")


def project_item(evidence):
    row = evidence["sourceType"]
    group = evidence["sourceGroup"]
    category = evidence["sourceCategory"]
    if row["groupID"] != group["_key"] or group["categoryID"] != category["_key"]:
        raise ValueError(f"Inconsistent group or category for {row['_key']}")
    return {
        "typeID": row["_key"], "groupID": group["_key"], "categoryID": category["_key"],
        "groupName": local_label(group), "categoryName": local_label(category),
        "name": local_label(row), "description": local_label(row, "description"),
        "mass": row.get("mass", 0), "volume": row.get("volume", 0),
        "capacity": row.get("capacity", 0), "portionSize": row.get("portionSize", 1),
        "raceID": row.get("raceID"), "basePrice": row.get("basePrice", 0),
        "marketGroupID": row.get("marketGroupID"), "iconID": row.get("iconID"),
        "soundID": row.get("soundID"), "graphicID": row.get("graphicID"),
        "radius": row.get("radius", 0), "published": row.get("published") is True,
        "metaGroupID": row.get("metaGroupID"), "tags": row.get("tags", []),
    }


def append_items(work, selected):
    types_path = work / "data" / ITEM_TYPES
    dogma_path = work / "data" / TYPE_DOGMA
    types = read_json(types_path)
    dogma = read_json(dogma_path)
    occupied_types = {row["typeID"] for row in types["types"]}
    for evidence in selected:
        item = project_item(evidence)
        type_id = item["typeID"]
        if type_id in occupied_types or str(type_id) in dogma["typesByTypeID"] or not item["name"]:
            raise ValueError(f"Type ID {type_id} cannot be added to the candidate")
        occupied_types.add(type_id)
        types["types"].append(item)
        authored = evidence.get("sourceDogma") or {}
        if authored.get("dogmaEffects"):
            raise ValueError(f"Active Dogma is outside the pilot: {type_id}")
        attributes = {str(row["attributeID"]): row["value"] for row in authored.get("dogmaAttributes", [])}
        if not attributes:
            continue
        if attributes.keys() - dogma["attributeTypesByID"].keys():
            raise ValueError(f"Missing target Dogma authority for type {type_id}")
        dogma["typesByTypeID"][str(type_id)] = {
            "typeID": type_id, "typeName": item["name"], "attributeCount": len(attributes),
            "effectCount": 0, "attributes": attributes, "effects": [], "effectEntries": [],
        }
        dogma["counts"]["totalAttributes"] += len(attributes)
    types["types"].sort(key=lambda row: row["typeID"])
    types["count"] = len(types["types"])
    dogma["counts"]["types"] = len(dogma["typesByTypeID"])
    write_json(types_path, types)
    write_json(dogma_path, dogma)


def read_blueprint(donor=DONOR):
    index = donor / "nebula/resfileindex.txt"
    rows = [line.split(",") for line in index.read_text(encoding="utf-8-sig").splitlines()
            if line.split(",", 1)[0].lower() == "res:/staticdata/blueprints.static"]
    if len(rows) != 1:
        raise ValueError("Expected one indexed Nebula blueprint cache")
    _, cache_path, md5, size, _ = rows[0]
    cache = donor / "ResFiles" / relative_path(cache_path)
    receipt = file_receipt(cache)
    if receipt != {"sha256": BLUEPRINT_CACHE_SHA256, "bytes": int(size)}:
        raise ValueError("Nebula blueprint payload differs from the audited source")
    with cache.open("rb") as stream:
        if hashlib.file_digest(stream, "md5").hexdigest() != md5:
            raise ValueError("Nebula blueprint payload differs from the resource index")
    with closing(sqlite3.connect(cache.as_uri() + "?mode=ro&immutable=1", uri=True)) as connection:
        records = connection.execute("SELECT value FROM cache WHERE key = ?", (str(BLUEPRINT_TYPE),)).fetchall()
    if len(records) != 1:
        raise ValueError("Expected a unique Clay Pigeon blueprint")
    blueprint = json.loads(records[0][0])
    authored = blueprint["activities"]["manufacturing"]
    inputs = [{"typeID": MATERIAL_TYPE, "quantity": 1111}]
    outputs = [{"typeID": PRODUCT_TYPE, "quantity": 1}]
    if (blueprint["blueprintTypeID"] != BLUEPRINT_TYPE or authored.get("skills") or
            authored["materials"] != inputs or authored["products"] != outputs or authored["time"] != 120):
        raise ValueError("Clay Pigeon manufacturing differs from the supported pilot")
    return blueprint, receipt


def select_item(evidence, baseline_receipt, baseline=BASELINE, target_build=TARGET_BUILD):
    if (evidence.get("format"), evidence.get("sourceBuild"), evidence.get("targetBuild")) != (
        "evejs-nebula-pilot-item-evidence-v1", SOURCE_BUILD, target_build
    ):
        raise ValueError("Item evidence is for a different source or target build")
    by_id = {row["typeID"]: row for row in evidence["items"]}
    for type_id in (BLUEPRINT_TYPE, MATERIAL_TYPE, PRODUCT_TYPE):
        if type_id not in evidence["certifiedTypeIDs"] or by_id[type_id]["blockers"]:
            raise ValueError(f"Type {type_id} or a prerequisite is held for review")
    item = by_id[BLUEPRINT_TYPE]
    if item["targetType"] is not None or item["sourceType"]["_key"] != BLUEPRINT_TYPE:
        raise ValueError(f"The pilot blueprint ID must be unoccupied on {target_build}")
    baseline_path = (baseline / "data" / ITEM_TYPES).relative_to(ROOT).as_posix()
    if evidence["inputFingerprints"][baseline_path] != baseline_receipt:
        raise ValueError("The item evidence is for a different baseline")
    audit_path = CANDIDATES / "item-key-audit.json"
    if target_build == TARGET_BUILD and audit_path.is_file():
        audit = read_json(audit_path)
        held = set(map(int, audit["sharedTypeOrDependencyDeltasByTypeID"])) | set(audit["sourceOnlyIDsReservedByTarget"])
        if set(by_id) & held:
            raise ValueError("The preliminary review queue holds a selected type")
    for type_id in (MATERIAL_TYPE, PRODUCT_TYPE):
        if by_id[type_id]["sourceType"] != by_id[type_id]["targetType"]:
            raise ValueError(f"Type {type_id} cannot reuse a target ID")
    return item, by_id[PRODUCT_TYPE]["targetType"]


def prepare(candidate, evidence_path, *, target_build=TARGET_BUILD, donor=DONOR, target_root=None):
    destination = candidate / "store"
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"Candidate store already exists: {destination}")
    baseline = BASELINE.with_name(str(target_build))
    baseline_manifest = baseline / "manifest.json"
    baseline_bytes = baseline_manifest.read_bytes()
    baseline_receipt = bytes_receipt(baseline_bytes)
    manifest = json.loads(baseline_bytes)
    audit = [
        sys.executable, "-B", str(Path(__file__).with_name("audit-nebula-items.py")),
        "--build", str(target_build), "--donor-root", str(donor),
    ]
    if target_root is not None:
        audit.extend(("--target-root", str(target_root)))
    evidence_bytes = subprocess.check_output(audit)
    if evidence_path and read_json(evidence_path) != json.loads(evidence_bytes):
        raise ValueError("Provided item evidence differs from the exact current audit")
    evidence = json.loads(evidence_bytes)
    manifest_key = baseline_manifest.relative_to(ROOT).as_posix()
    if evidence["inputFingerprints"][manifest_key] != baseline_receipt:
        raise ValueError("The baseline manifest changed during the item audit")
    baseline_types = manifest["dataFiles"][ITEM_TYPES]
    item, product = select_item(evidence, baseline_types, baseline, target_build)
    blueprint, blueprint_receipt = read_blueprint(donor)
    activity = blueprint["activities"]["manufacturing"]
    pilot_recipe = {
        "sourceBlueprintTypeID": BLUEPRINT_TYPE, "recipeID": BLUEPRINT_TYPE,
        "name": local_label(product), "nameID": product["typeNameID"],
        "facilityTypeID": FACILITY_TYPE, "maxMultiplier": 1,
        "duration": activity["time"], "sourceMaxProductionLimit": blueprint["maxProductionLimit"],
        "inputs": activity["materials"], "outputs": activity["products"],
    }
    recipes = [pilot_recipe]
    reused = [MATERIAL_TYPE, PRODUCT_TYPE]
    overlay_format = OVERLAY_V1
    if target_build == TARGET_3767371:
        recipes = read_json(RECIPE_CATALOG)["recipes"]
        reviewed = evidence["stage1Recipes"]
        if recipes[0] != pilot_recipe or [recipe["recipeID"] for recipe in recipes] != reviewed["recipeIDs"]:
            raise ValueError("Current Stage 1 catalog differs from the audited pilot and recipe list")
        if file_receipt(RECIPE_CATALOG) != evidence["inputFingerprints"][RECIPE_CATALOG.relative_to(ROOT).as_posix()]:
            raise ValueError("The Stage 1 catalog changed during preparation")
        reused = reviewed["reusedTypeIDs"]
        overlay_format = TARGET_3767371_OVERLAY
    with tempfile.TemporaryDirectory(prefix="nebula-store-", dir=candidate) as scratch:
        work = Path(scratch) / "store"
        copy_baseline(work, manifest, baseline, target_build)
        append_items(work, [item])
        (work / "nebula-item-evidence.json").write_bytes(evidence_bytes)
        for name in (ITEM_TYPES, TYPE_DOGMA):
            manifest["dataFiles"][name] = file_receipt(work / "data" / name)
        manifest["outputDataDir"] = str(destination / "data")
        manifest["nebulaContent"] = {
            "sourceBuild": SOURCE_BUILD, "targetBuild": target_build, "candidate": True,
            "baselineManifest": baseline_receipt, "itemEvidence": file_receipt(work / "nebula-item-evidence.json"),
            "sourceBlueprintCache": blueprint_receipt,
            "itemTypesAdded": [BLUEPRINT_TYPE], "itemTypesReused": reused,
            "assetPayloadsAdded": [], "recipeIDsAdded": [row["recipeID"] for row in recipes],
        }
        if target_build == TARGET_3767371:
            manifest["nebulaContent"]["recipeOverlayVersion"] = 3
        write_json(work / "manifest.json", manifest)
        write_json(work / RECIPE_OVERLAY, {
            "format": overlay_format,
            "sourceBuild": SOURCE_BUILD, "targetBuild": target_build,
            "storeManifestSHA256": file_receipt(work / "manifest.json")["sha256"],
            "itemTypesSHA256": manifest["dataFiles"][ITEM_TYPES]["sha256"],
            "recipes": recipes,
        })
        work.rename(destination)
    return destination


def printer_stage1_recipes(recipes):
    previous = [recipe.copy() for recipe in recipes]
    dust = next(recipe for recipe in previous if recipe["recipeID"] == CATALYTIC_DUST_RECIPE)
    del dust["facilityTypeIDs"]
    dust["facilityTypeID"] = HEAVY_PRINTER_TYPE
    return previous


def upgrade_stage1_recipes(candidate):
    store = candidate / "store"
    manifest_path = store / "manifest.json"
    overlay_path = store / RECIPE_OVERLAY
    items_path = store / "data" / ITEM_TYPES
    for path in (store, manifest_path, overlay_path, items_path):
        if path.resolve(strict=True) != path:
            raise ValueError(f"Expected an owned Stage 1 path: {path}")

    manifest_before = manifest_path.read_bytes()
    overlay_before = overlay_path.read_bytes()
    manifest = json.loads(manifest_before)
    overlay = json.loads(overlay_before)
    content = manifest["nebulaContent"]
    if (manifest["build"], manifest["profile"], content.get("candidate"), content["sourceBuild"], content["targetBuild"]) != (
        TARGET_BUILD, "frontier", True, SOURCE_BUILD, TARGET_BUILD
    ) or Path(manifest["outputDataDir"]).resolve(strict=True) != store / "data":
        raise ValueError("Expected the exact isolated Nebula Stage 1 store")
    actual_items = file_receipt(items_path)
    if (content["assetPayloadsAdded"] or content["itemTypesAdded"] != [BLUEPRINT_TYPE]
            or overlay["sourceBuild"] != SOURCE_BUILD or overlay["targetBuild"] != TARGET_BUILD
            or overlay["itemTypesSHA256"] != actual_items["sha256"] or manifest["dataFiles"][ITEM_TYPES] != actual_items):
        raise ValueError("Stage 1 asset or item receipts differ from the audited store")

    recipes = read_json(RECIPE_CATALOG)["recipes"]
    recipe_ids = [recipe["recipeID"] for recipe in recipes]
    if recipe_ids[0] != BLUEPRINT_TYPE or len(set(recipe_ids)) != len(recipe_ids):
        raise ValueError("Stage 1 recipe catalog does not retain the Clay Pigeon pilot")
    supported_recipes = {OVERLAY_V1: recipes[:1], OVERLAY_V2: printer_stage1_recipes(recipes), OVERLAY_V3: recipes}
    if overlay["format"] not in supported_recipes or overlay["recipes"] != supported_recipes[overlay["format"]]:
        raise ValueError("The store contains a different Nebula recipe catalog")

    used_types = {MATERIAL_TYPE, PRODUCT_TYPE}
    for recipe in recipes[1:]:
        if "facilityTypeIDs" in recipe:
            used_types.update(recipe["facilityTypeIDs"])
        else:
            used_types.add(recipe["facilityTypeID"])
        used_types.update(slot["typeID"] for slot in [*recipe["inputs"], *recipe["outputs"]])
    baseline = {row["typeID"]: row for row in read_json(BASELINE / "data" / ITEM_TYPES)["types"] if row["typeID"] in used_types}
    candidate_rows = [row for row in read_json(items_path)["types"] if row["typeID"] in used_types]
    if set(baseline) != used_types or len(candidate_rows) != len(used_types) or any(
        row != baseline[row["typeID"]] for row in candidate_rows
    ):
        raise ValueError("A Stage 1 recipe type differs from its existing Stillness definition")

    if overlay["format"] == OVERLAY_V1 and content["recipeIDsAdded"] != [BLUEPRINT_TYPE]:
        raise ValueError("The Clay Pigeon store has an unexpected recipe receipt")
    content.update(recipeIDsAdded=recipe_ids, recipeOverlayVersion=3, itemTypesReused=sorted(used_types))
    upgraded_manifest = json_bytes(manifest)
    manifest_digest = hashlib.sha256(upgraded_manifest).hexdigest()
    current_digest = hashlib.sha256(manifest_before).hexdigest()
    if overlay["storeManifestSHA256"] not in {current_digest, manifest_digest}:
        raise ValueError("The recipe overlay does not match its current or pending store manifest")
    overlay.update(format=OVERLAY_V3, storeManifestSHA256=manifest_digest, recipes=recipes)
    upgraded_overlay = json_bytes(overlay)
    if (upgraded_overlay, upgraded_manifest) == (overlay_before, manifest_before):
        return overlay_path

    # The launcher requires matching receipts. An interruption between these
    # writes leaves the old store unlaunchable and this upgrade safe to retry.
    replace_bytes(overlay_path, upgraded_overlay)
    try:
        replace_bytes(manifest_path, upgraded_manifest)
    except OSError:
        replace_bytes(overlay_path, overlay_before)
        raise
    return overlay_path


def publish_stage1_veins(candidate):
    store = candidate / "store"
    item_file = f"data/{ITEM_TYPES}"
    belt_file = f"data/{ASTEROID_BELTS}"
    files = (item_file, belt_file, "manifest.json", RECIPE_OVERLAY)
    backup = store / ".nebula-stage1-pre-voxel"
    for name in files:
        path = store / name
        if path.resolve(strict=True) != path:
            raise ValueError(f"Expected an owned Stage 1 path: {path}")
    if backup.resolve() != backup:
        raise ValueError(f"Expected an owned Stage 1 publication receipt: {backup}")
    current = {name: (store / name).read_bytes() for name in files}
    source = current if not backup.exists() else {name: (backup / name).read_bytes() for name in files}
    manifest = json.loads(source["manifest.json"])
    overlay = json.loads(source[RECIPE_OVERLAY])
    content = manifest["nebulaContent"]
    if (manifest["build"], manifest["profile"], content.get("candidate"), content["sourceBuild"], content["targetBuild"],
            content.get("recipeOverlayVersion")) != (TARGET_BUILD, "frontier", True, SOURCE_BUILD, TARGET_BUILD, 3):
        raise ValueError("Prepare the current isolated Stage 1 recipe store first")
    if (Path(manifest["outputDataDir"]).resolve(strict=True) != store / "data" or content["assetPayloadsAdded"]
            or content.get("voxelMining") or overlay["format"] != OVERLAY_V3
            or (overlay["sourceBuild"], overlay["targetBuild"]) != (SOURCE_BUILD, TARGET_BUILD)
            or overlay["recipes"] != read_json(RECIPE_CATALOG)["recipes"]):
        raise ValueError("The publication source must be the reviewed pre-voxel Stage 1 store")
    item_receipt = bytes_receipt(source[item_file])
    manifest_receipt = bytes_receipt(source["manifest.json"])
    if (overlay["storeManifestSHA256"] != manifest_receipt["sha256"]
            or overlay["itemTypesSHA256"] != item_receipt["sha256"]
            or manifest["dataFiles"][ITEM_TYPES] != item_receipt
            or manifest["dataFiles"][ASTEROID_BELTS] != bytes_receipt(source[belt_file])):
        raise ValueError("The stage data differs from its existing manifest")

    wanted = set(STAGE1_VEIN_TYPES)
    baseline = {r["typeID"]: r for r in read_json(BASELINE / "data" / ITEM_TYPES)["types"] if r["typeID"] in wanted}
    items = json.loads(source[item_file])
    ores = [r for r in items["types"] if r["typeID"] in wanted]
    if (len(ores) != len(wanted) or set(baseline) != wanted or any(
            r != baseline[r["typeID"]] or r["categoryID"] != 4 or r["published"] is not False for r in ores)):
        raise ValueError("Expected the existing Stillness Osmium and Thorium definitions")
    for row in ores:
        row["published"] = True

    belts = json.loads(source[belt_file])
    belt = read_json(VOXEL_BELT)
    if belts["count"] != len(belts["belts"]) or any(existing["itemID"] == belt["itemID"] for existing in belts["belts"]):
        raise ValueError("The Stage 1 survey belt needs an unused asteroid-belt ID")
    belts["belts"].append(belt)
    belts["count"] = len(belts["belts"])

    updated = {item_file: json_bytes(items), belt_file: json_bytes(belts)}
    manifest["dataFiles"][ITEM_TYPES] = bytes_receipt(updated[item_file])
    manifest["dataFiles"][ASTEROID_BELTS] = bytes_receipt(updated[belt_file])
    content.update(publishedMineralTypeIDs=list(STAGE1_VEIN_TYPES),
                   previousRecipeOverlaySHA256=bytes_receipt(source[RECIPE_OVERLAY])["sha256"],
                   voxelMining={"version": 1, "asteroidBeltsSHA256": manifest["dataFiles"][ASTEROID_BELTS]["sha256"],
                                "oreTypeIDs": list(STAGE1_VEIN_TYPES)})
    updated["manifest.json"] = json_bytes(manifest)
    overlay.update(storeManifestSHA256=bytes_receipt(updated["manifest.json"])["sha256"],
                   itemTypesSHA256=manifest["dataFiles"][ITEM_TYPES]["sha256"])
    updated[RECIPE_OVERLAY] = json_bytes(overlay)
    if current == updated:
        return store / RECIPE_OVERLAY
    if any(current[name] not in (source[name], updated[name]) for name in files):
        raise ValueError("The candidate changed since the Stage 1 vein publication started")

    # The old and new receipts let an interrupted publication resume only from
    # the corresponding file versions. The launcher requires a matching stage.
    if not backup.exists():
        with tempfile.TemporaryDirectory(prefix="nebula-voxel-publish-", dir=store) as scratch:
            receipt = Path(scratch) / "before"
            for name, data in source.items():
                target = receipt / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            receipt.rename(backup)
    if any((store / name).read_bytes() != current[name] for name in files):
        raise ValueError("The candidate changed during the Stage 1 vein publication backup")
    replaced = []
    try:
        for name in files:
            if current[name] != updated[name]:
                replace_bytes(store / name, updated[name])
                replaced.append(name)
    except OSError:
        for name in reversed(replaced):
            replace_bytes(store / name, current[name])
        raise
    return store / RECIPE_OVERLAY


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=int, choices=(TARGET_BUILD, TARGET_3767371), default=TARGET_BUILD)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--donor-root", type=Path, default=DONOR)
    parser.add_argument("--target-root", type=Path)
    parser.add_argument("--evidence", type=Path, help="Check previous item evidence against a fresh audit")
    upgrades = parser.add_mutually_exclusive_group()
    upgrades.add_argument("--upgrade-stage1-recipes", action="store_true",
                          help="Publish the current reviewed Digital Chemistry recipes in an existing Stage 1 store")
    upgrades.add_argument("--publish-stage1-veins", action="store_true",
                          help="Publish Osmium and Thorium and the large-asteroid survey belt in the isolated Stage 1 store")
    args = parser.parse_args()
    default_candidate = CANDIDATES / ("3767371-stage1" if args.build == TARGET_3767371 else "candidate")
    selected = args.candidate or default_candidate
    candidate = selected.resolve()
    if CANDIDATES.resolve() != CANDIDATES or CANDIDATES not in candidate.parents or selected.is_symlink():
        parser.error(f"Candidate must be an owned directory under {CANDIDATES}")
    if args.build == TARGET_3767371:
        if args.upgrade_stage1_recipes or args.publish_stage1_veins:
            parser.error("The 3767371 candidate is created with the reviewed Stage 1 recipes")
        candidate.mkdir(parents=True, exist_ok=True)
    elif not candidate.is_dir():
        parser.error(f"Candidate must be an existing directory under {CANDIDATES}")
    if args.upgrade_stage1_recipes or args.publish_stage1_veins:
        if args.evidence:
            parser.error("--evidence is for creating the Clay Pigeon store")
        publish = publish_stage1_veins if args.publish_stage1_veins else upgrade_stage1_recipes
        print(publish(candidate))
    else:
        print(prepare(candidate, args.evidence.resolve(strict=True) if args.evidence else None,
                      target_build=args.build, donor=args.donor_root.resolve(strict=True),
                      target_root=args.target_root.resolve(strict=True) if args.target_root else None))


if __name__ == "__main__":
    main()
