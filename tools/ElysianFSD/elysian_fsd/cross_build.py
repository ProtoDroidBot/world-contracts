from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from .cfsd_shadow import transplant_integer_records_bulk
from .root_profile import infer_root_layout


class CrossBuildMigrationError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class CrossBuildMigrationResult:
    payload: bytes
    inserted_keys: tuple[int, ...]
    schema_fingerprint: str
    stride: int


def _nested_mapping_keys(value: Any) -> set[int]:
    result: set[int] = set()

    def visit(item: Any) -> None:
        if isinstance(item, dict):
            for key, child in item.items():
                if isinstance(key, int) and not isinstance(key, bool):
                    result.add(key)
                elif (
                    isinstance(key, str)
                    and key.lstrip("-").isdigit()
                ):
                    result.add(int(key))
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)

    visit(value)
    return result


def _nested_integer_values(value: Any) -> set[int]:
    """Collect authored integer scalars from one decoded record.

    Cross-build fixed records contain both native offsets and ordinary integer
    fields.  An ordinary value can coincidentally point at a plausible cFSD
    vector in the source body (an icon ID of 1392 is one real example).  Keep
    these decoded field values out of the pointer relocator for that record.
    """
    result: set[int] = set()

    def visit(item: Any) -> None:
        if isinstance(item, bool):
            return
        if isinstance(item, int):
            result.add(item)
        elif isinstance(item, dict):
            for key, child in item.items():
                if isinstance(key, int) and not isinstance(key, bool):
                    result.add(key)
                elif (
                    isinstance(key, str)
                    and key.lstrip("-").isdigit()
                ):
                    result.add(int(key))
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)

    visit(value)
    return result


def _nested_string_values(value: Any) -> set[bytes]:
    result: set[bytes] = set()

    def visit(item: Any) -> None:
        if isinstance(item, str):
            result.add(item.encode("utf-8"))
        elif isinstance(item, bytes):
            result.add(bytes(item))
        elif isinstance(item, dict):
            for child in item.values():
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)

    visit(value)
    return result


def _nested_vector_lengths(value: Any) -> set[int]:
    result: set[int] = set()

    def visit(item: Any) -> None:
        if isinstance(item, str):
            result.add(len(item.encode("utf-8")))
        elif isinstance(item, bytes):
            result.add(len(item))
        elif isinstance(item, list):
            result.add(len(item))
            for child in item:
                visit(child)
        elif isinstance(item, dict):
            for child in item.values():
                visit(child)

    visit(value)
    return result


def transplant_integer_records(
    target_payload: bytes,
    source_payload: bytes,
    source_records: dict[int, Any],
    keys: Iterable[int],
    *,
    existing_keys: Iterable[int] = (),
    target_records: dict[int, Any] | None = None,
    target_stride: int | None = None,
    record_transform: Callable[[int, bytes], bytes] | None = None,
    key_map: dict[int, int] | None = None,
) -> CrossBuildMigrationResult:
    """Transplant records between keyed cFSD tables.

    The ordinary path remains an exact-layout copy. A caller performing a
    separately verified cross-layout conversion may supply destination records
    and a fixed-record transform. ``key_map`` can assign requested source rows
    to fresh destination keys. Nested source pointers are still relocated by
    the shared transplant engine and must pass the destination native loader.
    """
    if target_payload[:16] != source_payload[:16]:
        raise CrossBuildMigrationError(
            "source and target schema fingerprints differ"
        )
    source_layout = infer_root_layout(source_payload, source_records)
    if (
        not source_layout.editable_mapping
        or source_layout.key_kind != "integer"
        or source_layout.stride is None
    ):
        raise CrossBuildMigrationError(
            "source table is not a profiled integer-keyed mapping"
        )
    destination_stride = int(source_layout.stride)
    if record_transform is not None:
        if target_stride is not None:
            destination_stride = int(target_stride)
        elif target_records is None:
            raise CrossBuildMigrationError(
                "cross-layout conversion requires decoded destination records"
            )
        else:
            target_layout = infer_root_layout(target_payload, target_records)
            if (
                not target_layout.editable_mapping
                or target_layout.key_kind != "integer"
                or target_layout.stride is None
            ):
                raise CrossBuildMigrationError(
                    "destination table is not a profiled integer-keyed mapping"
                )
            destination_stride = int(target_layout.stride)
    requested = tuple(sorted({int(key) for key in keys}))
    normalized_key_map = {
        int(source): int(target)
        for source, target in (key_map or {}).items()
    }
    unknown_mappings = sorted(set(normalized_key_map) - set(requested))
    if unknown_mappings:
        raise CrossBuildMigrationError(
            f"key map contains unrequested source keys: {unknown_mappings[:20]}"
        )
    target_keys = tuple(normalized_key_map.get(key, key) for key in requested)
    if len(set(target_keys)) != len(target_keys):
        raise CrossBuildMigrationError("key map produces duplicate target keys")
    missing = [key for key in requested if key not in source_records]
    if missing:
        raise CrossBuildMigrationError(
            f"source records are missing keys: {missing[:20]}"
        )
    collisions = sorted(set(target_keys) & {int(key) for key in existing_keys})
    if collisions:
        raise CrossBuildMigrationError(
            f"target already contains requested keys: {collisions[:20]}"
        )
    protected = set()
    for value in source_records.values():
        protected.update(_nested_mapping_keys(value))
    # Protect scalar IDs and enum values used by the records being imported.
    # These also occur in nested vectors (not only the fixed root record), so
    # they must be protected while relocating the shared source graph.
    for key in requested:
        protected.update(_nested_integer_values(source_records[key]))
    protected_strings: set[bytes] = set()
    for key in requested:
        protected_strings.update(
            _nested_string_values(source_records[key])
        )
    payload = transplant_integer_records_bulk(
        target_payload,
        source_payload,
        requested,
        destination_stride,
        protected_values=protected,
        record_protected_values={
            key: _nested_integer_values(source_records[key])
            for key in requested
        },
        protected_strings=protected_strings,
        record_vector_lengths={
            key: _nested_vector_lengths(source_records[key])
            for key in requested
        },
        # Every vector length the whole table contains. The relocator uses it
        # to tell a real count from a scalar that merely reads like one, and
        # so to stop a false pointer candidate vetoing a true one.
        table_vector_lengths={
            length
            for value in source_records.values()
            for length in _nested_vector_lengths(value)
        },
        source_stride=int(source_layout.stride),
        record_transform=record_transform,
        key_map=normalized_key_map,
    )
    return CrossBuildMigrationResult(
        payload=payload,
        inserted_keys=tuple(sorted(target_keys)),
        schema_fingerprint=source_payload[:16].hex(),
        stride=destination_stride,
    )


def merged_records(
    target_records: dict[int, Any],
    source_records: dict[int, Any],
    keys: Iterable[int],
) -> dict[int, Any]:
    result = copy.deepcopy(target_records)
    for key in keys:
        if key in result:
            raise CrossBuildMigrationError(
                f"target record already exists: {key}"
            )
        result[key] = copy.deepcopy(source_records[key])
    return result
