#!/usr/bin/env python3
"""Export the Stage 1 survey bodies from Stillness 3712181's native voxel generator."""

import argparse
from collections import Counter
import hashlib
import importlib
import json
import math
from pathlib import Path
import sys
from types import ModuleType
import zlib


ROOT = Path(__file__).resolve().parents[2]
BELT = ROOT / "server/src/space/nebulaVoxelStage1Belt3712181.json"
ARCHIVE_SHA256 = "d76a534b1a1f953ffe21aa078467f8ae1434ab29ef4efb5b7971b92065c3c228"
PACKAGE = "spacecomponents.common.components"
HOSTS = {91375: ("ptpd", 77810), 91377: ("sulfide", 77811)}
OSMIUM = ("iridosmine", 78424)
THORIUM = ("aromatic", 78425)
VEINS = ((), (OSMIUM,), (THORIUM,), (OSMIUM, THORIUM))


def load_geometry(archive):
    if sys.version_info[:2] != (3, 12):
        raise ValueError("The 3712181 archive requires CPython 3.12")
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ARCHIVE_SHA256:
            raise ValueError("Expected the audited Stillness 3712181 archive")
    # Namespace stubs limit imports to the pure geometry, recipe and grid
    # modules. They avoid the client bootstrap and rendering extensions.
    for name in ("spacecomponents", "spacecomponents.common", PACKAGE):
        package = ModuleType(name)
        package.__path__ = [f"{archive}/{name.replace('.', '/')}"]
        sys.modules[name] = package
    return tuple(importlib.import_module(f"{PACKAGE}.compositeasteroid_{name}") for name in ("recipe", "shape", "grid"))


def material(name, type_id, weight, morphology="massive"):
    return {"material": name, "typeID": type_id, "weight": weight, "morphology": morphology, "self_affinity": 0}


def grid_for(recipe, recipe_api, shape):
    body = recipe_api.ResolvedBody.from_recipe(recipe, 1)
    cells, _ = shape.build_grid(body.archetype, body.dim, body.radius, body.noise, body.seed, body.profile, body.prefix)
    return cells


def export_template(body, index, seed, recipe_api, shape, grid):
    host = HOSTS[body["carrierTypeID"]]
    vein_types = VEINS[index]
    layers = [{"depthLo": 0.0, "depthHi": 0.34 if vein_types else 1.0, "materials": [material(*host, 1.0)]}]
    if vein_types:
        weight = 0.04
        layers.append({"depthLo": 0.34, "depthHi": 1.0, "materials": [
            material(*host, 1.0 - weight * len(vein_types)),
            *(material(*ore, weight, "vein") for ore in vein_types),
        ]})
    recipe = {"typeID": 95899, "archetype": "differentiated", "dim": 17, "radius": 6.0,
              "spacing": 35.0, "radius_scale": 1.0, "noise": 1.6,
              "seed": seed + index, "prefix": "base", "layers": layers}
    cells = grid_for(recipe, recipe_api, shape)
    extent = max(math.hypot(*(abs(axis) + 0.5 for axis in cell[:3])) for cell in cells)
    spacing = body["radius"] / extent
    scale = spacing / 35.0
    recipe.update(spacing=spacing, radius_scale=scale, noise=1.6 * math.sqrt(scale))
    if grid_for(recipe, recipe_api, shape) != cells:
        raise ValueError("Client radius scaling changed the native voxel layout")

    recipe_api.set_recipe_source(lambda _item_id: recipe)
    native = grid.item_grid(recipe["typeID"], index + 1)
    expected_types = dict((host, *vein_types))
    counts = Counter(cell[3] for cell in cells)
    if native.grid != cells or native.spacing != spacing or native.type_ids != expected_types or set(counts) != set(expected_types):
        raise ValueError("Native client grid or mineral map differs from the exported recipe")
    indices = {next(i for i, cell in enumerate(cells) if cell[3] == name) for name in expected_types}
    bits = bytearray((len(cells) + 7) // 8)
    for i in indices:
        bits[i // 8] |= 1 << (i % 8)
    if set(grid.blob_indices(zlib.compress(bits))) != indices or zlib.decompress(grid.indices_blob(indices, len(cells))) != bits:
        raise ValueError("Native client mined state disagrees with original voxel indices")
    occupied = {cell[:3] for cell in cells}
    for x, y, z, name in cells:
        if name == host[0]:
            continue
        neighbours = ((x - 1, y, z), (x + 1, y, z), (x, y - 1, z), (x, y + 1, z), (x, y, z - 1), (x, y, z + 1))
        if any(point not in occupied for point in neighbours):
            raise ValueError(f"The native generator exposed a {name} vein on the surface")
    print(f"{body['zone']} radius {body['radius']} m: {dict(counts)}")
    return {"zone": body["zone"], "demo": body.get("demo", False), "radius": body["radius"],
            "material": host[0], "yieldTypeID": host[1], "recipe": recipe,
            "cells": [[int(x), int(y), int(z), name] for x, y, z, name in cells]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    belt = json.loads(BELT.read_bytes())
    bodies = belt["nebulaStage1MiningBodies"]
    if len(bodies) != len(VEINS):
        raise ValueError("The survey belt body roster differs from its ore policy")
    geometry = load_geometry(args.archive.resolve(strict=True))
    result = {"format": "evejs-frontier-composite-templates-v1", "clientBuild": 3712181, "archiveSHA256": ARCHIVE_SHA256,
              "templates": [export_template(body, index, belt["fieldSeed"], *geometry) for index, body in enumerate(bodies)]}
    args.out.write_text(json.dumps(result, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
