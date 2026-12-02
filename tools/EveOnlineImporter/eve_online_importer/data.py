"""Stage selected EVE Online records in the target client's native schemas.

This module never installs files. Same-schema records may be relocated only
after comparing fingerprints; changed schemas are rebuilt from a target-native
template and every resulting record is checked by the target generated loader.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import pickle
import struct
from collections import deque
from pathlib import Path
from typing import Any

from elysian_fsd.compiler import FsdCompiler
from elysian_fsd.binary import CfsdHeader, CfsdRootIndex
from elysian_fsd.cross_build import transplant_integer_records, _nested_integer_values
from elysian_fsd.cfsd_shadow import finalize_cfsd_payload
from elysian_fsd.discovery import discover_build_profile
from elysian_fsd.documents import DocumentLoader
from elysian_fsd.exports import discover_export_root, table_export_path
from elysian_fsd.general_compiler import GeneralCfsdDocumentEncoder
from elysian_fsd.hashing import sha256_file
from elysian_fsd.jsonlines import load_jsonl_table
from elysian_fsd.native_export import export_client_tables, export_is_current
from elysian_fsd.native_loader import NativeLoaderHost
from elysian_fsd.resource_index import ResourceIndex


TYPE_METADATA_WITHOUT_FRONTIER_FIELDS = {
    "certificateTemplate", "designerIDs", "isisGroupID", "quoteAuthorID", "quoteID", "soundID",
}
REFERENCE_FIELDS = {
    "types": {"groupID": "groups", "graphicID": "graphicids", "iconID": "iconids",
              "marketGroupID": "marketgroups", "metaGroupID": "metagroups",
              "raceID": "races", "factionID": "factions",
              "variationParentTypeID": "types", "wreckTypeID": "types"},
    "groups": {"categoryID": "categories"},
    "marketgroups": {"parentGroupID": "marketgroups", "iconID": "iconids"},
    "graphicids": {"explosionBucketID": "explosionbucketids", "graphicLocationID": "graphiclocations",
                   "sofMaterialSetID": "graphicmaterialsets"},
    "dogmaattributes": {"categoryID": "dogmaattributecategories", "unitID": "dogmaunits",
                        "iconID": "iconids"},
}
SOF_PREFIX = "res:/dx9/model/spaceobjectfactory/"
TYPE_KEYED_TABLES = {"types", "typedogma", "requiredskillsfortypes", "spacecomponentsbytype"}


def normalize_type_id_map(value: dict[int, int] | None) -> dict[int, int]:
    """Validate an explicit source type ID -> stored type ID mapping."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise DataConversionError("Stored type ID mappings must be a source-to-target mapping")
    result: dict[int, int] = {}
    for raw_source, raw_target in value.items():
        if (isinstance(raw_source, bool) or isinstance(raw_target, bool)
                or not isinstance(raw_source, int) or not isinstance(raw_target, int)
                or not 0 < raw_source <= 0xFFFFFFFF or not 0 < raw_target <= 0xFFFFFFFF):
            raise DataConversionError("Stored type ID mappings require positive 32-bit integer source and target IDs")
        if raw_source == raw_target:
            raise DataConversionError(f"Stored type ID for {raw_source} must be different from its source ID")
        result[raw_source] = raw_target
    duplicates = sorted(target for target in set(result.values()) if list(result.values()).count(target) > 1)
    if duplicates:
        raise DataConversionError(f"Stored type IDs must be unique; repeated IDs: {duplicates}")
    return result


def _remap_id(value: Any, mapping: dict[int, int]) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return mapping.get(value, value)
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return float(mapping.get(int(value), int(value)))
    return value


def _remap_type_references(value: Any, mapping: dict[int, int], field: str = "") -> Any:
    """Rewrite explicitly named type-ID scalars, vectors, and keyed sets."""
    folded = field.casefold()
    if folded.endswith("typeid"):
        return _remap_id(value, mapping)
    if isinstance(value, dict):
        result = {}
        keys_are_types = folded.endswith("typeids")
        for key, child in value.items():
            new_key = key
            if keys_are_types and not isinstance(key, bool):
                numeric = int(key) if isinstance(key, str) and key.isascii() and key.isdecimal() else key
                if isinstance(numeric, int):
                    stored = mapping.get(numeric, numeric)
                    new_key = str(stored) if isinstance(key, str) else stored
            if new_key in result:
                raise DataConversionError(f"Type ID remapping creates a duplicate reference in {field}")
            result[new_key] = _remap_type_references(child, mapping, str(key))
        return result
    if isinstance(value, list):
        if folded.endswith("typeids"):
            return [_remap_id(child, mapping) for child in value]
        return [_remap_type_references(child, mapping, field) for child in value]
    if isinstance(value, tuple):
        if folded.endswith("typeids"):
            return tuple(_remap_id(child, mapping) for child in value)
        return tuple(_remap_type_references(child, mapping, field) for child in value)
    return value


def _record_references(table: str, row: Any) -> list[tuple[str, int]]:
    """Read explicit static-data identifiers; never guess refs from arbitrary numbers."""
    refs = set()
    if not isinstance(row, dict):
        return []
    for field, destination in REFERENCE_FIELDS.get(table, {}).items():
        value = row.get(field)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            refs.add((destination, value))
    if table == "dogmaeffects":
        def visit(value):
            if isinstance(value, dict):
                for field, child in value.items():
                    destination = ("dogmaattributes" if str(field).endswith("AttributeID")
                                   else "types" if field in {"skillTypeID", "requiredSkillID", "typeID"}
                                   else "groups" if field in {"groupID", "groupId"} else None)
                    if destination and isinstance(child, int) and not isinstance(child, bool) and child > 0:
                        refs.add((destination, child))
                    visit(child)
            elif isinstance(value, list):
                for child in value: visit(child)
        visit(row)
    return sorted(refs)


