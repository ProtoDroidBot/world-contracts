from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Protocol

from .models import FsdDocument


class ReferenceCleanupError(RuntimeError):
    pass


class DocumentProvider(Protocol):
    def load(self, table_name: str) -> FsdDocument: ...


@dataclass(frozen=True, slots=True)
class LinkedReferenceRule:
    source_table: str
    collection_field: str
    reference_field: str
    target_table: str

    @property
    def display_path(self) -> str:
        return f"{self.collection_field}[].{self.reference_field}"


@dataclass(frozen=True, slots=True)
class InvalidLinkedReference:
    rule: LinkedReferenceRule
    record_key: Any
    collection_index: int
    value: Any


@dataclass(frozen=True, slots=True)
class ReferenceCleanupReport:
    table_name: str
    checked_references: int
    issues: tuple[InvalidLinkedReference, ...]

    @property
    def invalid_references(self) -> int:
        return len(self.issues)

    @property
    def affected_records(self) -> int:
        return len({issue.record_key for issue in self.issues})

    @property
    def affected_collections(self) -> int:
        return len(
            {
                (issue.record_key, issue.rule.collection_field)
                for issue in self.issues
            }
        )

    def counts_by_path(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for issue in self.issues:
            path = issue.rule.display_path
            result[path] = result.get(path, 0) + 1
        return result


# Reference removal is intentionally explicit. Numeric FSD fields frequently
# look like IDs without being foreign keys, so guessing from a field suffix can
# silently erase authored data. Add a rule only when the client relationship is
# known and the invalid value can be removed from a collection without inventing
# a replacement ID.
LINKED_REFERENCE_RULES: tuple[LinkedReferenceRule, ...] = (
    LinkedReferenceRule(
        "typedogma", "dogmaAttributes", "attributeID", "dogmaattributes"
    ),
    LinkedReferenceRule(
        "typedogma", "dogmaEffects", "effectID", "dogmaeffects"
    ),
)


def linked_reference_rules(table_name: str) -> tuple[LinkedReferenceRule, ...]:
    normalized = table_name.casefold()
    return tuple(
        rule
        for rule in LINKED_REFERENCE_RULES
        if rule.source_table.casefold() == normalized
    )


def supports_linked_reference_cleanup(table_name: str) -> bool:
    return bool(linked_reference_rules(table_name))


def _normalized_reference(value: Any) -> tuple[type, Any]:
    # JSON object keys can stringify integer IDs, while ordinary fields remain
    # integers. Treat those two encodings as the same ID without conflating bool
    # with 0/1 or accepting a lossy float conversion.
    if isinstance(value, bool):
        return bool, value
    if isinstance(value, int):
        return int, value
    if isinstance(value, str):
        stripped = value.strip()
        if (
            stripped
            and stripped.lstrip("-").isascii()
            and stripped.lstrip("-").isdigit()
        ):
            return int, int(stripped)
        return str, value
    return type(value), value


def _target_keys(
    document: FsdDocument, target_table: str
) -> set[tuple[type, Any]]:
    if not isinstance(document.records, dict):
        raise ReferenceCleanupError(
            f"Linked target {target_table} does not have a keyed root"
        )
    return {_normalized_reference(key) for key in document.records}


def inspect_invalid_linked_references(
    document: FsdDocument,
    documents: DocumentProvider,
) -> ReferenceCleanupReport:
    rules = linked_reference_rules(document.table_name)
    if not rules:
        raise ReferenceCleanupError(
            f"{document.table_name} has no registered removable linked references"
        )
    if not isinstance(document.records, dict):
        raise ReferenceCleanupError(
            f"{document.table_name} does not have a keyed root"
        )

    target_keys: dict[str, set[tuple[type, Any]]] = {}
    for rule in rules:
        normalized = rule.target_table.casefold()
        if normalized not in target_keys:
            try:
                target = documents.load(rule.target_table)
            except Exception as exc:
                raise ReferenceCleanupError(
                    f"Could not load linked target {rule.target_table}: {exc}"
                ) from exc
            target_keys[normalized] = _target_keys(target, rule.target_table)

    checked = 0
    issues: list[InvalidLinkedReference] = []
    for record_key, record in document.records.items():
        if not isinstance(record, dict):
            raise ReferenceCleanupError(
                f"{document.table_name}[{record_key!r}] is not an object record"
            )
        for rule in rules:
            collection = record.get(rule.collection_field)
            if not isinstance(collection, list):
                raise ReferenceCleanupError(
                    f"{document.table_name}[{record_key!r}].{rule.collection_field} "
                    "is not an array"
                )
            valid_keys = target_keys[rule.target_table.casefold()]
            for index, item in enumerate(collection):
                checked += 1
                if not isinstance(item, dict) or rule.reference_field not in item:
                    value = None
                else:
                    value = item[rule.reference_field]
                if _normalized_reference(value) not in valid_keys:
                    issues.append(
                        InvalidLinkedReference(rule, record_key, index, value)
                    )

    return ReferenceCleanupReport(
        table_name=document.table_name,
        checked_references=checked,
        issues=tuple(issues),
    )


def apply_linked_reference_cleanup(
    document: FsdDocument,
    report: ReferenceCleanupReport,
) -> int:
    if report.table_name.casefold() != document.table_name.casefold():
        raise ReferenceCleanupError(
            f"Cleanup report is for {report.table_name}, not {document.table_name}"
        )
    if not isinstance(document.records, dict):
        raise ReferenceCleanupError(
            f"{document.table_name} does not have a keyed root"
        )

    invalid_indexes: dict[tuple[Any, str], set[int]] = {}
    for issue in report.issues:
        token = (issue.record_key, issue.rule.collection_field)
        invalid_indexes.setdefault(token, set()).add(issue.collection_index)

    # Validate the report against the current document before changing any
    # collection. This prevents a dialog left open during another edit from
    # applying stale array indexes.
    replacements: dict[Any, dict[str, Any]] = {}
    for (record_key, field), indexes in invalid_indexes.items():
        try:
            collection = document.records[record_key][field]
        except (KeyError, TypeError) as exc:
            raise ReferenceCleanupError(
                "The document changed after its linked references were scanned; scan again"
            ) from exc
        if not isinstance(collection, list) or any(
            index < 0 or index >= len(collection) for index in indexes
        ):
            raise ReferenceCleanupError(
                "The document changed after its linked references were scanned; scan again"
            )
        for issue in report.issues:
            if issue.record_key != record_key or issue.rule.collection_field != field:
                continue
            item = collection[issue.collection_index]
            current_value = (
                item.get(issue.rule.reference_field)
                if isinstance(item, dict)
                else None
            )
            if (
                type(current_value) is not type(issue.value)
                or current_value != issue.value
            ):
                raise ReferenceCleanupError(
                    "The document changed after its linked references were scanned; "
                    "scan again"
                )
        replacement = replacements.setdefault(
            record_key, copy.deepcopy(document.records[record_key])
        )
        replacement[field] = [
            item
            for index, item in enumerate(collection)
            if index not in indexes
        ]

    for record_key, replacement in replacements.items():
        document.update_value(record_key, (), replacement)
    return sum(len(indexes) for indexes in invalid_indexes.values())


def remove_invalid_linked_references(
    document: FsdDocument,
    documents: DocumentProvider,
) -> ReferenceCleanupReport:
    report = inspect_invalid_linked_references(document, documents)
    apply_linked_reference_cleanup(document, report)
    return report
