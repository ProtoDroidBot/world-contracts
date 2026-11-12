#!/usr/bin/env python3
"""Independently verify the inactive 3551616 source import for port 3693609.

Uses only the standard library: no client modules or native loaders execute.
Reads every declared output and rechecks source receipts before/after. The
fixed-layout jump table is additionally decoded directly from source bytes.
"""

import argparse
from collections import Counter
from contextlib import closing
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import stat
import struct
import tempfile


ROOT = Path(__file__).resolve().parents[2]
MANIFEST = "frontier-donor-import-manifest.json"
SOURCE_EVIDENCE = ROOT / "docs/client-builds/Era6Cycle7x-Umb-3551616/evidence/stillness-3551616.json"
COMPARISON_EVIDENCE = ROOT / "docs/FRONTIER_BUILD_3551616_COMPARISON_EVIDENCE.json"
ARCHIVE_SHA256 = "77538f08bfa798fc87846606570dc09fd22d14a9781af3c6106758c78b4c1426"
FILE_PINS = {
    "stillness/code.ccp": ARCHIVE_SHA256,
    "stillness/start.ini": "b9ed1f899e9955624c29d9ae9ab3a7adb47a3a0d26ea617f4fe7fd258a2f7c2b",
    "stillness/resfileindex.txt": "af115d92359386334262bb6599198880f8114944aebdca63e67b3add245551e7",
    "index_stillness.txt": "0d780b89d6d0daa561c91273fd3dac8b4fdbd433b30d3e7c131ad1275be6dc1a",
}
EXPECTED_ROWS = {
    "fsd/regions.jsonl": 274, "fsd/constellations.jsonl": 2163,
    "fsd/systems.jsonl": 24026, "fsd/solarsystemcontent.jsonl": 24026,
    "fsd/jumps.jsonl": 3536, "sidecars/native/landscape.jsonl": 23846,
    "sidecars/native/ecosystem.jsonl": 35, "sidecars/native/dungeons.jsonl": 393,
    "sidecars/sqlite/celestials.jsonl": 448477, "sidecars/sqlite/npcStations.jsonl": 229,
    "native/types.jsonl": 32894, "native/typelist.jsonl": 433,
    "native/dogmaattributes.jsonl": 2792, "native/dogmaeffects.jsonl": 3049,
    "native/typedogma.jsonl": 15185, "native/spacecomponentsbytype.jsonl": 9179,
}
EXPECTED_GEOGRAPHY = {"regions": 274, "constellations": 2163, "systems": 24026,
                      "jumps": 3536, "primaryStars": 24026, "planets": 83130,
                      "stargates": 7072}


def require(value, message):
    if not value:
        raise ValueError(message)


def no_reparse(path):
    info = path.lstat()
    require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
            f"Redirected verification input/output: {path}")


def safe_file(root, relative):
    candidate = Path(relative)
    require(not candidate.is_absolute() and ".." not in candidate.parts and candidate.parts,
            f"Unsafe declared relative path: {relative}")
    output = root / candidate
    require(output.resolve().is_relative_to(root.resolve()), f"Declared path escapes root: {relative}")
    for path in (output, *output.parents):
        no_reparse(path)
    require(output.is_file(), f"Declared file missing: {relative}")
    return output


def fingerprint(path):
    hashes, size = {name: hashlib.new(name) for name in ("md5", "sha256")}, 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(block)
            for value in hashes.values():
                value.update(block)
    return {"bytes": size, **{key: value.hexdigest() for key, value in hashes.items()}}


def strict_json(value):
    def pairs(items):
        result = {}
        for key, item in items:
            require(key not in result, f"Duplicate JSON key: {key}")
            result[key] = item
        return result

    def invalid(value):
        raise ValueError(f"Nonstandard JSON numeric token: {value}")

    return json.loads(value, object_pairs_hook=pairs, parse_constant=invalid)


def rows(path):
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            require(line.strip(), f"Blank JSONL row: {path}:{number}")
            row = strict_json(line)
            require(isinstance(row, dict), f"JSONL row must be an object: {path}:{number}")
            yield row


