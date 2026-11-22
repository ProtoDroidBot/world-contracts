"""Export the 3712181 remote repair beam from its packaged skillshot profile and FSD tables."""
import argparse
import importlib
import json
import os
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from export_chemistry_3712181 import BUILD, REPO, io, verify_source, write_catalog

MODULE_ID = 98295
HULL_ID = 97520
DEFAULT_OUTPUT = REPO / "server/src/services/frontier/data/remoteRepair3712181.json"


def export(channel):
    sources = {"archiveSHA256": verify_source(channel), "tables": {}}
    resource_index = io.helpers.index_rows(channel / "resfileindex.txt")
    app_index = io.helpers.index_rows(channel.parent / "index_stillness.txt", app=True)
    binary = channel / "bin64"
    archive = channel / "code.ccp"
    sys.path.extend([str(binary), str(archive)])

    def load(name):
        logical = f"res:/staticdata/{name}.fsdbinary"
        resource, source = io.helpers.verify_resource(channel.parent, resource_index[logical])
        filename = app_index[f"app:/bin64/{name}loader.pyd"][0].rsplit("/", 1)[1]
        loader_hash = io.verify_installed(channel.parent, app_index, f"stillness/bin64/{filename}")["sha256"]
        loader = importlib.import_module(Path(filename).stem)
        if Path(loader.__file__).resolve() != (binary / filename).resolve():
            raise ValueError(f"Unexpected installed loader for {name}")
        sources["tables"][name] = {"sha256": source["sha256"], "loader": filename, "loaderSHA256": loader_hash}
        return loader.load(str(resource))

    def dogma_attributes(row):
        return {entry.attributeID: entry.value for entry in row.dogmaAttributes}

    def definition(row, flags):
        data = io.helpers.normalize(row)
        for name in flags:
            if name in data:
                data[name] = bool(data[name])
        return data

    effect_flags = ("published", "isOffensive", "isAssistance", "isWarpSafe", "disallowAutoRepeat",
                    "electronicChance", "propulsionChance", "rangeChance")
    attribute_flags = ("published", "stackable", "highIsGood", "displayWhenZero")
    with os.add_dll_directory(str(binary)):
        from frontier.skillshot import profile as skillshot
        if not Path(skillshot.__file__).is_relative_to(archive):
            raise ValueError("Expected the skillshot profile from the verified Stillness archive")
        beam = skillshot.get_skill_shot_profile(MODULE_ID)
        types, groups, dogma, effects, definitions, creation, hardpoints, templates, parts = (
            load(key) for key in ("types", "groups", "typedogma", "dogmaeffects", "dogmaattributes", "creation_modules",
                                  "creation_hardpoint_types", "creation_templates", "creation_parts"))
        module = dogma[MODULE_ID]
        attributes = dogma_attributes(module)
        charge_group = int(attributes[604])
        charge_id, = [key for key in types.keys() if types[key].groupID == charge_group]
        charge = dogma[charge_id]
        effect = definition(effects[beam.activation_effect_id], effect_flags)
        module_effect, = [entry for entry in module.dogmaEffects if entry.isDefault]
        if module_effect.effectID != beam.activation_effect_id or not effect["isAssistance"]:
            raise ValueError("The default Dogma assistance effect disagrees with the packaged beam profile")
        charge_attributes = dogma_attributes(charge)
        charge_effects = [definition(effects[entry.effectID], effect_flags) for entry in charge.dogmaEffects]
        used = set(attributes) | set(charge_attributes) | {effect["resistanceAttributeID"]}
        creation_module = {"typeID": MODULE_ID, **io.helpers.normalize(creation[MODULE_ID])}
        compatible = set(creation_module["placement"]["compatible_hardpoints"])
        receivers = [key for key in creation.keys() if compatible.intersection(
            io.helpers.normalize(creation[key]).get("placement", {}).get("hardpoints", []))]
        if not receivers:
            raise ValueError("No interior module provides a compatible hardpoint")

        # The stock Reiver provides an empty weapon hardpoint on receiver 95303.
        template = {"typeID": HULL_ID, **io.helpers.normalize(templates[HULL_ID])}
        fitted = set(receivers) | {MODULE_ID}
        for interior in template["interior_modules"]:
            fitted.add(interior["type_id"])
            fitted.update(point["exterior_type_id"] for point in interior.get("hardpoints", [])
                          if point.get("exterior_type_id"))
        creation_modules = {key: {"typeID": key, **io.helpers.normalize(creation[key])} for key in sorted(fitted)}
        hardpoint_names = {name for row in creation_modules.values() for name in row["placement"].get("hardpoints", [])}
        part_ids = {part["type_id"] for part in template["parts"].values()}
        fitting_records, fitting_effects = {}, {}
        for key in sorted((fitted | {HULL_ID}) - {MODULE_ID}):
            row = dogma[key]
            attrs = dogma_attributes(row)
            used.update(attrs)
            fitting_records[key] = {"typeID": key, "attributes": attrs,
                                    "effectEntries": [io.helpers.normalize(entry) for entry in row.dogmaEffects]}
            for entry in row.dogmaEffects:
                if entry.effectID not in fitting_effects:
                    record = definition(effects[entry.effectID], effect_flags)
                    fitting_effects[entry.effectID] = record
                    for modifier in record.get("modifierInfo", []):
                        used.update(modifier[field] for field in ("modifyingAttributeID", "modifiedAttributeID")
                                    if modifier.get(field))

        # Most fittings are already present in the verified chemistry item catalog.
        chemistry = json.loads((DEFAULT_OUTPUT.parent / "chemistry3712181.json").read_text(encoding="utf-8"))
        if chemistry["build"] != BUILD:
            raise ValueError("Expected the exact-build chemistry inventory metadata")
        item_ids = fitted | {HULL_ID, template["fuel"]["type_id"]} | {item["type_id"] for item in template.get("cargo", [])}
        missing_ids = item_ids - {item["typeID"] for item in chemistry["types"]}
        localization, source = io.helpers.verify_resource(channel.parent,
            resource_index["res:/localizationfsd/localization_fsd_en-us.pickle"])
        _, messages = io.read_localization(localization)
        sources["localizationSHA256"] = source["sha256"]
        inventory_types = []
        for key in sorted(missing_ids):
            row = io.helpers.normalize(types[key])
            inventory_types.append({**row, "name": io.dump.localized_text(messages, row["typeNameID"]),
                                    "categoryID": groups[row["groupID"]].categoryID})
        def milliseconds(delta):
            return round(delta.total_seconds() * 1000)
        return {
            "build": BUILD, "typeID": MODULE_ID, "groupID": types[MODULE_ID].groupID,
            "profile": {"mode": beam.fire_mode, "activationEffectID": beam.activation_effect_id,
                        "spoolUpMs": milliseconds(beam.spool_up_duration), "fireDelayMs": milliseconds(beam.fire_delay),
                        "aimGraceMs": milliseconds(beam.aim_grace_window), "beamRadiusMeters": beam.beam_radius_meters,
                        "tickCadenceAttributeID": beam.tick_cadence_attribute_id,
                        "firingTrackingSpeedAttributeID": beam.firing_tracking_speed_attribute_id},
            "attributes": attributes, "effect": effect,
            "onlineEffect": definition(effects[16], effect_flags),
            "charge": {"typeID": charge_id, "groupID": charge_group, "attributes": charge_attributes,
                       "effects": charge_effects},
            "creationTemplate": template, "creationModules": creation_modules,
            "creationParts": {key: {"typeID": key, **io.helpers.normalize(parts[key])} for key in sorted(part_ids)},
            "hardpointTypes": {key: {"hardpointType": key, **io.helpers.normalize(hardpoints[key])}
                               for key in sorted(hardpoint_names)},
            "fittingDogma": fitting_records, "fittingEffects": fitting_effects,
            "inventoryTypes": inventory_types,
            "attributeDefinitions": {key: definition(definitions[key], attribute_flags) for key in sorted(used)},
            "targetResistanceDefault": definitions[effect["resistanceAttributeID"]].defaultValue,
            "sources": sources,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    if os.name != "nt" or sys.version_info[:2] != (3, 12) or struct.calcsize("P") != 8:
        parser.error("Use Windows x64 CPython 3.12")
    channel = args.client_root.resolve()
    if channel.name.lower() != "stillness":
        channel /= "stillness"
    output = args.output.resolve()
    if output.is_relative_to(channel.parent):
        parser.error("Choose an output outside the source installation")
    write_catalog(output, export(channel))
    print(f"Exported Stillness {BUILD} remote repair profile to {output}")


if __name__ == "__main__":
    main()
