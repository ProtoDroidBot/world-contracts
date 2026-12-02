"""Compile type-list membership changes using the target client's native layout."""
from __future__ import annotations

import copy
import os
import struct
import tempfile
from pathlib import Path

from elysian_fsd.binary import CfsdHeader, CfsdRootIndex
from elysian_fsd.cfsd_shadow import append_vector, finalize_cfsd_payload
from elysian_fsd.cross_build import _nested_integer_values
from elysian_fsd.documents import DocumentLoader
from elysian_fsd.general_compiler import GeneralCfsdDocumentEncoder
from elysian_fsd.native_loader import NativeLoaderHost


class MembershipCompileError(RuntimeError):
    pass


def _uint32_values(value):
    return (isinstance(value, list) and all(isinstance(item, int) and not isinstance(item, bool)
                                          and 0 <= item <= 0xFFFFFFFF for item in value))


def _vector_offsets(payload: bytes, stride: int, records: dict, field: str) -> list[int]:
    """Find field pointers matching every target row's decoded uint32 vector."""
    body = payload[32:]
    root = CfsdRootIndex.parse(payload, CfsdHeader.parse(payload))
    physical = []
    for pointer in root.bucket_offsets:
        count = struct.unpack_from("<Q", body, pointer - 8)[0]
        for index in range(count):
            position = pointer + index * stride
            key = struct.unpack_from("<I", body, position)[0]
            values = records[key].get(field)
            if not _uint32_values(values):
                raise MembershipCompileError(f"typelist.{field} is not a uint32 membership vector")
            physical.append((position, values))
    candidates = []
    for offset in range(8, stride - 7, 4):
        valid = True
        for position, values in physical:
            pointer = struct.unpack_from("<Q", body, position + offset)[0]
            if pointer == 0:
                if values:
                    valid = False
                    break
                continue
            if pointer < 8 or pointer + len(values) * 4 > len(body):
                valid = False
                break
            count = struct.unpack_from("<Q", body, pointer - 8)[0]
            if count != len(values) or list(struct.unpack_from(f"<{count}I", body, pointer)) != values:
                valid = False
                break
        if valid:
            candidates.append(offset)
    return candidates


def _template(records: dict, desired: dict) -> int:
    candidates = []
    for key, record in records.items():
        if record.keys() != desired.keys():
            continue
        compatible = all(
            isinstance(record[field], list) and _uint32_values(value)
            if isinstance(value, list) else type(record[field]) is type(value)
            for field, value in desired.items()
        )
        if not compatible:
            continue
        candidates.append(key)
    if not candidates:
        raise MembershipCompileError("No target-native typelist template has the requested fields and scalar types")
    return min(candidates, key=lambda key: (sum(records[key][field] != value for field, value in desired.items()), key))


def _check_existing(key: int, before: dict, desired: dict) -> None:
    if before.keys() != desired.keys():
        raise MembershipCompileError(f"typelist[{key}]: existing metadata fields must be preserved")
    for field, old in before.items():
        new = desired[field]
        if isinstance(old, list):
            if not _uint32_values(new) or new[:len(old)] != old:
                raise MembershipCompileError(f"typelist[{key}].{field}: existing memberships must be preserved in order")
        elif type(old) is not type(new) or old != new:
            raise MembershipCompileError(f"typelist[{key}].{field}: existing metadata must be preserved")


