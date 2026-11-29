#!/usr/bin/env python3
"""Install the local Digital Chemistry recipes into the exact 3712181 archive."""

import argparse
import hashlib
import importlib.util
import json
import marshal
from pathlib import Path
import sys
import types
import zipfile

from patch_frontier_features import rewrite_archive


BUILD = 3712181
MEMBER = "neotype/data.pyc"
SOURCE_SHA256 = "fe5202d7226ef8822978982c433e386315c6c5bb8ed5d56a00e0ab031cb55643"
PREVIOUS_SHA256 = frozenset((
    "eb9e06ecc304abbf5ecc211f41d293a191e1fad0e2cab998cb7fde3eb8919884",
    "094d826e13de8d168dcc00a8d6e395f96578c50944f62f1e58cd875a06fd85cd",
))
ADAPTER = Path(__file__).with_name("legacy_chemistry_3712181_adapter.py")
FRONTIER = Path(__file__).resolve().parents[2] / "server/src/services/frontier"
SOURCE_SENTINEL = b"EVEJS_3712181_LEGACY_CHEMISTRY_ORIGINAL_V1"
ADAPTER_SENTINEL = b"EVEJS_3712181_LEGACY_CHEMISTRY_ADAPTER_V1"
CATALOG_SENTINEL = b"EVEJS_3712181_LEGACY_CHEMISTRY_CATALOG_V1"


def _read_catalog(name):
    return json.loads((FRONTIER / name).read_text(encoding="utf-8"))


def _legacy_blueprint(legacy, facility_id, recipe_id):
    assignment = next((row for row in legacy["facilities"][facility_id]["blueprints"]
                       if row["blueprintID"] == recipe_id), None)
    if assignment is None:
        raise ValueError(f"Missing blueprint {recipe_id} at historical facility {facility_id}")
    return assignment, legacy["blueprints"][str(recipe_id)]


def _shipyard_blueprint(legacy, shipyards, depots, facility_id, recipe_id):
    runner = shipyards["runner"]
    if recipe_id == runner["configuration"]["blueprintID"]:
        return runner["configuration"], runner["source"]
    hull_type_id = recipe_id - 10_000_000
    creation = shipyards["creation"].get(str(hull_type_id))
    if creation is not None:
        cost = creation["localCost"] if "localCost" in creation else depots[str(hull_type_id)]["cost"]
        assignment = {"maxInputRuns": 1, "maxOutputRuns": 1}
        blueprint = {"inputs": [{"typeID": int(type_id), "quantity": cost[type_id]} for type_id in sorted(cost, key=int)],
                     "outputs": [{"typeID": hull_type_id, "quantity": 1}], "runTime": creation["runTime"]}
        return assignment, blueprint
    source_id = shipyards["legacyAssignmentSources"].get(facility_id, {}).get(str(recipe_id), facility_id)
    return _legacy_blueprint(legacy, str(source_id), recipe_id)


def local_recipe_catalog():
    selected = _read_catalog("data/legacyChemistryBlueprints3712181.json")
    legacy = _read_catalog("industryStaticData.json")
    retail = _read_catalog("data/chemistry3712181.json")
    shipyards = _read_catalog("data/localShipyardBlueprints3712181.json")
    depots = _read_catalog("data/creationShipBuildRecipes3693609.json")
    retail_ids = {row["recipe_id"] for row in retail["recipes"]}
    definitions = {}
    catalog = {}
    for facility_id in (*selected.keys(), *shipyards["facilities"].keys()):
        if facility_id in retail["facilities"]:
            raise ValueError(f"Local Digital Chemistry facility {facility_id} already exists in retail")
        recipes = {}
        is_shipyard = facility_id in shipyards["facilities"]
        labels = shipyards["labels"] if is_shipyard else selected[facility_id]
        recipe_ids = (shipyards["facilities"][facility_id]["blueprintIDs"] if is_shipyard else map(int, labels))
        for recipe_id in recipe_ids:
            if recipe_id in retail_ids or recipe_id in recipes:
                raise ValueError(f"Duplicate Digital Chemistry recipe {recipe_id} at {facility_id}")
            assignment, definition = (_shipyard_blueprint(legacy, shipyards, depots, facility_id, recipe_id)
                                      if is_shipyard else _legacy_blueprint(legacy, facility_id, recipe_id))
            transforms = []
            for slot, output in enumerate(definition["outputs"]):
                type_id = str(output["typeID"])
                for property_id in retail["propertyRanges"].get(type_id, {}):
                    # The historical recipe produces a stock item. Use its
                    # native defaults for outputs with authored properties.
                    transforms.append({"outputIndex": slot, "propertyID": int(property_id),
                                       "op": "fixed", "fixedValue": retail["defaultProperties"][type_id][property_id]})
            row = {"duration": definition["runTime"], "nameID": labels[str(recipe_id)]["nameID"],
                   "inputs": definition["inputs"], "outputs": definition["outputs"], "transforms": transforms}
            if definitions.setdefault(recipe_id, row) != row:
                raise ValueError(f"Inconsistent definitions for shared Digital Chemistry recipe {recipe_id}")
            recipes[recipe_id] = {**row, "maxMultiplier": min(assignment["maxInputRuns"], assignment["maxOutputRuns"])}
        catalog[int(facility_id)] = recipes
    return catalog


