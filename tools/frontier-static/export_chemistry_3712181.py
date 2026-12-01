"""Export Stillness Digital Chemistry using the selected build's indexed native data and recipe planner.

Run with 64-bit Windows CPython 3.12. The input hashes come from the client
source manifest. Only the installed native loaders and the pure neotype
catalog functions are needed, without a running game or a world database.
"""
import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import struct
import sys
from tempfile import NamedTemporaryFile


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BUILD = 3712181
RECEIPT = REPO / "docs/client-builds/E6C7mc-Stillness-3712181/source-manifest.json"
DEFAULT_OUTPUT = REPO / "server/src/services/frontier/data/chemistry3712181.json"
COMPARISON_EVIDENCE = REPO / "docs/FRONTIER_BUILD_3767371_COMPARISON_EVIDENCE.json"
TABLES = (
    "recipe", "recipeinput", "recipeinputtrait", "recipeoutput", "recipeoutputtransform",
    "recipeoutputtransformsource", "recipeoutputtransformbreakpoint", "recipeoutputyieldsource",
    "recipeoutputyieldbreakpoint", "recipederivationwiring", "recipefacilities",
    "property", "propertyderivation", "propertyderivationterm", "propertyderivationbreakpoint",
    "neotypeproperty", "neotypetrait", "trait", "traitproperty",
)

# Run with -I -B so Python does not search the current directory for native
# dependencies. Import the repository's indexed-resource and normalization code.
sys.path.insert(0, str(HERE))
import export_frontier_catalogs_3693609 as io


class CatalogReader:
    """Adapter for the target's neotype.authoredcatalog reader interface."""

    def __init__(self, tables, types, groups):
        self.tables = tables
        self.types = types
        self.groups = groups

    def entries(self, name):
        return self.tables[name.replace("_", "")]

    def type_info(self, type_id):
        from neotype.authoredcatalog import TypeInfo
        item = self.types[type_id]
        return TypeInfo(getattr(item, "quantityKind", None), item.groupID,
                        self.groups[item.groupID].categoryID, item.mass)


def verify_source(channel, build):
    if channel.name.lower() != "stillness":
        raise ValueError(f"Expected the verified Stillness {build} client")
    if build == 3712181:
        receipt = json.loads(RECEIPT.read_text(encoding="utf-8"))
        if int(receipt["source"]["identity"]["build"]) != build:
            raise ValueError(f"Unexpected build in Stillness {build} source receipt")
        hashes = {name: row["sha256"] for name, row in receipt["files"].items() if "sha256" in row}
    else:
        evidence = json.loads(COMPARISON_EVIDENCE.read_text(encoding="utf-8"))
        hashes = {name.removeprefix("stillness/"): sha for name, sha in evidence["builds"][str(build)]["sha256"].items()}
        hashes["../index_stillness.txt"] = hashes["index_stillness.txt"]
    for relative in ("start.ini", "code.ccp", "resfileindex.txt", "../index_stillness.txt",
                     "bin64/_pyfsd.pyd", "bin64/python312.dll"):
        with (channel / relative).open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != hashes[relative]:
            raise ValueError(f"{build} source receipt mismatch for {relative}")
    return hashes["code.ccp"]


def load_tables(channel, provenance):
    binary_dir = channel / "bin64"
    resource_index = io.helpers.index_rows(channel / "resfileindex.txt")
    app_index = io.helpers.index_rows(channel.parent / "index_stillness.txt", app=True)
    tables = {}
    for name in (*TABLES, "types", "groups"):
        logical = f"res:/staticdata/{name}.fsdbinary"
        resource, source = io.helpers.verify_resource(channel.parent, resource_index[logical])
        loader_entry = app_index[f"app:/bin64/{name}loader.pyd"]
        filename = loader_entry[0].rsplit("/", 1)[1]
        loader_source = io.verify_installed(channel.parent, app_index, f"stillness/bin64/{filename}")
        loader = importlib.import_module(Path(filename).stem)
        if Path(loader.__file__).resolve() != (binary_dir / filename).resolve():
            raise ValueError(f"Unexpected native loader for {name}")
        rows = loader.load(str(resource))
        with resource.open("rb") as stream:
            header = stream.read(48)
        if len(rows) != struct.unpack_from("<Q", header, 40)[0]:
            raise ValueError(f"Root count mismatch for {logical}")
        provenance["tables"][name] = {
            "records": len(rows), "sha256": source["sha256"],
            "loader": filename, "loaderSHA256": loader_source["sha256"],
        }
        if name in ("types", "groups"):
            tables[name] = rows
        else:
            tables[name] = {key: io.helpers.normalize(rows[key]) for key in sorted(rows.keys())}
    logical = "res:/localizationfsd/localization_fsd_en-us.pickle"
    localization, source = io.helpers.verify_resource(channel.parent, resource_index[logical])
    provenance["localizationSHA256"] = source["sha256"]
    _, messages = io.read_localization(localization)
    return tables, messages


