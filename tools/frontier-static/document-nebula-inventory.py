#!/usr/bin/env python3
"""Document the Nebula type and blueprint inventory beyond Stage 1."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parents[1]
REPORT_ROOT = ROOT / "_local/nebula-content-conversion"
STAGE1_TYPES = {27029, 27038, 27039}
STAGE1_BLUEPRINT = 27039
STAGE1_FILES = (
    "stage/3712181/.evejs-frontier-stage.json",
    "stage/3712181/code.ccp",
    "stage/3712181/manifest.dat",
    "store/manifest.json",
    "store/nebula-recipe-overlay.json",
    "store/data/itemTypes/data.json",
    "store/data/typeDogma/data.json",
)


def receipt(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": digest, "bytes": path.stat().st_size}


def stage1_receipts():
    stage = REPORT_ROOT / "candidate"
    if not stage.exists():
        return {}
    return {name: receipt(stage / name) for name in STAGE1_FILES}


def run(tool, *args):
    subprocess.run([sys.executable, "-B", str(TOOLS / tool), *map(str, args)], check=True)


def read_rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def write_rows(path, rows):
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n")


def unique(rows, key, expected_count, title):
    if len(rows) != expected_count or len({key(row) for row in rows}) != expected_count:
        raise ValueError(f"Unexpected count or duplicate identities in the {title} inventory")


def project_items(out):
    items = read_rows(out / "items.jsonl")
    unique(items, lambda row: row["typeID"], 41919, "item")
    dispositions = {"source-only", "same-id-no-observed-conflict", "held"}
    if {row["disposition"] for row in items} != dispositions:
        raise ValueError("Unexpected item dispositions")
    additional = [row for row in items if row["typeID"] not in STAGE1_TYPES and row["disposition"] != "held"]
    write_rows(out / "additional-types.jsonl", additional)
    return {
        "total": len(items),
        "allDispositions": Counter(row["disposition"] for row in items),
        "additionalDispositions": Counter(row["disposition"] for row in additional),
        "additionalWithPendingDependencies": sum(bool(row["pendingDependencies"]) for row in additional),
        "additionalPublished": Counter(row["disposition"] for row in additional if row["published"]),
    }


def project_blueprints(out):
    blueprints = read_rows(out / "blueprints.jsonl")
    activities = read_rows(out / "activities.jsonl")
    unique(blueprints, lambda row: row["blueprintTypeID"], 5233, "blueprint")
    unique(activities, lambda row: (row["blueprintTypeID"], row["activity"]), 18797, "blueprint activity")
    activity_keys = {row["key"] for row in activities}
    if len(activity_keys) != len(activities) or {key for row in blueprints for key in row["activityKeys"]} != activity_keys:
        raise ValueError("Blueprint and activity coverage differs")
    materialized = [row for row in activities if row["disposition"] == "stage-1"]
    if [(row["blueprintTypeID"], row["activity"]) for row in materialized] != [(STAGE1_BLUEPRINT, "manufacturing")]:
        raise ValueError("Unexpected Stage 1 activity roster")
    # Further activities of a multi-activity blueprint are evaluated separately.
    # The dedicated Stage 1 blueprint remains listed in the complete inventory.
    included = {"no-observed-conflict", "needs-qualification"}
    additional = [row for row in activities if row["disposition"] in included]
    additional_ids = {row["blueprintTypeID"] for row in additional} - {STAGE1_BLUEPRINT}
    additional_blueprints = [
        row for row in blueprints
        if (row["blueprintTypeID"] in additional_ids or (not row["activityKeys"] and row["disposition"] in included))
        and row["inventoryIdentity"]["itemDisposition"] not in {"held", "missing-source"}
    ]
    write_rows(out / "additional-blueprints.jsonl", additional_blueprints)
    write_rows(out / "additional-blueprint-activities.jsonl", additional)
    return {
        "totalBlueprints": len(blueprints),
        "blueprintsWithoutActivities": sum(not row["activityKeys"] for row in blueprints),
        "allBlueprintDispositions": Counter(row["disposition"] for row in blueprints),
        "totalActivities": len(activities),
        "additionalBlueprints": len(additional_blueprints),
        "additionalActivities": Counter(row["disposition"] for row in additional),
        "allActivityDispositions": Counter(row["disposition"] for row in activities),
        "activityDispositionsByKind": {
            name: Counter(row["disposition"] for row in activities if row["activity"] == name)
            for name in sorted({row["activity"] for row in activities})
        },
    }


def document(destination):
    before = stage1_receipts()
    with tempfile.TemporaryDirectory(prefix="inventory-", dir=REPORT_ROOT) as scratch:
        work = Path(scratch) / "report"
        work.mkdir()
        run("nebula_type_inventory.py", "--out", work)
        run("nebula_blueprint_inventory.py", "--items", work / "items.jsonl", "--out", work)
        items = project_items(work)
        recipes = project_blueprints(work)
        if before != stage1_receipts():
            raise ValueError("Stage 1 files changed during inventory generation")
        summary = {
            "sourceBuild": 2703993,
            "targetBuild": 3712181,
            "scope": "Documentation only. Additional entries require release qualification.",
            "items": items,
            "recipes": recipes,
            "stage1Receipts": before,
            "reports": {path.name: receipt(path) for path in sorted(work.iterdir()) if path.is_file()},
        }
        (work / "inventory-summary.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
        work.rename(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=REPORT_ROOT / "inventory", help="Fresh report directory")
    args = parser.parse_args()
    destination = args.out.resolve()
    if (REPORT_ROOT.resolve() != REPORT_ROOT or destination.parent != REPORT_ROOT or
            destination.exists() or destination.is_symlink()):
        parser.error(f"Choose a fresh directory directly under {REPORT_ROOT}")
    REPORT_ROOT.mkdir(parents=True, exist_ok=True)
    document(destination)
    print(destination)


if __name__ == "__main__":
    main()