def patched_member(source):
    original = marshal.loads(source[16:])
    adapter = compile(ADAPTER.read_text(encoding="utf-8"), "evejs/legacy_chemistry_3712181_adapter.py",
                      "exec", dont_inherit=True)
    wrapper = compile(
        "import marshal as _evejs_legacy_chemistry_marshal\n"
        "exec(_evejs_legacy_chemistry_marshal.loads(b'EVEJS_3712181_LEGACY_CHEMISTRY_ORIGINAL_V1'[16:]))\n"
        "exec(_evejs_legacy_chemistry_marshal.loads(b'EVEJS_3712181_LEGACY_CHEMISTRY_ADAPTER_V1'))\n"
        "_evejs_install_legacy_chemistry(globals(), _evejs_legacy_chemistry_marshal.loads("
        "b'EVEJS_3712181_LEGACY_CHEMISTRY_CATALOG_V1'))\n"
        "del _evejs_legacy_chemistry_marshal\n",
        original.co_filename, "exec", dont_inherit=True,
    )
    replacements = {SOURCE_SENTINEL: source, ADAPTER_SENTINEL: marshal.dumps(adapter),
                    CATALOG_SENTINEL: marshal.dumps(local_recipe_catalog())}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return source[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def _inspect_archive(archive, build):
    if build != BUILD or sys.version_info[:2] != (3, 12):
        raise ValueError("Local Digital Chemistry recipes require build 3712181 and Python 3.12")
    with zipfile.ZipFile(archive) as handle:
        members = [entry for entry in handle.infolist() if entry.filename == MEMBER]
        if len(members) != 1:
            raise ValueError(f"Expected exactly one {MEMBER}")
        data = handle.read(members[0])
    if len(data) < 16 or data[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Unexpected Digital Chemistry catalog bytecode header")
    member_hash = hashlib.sha256(data).hexdigest()
    if member_hash == SOURCE_SHA256:
        return "source", data
    wrapper = marshal.loads(data[16:])
    if isinstance(wrapper, types.CodeType):
        originals = [value for value in wrapper.co_consts if isinstance(value, bytes)
                     and hashlib.sha256(value).hexdigest() == SOURCE_SHA256]
        if len(originals) == 1:
            if member_hash in PREVIOUS_SHA256:
                return "outdated", originals[0]
            if patched_member(originals[0]) == data:
                return "patched", originals[0]
    raise ValueError("Digital Chemistry catalog differs from the exact 3712181 source and patch")


def inspect_archive(archive, build=BUILD):
    return _inspect_archive(archive, build)[0]


def expected_member_hashes(source_archive):
    state, source = _inspect_archive(source_archive, BUILD)
    if state != "source":
        raise ValueError("Expected the retail Digital Chemistry catalog")
    return {MEMBER: hashlib.sha256(patched_member(source)).hexdigest()}


def patch_archive(archive, build=BUILD):
    state, source = _inspect_archive(archive, build)
    if state in ("source", "outdated"):
        rewrite_archive(archive, {MEMBER: patched_member(source)})
    if inspect_archive(archive, build) != "patched":
        raise ValueError("Local Digital Chemistry catalog patch verification failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=[BUILD], required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not args.check:
        patch_archive(args.archive, args.build)
    print(inspect_archive(args.archive, args.build))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, EOFError, KeyError, TypeError, zipfile.BadZipFile) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