def transform_row(row):
    output, prop, op, fixed, linear, *flags = row
    result = {"outputIndex": output, "propertyID": prop, "op": op}
    if fixed is not None:
        result["fixedValue"] = fixed
    if linear is not None:
        result["linearConstant"] = linear
    if flags:
        result["exp10"] = flags[0]
    return result


def source_row(row):
    output, prop, slot, source, coefficient, *flags = row
    result = {"outputIndex": output, "propertyID": prop, "inputIndex": slot, "sourcePropertyID": source}
    if coefficient is not None:
        result["coefficient"] = coefficient
    if flags:
        result["log10"] = True
        if flags[0].floor is not None:
            result["log10Floor"] = flags[0].floor
    return result


def build_recipes(reader, craft):
    from neotype.authoredcatalog import recipe_rows_of
    recipes = []
    for rid, meta in reader.tables["recipe"].items():
        # The client includes two unassigned recipes in its tables, while its
        # craft catalog expands derivations only for facility-assigned recipes.
        rows = craft.planning_rows(rid) if rid in craft.recipe_rows else recipe_rows_of(reader.entries, rid)
        if rows.get("derivation_errors"):
            raise ValueError(f"Recipe {rid} has unresolved property derivations: {rows['derivation_errors']}")
        outputs = {slot: {"index": slot, "typeID": type_id, "quantity": qty}
                   for slot, type_id, qty in rows["outputs"]}
        for slot, op, constant in rows["yields"]:
            outputs[slot]["yieldOp"] = op
            if constant is not None:
                outputs[slot]["yieldLinearConstant"] = constant
        recipes.append({
            "recipe_id": rid, **meta,
            "inputs": [{"index": slot, "typeID": type_id, "quantity": qty} for slot, type_id, qty in rows["inputs"]],
            "inputTraits": [{"inputIndex": slot, "traitID": trait} for slot, trait in rows["input_traits"]],
            "outputs": list(outputs.values()),
            "transforms": [transform_row(row) for row in rows["transforms"]],
            "sources": [source_row(row) for row in rows["sources"]],
            "breakpoints": [{"outputIndex": slot, "propertyID": prop, "x": x, "y": y}
                            for slot, prop, x, y in rows["breakpoints"]],
            "yieldSources": [{"outputIndex": slot, "inputIndex": index, "sourcePropertyID": prop,
                              "coefficient": coefficient} for slot, index, prop, coefficient in rows["yield_sources"]],
            "yieldBreakpoints": [{"outputIndex": slot, "x": x, "y": y} for slot, x, y in rows["yield_breakpoints"]],
            "derivationWiring": reader.tables["recipederivationwiring"].get(rid, {}).get("wiring", []),
            "virtualInputs": {slot: {"reduce": reduce, "members": members, "propertyID": prop}
                              for slot, (reduce, members, prop) in rows.get("virtual_inputs", {}).items()},
        })
    return recipes


def reference_plans(craft, recipes):
    """Ask the unmodified target planner for a valid one-run plan at every facility recipe."""
    from neotype.craftdefaults import CraftedDefaults, compute_matching_traits
    from neotype.recipeplan import plan_recipe

    defaults = CraftedDefaults(craft)
    plans = {}
    for recipe_id in sorted(craft.recipe_rows):
        rows = craft.planning_rows(recipe_id)
        slots = {}
        for index, type_id, quantity in rows["inputs"]:
            if type_id is None:
                traits = [trait for slot, trait in rows["input_traits"] if slot == index]
                type_id, _ = defaults.slot_material(traits)
            properties = defaults.default_of(type_id) or {}
            traits = set(craft.declared_traits.get(type_id, ()))
            traits.update(compute_matching_traits(properties, craft.trait_bounds, craft.natural_bounds))
            slots[index] = {"type_id": type_id, "available_quantity": quantity,
                            "properties": properties, "trait_ids": sorted(traits)}
        output_ranges = {index: craft.type_ranges.get(type_id, {}) for index, type_id, _ in rows["outputs"]}
        plan = plan_recipe(recipe_id, rows, slots, output_ranges, craft.type_kinds,
                           recipes[recipe_id]["duration"], requested_multiplier=1)
        plans[recipe_id] = {"slots": {index: [slot["type_id"], slot["available_quantity"]]
                                      for index, slot in slots.items()}, "plan": plan}
    return {"valid": plans, "errors": {}}


