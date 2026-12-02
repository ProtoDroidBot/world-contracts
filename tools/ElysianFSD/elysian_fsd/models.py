from __future__ import annotations

import copy
import dataclasses
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any, Iterable

from .hashing import stable_value_hash


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class CompatibilityState(StrEnum):
    SUPPORTED = "supported"
    READ_ONLY_BUILD = "read-only-build"
    INCOMPLETE = "incomplete"


class VerificationState(StrEnum):
    UNCHECKED = "unchecked"
    LOAD_FAILED = "load-failed"
    NATIVE_READABLE = "native-readable"
    SCHEMA_INFERRED = "schema-inferred"
    NOOP_VERIFIED = "noop-verified"
    MUTATION_VERIFIED = "mutation-verified"


class FsdKind(StrEnum):
    UNKNOWN = "unknown"
    NULL = "null"
    BOOL = "bool"
    INTEGER = "integer"
    FLOAT = "float"
    STRING = "string"
    BYTES = "bytes"
    OBJECT = "object"
    SEQUENCE = "sequence"
    MAPPING = "mapping"
    UNION = "union"


class PrimitiveWidth(StrEnum):
    VARIABLE = "variable"
    BIT8 = "8"
    BIT16 = "16"
    BIT32 = "32"
    BIT64 = "64"


@dataclass(slots=True)
class FsdField:
    name: str
    schema: "FsdSchema"
    optional: bool = False
    default: Any = None
    source_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "schema": self.schema.to_dict(),
            "optional": self.optional,
            "default": self.default,
            "sourceCount": self.source_count,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "FsdField":
        return cls(
            name=str(value["name"]),
            schema=FsdSchema.from_dict(value["schema"]),
            optional=bool(value.get("optional", False)),
            default=value.get("default"),
            source_count=int(value.get("sourceCount", 0)),
        )


@dataclass(slots=True)
class FsdSchema:
    name: str
    kind: FsdKind = FsdKind.UNKNOWN
    nullable: bool = False
    fields: dict[str, FsdField] = field(default_factory=dict)
    item_schema: "FsdSchema | None" = None
    key_schema: "FsdSchema | None" = None
    value_schema: "FsdSchema | None" = None
    variants: list["FsdSchema"] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def primitive_width(self) -> PrimitiveWidth:
        return PrimitiveWidth(str(self.metadata.get("primitiveWidth", "variable")))

    @property
    def schema_fingerprint(self) -> str | None:
        value = self.metadata.get("schemaFingerprint")
        return str(value) if value else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind.value,
            "nullable": self.nullable,
            "fields": {name: item.to_dict() for name, item in sorted(self.fields.items())},
            "itemSchema": self.item_schema.to_dict() if self.item_schema else None,
            "keySchema": self.key_schema.to_dict() if self.key_schema else None,
            "valueSchema": self.value_schema.to_dict() if self.value_schema else None,
            "variants": [item.to_dict() for item in self.variants],
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "FsdSchema":
        schema = cls(
            name=str(value.get("name", "value")),
            kind=FsdKind(value.get("kind", "unknown")),
            nullable=bool(value.get("nullable", False)),
            metadata=dict(value.get("metadata", {})),
        )
        schema.fields = {
            name: FsdField.from_dict(item)
            for name, item in dict(value.get("fields", {})).items()
        }
        if value.get("itemSchema"):
            schema.item_schema = cls.from_dict(value["itemSchema"])
        if value.get("keySchema"):
            schema.key_schema = cls.from_dict(value["keySchema"])
        if value.get("valueSchema"):
            schema.value_schema = cls.from_dict(value["valueSchema"])
        schema.variants = [cls.from_dict(item) for item in value.get("variants", [])]
        return schema


