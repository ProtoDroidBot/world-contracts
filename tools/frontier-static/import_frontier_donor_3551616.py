#!/usr/bin/env python3
"""Import exact 3551616 source geography without joining incompatible ID spaces."""
from __future__ import annotations

import argparse
from collections import Counter
import configparser
import csv
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import struct
import sys
import tempfile
import types
import uuid
from urllib.parse import quote

FORMAT = "evejs-frontier-donor-import-v1"
BUILD, TARGET = 3551616, 3693609
PINS = {
    "stillness/code.ccp": "77538f08bfa798fc87846606570dc09fd22d14a9781af3c6106758c78b4c1426",
    "stillness/start.ini": "b9ed1f899e9955624c29d9ae9ab3a7adb47a3a0d26ea617f4fe7fd258a2f7c2b",
    "stillness/resfileindex.txt": "af115d92359386334262bb6599198880f8114944aebdca63e67b3add245551e7",
    "index_stillness.txt": "0d780b89d6d0daa561c91273fd3dac8b4fdbd433b30d3e7c131ad1275be6dc1a",
}
FSD = ("regions", "constellations", "systems", "solarsystemcontent", "jumps", "locationcache")
SCHEMAS = ("regions", "constellations", "systems", "jumps")
LEGACY = ("regions", "constellations", "solarsystems", "planets", "moons", "stargates", "npcstations")
NATIVE = {
    "landscape": "landscapeLoader", "ecosystem": "ecosystemLoader", "dungeons": "dungeonsLoader",
    "agenttypes": "agentTypesLoader", "bloodlines": "bloodlinesLoader", "categories": "categoriesLoader",
    "creation_hardpoint_types": "creation_hardpoint_typesLoader", "creation_modules": "creation_modulesLoader",
    "creation_parts": "creation_partsLoader", "creation_templates": "creation_templatesLoader",
    "dogmaattributes": "dogmaAttributesLoader", "dogmaeffects": "dogmaEffectsLoader", "factions": "factionsLoader",
    "groups": "groupsLoader", "npccharacters": "npcCharactersLoader", "npccorporations": "npcCorporationsLoader",
    "races": "racesLoader", "spacecomponentsbytype": "spaceComponentsByTypeLoader",
    "stationoperations": "stationOperationsLoader", "typedogma": "typeDogmaLoader",
    "typelist": "typeListLoader", "typematerials": "typeMaterialsLoader", "types": "typesLoader",
}


def fingerprint(path):
    hashes = {name: hashlib.new(name) for name in ("md5", "sha256")}
    size = 0
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(block)
            for value in hashes.values():
                value.update(block)
    return {"bytes": size, **{name: value.hexdigest() for name, value in hashes.items()}}


def normalize(value, nonfinite=None, path="", depth=0):
    """Preserve complete public data, explicitly tagging nonfinite metadata."""
    if depth > 100:
        raise ValueError("Decoded data exceeds nesting limit")
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        tag = "nan" if math.isnan(value) else "inf" if value > 0 else "-inf"
        if nonfinite is not None:
            nonfinite[path] += 1
        return {"$float": tag}
    if isinstance(value, bytes):
        return {"$bytes": value.hex()}
    child = lambda item, name: normalize(item, nonfinite, path + "." + str(name), depth + 1)
    if type(value).__name__ == "VectorLoader" and hasattr(value, "data"):
        return [child(float(item), index) for index, item in enumerate(value.data)]
    if callable(getattr(value, "keys", None)):
        result = {}
        for key in value.keys():
            if isinstance(key, bool) or not isinstance(key, (str, int)) or str(key) in result:
                raise ValueError("Unsupported or colliding decoded mapping key")
            result[str(key)] = child(value[key], key)
        return result
    if isinstance(value, (set, frozenset)):
        items = [child(item, "set") for item in value]
        return {"$frozenset" if isinstance(value, frozenset) else "$set": sorted(items, key=canonical)}
    if isinstance(value, (list, tuple)) or (hasattr(value, "__iter__") and hasattr(value, "__len__")):
        return [child(item, index) for index, item in enumerate(value)]
    result = {}
    for name in dir(value):
        if not name.startswith("_"):
            item = getattr(value, name)  # Unreadable public fields are fatal.
            if not callable(item):
                result[name] = child(item, name)
    if result or type(value).__module__.endswith("Loader"):
        return result
    raise TypeError(f"Unsupported decoded value: {type(value)}")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical(value) + "\n", encoding="utf-8", newline="\n")


