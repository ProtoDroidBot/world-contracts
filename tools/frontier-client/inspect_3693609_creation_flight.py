#!/usr/bin/env python3
"""Run bounded pure exact369 fuel/derived-cap bytecode against pinned catalogs.

Only three reviewed function code objects execute, with standard math and a
recording dogma-modifier stub. No packaged modules or native engine are loaded.
"""
import argparse
import dis
import hashlib
import json
import marshal
from pathlib import Path
import sys
import types
import zipfile
import math

ARCHIVE_SHA = "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512"
MEMBERS = {
    "frontier/creation/common/dogma_item.pyc": "9300a8752357ebb37244250ba74e7155daf9dc3e066a4d76b02fca7ff809a4aa",
    "frontier/jump_drive/common/jump_drive_fuel_cost.pyc": "b0da58b6edf0da19e7d8945df527b79310d3b07ba7ac52d45da56a51bb92fb05",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def walk(code):
    yield code
    for value in code.co_consts:
        if isinstance(value, types.CodeType):
            yield from walk(value)


def inspect(archive, catalog):
    require(sys.version_info[:2] == (3, 12), "CPython3.12 is required")
    before = sha(archive.read_bytes())
    require(before == ARCHIVE_SHA, "Exact original369 archive required")
    manifest_bytes = (catalog / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    require(manifest["source"]["before"] == manifest["source"]["after"], "Catalog source receipts differ")
    require(manifest["source"]["before"]["files"]["stillness/code.ccp"]["sha256"] == ARCHIVE_SHA,
            "Catalog is not pinned to the exact369 archive")
    receipts, tables = {}, {}
    for name in ("creationTemplates", "typeDogma", "dogmaEffects", "dogmaAttributes"):
        filename = name + ".jsonl"
        raw = (catalog / filename).read_bytes()
        require(sha(raw) == manifest["outputs"][filename]["sha256"], "Catalog output pin changed: " + name)
        receipts[filename] = {"sha256": sha(raw), "bytes": len(raw)}
        rows = [json.loads(line) for line in raw.splitlines()]
        tables[name] = {int(row.get("typeID", row.get("attributeID", row.get("effectID", row.get("_key"))))): row for row in rows}
    attributes_by_name = {row["name"]: identity for identity, row in tables["dogmaAttributes"].items()}
    def attr(type_id, attribute_id):
        values = {entry["attributeID"]: entry["value"] for entry in tables["typeDogma"][type_id]["dogmaAttributes"]}
        return values.get(attribute_id, tables["dogmaAttributes"][attribute_id]["defaultValue"])
    functions, source = {}, {}
    with zipfile.ZipFile(archive) as package:
        for member, expected in MEMBERS.items():
            entries = [entry for entry in package.infolist() if entry.filename == member]
            require(len(entries) == 1, "Ambiguous member")
            raw = package.read(entries[0])
            require(sha(raw) == expected, "Member differs")
            source[member] = {"sha256": expected, "bytes": len(raw)}
            root = marshal.loads(raw[16:])
            for code in walk(root):
                if code.co_qualname in ("engine_response", "CreationDogmaItem._add_derived_cap", "fuel_attribute_factor"):
                    functions[code.co_qualname] = code
            if member.endswith("/dogma_item.pyc"):
                instructions = list(dis.get_instructions(root))
                position = next(index for index, entry in enumerate(instructions)
                                if entry.opname == "STORE_NAME" and entry.argval == "MAX_VELOCITY_PER_THRUST")
                previous = [entry for entry in instructions[:position] if entry.opname != "EXTENDED_ARG"][-1]
                require(previous.opname == "LOAD_CONST" and previous.argval == 2e-7, "Native velocity scale differs")
                scale = previous.argval
    require(len(functions) == 3, "Pure function inventory differs")
    # This is an explicit, bounded execution allowlist. Modules are not exec'd.
    allowed = {"engine_response": {"max", "math", "exp", "min"},
               "fuel_attribute_factor": {"max", "min", "fuel_quality", "fuel_containment_burden"},
               "CreationDogmaItem._add_derived_cap": {"dogmaLocation", "modifier_manager", "add_modifier", "dgmconst", "dgmAssModAdd", "itemID", "LiteralAttribute", "add_modifier_with_source", "dgmAssPostMul"}}
    for name, code in functions.items():
        require(set(code.co_names) <= allowed[name], "Pure function dependency changed")
    builtins = {"max": max, "min": min}
    response = types.FunctionType(functions["engine_response"], {"__builtins__": builtins, "math": math})
    factor = types.FunctionType(functions["fuel_attribute_factor"], {"__builtins__": builtins})
    fuel_id, ship_id, engine_id, thruster_id = 88335, 97520, 95320, 95326
    template = tables["creationTemplates"][ship_id]
    exteriors = [hardpoint["exterior_type_id"] for interior in template["interior_modules"]
                 for hardpoint in interior.get("hardpoints", []) if hardpoint.get("exterior_type_id")]
    require(exteriors == [thruster_id] * 6, "Authored Reiver thrusters differ")
    require(tables["dogmaEffects"][12910]["modifierInfo"] == [{"domain": "shipID", "func": "ItemModifier", "modifiedAttributeID": 6250, "modifyingAttributeID": 6253, "operation": 2}], "Thrust-add effect changed")
    require(tables["dogmaEffects"][12912]["modifierInfo"] == [{"domain": "shipID", "func": "ItemModifier", "modifiedAttributeID": 6250, "modifyingAttributeID": 6252, "operation": 4}], "Thrust-multiply effect changed")
    thrust = (attr(ship_id, 6250) + sum(attr(type_id, 6253) for type_id in exteriors)) * attr(engine_id, 6252)
    values = {37: attr(ship_id, 37), 6250: thrust}
    calls = []
    class Modifiers:
        def add_modifier(self, operation, target, target_attr, source_id, source_attr):
            require(operation == 2 and target == source_id == 1, "Unexpected native modifier")
            calls.append({"operation": "ModAdd", "targetAttributeID": target_attr, "sourceAttributeID": source_attr})
            values[target_attr] += values[source_attr]
        def add_modifier_with_source(self, operation, target, target_attr, literal):
            require(operation == 4 and target == 1, "Unexpected native modifier")
            calls.append({"operation": "PostMul", "targetAttributeID": target_attr, "literal": literal.value})
            values[target_attr] *= literal.value
    constants = types.SimpleNamespace(dgmAssModAdd=2, dgmAssPostMul=4)
    derived_cap = types.FunctionType(functions["CreationDogmaItem._add_derived_cap"],
        {"__builtins__": {}, "dgmconst": constants, "LiteralAttribute": lambda value: types.SimpleNamespace(value=value)})
    subject = types.SimpleNamespace(itemID=1, dogmaLocation=types.SimpleNamespace(modifier_manager=Modifiers()))
    derived_cap(subject, 37, 6250, scale)
    reduction_id = attributes_by_name["containmentReduction"]
    reduction = max(1, attr(ship_id, reduction_id))
    impulse, burden = attr(fuel_id, 5607), attr(fuel_id, 6124)
    raw_factor = factor(types.SimpleNamespace(fuel_quality=impulse, fuel_containment_burden=burden), reduction)
    params = [attr(engine_id, identity) for identity in (6413, 6414, 6415, 6416)]
    vectors = [[raw_factor, *params], [5.0, 10.0, 4.0, 12.0, 0.0], [30.0, 10.0, 4.0, 0.0, 0.0], [5.0, 10.0, 4.0, 12.0, 10.0]]
    results = [{"arguments": args, "response": response(*args)} for args in vectors]
    require(sha(archive.read_bytes()) == before, "Archive changed")
    return {"format": "evejs-3693609-native-creation-flight-pure-oracle-v1", "sourceArchiveSHA256": before,
        "sourceMembers": source, "catalogManifestSHA256": sha(manifest_bytes), "catalogOutputs": receipts,
        "nativeFunctions": {name: {"firstSourceLine": code.co_firstlineno, "codeSHA256": sha(code.co_code)} for name, code in functions.items()},
        "ordinaryAllOnlineReiver": {"shipTypeID": ship_id, "engineTypeID": engine_id, "engineThrustMultiplier": attr(engine_id, 6252),
            "thrusterTypeID": thruster_id, "thrusterCount": len(exteriors), "thrustAddPerThruster": attr(thruster_id, 6253),
            "effectiveThrust6250": thrust, "baseMaxVelocity37": attr(ship_id, 37), "nativeVelocityScale": scale,
            "recordedNativeDerivedCapOperations": calls, "maxVelocity37BeforeOtherModifiers": values[37],
            "agility70IsNotUsedInNativeVelocityCap": True},
        "d1Fuel": {"typeID": fuel_id, "rawFuelImpulse5607": impulse, "rawThermal6123": attr(fuel_id, 6123),
            "rawContainment6124": burden, "rawVolatility6311": attr(fuel_id, 6311), "shipContainmentReductionAttributeID": reduction_id,
            "shipContainmentReduction": reduction, "nativeFuelAttributeFactor": raw_factor,
            "shipPropertyProjection": {"6493": impulse, "6494": attr(fuel_id, 6123), "6495": burden, "6496": attr(fuel_id, 6311)},
            "engineResponseParameters6413to6416": params, "nativeEngineResponseVectors": results},
        "scope": {"onlyThreeWhitelistedPureNativeFunctionsExecuted": True, "packagedModulesExecuted": False,
            "nativeEngineImported": False, "liveProcessesChanged": False, "sourceChanged": False,
            "qualification": "All six authored thrusters and the R10 are assumed online. This does not prove live onlineability, skill modifiers, acceleration, warp behavior, network delivery or physical flight. Engine response is attested separately; it is not speculatively applied to ordinary passive thrust."}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    archive, catalog, output = args.archive.resolve(), args.catalog.resolve(), args.report.resolve()
    require(not output.is_relative_to(archive.parent) and not output.is_relative_to(catalog), "Output overlaps inputs")
    require(not output.exists() or output.stat().st_nlink == 1, "Multiply linked output")
    result = inspect(archive, catalog)
    if output.exists():
        require(json.loads(output.read_text())["format"] == result["format"], "Unowned output")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"report": str(output), "nativeMaxVelocity": result["ordinaryAllOnlineReiver"]["maxVelocity37BeforeOtherModifiers"],
                      "fuelFactor": result["d1Fuel"]["nativeFuelAttributeFactor"]}))


if __name__ == "__main__":
    main()
