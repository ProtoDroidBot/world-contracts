#!/usr/bin/env python3
"""Certify the item closure for the isolated Nebula 2703993 Clay Pigeon pilot."""

import argparse
from collections import defaultdict
import hashlib
import importlib
import json
import os
from pathlib import Path
import struct
import sys

from dump_frontier_static import install_blue_stub, native_row
from export_frontier_catalogs_3693609 import read_localization


ROOT = Path(__file__).resolve().parents[2]
DONOR = ROOT / "clientbuilds/EVE Frontier Phase 4 Closed Alpha - Mod"
TARGET = ROOT / "clientbuilds/EF-3712181/EVE Frontier"
SDE = ROOT / "_local/frontier-sde/3712181"
CATALOG = ROOT / "_local/frontier-catalogs/3712181"
STORE = ROOT / "_local/frontier-gameStore/3712181"
OVERLAYS = ROOT / "server/src/services/frontier/data"
PILOT = 27039
REUSED = (27029, 27038)
SCULPTURE_MATERIAL = 36
SOURCE_PINS = {
    "nebula/code.ccp": "c31d2d4ba8edbd1e15297623dbb6856b6f515376e20b2286da98c20ecda271a9",
    "nebula/bin64/blue.pyd": "bbb482acbd968513107b3755e08e8bb54796d1d498e62034c64e841a17f1aa81",
    "nebula/resfileindex.txt": "7206e372c7c34a4323672a24bb4ab76c81b99158c3e995d821d941aebace2aaf",
    "index_nebula.txt": "abb75d0c57edc56bf84b25839860903ef9de20fb6dfc2a4e046b54ea831be3fd",
}
TARGET_INDEX_PIN = "f67c0390847c1136a4ffa153d388d763985d4c2a1fffceb33aa0e6f11f3842b8"
TARGET_3767371 = ROOT / "clientbuilds/EF-3767371-Staging"
TARGET_3767371_INDEX_PIN = "d34760d5fb70698a543225b22c330b4a6707668144a8564a8e698dde81b44d93"
TARGET_3767371_ARCHIVE_PIN = "7c43d81db6d05c3f3984fda56c896195687716734cd875b9691bba09ea18afc4"
RECIPE_CATALOG = OVERLAYS / "nebulaStage1Recipes3712181.json"
RECIPE_CATALOG_SHA256 = "e9c81b498d51dcb7d3f96471bf86e3ff117c79c50de7cfcf2e004ac7fe9dd1d1"
LOADERS = {
    "types": "typesLoader", "groups": "groupsLoader", "categories": "categoriesLoader",
    "icons": "iconIDsLoader", "typeDogma": "typeDogmaLoader", "typeMaterials": "typeMaterialsLoader",
    "spaceComponentsByType": "spaceComponentsByTypeLoader", "typeLists": "typeListLoader",
    "dogmaAttributes": "dogmaAttributesLoader", "marketGroups": "marketGroupsLoader",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")).encode("ascii")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def input_key(path):
    return Path(os.path.relpath(path, ROOT)).as_posix()


class Evidence:
    def __init__(self):
        self.inputs = {}

    def checked_bytes(self, path, *, sha=None, index_row=None):
        data = path.read_bytes()
        observed = sha256(data)
        require(sha is None or observed == sha, f"Unexpected fingerprint: {path}")
        if index_row is not None:
            require(len(data) == int(index_row[2]) and hashlib.md5(data).hexdigest() == index_row[1].lower(),
                    f"Indexed payload differs: {path}")
        self.inputs[input_key(path)] = {"sha256": observed, "bytes": len(data)}
        return data

    def resource(self, cache, index, logical):
        row = index.get(logical.lower())
        require(row is not None, f"Resource is not indexed: {logical}")
        file = (cache / row[0]).resolve()
        require(file.is_relative_to(cache.resolve()), f"Indexed resource escapes its cache: {logical}")
        data = self.checked_bytes(file, index_row=row)
        return file, {"path": logical, "sha256": sha256(data), "md5": row[1].lower(), "bytes": len(data)}

    def json(self, path):
        return json.loads(self.checked_bytes(path))


def parse_index(data):
    entries = {}
    for line in data.decode("utf-8-sig").splitlines():
        if line.strip():
            name, *fields = line.split(",")
            key = name.lower()
            require(key not in entries and len(fields) >= 4, f"Invalid or duplicate index entry: {name}")
            entries[key] = fields
    return entries


def rows_by_key(payload, key_name="_key"):
    result = {}
    for row in payload:
        key = row[key_name]
        require(type(key) is int and key >= 0 and key not in result, f"Invalid or duplicate {key_name}: {key}")
        result[key] = row
    return result


def donor_rows(evidence, donor=DONOR):
    checked = {name: evidence.checked_bytes(donor / name, sha=pin) for name, pin in SOURCE_PINS.items()}
    resource_index = parse_index(checked["nebula/resfileindex.txt"])
    app_index = parse_index(checked["index_nebula.txt"])
    bin_root = donor / "nebula/bin64"
    for name in ("_pyfsd.pyd", "blue.pyd", "python312.dll", *(module + ".pyd" for module in LOADERS.values())):
        evidence.checked_bytes(bin_root / name, index_row=app_index["app:/bin64/" + name.lower()])
    path, _ = evidence.resource(donor / "ResFiles", resource_index, "res:/localizationfsd/localization_fsd_en-us.pickle")
    language, messages = read_localization(path)
    require(language == "en-us", "Expected Nebula English localization")
    install_blue_stub()
    sys.path.append(str(bin_root))
    result = {}
    with os.add_dll_directory(str(bin_root)):
        for table, name in LOADERS.items():
            module = importlib.import_module(name)
            require(Path(module.__file__).resolve() == (bin_root / (name + ".pyd")).resolve(),
                    f"Unexpected native origin for {name}")
            logical = "res:/staticdata/" + name.removesuffix("Loader").lower() + ".fsdbinary"
            path, _ = evidence.resource(donor / "ResFiles", resource_index, logical)
            raw = module.load(str(path))
            keys = list(raw.keys())
            require(len(keys) == len(raw) == len(set(keys)), f"Duplicate donor keys in {table}")
            if table in {"icons", "typeDogma", "typeMaterials", "spaceComponentsByType"}:
                if table == "icons":
                    keys = set(keys) & {0, 21, 22, 401, 1641}
                else:
                    keys = set(keys) & {PILOT, *REUSED, SCULPTURE_MATERIAL}
            result[table] = rows_by_key(native_row(table, key, raw[key], messages) for key in keys)
    return result, resource_index


def target_rows(evidence, build=3712181, target=None):
    target = target or (TARGET_3767371 if build == 3767371 else TARGET)
    sde_dir = SDE.with_name(str(build))
    catalog_dir = CATALOG.with_name(str(build))
    store_dir = STORE.with_name(str(build))
    sde = evidence.json(sde_dir / "composition-manifest.json")
    catalog = evidence.json(catalog_dir / "manifest.json")
    store = evidence.json(store_dir / "manifest.json")
    require((sde["targetBuild"], catalog["build"], store["build"]) == (build, build, build),
            f"The target snapshots must all be build {build}")
    catalog_pin = evidence.inputs[input_key(catalog_dir / "manifest.json")]["sha256"]
    require(catalog_pin == sde["catalogManifestSHA256"],
            f"The target catalog does not match the {build} composition")
    if build == 3767371:
        evidence.checked_bytes(target / "code.ccp", sha=TARGET_3767371_ARCHIVE_PIN)
        require(catalog["archiveSHA256"] == sde["targetArchiveSHA256"] == TARGET_3767371_ARCHIVE_PIN
                and store["targetCatalog"]["archiveSHA256"] == TARGET_3767371_ARCHIVE_PIN
                and store["targetCatalog"]["manifestSHA256"] == catalog_pin
                and store["typesSha256"] == sde["files"]["types.jsonl"]["sha256"]
                and store["typeListsSha256"] == sde["files"]["typeLists.jsonl"]["sha256"],
                "The 3767371 store and catalog must use the same exact retail inputs")
    tables = {}
    for table in LOADERS:
        if table in {"icons", "marketGroups"}:
            relative = "sidecars/native/" + {"icons": "iconids", "marketGroups": "marketgroups"}[table] + ".jsonl"
            path, metadata = catalog_dir / relative, catalog["outputs"][relative]
        else:
            relative = table + ".jsonl"
            path, metadata = sde_dir / relative, sde["files"][relative]
        data = evidence.checked_bytes(path, sha=metadata["sha256"])
        tables[table] = rows_by_key(json.loads(line) for line in data.splitlines())

    item_path = store_dir / "data/itemTypes/data.json"
    effective = rows_by_key(evidence.json(item_path)["types"], "typeID")
    additions = defaultdict(list)
    for name, member in ((f"chemistry{build}.json", "types"), ("remoteRepair3712181.json", "inventoryTypes"),
                         ("heavyCreationModules3712181.json", None), ("chemistryCycleController3712181.json", None)):
        data = evidence.json(OVERLAYS / name)
        rows = data[member] if member else data if isinstance(data, list) else [data]
        for row in rows:
            additions[row["typeID"]].append(name)
    dogma_path = store_dir / "data/typeDogma/data.json"
    dogma = evidence.json(dogma_path)
    if build == 3767371:
        for path in (item_path, dogma_path):
            key = path.relative_to(store_dir / "data").as_posix()
            require(store["dataFiles"][key] == evidence.inputs[input_key(path)],
                    f"Target store differs from its manifest at {key}")
    index_relative, index_pin = ("resfileindex.txt", TARGET_3767371_INDEX_PIN) if build == 3767371 else (
        "stillness/resfileindex.txt", TARGET_INDEX_PIN,
    )
    target_index = parse_index(evidence.checked_bytes(target / index_relative, sha=index_pin))
    return tables, effective, additions, dogma, target_index


def icon_bindings(evidence, source, target, source_index, target_index, rows, donor_root=DONOR, target_root=TARGET):
    bindings = []
    for icon_id in sorted({row["iconID"] for row in rows if row is not None and "iconID" in row}):
        donor = source["icons"].get(icon_id)
        current = target["icons"].get(icon_id)
        require(donor is not None and donor == current and donor.get("iconFile"),
                f"Icon {icon_id} definitions differ or are missing")
        logical = donor["iconFile"]
        _, donor_resource = evidence.resource(donor_root / "ResFiles", source_index, logical)
        _, current_resource = evidence.resource(target_root / "ResFiles", target_index, logical)
        require(donor_resource == current_resource, f"Icon {icon_id} payloads differ")
        bindings.append({
            "kind": "icon", "iconID": icon_id, "disposition": "reuse",
            "sourceDefinition": donor, "targetDefinition": current,
            "sourceResource": donor_resource, "targetResource": current_resource,
        })
    return bindings


def stage1_recipe_evidence(evidence, tables, runtime):
    recipe_catalog = evidence.json(RECIPE_CATALOG)
    require(sha256(canonical(recipe_catalog)) == RECIPE_CATALOG_SHA256,
            "Unexpected reviewed Stage 1 recipes")
    chemistry = evidence.json(OVERLAYS / "chemistry3767371.json")
    catalog = evidence.json(CATALOG.with_name("3767371") / "manifest.json")
    resources = catalog["source"]["before"]["resources"]
    require(chemistry["build"] == 3767371 and chemistry["source"]["archiveSHA256"] == TARGET_3767371_ARCHIVE_PIN
            and all(row["sha256"] == resources[f"res:/staticdata/{name}.fsdbinary"]["sha256"]
                    for name, row in chemistry["source"]["tables"].items()),
            "Target Chemistry catalog does not use the exact retail resources")
    recipes = recipe_catalog["recipes"]
    ids = {row["recipe_id"] for row in chemistry["recipes"]}
    used_types = set()
    for recipe in recipes:
        require(recipe["recipeID"] not in ids, f"Stage 1 recipe ID is occupied: {recipe['recipeID']}")
        ids.add(recipe["recipeID"])
        facilities = recipe["facilityTypeIDs"] if "facilityTypeIDs" in recipe else [recipe["facilityTypeID"]]
        require(all(str(facility) in chemistry["facilities"] for facility in facilities),
                f"Missing target facility for {recipe['name']}")
        slots = (*recipe["inputs"], *recipe["outputs"])
        recipe_types = {*facilities, *(item["typeID"] for item in slots)}
        require(recipe_types <= tables["types"].keys() and recipe_types <= runtime.keys(),
                f"Missing target item or runtime row for {recipe['name']}")
        used_types.update(recipe_types)
        product = tables["types"][recipe["outputs"][0]["typeID"]]
        require((product["name"]["en"], product["typeNameID"]) == (recipe["name"], recipe["nameID"]),
                f"Target product identity changed for {recipe['name']}")
        for trait in recipe.get("inputTraits", ()):
            item = recipe["inputs"][trait["inputIndex"]]
            type_id = str(item["typeID"])
            require(trait["traitID"] in chemistry["typeTraits"][type_id],
                    f"Missing native input trait for {recipe['name']}: {type_id}")
        for index, output in enumerate(recipe["outputs"]):
            type_id = str(output["typeID"])
            fixed = {str(row["propertyID"]): row["fixedValue"] for row in recipe.get("transforms", ())
                     if row["outputIndex"] == index and row["op"] == "fixed"}
            ranges = chemistry["propertyRanges"].get(type_id, {})
            require(fixed.keys() == ranges.keys()
                    and all(bounds["min"] <= fixed[prop] <= bounds["max"] for prop, bounds in ranges.items()),
                    f"Stage 1 output properties do not match valid target bounds for {recipe['name']}")
    return {"catalogSHA256": RECIPE_CATALOG_SHA256, "recipeIDs": [row["recipeID"] for row in recipes],
            "reusedTypeIDs": sorted(used_types)}


def certify(evidence, build=3712181, donor=DONOR, target_root=None):
    target_root = target_root or (TARGET_3767371 if build == 3767371 else TARGET)
    source, source_index = donor_rows(evidence, donor)
    target, runtime, overlays, runtime_dogma, target_index = target_rows(evidence, build, target_root)
    items = []
    for key in (PILOT, *REUSED):
        st, tt = source["types"].get(key), target["types"].get(key)
        require(st is not None and st.get("typeID") == key and st.get("graphicID") is None
                and not any(field in st for field in ("_unreadableFields", "marketGroupID", "variationParentTypeID", "wreckTypeID")),
                f"Type {key} is missing or has an unaudited dependency")
        sg, tg = source["groups"][st["groupID"]], target["groups"].get(st["groupID"])
        sc, tc = source["categories"][sg["categoryID"]], target["categories"].get(sg["categoryID"])
        sd, td = source["typeDogma"].get(key), target["typeDogma"].get(key)
        require(not any(key in x[table] for x in (source, target) for table in ("typeMaterials", "spaceComponentsByType")),
                f"Type {key} has unexpected material or space-component data")
        require(not overlays.get(key) and str(key) not in runtime_dogma["typesByTypeID"],
                f"Type {key} has a runtime overlay or runtime Dogma already")
        if key == PILOT:
            require(tt is None and tg is None and tc is None and key not in runtime
                    and all(row["groupID"] != 356 and row["categoryID"] != 9 for row in runtime.values()),
                    "Blueprint, group 356 or category 9 is already occupied")
            require(st["groupID"] == 356 and sg["categoryID"] == 9 and not st["published"]
                    and sd == {"_key": PILOT, "dogmaAttributes": [{"attributeID": 1955, "value": 1.0}], "dogmaEffects": []}
                    and td is None, "Unexpected donor blueprint identity, publication or Dogma")
        else:
            require(st == tt and sg == tg and sc == tc and sd is None and td is None and key in runtime,
                    f"Type {key} and its links must be exact target equivalents")
            for field in ("name", "groupID", "categoryID", "iconID", "mass", "volume", "capacity", "portionSize", "published"):
                expected = st["name"]["en"] if field == "name" else sg["categoryID"] if field == "categoryID" else st[field]
                require(expected == runtime[key][field], f"Type {key} runtime field differs: {field}")
        items.append({
            "typeID": key, "disposition": "add" if key == PILOT else "reuse", "blockers": [],
            "sourceType": st, "targetType": tt, "targetRuntimeType": runtime.get(key),
            "sourceSha256": sha256(canonical(st)), "targetSha256": sha256(canonical(tt)) if tt is not None else None,
            "sourceGroup": sg, "targetGroup": tg, "sourceCategory": sc, "targetCategory": tc,
            "sourceDogma": sd, "targetDogma": td, "sourceTypeMaterials": None, "targetTypeMaterials": None,
            "sourceSpaceComponents": None, "targetSpaceComponents": None,
            "assetBindings": icon_bindings(evidence, source, target, source_index, target_index, (st, sg, sc),
                                           donor, target_root),
        })

    rank = source["dogmaAttributes"][1955]
    require(rank == target["dogmaAttributes"][1955] and runtime_dogma["attributeTypesByID"]["1955"]["name"] == rank["name"],
            "Blueprint rank Dogma definition changed")
    donor_list, current_list = source["typeLists"][134], target["typeLists"][134]
    require(9 in donor_list["includedCategoryIDs"] and 9 not in current_list["includedCategoryIDs"],
            "Raffle selector differs from the reviewed scope")
    donor_mineral = source["types"][SCULPTURE_MATERIAL]
    current_mineral = target["types"][SCULPTURE_MATERIAL]
    donor_market, current_market = source["marketGroups"][1857], target["marketGroups"][1857]
    require(donor_mineral == current_mineral and donor_mineral["marketGroupID"] == 1857
            and (donor_market["parentGroupID"], current_market["parentGroupID"]) == (533, 1031),
            "The reviewed Mexallon market dependency changed")
    report = {
        "format": "evejs-nebula-pilot-item-evidence-v1", "sourceBuild": 2703993, "targetBuild": build,
        "certifiedTypeIDs": sorted((PILOT, *REUSED)), "items": items, "inputFingerprints": evidence.inputs,
        "scope": "Inventory and manufacturing only",
        "reusedDogmaAttributeDefinitions": [rank],
        "heldReferences": [
            {"table": "typeLists", "key": 134, "typeID": PILOT, "scope": "raffle",
             "reason": "Donor accepts category 9 through list 134. Preserve target raffle behavior.",
             "sourceDefinition": donor_list, "targetDefinition": current_list},
            {"table": "marketGroups", "key": 1857, "typeID": SCULPTURE_MATERIAL, "scope": "item-dependency",
             "affectedSourceBlueprintTypeIDs": [20108, 21055],
             "reason": "Market group parent differs across builds.",
             "sourceDefinition": donor_market, "targetDefinition": current_market},
        ],
    }
    if build == 3767371:
        report["stage1Recipes"] = stage1_recipe_evidence(evidence, target, runtime)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=int, choices=(3712181, 3767371), default=3712181)
    parser.add_argument("--donor-root", type=Path, default=DONOR)
    parser.add_argument("--target-root", type=Path)
    args = parser.parse_args()
    require(os.name == "nt" and sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12)
            and struct.calcsize("P") == 8, "Run with Windows CPython 3.12 x64")
    target = args.target_root.resolve() if args.target_root else None
    report = certify(Evidence(), args.build, args.donor_root.resolve(), target)
    sys.stdout.buffer.write(canonical(report) + b"\n")


if __name__ == "__main__":
    main()

