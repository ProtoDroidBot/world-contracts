#!/usr/bin/env python3
"""Find same-ID Stillness review candidates for held Nebula manufacturing roles."""

import argparse
from collections import Counter, defaultdict
import importlib
import json
from pathlib import Path
import tempfile


inventory = importlib.import_module("document-nebula-inventory")
REPORT_ROOT = inventory.REPORT_ROOT
TARGET_TYPES = "_local/frontier-gameStore/3712181/data/itemTypes/data.json"
MARKET = "same-id-market-parent-review"
LABEL = "same-id-dogma-label-review"
HELD = {"held", "missing-source"}


def comparable_kind(item):
    if item is None or item["target"] is None:
        return "no-target-with-same-id"
    same_row = item["source"]["rowSha256"] == item["target"]["rowSha256"]
    reasons = item["directReasons"]
    if same_row and reasons and not item["inheritedHolds"] and not item["pendingDependencies"] and all(
            binding["disposition"] == "reuse" for binding in item["assetBindings"]):
        if all(reason["code"] == "definition-conflict" and reason["table"] == "marketGroups"
               and reason["fields"] == ["parentGroupID"] for reason in reasons):
            return MARKET
        if all(reason["code"] == "definition-conflict" and reason["table"] == "dogmaAttributes"
               and reason["fields"] == ["displayName"] for reason in reasons):
            return LABEL
    if same_row and item["inheritedHolds"] and not reasons:
        return "same-id-prerequisite-hold"
    return "same-id-other-hold"


def analyze(items, activities):
    counts = defaultdict(Counter)
    conditional = []
    all_rows = stage2_rows = 0
    for activity in activities:
        if activity["activity"] != "manufacturing" or activity["disposition"] != "held":
            continue
        all_rows += 1
        stage2 = any(reason["reason"] == "numeric-recipe-key-overlap" for reason in activity["heldReasons"])
        stage2_rows += stage2
        refs = [slot for slot in activity["references"] if slot["itemDisposition"] in HELD]
        for slot in refs:
            count = counts[slot["typeID"], slot["field"]]
            count["allHeldManufacturing"] += 1
            count["stage2KeyConflicts"] += stage2
        if refs and all(slot["field"] == "materials" and comparable_kind(items.get(slot["typeID"])) == MARKET
                        for slot in refs):
            conditional.append({
                "sourceBlueprintTypeID": activity["blueprintTypeID"], "name": activity["references"][0]["name"],
                "stage2KeyConflict": stage2, "sourceManufacturing": activity["source"],
                "materialTypeIDsRequiringApproval": sorted({slot["typeID"] for slot in refs}),
                "remainingQualification": activity["qualificationReasons"],
            })

    comparable_types = []
    for (type_id, role), count in sorted(counts.items()):
        item = items.get(type_id)
        comparable_types.append({
            "sourceTypeID": type_id, "role": role, "name": item["name"] if item else None,
            "reviewClass": comparable_kind(item), "occurrences": dict(count),
            "source": item["source"] if item else None, "sameIdTarget": item["target"] if item else None,
            "directHolds": item["directReasons"] if item else [],
            "inheritedHolds": item["inheritedHolds"] if item else [],
            "pendingDependencies": item["pendingDependencies"] if item else [],
        })
    return comparable_types, conditional, {"allHeldManufacturing": all_rows, "stage2KeyConflicts": stage2_rows}


def exact_name_matches(comparisons, target_types):
    def name_key(name):
        return " ".join((name or "").casefold().split())

    by_name = defaultdict(list)
    for row in target_types:
        if key := name_key(row["name"]):
            by_name[key].append(row)
    matches = []
    for row in comparisons:
        for target in by_name.get(name_key(row["name"]), []):
            if target["typeID"] == row["sourceTypeID"]:
                continue
            matches.append({
                "sourceTypeID": row["sourceTypeID"], "name": row["name"], "role": row["role"],
                "occurrences": row["occurrences"], "evidence": "name match only, compare behavior before reuse",
                "target": {key: target[key] for key in ("typeID", "name", "groupID", "categoryID", "volume", "published")},
            })
    return matches


def compare(source, destination):
    summary = json.loads((source / "inventory-summary.json").read_bytes())
    stage1 = inventory.stage1_receipts()
    if (summary["sourceBuild"], summary["targetBuild"], summary["stage1Receipts"]) != (2703993, 3712181, stage1):
        raise ValueError("Expected the current Nebula, Stillness and Stage 1 inventory")
    for name in ("items.jsonl", "activities.jsonl", "item-inventory-summary.json"):
        if inventory.receipt(source / name) != summary["reports"][name]:
            raise ValueError(f"Inventory report changed: {name}")
    authorities = json.loads((source / "item-inventory-summary.json").read_bytes())["inputFingerprints"]
    target_path = inventory.ROOT / TARGET_TYPES
    if inventory.receipt(target_path) != authorities[TARGET_TYPES]:
        raise ValueError("Refresh the inventory before using a changed target item registry")
    target_types = json.loads(target_path.read_bytes())["types"]
    items = {row["typeID"]: row for row in inventory.read_rows(source / "items.jsonl")}
    activity_rows = inventory.read_rows(source / "activities.jsonl")
    comparisons, conditional, coverage = analyze(items, activity_rows)
    same_name = exact_name_matches(comparisons, target_types)
    if stage1 != inventory.stage1_receipts():
        raise ValueError("Stage 1 changed during the role comparison")
    with tempfile.TemporaryDirectory(prefix="type-role-", dir=REPORT_ROOT) as scratch:
        report = Path(scratch) / "report"
        report.mkdir()
        inventory.write_rows(report / "type-role-comparison.jsonl", comparisons)
        inventory.write_rows(report / "market-parent-only-recipes.jsonl", conditional)
        inventory.write_rows(report / "same-name-target-ids.jsonl", same_name)
        receipt = {
            "sourceBuild": 2703993, "targetBuild": 3712181, "activitiesReviewed": coverage,
            "sourceReports": {name: summary["reports"][name] for name in ("items.jsonl", "activities.jsonl")},
            "reviewRows": len(comparisons), "conditionalRecipes": len(conditional),
            "sameNameDifferentIdRows": len(same_name), "targetItemTypes": authorities[TARGET_TYPES],
            "conditionalStage2BlueprintIDs": [row["sourceBlueprintTypeID"] for row in conditional if row["stage2KeyConflict"]],
            "reports": {path.name: inventory.receipt(path) for path in sorted(report.iterdir())},
        }
        (report / "summary.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n",
                                             encoding="utf-8", newline="\n")
        report.rename(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, default=REPORT_ROOT / "inventory")
    parser.add_argument("--out", type=Path, default=REPORT_ROOT / "held-blueprint-type-comparison")
    args = parser.parse_args()
    source, destination = args.inventory.resolve(), args.out.resolve()
    if (REPORT_ROOT.resolve() != REPORT_ROOT or source.parent != REPORT_ROOT or destination.parent != REPORT_ROOT
            or destination.exists() or destination.is_symlink()):
        parser.error(f"Use an inventory and a fresh report directory directly under {REPORT_ROOT}")
    compare(source, destination)
    print(destination)


if __name__ == "__main__":
    main()