def catalog_data(channel, include_reference_plans, build=BUILD):
    archive_hash = verify_source(channel, build)
    provenance = {"archiveSHA256": archive_hash, "tables": {}}
    binary_dir = str(channel / "bin64")
    sys.path.append(binary_dir)
    sys.path.append(str(channel / "code.ccp"))
    with os.add_dll_directory(binary_dir):
        io.dump.install_blue_stub()
        tables, messages = load_tables(channel, provenance)
        from neotype.authoredcatalog import read_craft_catalog
        from neotype.catalogimpact import catalog_side

        archive = channel / "code.ccp"
        for name, module in sys.modules.items():
            if (name == "neotype" or name.startswith("neotype.")) and not Path(module.__file__).is_relative_to(archive):
                raise ValueError(f"Expected {name} from the pinned target archive")
        reader = CatalogReader(tables, tables["types"], tables["groups"])
        craft = read_craft_catalog(reader)
        side = catalog_side(craft)
        if side.fallbacks:
            raise ValueError(f"Target crafted default validation failed: {side.fallbacks}")
        recipes = build_recipes(reader, craft)
        facilities = {type_id: {r["recipeID"]: r["maxMultiplier"] for r in data["recipes"]}
                      for type_id, data in tables["recipefacilities"].items()}
        assigned = {rid for rows in facilities.values() for rid in rows}
        if assigned != set(craft.recipe_rows) or len(recipes) != 207 or len(facilities) != 9:
            raise ValueError("Incomplete target recipe/facility catalog")
        # The client can deliver a completed job to a new jettison container.
        type_ids = set(side.kinds) | set(facilities) | {23}
        for recipe in recipes:
            type_ids.update(slot["typeID"] for slot in recipe["inputs"] + recipe["outputs"] if slot["typeID"] is not None)
        types = []
        for type_id in sorted(type_ids):
            entry = reader.types[type_id]
            info = reader.type_info(type_id)
            # inventorycommon.util.GetTypeFallbackDensity in the pinned target.
            volume = entry.volume
            types.append({"typeID": type_id, "name": io.dump.localized_text(messages, entry.typeNameID),
                          "groupID": info.group_id, "categoryID": info.category_id, "quantityKind": info.quantity_kind,
                          "mass": info.mass, "volume": volume, "capacity": entry.capacity, "radius": entry.radius,
                          "portionSize": entry.portionSize,
                          "fallbackDensity": 1.0 / volume if 0 < volume < 0.01 else None})
        derivations = {
            prop: {**row, "terms": tables["propertyderivationterm"][prop]["terms"],
                   "breakpoints": tables["propertyderivationbreakpoint"].get(prop, {}).get("breakpoints", [])}
            for prop, row in tables["propertyderivation"].items()
        }
        result = {
            "build": build, "source": provenance, "recipes": recipes, "facilities": facilities, "types": types,
            "properties": tables["property"], "traits": tables["trait"],
            "derivations": derivations, "typeTraits": craft.declared_traits,
            "traitProperties": {trait: {prop: {"min": lo, "max": hi} for prop, lo, hi in bounds}
                                for trait, bounds in craft.trait_bounds.items()},
            "propertyRanges": {t: {p: {"min": lo, "max": hi} for p, (lo, hi) in ranges.items()}
                               for t, ranges in side.ranges.items()},
            "defaultProperties": side.defaults,
        }
        plans = reference_plans(craft, tables["recipe"]) if include_reference_plans else None
        return result, plans


def write_catalog(output, data):
    # One entry per line keeps diffs local to a recipe, facility or type.
    def compact(value):
        return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"), sort_keys=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile("w", dir=output.parent, encoding="utf-8", newline="\n", delete=False) as stream:
            temporary = Path(stream.name)
            sections = []
            for key, value in data.items():
                if isinstance(value, list):
                    content = "[\n    " + ",\n    ".join(compact(row) for row in value) + "\n  ]"
                elif isinstance(value, dict):
                    content = "{\n    " + ",\n    ".join(
                        json.dumps(str(k)) + ":" + compact(value[k]) for k in sorted(value)
                    ) + "\n  }"
                else:
                    content = compact(value)
                sections.append("  " + json.dumps(key) + ": " + content)
            stream.write("{\n" + ",\n".join(sections) + "\n}\n")
        temporary.replace(output)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-root", type=Path, required=True, help="Stillness channel or its EVE Frontier parent")
    parser.add_argument("--build", type=int, choices=(3712181, 3767371), default=BUILD)
    parser.add_argument("--output", type=Path, help="Defaults to the selected build's server catalog")
    parser.add_argument("--reference-plans", type=Path, help="Optional target planner results for server comparison")
    args = parser.parse_args()
    if os.name != "nt" or sys.version_info[:2] != (3, 12) or struct.calcsize("P") != 8:
        parser.error("Use Windows x64 CPython 3.12")
    channel = args.client_root.resolve()
    if channel.name.lower() != "stillness":
        channel = channel / "stillness"
    output = (args.output or DEFAULT_OUTPUT.with_name(f"chemistry{args.build}.json")).resolve()
    proof = args.reference_plans.resolve() if args.reference_plans else None
    if proof == output:
        parser.error("Choose separate files for the catalog and reference plans")
    if output.is_relative_to(channel.parent) or (proof and proof.is_relative_to(channel.parent)):
        parser.error("Catalog output must be outside the source installation")
    data, plans = catalog_data(channel, proof is not None, args.build)
    write_catalog(output, data)
    if proof:
        write_catalog(proof, plans)
    print(f"Exported {len(data['recipes'])} recipes, {len(data['facilities'])} facilities and "
          f"{len(data['defaultProperties'])} sets of default properties to {output}")


if __name__ == "__main__":
    main()
