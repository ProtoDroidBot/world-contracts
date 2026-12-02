from __future__ import annotations

from collections import Counter
import re
from typing import Any, Iterable

from .models import FsdField, FsdKind, FsdSchema


def kind_of(value: Any) -> FsdKind:
    if value is None:
        return FsdKind.NULL
    if isinstance(value, bool):
        return FsdKind.BOOL
    if isinstance(value, int):
        return FsdKind.INTEGER
    if isinstance(value, float):
        return FsdKind.FLOAT
    if isinstance(value, str):
        return FsdKind.STRING
    if isinstance(value, bytes):
        return FsdKind.BYTES
    if isinstance(value, dict):
        return FsdKind.OBJECT
    if isinstance(value, (list, tuple)):
        return FsdKind.SEQUENCE
    return FsdKind.UNKNOWN


def merge_schemas(left: FsdSchema, right: FsdSchema, name: str | None = None) -> FsdSchema:
    result_name = name or left.name or right.name
    if left.kind == FsdKind.UNKNOWN:
        clone = FsdSchema.from_dict(right.to_dict())
        clone.name = result_name
        return clone
    if right.kind == FsdKind.UNKNOWN:
        clone = FsdSchema.from_dict(left.to_dict())
        clone.name = result_name
        return clone
    if left.kind == FsdKind.NULL:
        clone = FsdSchema.from_dict(right.to_dict())
        clone.name = result_name
        clone.nullable = True
        return clone
    if right.kind == FsdKind.NULL:
        clone = FsdSchema.from_dict(left.to_dict())
        clone.name = result_name
        clone.nullable = True
        return clone
    if left.kind == FsdKind.UNION or right.kind == FsdKind.UNION or left.kind != right.kind:
        variants: list[FsdSchema] = []
        seen: dict[tuple, int] = {}

        def candidates(schema: FsdSchema) -> list[FsdSchema]:
            return schema.variants if schema.kind == FsdKind.UNION else [schema]

        for candidate in [*candidates(left), *candidates(right)]:
            signature = (
                candidate.kind.value,
                tuple(sorted(candidate.fields)) if candidate.kind == FsdKind.OBJECT else (),
            )
            if signature in seen:
                index = seen[signature]
                variants[index] = merge_schemas(
                    variants[index], candidate, variants[index].name
                )
            elif len(variants) < 8:
                seen[signature] = len(variants)
                variants.append(FsdSchema.from_dict(candidate.to_dict()))
        return FsdSchema(
            result_name,
            FsdKind.UNION,
            left.nullable or right.nullable,
            variants=variants,
            metadata={"variantLimit": 8},
        )

    merged = FsdSchema(
        result_name,
        left.kind,
        left.nullable or right.nullable,
        metadata=dict(left.metadata) | dict(right.metadata),
    )
    if left.kind == FsdKind.OBJECT:
        all_names = set(left.fields) | set(right.fields)
        for field_name in sorted(all_names):
            left_field = left.fields.get(field_name)
            right_field = right.fields.get(field_name)
            if left_field and right_field:
                merged.fields[field_name] = FsdField(
                    field_name,
                    merge_schemas(left_field.schema, right_field.schema, field_name),
                    left_field.optional or right_field.optional,
                    left_field.default if left_field.default == right_field.default else None,
                    left_field.source_count + right_field.source_count,
                )
            else:
                source = left_field or right_field
                assert source is not None
                merged.fields[field_name] = FsdField(
                    field_name,
                    FsdSchema.from_dict(source.schema.to_dict()),
                    True,
                    source.default,
                    source.source_count,
                )
    elif left.kind == FsdKind.SEQUENCE:
        if left.item_schema and right.item_schema:
            merged.item_schema = merge_schemas(left.item_schema, right.item_schema, f"{result_name}[]")
        else:
            source = left.item_schema or right.item_schema
            merged.item_schema = FsdSchema.from_dict(source.to_dict()) if source else FsdSchema("item")
    elif left.kind == FsdKind.MAPPING:
        if left.key_schema and right.key_schema:
            merged.key_schema = merge_schemas(left.key_schema, right.key_schema, f"{result_name}.key")
        else:
            source = left.key_schema or right.key_schema
            merged.key_schema = FsdSchema.from_dict(source.to_dict()) if source else FsdSchema("key")
        if left.value_schema and right.value_schema:
            merged.value_schema = merge_schemas(
                left.value_schema, right.value_schema, f"{result_name}.value"
            )
        else:
            source = left.value_schema or right.value_schema
            merged.value_schema = FsdSchema.from_dict(source.to_dict()) if source else FsdSchema("value")
    return merged


def _numeric_key(value: Any) -> bool:
    if isinstance(value, int) and not isinstance(value, bool):
        return True
    return isinstance(value, str) and value.lstrip("-").isdigit()


