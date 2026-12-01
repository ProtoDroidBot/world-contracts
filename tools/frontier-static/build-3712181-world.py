#!/usr/bin/env python3
"""Bind the byte-verified 3551616 FSD geography to an exact Stillness catalog."""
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
TARGET_ARCHIVES = {
    3712181: "d76a534b1a1f953ffe21aa078467f8ae1434ab29ef4efb5b7971b92065c3c228",
    3767371: "7c43d81db6d05c3f3984fda56c896195687716734cd875b9691bba09ea18afc4",
}
CATALOG_FILES = ("types.jsonl", "groups.jsonl", "categories.jsonl", "graphics.jsonl")
DONOR_RECEIPT = REPO / "docs/client-builds/E6C7mc-Stillness-3693609/runtime-data-validation-receipt.json"
DONOR_PROFILE = REPO / "server/src/services/frontier/explorationWorld3693609Profile.json"
COMPOSED_DONOR_RECEIPT = {
    "sourceBuild": 3551616,
    "targetBuild": 3712181,
    "worldRevision": "b4fcb09ddc4b86f467b683675ed40822ebbbee8299a1bed1272a352e06f25bbe",
    "world": {"bytes": 244546648, "sha256": "e89afac62202aa9a440852fcb9aa48e9eb940419ecb6e3990b17514cc337d8d6"},
}

spec = importlib.util.spec_from_file_location("frontier_donor_world", HERE / "build-3693609-world.py")
donor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(donor)


def read_donor_world(path, target_build=TARGET_BUILD):
    if target_build == 3767371:
        receipt = COMPOSED_DONOR_RECEIPT
        profile_path = REPO / "server/src/services/frontier/explorationWorld3712181Profile.json"
    else:
        receipt = json.loads(DONOR_RECEIPT.read_text(encoding="utf-8"))
        profile_path = DONOR_PROFILE
    source_profile = json.loads(profile_path.read_text(encoding="utf-8"))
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
    if target_build == 3767371 and (source["targetCatalogProof"] != source_profile["targetCatalogProof"] or
            world["conversionPolicy"] != source_profile["conversionPolicy"]):
        raise ValueError("Recovered donor world does not match the registered 3712181 composition")
    return world, {"build": receipt["targetBuild"], **observed, "contentRevision": receipt["worldRevision"]}


def read_target_catalog(catalog, target_build=TARGET_BUILD):
    raw = (catalog / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    source = manifest.get("source", {})
    before = source.get("before", {})
    archive = TARGET_ARCHIVES[target_build]
    if (manifest.get("format") != "evejs-frontier-native-catalogs-v1" or manifest.get("build") != target_build or
            manifest.get("archiveSHA256") != archive or manifest.get("decoder", {}).get("bits") != 64 or
            before != source.get("after") or before.get("files", {}).get("stillness/code.ccp", {}).get("sha256") != archive):
        raise ValueError(f"Exact {target_build} native catalog identity and source-preservation proof required")
    proof = {"build": target_build, "archiveSHA256": archive,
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


def crosswalk(source_types, tables, target_build=TARGET_BUILD):
    types, groups, categories, graphics = tables
    result = {}
    for key, original in source_types.items():
        entry = types.get(int(key), {})
        group_id, graphic_id = entry.get("groupID"), entry.get("graphicID")
        category_id = groups.get(group_id, {}).get("categoryID")
        if (group_id != original["sourceGroupID"] or graphic_id != original["sourceGraphicID"] or
                category_id != original["targetCategoryID"] or category_id not in categories or graphic_id not in graphics):
            raise ValueError(f"Incompatible {target_build} celestial group, category, or graphic for type {key}")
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


def compose(world, recovered_world, proof, tables, target_build=TARGET_BUILD):
    digest_source = world["source"]
    types = crosswalk(digest_source["typeCrosswalk"], tables, target_build)
    counts = geometry_counts(world, types)
    source_profile = f"3551616-fsd-for-{target_build}-v1"
    revision = f"3551616-fsd-to-{target_build}-v1"
    source = {
        **digest_source, "profile": source_profile, "recoveredWorld": recovered_world,
        "targetCatalogProof": proof, "typeCrosswalk": types,
    }
    recovery = "Carry geometry from the byte-identical historical 3551616 FSD world, preserving its declared conversion rules."
    if target_build == 3767371:
        source["recoveredWorld"] = {**recovered_world, "upstreamWorld": digest_source["recoveredWorld"]}
        recovery = "Carry 3551616 FSD geometry from the byte-verified 3712181 composition, preserving its declared conversion rules."
    policy = {
        **world["conversionPolicy"],
        "donorRecovery": recovery,
        "targetCatalog": f"Validate every used type against the {target_build} group, category, graphic and radius. Retain authored coordinates and radii, use the target type radius for stations and scene markers.",
    }
    world.update(targetBuild=target_build, source=source, conversionPolicyRevision=revision,
                 conversionPolicy=policy)
    for station in world["stations"]:
        station["radius"] = types[str(station["typeID"])]["targetRadius"]
    donor.legacy.validate_world(world)
    profile = {
        "format": "evejs-frontier-world-profile-v1", "id": source_profile, "label": source["label"],
        "conversionPolicyRevision": revision,
        "source": {key: source[key] for key in ("build", "kind", "branch", "digests", "importManifestSHA256", "recoveredWorld")},
        "targetCatalogProof": proof, "typeCrosswalk": types, "conversionPolicy": policy,
    }
    return profile, counts


def build(args):
    target_build = args.build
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
    world, recovered_world = read_donor_world(source, target_build)
    catalog_proof, tables = read_target_catalog(catalog, target_build)
    profile, counts = compose(world, recovered_world, catalog_proof, tables, target_build)
    revision = donor.legacy.write_world(world, output, args.replace)
    result = {
        "format": "evejs-frontier-world-build-v1", "sourceBuild": world["source"]["build"],
        "targetBuild": target_build, "sourceProfile": profile["id"], "conversionPolicyRevision": profile["conversionPolicyRevision"],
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
    parser.add_argument("--build", type=int, choices=TARGET_ARCHIVES, default=TARGET_BUILD)
    for flag in ("--donor-world", "--catalog", "--out", "--report", "--profile"):
        parser.add_argument(flag, type=Path, required=True)
    parser.add_argument("--replace", action="store_true")
    build(parser.parse_args())


if __name__ == "__main__":
    main()
