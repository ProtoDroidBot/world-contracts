#!/usr/bin/env python3
"""Read-only independent validation of a Stillness seed with 3551616 geography.

Uses the standard library, never imports the seed builder or client modules,
and streams the large generated celestial array. This is an offline data
receipt; it does not claim a native client launch or gameplay acceptance.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import stat
import struct

TARGET = 3693609
SOURCE = 3551616
PROFILE = "3551616-fsd-for-3693609-v1"
ARCHIVE = "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512"
ARCHIVE_BY_BUILD = {
    TARGET: ARCHIVE,
    3712181: "d76a534b1a1f953ffe21aa078467f8ae1434ab29ef4efb5b7971b92065c3c228",
    3767371: "7c43d81db6d05c3f3984fda56c896195687716734cd875b9691bba09ea18afc4",
}
LOCAL_TEST_PASSWORD_HASH = "cbb469ea758d56880871dca6613c055b22e9fb60"


def require(value, message):
    if not value:
        raise ValueError(message)


def fingerprint(file):
    digest, size = hashlib.sha256(), 0
    with file.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
            size += len(block)
    return {"bytes": size, "sha256": digest.hexdigest()}


def read(file):
    return json.loads(file.read_text(encoding="utf-8"), parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Nonfinite JSON token: " + value)))


def no_redirect(path):
    for entry in (path, *path.parents):
        if entry.exists():
            info = entry.lstat()
            require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
                    f"Redirected input/output: {entry}")


def safe_file(root, relative):
    name = Path(relative)
    require(not name.is_absolute() and ".." not in name.parts and name.parts, "Unsafe receipt path: " + relative)
    file = root / name
    no_redirect(file)
    require(file.is_file() and file.resolve().is_relative_to(root.resolve()), "Missing/escaped file: " + relative)
    return file


def check_receipt(root, name, expected):
    actual = fingerprint(safe_file(root, name))
    require(actual["sha256"] == expected["sha256"] and actual["bytes"] == expected.get("bytes", expected.get("size")), "Receipt mismatch: " + name)
    return actual


def output_guard(report, inputs):
    no_redirect(report)
    for source in inputs:
        require(not report.resolve().is_relative_to(source.resolve()) and not source.resolve().is_relative_to(report.resolve()),
                "Report overlaps immutable input: " + str(source))
    if report.exists():
        require(report.stat().st_nlink == 1, "Report destination is hardlinked")


def jsonl(file):
    with file.open(encoding="utf-8") as stream:
        for line in stream:
            require(line.strip(), "Blank JSONL row: " + str(file))
            yield json.loads(line)


def keyed(file):
    result = {}
    for row in jsonl(file):
        require(row["_key"] not in result, "Duplicate source key")
        result[row["_key"]] = row
    return result


def table_rows(file, field):
    """Yield rows in a named top-level array without loading a >400MB string."""
    decoder = json.JSONDecoder()
    pattern = re.compile(r'"' + re.escape(field) + r'"\s*:\s*\[')
    with file.open(encoding="utf-8") as stream:
        buffer = ""
        while True:
            block = stream.read(1024 * 1024)
            require(block, "Missing table array: " + field)
            buffer += block
            match = pattern.search(buffer)
            if match:
                buffer = buffer[match.end():]
                break
            require(len(buffer) < 8 * 1024 * 1024, "Unbounded table header")
        end, cursor = False, 0
        while True:
            while cursor < len(buffer) and buffer[cursor] in " \r\n\t,":
                cursor += 1
            if cursor < len(buffer) and buffer[cursor] == "]":
                return
            try:
                row, offset = decoder.raw_decode(buffer, cursor)
            except json.JSONDecodeError:
                require(not end, "Incomplete generated table row")
                block = stream.read(1024 * 1024)
                end = not bool(block)
                buffer = buffer[cursor:] + block
                cursor = 0
                require(len(buffer) < 32 * 1024 * 1024, "Unbounded generated row")
                continue
            require(isinstance(row, dict), "Generated table row is not an object")
            yield row
            cursor = offset


def position(actual, expected, label):
    require(isinstance(actual, dict) and all(isinstance(actual.get(k), (float, int)) and math.isfinite(actual[k]) for k in ("x", "y", "z")), "Invalid position: " + label)
    # JSON.stringify may spell a large binary64 value as an integer decimal;
    # Python then creates an arbitrary-precision int. Compare the intended
    # binary64 values rather than Python's mixed int/float equality rule.
    require(all(struct.pack("<d", float(actual[k])) == struct.pack("<d", float(expected[k])) for k in ("x", "y", "z")), "Binary64 coordinate changed: " + label)


def world_index(world):
    systems = {row["id"]: row for row in world["systems"]}
    local, gates = {}, {}
    for system in systems.values():
        def add(row, parent, kind):
            require(row["id"] not in local, "Duplicate world celestial")
            local[row["id"]] = (row, system, parent, kind)
        for sun in [system["sun"], *system["companionSuns"]]:
            add(sun, None, "sun")
        for planet in system["planets"]:
            add(planet, planet["hostCelestialId"], "planet")
            for moon in planet["moons"]:
                add(moon, planet["id"], "moon")
            for point in planet["lagrangePoints"]:
                add(point, planet["id"], "lagrangePoint")
        for gate in system["stargates"]:
            require(gate["id"] not in gates, "Duplicate world gate")
            gates[gate["id"]] = (gate, system)
    return systems, local, gates, {row["id"]: row for row in world["stations"]}


def validate_celestials(rows, expected, types, groups, revision):
    seen, counts = set(), Counter()
    for row in rows:
        identity = row["itemID"]
        require(identity in expected and identity not in seen, "Unexpected/duplicate generated celestial")
        seen.add(identity)
        source, system, parent, kind = expected[identity]
        target = types[source["typeId"]]
        require(row["solarSystemID"] == system["id"] and row["orbitID"] == parent and row["typeID"] == source["typeId"], "Celestial identity/parent/type changed")
        require(row["groupID"] == target["groupID"] and row["categoryID"] == groups[target["groupID"]]["categoryID"], "Celestial target group/category changed")
        position(row["position"], source["position"], str(identity))
        require(row["radius"] == source.get("radiusM", target["radius"]), "Celestial radius changed")
        name = source.get("name") or system["name"] + " - Star" + (" " + str(source["companionIndex"] + 1) if "companionIndex" in source else "")
        require(row["itemName"] == name and row["explorationWorldRevision"] == revision, "Celestial name/revision changed")
        for field in ("celestialIndex", "orbitIndex", "pointIndex"):
            if field in source:
                require(row[field] == source[field], "Celestial ordinal changed")
        counts[kind] += 1
    require(seen == set(expected), "Generated celestial coverage differs")
    return dict(counts)


def validate_bootstrap(characters, items, accounts, valid_types, station, bootstrap):
    require(accounts.get("test", {}).get("id") == 1 and accounts["test"].get("passwordhash") == LOCAL_TEST_PASSWORD_HASH,
            "Local test/test account does not match the Stillness client password contract")
    for character_id, row in characters.items():
        require(all(row[key] == station["id"] for key in ("stationID", "homeStationID", "cloneStationID")) and row["solarSystemID"] == station["solarSystemID"], "Foreign bootstrap location")
        require(row["typeID"] in valid_types and row["shipTypeID"] in valid_types and row["factionID"] == row["empireID"] == bootstrap["factionID"] and row["schoolID"] == bootstrap["schoolID"], "Foreign/bootstrap default type or zero field")
        ship = items.get(str(row["shipID"]))
        require(ship is not None and ship["ownerID"] == int(character_id) and ship["typeID"] == row["shipTypeID"] == 670 and ship["categoryID"] == 6,
                "Bootstrap active ship does not reference its existing owned capsule")
    for row in items.values():
        require(row["typeID"] in valid_types and row["locationID"] == station["id"] and str(row["ownerID"]) in characters, "Foreign bootstrap item")


def verify(world_file, catalog, snapshot, generated, target=TARGET):
    archive = ARCHIVE_BY_BUILD[target]
    profile = f"3551616-fsd-for-{target}-v1"
    world_receipt = fingerprint(world_file)
    world, catalogs = read(world_file), read(catalog / "manifest.json")
    catalog_receipt = fingerprint(catalog / "manifest.json")
    snapshot_file, seed_file = snapshot / "composition-manifest.json", generated / "manifest.json"
    snapshot_receipt, seed_receipt = fingerprint(snapshot_file), fingerprint(seed_file)
    composition, seed = read(snapshot_file), read(seed_file)
    require(world["targetBuild"] == target and world["source"]["build"] == SOURCE and world["source"]["profile"] == profile, "World identity differs")
    require(catalogs["build"] == target and catalogs["archiveSHA256"] == archive and catalogs["format"] == "evejs-frontier-native-catalogs-v1", "Catalog identity differs")
    require(seed["build"] == target and seed["profile"] == "frontier" and seed["canonicalWorld"]["sourceBuild"] == SOURCE and seed["canonicalWorld"]["sourceProfile"] == profile, "Seed identity differs")
    require(seed["canonicalWorld"]["worldSHA256"] == composition["worldSHA256"] == world_receipt["sha256"], "World provenance differs")
    require(seed["canonicalWorld"]["baseRevision"] == composition["worldRevision"] == world["contentRevision"], "World revision differs")
    require(seed["targetCatalog"]["manifestSHA256"] == composition["catalogManifestSHA256"] == catalog_receipt["sha256"] == world["source"]["targetCatalogProof"]["manifestSHA256"], "Catalog binding differs")
    require(seed["composition"]["snapshotManifestSHA256"] == fingerprint(snapshot_file)["sha256"], "Snapshot manifest binding differs")
    require(composition["catalogFiles"] == catalogs["catalogFiles"], "Normalized catalog selection differs")
    for name, receipt in composition["files"].items():
        check_receipt(snapshot, name, receipt)
        if "rows" in receipt:
            require(sum(1 for _ in jsonl(snapshot / name)) == receipt["rows"], "Snapshot row count differs: " + name)
    for name in catalogs["catalogFiles"]:
        require("/" not in name and "\\" not in name and not re.match(r"^(map|npcStations|landscapeSites)", name), "Catalog injects geography")
        require(check_receipt(catalog, name, catalogs["outputs"][name]) == fingerprint(snapshot / name), "Snapshot catalog differs")
    declared = set(seed["dataFiles"])
    actual = {file.relative_to(generated / "data").as_posix() for file in (generated / "data").rglob("*") if file.is_file()}
    require(actual == declared, "Generated data inventory differs")
    for name, receipt in seed["dataFiles"].items():
        check_receipt(generated / "data", name, receipt)
    collision = seed["assets"]["collisionBundle"]
    require(collision["path"] == "assets/collision/bundle.collision" and collision["sourceBuild"] == target, "Generated collision asset identity differs")
    require(check_receipt(generated, collision["path"], collision) == check_receipt(catalog, catalogs["assets"]["collisionBundle"]["path"], catalogs["assets"]["collisionBundle"]), "Generated collision bytes differ from target")
    types, groups = keyed(snapshot / "types.jsonl"), keyed(snapshot / "groups.jsonl")
    systems, local, gates, stations = world_index(world)
    data = generated / "data"
    def tab(name):
        return read(data / name / "data.json")
    counts = validate_celestials(table_rows(data / "celestials/data.json", "celestials"), local, types, groups, world["contentRevision"])
    generated_systems = {row["solarSystemID"]: row for row in tab("solarSystems")["solarSystems"]}
    require(set(generated_systems) == set(systems), "System coverage differs")
    for identity, source in systems.items():
        row = generated_systems[identity]
        position(row["position"], source["center"], "system")
        require(row["radius"] == source["radiusM"] and row["solarSystemName"] == source["name"] and row["constellationID"] == source["constellationId"] and row["regionID"] == source["regionId"], "System geometry/hierarchy/name differs")
    generated_gates = {row["itemID"]: row for row in tab("stargates")["stargates"]}
    require(set(generated_gates) == set(gates), "Gate coverage differs")
    for identity, (source, system) in gates.items():
        row = generated_gates[identity]
        position(row["position"], source["position"], "gate")
        require(row["typeID"] == source["typeId"] and row["solarSystemID"] == system["id"] and row["radius"] == types[source["typeId"]]["radius"], "Gate type/radius/owner differs")
        require(row["destinationID"] == source["destinationGateId"] and row["destinationSolarSystemID"] == source["destinationSystemId"] and row["planetID"] == source.get("planetId") and row["lagrangePointID"] == source.get("lagrangePointId"), "Gate topology/parents differ")
        other = generated_gates[row["destinationID"]]
        require(other["destinationID"] == identity and other["solarSystemID"] == row["destinationSolarSystemID"], "Gate reciprocity differs")
    generated_stations = {row["stationID"]: row for row in tab("stations")["stations"]}
    require(set(generated_stations) == set(stations), "Station coverage differs")
    for identity, source in stations.items():
        row = generated_stations[identity]
        position(row["position"], source["position"], "station")
        require(row["radius"] == source["radius"] and row["interactionRadius"] == source["radius"] and row["solarSystemID"] == source["solarSystemID"] and row["orbitID"] == source["orbitID"] and row["stationTypeID"] == source["typeID"], "Station geometry/type/parent differs")
        require(row["itemName"] == row["stationName"] == source["name"] and row["rotation"] == source.get("rotation"), "Station name/rotation differs")
        parent, parent_system, _, _ = local[source["orbitID"]]
        require(row["orbitName"] == parent.get("name", parent_system["name"] + " - Star"), "Station parent label differs")
        require(all(row[key] is None for key in ("dockEntry", "dockPosition", "dockOrientation", "undockDirection", "undockPosition")), "Inherited station docking placement")
    empties = {"agentAuthority": "agentsByID", "dungeonAuthority": "templatesByID", "missionAuthority": "missionsByID", "explorationAuthority": "explorationSiteTemplatesByID",
               "explorationWormholeStatic": "systems", "asteroidTypesBySolarSystemID": "systems", "trigDrifterSpawnAuthority": "systemLists", "npcStartupRules": "startupRules",
               "capitalNpcAuthority": "entries", "stargateVisualOverrides": "byItemID", "mapTagsAuthority": "assets", "landscapeSites": "sites", "asteroidBelts": "belts"}
    for name, field in empties.items():
        require(not tab(name)[field], "Inherited world placement/authority: " + name)
    bootstrap = seed["bootstrap"]
    station = stations[min(stations)]
    require(bootstrap["stationID"] == station["id"] and bootstrap["solarSystemID"] == station["solarSystemID"], "Bootstrap did not select exact donor station")
    characters, items = tab("characters"), tab("items")
    valid_types = {row["typeID"] for row in tab("itemTypes")["types"]}
    require(valid_types == set(types) - {0}, "Generated type coverage differs from exact target")
    validate_bootstrap(characters, items, tab("accounts"), valid_types, station, bootstrap)
    for table in (tab("corporations"), tab("factions")):
        for row in table["records"].values():
            require(not row.get("stationID") or row["stationID"] in stations, "Foreign catalog station home activated")
            require(not row.get("solarSystemID") or row["solarSystemID"] in systems, "Foreign catalog system home activated")
    # Read the immutable binding files again after every table and asset check.
    require(fingerprint(world_file) == world_receipt and fingerprint(catalog / "manifest.json") == catalog_receipt, "Inputs changed during verification")
    require(fingerprint(snapshot_file) == snapshot_receipt and fingerprint(seed_file) == seed_receipt, "Composition/seed manifest changed during verification")
    return {"format": "evejs-frontier-seed-validation-v1", "sourceBuild": SOURCE, "targetBuild": target, "sourceProfile": profile,
            "worldRevision": world["contentRevision"], "world": world_receipt, "catalogManifest": catalog_receipt,
            "snapshotManifest": fingerprint(snapshot_file), "generatedManifest": fingerprint(seed_file),
            "verifiedSnapshotFiles": len(composition["files"]), "verifiedDataFiles": len(declared), "verifiedTargetCatalogTables": len(catalogs["catalogFiles"]),
            "collisionBundle": collision, "counts": {"regions": len(world["regions"]), "constellations": len(world["constellations"]), "systems": len(systems),
            "celestials": len(local), **counts, "gates": len(gates), "stations": len(stations), "targetTypes": len(valid_types), "bootstrapCharacters": len(characters), "bootstrapItems": len(items)},
            "validation": {"allDeclaredHashes": True, "allCelestialGeometryNamesParentsAndTargetTypes": True, "allGateTopologyAndPrecision": True,
            "allStationGeometryNamesParents": True, "freshBootstrapReferences": True, "activeShipPointers": True, "localTestCredentialContract": True, "emptyInheritedWorldAuthorities": True,
            "exactTargetCollisionBytes": True, "inputBindingsUnchanged": True, "nativeClientLaunch": False, "liveRuntimeActivation": False}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=int, choices=ARCHIVE_BY_BUILD, default=TARGET)
    for name in ("world", "catalog", "snapshot", "generated", "report"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    inputs = [args.world, args.catalog, args.snapshot, args.generated]
    output_guard(args.report, inputs)
    result = verify(args.world, args.catalog, args.snapshot, args.generated, args.build)
    output_guard(args.report, inputs)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"report": str(args.report), "counts": result["counts"], "verifiedDataFiles": result["verifiedDataFiles"]}), flush=True)


if __name__ == "__main__":
    main()