def _gameplay_conflicts(table: str, source: Any, target: Any) -> list[str]:
    if not isinstance(source, dict) or not isinstance(target, dict):
        return ["record"] if not _native_equal(source, target) else []
    if table == "groups":
        critical = {"categoryID"}
    elif table == "dogmaattributes":
        critical = {"name", "dataType", "unitID", "stackable", "defaultValue"}
    elif table == "dogmaeffects":
        presentation = {"displayNameID", "descriptionID", "iconID", "published", "sfxName"}
        critical = (set(source) | set(target)) - presentation
    elif table in {"typedogma", "requiredskillsfortypes", "spacecomponentsbytype"}:
        critical = set(source) | set(target)
    else:
        critical = set()
    return sorted(field for field in critical if not _native_equal(source.get(field), target.get(field)))


def _convert_recharge(row: dict, source_attributes: dict, target_attributes: dict) -> tuple[dict, dict | None]:
    """Convert the declared legacy duration into Frontier's nominal linear rate."""
    entries = {item["attributeID"]: item for item in row.get("dogmaAttributes", [])}
    if (55 not in entries or source_attributes.get(55, {}).get("unitID") != 101
            or target_attributes.get(55, {}).get("unitID") != 207):
        return row, None
    duration = entries[55].get("value")
    capacity = entries.get(482, {}).get("value")
    if (not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration < 0
            or not isinstance(capacity, (int, float)) or not math.isfinite(capacity) or capacity <= 0):
        raise DataConversionError("Capacitor recharge conversion requires a nonnegative duration and positive capacity (482)")
    converted = copy.deepcopy(row)
    rate = capacity / (duration / 1000.0) if duration else 0.0
    for item in converted["dogmaAttributes"]:
        if item["attributeID"] == 55: item["value"] = rate
    return converted, {"capacitorRechargeModel": "frontier-linear", "sourceRechargeMilliseconds": duration,
                       "capacitorCapacity": capacity, "targetRechargePerSecond": rate}


def _server_reference_groups(converted_records: dict, target_tables: dict, target_messages: dict) -> dict:
    """Carry shared native group labels without requiring a second export cache."""
    imported_groups = {int(key) for key in converted_records.get("groups", {})}
    required = {row["groupID"] for row in converted_records.get("types", {}).values()
                if isinstance(row, dict) and isinstance(row.get("groupID"), int)} - imported_groups
    groups = target_tables.get("groups", {})
    english = target_messages.get("res:/localizationfsd/localization_fsd_en-us.pickle", (None, {}, None))[1]
    result = {}
    for key in sorted(required):
        row = groups.get(key)
        if not isinstance(row, dict):
            continue
        value = english.get(row.get("groupNameID", row.get("nameID")))
        name = value[0] if isinstance(value, (tuple, list)) and value else value
        if isinstance(name, bytes):
            name = name.decode("utf-8", "replace")
        if not isinstance(name, str):
            name = row.get("name")
        if isinstance(name, str) and isinstance(row.get("categoryID"), int):
            result[str(key)] = {"categoryID": row["categoryID"], "name": name}
    return result


class DataConversionError(RuntimeError):
    pass


def _primitive_pickle(payload: bytes):
    import pickletools

    forbidden = {"GLOBAL", "STACK_GLOBAL", "REDUCE", "BUILD", "OBJ", "INST", "NEWOBJ",
                 "NEWOBJ_EX", "EXT1", "EXT2", "EXT4", "PERSID", "BINPERSID"}
    if any(op.name in forbidden for op, _arg, _position in pickletools.genops(payload)):
        raise DataConversionError("Localization contains nonprimitive pickle instructions")

    class PrimitiveUnpickler(pickle.Unpickler):
        def find_class(self, module, name):
            raise DataConversionError("Localization pickle attempted to load a Python class")

        def persistent_load(self, identifier):
            raise DataConversionError("Localization pickle attempted to load a persistent object")

    return PrimitiveUnpickler(io.BytesIO(payload), encoding="bytes").load()


def _shape(value: Any) -> Any:
    if isinstance(value, dict):
        return ("object", tuple((str(key), _shape(child)) for key, child in sorted(value.items(), key=lambda x: str(x[0]))))
    if isinstance(value, list):
        return ("list", tuple(_shape(child) for child in value))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "number"
    return type(value).__name__


def _differences(before: Any, after: Any, path: tuple = ()) -> list[tuple[tuple, Any, Any]]:
    if isinstance(before, dict) and isinstance(after, dict) and before.keys() == after.keys():
        return [change for key in before for change in _differences(before[key], after[key], (*path, key))]
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        return [change for i, child in enumerate(before) for change in _differences(child, after[i], (*path, i))]
    return [] if before == after else [(path, before, after)]


def _dict_key_paths(value: Any, old: int, new: int, path: tuple = ()) -> list[tuple[tuple, Any, Any]]:
    """Find mapping-key changes already represented in a desired record."""
    result = []
    if isinstance(value, dict):
        for old_key in (old, str(old)):
            new_key = str(new) if isinstance(old_key, str) else new
            if old_key in value and new_key not in value:
                result.append((path, old_key, new_key))
        for key, child in value.items():
            result.extend(_dict_key_paths(child, old, new, (*path, key)))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            result.extend(_dict_key_paths(child, old, new, (*path, index)))
    return result


def _at_path(value: Any, path: tuple) -> Any:
    for part in path:
        value = value[part]
    return value


def _native_equal(actual: Any, expected: Any) -> bool:
    if isinstance(actual, dict) and isinstance(expected, dict):
        actual = {(str(key)[2:] if str(key).startswith(("i:", "s:")) and str(key) not in expected else str(key)): value
                  for key, value in actual.items()}
        expected = {str(key): value for key, value in expected.items()}
        return actual.keys() == expected.keys() and all(_native_equal(actual[key], expected[key]) for key in actual)
    if isinstance(actual, list) and isinstance(expected, list):
        return len(actual) == len(expected) and all(_native_equal(a, b) for a, b in zip(actual, expected))
    if isinstance(actual, bool) or isinstance(expected, bool):
        return type(actual) is type(expected) and actual == expected
    if isinstance(actual, int) and isinstance(expected, int):
        return actual == expected
    if isinstance(expected, int) and isinstance(actual, float):
        return actual == expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-8)
    return actual == expected


