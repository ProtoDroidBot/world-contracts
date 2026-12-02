from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Any

from .cfsd_shadow import (
    CfsdEncodingError,
    ShadowContext,
    append_vector,
    cfsd_content_hash,
    clone_integer_record,
    rewrite_integer_record,
)
from .models import BuildProfile


ITEM_COMPILER_ID = "elysian-item-cfsd-shadow-v5"


@dataclass(frozen=True, slots=True)
class ItemCloneRequest:
    source_type_id: int
    target_type_id: int
    name_message_id: int
    description_message_id: int
    icon_id: int | None
    market_group_id: int | None
    published: bool = True
    source_icon_id: int | None = None
    skills_source_type_id: int | None = None
    dogma_overrides: dict[int, float] = field(default_factory=dict)
    field_overrides: dict[str, Any] = field(default_factory=dict)
    custom_icon_file: str | None = None


@dataclass(slots=True)
class ItemCompileResult:
    resources: dict[str, bytes]
    changed_tables: list[str]
    skipped_tables: dict[str, str]


_TYPE_FIELDS: dict[str, tuple[int, str]] = {
    "basePrice": (8, "<d"),
    "capacity": (16, "<d"),
    "mass": (32, "<d"),
    "portionSize": (40, "<Q"),
    "radius": (48, "<d"),
    "volume": (56, "<d"),
    "descriptionID": (68, "<I"),
    "groupID": (84, "<I"),
    "iconID": (88, "<I"),
    "marketGroupID": (96, "<I"),
    "metaGroupID": (100, "<I"),
    "published": (124, "<I"),
    "typeID": (128, "<I"),
    "typeNameID": (132, "<I"),
}


def _patch_types(body: bytearray, context: ShadowContext, request: ItemCloneRequest) -> None:
    values: dict[str, Any] = {
        "typeID": request.target_type_id,
        "typeNameID": request.name_message_id,
        "descriptionID": request.description_message_id,
        "iconID": request.icon_id,
        "published": int(request.published),
        **request.field_overrides,
    }
    if request.market_group_id is not None:
        values["marketGroupID"] = request.market_group_id
    unsupported = sorted(set(values) - set(_TYPE_FIELDS))
    if unsupported:
        raise CfsdEncodingError(
            "types fields are not profiled by the verified item adapter: "
            + ", ".join(unsupported)
        )
    for name, value in values.items():
        offset, format_string = _TYPE_FIELDS[name]
        struct.pack_into(format_string, body, context.record_offset + offset, value)


def _patch_dogma(body: bytearray, context: ShadowContext, overrides: dict[int, float]) -> None:
    if not overrides:
        return
    attributes_pointer = struct.unpack_from("<Q", body, context.record_offset + 8)[0]
    if attributes_pointer < 8 or attributes_pointer > len(body):
        raise CfsdEncodingError("typeDogma attributes pointer is invalid")
    count = struct.unpack_from("<Q", body, attributes_pointer - 8)[0]
    found: set[int] = set()
    for index in range(count):
        offset = attributes_pointer + index * 16
        attribute_id = struct.unpack_from("<I", body, offset + 8)[0]
        if attribute_id in overrides:
            struct.pack_into("<d", body, offset, float(overrides[attribute_id]))
            found.add(attribute_id)
    missing = sorted(set(overrides) - found)
    if missing:
        raise CfsdEncodingError(
            "v1 can override inherited dogma attributes only; missing attribute IDs: "
            + ", ".join(map(str, missing))
        )


def _patch_icon_file(body: bytearray, context: ShadowContext, logical_path: str) -> None:
    old_pointer = struct.unpack_from("<Q", body, context.record_offset + 8)[0]
    encoded = logical_path.encode("utf-8")
    pointer = append_vector(
        body,
        encoded,
        len(encoded),
        pointer_modulo=old_pointer % 8,
    )
    struct.pack_into("<Q", body, context.record_offset + 8, pointer)


def _contains_root_key(payload: bytes, key: int, stride: int) -> bool:
    body = payload[32:]
    if len(body) < 24:
        return False
    root_offset, _total, bucket_count = struct.unpack_from("<QQQ", body, 0)
    pointer = struct.unpack_from(
        "<Q", body, root_offset + (key % bucket_count) * 8
    )[0]
    count = struct.unpack_from("<Q", body, pointer - 8)[0]
    return any(
        struct.unpack_from("<I", body, pointer + index * stride)[0] == key
        for index in range(count)
    )


