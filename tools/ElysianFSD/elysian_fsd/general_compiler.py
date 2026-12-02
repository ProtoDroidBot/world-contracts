from __future__ import annotations

import copy
import hashlib
import json
import math
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from .cfsd_shadow import (
    ShadowContext,
    append_vector,
    cfsd_string_key_hash,
    clone_integer_record,
    clone_integer_record_shallow,
    clone_string_record,
    clone_string_record_shallow,
    delete_root_record,
    finalize_cfsd_payload,
    rewrite_integer_record,
    rewrite_integer_records_bulk,
    rewrite_string_record,
)
from .documents import DocumentLoader
from .models import BuildProfile, ChangeOperation, FsdDocument
from .native_loader import NativeLoaderHost
from .root_profile import RootLayout, infer_root_layout


GENERAL_COMPILER_ID = "elysian-general-cfsd-v4"
OBJECT_COMPILER_ID = "elysian-object-cfsd-v1"


class GeneralCompilerError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class PrimitivePatch:
    location: int
    old_bytes: bytes
    new_bytes: bytes
    kind: str


def _get(value: Any, path: tuple[str | int, ...]) -> Any:
    for component in path:
        value = value[component]
    return value


def _set(value: Any, path: tuple[str | int, ...], replacement: Any) -> None:
    if not path:
        raise ValueError("root replacement is handled by the caller")
    target = value
    for component in path[:-1]:
        target = target[component]
    target[path[-1]] = copy.deepcopy(replacement)


def _nested_integer_mapping_keys(value: Any) -> set[int]:
    result: set[int] = set()

    def visit(item: Any) -> None:
        if isinstance(item, dict):
            for key, nested in item.items():
                if isinstance(key, int) and not isinstance(key, bool):
                    result.add(key)
                elif (
                    isinstance(key, str)
                    and key.lstrip("-").isdigit()
                ):
                    result.add(int(key))
                visit(nested)
        elif isinstance(item, list):
            for nested in item:
                visit(nested)

    visit(value)
    return result


def _leaf_differences(
    before: Any,
    after: Any,
    path: tuple[str | int, ...] = (),
) -> list[tuple[tuple[str | int, ...], Any, Any]]:
    if type(before) is not type(after):
        return [(path, before, after)]
    if isinstance(before, dict):
        if set(before) != set(after):
            return [(path, before, after)]
        result: list[tuple[tuple[str | int, ...], Any, Any]] = []
        for key in sorted(before, key=lambda value: str(value)):
            result.extend(_leaf_differences(before[key], after[key], (*path, key)))
        return result
    if isinstance(before, list):
        if len(before) != len(after):
            return [(path, before, after)]
        result = []
        for index, value in enumerate(before):
            result.extend(
                _leaf_differences(value, after[index], (*path, index))
            )
        return result
    return [] if before == after else [(path, before, after)]


def _pack_integer(value: int, width: int, signed: bool) -> bytes | None:
    try:
        return int(value).to_bytes(width, "little", signed=signed)
    except OverflowError:
        return None


def _occurrences(data: bytes | bytearray, needle: bytes, start: int, end: int):
    if not needle:
        return
    position = start
    while True:
        position = data.find(needle, position, end)
        if position < 0:
            return
        yield position
        position += 1


def _primitive_patches(
    body: bytes | bytearray,
    context: ShadowContext,
    old: Any,
    new: Any,
    *,
    nested: bool,
) -> list[PrimitivePatch]:
    ranges = [
        (
            context.record_offset,
            context.record_offset + context.fixed_stride,
        )
    ]
    if nested:
        ranges.append((context.nested_start, context.nested_end))
    result: list[PrimitivePatch] = []
    seen: set[tuple[int, bytes, bytes]] = set()

    def add(old_bytes: bytes, new_bytes: bytes, kind: str) -> None:
        if len(old_bytes) != len(new_bytes):
            return
        for start, end in ranges:
            for location in _occurrences(body, old_bytes, start, end):
                token = (location, old_bytes, new_bytes)
                if token not in seen:
                    seen.add(token)
                    result.append(
                        PrimitivePatch(location, old_bytes, new_bytes, kind)
                    )

    if isinstance(old, bool) and isinstance(new, bool):
        for true_value in (1, 255):
            add(
                bytes([true_value if old else 0]),
                bytes([true_value if new else 0]),
                "bool",
            )
    elif (
        isinstance(old, int)
        and not isinstance(old, bool)
        and isinstance(new, int)
        and not isinstance(new, bool)
    ):
        for width in (4, 8, 2, 1):
            for signed in (False, True):
                old_bytes = _pack_integer(old, width, signed)
                new_bytes = _pack_integer(new, width, signed)
                if old_bytes is not None and new_bytes is not None:
                    add(old_bytes, new_bytes, f"{'i' if signed else 'u'}{width * 8}")
    elif (
        isinstance(old, (int, float))
        and not isinstance(old, bool)
        and isinstance(new, (int, float))
        and not isinstance(new, bool)
    ):
        for format_string in ("<d", "<f"):
            add(
                struct.pack(format_string, float(old)),
                struct.pack(format_string, float(new)),
                "float64" if format_string == "<d" else "float32",
            )
    return result


