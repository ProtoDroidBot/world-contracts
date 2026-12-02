from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .exports import table_export_path
from .hashing import stable_value_hash
from .jsonlines import load_jsonl_table
from .models import ChangeOperation, FsdChangeSet


@dataclass(frozen=True, slots=True)
class RecordDifference:
    key: Any
    operation: str
    before_hash: str | None
    after_hash: str | None


@dataclass(slots=True)
class TableComparison:
    table_name: str
    inserted: int = 0
    updated: int = 0
    deleted: int = 0
    unchanged: int = 0
    differences: list[RecordDifference] = field(default_factory=list)


@dataclass(slots=True)
class MigrationResult:
    records: dict[Any, Any]
    applied: int
    conflicts: list[str]


def compare_table_exports(
    older_root: Path,
    newer_root: Path,
    table_name: str,
    *,
    detail_limit: int = 5000,
) -> TableComparison:
    older_path = table_export_path(older_root, table_name)
    newer_path = table_export_path(newer_root, table_name)
    if not older_path or not newer_path:
        raise FileNotFoundError(f"{table_name}.jsonl is missing from one of the builds")
    older = load_jsonl_table(older_path)
    newer = load_jsonl_table(newer_path)
    if not isinstance(older, dict) or not isinstance(newer, dict):
        raise TypeError("Build comparison currently requires keyed root tables")
    result = TableComparison(table_name)
    for key in sorted(set(older) | set(newer), key=lambda value: (type(value).__name__, str(value))):
        before = stable_value_hash(older[key]) if key in older else None
        after = stable_value_hash(newer[key]) if key in newer else None
        if before is None:
            operation = "insert"
            result.inserted += 1
        elif after is None:
            operation = "delete"
            result.deleted += 1
        elif before != after:
            operation = "update"
            result.updated += 1
        else:
            result.unchanged += 1
            continue
        if len(result.differences) < detail_limit:
            result.differences.append(RecordDifference(key, operation, before, after))
    return result


def migrate_change_set(
    change_set: FsdChangeSet,
    target_records: dict[Any, Any],
) -> MigrationResult:
    records = copy.deepcopy(target_records)
    conflicts: list[str] = []
    applied = 0
    for change in change_set.changes:
        if change.operation == ChangeOperation.INSERT:
            if change.key in records:
                conflicts.append(f"{change.key}: insert collides with an existing record")
                continue
            records[change.key] = copy.deepcopy(change.value)
        elif change.operation == ChangeOperation.DELETE:
            if change.key not in records:
                conflicts.append(f"{change.key}: delete target no longer exists")
                continue
            if change.before_hash and stable_value_hash(records[change.key]) != change.before_hash:
                conflicts.append(f"{change.key}: delete baseline changed")
                continue
            del records[change.key]
        elif change.operation == ChangeOperation.UPDATE:
            if change.key not in records:
                conflicts.append(f"{change.key}: update target no longer exists")
                continue
            target = records[change.key]
            try:
                for component in change.path[:-1]:
                    target = target[component]
                if not change.path:
                    if change.before_hash and stable_value_hash(target) != change.before_hash:
                        raise ValueError("record baseline changed")
                    records[change.key] = copy.deepcopy(change.value)
                else:
                    leaf = change.path[-1]
                    if change.before_hash and stable_value_hash(target[leaf]) != change.before_hash:
                        raise ValueError("field baseline changed")
                    target[leaf] = copy.deepcopy(change.value)
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                conflicts.append(f"{change.key}: {exc}")
                continue
        applied += 1
    return MigrationResult(records, applied, conflicts)
