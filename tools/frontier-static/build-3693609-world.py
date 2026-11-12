#!/usr/bin/env python3
"""Compose exact 3551616 FSD geography with verified 3693609 type metadata.

Writes a new isolated world candidate. Never joins SQLite/locationcache or
landscape identities, imports game code, selects a live world or launches a client.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
PROFILE = "3551616-fsd-for-3693609-v1"
LABEL = "3551616-CANONICAL-FSD"
POLICY = "3551616-fsd-to-3693609-v1"
PROFILE_PATH = REPO / "server/src/services/frontier/explorationWorld3693609Profile.json"
IMPORT_SHA256 = "2626933408d8bbbd76ca3ddce2a0d4e62ca540a98f51529018520a91feb1b8a1"
DONOR_ARCHIVE = "77538f08bfa798fc87846606570dc09fd22d14a9781af3c6106758c78b4c1426"
TARGET_ARCHIVE = "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512"
FSD_OUTPUTS = {
    "regions": (274, "7469d348801ad0ffb9660e915d466cc33e20f7703ef9eaba4f34e5823973dbaf"),
    "constellations": (2163, "85861da2d3671a22a990222c4a03aa37d6e42932a02f4d7bc8128e859a99ac2b"),
    "systems": (24026, "edeebb17847b33d5e78181ff8c914002d1ba9cd866f90082bfc1bfee6ecd8332"),
    "solarsystemcontent": (24026, "f6c153859cb60fbffb62f339a3e91f449f98ec7d3c24e22f1f406de99356c4db"),
    "jumps": (3536, "9c94331a431a386353c36c96f47622e10490927b9d865e6c1636fc3e84fb693b"),
}
CONVERSION = {
    "primaryPosition": "An absent position in this single-primary FSD format maps to the system-local origin (0,0,0); authored positions are preserved. No SQLite coordinate is consulted.",
    "planetHost": "An absent stellar host is the sole primary only; ambiguous/missing multi-star hosts reject. Authored hosts must resolve in the same FSD system.",
    "moonSystem": "The enclosing FSD planet/system hierarchy supplies absent moon system metadata; authored orbitID must agree.",
    "moonDisplayOrdinal": "One-based ascending source moon ID within its planet; display metadata only, maximum255; positions and orbital fields are unchanged.",
    "lagrangeIdentity": "pointID=planetID+360000000+index*10000000; index1..5 maps to target type88162+index. All source IDs and five-point geometry are checked.",
    "stationRadius": "Absent station radius uses the exact target type radius; authored station positions and IDs are unchanged.",
    "gateRadius": "Stargate has no radius slot in Universe schema14; omit radius from wire and retain exact target type radius in the crosswalk for server scene construction.",
    "generatedNames": "Missing planet/moon names use source system name plus P<authored celestialIndex>/M<display ordinal>; source station names are retained.",
    "nonfiniteMetadata": "Nonfinite stellar masses remain in the pinned raw import only. They are omitted from finite wire metadata; no replacement mass is invented.",
    "excludedSources": ["SQLite", "locationcache", "legacy fsdbinary geography", "landscape placements"],
}

_spec = importlib.util.spec_from_file_location("world_revision_helpers", HERE / "export-exploration-world.py")
legacy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(legacy)


def fingerprint(path):
    digest = hashlib.sha256()
    size = 0
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1048576), b""):
            digest.update(chunk); size += len(chunk)
    return {"sha256": digest.hexdigest(), "bytes": size}


def rows(directory, filename):
    with (directory / filename).open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def keyed(values, allow_zero=False):
    result = {}
    for row in values:
        key = row["_key"]
        if allow_zero and key == 0 and not isinstance(key, bool):
            pass  # Catalogues carry an explicit zero sentinel; world IDs do not.
        else:
            key = legacy.identifier(key, "source key")
        if key in result:
            raise ValueError("Duplicate source key")
        result[key] = row
    return result


def copy_fields(target, raw, fields):
    for old, new in fields.items():
        if old in raw and raw[old] is not None:
            target[new] = raw[old]


def lagrange_index(planet_id, point_id):
    index, remainder = divmod(point_id - planet_id - 360000000, 10000000)
    if remainder or index not in range(1, 6):
        raise ValueError(f"Unrecognized authored Lagrange identity {point_id} for planet {planet_id}")
    return index


def validate_points(planet, host):
    p = [planet["position"][axis] - host["position"][axis] for axis in "xyz"]
    radius = math.sqrt(sum(v*v for v in p))
    if not radius or sorted(point["pointIndex"] for point in planet["lagrangePoints"]) != [1, 2, 3, 4, 5]:
        raise ValueError("A source planet must have five unique authored Lagrange points and a nonzero orbit")
    for point in planet["lagrangePoints"]:
        q = [point["position"][axis] - host["position"][axis] for axis in "xyz"]
        qr = math.sqrt(sum(v*v for v in q))
        cosine = sum(a*b for a,b in zip(p,q))/(radius*qr) if qr else 0
        index = point["pointIndex"]
        valid = (abs(cosine-1)<1e-8 and qr<radius) if index==1 else (abs(cosine-1)<1e-8 and qr>radius) if index==2 else (abs(cosine+1)<1e-8 and abs(qr/radius-1)<1e-8) if index==3 else (abs(cosine-.5)<1e-8 and abs(qr/radius-1)<1e-8)
        if not valid:
            raise ValueError(f"Authored Lagrange geometry disagrees with point index: {point['id']}")


def convert(regions, constellations, systems, contents, source, type_lookup, starters):
    world = {"format": legacy.FORMAT, "targetBuild": 3693609, "source": source,
             "conversionPolicyRevision": POLICY, "conversionPolicy": CONVERSION,
             "regions": [], "constellations": [], "systems": [], "stations": [],
             "starterSystemIds": sorted(set(starters))}
    counts, crosswalk, gates = Counter(), {}, {}

    def catalog(type_id, group):
        type_id = legacy.identifier(type_id, "celestial type")
        meta = type_lookup(type_id)
        if meta["targetGroupID"] != group or meta["sourceGroupID"] != group:
            raise ValueError(f"Incompatible source/target group for type {type_id}")
        crosswalk[str(type_id)] = meta
        return meta

    def body(object_id, raw, kind, group):
        catalog(raw["typeID"], group)
        out = {"id": int(object_id), "typeId": raw["typeID"], "position": legacy.vector(raw["position"], kind+".position"), "radiusM": legacy.number(raw["radius"], kind+".radius", True)}
        stats = raw.get("statistics", {})
        copy_fields(out, stats, {"orbitRadius":"orbitRadiusM", "orbitPeriod":"orbitPeriodS", "orbitClockwise":"orbitClockwise", "spectralClass":"spectralClass", "temperature":"temperatureK", "typeDescription":"typeDescription"})
        for old,new in {"orbitPlaneNormal":"orbitPlaneNormal", "orbitSemiMajorAxis":"orbitSemiMajor", "orbitSemiMinorAxis":"orbitSemiMinor", "orbitEllipseCenter":"orbitEllipseCenter"}.items():
            if old in stats: out[new] = legacy.vector(stats[old], kind+"."+old)
        copy_fields(out, raw.get("planetAttributes", {}), {"shaderPreset":"shaderPreset", "heightMap1":"heightMap1", "heightMap2":"heightMap2", "population":"population"})
        counts[kind] += 1
        return out

    for raw in regions.values():
        row = legacy.named_spatial(raw["_key"], raw, "regionID")
        copy_fields(row,raw,{"nebulaID":"nebulaId","factionID":"factionId","descriptionID":"descriptionId"})
        world["regions"].append(row)
    for raw in constellations.values():
        row = legacy.named_spatial(raw["_key"],raw,"constellationID"); row["regionId"] = raw["regionID"]
        copy_fields(row,raw,{"factionID":"factionId"}); world["constellations"].append(row)
    seen = set()
    for raw in contents:
        sid = raw["_key"]
        if sid in seen or sid not in systems or raw["solarSystemID"] != sid: raise ValueError("Unknown/duplicate source system")
        seen.add(sid); definition = systems[sid]
        row = legacy.named_spatial(sid,definition,"solarSystemID")
        if row["center"] != legacy.vector(raw["center"],"source system center"): raise ValueError("Source system centers differ")
        copy_fields(row,definition,{"regionID":"regionId","constellationID":"constellationId","securityStatus":"security","securityClass":"securityClass","sunTypeID":"sunTypeId","sunFlareGraphicID":"sunFlareGraphicId","wormholeClassID":"wormholeClassId","factionID":"factionId"})
        copy_fields(row,raw,{"radius":"radiusM","frostLine":"frostLineM","luminosity":"luminosity","descriptionID":"descriptionId",**{key:key for key in ("fringe","hub","international","regional","border","corridor")}})
        zone = raw["habitableZone"]
        if len(zone)!=2: raise ValueError("Invalid authored habitable zone")
        row["habitableZoneInnerM"],row["habitableZoneOuterM"] = zone
        row["neighbours"] = sorted(n["solarSystemID"] for n in definition.get("neighbours",[]))
        primary = raw["star"]
        stellar = raw.get("stellarObjects", {})
        if stellar and (str(primary["id"]) not in stellar or stellar[str(primary["id"])] != primary): raise ValueError("Primary/full stellar collection differs")
        if raw.get("secondarySun"): raise ValueError("A separate secondary-sun adapter is required for this source")
        row["companionSuns"] = []
        for key, star in [(str(primary["id"]),primary), *[(key,value) for key,value in stellar.items() if int(key)!=primary["id"]]]:
            catalog(star["typeID"],6)
            position = star.get("position")
            if position is None:
                if int(key)!=primary["id"] or len(stellar)>1: raise ValueError("Missing authored multi-star position")
                position=[0,0,0]; counts["primaryOriginConversions"] += 1
            sun = {"id":int(key),"typeId":star["typeID"],"position":legacy.vector(position,"sun.position"),"radiusM":legacy.number(star["radius"],"sun.radius",True)}
            copy_fields(sun,star.get("statistics",{}),{"temperature":"temperature","luminosity":"luminosity","spectralClass":"spectralClass"})
            copy_fields(sun,star,{"kind":"kind","companion_index":"companionIndex"})
            if int(key)==primary["id"]: row["sun"]=sun
            else: row["companionSuns"].append(sun)
            counts["stars"] += 1
        row["sunTemperatureK"] = row["sun"].get("temperature",0)
        stars = {sun["id"]:sun for sun in [row["sun"],*row["companionSuns"]]}
        if sorted(map(int,raw["planets"])) != sorted(definition["planetItemIDs"]): raise ValueError("Planet identity coverage differs")
        row["planets"],row["stargates"] = [],[]
        for pid,p in sorted(raw["planets"].items(),key=lambda item:int(item[0])):
            pid=int(pid); planet=body(pid,p,"planets",7)
            if p["solarSystemID"]!=sid: raise ValueError("Misowned source planet")
            host=p.get("hostCelestialID")
            if host is None:
                if len(stars)!=1: raise ValueError("Ambiguous absent source stellar host")
                host=primary["id"]; counts["solePrimaryHostConversions"]+=1
            if host not in stars: raise ValueError("Dangling source stellar host")
            planet.update(hostCelestialId=host,celestialIndex=p["celestialIndex"],name=p.get("name",f"{row.get('name',sid)} P{p['celestialIndex']}"))
            planet["moons"],planet["lagrangePoints"] = [],[]
            for ordinal,(mid,m) in enumerate(sorted(p.get("moons",{}).items(),key=lambda item:int(item[0])),1):
                if ordinal>255 or m["orbitID"]!=pid or m.get("solarSystemID",sid)!=sid: raise ValueError("Invalid source moon parent/ordinal")
                moon=body(int(mid),m,"moons",8); moon.update(orbitIndex=ordinal,name=m.get("name",f"{planet['name']} M{ordinal}"))
                if "miningBeacon" in m: moon["miningBeacon"]=legacy.vector(m["miningBeacon"]["position"],"moon beacon")
                planet["moons"].append(moon)
            for lid,position in sorted(p.get("lagrangePoints",{}).items(),key=lambda item:int(item[0])):
                index=lagrange_index(pid,int(lid)); catalog(88162+index,4870)
                planet["lagrangePoints"].append({"id":int(lid),"typeId":88162+index,"pointIndex":index,"position":legacy.vector(position,"Lagrange"),"name":f"{planet['name']} L{index}"}); counts["lagrangePoints"]+=1
            validate_points(planet,stars[host]); row["planets"].append(planet)
            for host_id,host_raw in [(pid,p),*[(int(mid),m) for mid,m in p.get("moons",{}).items()]]:
                for station_id,s in host_raw.get("npcStations",{}).items():
                    if s["orbitID"]!=host_id or s["solarSystemID"]!=sid: raise ValueError("Misowned FSD station")
                    meta=catalog(s["typeID"],15)
                    station={**s,"id":int(station_id),"stationID":int(station_id),"position":legacy.vector(s["position"],"station"),"name":s["stationName"],"groupID":15,"radius":meta["targetRadius"]}
                    station.update(station["position"])
                    if "lagrangePoint" in station:station["lagrangePointID"]=station.pop("lagrangePoint")
                    world["stations"].append(station); counts["stations"]+=1
        for gid,g in raw.get("stargates",{}).items():
            catalog(g["typeID"],10)
            gate={"id":int(gid),"typeId":g["typeID"],"position":legacy.vector(g["position"],"gate"),"destinationGateId":g["destination"]}
            copy_fields(gate,g,{"planetID":"planetId","lagrangePoint":"lagrangePointId"})
            row["stargates"].append(gate); gates[int(gid)]=(sid,gate); counts["gates"]+=1
        world["systems"].append(row)
    if seen!=set(systems): raise ValueError("Source system/content coverage differs")
    for sid,gate in gates.values():
        if gate["destinationGateId"] not in gates:raise ValueError("Missing FSD gate destination")
        gate["destinationSystemId"]=gates[gate["destinationGateId"]][0]
    for key in ("regions","constellations","systems","stations"):world[key].sort(key=lambda row:row["id"])
    legacy.validate_world(world)
    counts.update(regions=len(regions),constellations=len(constellations),systems=len(systems))
    world["source"]["typeCrosswalk"] = crosswalk
    return world,dict(counts),gates


def verify_inputs(import_dir,catalog_dir):
    file=import_dir/"frontier-donor-import-manifest.json"
    if fingerprint(file)["sha256"]!=IMPORT_SHA256:raise ValueError("Exact donor import manifest fingerprint differs")
    manifest=json.loads(file.read_text())
    if manifest["sourceBuild"]!=3551616 or manifest["targetBuild"]!=3693609 or manifest["source"]["before"]!=manifest["source"]["after"]:raise ValueError("Donor source identity/preservation mismatch")
    for table,(count,digest) in FSD_OUTPUTS.items():
        name=f"fsd/{table}.jsonl"; actual=fingerprint(import_dir/name)
        if actual["sha256"]!=digest or manifest["outputs"][name]["sha256"]!=digest or manifest["outputs"][name]["rows"]!=count or manifest["outputs"][name]["bytes"]!=actual["bytes"]:raise ValueError(f"Donor FSD output differs: {table}")
    catalog_file=catalog_dir/"manifest.json"; catalog=json.loads(catalog_file.read_text())
    if catalog.get("format")!="evejs-frontier-native-catalogs-v1" or catalog.get("build")!=3693609 or catalog.get("archiveSHA256")!=TARGET_ARCHIVE:raise ValueError("Exact target catalog identity differs")
    if catalog.get("source",{}).get("before")!=catalog.get("source",{}).get("after") or catalog.get("decoder",{}).get("bits")!=64:
        raise ValueError("Target native catalog source preservation/ABI proof differs")
    if catalog["source"]["before"]["files"]["stillness/code.ccp"]["sha256"]!=TARGET_ARCHIVE:
        raise ValueError("Target source archive receipt differs")
    proof={"build":3693609,"archiveSHA256":TARGET_ARCHIVE,"manifestSHA256":fingerprint(catalog_file)["sha256"],"outputs":{}}
    for name in ("types.jsonl","groups.jsonl","categories.jsonl","graphics.jsonl"):
        actual=fingerprint(catalog_dir/name)
        if actual["sha256"]!=catalog["outputs"][name]["sha256"] or actual["bytes"]!=catalog["outputs"][name]["bytes"]:raise ValueError(f"Target catalog output differs: {name}")
        proof["outputs"][name]=actual
    donor_types=keyed(rows(import_dir,"native/types.jsonl"),True)
    native_meta=manifest["outputs"]["native/types.jsonl"]
    if fingerprint(import_dir/"native/types.jsonl")["sha256"]!=native_meta["sha256"]:raise ValueError("Donor type crosswalk input differs")
    types=keyed(rows(catalog_dir,"types.jsonl"),True);groups=keyed(rows(catalog_dir,"groups.jsonl"),True);categories=keyed(rows(catalog_dir,"categories.jsonl"),True);graphics=keyed(rows(catalog_dir,"graphics.jsonl"),True)
    def lookup(tid):
        source=donor_types[tid]; target=types[tid]; group=groups[target["groupID"]]
        if group["categoryID"] not in categories or target.get("graphicID") not in graphics:raise ValueError(f"Target type {tid} lacks category/graphic metadata")
        return {"sourceGroupID":source["groupID"],"sourceGraphicID":source.get("graphicID"),"targetGroupID":target["groupID"],"targetGraphicID":target["graphicID"],"targetCategoryID":group["categoryID"],"targetRadius":legacy.number(target["radius"],"target radius",True)}
    digests={}
    before=manifest["source"]["before"]
    for name,value in before["files"].items():
        if name in ("stillness/code.ccp","stillness/start.ini","stillness/resfileindex.txt"):
            digests[name.removeprefix("stillness/")]={"sha256":value["sha256"],"md5":value["md5"],"size":value["bytes"]}
    for name,value in before["resources"].items():
        if name.split('/')[-1] in {table+ext for table in FSD_OUTPUTS for ext in (".static",".schema")}:
            digests[name]={"sha256":value["sha256"],"md5":value["md5"],"size":value["bytes"]}
    if digests["code.ccp"]["sha256"]!=DONOR_ARCHIVE:raise ValueError("Donor archive identity differs")
    source={"build":3551616,"kind":"canonical-client-geography","profile":PROFILE,"label":LABEL,"branch":"//frontier/2026-px-events","digests":digests,"importManifestSHA256":IMPORT_SHA256,"targetCatalogProof":proof,"coordinateConvention":"Authored galaxy and local positions in metres, no axis transform; declared single-primary origin conversion only."}
    return source,lookup


def build(args):
    import_dir,catalog_dir=args.import_dir.resolve(),args.catalog.resolve();output=args.out.resolve();report=args.report.resolve()
    for destination in (output,report):
        if any(destination.is_relative_to(source) or source.is_relative_to(destination) for source in (import_dir,catalog_dir,(REPO/"clientbuilds").resolve())):raise ValueError("Output overlaps an immutable input or client installation")
        if destination.exists() and not args.replace:raise FileExistsError(f"Output exists: {destination}")
    if output==report:raise ValueError("World/report outputs must differ")
    source,lookup=verify_inputs(import_dir,catalog_dir)
    world,counts,gates=convert(keyed(rows(import_dir,"fsd/regions.jsonl")),keyed(rows(import_dir,"fsd/constellations.jsonl")),keyed(rows(import_dir,"fsd/systems.jsonl")),rows(import_dir,"fsd/solarsystemcontent.jsonl"),source,lookup,args.starter_system)
    for jump in rows(import_dir,"fsd/jumps.jsonl"):
        sid,gate=gates[jump["stargateID"]]
        if sid!=jump["fromSystemID"] or gate["destinationSystemId"]!=jump["toSystemID"]:raise ValueError("Authored jump/gate topology differs")
    profile={"format":"evejs-frontier-world-profile-v1","id":PROFILE,"label":LABEL,"conversionPolicyRevision":POLICY,"source":{key:source[key] for key in ("build","kind","branch","digests","importManifestSHA256")},"targetCatalogProof":source["targetCatalogProof"],"typeCrosswalk":source["typeCrosswalk"],"conversionPolicy":CONVERSION}
    if args.write_profile:
        PROFILE_PATH.write_text(json.dumps(profile,indent=2)+"\n",encoding="utf-8",newline="\n")
    elif json.loads(PROFILE_PATH.read_text())!=profile:raise ValueError("Candidate source/catalog crosswalk differs from the registered exact profile")
    revision=legacy.write_world(world,output,args.replace)
    result={"format":"evejs-frontier-world-build-v1","sourceBuild":3551616,"targetBuild":3693609,"sourceProfile":PROFILE,"conversionPolicyRevision":POLICY,"contentRevision":revision,"counts":counts,"source":source,"conversionPolicy":CONVERSION,"output":fingerprint(output),"validation":{"sqliteJoins":False,"locationCacheJoins":False,"landscapeActivated":False,"finiteWorld":True,"typedContentRevision":True,"targetCatalogCrosswalk":True,"nativeClientLaunch":False}}
    report.parent.mkdir(parents=True,exist_ok=True);report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8",newline="\n")
    print(json.dumps({"world":str(output),"revision":revision,"counts":counts}),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-dir",type=Path,required=True);parser.add_argument("--catalog",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True);parser.add_argument("--report",type=Path,required=True)
    parser.add_argument("--starter-system",type=int,action="append",default=[]);parser.add_argument("--replace",action="store_true")
    parser.add_argument("--write-profile",action="store_true",help="Register derived exact source/catalog metadata in the repository")
    build(parser.parse_args())


if __name__=="__main__":main()