def source_receipts(root, declared):
    saved = strict_json(SOURCE_EVIDENCE.read_text(encoding="utf-8"))["inventory"]
    comparison = strict_json(COMPARISON_EVIDENCE.read_text(encoding="utf-8"))
    require(set(FILE_PINS).issubset(declared["files"]), "Required exact donor file receipts missing")
    require(set(declared["resources"]) == set(saved["static"]), "Donor static receipt inventory differs from saved exact build")
    actual = {"files": {}, "resources": {}}
    with (root / "index_stillness.txt").open(encoding="utf-8-sig", newline="") as stream:
        app_index = {row[0].lower(): row for row in csv.reader(stream) if row}
    for relative, expected in declared["files"].items():
        observed = fingerprint(safe_file(root, relative))
        require(observed == expected, f"Donor file receipt differs: {relative}")
        if relative in FILE_PINS:
            require(observed["sha256"] == FILE_PINS[relative], f"Pinned exact donor identity differs: {relative}")
        if relative == "stillness/code.ccp":
            require(observed["sha256"] == ARCHIVE_SHA256, "Wrong donor archive")
        elif relative.startswith("stillness/bin64/"):
            logical = "app:/" + relative[len("stillness/"):].lower()
            indexed = app_index.get(logical)
            require(indexed is not None and observed["md5"] == indexed[2]
                    and observed["bytes"] == int(indexed[3]), f"Native/database receipt differs from launcher index: {relative}")
        else:
            basename = Path(relative).name
            known = saved["files"].get(basename)
            if known:
                require(observed == known, f"Donor file differs from saved source evidence: {relative}")
        actual["files"][relative] = observed
    require(actual["files"].get("stillness/bin64/staticdata/mapObjects.db", {}).get("sha256")
            == comparison["static"]["galaxy"]["sqlite"]["sha256"], "Wrong donor SQLite snapshot")
    for logical, expected in declared["resources"].items():
        known = saved["static"][logical]
        require(expected["cachePath"] == known["cachePath"], f"Donor cache mapping differs: {logical}")
        observed = fingerprint(safe_file(root / "ResFiles", expected["cachePath"]))
        require(observed == known["actual"], f"Donor payload differs from saved exact source: {logical}")
        require(all(expected[key] == observed[key] for key in observed), f"Donor payload receipt differs: {logical}")
        actual["resources"][logical] = {"cachePath": expected["cachePath"], **observed}
    return actual


def verify_outputs(artifact, declared):
    actual, tracked = {}, set()
    for directory, folders, files in os.walk(artifact, followlinks=False):
        for name in [*folders, *files]:
            no_reparse(Path(directory) / name)
        for name in files:
            relative = (Path(directory) / name).relative_to(artifact).as_posix()
            if relative != MANIFEST:
                tracked.add(relative)
    require(tracked == set(declared), "Import contains undeclared or missing output files")
    for relative, expected in sorted(declared.items()):
        path = safe_file(artifact, relative)
        observed = fingerprint(path)
        require(all(observed[key] == expected[key] for key in ("bytes", "sha256")), f"Output fingerprint differs: {relative}")
        if "md5" in expected:
            require(observed["md5"] == expected["md5"], f"Output MD5 differs: {relative}")
        if path.suffix == ".jsonl":
            count = sum(1 for _ in rows(path))
            require(expected.get("rows") == count, f"Declared JSONL row count differs: {relative}")
            if relative in EXPECTED_ROWS:
                require(count == EXPECTED_ROWS[relative], f"JSONL row count differs from saved exact donor evidence: {relative}")
            observed["rows"] = count
        elif path.suffix == ".json":
            strict_json(path.read_text(encoding="utf-8"))
        actual[relative] = observed
    require(set(EXPECTED_ROWS).issubset(actual), "Required source import outputs missing")
    return actual


def identifier(value, label, zero=False):
    require(isinstance(value, int) and not isinstance(value, bool)
            and (value >= 0 if zero else value > 0) and value <= 2**53 - 1,
            f"Invalid {label}: {value}")
    return value


def vector(value, label):
    data = [value.get(key) for key in "xyz"] if isinstance(value, dict) else value
    require(isinstance(data, list) and len(data) == 3
            and all(isinstance(item, (int, float)) and not isinstance(item, bool) and math.isfinite(item) for item in data),
            f"Missing/nonfinite geometry vector: {label}")
    return data