def _append_dynamic_membership(
    payload: bytes,
    record_key: int,
    source_type_id: int,
    target_type_id: int,
) -> bytes:
    def mutate(body: bytearray, context: ShadowContext) -> None:
        candidates: dict[int, tuple[int, list[int]]] = {}
        end = context.nested_end
        # applicableTypes does not necessarily begin with the source type.
        # Discover vectors from their actual QWORD references, then inspect
        # every uint32 element for the source membership.
        for location in range(context.record_offset, end - 7, 4):
            pointer = struct.unpack_from("<Q", body, location)[0]
            if (
                pointer < max(8, context.nested_start)
                or pointer > context.nested_end
            ):
                continue
            count = struct.unpack_from("<Q", body, pointer - 8)[0]
            if (
                count <= 0
                or count >= 100_000
                or pointer + count * 4 > context.nested_end
            ):
                continue
            if not any(
                struct.unpack_from("<I", body, pointer + index * 4)[0]
                == source_type_id
                for index in range(count)
            ):
                continue
            existing = candidates.get(pointer)
            if existing:
                existing[1].append(location)
            else:
                candidates[pointer] = (count, [location])
        if len(candidates) != 1:
            raise CfsdEncodingError(
                f"dynamic item membership vector is ambiguous for record {record_key}: "
                f"{len(candidates)} candidates"
            )
        old_pointer, (count, pointer_locations) = next(
            iter(candidates.items())
        )
        values = bytes(body[old_pointer:old_pointer + count * 4])
        if struct.pack("<I", target_type_id) in [
            values[index:index + 4] for index in range(0, len(values), 4)
        ]:
            return
        new_pointer = append_vector(
            body,
            values + struct.pack("<I", target_type_id),
            count + 1,
            pointer_modulo=old_pointer % 8,
        )
        for location in pointer_locations:
            struct.pack_into("<Q", body, location, new_pointer)
        if len(pointer_locations) != 1:
            raise CfsdEncodingError(
                "dynamic membership pointer count is "
                f"{len(pointer_locations)}, expected 1"
            )

    return rewrite_integer_record(payload, record_key, 32, mutate)


def _append_type_list_membership(
    payload: bytes,
    record_key: int,
    source_type_id: int,
    target_type_id: int,
) -> bytes:
    def mutate(body: bytearray, context: ShadowContext) -> None:
        matched = 0
        # Build 3444265 typeList records are 88-byte objects. Their six type,
        # group, and category membership vectors occupy the QWORD fields at
        # +16 through +56. Appending to every vector containing the source
        # preserves whether the native record expressed inclusion or
        # exclusion without guessing from coincidental scalar values.
        for field_offset in range(16, 57, 8):
            location = context.record_offset + field_offset
            old_pointer = struct.unpack_from("<Q", body, location)[0]
            if (
                old_pointer < max(8, context.nested_start)
                or old_pointer > context.nested_end
            ):
                continue
            count = struct.unpack_from("<Q", body, old_pointer - 8)[0]
            if count >= 100_000 or old_pointer + count * 4 > context.nested_end:
                raise CfsdEncodingError(
                    f"typeList[{record_key}] membership vector is invalid"
                )
            values = [
                struct.unpack_from("<I", body, old_pointer + index * 4)[0]
                for index in range(count)
            ]
            if source_type_id not in values:
                continue
            matched += 1
            if target_type_id in values:
                continue
            values.append(target_type_id)
            new_pointer = append_vector(
                body,
                b"".join(struct.pack("<I", value) for value in values),
                len(values),
                pointer_modulo=old_pointer % 8,
            )
            struct.pack_into("<Q", body, location, new_pointer)
        if matched == 0:
            raise CfsdEncodingError(
                f"typeList[{record_key}] does not contain source type "
                f"{source_type_id} in a membership vector"
            )

    return rewrite_integer_record(payload, record_key, 88, mutate)


TYPE_LIST_FIELD_OFFSETS = {
    "includedGroupIDs": 48,
    "includedTypeIDs": 56,
}


