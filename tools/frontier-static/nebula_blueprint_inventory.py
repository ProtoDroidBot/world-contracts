"""Inventory every Nebula blueprint and activity against Stillness and Stage 1."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[2]
SOURCE_BUILD = 2703993
TARGET_BUILD = 3712181
DONOR = ROOT / "clientbuilds" / "EVE Frontier Phase 4 Closed Alpha - Mod" / "nebula"
TARGET_CATALOG = ROOT / "_local" / "frontier-catalogs" / str(TARGET_BUILD)
TARGET_STORE = ROOT / "_local" / "frontier-gameStore" / str(TARGET_BUILD)
SERVICE = ROOT / "server" / "src" / "services" / "frontier"
STAGE1_OVERLAY = ROOT / "_local" / "nebula-content-conversion" / "candidate" / "store" / "nebula-recipe-overlay.json"
BLUEPRINT_RESOURCE = "res:/staticdata/blueprints.static"
BLUEPRINT_SHA256 = "6b080d43a27cb13f792dc450a8f632e520367e4a131bb3b5fea1c7f1cc8a40c6"
INDEX_SHA256 = "7206e372c7c34a4323672a24bb4ab76c81b99158c3e995d821d941aebace2aaf"
SLOT_FIELDS = ("materials", "products", "skills")
DISPOSITIONS = ("stage-1", "held", "needs-qualification", "no-observed-conflict")


# Resolve server-relative modules from current TypeScript sources in memory.
# This uses the runtime composer without relying on old builds or writing JS.
LOAD_EFFECTIVE_CHEMISTRY = r"""
const fs = require("node:fs");
const path = require("node:path");
const { fileURLToPath, pathToFileURL } = require("node:url");
const { registerHooks } = require("node:module");
const ts = require("typescript");
const server = path.resolve("server/src");
const inputs = new Set();
registerHooks({
  resolve(request, context, nextResolve) {
    const parent = context.parentURL?.startsWith("file:") && fileURLToPath(context.parentURL);
    if (parent && parent.startsWith(server + path.sep) && request.startsWith(".") && !path.extname(request)) {
      const location = path.resolve(path.dirname(parent), request);
      for (const candidate of [location + ".ts", path.join(location, "index.ts")]) {
        if (fs.existsSync(candidate)) return { url: pathToFileURL(candidate).href, shortCircuit: true };
      }
    }
    return nextResolve(request, context);
  },
  load(url, context, nextLoad) {
    const file = url.startsWith("file:") && fileURLToPath(url);
    if (file && file.startsWith(server + path.sep)) {
      inputs.add(path.relative(process.cwd(), file));
      if (file.endsWith(".ts")) {
        const {outputText, diagnostics} = ts.transpileModule(fs.readFileSync(file, "utf8"), {
          compilerOptions: {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true},
          reportDiagnostics: true,
        });
        if (diagnostics?.length) throw new Error(`Cannot transpile ${file}`);
        return {format:"commonjs", source:outputText, shortCircuit:true};
      }
    }
    return nextLoad(url, context);
  },
});
const {chemistry3712181Catalog: catalog} = require(path.join(server, "services/frontier/digitalChemistry3712181Catalog.ts"));
process.stdout.write(JSON.stringify({build:catalog.build, recipes:catalog.recipes, facilities:catalog.facilities,
                                   inputs:[...inputs].sort(), node:process.version, typescript:ts.version}));
