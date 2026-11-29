#!/usr/bin/env python3
"""Screen held Nebula blueprints for an additive Stage 2 key remap."""

import argparse
from collections import Counter, defaultdict
import importlib
import json
from pathlib import Path
import tempfile
import zipfile


inventory = importlib.import_module("document-nebula-inventory")
ROOT = inventory.ROOT
REPORT_ROOT = inventory.REPORT_ROOT
TARGET_ARCHIVE = ROOT / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp"
KEY_OVERLAP = "numeric-recipe-key-overlap"


def read_json(path):
    return json.loads(path.read_bytes())


def verify(path, saved):
    actual = inventory.receipt(path)
    if any(saved[key] != value for key, value in actual.items()):
        raise ValueError(f"Refresh the inventory before reviewing changed input {path}")


def native_support():
    with zipfile.ZipFile(TARGET_ARCHIVE) as archive:
        names = [name.casefold() for name in archive.namelist() if name.endswith(".pyc")]
    classic_prefixes = ("industry/", "eve/client/script/ui/shared/industry/", "eve/client/script/industry/")
    return {
        "archive": TARGET_ARCHIVE.relative_to(ROOT).as_posix(),
        "archiveFingerprint": inventory.receipt(TARGET_ARCHIVE),
        "classicClientMembers": {prefix: sum(name.startswith(prefix) for name in names) for prefix in classic_prefixes},
        "qualifiedStageActivityKinds": ["manufacturing"],
    }


def review_activity(activity, stage_kinds):
    remaining_holds = [reason for reason in activity["heldReasons"] if reason["reason"] != KEY_OVERLAP]
    needs_lane = activity["activity"] not in stage_kinds
    if remaining_holds:
        outcome = "held-after-remap"
    elif needs_lane:
        outcome = "target-lane-unqualified"
    elif activity["qualificationReasons"]:
        outcome = "needs-qualification"
    else:
        outcome = "eligible-for-stage-2-validation"
    return {
        "activity": activity["activity"], "source": activity["source"],
        "disposition": outcome, "remainingHolds": remaining_holds,
        "references": activity["references"], "qualificationReasons": activity["qualificationReasons"],
        "requiresAdditionalTargetLane": needs_lane,
    }


def review_blueprints(blueprints, activities, stage_kinds):
    by_blueprint = defaultdict(list)
    for activity in activities:
        if any(reason["reason"] == KEY_OVERLAP for reason in activity["heldReasons"]):
            by_blueprint[activity["blueprintTypeID"]].append(activity)
    rows = []
    for blueprint in blueprints:
        collisions = [entry for entry in blueprint["targetNumericKeyOverlaps"] if entry["outcome"] != "admitted-stage-1"]
        if not collisions:
            continue
        blueprint_id = blueprint["blueprintTypeID"]
        selected = by_blueprint.pop(blueprint_id, [])
        if [row["key"] for row in selected] != blueprint["activityKeys"]:
            raise ValueError(f"Missing overlap coverage for blueprint {blueprint_id}")
        rows.append({
            "sourceBlueprintTypeID": blueprint_id, "name": blueprint["name"],
            "inventoryIdentity": blueprint["inventoryIdentity"], "targetNumericKeyOverlaps": collisions,
            "activities": [review_activity(activity, stage_kinds) for activity in selected],
        })
    if by_blueprint:
        raise ValueError("Unmatched blueprint activity overlaps")
    return rows


def review(source, destination):
    stage1 = inventory.stage1_receipts()
    manifest = read_json(source / "inventory-summary.json")
    if (manifest["sourceBuild"], manifest["targetBuild"]) != (2703993, 3712181) or manifest["stage1Receipts"] != stage1:
        raise ValueError("Expected the current 2703993 inventory and verified Stage 1 baseline")
    for name in ("items.jsonl", "item-inventory-summary.json", "blueprints.jsonl", "activities.jsonl",
                 "blueprint-inventory-summary.json"):
        verify(source / name, manifest["reports"][name])
    item_summary = read_json(source / "item-inventory-summary.json")
    for path, entry in item_summary["inputFingerprints"].items():
        verify(ROOT / path, entry)
    blueprint_summary = read_json(source / "blueprint-inventory-summary.json")
    for entry in (*blueprint_summary["source"].values(), *blueprint_summary["target"]["files"],
                  *blueprint_summary["target"]["compositionFiles"]):
        verify(ROOT / entry["path"], entry)
    native = native_support()
    rows = review_blueprints(inventory.read_rows(source / "blueprints.jsonl"),
                             inventory.read_rows(source / "activities.jsonl"), native["qualifiedStageActivityKinds"])
    outcomes = defaultdict(Counter)
    for row in rows:
        for activity in row["activities"]:
            outcomes[activity["activity"]][activity["disposition"]] += 1
    if inventory.stage1_receipts() != stage1:
        raise ValueError("Stage 1 changed during the Stage 2 review")
    with tempfile.TemporaryDirectory(prefix="stage2-", dir=REPORT_ROOT) as scratch:
        report = Path(scratch) / "report"
        report.mkdir()
        records = report / "blueprint-remap-review.jsonl"
        inventory.write_rows(records, rows)
        summary = {
            "sourceBuild": 2703993, "targetBuild": 3712181, "blueprintKeyConflicts": len(rows),
            "activityOutcomes": dict(outcomes), "nativeTarget": native, "stage1Receipts": stage1,
            "sourceInventory": inventory.receipt(source / "inventory-summary.json"),
            "report": {"file": records.name, **inventory.receipt(records)},
        }
        (report / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n",
                                             encoding="utf-8", newline="\n")
        report.rename(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, default=REPORT_ROOT / "inventory")
    parser.add_argument("--out", type=Path, default=REPORT_ROOT / "stage-2-blueprint-review")
    args = parser.parse_args()
    source, destination = args.inventory.resolve(), args.out.resolve()
    if (REPORT_ROOT.resolve() != REPORT_ROOT or source.parent != REPORT_ROOT or destination.parent != REPORT_ROOT
            or destination.exists() or destination.is_symlink()):
        parser.error(f"Use an inventory and a fresh report directory directly under {REPORT_ROOT}")
    review(source, destination)
    print(destination)


if __name__ == "__main__":
    main()