def append_type_list_values(
    payload: bytes,
    record_key: int,
    field_name: str,
    additions: list[int],
    *,
    profile: BuildProfile | None = None,
) -> bytes:
    """Append IDs through the target's profiled typeList vector layout."""
    if profile is not None and profile.is_frontier:
        from .general_compiler import GeneralCfsdDocumentEncoder

        encoder = GeneralCfsdDocumentEncoder(profile)
        source_document = encoder.documents.load("typelist")
        layout = encoder.layout("typelist", profile.table("typelist").resource_path.read_bytes(),
                                source_document.records)
        success, before, error = encoder._probe("typelist", payload, int(record_key), (field_name,))
        if not success or not isinstance(before, list):
            raise CfsdEncodingError(f"Frontier typeList[{record_key}].{field_name} cannot be read: {error}")
        after = list(before)
        after.extend(value for value in map(int, additions) if value not in after)
        if after == before:
            return payload
        return encoder._patch_leaf("typelist", payload, layout, int(record_key),
                                   (field_name,), before, after, set())
    if field_name not in TYPE_LIST_FIELD_OFFSETS:
        raise CfsdEncodingError(
            f"typeList field is not profiled for append: {field_name}"
        )
    field_offset = TYPE_LIST_FIELD_OFFSETS[field_name]

    def mutate(body: bytearray, context: ShadowContext) -> None:
        location = context.record_offset + field_offset
        old_pointer = struct.unpack_from("<Q", body, location)[0]
        if (
            old_pointer < max(8, context.nested_start)
            or old_pointer > context.nested_end
        ):
            raise CfsdEncodingError(
                f"typeList[{record_key}].{field_name} pointer is invalid"
            )
        count = struct.unpack_from("<Q", body, old_pointer - 8)[0]
        if count >= 100_000 or old_pointer + count * 4 > context.nested_end:
            raise CfsdEncodingError(
                f"typeList[{record_key}].{field_name} vector is invalid"
            )
        values = [
            struct.unpack_from("<I", body, old_pointer + index * 4)[0]
            for index in range(count)
        ]
        for value in additions:
            value = int(value)
            if value not in values:
                values.append(value)
        new_pointer = append_vector(
            body,
            b"".join(struct.pack("<I", value) for value in values),
            len(values),
            pointer_modulo=old_pointer % 8,
        )
        struct.pack_into("<Q", body, location, new_pointer)

    return rewrite_integer_record(payload, int(record_key), 88, mutate)


TYPE_DOGMA_RECORD_STRIDE = 24
TYPE_DOGMA_ATTRIBUTE_SIZE = 16


def append_type_dogma_attributes(
    payload: bytes,
    type_id: int,
    additions: dict[int, float],
) -> bytes:
    """Add attributes to one profiled typeDogma record, keeping its order.

    A record is ``<I typeID><I pad><Q attributes><Q effects>``, and the
    attributes vector holds 16-byte ``<d value><I attributeID><I pad>`` entries
    sorted by attribute ID (read off build 3396210's own rows). The whole
    vector is rewritten with the additions folded in at their sorted place, so
    a reader that relies on the order finds it, and one that does not is
    unaffected.

    This grows a record; it never overrides one. `_patch_dogma` is the tool
    for changing a value the record already carries, and an addition naming an
    attribute the record already has is refused rather than written twice.
    """

    wanted = {int(key): float(value) for key, value in additions.items()}
    if not wanted:
        return payload

    def mutate(body: bytearray, context: ShadowContext) -> None:
        location = context.record_offset + 8
        old_pointer = struct.unpack_from("<Q", body, location)[0]
        if (
            old_pointer < max(8, context.nested_start)
            or old_pointer > context.nested_end
        ):
            raise CfsdEncodingError(
                f"typeDogma[{type_id}] attributes pointer is invalid"
            )
        count = struct.unpack_from("<Q", body, old_pointer - 8)[0]
        if (
            count >= 100_000
            or old_pointer + count * TYPE_DOGMA_ATTRIBUTE_SIZE > context.nested_end
        ):
            raise CfsdEncodingError(
                f"typeDogma[{type_id}] attributes vector is invalid"
            )
        entries = [
            struct.unpack_from(
                "<dII", body, old_pointer + index * TYPE_DOGMA_ATTRIBUTE_SIZE
            )
            for index in range(count)
        ]
        present = sorted(set(wanted) & {entry[1] for entry in entries})
        if present:
            raise CfsdEncodingError(
                f"typeDogma[{type_id}] already carries attribute IDs "
                + ", ".join(map(str, present))
            )
        entries.extend(
            (value, attribute_id, 0)
            for attribute_id, value in wanted.items()
        )
        entries.sort(key=lambda entry: entry[1])
        new_pointer = append_vector(
            body,
            b"".join(struct.pack("<dII", *entry) for entry in entries),
            len(entries),
            pointer_modulo=old_pointer % 8,
        )
        struct.pack_into("<Q", body, location, new_pointer)

    return rewrite_integer_record(
        payload, int(type_id), TYPE_DOGMA_RECORD_STRIDE, mutate
    )