def _project_record(table: str, source: dict, targets: dict) -> tuple[dict, int, list[str]]:
    """Choose a native template containing every desired field and nested shape."""
    known_fields = set().union(*(set(row) for row in targets.values() if isinstance(row, dict)))
    omitted = set(source) - known_fields
    allowed = TYPE_METADATA_WITHOUT_FRONTIER_FIELDS if table == "types" else set()
    if omitted - allowed:
        raise DataConversionError(f"{table}: Frontier has no fields {sorted(omitted - allowed)}")
    desired = {key: copy.deepcopy(value) for key, value in source.items() if key in known_fields}
    if table == "types" and "platforms" in known_fields:
        desired.setdefault("platforms", 0)
    candidates = [(key, row) for key, row in targets.items() if isinstance(row, dict)
                  and desired.keys() <= row.keys()
                  and all(_shape(row[field]) == _shape(value) for field, value in desired.items())]
    if not candidates:
        raise DataConversionError(f"{table}: no target-native template has fields/sequence shapes {sorted(desired)}")
    key, _row = min(candidates, key=lambda pair: (len(set(pair[1]) - set(desired)),
        len(_differences({field: pair[1][field] for field in desired}, desired)), pair[0]))
    return desired, int(key), sorted(omitted)


def _optional_presence_bits(payload: bytes, stride: int, records: dict, fields: set[str]):
    """Locate candidate presence bits using every decoded target root record."""
    root = CfsdRootIndex.parse(payload, CfsdHeader.parse(payload))
    body = payload[32:]
    physical = []
    for pointer in root.bucket_offsets:
        count = struct.unpack_from("<Q", body, pointer - 8)[0]
        for index in range(count):
            position = pointer + index * stride
            if position + stride > len(body):
                raise DataConversionError("Target record extends outside its native payload")
            key = struct.unpack_from("<I", body, position)[0]
            physical.append((body[position:position + stride], records[key]))
    result = set()
    for field in fields:
        present = [(row, field in decoded) for row, decoded in physical]
        if {exists for _row, exists in present} != {True, False}:
            continue
        for offset in range(4, stride):
            for bit in range(8):
                if all(bool(row[offset] & (1 << bit)) == exists for row, exists in present):
                    result.add((offset, bit))
    return sorted(result)


