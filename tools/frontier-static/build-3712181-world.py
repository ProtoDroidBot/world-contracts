#!/usr/bin/env python3
"""Bind the byte-verified 3551616 FSD geography to the exact 3712181 catalog."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import importlib.util
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
TARGET_BUILD = 3712181
TARGET_ARCHIVE = "d76a534b1a1f953ffe21aa078467f8ae1434ab29ef4efb5b7971b92065c3c228"
PROFILE = "3551616-fsd-for-3712181-v1"
CONVERSION_REVISION = "3551616-fsd-to-3712181-v1"
CATALOG_FILES = ("types.jsonl", "groups.jsonl", "categories.jsonl", "graphics.jsonl")
DONOR_RECEIPT = REPO / "docs/client-builds/E6C7mc-Stillness-3693609/runtime-data-validation-receipt.json"
DONOR_PROFILE = REPO / "server/src/services/frontier/explorationWorld3693609Profile.json"

spec = importlib.util.spec_from_file_location("frontier_donor_world", HERE / "build-3693609-world.py")
donor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(donor)


def read_donor_world(path):
    receipt = json.loads(DONOR_RECEIPT.read_text(encoding="utf-8"))
    source_profile = json.loads(DONOR_PROFILE.read_text(encoding="utf-8"))
    raw = path.read_bytes()
    observed = {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
    if observed != receipt["world"]:
        raise ValueError("Recovered donor world does not match the historical world receipt")
    world = json.loads(raw)
    source = world["source"]
    if (world["format"] != donor.legacy.FORMAT or world["targetBuild"] != receipt["targetBuild"] or
            world["contentRevision"] != receipt["worldRevision"] or source["profile"] != source_profile["id"] or
            source["build"] != receipt["sourceBuild"] or source["typeCrosswalk"] != source_profile["typeCrosswalk"] or
            any(source[key] != value for key, value in source_profile["source"].items())):
        raise ValueError("Recovered donor world does not match the registered FSD source")
    return world, {"build": receipt["targetBuild"], **observed, "contentRevision": receipt["worldRevision"]}


def read_target_catalog(catalog):
    raw = (catalog / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    source = manifest.get("source", {})
    before = source.get("before", {})
    if (manifest.get("format") != "evejs-frontier-native-catalogs-v1" or manifest.get("build") != TARGET_BUILD or
            manifest.get("archiveSHA256") != TARGET_ARCHIVE or manifest.get("decoder", {}).get("bits") != 64 or
            before != source.get("after") or before.get("files", {}).get("stillness/code.ccp", {}).get("sha256") != TARGET_ARCHIVE):
        raise ValueError("Exact 3712181 native catalog identity and source-preservation proof required")
    proof = {"build": TARGET_BUILD, "archiveSHA256": TARGET_ARCHIVE,
             "manifestSHA256": hashlib.sha256(raw).hexdigest(), "outputs": {}}
    tables = []
    for name in CATALOG_FILES:
        payload = (catalog / name).read_bytes()
        actual = {"sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}
        declared = manifest.get("outputs", {}).get(name, {})
        if name not in manifest.get("catalogFiles", []) or any(declared.get(key) != value for key, value in actual.items()):
            raise ValueError(f"Target catalog fingerprint differs for {name}")
        table = donor.keyed((json.loads(line) for line in payload.splitlines() if line.strip()), allow_zero=True)
        if len(table) != declared.get("rows"):
            raise ValueError(f"Target catalog row count differs for {name}")
        tables.append(table)
        proof["outputs"][name] = actual
    return proof, tables


def crosswalk(source_types, tables):
    types, groups, categories, graphics = tables
    result = {}
    for key, original in source_types.items():
        entry = types.get(int(key), {})
        group_id, graphic_id = entry.get("groupID"), entry.get("graphicID")
        category_id = groups.get(group_id, {}).get("categoryID")
        if (group_id != original["sourceGroupID"] or graphic_id != original["sourceGraphicID"] or
                category_id != original["targetCategoryID"] or category_id not in categories or graphic_id not in graphics):
            raise ValueError(f"Incompatible 3712181 celestial group, category, or graphic for type {key}")
        result[key] = {
            "sourceGroupID": original["sourceGroupID"], "sourceGraphicID": original["sourceGraphicID"],
            "targetGroupID": group_id, "targetGraphicID": graphic_id, "targetCategoryID": category_id,
            "targetRadius": donor.legacy.number(entry["radius"], f"Target radius for {key}", nonnegative=True),
        }
    return result


def geometry_counts(world, types):
    counts = Counter(regions=len(world["regions"]), constellations=len(world["constellations"]), systems=len(world["systems"]))
    used_types = set()

    def track(kind, row, group_id):
        type_id = str(row["typeID"] if kind == "stations" else row["typeId"])
        if types.get(type_id, {}).get("targetGroupID") != group_id:
            raise ValueError(f"Unmapped {kind} type {type_id}")
        used_types.add(type_id)
        counts[kind] += 1

    for system in world["systems"]:
        for star in (system["sun"], *system["companionSuns"]):
            track("stars", star, 6)
        for planet in system["planets"]:
            track("planets", planet, 7)
            for moon in planet["moons"]:
                track("moons", moon, 8)
            for point in planet["lagrangePoints"]:
                track("lagrangePoints", point, 4870)
        for gate in system["stargates"]:
            track("gates", gate, 10)
    for station in world["stations"]:
        track("stations", station, 15)
    if used_types != set(types):
        raise ValueError("Recovered world type coverage differs from the crosswalk")
    return dict(counts)


def compose(world, recovered_world, proof, tables):
    digest_source = world["source"]
    types = crosswalk(digest_source["typeCrosswalk"], tables)
    counts = geometry_counts(world, types)
    source = {
        **digest_source, "profile": PROFILE, "recoveredWorld": recovered_world,
        "targetCatalogProof": proof, "typeCrosswalk": types,
    }
    policy = {
        **world["conversionPolicy"],
        "donorRecovery": "Carry geometry from the byte-identical historical 3551616 FSD world, preserving its declared conversion rules.",
        "targetCatalog": "Validate every used type against the 3712181 group, category, graphic and radius. Retain authored coordinates and radii, use the target type radius for stations and scene markers.",
    }
    world.update(targetBuild=TARGET_BUILD, source=source, conversionPolicyRevision=CONVERSION_REVISION,
                 conversionPolicy=policy)
    for station in world["stations"]:
        station["radius"] = types[str(station["typeID"])]["targetRadius"]
    donor.legacy.validate_world(world)
    profile = {
        "format": "evejs-frontier-world-profile-v1", "id": PROFILE, "label": source["label"],
        "conversionPolicyRevision": CONVERSION_REVISION,
        "source": {key: source[key] for key in ("build", "kind", "branch", "digests", "importManifestSHA256", "recoveredWorld")},
        "targetCatalogProof": proof, "typeCrosswalk": types, "conversionPolicy": policy,
    }
    return profile, counts


def build(args):
    source = args.donor_world.resolve()
    catalog = args.catalog.resolve()
    output, report, profile_path = (destination.resolve() for destination in (args.out, args.report, args.profile))
    destinations = (output, report, profile_path)
    if len(set(destinations)) != len(destinations):
        raise ValueError("World, report and profile outputs must differ")
    for path in destinations:
        if path == source or path.is_relative_to(catalog) or path.is_relative_to(REPO / "clientbuilds"):
            raise ValueError("Output overlaps immutable input data")
        if path.exists() and not args.replace:
            raise FileExistsError(f"Output already exists: {path}")
    world, recovered_world = read_donor_world(source)
    catalog_proof, tables = read_target_catalog(catalog)
    profile, counts = compose(world, recovered_world, catalog_proof, tables)
    revision = donor.legacy.write_world(world, output, args.replace)
    result = {
        "format": "evejs-frontier-world-build-v1", "sourceBuild": world["source"]["build"],
        "targetBuild": TARGET_BUILD, "sourceProfile": PROFILE, "conversionPolicyRevision": CONVERSION_REVISION,
        "contentRevision": revision, "counts": counts, "source": world["source"],
        "conversionPolicy": world["conversionPolicy"], "output": donor.fingerprint(output),
        "validation": {"donorReceiptVerified": True, "finiteWorld": True, "typedContentRevision": True,
                       "targetCatalogCrosswalk": True, "landscapeActivated": False, "nativeClientLaunch": False},
    }
    for path, value in ((report, result), (profile_path, profile)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"world": str(output), "revision": revision, "counts": counts}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("--donor-world", "--catalog", "--out", "--report", "--profile"):
        parser.add_argument(flag, type=Path, required=True)
    parser.add_argument("--replace", action="store_true")
    build(parser.parse_args())


if __name__ == "__main__":
    main()