def _append_manufacturable(payload: bytes, target_type_ids: list[int]) -> bytes:
    header = bytearray(payload[:32])
    body = bytearray(payload[32:])
    if len(body) != struct.unpack_from("<Q", header, 24)[0]:
        raise CfsdEncodingError("manufacturableItems body length is invalid")
    root_offset, total, buckets = struct.unpack_from("<QQQ", body, 0)
    if (root_offset, total, buckets) != (24, 1, 1):
        raise CfsdEncodingError("manufacturableItems root profile changed")
    record = struct.unpack_from("<Q", body, root_offset)[0]
    if struct.unpack_from("<Q", body, record - 8)[0] != 1:
        raise CfsdEncodingError("manufacturableItems root bucket changed")
    old_pointer = struct.unpack_from("<Q", body, record + 8)[0]
    count = struct.unpack_from("<Q", body, old_pointer - 8)[0]
    existing = [
        struct.unpack_from("<I", body, old_pointer + index * 4)[0]
        for index in range(count)
    ]
    for type_id in target_type_ids:
        if type_id not in existing:
            existing.append(type_id)
    vector = b"".join(struct.pack("<I", value) for value in existing)
    new_pointer = append_vector(
        body, vector, len(existing), pointer_modulo=old_pointer % 8
    )
    struct.pack_into("<Q", body, record + 8, new_pointer)
    header[16:24] = struct.pack("<Q", cfsd_content_hash(body))
    struct.pack_into("<Q", header, 24, len(body))
    return bytes(header + body)


def append_manufacturable_type_ids(
    payload: bytes, type_ids: list[int]
) -> bytes:
    return _append_manufacturable(payload, [int(value) for value in type_ids])