def write_rows(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(canonical(row) + "\n")
            count += 1
    return {"rows": count, **fingerprint(path)}


def index_rows(path, app=False):
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.reader(stream):
            if not row:
                continue
            if len(row) != (6 if app else 5) or row[0].lower() in result:
                raise ValueError(f"Malformed or duplicate index entry in {path}")
            if not row[0].startswith("app:/" if app else "res:/"):
                raise ValueError("Unexpected logical path in donor index")
            if any(not value.isdecimal() for value in row[3:]) or len(row[2]) != 32 or any(c not in "0123456789abcdef" for c in row[2].lower()):
                raise ValueError("Invalid size, mode or MD5 in donor index")
            result[row[0].lower()] = row
    return result


def verify_resource(root, row):
    cache = (root / "ResFiles").resolve()
    physical = (cache / row[1]).resolve()
    if not physical.is_relative_to(cache):
        raise ValueError("Indexed resource escapes the donor cache")
    receipt = fingerprint(physical)
    if receipt["bytes"] != int(row[3]) or receipt["md5"] != row[2].lower():
        raise ValueError(f"Indexed donor size/hash mismatch: {row[0]}")
    return physical, {"cachePath": row[1], **receipt}


def source_receipts(root):
    ini = configparser.ConfigParser()
    ini.read(root / "stillness/start.ini", encoding="utf-8-sig")
    expected = {"build": str(BUILD), "sync": str(BUILD), "appname": "FRONTIER", "version": "20.04",
                "branch": "//frontier/2026-px-events", "codename": "2026-px-events", "region": "ccp"}
    if any(ini.get("main", key, fallback=None) != value for key, value in expected.items()):
        raise ValueError("Requires exact Stillness 3551616 //frontier/2026-px-events identity")
    files = {}
    for name, digest in PINS.items():
        files[name] = fingerprint(root / name)
        if files[name]["sha256"] != digest:
            raise ValueError(f"Pinned donor fingerprint differs: {name}")
    static_index = index_rows(root / "stillness/resfileindex.txt")
    app_index = index_rows(root / "index_stillness.txt", app=True)
    resources, paths = {}, {}
    for logical, row in static_index.items():
        if logical.startswith("res:/staticdata/"):
            paths[logical], resources[logical] = verify_resource(root, row)
    required = [f"res:/staticdata/{table}.static" for table in FSD]
    required += [f"res:/staticdata/{table}.schema" for table in SCHEMAS]
    required += [f"res:/staticdata/{table}.fsdbinary" for table in (*NATIVE, *LEGACY)]
    for logical in required:
        if logical not in paths:
            raise ValueError(f"Required donor resource is not indexed: {logical}")
    binaries = ["blue.pyd", "python312.dll", "_pyfsd.pyd", *[name + ".pyd" for name in NATIVE.values()]]
    for name in binaries + ["staticdata/mapObjects.db"]:
        logical = "app:/bin64/" + name.lower()
        if logical not in app_index:
            raise ValueError(f"Required donor loader/database is not indexed: {logical}")
        _, resource = verify_resource(root, app_index[logical])
        relative = "stillness/bin64/" + name
        installed = fingerprint(root / relative)
        if installed != {key: resource[key] for key in ("bytes", "md5", "sha256")}:
            raise ValueError(f"Installed donor loader/database differs from its index: {relative}")
        files[relative] = installed
    for suffix in ("-wal", "-shm"):
        if (root / ("stillness/bin64/staticdata/mapObjects.db" + suffix)).exists():
            raise ValueError("Donor SQLite has live WAL/SHM state; require an immutable source")
    return {"files": files, "resources": resources}, paths


def finite_number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"Nonfinite or invalid geometry: {label}")
    return value


def vector(value, label):
    if isinstance(value, dict) and set("xyz").issubset(value):
        value = [value[key] for key in "xyz"]
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError(f"Invalid geometry vector: {label}")
    return [finite_number(item, label) for item in value]