class _Planner:
    def __init__(self, source: Path, target: Path, destination: Path):
        self.source_profile = discover_build_profile(source)
        self.target_profile = discover_build_profile(target)
        self.source_index = ResourceIndex.load(source)
        self.target_index = ResourceIndex.load(target)
        self.destination = destination.resolve()
        self.destination.mkdir(parents=True, exist_ok=True)
        self.source_exports = discover_export_root(self.source_profile.build)
        self.target_exports = discover_export_root(self.target_profile.build)
        if self.source_exports and not export_is_current(self.source_profile, self.source_exports):
            self.source_exports = None
        if self.target_exports and not export_is_current(self.target_profile, self.target_exports):
            self.target_exports = None
        self.source_tables: dict[str, dict] = {}
        self.target_tables: dict[str, dict] = {}
        self.wanted: dict[str, dict[int, Any]] = {}
        self.source_keys: dict[str, dict[int, int]] = {}
        self.type_id_map: dict[int, int] = {}
        self.membership_updates: dict[int, dict] = {}
        self.converted_records: dict[str, dict[int, Any]] = {}
        self.server_type_overrides: dict[int, dict] = {}
        self.conversions: list[dict] = []
        self.warnings: list[str] = []
        self.blockers: list[str] = []
        self.resources: set[str] = set()
        self.replacements: list[dict] = []
        self.proofs: list[dict] = []
        self.source_messages: dict[str, tuple[Any, dict]] = {}
        self.target_messages: dict[str, tuple[Any, dict, Any]] = {}
        self.localized_ids: dict[int, int] = {}
        self._next_message = 0

    def table(self, name: str, *, source: bool) -> dict:
        cache = self.source_tables if source else self.target_tables
        if name in cache:
            return cache[name]
        profile = self.source_profile if source else self.target_profile
        if name not in profile.tables:
            cache[name] = {}
            return cache[name]
        table = profile.table(name)
        if hashlib.md5(table.resource_path.read_bytes()).hexdigest() != table.resource_md5:
            raise DataConversionError(f"{name}: client payload does not match its resource index; refresh the client/export")
        export_root = self.source_exports if source else self.target_exports
        path = table_export_path(export_root, name) if export_root else None
        if path is None:
            export_root = export_root or self.destination / ("source-exports" if source else "target-exports")
            export_client_tables(profile, [name], destination=export_root)
            path = export_root / f"{name}.jsonl"
            if source:
                self.source_exports = export_root
            else:
                self.target_exports = export_root
        records = load_jsonl_table(path)
        cache[name] = records if isinstance(records, dict) else {}
        return cache[name]

    def _messages(self) -> None:
        if self.target_messages:
            return
        for index, target in ((self.source_index, False), (self.target_index, True)):
            for record in index.records:
                logical = record.logical_path.casefold()
                if not logical.startswith("res:/localizationfsd/localization_fsd_") or not logical.endswith(".pickle") or logical.endswith("_main.pickle"):
                    continue
                payload = index.read(record)
                # Client language dictionaries contain primitives; reject globals
                # before unpickling instead of running a donor serialization hook.
                language, messages = _primitive_pickle(payload)
                if target:
                    self.target_messages[logical] = (language, dict(messages), record)
                else:
                    self.source_messages[logical] = (language, messages)
        self._next_message = max((key for _lang, messages, _record in self.target_messages.values()
                                 for key in messages if isinstance(key, int)), default=0) + 1
        if "res:/localizationfsd/localization_fsd_en-us.pickle" not in self.target_messages:
            raise DataConversionError("Target English localization is required for imported names/descriptions")

    def localize(self, record: dict) -> dict:
        fields = [key for key in record if key.endswith(("NameID", "DescriptionID"))
                  or key in {"nameID", "descriptionID", "displayNameID", "tooltipTitleID", "tooltipDescriptionID"}]
        if not fields:
            return record
        self._messages()
        result = copy.deepcopy(record)
        for field in fields:
            old = result[field]
            if not isinstance(old, int) or old <= 0:
                continue
            if old not in self.localized_ids:
                english = self.source_messages.get("res:/localizationfsd/localization_fsd_en-us.pickle")
                fallback = english[1].get(old) if english else None
                if fallback is None:
                    raise DataConversionError(f"Source localization message {old} required by {field} is absent")
                new = self._next_message
                self._next_message += 1
                self.localized_ids[old] = new
                for logical, (_language, messages, _record) in self.target_messages.items():
                    source = self.source_messages.get(logical)
                    value = source[1].get(old, fallback) if source else fallback
                    # Normalize legacy byte strings for the Python 3 target.
                    def convert(item):
                        if isinstance(item, bytes): return item.decode("utf-8", "replace")
                        if isinstance(item, tuple): return tuple(convert(child) for child in item)
                        if isinstance(item, list): return [convert(child) for child in item]
                        if isinstance(item, dict): return {convert(key): convert(child) for key, child in item.items()}
                        return item
                    messages[new] = convert(value)
            result[field] = self.localized_ids[old]
        return result

    def collect(self, type_ids: list[int]) -> None:
        self.type_id_map = normalize_type_id_map(getattr(self, "type_id_map", {}))
        self.source_keys = getattr(self, "source_keys", {})
        selected_type_ids = set(map(int, type_ids))
        unknown = sorted(set(self.type_id_map) - selected_type_ids)
        if unknown:
            raise DataConversionError(f"Stored ID mappings name unselected source type IDs: {unknown}")
        source_type_ids = set(self.table("types", source=True))
        target_type_ids = set(self.table("types", source=False))
        missing = sorted(set(self.type_id_map) - source_type_ids)
        if missing:
            raise DataConversionError(f"Stored ID mappings name missing donor type IDs: {missing}")
        donor_collisions = sorted(set(self.type_id_map.values()) & source_type_ids)
        if donor_collisions:
            raise DataConversionError(
                f"Stored type IDs already exist in the donor client: {donor_collisions}"
            )
        target_collisions = sorted(set(self.type_id_map.values()) & target_type_ids)
        if target_collisions:
            raise DataConversionError(
                f"Stored type IDs already exist in Frontier: {target_collisions}"
            )
        queue = deque(("types", int(key), True) for key in sorted(set(type_ids)))
        visited = set()
        explicit_attributes = set()
        indirect_attributes = set()
        default_conflicts = set()
        converted_recharge = False
        while queue:
            table, key, selected = queue.popleft()
            if (table, key) in visited or key <= 0:
                continue
            visited.add((table, key))
            if len(visited) > 500:
                raise DataConversionError("Type dependency closure exceeds 500 records; narrow the selection")
            target_rows = self.table(table, source=False)
            stored_key = self.type_id_map.get(key, key) if table in TYPE_KEYED_TABLES else key
            if stored_key in target_rows:
                if stored_key != key:
                    self.blockers.append(
                        f"{table}[{stored_key}] already exists in Frontier; cannot store donor {table}[{key}] there"
                    )
                    continue
                if selected:
                    self.blockers.append(f"types[{key}] already exists in Frontier; source IDs are never overwritten")
                else:
                    source_row = self.table(table, source=True).get(key)
                    target_row = target_rows[key]
                    if table == "dogmaeffects":
                        indirect_attributes.update(value for name, value in _record_references(table, target_row)
                                                   if name == "dogmaattributes")
                        queue.extend((name, value, False) for name, value in _record_references(table, target_row))
                    if source_row is not None and not _native_equal(source_row, target_row):
                        conflicts = _gameplay_conflicts(table, source_row, target_row)
                        if table == "dogmaattributes" and key == 55 and converted_recharge and "unitID" in conflicts:
                            conflicts.remove("unitID")
                        if table == "dogmaattributes" and "defaultValue" in conflicts:
                            default_conflicts.add(key)
                            conflicts.remove("defaultValue")
                        if conflicts:
                            self.blockers.append(f"Conflicting gameplay definition {table}[{key}]: {', '.join(conflicts)}")
                        else:
                            self.warnings.append(f"Retained existing Frontier {table}[{key}]; its source definition differs")
                continue
            source_rows = self.table(table, source=True)
            if key not in source_rows:
                self.blockers.append(f"Missing required source/target definition {table}[{key}]")
                continue
            if table not in self.target_profile.tables:
                self.blockers.append(f"Frontier has no {table} table required for ID {key}")
                continue
            row = copy.deepcopy(source_rows[key])
            if table == "typedogma":
                source_attributes = self.table("dogmaattributes", source=True)
                target_attributes = self.table("dogmaattributes", source=False)
                row, conversion = _convert_recharge(row, source_attributes, target_attributes)
                if conversion:
                    converted_recharge = True
                    self.server_type_overrides[stored_key] = {"capacitorRechargeModel": "frontier-linear"}
                    converted = {"typeID": stored_key, "attributeID": 55, **conversion}
                    if stored_key != key:
                        converted["sourceTypeID"] = key
                    self.conversions.append(converted)
                    self.warnings.append(f"types[{key}]: capacitor recharge converted from milliseconds to energy per second; "
                                         "nominal full recharge time is preserved, but the EVE nonlinear recharge curve becomes linear")
                elif (source_attributes.get(55, {}).get("unitID") == 207
                      and target_attributes.get(55, {}).get("unitID") == 207
                      and any(item.get("attributeID") == 55 and item.get("value", 0) > 0
                              for item in row.get("dogmaAttributes", []))):
                    self.server_type_overrides[stored_key] = {"capacitorRechargeModel": "frontier-linear"}
            if isinstance(row, dict):
                queue.extend((name, value, False) for name, value in _record_references(table, row))
                if table == "dogmaeffects":
                    indirect_attributes.update(value for name, value in _record_references(table, row)
                                               if name == "dogmaattributes")
                if table == "dogmaeffects" and row.get("guid"):
                    known_guids = {item.get("guid") for item in target_rows.values() if isinstance(item, dict)}
                    if row["guid"] not in known_guids:
                        self.blockers.append(f"dogmaeffects[{key}] requires unverified client implementation {row['guid']}")
                if table == "typedogma":
                    explicit_attributes.update(item["attributeID"] for item in row.get("dogmaAttributes", [])
                                               if "value" in item)
                    queue.extend(("dogmaattributes", item["attributeID"], False) for item in row.get("dogmaAttributes", []))
                    queue.extend(("dogmaeffects", item["effectID"], False) for item in row.get("dogmaEffects", []))
                    attributes = self.table("dogmaattributes", source=True)
                    for item in row.get("dogmaAttributes", []):
                        unit = attributes.get(item.get("attributeID"), {}).get("unitID")
                        value = item.get("value")
                        if unit in {115, 116} and isinstance(value, (int, float)) and value > 0 and int(value) == value:
                            queue.append(("groups" if unit == 115 else "types", int(value), False))
                if table == "requiredskillsfortypes":
                    queue.extend(("types", int(skill), False) for skill in row if str(skill).isdigit())
                if table == "graphicids":
                    for field, folder in (("sofHullName", "hulls"), ("sofRaceName", "races"), ("sofFactionName", "factions"), ("sofLayout", "layouts")):
                        if row.get(field): self.resources.add(f"{SOF_PREFIX}{folder}/{row[field]}.black")
                if table == "graphicmaterialsets":
                    for field, value in row.items():
                        folder = "factions" if field == "sofFactionName" else "patterns" if field == "sofPatternName" else "materials" if "material" in field.casefold() else None
                        if folder and isinstance(value, str) and value: self.resources.add(f"{SOF_PREFIX}{folder}/{value}.black")
                def resource_strings(value):
                    if isinstance(value, str) and value.casefold().startswith("res:/"):
                        logical = value.replace("\\", "/")
                        record = self.source_index.get(logical)
                        if record: self.resources.add(record.logical_path)
                        else:
                            alias = logical[:-4] + ".black" if logical.lower().endswith(".red") else logical
                            alias_record = self.source_index.get(alias)
                            if alias_record:
                                self.resources.add(alias_record.logical_path)
                                return
                            prefix = logical.rstrip("/").casefold() + "/"
                            children = [item.logical_path for item in self.source_index.records if item.logical_path.casefold().startswith(prefix)]
                            self.resources.update(children)
                            if not children and self.target_index.get(logical) is None and self.target_index.get(alias) is None:
                                self.blockers.append(f"Missing required resource or directory {logical}")
                    elif isinstance(value, dict):
                        for child in value.values(): resource_strings(child)
                    elif isinstance(value, list):
                        for child in value: resource_strings(child)
                resource_strings(row)
                row = _remap_type_references(row, self.type_id_map)
                if table == "requiredskillsfortypes":
                    row = _remap_type_references(row, self.type_id_map, "requiredSkillTypeIDs")
                elif table == "typedogma":
                    attributes = self.table("dogmaattributes", source=True)
                    for item in row.get("dogmaAttributes", []):
                        if attributes.get(item.get("attributeID"), {}).get("unitID") == 116:
                            item["value"] = _remap_id(item.get("value"), self.type_id_map)
            self.wanted.setdefault(table, {})[stored_key] = row
            self.source_keys.setdefault(table, {})[stored_key] = key
            if table == "types":
                for aligned in ("typedogma", "requiredskillsfortypes", "spacecomponentsbytype"):
                    if key in self.table(aligned, source=True): queue.append((aligned, key, False))
        for key in sorted(default_conflicts):
            if key not in explicit_attributes or key in indirect_attributes:
                self.blockers.append(f"Conflicting gameplay definition dogmaattributes[{key}]: defaultValue")
            else:
                self.warnings.append(f"Retained Frontier dogmaattributes[{key}] default; imported records supply an explicit value")
        if converted_recharge and 55 in indirect_attributes:
            self.blockers.append("Capacitor recharge duration is referenced by an effect; its modifier semantics cannot be converted to a linear rate")
        self._validate_type_memberships()

    def _validate_type_memberships(self) -> None:
        """Plan scoped memberships without replacing existing list definitions."""
        type_ids = set(self.wanted.get("types", {}))
        source_type_ids = set(getattr(self, "source_keys", {}).get("types", {}).values()) or type_ids
        type_id_map = getattr(self, "type_id_map", {})
        group_ids = set(self.wanted.get("groups", {}))
        if not type_ids and not group_ids:
            return
        target_lists = self.table("typelist", source=False)
        for list_id, source in self.table("typelist", source=True).items():
            if not isinstance(source, dict):
                continue
            needed_fields = {}
            for field in ("includedTypeIDs", "excludedTypeIDs", "includedGroupIDs", "excludedGroupIDs"):
                identities = source_type_ids if "Type" in field else group_ids
                needed = identities.intersection(source.get(field, []))
                if needed:
                    needed_fields[field] = ({type_id_map.get(value, value) for value in needed}
                                                   if "Type" in field else needed)
            if not needed_fields:
                continue
            name = source.get("name")
            if not isinstance(name, str) or not name.strip():
                self.blockers.append(f"typelist[{list_id}] has no named role to convert")
                continue
            target = target_lists.get(list_id)
            if target is None:
                try:
                    if any(row.get("name") == name for row in target_lists.values() if isinstance(row, dict)):
                        raise DataConversionError("the named role already exists under another target ID")
                    desired = self._new_type_membership(source, target_lists)
                except DataConversionError as exc:
                    self.blockers.append(f"typelist[{list_id}] {name!r}: {exc}")
                    continue
                self.membership_updates[list_id] = desired
                for field in ("includedTypeIDs", "excludedTypeIDs"):
                    if desired[field]:
                        self.conversions.append({"table": "typelist", "listID": list_id, "role": name,
                            "field": field, "addedIDs": desired[field], "mode": "scoped-new-role"})
                continue
            if not isinstance(target, dict) or target.get("name") != name:
                self.blockers.append(f"Conflicting typelist[{list_id}] role {name!r}; target name differs")
                continue
            desired = copy.deepcopy(target)
            changes = []
            for field, needed in needed_fields.items():
                if not isinstance(target.get(field), list):
                    self.blockers.append(f"typelist[{list_id}] target field {field} is unavailable")
                    break
                opposite = field.replace("included", "excluded") if field.startswith("included") else field.replace("excluded", "included")
                if needed.intersection(target.get(opposite, [])):
                    self.blockers.append(f"typelist[{list_id}] {field} conflicts with target {opposite}")
                    break
                missing = sorted(needed - set(target[field]))
                if missing:
                    desired[field].extend(missing)
                    changes.append({"table": "typelist", "listID": list_id, "role": name,
                                    "field": field, "addedIDs": missing})
            else:
                if changes:
                    self.membership_updates[list_id] = desired
                    self.conversions.extend(changes)

    def _new_type_membership(self, source: dict, targets: dict) -> dict:
        """Flatten a new role onto imported IDs, without including other items."""
        selectors = {f"{mode}{kind}IDs" for mode in ("included", "excluded")
                     for kind in ("Type", "Group", "Category")}
        metadata = {"name", "description", "displayNameID", "displayDescriptionID"}
        unsupported = [key for key, value in source.items() if key not in selectors | metadata and value]
        if unsupported:
            raise DataConversionError(f"unsupported source role selectors: {', '.join(sorted(unsupported))}")
        available = {key for row in targets.values() if isinstance(row, dict) for key in row}
        optional = {key for key in ("displayNameID", "displayDescriptionID") if key in source and key in available}
        for field in ("displayNameID", "displayDescriptionID"):
            if field in source and field not in available:
                self.warnings.append(f"typelist {source.get('name')!r}: source {field} presentation metadata is unavailable in Frontier and omitted")
        templates = [row for row in targets.values() if isinstance(row, dict)
                     and {key for key in ("displayNameID", "displayDescriptionID") if key in row} == optional
                     and selectors <= row.keys()]
        if not templates:
            raise DataConversionError("no target-native template for the new role's fields")
        desired = copy.deepcopy(min(templates, key=len))
        for field in desired:
            if isinstance(desired[field], list):
                desired[field] = []
            elif field == "requireAllFilteredTags":
                desired[field] = 0
            elif field in metadata:
                desired[field] = copy.deepcopy(source.get(field, ""))
            else:
                raise DataConversionError(f"unsupported target role field {field}")
        groups = self.table("groups", source=True)
        for key, row in self.wanted.get("types", {}).items():
            source_key = getattr(self, "source_keys", {}).get("types", {}).get(key, key)
            group = row.get("groupID")
            category = groups.get(group, {}).get("categoryID")
            for mode in ("included", "excluded"):
                if (source_key in source.get(f"{mode}TypeIDs", [])
                        or group in source.get(f"{mode}GroupIDs", [])
                        or category in source.get(f"{mode}CategoryIDs", [])):
                    desired[f"{mode}TypeIDs"].append(key)
        for field in ("includedTypeIDs", "excludedTypeIDs"):
            desired[field].sort()
        if not desired["includedTypeIDs"] and not desired["excludedTypeIDs"]:
            raise DataConversionError("new group-only role has no imported types to project")
        return desired

    def _check_membership_payload(self, path: Path, desired: dict, target_rows: dict) -> None:
        native = NativeLoaderHost(self.target_profile)
        preserved = [key for key in target_rows if key not in desired]
        probes = [{"keysDigest": preserved}, *({"key": key} for key in desired)]
        baseline = native.verify_table("typelist", probes=[probes[0]], persist=False, semantic=False)
        candidate = native.verify_table("typelist", resource_path=path, probes=probes, persist=False, semantic=False)
        inserted = sorted(set(desired) - set(target_rows))
        if (not baseline.success or not candidate.success or len(baseline.probes) != 1
                or len(candidate.probes) != len(probes)):
            raise DataConversionError(f"typelist: native membership validation failed: {candidate.error or baseline.error}")
        if (candidate.row_count != len(target_rows) + len(inserted)
                or candidate.probes[0] != baseline.probes[0]):
            raise DataConversionError("typelist: conversion changed unrelated Frontier records or row count")
        for key, probe in zip(desired, candidate.probes[1:]):
            if not probe.get("present") or not _native_equal(probe.get("value"), desired[key]):
                raise DataConversionError(f"typelist[{key}]: native membership result differs from planned role")
        self.proofs.append({"table": "typelist", "success": True, "preservedRecords": len(preserved),
            "updatedKeys": sorted(set(desired) & set(target_rows)), "insertedKeys": inserted,
            "sha256": sha256_file(path), "preservedDigest": candidate.probes[0].get("keysDigestSha256")})

    def _compile_memberships(self) -> None:
        if not self.membership_updates:
            return
        from .memberships import compile_memberships
        target_rows = self.table("typelist", source=False)
        desired = {key: self.localize(row) if key not in target_rows else copy.deepcopy(row)
                   for key, row in self.membership_updates.items()}
        output = self.destination / "typelist.fsdbinary"
        if output.is_file():
            try:
                self._check_membership_payload(output, desired, target_rows)
            except DataConversionError:
                pass
            else:
                self.converted_records["typelist"] = desired
                self.replacements.append({"logicalPath": self.target_profile.table("typelist").logical_path,
                                          "stagedPath": str(output)})
                return
        output = compile_memberships(self.target_profile, self.target_exports, target_rows, desired, self.destination)
        self._check_membership_payload(output, desired, target_rows)
        self.converted_records["typelist"] = desired
        self.replacements.append({"logicalPath": self.target_profile.table("typelist").logical_path,
                                  "stagedPath": str(output)})

    def _check_payload(self, table: str, path: Path, desired: dict, target_rows: dict) -> None:
        native = NativeLoaderHost(self.target_profile)
        preserved = list(target_rows)
        probes = [{"keysDigest": preserved}, *({"key": key} for key in desired)]
        baseline = native.verify_table(table, probes=[probes[0]], persist=False, semantic=False)
        candidate = native.verify_table(table, resource_path=path, probes=probes, persist=False, semantic=False)
        if not baseline.success or not candidate.success:
            raise DataConversionError(f"{table}: native validation failed: {candidate.error or baseline.error}")
        if candidate.row_count != len(target_rows) + len(desired) or candidate.probes[0] != baseline.probes[0]:
            raise DataConversionError(f"{table}: imported payload changed existing Frontier records or row count")
        for key, probe in zip(desired, candidate.probes[1:]):
            if not probe.get("present") or not _native_equal(probe.get("value"), desired[key]):
                raise DataConversionError(f"{table}[{key}]: native semantic result differs from converted record")
        self.proofs.append({"table": table, "success": True, "preservedRecords": len(preserved),
                            "insertedKeys": list(desired), "sha256": sha256_file(path),
                            "preservedDigest": candidate.probes[0].get("keysDigestSha256")})

    def _remove_optional_fields(self, general, table, payload, key, before, desired, target_rows):
        """Discover a target record's presence bits through its own native loader.

        Candidate bits must correlate with field presence across every existing
        target record. Each mutation must then remove only requested optional
        fields while preserving every remaining decoded value exactly.
        """
        extras = set(before) - set(desired)
        if not extras: return payload
        original = self.target_profile.table(table).resource_path.read_bytes()
        layout = general.layout(table, original, target_rows)
        candidates = _optional_presence_bits(original, int(layout.stride), target_rows, extras)
        private, context = general._private_record(payload, layout, key, _nested_integer_values([before, desired]))
        native = NativeLoaderHost(self.target_profile)
        probe_file = self.destination / f".{table}-optional-probe.fsdbinary"
        current = copy.deepcopy(before)
        while extras:
            accepted = False
            for offset, bit in candidates:
                body = bytearray(private)
                body[32 + context.record_offset + offset] ^= 1 << bit
                candidate = finalize_cfsd_payload(body)
                probe_file.write_bytes(candidate)
                report = native.verify_table(table, resource_path=probe_file,
                    probes=[{"key": key}], persist=False, semantic=False, timeout=30)
                value = report.probes[0].get("value") if report.success and report.probes else None
                if not isinstance(value, dict): continue
                removed = set(current) - set(value)
                if (removed and removed <= extras and set(value) <= set(current)
                        and _native_equal(value, {field: item for field, item in current.items() if field not in removed})):
                    private, current = candidate, value
                    extras -= removed
                    accepted = True
                    break
            if not accepted:
                raise DataConversionError(f"{table}[{key}]: cannot remove optional fields {sorted(extras)} with native parity")
        probe_file.unlink(missing_ok=True)
        return private

    def _patch_mapping_key(self, general, table, payload, layout, key, path,
                           old_key, new_key, before, protected_values):
        """Rewrite one uint32 mapping key and accept only exact native parity."""
        expected = copy.deepcopy(before)
        mapping = _at_path(expected, path)
        mapping[new_key] = mapping.pop(old_key)
        private, context = general._private_record(payload, layout, key, protected_values)
        body = private[32:]
        old_numeric = int(old_key)
        for location in range(context.record_offset, context.nested_end - 3, 4):
            if struct.unpack_from("<I", body, location)[0] != old_numeric:
                continue
            candidate_body = bytearray(body)
            struct.pack_into("<I", candidate_body, location, int(new_key))
            candidate = finalize_cfsd_payload(private[:32] + candidate_body)
            success, actual, _error = general._probe(table, candidate, key, ())
            if success and _native_equal(actual, expected):
                return candidate, expected
        raise DataConversionError(
            f"{table}[{key}]{list(path)!r}: cannot rewrite linked type ID key "
            f"{old_key} to {new_key} with native parity"
        )

    def compile(self) -> None:
        compiler = FsdCompiler(self.target_profile)
        documents = DocumentLoader(self.target_profile, self.target_exports)
        general = GeneralCfsdDocumentEncoder(self.target_profile, documents)
        for table, additions in sorted(self.wanted.items()):
            target_rows = self.table(table, source=False)
            source_rows = self.table(table, source=True)
            source_table = self.source_profile.table(table)
            target_table = self.target_profile.table(table)
            if not source_table.schema_fingerprint or not target_table.schema_fingerprint:
                raise DataConversionError(f"{table}: a source or target schema fingerprint is missing")
            desired = {}
            templates = {}
            for key, row in additions.items():
                if source_table.schema_fingerprint == target_table.schema_fingerprint:
                    desired[key] = self.localize(row) if isinstance(row, dict) else copy.deepcopy(row)
                else:
                    projected, template, omitted = _project_record(table, row, target_rows)
                    desired[key] = self.localize(projected)
                    templates[key] = template
                    if omitted: self.warnings.append(f"{table}[{key}]: EVE-only metadata omitted: {', '.join(omitted)}")
            output_path = self.destination / f"{table}.fsdbinary"
            if output_path.is_file():
                try:
                    self._check_payload(table, output_path, desired, target_rows)
                except DataConversionError:
                    pass
                else:
                    self.converted_records[table] = desired
                    self.replacements.append({"logicalPath": target_table.logical_path, "stagedPath": str(output_path)})
                    continue
            if source_table.schema_fingerprint == target_table.schema_fingerprint:
                origins = getattr(self, "source_keys", {}).get(table, {})
                source_to_stored = {origins.get(key, key): key for key in desired}
                payload = transplant_integer_records(target_table.resource_path.read_bytes(), source_table.resource_path.read_bytes(),
                    source_rows, source_to_stored, existing_keys=target_rows,
                    key_map={source: stored for source, stored in source_to_stored.items() if source != stored}).payload
                layout = general.layout(table, target_table.resource_path.read_bytes(), target_rows)
                for key, record in desired.items():
                    source_key = origins.get(key, key)
                    before = copy.deepcopy(source_rows[source_key])
                    protected = _nested_integer_values([*target_rows.values(), *desired.values()])
                    for old_id, new_id in getattr(self, "type_id_map", {}).items():
                        for path, old_mapping_key, new_mapping_key in _dict_key_paths(before, old_id, new_id):
                            desired_mapping = _at_path(record, path) if path or isinstance(record, dict) else None
                            if (not isinstance(desired_mapping, dict)
                                    or new_mapping_key not in desired_mapping
                                    or old_mapping_key in desired_mapping):
                                continue
                            payload, before = self._patch_mapping_key(
                                general, table, payload, layout, key, path,
                                old_mapping_key, new_mapping_key, before, protected,
                            )
                    for leaf_path, old, new in _differences(before, record):
                        payload = general._patch_leaf(table, payload, layout, key, leaf_path, old, new,
                            protected)
            else:
                issues = compiler.release_gate_issues([table])
                if issues: raise DataConversionError("; ".join(issues))
                document = documents.load(table)
                working_records = {}
                for key, row in desired.items():
                    document.clone_record(templates[key], key)
                    working_records[key] = {**copy.deepcopy(target_rows[templates[key]]), **copy.deepcopy(row)}
                    for leaf_path, _old, new in _differences(target_rows[templates[key]], working_records[key]):
                        document.update_value(key, leaf_path, new)
                payload = compiler.compile(document).payload
                for key, row in desired.items():
                    payload = self._remove_optional_fields(general, table, payload, key, working_records[key], row, target_rows)
            output_path.write_bytes(payload)
            self._check_payload(table, output_path, desired, target_rows)
            self.converted_records[table] = desired
            self.replacements.append({"logicalPath": target_table.logical_path, "stagedPath": str(output_path)})
        self._compile_memberships()
        self._stage_localization()

    def _stage_localization(self) -> None:
        for logical, (language, messages, record) in self.target_messages.items():
            original = self.target_index.read(record)
            protocol = original[1] if original[:1] == pickle.PROTO else 0
            payload = pickle.dumps((language, messages), protocol=protocol)
            recovered_language, recovered = _primitive_pickle(payload)
            _old_language, old_messages = _primitive_pickle(original)
            if recovered_language != language or any(recovered.get(key) != value for key, value in old_messages.items()):
                raise DataConversionError(f"Localization preservation failed for {logical}")
            path = self.destination / Path(logical).name
            path.write_bytes(payload)
            self.replacements.append({"logicalPath": logical, "stagedPath": str(path)})