@dataclass(slots=True)
class FsdTableProfile:
    name: str
    logical_path: str
    hashed_path: str
    resource_md5: str
    uncompressed_size: int
    compressed_size: int
    loader_module: str | None
    loader_path: Path | None
    resource_path: Path
    schema_fingerprint: str
    data_hash: str
    verification_state: VerificationState = VerificationState.UNCHECKED
    row_count: int | None = None
    root_type: str | None = None
    diagnostic: str = ""

    @property
    def writable(self) -> bool:
        return self.verification_state == VerificationState.MUTATION_VERIFIED

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "logicalPath": self.logical_path,
            "hashedPath": self.hashed_path,
            "resourceMd5": self.resource_md5,
            "uncompressedSize": self.uncompressed_size,
            "compressedSize": self.compressed_size,
            "loaderModule": self.loader_module,
            "loaderPath": str(self.loader_path) if self.loader_path else None,
            "resourcePath": str(self.resource_path),
            "schemaFingerprint": self.schema_fingerprint,
            "dataHash": self.data_hash,
            "verificationState": self.verification_state.value,
            "rowCount": self.row_count,
            "rootType": self.root_type,
            "diagnostic": self.diagnostic,
        }


@dataclass(slots=True)
class BuildProfile:
    profile_id: str
    build: int
    version: str
    codename: str
    client_root: Path
    tq_root: Path
    bin_root: Path
    resfiles_root: Path
    resource_index_path: Path
    tables: dict[str, FsdTableProfile]
    compatibility: CompatibilityState
    diagnostics: list[str] = field(default_factory=list)
    discovered_at: str = field(default_factory=utc_now)
    app_name: str = ""
    branch: str = ""

    @property
    def is_frontier(self) -> bool:
        return self.app_name.casefold() == "frontier" or self.branch.casefold().startswith("//frontier/")

    @property
    def writable_count(self) -> int:
        return sum(1 for table in self.tables.values() if table.writable)

    @property
    def native_readable_count(self) -> int:
        readable = {
            VerificationState.NATIVE_READABLE,
            VerificationState.SCHEMA_INFERRED,
            VerificationState.NOOP_VERIFIED,
            VerificationState.MUTATION_VERIFIED,
        }
        return sum(1 for table in self.tables.values() if table.verification_state in readable)

    @property
    def release_gate_passed(self) -> bool:
        return (
            self.compatibility == CompatibilityState.SUPPORTED
            and bool(self.tables)
            and self.writable_count == len(self.tables)
        )

    def table(self, name: str) -> FsdTableProfile:
        normalized = name.casefold()
        for key, value in self.tables.items():
            if key.casefold() == normalized or value.logical_path.casefold() == normalized:
                return value
        raise KeyError(name)

    def to_dict(self) -> dict[str, Any]:
        return {
            "profileId": self.profile_id,
            "build": self.build,
            "version": self.version,
            "codename": self.codename,
            "appName": self.app_name,
            "branch": self.branch,
            "clientRoot": str(self.client_root),
            "tqRoot": str(self.tq_root),
            "binRoot": str(self.bin_root),
            "resfilesRoot": str(self.resfiles_root),
            "resourceIndexPath": str(self.resource_index_path),
            "compatibility": self.compatibility.value,
            "diagnostics": self.diagnostics,
            "discoveredAt": self.discovered_at,
            "tables": {name: table.to_dict() for name, table in sorted(self.tables.items())},
            "coverage": {
                "total": len(self.tables),
                "nativeReadable": self.native_readable_count,
                "writable": self.writable_count,
                "releaseGatePassed": self.release_gate_passed,
            },
        }


class ChangeOperation(StrEnum):
    INSERT = "insert"
    UPDATE = "update"
    DELETE = "delete"


@dataclass(slots=True)
class FsdChange:
    operation: ChangeOperation
    key: Any
    path: tuple[str | int, ...] = ()
    value: Any = None
    before_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation": self.operation.value,
            "key": self.key,
            "path": list(self.path),
            "value": self.value,
            "beforeHash": self.before_hash,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "FsdChange":
        return cls(
            operation=ChangeOperation(value["operation"]),
            key=value.get("key"),
            path=tuple(value.get("path", [])),
            value=value.get("value"),
            before_hash=value.get("beforeHash"),
        )


