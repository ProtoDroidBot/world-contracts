"""Compare all Stillness 3712181 ship Dogma rows with the offline target seed."""

import argparse
import csv
import hashlib
import io
import json
from collections import Counter
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
BUILD = 3712181
RETAIL_ARCHIVE_SHA = "d76a534b1a1f953ffe21aa078467f8ae1434ab29ef4efb5b7971b92065c3c228"
RETAIL_INDEX_SHA = "f67c0390847c1136a4ffa153d388d763985d4c2a1fffceb33aa0e6f11f3842b8"
CONVERSION_DATA = REPO / "server/src/services/frontier/data"
SLOT_ATTRIBUTES = {"high": 14, "medium": 13, "low": 12, "turret": 102, "launcher": 101, "engine": 5652, "rig": 1137}
LAUNCHER_FITTED_EFFECT = 40
RECEIVER = 95303
REPAIRER = 95316


def verify_hash(data, expected, label):
    digest = hashlib.sha256(data).hexdigest()
    if digest != expected:
        raise ValueError(f"Unexpected SHA-256 for {label}: {digest}")
    return digest


class Sources:
    def __init__(self, catalog_dir, seed_dir, client_root):
        self.catalog_dir = catalog_dir
        self.seed_dir = seed_dir
        self.client_root = client_root
        self.hashes = {}
        source_manifest = (catalog_dir / "manifest.json").read_bytes()
        self.catalog_manifest = json.loads(source_manifest)
        self.seed_manifest = json.loads((seed_dir / "manifest.json").read_bytes())
        target = self.seed_manifest["targetCatalog"]
        if (self.seed_manifest["build"] != BUILD or target["build"] != BUILD or self.catalog_manifest["build"] != BUILD
                or target["archiveSHA256"] != RETAIL_ARCHIVE_SHA
                or self.catalog_manifest["archiveSHA256"] != RETAIL_ARCHIVE_SHA):
            raise ValueError(f"Expected exact Stillness {BUILD} source and target seed manifests")
        self.hashes["catalog/manifest.json"] = verify_hash(source_manifest, target["manifestSHA256"], "catalog manifest")
        archive = client_root / "stillness/code.ccp"
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != RETAIL_ARCHIVE_SHA:
            raise ValueError(f"Unexpected SHA-256 for {archive}: {digest}")
        self.hashes["exactClient/code.ccp"] = digest
        resource_index = client_root / "stillness/resfileindex.txt"
        index_bytes = resource_index.read_bytes()
        self.hashes["exactClient/resfileindex.txt"] = verify_hash(index_bytes, RETAIL_INDEX_SHA, resource_index)
        self.resources = {row[0].casefold(): row[1:4] for row in csv.reader(io.StringIO(index_bytes.decode("utf-8-sig")))}

    def catalog(self, name):
        filename = name + ".jsonl"
        data = (self.catalog_dir / filename).read_bytes()
        entry = self.catalog_manifest["outputs"][filename]
        self.hashes[f"catalog/{filename}"] = verify_hash(data, entry["sha256"], filename)
        rows = {row["_key"]: row for row in map(json.loads, data.splitlines())}
        if len(rows) != entry["rows"]:
            raise ValueError(f"Unexpected row count in {filename}")
        return rows

    def seed(self, name):
        filename = name + "/data.json"
        data = (self.seed_dir / "data" / filename).read_bytes()
        self.hashes[f"seed/{filename}"] = verify_hash(data, self.seed_manifest["dataFiles"][filename]["sha256"], filename)
        return json.loads(data)

    def conversion(self, name):
        filename = name + ".json"
        data = (CONVERSION_DATA / filename).read_bytes()
        self.hashes[f"conversion/{filename}"] = hashlib.sha256(data).hexdigest()
        row = json.loads(data)
        if row["build"] != BUILD:
            raise ValueError(f"Unexpected conversion build in {filename}")
        return row

    def graphics_asset(self, graphic):
        virtual = graphic.get("graphicFile")
        if virtual:
            virtual = virtual.removesuffix(".red") + ".black" if virtual.endswith(".red") else virtual
        elif "sofHullName" in graphic:
            virtual = f"res:/dx9/model/spaceobjectfactory/hulls/{graphic['sofHullName']}.black"
        if not virtual or virtual.casefold() not in self.resources:
            return {"status": "not-indexed", "virtualPath": virtual}
        cache_path, md5, size = self.resources[virtual.casefold()]
        path = Path(cache_path)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(f"Unsafe resource index path for {virtual}")
        data = (self.client_root / "ResFiles" / path).read_bytes()
        if len(data) != int(size) or hashlib.md5(data).hexdigest() != md5:
            raise ValueError(f"Resource differs from exact target index: {virtual}")
        return {"status": "cache-verified", "virtualPath": virtual, "sha256": hashlib.sha256(data).hexdigest()}


