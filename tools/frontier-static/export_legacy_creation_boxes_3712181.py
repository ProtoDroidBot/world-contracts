"""Export exact legacy ship module IDs for 3712181 Creation boxes and turrets."""

import argparse
from hashlib import sha256
import json
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
BUILD = 3712181
CAPACITOR_TYPE_ID = 95325
CAPACITOR_MESH = "res:/dx9/model/ui/creation/module_placeholder/capacitor.red"
MODULE_CATEGORY_ID = 7
SLOT_EFFECT_NAMES = frozenset(("hiPower", "medPower", "loPower", "rigSlot", "engineSlot"))
TURRET_EFFECT_NAMES = frozenset(("hiPower", "turretFitted"))
MINING_EFFECT_NAME = "miningLaser"
DISINTEGRATOR_EFFECT_NAME = "targetDisintegratorAttack"
CHARGE_GROUP_NAMES = frozenset(f"chargeGroup{index}" for index in range(1, 6))
DEFAULT_CATALOG = REPO / "_local/frontier-catalogs/3712181"
DEFAULT_OUTPUT = REPO / "server/src/services/frontier/data/legacyCreationBoxes3712181.json"


def export(catalog):
    manifest = json.loads((catalog / "manifest.json").read_bytes())
    if manifest["build"] != BUILD:
        raise ValueError(f"Expected a {BUILD} catalog")

    def read_rows(name):
        filename = f"{name}.jsonl"
        data = (catalog / filename).read_bytes()
        if sha256(data).hexdigest() != manifest["outputs"][filename]["sha256"]:
            raise ValueError(f"Catalog hash mismatch for {filename}")
        return (json.loads(line) for line in data.splitlines())

    types = {row["_key"]: row for row in read_rows("types")}
    groups = {row["_key"]: row["categoryID"] for row in read_rows("groups")}
    modules = {row["_key"]: row for row in read_rows("creationModules")}
    effect_names = SLOT_EFFECT_NAMES | TURRET_EFFECT_NAMES | {MINING_EFFECT_NAME, DISINTEGRATOR_EFFECT_NAME}
    effects = {
        row["effectName"]: row["_key"]
        for row in read_rows("dogmaEffects")
        if row["effectName"] in effect_names
    }
    if effects.keys() != effect_names:
        raise ValueError("The catalog is missing a legacy ship fitting effect")
    charge_groups = {
        row["name"]: row["_key"]
        for row in read_rows("dogmaAttributes")
        if row["name"] in CHARGE_GROUP_NAMES
    }
    if charge_groups.keys() != CHARGE_GROUP_NAMES:
        raise ValueError("The catalog is missing charge group attributes")

    capacitor = modules[CAPACITOR_TYPE_ID]
    graphic_id = types[CAPACITOR_TYPE_ID]["graphicID"]
    graphic = next(row for row in read_rows("graphics") if row["_key"] == graphic_id)
    if (
        capacitor["occupancy"] != {"length": 1, "width": 2, "height": 3}
        or graphic["graphicFile"] != CAPACITOR_MESH
    ):
        raise ValueError("The stock capacitor geometry differs from the 3712181 box donor")

    slot_effect_ids = {effects[name] for name in SLOT_EFFECT_NAMES}
    turret_effect_ids = {effects[name] for name in TURRET_EFFECT_NAMES}
    charge_group_ids = set(charge_groups.values())
    box_ids = []
    turret_ids = []
    mining_turret_ids = []
    ammoless_mining_turret_ids = []
    disintegrator_turret_ids = []
    for row in read_rows("typeDogma"):
        type_id = row["_key"]
        item_type = types.get(type_id)
        if item_type is None or groups[item_type["groupID"]] != MODULE_CATEGORY_ID or type_id in modules:
            continue
        item_effect_ids = {effect["effectID"] for effect in row["dogmaEffects"]}
        if turret_effect_ids.issubset(item_effect_ids):
            turret_ids.append(type_id)
            if effects[MINING_EFFECT_NAME] in item_effect_ids:
                mining_turret_ids.append(type_id)
                if not any(
                    attr["attributeID"] in charge_group_ids and attr["value"] > 0
                    for attr in row["dogmaAttributes"]
                ):
                    ammoless_mining_turret_ids.append(type_id)
            elif effects[DISINTEGRATOR_EFFECT_NAME] in item_effect_ids:
                disintegrator_turret_ids.append(type_id)
        elif slot_effect_ids.intersection(item_effect_ids):
            box_ids.append(type_id)
    return {
        "build": BUILD,
        "revision": 2,
        "mesh_type_id": CAPACITOR_TYPE_ID,
        "graphic_id": graphic_id,
        "legacy_box_type_ids": sorted(box_ids),
        "legacy_turret_type_ids": sorted(turret_ids),
        "legacy_mining_turret_type_ids": sorted(mining_turret_ids),
        "legacy_ammoless_mining_turret_type_ids": sorted(ammoless_mining_turret_ids),
        "legacy_disintegrator_turret_type_ids": sorted(disintegrator_turret_ids),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--check", action="store_true", help="Compare to the existing catalog")
    args = parser.parse_args()
    catalog = export(args.catalog)
    if args.check:
        if json.loads(args.out.read_bytes()) != catalog:
            parser.exit(1, f"Generated legacy module catalog differs from {args.out}\n")
    else:
        args.out.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(catalog['legacy_box_type_ids'])} legacy Creation box types and "
          f"{len(catalog['legacy_turret_type_ids'])} legacy Creation turret types")


if __name__ == "__main__":
    main()