def plan_types(source: Path, target: Path, type_ids: list[int], destination: Path,
               type_id_map: dict[int, int] | None = None) -> dict:
    """Produce conversion artifacts and native proofs without changing a client."""
    result = {"format": "eve-online-frontier-data-plan", "version": 1,
              "selectedTypeIDs": [], "replacements": [], "resources": [],
              "storedTypeIDs": [], "typeIdMap": {}, "blockers": [], "warnings": [],
              "proofs": [], "importedRecords": {}}
    planner = None
    try:
        if not type_ids or any(isinstance(key, bool) or not isinstance(key, int) or key <= 0 for key in type_ids):
            raise DataConversionError("Select positive source type IDs")
        normalized_map = normalize_type_id_map(type_id_map)
        result["selectedTypeIDs"] = sorted(set(type_ids))
        result["storedTypeIDs"] = sorted(normalized_map.get(key, key) for key in set(type_ids))
        result["typeIdMap"] = {str(key): value for key, value in sorted(normalized_map.items())}
        planner = _Planner(Path(source), Path(target), Path(destination))
        planner.type_id_map = normalized_map
        result.update(sourceBuild=planner.source_profile.build, targetBuild=planner.target_profile.build)
        planner.collect(type_ids)
        if not planner.blockers: planner.compile()
    except Exception as exc:
        (planner.blockers if planner else result["blockers"]).append(str(exc))
    if planner:
        result.update(replacements=planner.replacements if not planner.blockers else [],
                      resources=sorted(planner.resources), blockers=planner.blockers,
                      warnings=planner.warnings, proofs=planner.proofs,
                      convertedRecords=planner.converted_records if not planner.blockers else {},
                      serverTypeOverrides=planner.server_type_overrides if not planner.blockers else {},
                      serverReferenceGroups=_server_reference_groups(planner.converted_records,
                          planner.target_tables, planner.target_messages) if not planner.blockers else {},
                      conversions=planner.conversions,
                      membershipChanges=planner.membership_updates if not planner.blockers else {},
                      localizedMessages={str(new): planner.target_messages.get(
                          "res:/localizationfsd/localization_fsd_en-us.pickle", (None, {}, None))[1].get(new)
                          for new in planner.localized_ids.values()} if not planner.blockers else {},
                      importedRecords={table: sorted(rows) for table, rows in planner.wanted.items()})
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "data-plan.json").write_text(json.dumps(result, indent=2) + "\n", "utf-8")
    return result