@dataclass(slots=True)
class FsdChangeSet:
    table_name: str
    base_sha256: str
    changes: list[FsdChange] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tableName": self.table_name,
            "baseSha256": self.base_sha256,
            "changes": [item.to_dict() for item in self.changes],
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "FsdChangeSet":
        return cls(
            table_name=str(value["tableName"]),
            base_sha256=str(value["baseSha256"]),
            changes=[FsdChange.from_dict(item) for item in value.get("changes", [])],
        )


@dataclass(slots=True)
class FsdDocument:
    table_name: str
    logical_path: str
    source_sha256: str
    schema: FsdSchema
    records: dict[Any, Any] | list[Any] | Any
    change_set: FsdChangeSet

    @property
    def dirty(self) -> bool:
        return bool(self.change_set.changes)

    def clone_record(self, source_key: Any, target_key: Any) -> Any:
        if not isinstance(self.records, dict):
            raise TypeError("Clone requires a keyed table")
        if target_key in self.records:
            raise KeyError(f"Target key already exists: {target_key}")
        source = copy.deepcopy(self.records[source_key])
        self.records[target_key] = source
        self.change_set.changes.append(
            FsdChange(ChangeOperation.INSERT, target_key, value=copy.deepcopy(source))
        )
        return source

    def insert_record(self, key: Any, value: Any) -> None:
        if not isinstance(self.records, dict):
            raise TypeError("Insert requires a keyed table")
        if key in self.records:
            raise KeyError(key)
        self.records[key] = copy.deepcopy(value)
        self.change_set.changes.append(
            FsdChange(ChangeOperation.INSERT, key, value=copy.deepcopy(value))
        )

    def delete_record(self, key: Any) -> None:
        if not isinstance(self.records, dict):
            raise TypeError("Delete requires a keyed table")
        before = self.records.pop(key)
        self.change_set.changes.append(
            FsdChange(ChangeOperation.DELETE, key, before_hash=stable_value_hash(before))
        )

    def update_value(self, key: Any, path: Iterable[str | int], value: Any) -> None:
        if not isinstance(self.records, dict):
            raise TypeError("Update requires a keyed table")
        path_tuple = tuple(path)
        if not path_tuple:
            before = self.records[key]
            self.records[key] = copy.deepcopy(value)
            self.change_set.changes.append(
                FsdChange(
                    ChangeOperation.UPDATE,
                    key,
                    (),
                    copy.deepcopy(value),
                    stable_value_hash(before),
                )
            )
            return
        target = self.records[key]
        for component in path_tuple[:-1]:
            target = target[component]
        leaf = path_tuple[-1]
        before = target[leaf]
        target[leaf] = copy.deepcopy(value)
        self.change_set.changes.append(
            FsdChange(
                ChangeOperation.UPDATE,
                key,
                path_tuple,
                copy.deepcopy(value),
                stable_value_hash(before),
            )
        )

    def update_root_value(
        self, path: Iterable[str | int], value: Any
    ) -> None:
        path_tuple = tuple(path)
        if not path_tuple:
            before = self.records
            self.records = copy.deepcopy(value)
        else:
            target = self.records
            for component in path_tuple[:-1]:
                target = target[component]
            leaf = path_tuple[-1]
            before = target[leaf]
            target[leaf] = copy.deepcopy(value)
        self.change_set.changes.append(
            FsdChange(
                ChangeOperation.UPDATE,
                None,
                path_tuple,
                copy.deepcopy(value),
                stable_value_hash(before),
            )
        )


@dataclass(slots=True)
class CompiledResource:
    table_name: str
    logical_path: str
    payload: bytes
    sha256: str
    md5: str
    schema_fingerprint: str
    compiler_id: str
    change_set_hash: str = ""


@dataclass(slots=True)
class NativeVerificationReport:
    table_name: str
    loader_module: str | None
    resource_path: str
    success: bool
    state: VerificationState
    row_count: int | None = None
    root_type: str | None = None
    schema_fields: list[str] = field(default_factory=list)
    sample_keys: list[Any] = field(default_factory=list)
    error: str | None = None
    duration_ms: int = 0
    source_sha256: str | None = None
    compiled_sha256: str | None = None
    mutation_verified: bool = False
    semantic_sha256: str | None = None
    probes: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self) | {"state": self.state.value}