def keyed(rows):
    result = {}
    for row in rows:
        key = row["_key"]
        if isinstance(key, bool) or not isinstance(key, int) or key <= 0 or key in result:
            raise ValueError("Invalid or duplicate source identity")
        result[key] = row
    return result


class GeographyValidator:
    def __init__(self, regions, constellations, systems, jumps, locations):
        self.regions, self.constellations, self.systems = map(keyed, (regions, constellations, systems))
        self.jumps, self.locations = jumps, locations
        self.counts = Counter(regions=len(regions), constellations=len(constellations), systems=len(systems), jumps=len(jumps))
        self.objects, self.gates, self.seen = {}, {}, set()
        self.missing_geometry, self.missing_parent_metadata = Counter(), Counter()
        for key, row in self.regions.items():
            vector(row["center"], f"region {key}")
        for key, row in self.constellations.items():
            vector(row["center"], f"constellation {key}")
            if row["regionID"] not in self.regions:
                raise ValueError("Dangling constellation region")
        for key, row in self.systems.items():
            vector(row["center"], f"system {key}")
            parent = self.constellations.get(row["constellationID"])
            if not parent or parent["regionID"] != row["regionID"]:
                raise ValueError("Inconsistent system hierarchy")
            neighbours = [item["solarSystemID"] for item in row.get("neighbours", [])]
            if len(neighbours) != len(set(neighbours)) or any(item not in self.systems for item in neighbours):
                raise ValueError("Unknown or duplicate FSD neighbour")

    def add_object(self, key, system, kind, raw=None):
        key = int(key)
        if key <= 0 or key in self.objects or key in self.systems or key in self.constellations or key in self.regions:
            raise ValueError(f"Duplicate or invalid {kind} identity: {key}")
        self.objects[key] = system
        self.counts[kind] += 1
        if raw is not None:
            if "position" in raw:
                vector(raw["position"], f"{kind} {key}")
            else:
                self.missing_geometry[kind + ".position"] += 1
            if "radius" in raw and finite_number(raw["radius"], f"{kind} radius") < 0:
                raise ValueError("Negative geometry radius")
            elif "radius" not in raw:
                self.missing_geometry[kind + ".radius"] += 1

    def content(self, row):
        sid = row["_key"]
        if sid in self.seen or sid not in self.systems or row["solarSystemID"] != sid:
            raise ValueError("Duplicate, unknown or misidentified FSD system content")
        self.seen.add(sid)
        if vector(row["center"], "content center") != vector(self.systems[sid]["center"], "system center"):
            raise ValueError("FSD system/content geometry differs")
        finite_number(row["radius"], "system radius")
        primary = row["star"]
        self.add_object(primary["id"], sid, "primaryStars", primary)
        stars = {primary["id"]}
        for key, star in row.get("stellarObjects", {}).items():
            if int(key) == primary["id"]:
                if star != primary:
                    raise ValueError("Primary star differs from full stellar collection")
            else:
                self.add_object(key, sid, "companionStars", star)
                stars.add(int(key))
        planets = row.get("planets", {})
        if sorted(map(int, planets)) != sorted(self.systems[sid]["planetItemIDs"]):
            raise ValueError("FSD catalog/content planet identities differ")
        point_parents = {}
        for key, planet in planets.items():
            pid = int(key)
            self.add_object(pid, sid, "planets", planet)
            if "solarSystemID" not in planet:
                self.missing_parent_metadata["planets.solarSystemID"] += 1
            elif planet["solarSystemID"] != sid:
                raise ValueError("Planet belongs to another FSD system")
            if "hostCelestialID" in planet:
                if planet["hostCelestialID"] not in stars:
                    raise ValueError("Planet has an unknown authored stellar host")
            else:
                self.missing_parent_metadata["planets.hostCelestialID"] += 1
            for mid, moon in planet.get("moons", {}).items():
                self.add_object(mid, sid, "moons", moon)
                for field in ("orbitID", "solarSystemID"):
                    if field not in moon:
                        self.missing_parent_metadata["moons." + field] += 1
                if ("orbitID" in moon and moon["orbitID"] != pid or
                        "solarSystemID" in moon and moon["solarSystemID"] != sid):
                    raise ValueError("Moon parent differs from authored FSD hierarchy")
            for lid, position in planet.get("lagrangePoints", {}).items():
                self.add_object(lid, sid, "lagrangePoints")
                vector(position, "Lagrange position")
                point_parents[int(lid)] = pid
            for host_id, host in [(pid, planet), *[(int(mid), moon) for mid, moon in planet.get("moons", {}).items()]]:
                for station_id, station in host.get("npcStations", {}).items():
                    self.add_object(station_id, sid, "stations", station)
                    for field in ("orbitID", "solarSystemID"):
                        if field not in station:
                            self.missing_parent_metadata["stations." + field] += 1
                    if ("orbitID" in station and station["orbitID"] != host_id or
                            "solarSystemID" in station and station["solarSystemID"] != sid):
                        raise ValueError("Station parent differs from authored FSD hierarchy")
        for gid, gate in row.get("stargates", {}).items():
            self.add_object(gid, sid, "stargates", gate)
            if gate.get("planetID", 0) and str(gate["planetID"]) not in planets:
                raise ValueError("Gate has an unknown FSD planet parent")
            if gate.get("lagrangePoint", 0) and point_parents.get(gate["lagrangePoint"]) != gate.get("planetID"):
                raise ValueError("Gate has an inconsistent FSD Lagrange parent")
            self.gates[int(gid)] = (sid, gate["destination"])

    def finish(self):
        if self.seen != set(self.systems):
            raise ValueError("FSD system/content coverage differs")
        for gid, (sid, destination) in self.gates.items():
            if destination not in self.gates or self.gates[destination][1] != gid or self.gates[destination][0] == sid:
                raise ValueError("Nonreciprocal or missing FSD gate destination")
        edges, jump_ids = set(), set()
        for jump in self.jumps:
            jid, a, b = jump["jumpID"], jump["fromSystemID"], jump["toSystemID"]
            if jid in jump_ids or a not in self.systems or b not in self.systems or a == b:
                raise ValueError("Invalid FSD jump identity/endpoints")
            jump_ids.add(jid)
            vector(jump["fromCoordinate"], "jump origin")
            vector(jump["toCoordinate"], "jump destination")
            gate = self.gates.get(jump["stargateID"])
            if not gate or gate[0] != a or self.gates[gate[1]][0] != b:
                raise ValueError("FSD jump and gate graph disagree")
            edges.add(tuple(sorted((a, b))))
        gate_edges = {tuple(sorted((sid, self.gates[destination][0]))) for sid, destination in self.gates.values()}
        if edges != gate_edges:
            raise ValueError("FSD jump/gate graph coverage differs")
        for sid, row in self.systems.items():
            for other in (item["solarSystemID"] for item in row.get("neighbours", [])):
                if tuple(sorted((sid, other))) not in edges:
                    raise ValueError("FSD neighbour has no source jump")
        location_counts = Counter(rows=len(self.locations), unknownSystemReferences=0,
                                  matchingObjectOwners=0, conflictingObjectOwners=0,
                                  entriesOutsideExportedObjects=0)
        conflict_samples = []
        for row in self.locations:
            if row["_value"] not in self.systems:
                location_counts["unknownSystemReferences"] += 1
            owner = self.objects.get(row["_key"])
            if owner is not None and owner != row["_value"]:
                location_counts["conflictingObjectOwners"] += 1
                if len(conflict_samples) < 100:
                    conflict_samples.append({"id": row["_key"], "fsdSystemID": owner, "locationCacheSystemID": row["_value"]})
            elif owner is None:
                location_counts["entriesOutsideExportedObjects"] += 1
            else:
                location_counts["matchingObjectOwners"] += 1
        return {"status": "source-graph-validated", "authority": "exact-3551616-static-fsd-only", "counts": dict(self.counts),
                "geometryComplete": not self.missing_geometry and not self.missing_parent_metadata,
                "renderableWorldAccepted": False,
                "missingAuthoredGeometry": dict(self.missing_geometry), "missingParentMetadata": dict(self.missing_parent_metadata),
                "locationCacheDiagnostics": {"status": "quarantined-independent-packaged-cache",
                    "counts": dict(location_counts), "conflictSamples": conflict_samples},
                "sqliteJoins": False, "landscapeActivated": False}