def _scalar_equal(actual: Any, expected: Any) -> bool:
    if isinstance(expected, float):
        try:
            return math.isclose(
                float(actual),
                expected,
                rel_tol=1e-6,
                abs_tol=1e-6,
            )
        except (TypeError, ValueError):
            return False
    return actual == expected


def _pack_typedogma_effects(value: Any) -> bytes | None:
    """Pack the fingerprinted typeDogma effect-entry vector.

    The generated loader exposes each element as ``effectID`` and
    ``isDefault`` uint32 fields. Returning ``None`` keeps this recipe away from
    lookalike lists and leaves the native oracle as the final acceptance gate.
    """
    if not isinstance(value, list):
        return None
    packed = bytearray()
    for item in value:
        if not isinstance(item, dict) or set(item) != {"effectID", "isDefault"}:
            return None
        effect_id = item["effectID"]
        is_default = item["isDefault"]
        if (
            not isinstance(effect_id, int)
            or isinstance(effect_id, bool)
            or not isinstance(is_default, int)
            or isinstance(is_default, bool)
            or not 0 <= effect_id <= 0xFFFFFFFF
            or not 0 <= is_default <= 0xFFFFFFFF
        ):
            return None
        packed.extend(struct.pack("<II", effect_id, is_default))
    return bytes(packed)


def _pack_typedogma_attributes(value: Any) -> bytes | None:
    """Pack the fingerprinted typeDogma attribute-entry vector."""
    if not isinstance(value, list):
        return None
    packed = bytearray()
    for item in value:
        if not isinstance(item, dict) or set(item) != {"attributeID", "value"}:
            return None
        attribute_id = item["attributeID"]
        attribute_value = item["value"]
        if (
            not isinstance(attribute_id, int)
            or isinstance(attribute_id, bool)
            or not isinstance(attribute_value, (int, float))
            or isinstance(attribute_value, bool)
            or not 0 <= attribute_id <= 0xFFFFFFFF
        ):
            return None
        packed.extend(
            struct.pack("<dII", float(attribute_value), attribute_id, 0)
        )
    return bytes(packed)


def _typedogma_vector_candidate(
    private: bytes,
    context: ShadowContext,
    path: tuple[str | int, ...],
    old: Any,
    new: Any,
) -> bytes | None:
    body = bytearray(private[32:])
    if not _rewrite_typedogma_vector(body, context, path, old, new):
        return None
    return finalize_cfsd_payload(private[:32] + body)


def _rewrite_typedogma_vector(
    body: bytearray,
    context: ShadowContext,
    path: tuple[str | int, ...],
    old: Any,
    new: Any,
) -> bool:
    if path == ("dogmaAttributes",):
        encoded_old = _pack_typedogma_attributes(old)
        encoded_new = _pack_typedogma_attributes(new)
        location = context.record_offset + 8
    elif path == ("dogmaEffects",):
        encoded_old = _pack_typedogma_effects(old)
        encoded_new = _pack_typedogma_effects(new)
        location = context.record_offset + 16
    else:
        return None
    if (
        encoded_old is None
        or encoded_new is None
        or location + 8 > len(body)
    ):
        return False
    old_pointer = struct.unpack_from("<Q", body, location)[0]
    if not 8 <= old_pointer <= len(body):
        return False
    count = struct.unpack_from("<Q", body, old_pointer - 8)[0]
    old_end = old_pointer + len(encoded_old)
    if (
        count != len(old)
        or old_end > len(body)
        or body[old_pointer:old_end] != encoded_old
    ):
        return False
    new_pointer = append_vector(
        body,
        encoded_new,
        len(new),
        pointer_modulo=old_pointer % 8,
    )
    struct.pack_into("<Q", body, location, new_pointer)
    return True