"""


def positive_int(value):
    return type(value) is int and value > 0


def canonical(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":"))


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def receipt(path):
    data = path.read_bytes()
    return {"path": path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path),
            "sha256": sha256(data), "bytes": len(data)}


def keyed(rows, field):
    result = {}
    for row in rows:
        key = row[field]
        if not positive_int(key) or key in result:
            raise ValueError(f"Invalid or duplicate {field} {key!r}")
        result[key] = row
    return result


def jsonl(path):
    with path.open(encoding="utf-8-sig") as stream:
        yield from (json.loads(line) for line in stream if line.strip())


def read_blueprints():
    index = DONOR / "resfileindex.txt"
    identity = DONOR / "start.ini"
    if (f"build = {SOURCE_BUILD}" not in identity.read_text("utf-8-sig").splitlines()
            or receipt(index)["sha256"] != INDEX_SHA256):
        raise ValueError("Source resource index does not match Nebula 2703993")
    rows = [line.split(",") for line in index.read_text("utf-8-sig").splitlines()
            if line.split(",", 1)[0].lower() == BLUEPRINT_RESOURCE]
    if len(rows) != 1:
        raise ValueError("Expected a unique indexed blueprint cache")
    _, relative, checksum, size, *_ = rows[0]
    cache_root = (DONOR.parent / "ResFiles").resolve()
    cache = (cache_root / relative).resolve()
    if not cache.is_relative_to(cache_root):
        raise ValueError("Blueprint cache destination leaves ResFiles")
    data = cache.read_bytes()
    if len(data) != int(size) or hashlib.md5(data).hexdigest() != checksum or sha256(data) != BLUEPRINT_SHA256:
        raise ValueError("Indexed blueprint cache does not match the audited payload")
    with closing(sqlite3.connect(cache.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        decoded = []
        for key, value in db.execute("SELECT key,value FROM cache ORDER BY CAST(key AS INTEGER)"):
            row = json.loads(value)
            if str(row["blueprintTypeID"]) != key or not isinstance(row["activities"], dict):
                raise ValueError(f"Invalid source blueprint identity or activities for {key!r}")
            decoded.append(row)
    return keyed(decoded, "blueprintTypeID"), {
        "identity": receipt(identity), "index": receipt(index),
        "cache": {**receipt(cache), "logicalPath": BLUEPRINT_RESOURCE, "indexedMD5": checksum},
    }


def read_item_census(path):
    items = {}
    for row in jsonl(path):
        key = row["typeID"]
        if type(key) is not int or key < 0 or key in items:
            raise ValueError(f"Invalid item census key {key!r}")
        status = row["disposition"]
        if status not in ("held", "source-only", "same-id-no-observed-conflict"):
            raise ValueError(f"Unknown item census disposition {status!r}")
        items[key] = {
            "name": row["name"], "itemDisposition": status, "hasDirectHold": bool(row["directReasons"]),
            "hasInheritedHold": bool(row["inheritedHolds"]), "hasPendingDependencies": bool(row["pendingDependencies"]),
            "stage1Role": row.get("stage1Role"),
        }
    if len(items) != 41919:
        raise ValueError("Item census must contain all 41,919 Nebula donor rows")
    return items


def effective_catalog(overlay, config):
    env = {**os.environ, "EVEJS_CONFIG_DIR": config, "EVEJS_CLIENT_BUILD_PROFILE": "frontier-3712181"}
    env.pop("EVEJS_GAMESTORE_DATA_DIR", None)
    env.pop("EVEJS_NEBULA_3712181_RECIPE_OVERLAY", None)
    if overlay:
        env.update(EVEJS_GAMESTORE_DATA_DIR=str(overlay.parent / "data"), EVEJS_NEBULA_3712181_RECIPE_OVERLAY=str(overlay))
    result = json.loads(subprocess.check_output(["node", "-e", LOAD_EFFECTIVE_CHEMISTRY], cwd=ROOT, env=env))
    if result["build"] != TARGET_BUILD:
        raise ValueError("Effective Chemistry is from the wrong build")
    return result


def facility_links(facilities, field=None):
    links = defaultdict(list)
    for facility, assignments in facilities.items():
        if field:
            for assignment in assignments["blueprints"]:
                links[assignment[field]].append({"facilityTypeID": int(facility), **assignment})
        else:
            for recipe_id, cap in assignments.items():
                links[int(recipe_id)].append({"facilityTypeID": int(facility), "maxMultiplier": cap})
    return links


def read_targets(overlay):
    native = TARGET_CATALOG / "frontierIndustryBlueprints.jsonl"
    native_facilities = TARGET_CATALOG / "frontierIndustryFacilities.jsonl"
    classic = TARGET_STORE / "data" / "industryBlueprints" / "data.json"
    bundled = SERVICE / "industryStaticData.json"
    retail = SERVICE / "data" / "chemistry3712181.json"
    classic_data = json.loads(classic.read_text("utf-8-sig"))
    bundled_data = json.loads(bundled.read_text("utf-8-sig"))
    retail_data = json.loads(retail.read_text("utf-8-sig"))
    if (classic_data["source"]["buildNumber"] != TARGET_BUILD or bundled_data["build"] != 3502403
            or retail_data["build"] != TARGET_BUILD):
        raise ValueError("Target recipe input build identities do not match")
    with TemporaryDirectory(prefix="nebula-inventory-config-") as config:
        effective = effective_catalog(None, config)
        staged = effective_catalog(overlay, config)
    effective_rows = keyed(effective["recipes"], "recipe_id")
    stage1 = keyed(json.loads(overlay.read_text("utf-8-sig"))["recipes"], "sourceBlueprintTypeID")
    stage1_recipes = keyed(staged["recipes"], "recipe_id")
    added_ids = {row["recipeID"] for row in stage1.values()}
    stage1_links = facility_links(staged["facilities"])
    expected_facilities = {key: dict(values) for key, values in effective["facilities"].items()}
    for row in stage1.values():
        expected_facilities[str(row["facilityTypeID"])][str(row["recipeID"])] = row["maxMultiplier"]
    if (stage1_recipes.keys() - effective_rows.keys() != added_ids
            or any(stage1_recipes.get(key) != row for key, row in effective_rows.items())
            or staged["facilities"] != expected_facilities):
        raise ValueError("Stage 1 does not make the expected additive Chemistry changes")
    catalogs = {
        "frontier-industry-3712181": (keyed(jsonl(native), "_key"),
                                     facility_links(keyed(jsonl(native_facilities), "_key"), "blueprintID")),
        "classic-industry-3712181": (keyed(classic_data["blueprintDefinitions"], "blueprintTypeID"), {}),
        "bundled-industry-3502403": ({int(key): row for key, row in bundled_data["blueprints"].items()},
                                     facility_links(bundled_data["facilities"], "blueprintID")),
        "retail-chemistry-3712181": (keyed(retail_data["recipes"], "recipe_id"), facility_links(retail_data["facilities"])),
        "effective-chemistry-3712181": (effective_rows, facility_links(effective["facilities"])),
        "stage-1-chemistry-3712181": ({key: stage1_recipes[key] for key in added_ids}, stage1_links),
    }
    inputs = {"files": [receipt(file) for file in (native, native_facilities, classic, bundled, retail, overlay,
                                                  overlay.parent / "manifest.json", overlay.parent / "data/itemTypes/data.json")],
              "compositionFiles": [receipt(ROOT / filename) for filename in sorted(set(effective["inputs"]) | set(staged["inputs"]))],
              "effectiveChemistrySHA256": sha256(canonical({key: effective[key] for key in ("recipes", "facilities")}).encode()),
              "stage1ChemistrySHA256": sha256(canonical({key: staged[key] for key in ("recipes", "facilities")}).encode()),
              "node": effective["node"], "typescript": effective["typescript"]}
    return catalogs, stage1, inputs


def signature(time, inputs, outputs):
    return (time, sorted(((slot["typeID"], slot["quantity"]) for slot in inputs), key=canonical),
            sorted(((slot["typeID"], slot["quantity"]) for slot in outputs), key=canonical))


def source_signature(activity):
    return signature(activity["time"], activity.get("materials", []), activity.get("products", [])) if activity else None


def target_signature(row):
    if "activities" in row:
        return source_signature(row["activities"].get("manufacturing"))
    return signature(row.get("runTime", row.get("duration")), row["inputs"], row["outputs"])


def compare_keys(blueprint, catalogs, stage1_row):
    blueprint_id = blueprint["blueprintTypeID"]
    donor = source_signature(blueprint["activities"].get("manufacturing"))
    overlaps = []
    for namespace, (recipes, facilities) in catalogs.items():
        if blueprint_id not in recipes:
            continue
        row = recipes[blueprint_id]
        target = target_signature(row)
        if namespace == "stage-1-chemistry-3712181" and stage1_row and stage1_row["recipeID"] == blueprint_id:
            if not donor or donor != target or blueprint["maxProductionLimit"] != stage1_row["sourceMaxProductionLimit"]:
                raise ValueError(f"Stage 1 conversion does not preserve the source recipe {blueprint_id}")
            outcome = "admitted-stage-1"
        elif donor is None or target is None:
            outcome = "no-manufacturing-comparison"
        else:
            outcome = "same-core-fields-review" if donor == target else "different-core-fields"
        overlaps.append({"namespace": namespace, "key": blueprint_id, "outcome": outcome,
                         "definition": row, "facilityAssignments": facilities.get(blueprint_id, [])})
    return overlaps


def item_reference(items, field, type_id, index=None):
    return {"field": field, "index": index, "typeID": type_id,
            **items.get(type_id, {"name": None, "itemDisposition": "missing-source", "hasDirectHold": False,
                                 "hasInheritedHold": False, "hasPendingDependencies": False, "stage1Role": None})}


def activity_inventory(blueprint, name, activity, identity, conflicts, items, stage1):
    blueprint_id = blueprint["blueprintTypeID"]
    references = [identity]
    qualification = []
    if name != "manufacturing":
        qualification.append({"reason": "activity-outside-stage-1-manufacturing"})
    if not positive_int(activity.get("time")):
        qualification.append({"reason": "missing-or-nonpositive-run-time"})
    extra_fields = sorted(set(activity) - {*SLOT_FIELDS, "time"})
    if extra_fields:
        qualification.append({"reason": "additional-activity-fields", "fields": extra_fields})
    if name == "manufacturing" and (not activity.get("materials") or len(activity.get("products", [])) != 1):
        qualification.append({"reason": "manufacturing-shape-needs-qualification"})
    for field in SLOT_FIELDS:
        entries = activity.get(field, [])
        if not isinstance(entries, list):
            raise ValueError(f"Expected activity array at {blueprint_id}:{name}.{field}")
        seen = set()
        for index, entry in enumerate(entries):
            type_id = entry["typeID"]
            if not positive_int(type_id):
                raise ValueError(f"Invalid type reference at {blueprint_id}:{name}.{field}[{index}]")
            references.append(item_reference(items, field, type_id, index))
            if type_id in seen:
                qualification.append({"reason": "duplicate-slot-type", "field": field, "index": index, "typeID": type_id})
            seen.add(type_id)
            if field != "skills" and not positive_int(entry.get("quantity")):
                qualification.append({"reason": "nonpositive-or-noninteger-slot-quantity", "field": field, "index": index})
            if field == "products" and "probability" in entry:
                qualification.append({"reason": "output-probability", "index": index, "probability": entry["probability"]})
        if field == "skills" and entries:
            qualification.append({"reason": "authored-skill-requirements", "skills": entries})

    held = [{"reason": "numeric-recipe-key-overlap", "namespace": row["namespace"], "key": row["key"]}
            for row in conflicts if row["outcome"] != "admitted-stage-1"]
    for reference in references:
        status = reference["itemDisposition"]
        location = {key: reference[key] for key in ("field", "index", "typeID")}
        if status == "held":
            held.append({"reason": "held-type-reference", **location, "direct": reference["hasDirectHold"],
                         "inherited": reference["hasInheritedHold"]})
        elif status == "missing-source":
            held.append({"reason": "missing-source-type-reference", **location})
        elif not reference["stage1Role"]:
            if status == "source-only":
                qualification.append({"reason": "source-only-blueprint-identity" if reference is identity else
                                      "source-only-slot-type", **location})
            if reference["hasPendingDependencies"]:
                qualification.append({"reason": "pending-item-dependencies", **location})

    admitted = bool(stage1 and name == "manufacturing")
    status = ("stage-1" if admitted else "held" if held else
              "needs-qualification" if qualification else "no-observed-conflict")
    return {"key": f"{blueprint_id}:{name}", "blueprintTypeID": blueprint_id, "activity": name,
            "disposition": status, "source": activity, "references": references,
            "heldReasons": held, "qualificationReasons": qualification}


def classify(blueprints, items, catalogs, stage1):
    blueprint_rows = []
    activity_rows = []
    for blueprint_id, blueprint in blueprints.items():
        identity = item_reference(items, "blueprintTypeID", blueprint_id)
        overlap = compare_keys(blueprint, catalogs, stage1.get(blueprint_id))
        has_admitted_recipe = any(row["outcome"] == "admitted-stage-1" for row in overlap)
        activities = [activity_inventory(blueprint, name, activity, identity, overlap, items, has_admitted_recipe)
                      for name, activity in sorted(blueprint["activities"].items())]
        counts = Counter(row["disposition"] for row in activities)
        blocked = identity["itemDisposition"] in {"held", "missing-source"} or any(
            row["outcome"] != "admitted-stage-1" for row in overlap)
        if has_admitted_recipe:
            status = "stage-1"
        elif blocked or (activities and counts["held"] == len(activities)):
            status = "held"
        elif not activities or identity["itemDisposition"] == "source-only" or counts["needs-qualification"]:
            status = "needs-qualification"
        else:
            status = "no-observed-conflict"
        blueprint_rows.append({"blueprintTypeID": blueprint_id, "name": identity["name"], "disposition": status,
                               "source": blueprint, "inventoryIdentity": identity, "targetNumericKeyOverlaps": overlap,
                               "scope": "activity-definition" if activities else "metadata-only",
                               "activityKeys": [row["key"] for row in activities],
                               "activityDispositions": {row["activity"]: row["disposition"] for row in activities},
                               "partiallyHeld": 0 < counts["held"] < len(activities)})
        activity_rows.extend(activities)
    return blueprint_rows, activity_rows


def write_jsonl(path, rows):
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(canonical(row) + "\n")
    return {**receipt(path), "path": path.name, "rows": len(rows)}


def summarize(blueprints, activities, catalogs):
    by_activity = defaultdict(Counter)
    held_reasons = Counter()
    qualification_reasons = Counter()
    type_hold_kinds = Counter()
    namespace_counts = {name: {"targetDefinitions": len(rows), "rawKeyOverlaps": 0} for name, (rows, _) in catalogs.items()}
    for row in blueprints:
        for overlap in row["targetNumericKeyOverlaps"]:
            namespace_counts[overlap["namespace"]]["rawKeyOverlaps"] += 1
    for row in activities:
        by_activity[row["activity"]][row["disposition"]] += 1
        held_reasons.update({reason["reason"] for reason in row["heldReasons"]})
        qualification_reasons.update({reason["reason"] for reason in row["qualificationReasons"]})
        type_hold_kinds.update(kind for kind, field in (("direct", "hasDirectHold"), ("inherited", "hasInheritedHold"))
                               if any(ref["itemDisposition"] == "held" and ref[field] for ref in row["references"]))
    blueprint_counts = Counter(row["disposition"] for row in blueprints)
    activity_counts = Counter(row["disposition"] for row in activities)
    return {"sourceBlueprints": len(blueprints), "sourceActivities": len(activities),
            "blueprintDispositions": {status: blueprint_counts[status] for status in DISPOSITIONS},
            "activityDispositions": {status: activity_counts[status] for status in DISPOSITIONS},
            "metadataOnlyBlueprints": sum(row["scope"] == "metadata-only" for row in blueprints),
            "partiallyHeldBlueprints": sum(row["partiallyHeld"] for row in blueprints),
            "activityDispositionsByKind": {name: {status: counts[status] for status in DISPOSITIONS}
                                          for name, counts in by_activity.items()},
            "targetKeyComparison": namespace_counts,
            "stage1ActivitiesWithNewAuditReasons": [row["key"] for row in activities
                                                   if row["disposition"] == "stage-1" and
                                                   (row["heldReasons"] or row["qualificationReasons"])],
            "activitiesWithTypeHoldKind": type_hold_kinds,
            "activitiesWithHoldReason": held_reasons, "activitiesWithQualificationReason": qualification_reasons}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--items", type=Path, required=True, help="complete Nebula items.jsonl census")
    parser.add_argument("--out", type=Path, required=True, help="directory for this read-only report")
    parser.add_argument("--stage1-overlay", type=Path, default=STAGE1_OVERLAY, help="approved Stage 1 recipe manifest")
    args = parser.parse_args()
    items_path, output, overlay = args.items.resolve(), args.out.resolve(), args.stage1_overlay.resolve()
    source, source_inputs = read_blueprints()
    items = read_item_census(items_path)
    catalogs, stage1, target_inputs = read_targets(overlay)
    blueprints, activities = classify(source, items, catalogs, stage1)
    stage1_ids = {row["blueprintTypeID"] for row in activities if row["disposition"] == "stage-1"}
    if len(blueprints) != 5233 or len(activities) != 18797 or stage1_ids != stage1.keys():
        raise ValueError("Incomplete blueprint inventory or Stage 1 comparison")
    output.mkdir(parents=True, exist_ok=True)
    reports = {"blueprints": write_jsonl(output / "blueprints.jsonl", blueprints),
               "activities": write_jsonl(output / "activities.jsonl", activities)}
    summary = {"format": "evejs-nebula-3712181-blueprint-inventory-v1", "sourceBuild": SOURCE_BUILD,
               "targetBuild": TARGET_BUILD, "source": source_inputs, "target": target_inputs,
               "itemCensus": {**receipt(items_path), "path": items_path.name},
               "counts": summarize(blueprints, activities, catalogs),
               "definition": {"no-observed-conflict": "No holds or qualification flags in the audited representation. Requires target admission.",
                              "needs-qualification": "No observed blocking reference or key overlap. Mechanics or item admission need review.",
                              "held": "An observed type hold, missing source reference, or overlapping recipe key blocks conversion.",
                              "stage-1": "Already admitted in the isolated Stage 1 candidate."},
               "outputs": reports}
    (output / "blueprint-inventory-summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n",
                                                            encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