def compare_attributes(authored, generated):
    return {
        "missing": sorted(authored.keys() - generated.keys(), key=int),
        "added": sorted(generated.keys() - authored.keys(), key=int),
        "changed": {key: {"authored": authored[key], "seed": generated[key]}
                    for key in sorted(authored.keys() & generated.keys(), key=int) if authored[key] != generated[key]},
    }


def audit_type(type_id, scope, types, dogma, generated_types, ship_dogma=None):
    row = types[type_id]
    retail = dogma.get(type_id)
    generated = generated_types.get(str(type_id))
    attributes = {str(attribute["attributeID"]): attribute["value"] for attribute in (retail or {}).get("dogmaAttributes", [])}
    if retail and len(retail["dogmaAttributes"]) != len(attributes):
        raise ValueError(f"Duplicate authored attribute on type {type_id}")
    effects = [{"effectID": e["effectID"], "isDefault": e.get("isDefault", 0)} for e in (retail or {}).get("dogmaEffects", [])]
    result = {
        "scope": scope,
        "name": row.get("name", {}).get("en") or f"Type {type_id}",
        "retailPublished": row["published"],
        "groupID": row["groupID"],
        "graphicID": row.get("graphicID"),
        "sourceTypeFields": {key: row[key] for key in ("mass", "radius", "capacity", "volume") if key in row},
        "dogmaRowPresent": {"source": retail is not None, "seed": generated is not None},
        "authoredAttributes": attributes,
        "typeDogmaDelta": compare_attributes(attributes, (generated or {}).get("attributes", {})),
        "authoredEffects": effects,
        "effectAssignmentsEqual": (generated or {}).get("effectEntries", []) == effects
        and (generated or {}).get("effects", []) == [effect["effectID"] for effect in effects],
    }
    if not result["effectAssignmentsEqual"]:
        result["seedEffects"] = (generated or {}).get("effectEntries", [])
    if ship_dogma is not None:
        result["shipDogmaDelta"] = compare_attributes(attributes, ship_dogma[str(type_id)]["attributes"])
    return result


def fitted_types(template):
    for module in template["interior_modules"]:
        yield module["type_id"]
        for point in module["hardpoints"]:
            if "exterior_type_id" in point:
                yield point["exterior_type_id"]


def summarize(rows):
    attributes = Counter(key for row in rows.values() for key in row["authoredAttributes"])
    effects = Counter(effect["effectID"] for row in rows.values() for effect in row["authoredEffects"])
    return {
        "typeCount": len(rows),
        "cohorts": dict(sorted(Counter(row["scope"] for row in rows.values()).items())),
        "authoredAttributeAssignments": attributes.total(),
        "distinctAuthoredAttributes": len(attributes),
        "explicitAuthoredZeroes": sum(v == 0 for row in rows.values() for v in row["authoredAttributes"].values()),
        "authoredEffectAssignments": effects.total(),
        "distinctAuthoredEffects": len(effects),
        "typesWithEffects": sum(bool(row["authoredEffects"]) for row in rows.values()),
        "missingSourceTypeDogma": [key for key, row in rows.items() if not row["dogmaRowPresent"]["source"]],
        "typesWithTypeDogmaDelta": [key for key, row in rows.items() if any(row["typeDogmaDelta"].values())],
        "typesWithShipDogmaDelta": [key for key, row in rows.items() if any(row.get("shipDogmaDelta", {}).values())],
        "typesWithEffectAssignmentDelta": [key for key, row in rows.items() if not row["effectAssignmentsEqual"]],
    }