def compile_memberships(profile, export_root, target_rows: dict, desired: dict, destination: Path) -> Path:
    """Stage existing-row appends and new roles; commit only after native parity.

    ``desired`` contains complete target-schema records. Existing records may
    only append memberships. New roles clone a target-native record, then
    replace its selectors and metadata without copying any donor binary layout.
    """
    if any(isinstance(key, bool) or not isinstance(key, int) or not 0 <= key <= 0xFFFFFFFF for key in desired):
        raise MembershipCompileError("Type-list IDs must be uint32 integers")
    if any(not isinstance(row, dict) for row in desired.values()):
        raise MembershipCompileError("Desired type-list records must be mappings")
    for key in set(desired) & set(target_rows):
        _check_existing(key, target_rows[key], desired[key])
    for row in desired.values():
        if any(isinstance(value, list) and not _uint32_values(value) for value in row.values()):
            raise MembershipCompileError("Membership selectors must contain uint32 integers")
    output = Path(destination).resolve()
    if output.suffix.lower() != ".fsdbinary":
        output /= "typelist.fsdbinary"
    output.parent.mkdir(parents=True, exist_ok=True)
    table = profile.table("typelist")
    original = table.resource_path.read_bytes()
    native = NativeLoaderHost(profile)
    general = GeneralCfsdDocumentEncoder(profile, DocumentLoader(profile, export_root), native=native)
    layout = general.layout("typelist", original, target_rows)
    if not layout.editable_mapping or layout.key_kind != "integer":
        raise MembershipCompileError("Type-list root must be a target-native integer mapping")
    working = copy.deepcopy(target_rows)
    untouched = [key for key in target_rows if key not in desired]
    baseline = native.verify_table("typelist", probes=[{"keysDigest": untouched}], persist=False, semantic=False)
    if not baseline.success:
        raise MembershipCompileError(f"Cannot verify original type lists: {baseline.error}")
    offsets = {}
    payload = original
    with tempfile.TemporaryDirectory(prefix=".typelist-memberships-", dir=output.parent) as name:
        candidate_file = Path(name) / "typelist.fsdbinary"
        for key, expected in sorted(desired.items()):
            protected = _nested_integer_values([*working.values(), *desired.values()])
            if key not in working:
                template = _template({old_key: working[old_key] for old_key in target_rows}, expected)
                neighbors = [old_key for old_key in working
                             if old_key % int(layout.bucket_count) == key % int(layout.bucket_count)]
                payload = general._clone_verified("typelist", payload, layout, template, key,
                                                  neighbors, working, protected)
                working[key] = copy.deepcopy(working[template])
            current = copy.deepcopy(working[key])
            for field, value in expected.items():
                old = current[field]
                if old == value:
                    continue
                if isinstance(value, list):
                    if field not in offsets:
                        offsets[field] = _vector_offsets(original, int(layout.stride), target_rows, field)
                    private, context = general._private_record(payload, layout, key, protected)
                    after = {**current, field: copy.deepcopy(value)}
                    accepted = False
                    for offset in offsets[field]:
                        body = bytearray(private[32:])
                        location = context.record_offset + offset
                        old_pointer = struct.unpack_from("<Q", body, location)[0]
                        pointer = append_vector(body, struct.pack(f"<{len(value)}I", *value), len(value),
                                                pointer_modulo=old_pointer % 8)
                        struct.pack_into("<Q", body, location, pointer)
                        candidate = finalize_cfsd_payload(private[:32] + body)
                        candidate_file.write_bytes(candidate)
                        report = native.verify_table("typelist", resource_path=candidate_file,
                            probes=[{"key": key}], persist=False, semantic=False, timeout=60)
                        if report.success and report.probes and report.probes[0].get("value") == after:
                            payload, current = candidate, after
                            accepted = True
                            break
                    if not accepted:
                        raise MembershipCompileError(f"typelist[{key}].{field}: no native-verified vector pointer")
                else:
                    if not isinstance(value, (str, int, float, bool)):
                        raise MembershipCompileError(f"typelist[{key}].{field}: unsupported metadata value")
                    payload = general._patch_leaf("typelist", payload, layout, key, (field,), old, value, protected)
                    current[field] = copy.deepcopy(value)
            working[key] = current
        candidate_file.write_bytes(payload)
        report = native.verify_table("typelist", resource_path=candidate_file,
            probes=[{"keysDigest": untouched}, *({"key": key} for key in desired)], persist=False, semantic=False)
        expected_count = len(target_rows) + len(set(desired) - set(target_rows))
        if (not report.success or report.row_count != expected_count or not report.probes
                or report.probes[0] != baseline.probes[0]):
            raise MembershipCompileError(f"Type-list native preservation failed: {report.error or 'changed rows/count'}")
        for key, probe in zip(desired, report.probes[1:]):
            if not probe.get("present") or probe.get("value") != desired[key]:
                raise MembershipCompileError(f"typelist[{key}]: native record differs from requested membership role")
        if len(report.probes) != len(desired) + 1:
            raise MembershipCompileError("Native validation omitted a requested membership role")
        os.replace(candidate_file, output)
    return output