def mapping_rows(table, nonfinite, name):
    for key in sorted(table.keys()):
        value = normalize(table[key], nonfinite, f"{name}[{key}]")
        if isinstance(value, dict) and "_key" in value:
            raise ValueError("Decoded row collides with the reserved source-key field")
        yield {"_key": key, **value} if isinstance(value, dict) else {"_key": key, "_value": value}


def validate_output(root, output, force=False):
    # Inspect original ancestors before collapsing dot segments, so a symlink
    # followed by '..' cannot disappear from the redirected-path check.
    for path in (output, *output.parents):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("Refusing redirected donor output")
    root = root.resolve()
    output = Path(os.path.abspath(output))
    resolved = output.resolve()
    if resolved == root or resolved.is_relative_to(root) or root.is_relative_to(resolved):
        raise ValueError("Donor output must not overlap the source installation")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        if not force:
            raise ValueError("Donor output exists; use --force only for an owned import")
        marker = output / "frontier-donor-import-manifest.json"
        if not marker.is_file() or marker.is_symlink():
            raise ValueError("Refusing unowned donor output replacement")
        saved = json.loads(marker.read_text(encoding="utf-8"))
        if saved.get("format") != FORMAT or saved.get("sourceBuild") != BUILD or saved.get("targetBuild") != TARGET:
            raise ValueError("Refusing another import's output replacement")
    return output