_UUID_KEY = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def _mapping_keys(value: dict[Any, Any]) -> bool:
    if len(value) > 64:
        return True
    return bool(value) and all(
        _numeric_key(key) or (isinstance(key, str) and _UUID_KEY.fullmatch(key))
        for key in value
    )


def infer_schema(value: Any, name: str = "value", depth: int = 0) -> FsdSchema:
    if depth >= 14:
        return FsdSchema(name, FsdKind.UNKNOWN, metadata={"depthLimit": 14})
    kind = kind_of(value)
    if kind == FsdKind.NULL:
        return FsdSchema(name, FsdKind.NULL, nullable=True)
    if kind == FsdKind.OBJECT:
        if _mapping_keys(value):
            schema = FsdSchema(name, FsdKind.MAPPING)
            schema.key_schema = FsdSchema(
                f"{name}.key",
                FsdKind.INTEGER if all(_numeric_key(key) for key in value) else FsdKind.STRING,
            )
            nested = FsdSchema(f"{name}.value")
            for item in list(value.values())[:256]:
                nested = merge_schemas(
                    nested,
                    infer_schema(item, f"{name}.value", depth + 1),
                    f"{name}.value",
                )
            schema.value_schema = nested
            schema.metadata.update(
                {"observedEntries": len(value), "sampledEntries": min(256, len(value))}
            )
            return schema
        schema = FsdSchema(name, FsdKind.OBJECT)
        for key, nested in list(value.items())[:256]:
            nested_schema = infer_schema(nested, str(key), depth + 1)
            schema.fields[str(key)] = FsdField(
                str(key),
                nested_schema,
                optional=False,
                default=None,
                source_count=1,
            )
        if len(value) > 256:
            schema.metadata["truncatedFields"] = len(value) - 256
        return schema
    if kind == FsdKind.SEQUENCE:
        schema = FsdSchema(name, FsdKind.SEQUENCE)
        item_schema = FsdSchema(f"{name}[]")
        for item in value[:256]:
            item_schema = merge_schemas(
                item_schema, infer_schema(item, f"{name}[]", depth + 1)
            )
        schema.item_schema = item_schema
        schema.metadata.update(
            {"observedLengths": [len(value)], "sampledItems": min(256, len(value))}
        )
        return schema
    schema = FsdSchema(name, kind)
    if kind == FsdKind.INTEGER:
        schema.metadata.update({"min": value, "max": value})
    elif kind == FsdKind.FLOAT:
        schema.metadata.update({"min": value, "max": value})
    return schema


def infer_table_schema(records: Iterable[Any], name: str, sample_limit: int = 2048) -> FsdSchema:
    schema = FsdSchema(name)
    count = 0
    key_counts: Counter[str] = Counter()
    for value in records:
        if count >= sample_limit:
            break
        candidate = infer_schema(value, name)
        schema = merge_schemas(schema, candidate, name)
        if isinstance(value, dict):
            key_counts.update(str(key) for key in value)
        count += 1
    schema.metadata.update(
        {
            "inferredFromRows": count,
            "fieldPresence": dict(sorted(key_counts.items())),
            "inferenceOnly": True,
        }
    )
    return schema


def validate_value(value: Any, schema: FsdSchema, path: str = "$") -> list[str]:
    issues: list[str] = []
    if value is None:
        if not schema.nullable and schema.kind != FsdKind.NULL:
            issues.append(f"{path}: null is not allowed")
        return issues
    observed = kind_of(value)
    if schema.kind == FsdKind.UNION:
        if not any(not validate_value(value, variant, path) for variant in schema.variants):
            issues.append(f"{path}: value matches no union variant")
        return issues
    if schema.kind not in {FsdKind.UNKNOWN, observed}:
        if not (
            schema.kind == FsdKind.FLOAT
            and observed == FsdKind.INTEGER
        ):
            issues.append(f"{path}: expected {schema.kind.value}, got {observed.value}")
            return issues
    if schema.kind == FsdKind.OBJECT and isinstance(value, dict):
        for name, field in schema.fields.items():
            if name not in value:
                if not field.optional:
                    issues.append(f"{path}.{name}: required field is missing")
                continue
            issues.extend(validate_value(value[name], field.schema, f"{path}.{name}"))
        for name in value:
            if str(name) not in schema.fields:
                issues.append(f"{path}.{name}: field is outside the inferred schema")
    elif schema.kind == FsdKind.MAPPING and isinstance(value, dict):
        if schema.value_schema:
            for key, item in value.items():
                issues.extend(validate_value(item, schema.value_schema, f"{path}[{key!r}]"))
    elif schema.kind == FsdKind.SEQUENCE and schema.item_schema and isinstance(value, list):
        for index, item in enumerate(value):
            issues.extend(validate_value(item, schema.item_schema, f"{path}[{index}]"))
    return issues