def _ordered_subset(before: list[Any], after: list[Any]) -> bool:
    remaining = iter(before)
    return all(any(candidate == item for candidate in remaining) for item in after)


def _typedogma_cleanup_keys(
    table_name: str,
    changes: Iterable[Any],
    records: dict[Any, Any],
) -> tuple[Any, ...] | None:
    """Recognize collection-only typeDogma removals for batch verification."""
    if table_name.casefold() != "typedogma":
        return None
    working = copy.deepcopy(records)
    keys: dict[Any, None] = {}
    for change in changes:
        if (
            change.operation != ChangeOperation.UPDATE
            or change.key not in working
        ):
            return None
        before_record = working[change.key]
        after_record = (
            change.value
            if not change.path
            else copy.deepcopy(before_record)
        )
        if change.path:
            if change.path not in {
                ("dogmaAttributes",),
                ("dogmaEffects",),
            }:
                return None
            _set(after_record, change.path, change.value)
        if (
            not isinstance(before_record, dict)
            or not isinstance(after_record, dict)
            or set(before_record) != set(after_record)
        ):
            return None
        removed_collection = False
        for field, packer in (
            ("dogmaAttributes", _pack_typedogma_attributes),
            ("dogmaEffects", _pack_typedogma_effects),
        ):
            before = before_record.get(field)
            after = after_record.get(field)
            if before == after:
                continue
            if (
                not isinstance(before, list)
                or not isinstance(after, list)
                or len(after) >= len(before)
                or not _ordered_subset(before, after)
                or packer(before) is None
                or packer(after) is None
            ):
                return None
            removed_collection = True
        if not removed_collection or any(
            before_record[field] != after_record[field]
            for field in before_record
            if field not in {"dogmaAttributes", "dogmaEffects"}
        ):
            return None
        working[change.key] = copy.deepcopy(after_record)
        keys[change.key] = None
    return tuple(keys)