def table(path, identity):
    result = {}
    for row in rows(path):
        key = identifier(row["_key"], identity)
        require(key not in result and row.get(identity, key) == key, f"Duplicate or mismatched {identity}")
        result[key] = row
    return result


def fixed_jump_source(root, source):
    meta = source["resources"]["res:/staticdata/jumps.static"]
    path = safe_file(root / "ResFiles", meta["cachePath"])
    data = path.read_bytes()
    count, = struct.unpack_from("<I", data)
    require(count == 3536 and len(data) == 4 + count * 65, "Unexpected pinned donor jump layout")
    result = {}
    for values in struct.iter_unpack("<IIIIBdddddd", data[4:]):
        jid, gate, origin, destination, kind, *coordinates = values
        require(jid not in result, "Duplicate source jump identity")
        result[jid] = {"_key": jid, "jumpID": jid, "stargateID": gate,
                       "fromSystemID": origin, "toSystemID": destination, "jumpType": kind,
                       "fromCoordinate": coordinates[:3], "toCoordinate": coordinates[3:]}
    require(set(result) == set(range(3536)), "Unexpected exact donor jump IDs")
    return result


def verify_geography(artifact, root, source):
    regions = table(artifact / "fsd/regions.jsonl", "regionID")
    constellations = table(artifact / "fsd/constellations.jsonl", "constellationID")
    systems = table(artifact / "fsd/systems.jsonl", "solarSystemID")
    counts = Counter(regions=len(regions), constellations=len(constellations), systems=len(systems))
    objects, gates, seen, physical_types = {}, {}, set(), set()
    missing_geometry, missing_parents = Counter(), Counter()
    for key, row in regions.items():
        vector(row["center"], f"region {key}")
    for key, row in constellations.items():
        require(row["regionID"] in regions, f"Dangling region for constellation {key}")
        vector(row["center"], f"constellation {key}")
    for key, row in systems.items():
        require(row["constellationID"] in constellations
                and constellations[row["constellationID"]]["regionID"] == row["regionID"], f"Dangling/inconsistent system hierarchy: {key}")
        vector(row["center"], f"system {key}")

    def add(key, sid, kind, raw=None):
        key = identifier(int(key), kind)
        require(key not in objects and key not in systems and key not in constellations and key not in regions,
                f"Duplicate geography object: {kind}:{key}")
        objects[key] = (sid, kind)
        counts[kind] += 1
        if raw is not None:
            if "position" in raw:
                vector(raw["position"], f"{kind} {key}")
            else:
                missing_geometry[kind + ".position"] += 1
            if "radius" in raw:
                radius = raw["radius"]
                require(isinstance(radius, (int, float)) and not isinstance(radius, bool)
                        and math.isfinite(radius) and radius >= 0, f"Invalid source radius: {kind} {key}")
            else:
                missing_geometry[kind + ".radius"] += 1
            if "typeID" in raw:
                physical_types.add(identifier(raw["typeID"], f"{kind} type"))

    infinite_masses, stellar_fields, stellar_examples = [], Counter(), {}

    def scan_stellar_fields(value, path="content"):
        if isinstance(value, dict):
            for key, child in value.items():
                name = key.lower()
                child_path = path + "." + ("*" if key.isdigit() else key)
                if name in ("star", "sun") or any(token in name for token in ("secondarysun", "stellar", "companion")):
                    stellar_fields[child_path] += 1
                    if child is not None and child != {} and child != []:
                        stellar_fields[child_path + ":nonempty"] += 1
                    if child_path not in stellar_examples:
                        stellar_examples[child_path] = {"valueType": type(child).__name__}
                        if isinstance(child, dict):
                            stellar_examples[child_path]["keys"] = sorted(child)[:30]
                scan_stellar_fields(child, child_path)
        elif isinstance(value, list):
            for child in value:
                scan_stellar_fields(child, path + "[*]")

    for row in rows(artifact / "fsd/solarsystemcontent.jsonl"):
        scan_stellar_fields(row)
        sid = row["_key"]
        require(sid in systems and sid not in seen and row["solarSystemID"] == sid, "Invalid content system identity")
        seen.add(sid)
        require(vector(row["center"], "content center") == vector(systems[sid]["center"], "system center"), f"System center differs across FSD tables: {sid}")
        star = row["star"]
        add(star["id"], sid, "primaryStars", star)
        if star.get("statistics", {}).get("mass") == {"$float": "inf"}:
            infinite_masses.append(sid)
        stellar_ids = {star["id"]}
        for key, raw in row.get("stellarObjects", {}).items():
            if int(key) == star["id"]:
                require(raw == star, "Primary star alias differs from full stellar collection")
            else:
                add(key, sid, "companionStars", raw)
                stellar_ids.add(int(key))
        planets = row.get("planets", {})
        require(set(map(int, planets)) == set(systems[sid]["planetItemIDs"]), f"Planet catalog/content coverage differs: {sid}")
        points = {}
        for key, planet in planets.items():
            pid = int(key)
            add(pid, sid, "planets", planet)
            require(planet.get("solarSystemID", sid) == sid, "Planet belongs to another system")
            for field in ("solarSystemID", "hostCelestialID"):
                if field not in planet:
                    missing_parents["planets." + field] += 1
            if planet.get("hostCelestialID"):
                require(planet["hostCelestialID"] in stellar_ids, "Planet host is not an authored local star")
            for key, moon in planet.get("moons", {}).items():
                add(key, sid, "moons", moon)
                require(moon.get("orbitID", pid) == pid and moon.get("solarSystemID", sid) == sid, "Moon parent differs from FSD hierarchy")
                for field in ("orbitID", "solarSystemID"):
                    if field not in moon:
                        missing_parents["moons." + field] += 1
            for key, position in planet.get("lagrangePoints", {}).items():
                add(key, sid, "lagrangePoints")
                vector(position, "Lagrange position")
                points[int(key)] = pid
            for host_id, host in [(pid, planet), *[(int(key), value) for key, value in planet.get("moons", {}).items()]]:
                for key, station in host.get("npcStations", {}).items():
                    add(key, sid, "stations", station)
                    require(station.get("solarSystemID", sid) == sid and station.get("orbitID", host_id) == host_id,
                            "Station parent differs from FSD hierarchy")
                    for field in ("orbitID", "solarSystemID"):
                        if field not in station:
                            missing_parents["stations." + field] += 1
        for key, gate in row.get("stargates", {}).items():
            gid = int(key)
            add(gid, sid, "stargates", gate)
            if gate.get("planetID"):
                require(str(gate["planetID"]) in planets, "Gate parent planet is absent")
            if gate.get("lagrangePoint"):
                require(points.get(gate["lagrangePoint"]) == gate.get("planetID"), "Gate Lagrange ownership differs")
            gates[gid] = (sid, identifier(gate["destination"], "gate destination"))
    require(seen == set(systems), "FSD content system coverage differs")
    require(sorted(infinite_masses) == [30000001, 30000002, 30000003], "Source infinity metadata was lost or changed")
    for gid, (sid, destination) in gates.items():
        require(destination in gates and gates[destination][1] == gid and gates[destination][0] != sid,
                f"Dangling or nonreciprocal gate: {gid}")
    source_jumps = fixed_jump_source(root, source)
    decoded_jumps = {}
    edges = set()
    for jump in rows(artifact / "fsd/jumps.jsonl"):
        jid = identifier(jump["_key"], "jump", zero=True)
        require(jid not in decoded_jumps, "Duplicate imported jump")
        expected = source_jumps.get(jid)
        require(expected is not None and jump == expected, f"Imported jump differs from independently decoded source bytes: {jid}")
        decoded_jumps[jid] = jump
        a, b = jump["fromSystemID"], jump["toSystemID"]
        require(a in systems and b in systems and a != b, "Jump endpoints are absent")
        gate = gates.get(jump["stargateID"])
        require(gate is not None and gate[0] == a and gates[gate[1]][0] == b, "Jump/gate topology differs")
        require(vector(jump["fromCoordinate"], "jump source") == vector(systems[a]["center"], "source system center")
                and vector(jump["toCoordinate"], "jump destination") == vector(systems[b]["center"], "destination system center"),
                "Jump coordinate differs from authored system center")
        edges.add(tuple(sorted((a, b))))
    require(set(decoded_jumps) == set(source_jumps), "Imported jump coverage differs")
    gate_edges = {tuple(sorted((sid, gates[destination][0]))) for sid, destination in gates.values()}
    require(edges == gate_edges, "Gate/jump graph coverage differs")
    counts["jumps"] = len(decoded_jumps)
    for sid, row in systems.items():
        neighbours = [item["solarSystemID"] for item in row.get("neighbours", [])]
        require(len(neighbours) == len(set(neighbours)), "Duplicate system neighbour")
        for other in neighbours:
            require(other in systems and tuple(sorted((sid, other))) in edges, "Neighbour has no authored jump")
    location_counts = Counter(rows=0, unknownSystemReferences=0, matchingObjectOwners=0,
                              conflictingObjectOwners=0, entriesOutsideExportedObjects=0)
    location_keys = set()
    for row in rows(artifact / "sidecars/locationcache.jsonl"):
        require(row["_key"] not in location_keys, "Duplicate quarantined location-cache identity")
        location_keys.add(row["_key"])
        if row["_value"] not in systems:
            location_counts["unknownSystemReferences"] += 1
        owner = objects.get(row["_key"])
        if owner is None:
            location_counts["entriesOutsideExportedObjects"] += 1
        elif owner[0] != row["_value"]:
            location_counts["conflictingObjectOwners"] += 1
        else:
            location_counts["matchingObjectOwners"] += 1
        location_counts["rows"] += 1
    source_type_ids = {row["_key"] for row in rows(artifact / "native/types.jsonl")}
    require(physical_types.issubset(source_type_ids), "Authoritative FSD objects reference absent donor type IDs")
    for kind, expected in EXPECTED_GEOGRAPHY.items():
        require(counts[kind] == expected, f"Geography count differs from saved exact donor evidence: {kind}")
    return {"counts": dict(sorted(counts.items())), "allCoreReferencesValidated": True,
            "sourceTypeReferencesValidated": True, "independentBinaryJumpRecords": len(decoded_jumps),
            "sourcePositiveInfinityMassSystems": sorted(infinite_masses),
            "stellarFieldOccurrences": dict(sorted(stellar_fields.items())),
            "stellarFieldShapes": dict(sorted(stellar_examples.items())),
            "fullStellarPopulationAccepted": False,
            "geometryComplete": not missing_geometry and not missing_parents,
            "renderableWorldAccepted": False,
            "missingAuthoredGeometry": dict(sorted(missing_geometry.items())),
            "missingParentMetadata": dict(sorted(missing_parents.items())),
            "quarantinedLocationCacheDiagnostics": dict(sorted(location_counts.items()))}