def audit(sources):
    types = sources.catalog("types")
    groups = sources.catalog("groups")
    graphics = sources.catalog("graphics")
    dogma = sources.catalog("typeDogma")
    attributes = sources.catalog("dogmaAttributes")
    effects = sources.catalog("dogmaEffects")
    native_templates = sources.catalog("creationTemplates")
    native_modules = sources.catalog("creationModules")
    seed_dogma = sources.seed("typeDogma")
    seed_ship_dogma = sources.seed("shipDogmaAttributes")["shipAttributesByTypeID"]
    seed_ship_types = {row["typeID"]: row for row in sources.seed("shipTypes")["ships"]}
    seed_movement = {row["typeID"]: row for row in sources.seed("movementAttributes")["attributes"]}
    reflex = sources.conversion("reflexCreation3712181")
    published = {int(key): row for key, row in sources.conversion("legacyShipCreations3712181")["ships"].items()}
    published[reflex["template"]["_key"]] = reflex
    unpublished_data = sources.conversion("unpublishedLegacyShipCreations3712181")
    unpublished = {int(key): row for key, row in unpublished_data["ships"].items()}
    excluded = {int(key): row for key, row in unpublished_data["excluded"].items()}
    module_mappings = sources.conversion("legacyCreationBoxes3712181")
    cohorts = {"published-converted": published, "unpublished-converted": unpublished,
               "unpublished-excluded": excluded, "native-creation": native_templates}
    ship_scopes = {type_id: scope for scope, rows in cohorts.items() for type_id in rows}
    source_ship_types = {type_id for type_id, row in types.items() if groups[row["groupID"]]["categoryID"] == 6}
    if (sum(map(len, cohorts.values())) != len(ship_scopes) or set(ship_scopes) != source_ship_types
            or set(ship_scopes) != set(seed_ship_types) or set(ship_scopes) != set(map(int, seed_ship_dogma))):
        raise ValueError("Ship cohorts do not partition exact source and generated category 6 types")
    generated_types = seed_dogma["typesByTypeID"]
    ships = {key: audit_type(key, scope, types, dogma, generated_types, seed_ship_dogma) for key, scope in sorted(ship_scopes.items())}
    stock = Counter()
    for key, row in {**published, **unpublished}.items():
        fit = Counter(fitted_types(row["template"]))
        stock.update(fit)
        slots = {name: ships[key]["authoredAttributes"].get(str(attr)) for name, attr in SLOT_ATTRIBUTES.items()}
        layout = row["legacyLayout"]
        ships[key].update(authoredLegacySlots=slots, layoutLegacyLimits=layout["limits"], nativeWeaponReceivers=fit[RECEIVER],
                          repairerReserve=bool(layout.get("repairerPlacement")), stockModules=dict(sorted(fit.items())))
    stock.setdefault(REPAIRER, 0)
    for key, row in ships.items():
        row["seedShipTypeFields"] = {field: seed_ship_types[key].get(field) for field in row["sourceTypeFields"]}
        row["seedMovementProjection"] = seed_movement.get(key)
        if key in excluded:
            row["exclusion"] = excluded[key]
    module_scopes = {**dict.fromkeys(module_mappings["legacy_box_type_ids"], "legacy-interior-box"),
                     **dict.fromkeys(module_mappings["legacy_turret_type_ids"], "legacy-exterior-turret"),
                     **dict.fromkeys(stock, "native-stock-or-repairer")}
    modules = {key: audit_type(key, scope, types, dogma, generated_types) for key, scope in sorted(module_scopes.items())}
    retail_fits = {key: set(fitted_types(row)) for key, row in native_templates.items()}
    for key, count in stock.items():
        modules[key].update(stockFitCount=count, nativeCreationModule=native_modules[key],
                            nativeTemplatesUsingType=[type_id for type_id, fit in retail_fits.items() if key in fit],
                            clientAsset=sources.graphics_asset(graphics[types[key]["graphicID"]]))
    for key in module_mappings["legacy_turret_type_ids"]:
        modules[key]["clientAsset"] = sources.graphics_asset(graphics.get(types[key].get("graphicID"), {}))
    for key in module_mappings["legacy_box_type_ids"]:
        if any(effect["effectID"] == LAUNCHER_FITTED_EFFECT for effect in modules[key]["authoredEffects"]):
            modules[key]["originalLauncherAsset"] = sources.graphics_asset(graphics.get(types[key].get("graphicID"), {}))
    keys = {int(key) for row in [*ships.values(), *modules.values()] for key in row["authoredAttributes"]}
    fx_keys = {effect["effectID"] for row in [*ships.values(), *modules.values()] for effect in row["authoredEffects"]}
    definitions = {key: {"name": attributes[key]["name"], "authoredDefault": attributes[key].get("defaultValue"),
                         "seedDefault": seed_dogma["attributeTypesByID"][str(key)]["defaultValue"]} for key in sorted(keys)}
    effect_definitions = {key: {"authored": effects[key], "seed": seed_dogma["effectTypesByID"][str(key)]} for key in sorted(fx_keys)}
    return {
        "build": BUILD,
        "scope": "Static input evidence. Absent attribute keys remain absent. Definition defaults and movement projections are separate from type values. This report does not measure effective fitted Dogma or native rendering.",
        "sourceHashes": sources.hashes,
        "summary": {"ships": summarize(ships), "modules": summarize(modules)},
        "attributeDefinitions": definitions,
        "effectDefinitions": effect_definitions,
        "ships": ships,
        "modules": modules,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=REPO / "_local/frontier-catalogs/3712181")
    parser.add_argument("--seed", type=Path, default=REPO / "_local/frontier-gameStore/3712181")
    parser.add_argument("--client", type=Path, default=REPO / "clientbuilds/EF-3712181/EVE Frontier")
    parser.add_argument("--out", type=Path, default=REPO / "_local/legacy-ship-dogma-parity-3712181/source-audit.json")
    args = parser.parse_args()
    report = audit(Sources(args.catalog, args.seed, args.client))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Audited {len(report['ships'])} ship and {len(report['modules'])} module types: {args.out}")


if __name__ == "__main__":
    main()