def _typedogma_projection_digest(
    records: dict[Any, Any], keys: Iterable[Any]
) -> str:
    projected = []
    for key in keys:
        record = records[key]
        projected.append(
            {
                "dogmaAttributes": record["dogmaAttributes"],
                "dogmaEffects": record["dogmaEffects"],
            }
        )
    canonical = json.dumps(
        projected,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class GeneralCfsdDocumentEncoder:
    """Incremental current-cFSD compiler for optimized mapping roots.

    Root layout is inferred and validated against every exported key. Primitive
    field recipes are resolved through the table's real generated loader, which
    is also the semantic oracle used by CCP's runtime.
    """

    def __init__(
        self,
        profile: BuildProfile,
        documents: DocumentLoader | None = None,
        native: NativeLoaderHost | None = None,
    ) -> None:
        self.profile = profile
        self.documents = documents or DocumentLoader(profile)
        self.native = native or NativeLoaderHost(profile)
        self._layouts: dict[str, RootLayout] = {}

    def layout(self, table_name: str, source: bytes, records: Any) -> RootLayout:
        normalized = table_name.casefold()
        if normalized not in self._layouts:
            self._layouts[normalized] = infer_root_layout(source, records)
        return self._layouts[normalized]

    def encoder(self, document: FsdDocument, source: bytes) -> bytes:
        return self.compile(document, source)

    def compile(
        self,
        document: FsdDocument,
        source: bytes | None = None,
        *,
        progress: Callable[[str], None] | None = None,
    ) -> bytes:
        table = self.profile.table(document.table_name)
        payload = bytes(source if source is not None else table.resource_path.read_bytes())
        if not document.change_set.changes:
            return payload
        baseline_document = self.documents.load(document.table_name)
        if not isinstance(baseline_document.records, dict):
            raise GeneralCompilerError(
                f"{document.table_name} has an object root; use its explicit object profile"
            )
        layout = self.layout(
            document.table_name, table.resource_path.read_bytes(), baseline_document.records
        )
        if not layout.editable_mapping or layout.stride is None:
            raise GeneralCompilerError(f"{document.table_name} is not an editable mapping")
        working = copy.deepcopy(baseline_document.records)
        changes = document.change_set.changes
        cleanup_keys = _typedogma_cleanup_keys(
            document.table_name, changes, working
        )

        def bucket_for(key: Any) -> int:
            bucket_count = int(layout.bucket_count or 1)
            if layout.key_kind == "integer":
                return int(key) % bucket_count
            return cfsd_string_key_hash(str(key)) % bucket_count

        def protected_values(
            key: Any,
            extra_values: Iterable[Any] = (),
        ) -> set[int]:
            bucket = bucket_for(key)
            result: set[int] = set()
            for candidate_key, candidate_value in working.items():
                if bucket_for(candidate_key) == bucket:
                    result.update(
                        _nested_integer_mapping_keys(candidate_value)
                    )
            for candidate_value in extra_values:
                result.update(
                    _nested_integer_mapping_keys(candidate_value)
                )
            return result

        if cleanup_keys is not None:
            payload, working = self._compile_typedogma_cleanup(
                document,
                payload,
                layout,
                working,
                cleanup_keys,
                progress,
            )
            self._verify_typedogma_cleanup(
                document.table_name, payload, working, cleanup_keys
            )
            return payload

        if progress:
            progress(
                f"{document.table_name}: running {len(changes)} "
                "destination compiler mutation(s)"
            )
        for position, change in enumerate(changes, 1):
            if change.operation == ChangeOperation.INSERT:
                candidates = [
                    key for key, value in working.items() if value == change.value
                ]
                if not candidates:
                    raise GeneralCompilerError(
                        f"insert {change.key!r} has no schema-compatible template record"
                    )
                source_key = sorted(candidates, key=lambda value: str(value))[0]
                protected = protected_values(
                    change.key,
                    (working[source_key],),
                )
                neighbors = [
                    key for key in working
                    if bucket_for(key) == bucket_for(change.key)
                ]
                payload = self._clone_verified(
                    document.table_name, payload, layout, source_key,
                    change.key, neighbors, working, protected,
                )
                working[change.key] = copy.deepcopy(change.value)
            elif change.operation == ChangeOperation.DELETE:
                payload = delete_root_record(
                    payload,
                    change.key,
                    layout.stride,
                    protected_values=protected_values(change.key),
                )
                working.pop(change.key)
            elif change.operation == ChangeOperation.UPDATE:
                before = copy.deepcopy(working[change.key])
                if change.path:
                    after = copy.deepcopy(before)
                    _set(after, change.path, change.value)
                else:
                    after = copy.deepcopy(change.value)
                for path, old, new in _leaf_differences(before, after):
                    payload = self._patch_leaf(
                        document.table_name,
                        payload,
                        layout,
                        change.key,
                        path,
                        old,
                        new,
                        protected_values(change.key),
                    )
                working[change.key] = after
            else:
                raise GeneralCompilerError(f"unsupported change operation: {change.operation}")
            if progress and (position == len(changes) or position % 16 == 0):
                progress(
                    f"{document.table_name}: destination compiler verified "
                    f"{position}/{len(changes)} mutation(s)"
                )
        return payload

    def _compile_typedogma_cleanup(
        self,
        document: FsdDocument,
        payload: bytes,
        layout: RootLayout,
        working: dict[Any, Any],
        cleanup_keys: tuple[Any, ...],
        progress: Callable[[str], None] | None,
    ) -> tuple[bytes, dict[Any, Any]]:
        """Apply a reference cleanup with one copy/hash pass per bucket set."""
        if layout.key_kind != "integer" or layout.stride is None:
            raise GeneralCompilerError(
                f"{document.table_name}: linked-reference cleanup requires "
                "an integer-keyed layout"
            )
        if any(
            not isinstance(key, int) or isinstance(key, bool)
            for key in cleanup_keys
        ):
            raise GeneralCompilerError(
                f"{document.table_name}: linked-reference cleanup keys are "
                "not unsigned integers"
            )

        mutations: dict[
            int,
            list[tuple[tuple[str | int, ...], Any, Any]],
        ] = {}
        for change in document.change_set.changes:
            before = copy.deepcopy(working[change.key])
            if change.path:
                after = copy.deepcopy(before)
                _set(after, change.path, change.value)
            else:
                after = copy.deepcopy(change.value)
            mutations.setdefault(int(change.key), []).extend(
                _leaf_differences(before, after)
            )
            working[change.key] = after

        bucket_count = int(layout.bucket_count or 1)
        protected_by_bucket: dict[int, set[int]] = {}
        for key, value in working.items():
            protected_by_bucket.setdefault(
                int(key) % bucket_count, set()
            ).update(_nested_integer_mapping_keys(value))
        protected_by_key = {
            int(key): protected_by_bucket[int(key) % bucket_count]
            for key in cleanup_keys
        }

        completed = 0

        def mutate(
            body: bytearray,
            contexts: dict[int, ShadowContext],
        ) -> None:
            nonlocal completed
            for key, context in contexts.items():
                for path, old, new in mutations[key]:
                    if not _rewrite_typedogma_vector(
                        body, context, path, old, new
                    ):
                        raise GeneralCompilerError(
                            f"{document.table_name}[{key!r}]"
                            f"{list(path)!r}: could not encode "
                            "linked-reference removal"
                        )
                completed += 1
                if progress and (
                    completed == len(cleanup_keys)
                    or completed % 16 == 0
                ):
                    progress(
                        f"{document.table_name}: destination compiler "
                        f"prepared {completed}/{len(cleanup_keys)} "
                        "mutation(s)"
                    )

        compiled = rewrite_integer_records_bulk(
            payload,
            (int(key) for key in cleanup_keys),
            int(layout.stride),
            mutate,
            record_protected_values=protected_by_key,
        )
        return compiled, working

    def _verify_typedogma_cleanup(
        self,
        table_name: str,
        payload: bytes,
        records: dict[Any, Any],
        keys: tuple[Any, ...],
    ) -> None:
        with tempfile.TemporaryDirectory(
            prefix="elysian-typedogma-cleanup-"
        ) as temporary:
            candidate = Path(temporary) / f"{table_name}.fsdbinary"
            candidate.write_bytes(payload)
            report = self.native.verify_table(
                table_name,
                resource_path=candidate,
                probes=[
                    {
                        "valuesDigest": list(keys),
                        "recordFields": [
                            "dogmaAttributes",
                            "dogmaEffects",
                        ],
                    }
                ],
                persist=False,
                semantic=False,
            )
        probe = report.probes[0] if report.probes else {}
        if (
            not report.success
            or report.row_count != len(records)
            or probe.get("valuesDigestCount") != len(keys)
            or probe.get("valuesDigestSha256")
            != _typedogma_projection_digest(records, keys)
        ):
            raise GeneralCompilerError(
                f"{table_name}: native loader did not reproduce the cleaned "
                f"attribute/effect vectors: {report.error or probe}"
            )

    def _clone_verified(
        self,
        table_name: str,
        payload: bytes,
        layout: RootLayout,
        source_key: int | str,
        target_key: int | str,
        neighbors: list[int | str],
        records: dict,
        protected_values: set[int],
    ) -> bytes:
        """Keep cloned values and the target bucket's existing rows intact.

        Opaque pointer discovery can mistake authored integers or padded text
        for offsets. A successful loader call alone cannot detect that kind
        of corruption. Compare native semantic digests before accepting an
        insertion, including the existing rows that are copied alongside it.
        """
        deep_clone = clone_integer_record if layout.key_kind == "integer" else clone_string_record
        shallow_clone = clone_integer_record_shallow if layout.key_kind == "integer" else clone_string_record_shallow
        preserved_keys = list(dict.fromkeys([source_key, *neighbors]))
        with tempfile.TemporaryDirectory(prefix="elysian-clone-proof-") as temporary:
            candidate_path = Path(temporary) / f"{table_name}.fsdbinary"

            def inspect(candidate: bytes, value_key: int | str):
                candidate_path.write_bytes(candidate)
                return self.native.verify_table(
                    table_name,
                    resource_path=candidate_path,
                    probes=[
                        {"valuesDigest": [value_key]},
                        {"keysDigest": preserved_keys},
                    ],
                    persist=False,
                    semantic=False,
                )

            baseline = inspect(payload, source_key)
            if not baseline.success or len(baseline.probes) != 2:
                raise GeneralCompilerError(
                    f"{table_name}: native clone baseline could not be verified"
                )

            def matches(candidate: bytes) -> bool:
                report = inspect(candidate, target_key)
                if not report.success or len(report.probes) != 2:
                    return False
                source, before_neighbors = baseline.probes
                inserted, after_neighbors = report.probes
                return bool(
                    baseline.row_count is not None
                    and report.row_count == baseline.row_count + 1
                    and source.get("valuesDigestCount") == 1
                    and inserted.get("valuesDigestCount") == 1
                    and source.get("valuesDigestSha256") == inserted.get("valuesDigestSha256")
                    and before_neighbors.get("keysDigestCount") == len(preserved_keys)
                    and after_neighbors.get("keysDigestCount") == len(preserved_keys)
                    and before_neighbors.get("keysDigestSha256") == after_neighbors.get("keysDigestSha256")
                )

            candidate = deep_clone(
                payload, source_key, target_key, int(layout.stride),
                protected_values=protected_values,
            )
            if matches(candidate):
                return candidate

            # Retry pointer discovery with literals recovered from the actual
            # decoded records. Keep the ordinary path unchanged for layouts
            # already proven by existing compiler profiles.
            from .cross_build import _nested_integer_values, _nested_string_values

            literals = [records[key] for key in dict.fromkeys([source_key, *neighbors])]
            candidate = deep_clone(
                payload, source_key, target_key, int(layout.stride),
                protected_values=protected_values | _nested_integer_values(literals),
                protected_strings=_nested_string_values(literals),
            )
            if matches(candidate):
                return candidate
            candidate = shallow_clone(payload, source_key, target_key, int(layout.stride))
            if matches(candidate):
                return candidate
        raise GeneralCompilerError(
            f"{table_name}: native clone changed the inserted value or an existing target-bucket record"
        )

    def _private_record(
        self,
        payload: bytes,
        layout: RootLayout,
        key: int | str,
        protected_values: set[int],
    ) -> tuple[bytes, ShadowContext]:
        captured: list[ShadowContext] = []

        def capture(_body: bytearray, context: ShadowContext) -> None:
            captured.append(copy.copy(context))

        if layout.key_kind == "integer":
            private = rewrite_integer_record(
                payload,
                int(key),
                int(layout.stride),
                capture,
                protected_values=protected_values,
            )
        else:
            private = rewrite_string_record(
                payload,
                str(key),
                int(layout.stride),
                capture,
                protected_values=protected_values,
            )
        return private, captured[0]

    def _probe(
        self,
        table_name: str,
        payload: bytes,
        key: int | str,
        path: tuple[str | int, ...],
    ) -> tuple[bool, Any, str | None]:
        with tempfile.TemporaryDirectory(prefix="elysian-general-compiler-") as temporary:
            candidate = Path(temporary) / f"{table_name}.fsdbinary"
            candidate.write_bytes(payload)
            probe = {"key": key, "path": list(path)}
            if isinstance(key, str):
                probe["keyBytes"] = True
            report = self.native.verify_table(
                table_name,
                resource_path=candidate,
                probes=[probe],
                persist=False,
                semantic=False,
            )
        value = report.probes[0] if report.probes else {}
        return (
            bool(report.success and value.get("present") and "pathError" not in value),
            value.get("pathValue"),
            report.error or value.get("pathError"),
        )

    def _patch_leaf(
        self,
        table_name: str,
        payload: bytes,
        layout: RootLayout,
        key: int | str,
        path: tuple[str | int, ...],
        old: Any,
        new: Any,
        protected_values: set[int],
    ) -> bytes:
        private, context = self._private_record(
            payload,
            layout,
            key,
            protected_values,
        )
        body = private[32:]
        if isinstance(old, str) and isinstance(new, str):
            candidates: list[int] = []
            for location in range(
                context.record_offset,
                context.nested_end - 7,
                4,
            ):
                pointer = struct.unpack_from("<Q", body, location)[0]
                if pointer < 8 or pointer > len(body):
                    continue
                length = struct.unpack_from("<Q", body, pointer - 8)[0]
                if (
                    pointer + length <= len(body)
                    and body[pointer:pointer + length] == old.encode("utf-8")
                ):
                    candidates.append(location)
            for location in candidates:
                candidate_body = bytearray(body)
                old_pointer = struct.unpack_from("<Q", candidate_body, location)[0]
                new_pointer = append_vector(
                    candidate_body,
                    new.encode("utf-8") + b"\0",
                    len(new.encode("utf-8")),
                    pointer_modulo=old_pointer % 8,
                )
                struct.pack_into("<Q", candidate_body, location, new_pointer)
                candidate = finalize_cfsd_payload(private[:32] + candidate_body)
                success, actual, _error = self._probe(
                    table_name, candidate, key, path
                )
                if success and _scalar_equal(actual, new):
                    return candidate
        elif (
            table_name.casefold() == "typedogma"
            and path in {("dogmaAttributes",), ("dogmaEffects",)}
            and layout.key_kind == "integer"
            and layout.stride == 24
            and isinstance(old, list)
            and isinstance(new, list)
            and len(old) != len(new)
        ):
            candidate = _typedogma_vector_candidate(
                private, context, path, old, new
            )
            if candidate is not None:
                success, actual, _error = self._probe(
                    table_name, candidate, key, path
                )
                if success and actual == new:
                    return candidate
        elif (isinstance(old, list) and isinstance(new, list) and old
              and len(new) > len(old) and new[:len(old)] == old
              and all(isinstance(value, int) and not isinstance(value, bool)
                      and 0 <= value <= 0xFFFFFFFF for value in [*old, *new])):
            # Frontier typeList contains additional vectors and a different
            # fixed stride. Locate the actual uint32 vector by its full old
            # contents, then ask the native loader which pointer owns this
            # field. No EVE Online field offsets are reused.
            encoded_old = struct.pack(f"<{len(old)}I", *old)
            encoded_new = struct.pack(f"<{len(new)}I", *new)
            ranges = ((context.record_offset, context.record_offset + context.fixed_stride),
                      (context.nested_start, context.nested_end))
            locations = set()
            for start, end in ranges:
                for location in range(start, min(end, len(body)) - 7, 4):
                    pointer = struct.unpack_from("<Q", body, location)[0]
                    if pointer < 8 or pointer + len(encoded_old) > len(body):
                        continue
                    if (struct.unpack_from("<Q", body, pointer - 8)[0] == len(old)
                            and body[pointer:pointer + len(encoded_old)] == encoded_old):
                        locations.add(location)
            for location in sorted(locations):
                candidate_body = bytearray(body)
                old_pointer = struct.unpack_from("<Q", candidate_body, location)[0]
                new_pointer = append_vector(candidate_body, encoded_new, len(new),
                                            pointer_modulo=old_pointer % 8)
                struct.pack_into("<Q", candidate_body, location, new_pointer)
                candidate = finalize_cfsd_payload(private[:32] + candidate_body)
                success, actual, _error = self._probe(table_name, candidate, key, path)
                if success and actual == new:
                    return candidate
        elif isinstance(old, (bool, int, float)) and isinstance(
            new, (bool, int, float)
        ):
            patches = _primitive_patches(
                body, context, old, new, nested=True
            )
            for patch in patches:
                candidate_body = bytearray(body)
                candidate_body[
                    patch.location:patch.location + len(patch.new_bytes)
                ] = patch.new_bytes
                candidate = finalize_cfsd_payload(private[:32] + candidate_body)
                success, actual, _error = self._probe(
                    table_name, candidate, key, path
                )
                if success and _scalar_equal(actual, new):
                    return candidate
        raise GeneralCompilerError(
            f"{table_name}[{key!r}]{list(path)!r}: no native-verified "
            f"binary recipe for {old!r} -> {new!r}"
        )


class ObjectCfsdDocumentEncoder:
    """Native-oracle compiler for the two singleton object roots in this build."""

    def __init__(
        self,
        profile: BuildProfile,
        documents: DocumentLoader | None = None,
        native: NativeLoaderHost | None = None,
    ) -> None:
        self.profile = profile
        self.documents = documents or DocumentLoader(profile)
        self.native = native or NativeLoaderHost(profile)

    def encoder(self, document: FsdDocument, source: bytes) -> bytes:
        return self.compile(document, source)

    def compile(
        self, document: FsdDocument, source: bytes | None = None
    ) -> bytes:
        table = self.profile.table(document.table_name)
        payload = bytes(
            source if source is not None else table.resource_path.read_bytes()
        )
        if not document.change_set.changes:
            return payload
        baseline = self.documents.load(document.table_name)
        if not baseline.schema.metadata.get("singletonObjectRoot"):
            raise GeneralCompilerError(
                f"{document.table_name} is not a profiled singleton object root"
            )
        working = copy.deepcopy(baseline.records)
        for change in document.change_set.changes:
            if change.operation != ChangeOperation.UPDATE or change.key is not None:
                raise GeneralCompilerError(
                    "singleton object roots support field updates, not root "
                    "record insertion or deletion"
                )
            before = copy.deepcopy(working)
            if change.path:
                after = copy.deepcopy(before)
                _set(after, change.path, change.value)
            else:
                after = copy.deepcopy(change.value)
            for path, old, new in _leaf_differences(before, after):
                payload = self._patch_leaf(
                    document.table_name, payload, path, old, new
                )
            working = after
        return payload

    def _probe(
        self,
        table_name: str,
        payload: bytes,
        path: tuple[str | int, ...],
    ) -> tuple[bool, Any, str | None]:
        with tempfile.TemporaryDirectory(
            prefix="elysian-object-compiler-"
        ) as temporary:
            candidate = Path(temporary) / f"{table_name}.fsdbinary"
            candidate.write_bytes(payload)
            report = self.native.verify_table(
                table_name,
                resource_path=candidate,
                probes=[
                    {
                        "root": True,
                        "path": list(path),
                        "includeValue": False,
                    }
                ],
                persist=False,
                semantic=False,
            )
        value = report.probes[0] if report.probes else {}
        return (
            bool(report.success and "pathError" not in value),
            value.get("pathValue"),
            report.error or value.get("pathError"),
        )

    @staticmethod
    def _whole_body_context(body: bytes) -> ShadowContext:
        return ShadowContext(
            key="",
            record_offset=0,
            bucket_offset=0,
            bucket_count=1,
            fixed_stride=len(body),
            old_bucket_offset=0,
            old_nested_start=len(body),
            old_bucket_end=len(body),
            nested_start=len(body),
            nested_end=len(body),
        )

    def _patch_leaf(
        self,
        table_name: str,
        payload: bytes,
        path: tuple[str | int, ...],
        old: Any,
        new: Any,
    ) -> bytes:
        body = payload[32:]
        if isinstance(old, str) and isinstance(new, str):
            old_bytes = old.encode("utf-8")
            for location in range(0, len(body) - 7, 4):
                pointer = struct.unpack_from("<Q", body, location)[0]
                if pointer < 8 or pointer > len(body):
                    continue
                length = struct.unpack_from("<Q", body, pointer - 8)[0]
                if (
                    pointer + length > len(body)
                    or body[pointer:pointer + length] != old_bytes
                ):
                    continue
                candidate_body = bytearray(body)
                new_bytes = new.encode("utf-8")
                new_pointer = append_vector(
                    candidate_body,
                    new_bytes + b"\0",
                    len(new_bytes),
                    pointer_modulo=pointer % 8,
                )
                struct.pack_into("<Q", candidate_body, location, new_pointer)
                candidate = finalize_cfsd_payload(
                    payload[:32] + candidate_body
                )
                success, actual, _error = self._probe(
                    table_name, candidate, path
                )
                if success and _scalar_equal(actual, new):
                    return candidate
        elif isinstance(old, (bool, int, float)) and isinstance(
            new, (bool, int, float)
        ):
            context = self._whole_body_context(body)
            for patch in _primitive_patches(
                body, context, old, new, nested=False
            ):
                candidate_body = bytearray(body)
                candidate_body[
                    patch.location:patch.location + len(patch.new_bytes)
                ] = patch.new_bytes
                candidate = finalize_cfsd_payload(
                    payload[:32] + candidate_body
                )
                success, actual, _error = self._probe(
                    table_name, candidate, path
                )
                if success and _scalar_equal(actual, new):
                    return candidate
        raise GeneralCompilerError(
            f"{table_name}{list(path)!r}: no native-verified binary recipe "
            f"for {old!r} -> {new!r}"
        )