def normalize_sqlite(value):
    if isinstance(value, float) and not math.isfinite(value):
        return {"$float": "nan" if math.isnan(value) else "inf" if value > 0 else "-inf"}
    if isinstance(value, bytes):
        return {"$bytes": value.hex()}
    return value


def verify_sqlite(artifact, root):
    database = root / "stillness/bin64/staticdata/mapObjects.db"
    counts = {}
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as connection:
        connection.execute("PRAGMA query_only=ON")
        connection.row_factory = sqlite3.Row
        schema = [dict(row) for row in connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name")]
        require(strict_json((artifact / "sidecars/sqlite/schema.json").read_text(encoding="utf-8")) == schema, "SQLite schema sidecar differs")
        for table_name in ("celestials", "npcStations"):
            primary = "celestialID" if table_name == "celestials" else "stationID"
            source = iter(connection.execute(f'SELECT * FROM "{table_name}" ORDER BY "{primary}"'))
            count = 0
            for exported in rows(artifact / f"sidecars/sqlite/{table_name}.jsonl"):
                record = next(source, None)
                require(record is not None and exported == {key: normalize_sqlite(value) for key, value in dict(record).items()},
                        f"SQLite sidecar changed original row: {table_name}:{count}")
                count += 1
            require(next(source, None) is None, f"SQLite sidecar is incomplete: {table_name}")
            counts[table_name] = count
    require(counts == {"celestials": 448477, "npcStations": 229}, "Wrong SQLite source counts")
    return {"counts": counts, "everyColumnAndRowCompared": True, "joinedToFsd": False}


def verify(root, artifact):
    root, artifact = root.resolve(), artifact.resolve()
    if root.name.lower() == "stillness":
        root = root.parent
    manifest_path = safe_file(artifact, MANIFEST)
    manifest = strict_json(manifest_path.read_text(encoding="utf-8"))
    require(manifest.get("format") == "evejs-frontier-donor-import-v1"
            and manifest.get("sourceBuild") == 3551616 and manifest.get("targetBuild") == 3693609
            and manifest.get("activeRuntime") is False, "Wrong donor import identity or runtime activation")
    require(manifest["source"]["before"] == manifest["source"]["after"], "Importer recorded changed source receipts")
    before = source_receipts(root, manifest["source"]["before"])
    outputs = verify_outputs(artifact, manifest["outputs"])
    geography = verify_geography(artifact, root, before)
    require(geography["counts"] == manifest["geographyValidation"]["counts"], "Declared geography counts differ from independent validation")
    for key in ("geometryComplete", "renderableWorldAccepted", "missingAuthoredGeometry", "missingParentMetadata"):
        require(geography[key] == manifest["geographyValidation"][key], f"Declared geography claim differs: {key}")
    require(geography["quarantinedLocationCacheDiagnostics"] == manifest["geographyValidation"]["locationCacheDiagnostics"]["counts"],
            "Quarantined location-cache diagnostics differ")
    sqlite = verify_sqlite(artifact, root)
    composition = manifest["composition"]
    require(composition.get("sqlitePlanetIDJoins") is False and composition.get("landscapeActivation") is False
            and set(composition.get("quarantined", [])) == {"sidecars/sqlite", "sidecars/native", "sidecars/legacy-fsdbinary", "sidecars/locationcache.jsonl"},
            "Unsafe donor composition claims")
    for name in ("regions", "constellations", "solarsystems", "planets", "moons", "stargates", "npcstations"):
        relative = f"sidecars/legacy-fsdbinary/{name}.fsdbinary"
        resource = before["resources"][f"res:/staticdata/{name}.fsdbinary"]
        require(outputs[relative]["sha256"] == resource["sha256"], "Legacy sidecar differs from original source bytes")
    require(before == source_receipts(root, manifest["source"]["after"]), "Donor changed during independent verification")
    aggregate = hashlib.sha256(json.dumps(outputs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"format": "evejs-frontier-donor-verification-v1", "sourceBuild": 3551616, "targetBuild": 3693609,
            "status": "pass", "activeRuntime": False, "clientModulesExecuted": False,
            "sourcePreserved": True, "sourceFilesVerified": len(before["files"]), "staticPayloadsVerified": len(before["resources"]),
            "manifestSha256": fingerprint(manifest_path)["sha256"], "outputFilesVerified": len(outputs),
            "outputJsonlRowsVerified": sum(value.get("rows", 0) for value in outputs.values()),
            "outputReceiptsSha256": aggregate, "geography": geography, "sqliteSidecars": sqlite,
            "quarantinedNativeRows": {name: outputs[f"sidecars/native/{name}.jsonl"]["rows"] for name in ("landscape", "ecosystem", "dungeons")},
            "legacyRawSidecarsVerified": 7,
            "scope": "Complete source import receipts and core FSD references; 3693609 catalog crosswalk, runtime world, client decoding and native gameplay remain unaccepted."}


def report_path(report, root, artifact):
    source = root.parent if root.name.lower() == "stillness" else root
    output = report.absolute()
    require(not output.resolve().is_relative_to(source.resolve())
            and not output.resolve().is_relative_to(artifact.resolve()), "Report must be outside donor and imported artifact")
    for path in (output, *output.parents):
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        no_reparse(path)
    if output.exists():
        require(output.is_file() and output.stat().st_nlink == 1, "Report must be a regular unshared file")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-root", type=Path, required=True)
    parser.add_argument("--import", dest="artifact", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    output = report_path(args.report, args.client_root, args.artifact)
    result = verify(args.client_root, args.artifact)
    output = report_path(output, args.client_root, args.artifact)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=output.parent,
                                     prefix=".donor-validation-", suffix=".tmp", delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    try:
        report_path(output, args.client_root, args.artifact)
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
