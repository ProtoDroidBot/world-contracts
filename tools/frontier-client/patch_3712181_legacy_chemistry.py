#!/usr/bin/env python3
"""Install local Digital Chemistry recipes into a verified Stillness archive."""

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
from prepare_3767371_rasp_berth_catalog import (
    MEMBER_SHA256 as TARGET_SOURCE_SHA256,
    patched_member as patched_rasp_berth_member,
    read_recipe as read_rasp_berth_recipe,
    recipe_catalog as rasp_berth_catalog,
)


BUILD = 3712181
TARGET_BUILD = 3767371
MEMBER = "neotype/data.pyc"
SOURCE_SHA256 = "fe5202d7226ef8822978982c433e386315c6c5bb8ed5d56a00e0ab031cb55643"
RECIPE_MEMBER = "neotype/recipecatalog.pyc"
RECIPE_SOURCE_SHA256 = "044eeb665b8a3acd2390c822e2f9a8f81e4affb2522c29e128514288c99957d1"
MEMBERS = (MEMBER, RECIPE_MEMBER)
SOURCE_HASHES = {
    BUILD: (SOURCE_SHA256, RECIPE_SOURCE_SHA256),
    TARGET_BUILD: (TARGET_SOURCE_SHA256, "64c44b9572c4a84dcd7e9f9c6ccf430cfa3cafd1ee46404e1c62192efc8e04ae"),
}
PREVIOUS_SHA256 = frozenset((
    "eb9e06ecc304abbf5ecc211f41d293a191e1fad0e2cab998cb7fde3eb8919884",
    "094d826e13de8d168dcc00a8d6e395f96578c50944f62f1e58cd875a06fd85cd",
    "ffe43f1b0fd2297eb929701e81f36d400c9c4e395f98a7517604d8c8472dda71",
    "ff79897ab27c43da6b786711d3ce476034c16368c161872e985b2cacd953353a",
    "8cb4ac3db2e4d7050141687fef706724c4a8cbad3b35cdc8423dc71d50ff5617",
    "20f4d952b0b03e492e2fea6ad506d53ce633ad30d15b16ebd2dd36f46b6fcb6d",
    "5b52724c418178c3c5fe6cf159565f78ed4e9fa4ce1ce678a56f5b75bbd36b6b",
    "66f58dca8e355232568b110c9c9bb2db5c1ae584db1f26fb553cc0a8d72a2eea",
    "5d3f85467a49be713cd5acac690b8637eafafed6b83c005fc5da92266d24a30b",
    "d4f69ce4817568d5eb0fdc35e0ecebe5738f8ae9144931bc4ae5abf527b902eb",
))
PREVIOUS_PATCHED_PAIRS = frozenset((
    ("d4f69ce4817568d5eb0fdc35e0ecebe5738f8ae9144931bc4ae5abf527b902eb",
     "bd2c84af95a0620f0d28bbaad91b678f4e778123da3c758f0657c0a4505e8bbd"),
    ("3cca2d16e1a5f77ffb2a22ecf2b09e7b0103f70b8d35379b86975161d0af64f3",
     "bd2c84af95a0620f0d28bbaad91b678f4e778123da3c758f0657c0a4505e8bbd"),
))
PREVIOUS_TARGET_PATCHED_PAIRS = frozenset((
    ("46b74b105d9887b6afb20757b875b96263179830c9a479e77e25dd5eb3405c8b",
     "58708d932045302dfb919802ad253ed7a30bf928a036fcb9b7f658cf4543ac23"),
    ("58a7e3534c874e1f61dd2aaacf3b759c4348702eea7bfdaec611928c671c5457",
     "58708d932045302dfb919802ad253ed7a30bf928a036fcb9b7f658cf4543ac23"),
    ("4544b1ae11621c0d9910631f923ab63c956471aa59f6d799e29f0d1bced1cd2f",
     "58708d932045302dfb919802ad253ed7a30bf928a036fcb9b7f658cf4543ac23"),
))
ADAPTER = Path(__file__).with_name("legacy_chemistry_3712181_adapter.py")
RECIPE_ADAPTER = Path(__file__).with_name("legacy_chemistry_3712181_recipe_adapter.py")
FRONTIER = Path(__file__).resolve().parents[2] / "server/src/services/frontier"
LOCAL_MANUFACTURING_RECIPES = ("data/exotronicProcessorRecipe3712181.json", "data/optionalInputUpgradeRecipe3712181.json")
TARGET_LEGACY_SHIPYARD_RECIPES = "data/legacyShipyardRecipes3767371.json"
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