class ItemFsdEncoder:
    """Fingerprint-profiled encoders needed by a schema-compatible item clone."""

    REQUIRED_TABLES = (
        "types",
        "typedogma",
        "requiredskillsfortypes",
        "typematerials",
    )

    def __init__(self, profile: BuildProfile) -> None:
        from .discovery import build_has_encoder_profile

        if not build_has_encoder_profile(profile):
            raise CfsdEncodingError(
                f"item encoder has no complete fingerprint profile for build {profile.build}"
            )
        reference = {
            name: profile.table(name).schema_fingerprint
            for name in self.REQUIRED_TABLES
        }
        # The native offsets below are shared only by profiles carrying these
        # exact item-table schemas. A profile with different fingerprints may
        # use the general editor, but cannot silently reuse the item cloner.
        expected = {
            "types": "4f25d0f64115864bd8c4f58da09c1758",
            "typedogma": "817d560b9962768e1a4b18598e9a1761",
            "requiredskillsfortypes": "3c9734f16d5daed7dcac978954601dc7",
            "typematerials": "988a9edbbd5a0f3dfdc5b37b067d183f",
        }
        if reference != expected:
            changed = ", ".join(
                name for name in self.REQUIRED_TABLES
                if reference.get(name) != expected.get(name)
            )
            raise CfsdEncodingError(
                "item encoder native layouts changed in: " + changed
            )
        self.profile = profile

    def _source(self, name: str) -> bytes:
        return self.profile.table(name).resource_path.read_bytes()

    def compile(
        self,
        requests: list[ItemCloneRequest],
        *,
        dynamic_memberships: (
            dict[int, list[int | tuple[int, int]]] | None
        ) = None,
        type_list_memberships: (
            dict[int, list[int | tuple[int, int]]] | None
        ) = None,
        manufacturable_sources: set[int] | None = None,
    ) -> ItemCompileResult:
        if not requests:
            return ItemCompileResult({}, [], {})
        resources: dict[str, bytes] = {}
        skipped: dict[str, str] = {}

        types = self._source("types")
        dogma = self._source("typedogma")
        skills = self._source("requiredskillsfortypes")
        materials = self._source("typematerials")
        icons = self._source("iconids")

        for request in requests:
            types = clone_integer_record(
                types,
                request.source_type_id,
                request.target_type_id,
                152,
                lambda body, context, item=request: _patch_types(body, context, item),
            )
            dogma = clone_integer_record(
                dogma,
                request.source_type_id,
                request.target_type_id,
                24,
                lambda body, context, item=request: _patch_dogma(
                    body, context, item.dogma_overrides
                ),
            )
            skills_source_type_id = (
                request.source_type_id
                if request.skills_source_type_id is None
                else request.skills_source_type_id
            )
            if _contains_root_key(skills, skills_source_type_id, 24):
                skills = clone_integer_record(
                    skills,
                    skills_source_type_id,
                    request.target_type_id,
                    24,
                )
            else:
                skipped["requiredskillsfortypes"] = (
                    f"source {skills_source_type_id} has no identity record"
                )
            if _contains_root_key(materials, request.source_type_id, 32):
                materials = clone_integer_record(
                    materials, request.source_type_id, request.target_type_id, 32
                )
            else:
                skipped["typematerials"] = (
                    f"source {request.source_type_id} has no identity record"
                )
        resources["types"] = types
        resources["typedogma"] = dogma
        if skills != self._source("requiredskillsfortypes"):
            resources["requiredskillsfortypes"] = skills
        if materials != self._source("typematerials"):
            resources["typematerials"] = materials

        # Custom icons need a distinct target icon ID. They are compiled in a
        # second pass because source and target icon IDs differ from type IDs.
        icons = self._source("iconids")
        for request in requests:
            if not request.custom_icon_file:
                continue
            source_icon_id = int(request.source_icon_id or 0)
            if not source_icon_id:
                raise CfsdEncodingError("custom icon request is missing source_icon_id")
            icons = clone_integer_record(
                icons,
                source_icon_id,
                request.icon_id,
                32,
                lambda body, context, path=request.custom_icon_file: _patch_icon_file(
                    body, context, path
                ),
            )
        if icons != self._source("iconids"):
            resources["iconids"] = icons

        memberships = dynamic_memberships or {}
        if memberships:
            dynamic = self._source("dynamicitemattributes")
            for record_key, membership_values in sorted(memberships.items()):
                pairs: list[tuple[int, int]] = []
                for membership in membership_values:
                    if isinstance(membership, tuple):
                        pairs.append(
                            (int(membership[0]), int(membership[1]))
                        )
                        continue
                    target_id = int(membership)
                    source_id = next(
                        request.source_type_id
                        for request in requests
                        if request.target_type_id == target_id
                    )
                    pairs.append((source_id, target_id))
                for source_id, target_id in pairs:
                    dynamic = _append_dynamic_membership(
                        dynamic, record_key, source_id, target_id
                    )
            resources["dynamicitemattributes"] = dynamic

        type_lists = type_list_memberships or {}
        if type_lists:
            type_list = self._source("typelist")
            for record_key, membership_values in sorted(type_lists.items()):
                for membership in membership_values:
                    if isinstance(membership, tuple):
                        source_id, target_id = map(int, membership)
                    else:
                        target_id = int(membership)
                        source_id = next(
                            request.source_type_id
                            for request in requests
                            if request.target_type_id == target_id
                        )
                    type_list = _append_type_list_membership(
                        type_list,
                        int(record_key),
                        source_id,
                        target_id,
                    )
            resources["typelist"] = type_list

        manufacturable_sources = manufacturable_sources or set()
        manufacturable_targets = [
            request.target_type_id
            for request in requests
            if request.source_type_id in manufacturable_sources
        ]
        if manufacturable_targets:
            resources["manufacturableitems"] = _append_manufacturable(
                self._source("manufacturableitems"), manufacturable_targets
            )

        return ItemCompileResult(resources, sorted(resources), skipped)
