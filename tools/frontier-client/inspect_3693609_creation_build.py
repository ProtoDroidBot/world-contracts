#!/usr/bin/env python3
"""Read exact3693609 Creation build literals without importing client modules."""
import argparse
import dis
import hashlib
import importlib.util
import json
import marshal
from pathlib import Path
import sys
import types
import zipfile

ARCHIVE = "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512"
MEMBERS = {
    "inventorycommon/const.pyc": "9a614ae4b2c0ed0fb0c73c8a584930d605b87ee326b5d6acdcf2e45c54b9131b",
    "frontier/base_building/common/build/util.pyc": "7d2b7f1d14fcff19488430f5df1941130ae9e6a6fa3021d43da3525c0f08e1b6",
    "frontier/base_building/client/build/util.pyc": "44fe0ac48be8baf83ac6906827e8be9029d096d72b995f416a28a6e8c8d74e3c",
    "frontier/base_building/client/construction_site/controllers.pyc": "f12d4703edf41813a035f9784cb202a74aba53b16ea70d7cf25ed682323f543c",
    "frontier/smart_assemblies/client/assembly_deposit_controller.pyc": "011d5e96edb58e05dc66af90b49c952960ed1fc190181db696cf12eec3a30b7d",
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect(archive, catalog):
    assert sys.version_info[:2] == (3, 12), "Exact CPython3.12 required"
    assert sha(archive) == ARCHIVE, "Unexpected source archive"
    codes = {}
    with zipfile.ZipFile(archive) as source:
        for name, expected in MEMBERS.items():
            entries = [item for item in source.infolist() if item.filename == name]
            assert len(entries) == 1, name
            data = source.read(entries[0])
            assert hashlib.sha256(data).hexdigest() == expected and data[:4] == importlib.util.MAGIC_NUMBER, name
            codes[name] = marshal.loads(data[16:])
    constants = {}
    instructions = [i for i in dis.get_instructions(codes["inventorycommon/const.pyc"]) if i.opname != "EXTENDED_ARG"]
    wanted = {"typeCreationReiverBuilt", "typeCreation", "typeCreationExplorer", "typeCreationUtility"}
    for previous, current in zip(instructions, instructions[1:]):
        if current.opname == "STORE_NAME" and current.argval in wanted:
            assert previous.opname == "LOAD_CONST" and type(previous.argval) is int
            constants[current.argval] = previous.argval
    assert set(constants) == wanted
    # This is a tiny literal-declaration reader, not eval/exec of client code.
    namespace, stack, proof = {"inv_const": constants}, [], []
    code = codes["frontier/base_building/common/build/util.pyc"]
    for item in dis.get_instructions(code):
        if not (124 <= item.offset <= 238 or 260 <= item.offset <= 462):
            continue
        op, value = item.opname, item.argval
        if op == "LOAD_CONST": stack.append(value)
        elif op == "LOAD_NAME": stack.append(namespace[value])
        elif op == "LOAD_ATTR": stack.append(stack.pop()[value])
        elif op == "BUILD_MAP":
            pairs = stack[-2 * item.arg:] if item.arg else []
            if item.arg: del stack[-2 * item.arg:]
            result = dict(zip(pairs[::2], pairs[1::2]))
            assert len(result) == item.arg
            stack.append(result)
        elif op == "STORE_NAME": namespace[value] = stack.pop()
        else: raise ValueError("Unsupported literal declaration instruction: " + op)
        proof.append({"offset": item.offset, "opcode": op, "value": value})
    assert not stack
    sites, recipes = namespace["_CREATION_SHIP_CONSTRUCTION_SITE_TYPES"], namespace["_CREATION_SHIP_BUILD_RECIPES"]
    assert set(sites) == set(recipes) == {95276, 97520, 98269, 98324}
    manifest = json.loads((catalog / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["build"] == 3693609
    tables = {}
    for name in ["types.jsonl", "spaceComponentsByType.jsonl"]:
        file = catalog / name
        assert sha(file) == manifest["outputs"][name]["sha256"]
        tables[name] = {row["_key"]: row for row in map(json.loads, file.open(encoding="utf-8"))}
    rows = []
    for type_id in sorted(sites):
        row = tables["types.jsonl"][type_id]
        rows.append({"typeID": type_id, "name": row["name"]["en"], "groupID": row["groupID"],
                     "constructionSiteTypeID": sites[type_id], "materialCost": recipes[type_id],
                     "shipComponents": tables["spaceComponentsByType.jsonl"][type_id],
                     "siteComponents": tables["spaceComponentsByType.jsonl"][sites[type_id]]})
    assert sha(archive) == ARCHIVE
    return {"format": "evejs-3693609-creation-ship-build-evidence-v1", "build": 3693609,
            "sourceArchiveSha256": ARCHIVE, "members": MEMBERS, "clientModulesExecuted": False,
            "targetCatalogManifestSha256": sha(catalog / "manifest.json"), "shipConstants": constants,
            "recipes": rows, "materialConstants": {key: value for key, value in namespace.items() if key.endswith("_TYPE_ID")},
            "declarationInstructions": proof,
            "workflow": {"placementRPC": "deploymentMgr.build_deployable(type_id, position, rotation)",
                "sitePlacementMaterialGate": "BuildEntryController._get_error requires materials only when site_type_id is None; these ships have explicit construction-site types",
                "depotDescriptionLiteral": "Deposit the required items to begin construction.",
                "deposit": "AssemblyDepositController.deposit calls assemblyConstruction.deposit_items(inventory_id, qty_by_type_id, preferred_item_ids)",
                "progress": "assemblyConstruction.get_deposited_items_by_type()",
                "duration": "get_build_time_for_type_id reads activate.durationSeconds, default1; supplied ship/site components have no activate component, so UI fallback1second is not an authored server production duration",
                "qa": "Separate roleQA menu creates materials through SlashCmd /create; it is not a free-final-ship production rule"},
            "authority": "Receipt records client source contracts only; server must validate ownership, material quantities, placement and atomic completion. No live inventory or client stage changed."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    output = args.out.resolve()
    assert not output.is_relative_to(args.archive.resolve().parent.parent) and not output.is_relative_to(args.catalog.resolve())
    result = inspect(args.archive, args.catalog)
    result["reproduce"] = "_local/frontier-contract-python312/Scripts/python.exe -I -B tools/frontier-client/inspect_3693609_creation_build.py --archive clientbuilds/E6C7mc-Stillness-3693609/stillness/code.ccp --catalog _local/frontier-catalogs/3693609 --out docs/client-builds/E6C7mc-Stillness-3693609/creation-ship-build-evidence.json"
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "shipTypes": len(result["recipes"]), "clientModulesExecuted": False}))


if __name__ == "__main__":
    main()