def _legacy_recipe_type(selected, recipe_id, definition):
    blueprint_id = str(recipe_id)
    if blueprint_id in selected["87161"]:
        return "reprocessing"
    if blueprint_id in selected["87162"]:
        return "manufacturing"
    primary = definition.get("primaryTypeID")
    input_primary = any(item["typeID"] == primary for item in definition["inputs"])
    output_primary = any(item["typeID"] == primary for item in definition["outputs"])
    return "reprocessing" if input_primary and not output_primary else "manufacturing"


def local_recipe_catalog(build=BUILD):
    selected = _read_catalog("data/legacyChemistryBlueprints3712181.json")
    legacy = _read_catalog("industryStaticData.json")
    retail = _read_catalog(f"data/chemistry{build}.json")
    shipyards = _read_catalog("data/localShipyardBlueprints3712181.json")
    depots = _read_catalog("data/creationShipBuildRecipes3693609.json")
    rasp_berth = rasp_berth_catalog(read_rasp_berth_recipe()) if build == TARGET_BUILD else {}
    retail_ids = {row["recipe_id"] for row in retail["recipes"]}
    definitions = {}
    catalog = {}
    for facility_id in (*selected.keys(), *shipyards["facilities"].keys()):
        recipes = {}
        is_shipyard = facility_id in shipyards["facilities"]
        labels = shipyards["labels"] if is_shipyard else selected[facility_id]
        recipe_ids = (shipyards["facilities"][facility_id]["blueprintIDs"] if is_shipyard else map(int, labels))
        target_recipes = rasp_berth.get(int(facility_id), {})
        for recipe_id in recipe_ids:
            if recipe_id in retail_ids or recipe_id in recipes:
                raise ValueError(f"Duplicate Digital Chemistry recipe {recipe_id} at {facility_id}")
            if recipe_id in target_recipes:
                row = target_recipes[recipe_id]
                recipes[recipe_id] = {**row, "primaryTypeID": row["outputs"][0]["typeID"]}
                continue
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
            label = labels[str(recipe_id)]
            row = {"duration": definition["runTime"], "nameID": label["nameID"], "name": label["name"],
                   "recipeType": _legacy_recipe_type(selected, recipe_id, definition),
                   "primaryTypeID": definition.get("primaryTypeID", definition["outputs"][0]["typeID"]),
                   "inputs": definition["inputs"], "outputs": definition["outputs"], "transforms": transforms}
            if definitions.setdefault(recipe_id, row) != row:
                raise ValueError(f"Inconsistent definitions for shared Digital Chemistry recipe {recipe_id}")
            recipes[recipe_id] = {**row, "maxMultiplier": min(assignment["maxInputRuns"], assignment["maxOutputRuns"])}
        catalog[int(facility_id)] = recipes
    fitted = {int(target): source for target, source in
              _read_catalog("data/fittedChemistryLegacyFacilities3712181.json").items()}
    heavy_modules = _read_catalog("data/heavyCreationModules3712181.json")
    fitted.update({module["typeID"]: module["assemblyTypeID"] for module in heavy_modules})
    for target_id, source_id in fitted.items():
        # Only the converted rows are shared. Each fitted module keeps the
        # native assignments from its own RecipeFacilitiesData entry.
        catalog[target_id] = catalog[source_id]
    for target_id, source_id in _read_catalog("data/fieldChemistryEquivalentFacilities3712181.json").items():
        field_rows = catalog[int(target_id)]
        # Portable facilities retain their own limits on shared recipes.
        for recipe_id, row in catalog[source_id].items():
            field_rows.setdefault(recipe_id, row)

    # Add new recipes after historical assignments have been shared with fitted printers.
    manufacturing = [_read_catalog(filename) for filename in LOCAL_MANUFACTURING_RECIPES]
    if build == TARGET_BUILD:
        manufacturing.extend(_read_catalog(TARGET_LEGACY_SHIPYARD_RECIPES))
    for recipe in manufacturing:
        recipe_id = recipe["recipeID"]
        if recipe_id in retail_ids or recipe_id in definitions or str(recipe_id) in legacy["blueprints"]:
            raise ValueError(f"Duplicate local manufacturing recipe {recipe_id}")
        facility_ids = recipe["facilityTypeIDs"] if "facilityTypeIDs" in recipe else [recipe["facilityTypeID"]]
        row = {"duration": recipe["duration"], "nameID": None, "name": recipe["name"],
               "recipeType": "manufacturing", "inputs": recipe["inputs"], "outputs": recipe["outputs"],
               "transforms": [], "maxMultiplier": recipe["maxMultiplier"]}
        definitions[recipe_id] = row
        for facility_id in facility_ids:
            if facility_id not in catalog and str(facility_id) not in retail["facilities"]:
                raise ValueError(f"Invalid local manufacturing recipe {recipe_id} at facility {facility_id}")
            catalog[facility_id] = {**catalog.get(facility_id, {}), recipe_id: row}
    return catalog