def publish(work, output, replace=os.replace):
    backup = output.with_name(output.name + ".backup-" + uuid.uuid4().hex)
    existed = output.exists()
    if existed:
        replace(output, backup)
    try:
        replace(work, output)
    except BaseException:
        if existed:
            replace(backup, output)
        raise
    if existed:
        shutil.rmtree(backup)


def export_sqlite(database, work, outputs, nonfinite):
    connection = sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        connection.execute("PRAGMA query_only=ON")
        connection.row_factory = sqlite3.Row
        schema = [dict(row) for row in connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name")]
        write_json(work / "sidecars/sqlite/schema.json", schema)
        for table in (row["name"] for row in schema if row["type"] == "table" and not row["name"].startswith("sqlite_")):
            identifier = '"' + table.replace('"', '""') + '"'
            columns = [row["name"] for row in connection.execute(f"PRAGMA table_info({identifier})")]
            order = ",".join('"' + name.replace('"', '""') + '"' for name in columns)
            name = "sidecars/sqlite/" + quote(table, safe="") + ".jsonl"
            outputs[name] = write_rows(work / name, (normalize(dict(row), nonfinite, "sqlite." + table)
                for row in connection.execute(f"SELECT * FROM {identifier} ORDER BY {order}")))
    finally:
        connection.close()


def export(root, output, force=False):
    root, output = root.resolve(), output.absolute()
    if root.name.lower() == "stillness":
        root = root.parent
    output = validate_output(root, output, force)
    if os.name != "nt" or sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 12) or struct.calcsize("P") != 8:
        raise RuntimeError("Requires native Windows CPython 3.12 x64 for the exact donor loaders")
    before, paths = source_receipts(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="." + output.name + ".initializing-", dir=output.parent))
    outputs, nonfinite = {}, Counter()
    try:
        build = root / "stillness"
        dll_handle = os.add_dll_directory(str(build / "bin64"))
        sys.path.append(str(build / "code.ccp"))
        prefs = types.ModuleType("eveprefs")
        prefs.boot = types.SimpleNamespace()
        sys.modules["eveprefs"] = prefs
        sys.modules["pyFSD"] = None  # Exact archive's pure .static decoder.
        blue = types.ModuleType("blue")
        blue.LoadExtension = importlib.import_module
        sys.modules["blue"] = blue
        decoder = importlib.import_module("fsd.schemas.binaryLoader")
        if not str(decoder.__file__).replace("\\", "/").startswith(str(build / "code.ccp").replace("\\", "/") + "/"):
            raise ValueError("FSD decoder did not originate in the verified donor archive")
        decoded = {}
        for name in FSD:
            physical = str(paths[f"res:/staticdata/{name}.static"])
            schema = str(paths[f"res:/staticdata/{name}.schema"]) if name in SCHEMAS else None
            table = decoder.LoadFSDDataInPython(physical, schema)
            if name == "solarsystemcontent":
                decoded[name] = table
                continue
            rows = (sorted((normalize(row, nonfinite, "jumps") for row in table), key=lambda row: row["jumpID"])
                    if name == "jumps" else list(mapping_rows(table, nonfinite, name)))
            if name == "jumps":
                rows = [{"_key": row["jumpID"], **row} for row in rows]
            decoded[name] = rows
            relative = "sidecars/locationcache.jsonl" if name == "locationcache" else f"fsd/{name}.jsonl"
            outputs[relative] = write_rows(work / relative, rows)
        validator = GeographyValidator(decoded["regions"], decoded["constellations"], decoded["systems"], decoded["jumps"], decoded["locationcache"])
        def contents():
            for row in mapping_rows(decoded["solarsystemcontent"], nonfinite, "solarsystemcontent"):
                validator.content(row)
                yield row
        outputs["fsd/solarsystemcontent.jsonl"] = write_rows(work / "fsd/solarsystemcontent.jsonl", contents())
        geography = validator.finish()
        print("Validated FSD geography: " + canonical(geography["counts"]), flush=True)
        sys.path.append(str(build / "bin64"))
        for table, name in NATIVE.items():
            loader = importlib.import_module(name)
            if Path(loader.__file__).resolve() != (build / "bin64" / (name + ".pyd")).resolve():
                raise ValueError(f"Native donor loader path differs: {name}")
            rows = loader.load(str(paths[f"res:/staticdata/{table}.fsdbinary"]))
            relative = ("sidecars/native/" if table in ("landscape", "ecosystem", "dungeons") else "native/") + table + ".jsonl"
            outputs[relative] = write_rows(work / relative, mapping_rows(rows, nonfinite, table))
            print(f"Exported {table}: {outputs[relative]['rows']}", flush=True)
        for table in LEGACY:
            relative = f"sidecars/legacy-fsdbinary/{table}.fsdbinary"
            (work / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(paths[f"res:/staticdata/{table}.fsdbinary"], work / relative)
        export_sqlite(build / "bin64/staticdata/mapObjects.db", work, outputs, nonfinite)
        after, _ = source_receipts(root)
        if before != after:
            raise ValueError("Donor source changed during import")
        for path in sorted(work.rglob("*")):
            if path.is_file():
                relative = path.relative_to(work).as_posix()
                outputs.setdefault(relative, fingerprint(path))
        manifest = {"format": FORMAT, "sourceBuild": BUILD, "targetBuild": TARGET, "activeRuntime": False,
                    "source": {"before": before, "after": after}, "outputs": outputs,
                    "geographyValidation": geography, "decoder": {"python": sys.version, "bits": 64,
                    "method": "exact-donor-static-decoder-and-index-verified-native-loaders"},
                    "rawNonfiniteMetadata": {"policy": "explicit-$float-tags;finite-geometry-required", "occurrences": dict(nonfinite)},
                    "composition": {"authoritative": "fsd/*.jsonl (regions,constellations,systems,solarsystemcontent,jumps only)", "associatedCatalogs": "native/*.jsonl",
                    "quarantined": ["sidecars/locationcache.jsonl", "sidecars/sqlite", "sidecars/native", "sidecars/legacy-fsdbinary"],
                    "sqlitePlanetIDJoins": False, "landscapeActivation": False,
                    "qualification": "Source import only; target catalogs, crosswalks, runtime composition and native acceptance remain separate."}}
        write_json(work / "frontier-donor-import-manifest.json", manifest)
        validate_output(root, output, force)
        publish(work, output)
        return manifest
    finally:
        if work.exists():
            shutil.rmtree(work)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-root", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[2] / "_local/frontier-imports/3551616-for-3693609")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    report = export(args.client_root, args.out, args.force)
    print(canonical({"output": str(args.out), "sourceBuild": BUILD, "targetBuild": TARGET,
                     "counts": report["geographyValidation"]["counts"], "outputs": len(report["outputs"])}))


if __name__ == "__main__":
    main()