def patched_member(source, build=BUILD):
    original = marshal.loads(source[16:])
    adapter = compile(ADAPTER.read_text(encoding="utf-8"), "evejs/legacy_chemistry_3712181_adapter.py",
                      "exec", dont_inherit=True)
    wrapper = compile(
        "import marshal as _evejs_legacy_chemistry_marshal\n"
        "exec(_evejs_legacy_chemistry_marshal.loads(b'EVEJS_3712181_LEGACY_CHEMISTRY_ORIGINAL_V1'[16:]))\n"
        "exec(_evejs_legacy_chemistry_marshal.loads(b'EVEJS_3712181_LEGACY_CHEMISTRY_ADAPTER_V1'))\n"
        "_evejs_install_legacy_chemistry(globals(), **_evejs_legacy_chemistry_marshal.loads("
        "b'EVEJS_3712181_LEGACY_CHEMISTRY_CATALOG_V1'))\n"
        "del _evejs_legacy_chemistry_marshal\n",
        original.co_filename, "exec", dont_inherit=True,
    )
    aliases = _read_catalog("data/fieldChemistryEquivalentFacilities3712181.json")
    overlay = {
        "catalog": local_recipe_catalog(build),
        "facility_aliases": {int(key): val for key, val in aliases.items()},
    }
    replacements = {SOURCE_SENTINEL: source, ADAPTER_SENTINEL: marshal.dumps(adapter),
                    CATALOG_SENTINEL: marshal.dumps(overlay)}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return source[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def patched_recipe_member(source):
    original = marshal.loads(source[16:])
    adapter = compile(RECIPE_ADAPTER.read_text(encoding="utf-8"), "evejs/legacy_chemistry_3712181_recipe_adapter.py",
                      "exec", dont_inherit=True)
    wrapper = compile(
        "import marshal as _evejs_chemistry_recipe_marshal\n"
        "exec(_evejs_chemistry_recipe_marshal.loads(b'EVEJS_3712181_CHEMISTRY_RECIPE_ORIGINAL_V1'[16:]))\n"
        "exec(_evejs_chemistry_recipe_marshal.loads(b'EVEJS_3712181_CHEMISTRY_RECIPE_ADAPTER_V1'))\n"
        "del _evejs_chemistry_recipe_marshal\n",
        original.co_filename, "exec", dont_inherit=True,
    )
    replacements = {b"EVEJS_3712181_CHEMISTRY_RECIPE_ORIGINAL_V1": source,
                    b"EVEJS_3712181_CHEMISTRY_RECIPE_ADAPTER_V1": marshal.dumps(adapter)}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return source[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def _embedded_original(member, source_hash):
    wrapper = marshal.loads(member[16:])
    if isinstance(wrapper, types.CodeType):
        originals = [value for value in wrapper.co_consts if isinstance(value, bytes)
                     and hashlib.sha256(value).hexdigest() == source_hash]
        if len(originals) == 1:
            return originals[0]


def _inspect_archive(archive, build):
    if build not in SOURCE_HASHES or sys.version_info[:2] != (3, 12):
        raise ValueError("Local Digital Chemistry recipes require an exact Stillness build and Python 3.12")
    source_hash, recipe_source_hash = SOURCE_HASHES[build]
    payloads = {}
    with zipfile.ZipFile(archive) as handle:
        for member in MEMBERS:
            entries = [entry for entry in handle.infolist() if entry.filename == member]
            if len(entries) != 1:
                raise ValueError(f"Expected exactly one {member}")
            payload = handle.read(entries[0])
            if len(payload) < 16 or payload[:4] != importlib.util.MAGIC_NUMBER:
                raise ValueError(f"Unexpected Digital Chemistry bytecode header for {member}")
            payloads[member] = payload

    catalog, recipe = (payloads[member] for member in MEMBERS)
    catalog_hash = hashlib.sha256(catalog).hexdigest()
    recipe_hash = hashlib.sha256(recipe).hexdigest()
    if recipe_hash == recipe_source_hash:
        if catalog_hash == source_hash:
            return "source", payloads
        if build == BUILD and catalog_hash in PREVIOUS_SHA256:
            original = _embedded_original(catalog, source_hash)
            if original is not None:
                return "outdated", {MEMBER: original, RECIPE_MEMBER: recipe}
        if build == TARGET_BUILD:
            original = _embedded_original(catalog, source_hash)
            if original is not None and patched_rasp_berth_member(original, read_rasp_berth_recipe()) == catalog:
                return "outdated", {MEMBER: original, RECIPE_MEMBER: recipe}
    elif catalog_hash != source_hash:
        original = _embedded_original(catalog, source_hash)
        recipe_original = _embedded_original(recipe, recipe_source_hash)
        if original is not None and recipe_original is not None:
            originals = {MEMBER: original, RECIPE_MEMBER: recipe_original}
            if _replacements(originals, build) == payloads:
                return "patched", originals
            previous_pairs = PREVIOUS_TARGET_PATCHED_PAIRS if build == TARGET_BUILD else PREVIOUS_PATCHED_PAIRS
            if (catalog_hash, recipe_hash) in previous_pairs:
                return "outdated", originals
    raise ValueError(f"Digital Chemistry catalog differs from the exact {build} source and patch")


def inspect_archive(archive, build=BUILD):
    return _inspect_archive(archive, build)[0]


def expected_member_hashes(source_archive, build=BUILD):
    state, source = _inspect_archive(source_archive, build)
    if state != "source":
        raise ValueError("Expected the retail Digital Chemistry catalog")
    return {name: hashlib.sha256(payload).hexdigest() for name, payload in _replacements(source, build).items()}


def _replacements(source, build=BUILD):
    return {
        MEMBER: patched_member(source[MEMBER], build),
        RECIPE_MEMBER: patched_recipe_member(source[RECIPE_MEMBER]),
    }


def patch_archive(archive, build=BUILD):
    state, source = _inspect_archive(archive, build)
    if state in ("source", "outdated"):
        rewrite_archive(archive, _replacements(source, build))
    if inspect_archive(archive, build) != "patched":
        raise ValueError("Local Digital Chemistry catalog patch verification failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=SOURCE_HASHES, required=True)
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
