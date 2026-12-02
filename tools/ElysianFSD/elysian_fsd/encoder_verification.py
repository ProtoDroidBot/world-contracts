from __future__ import annotations

import copy
import math
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .compiler import FsdCompiler
from .compiler_proofs import save_compiler_proof
from .cfsd_shadow import cfsd_string_key_hash
from .documents import DocumentLoader
from .models import BuildProfile, FsdDocument, VerificationState
from .native_loader import NativeLoaderHost
from .root_profile import infer_root_layout


class EncoderVerificationError(RuntimeError):
    pass


@dataclass(slots=True)
class EncoderVerificationReport:
    table_name: str
    compiler_id: str
    success: bool
    deterministic: bool = False
    noop_parity: bool = False
    mutation_parity: bool = False
    baseline_semantic_sha256: str | None = None
    compiled_semantic_sha256: str | None = None
    compiled_sha256: str | None = None
    mutations: dict[str, bool] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def _key_token(value: Any) -> str:
    if isinstance(value, bool):
        return f"b:{value}"
    if isinstance(value, int):
        return f"i:{value}"
    return f"s:{value}"


def _normalize_nested(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        uuid_key = re.compile(
            r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
            r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
        )
        mapping = bool(value) and all(
            (isinstance(key, int) and not isinstance(key, bool))
            or (isinstance(key, str) and (key.lstrip("-").isdigit() or uuid_key.fullmatch(key)))
            for key in value
        )
        return {
            (_key_token(key) if mapping else str(key)): _normalize_nested(item)
            for key, item in sorted(value.items(), key=lambda pair: _key_token(pair[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_normalize_nested(item) for item in value]
    return repr(value)


def _semantic_scalar_equal(actual: Any, expected: Any) -> bool:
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


def _new_key(records: dict[Any, Any]) -> Any:
    if not records:
        return 0
    first = next(iter(records))
    if isinstance(first, int) and not isinstance(first, bool):
        candidate = max(int(key) for key in records if isinstance(key, int)) + 1
        while candidate in records:
            candidate += 1
        return candidate
    base = "__elysian_mutation_probe__"
    candidate = base
    number = 1
    while candidate in records:
        candidate = f"{base}{number}"
        number += 1
    return candidate


def _primitive_path(value: Any, path: tuple[str | int, ...] = ()) -> tuple[tuple[str | int, ...], Any] | None:
    if isinstance(value, bool):
        return path, not value
    if isinstance(value, int):
        return path, value + 1 if value < 2**31 - 1 else value - 1
    if isinstance(value, float):
        return path, value + 0.5
    if isinstance(value, str):
        return path, value + " "
    if isinstance(value, dict):
        for key, item in value.items():
            result = _primitive_path(item, (*path, key))
            if result:
                return result
    if isinstance(value, list):
        for index, item in enumerate(value):
            result = _primitive_path(item, (*path, index))
            if result:
                return result
    return None


def _primitive_mutations(
    value: Any, path: tuple[str | int, ...] = ()
) -> list[tuple[tuple[str | int, ...], Any]]:
    result: list[tuple[int, tuple[str | int, ...], Any]] = []

    def visit(item: Any, item_path: tuple[str | int, ...]) -> None:
        if isinstance(item, bool):
            result.append((4, item_path, not item))
        elif isinstance(item, int):
            result.append(
                (
                    3 if item in {0, 1} else 2,
                    item_path,
                    item + 1 if item < 2**31 - 1 else item - 1,
                )
            )
        elif isinstance(item, float):
            result.append((1, item_path, item + 0.5))
        elif isinstance(item, str):
            result.append((-len(item.encode("utf-8")), item_path, item + " "))
        elif isinstance(item, dict):
            for key, nested in item.items():
                visit(nested, (*item_path, key))
        elif isinstance(item, list):
            for index, nested in enumerate(item):
                visit(nested, (*item_path, index))

    visit(value, path)
    return [
        (item_path, replacement)
        for _score, item_path, replacement in sorted(
            result, key=lambda item: item[0]
        )
    ]


def _object_fixture_path(
    value: Any, path: tuple[str | int, ...] = ()
) -> tuple[tuple[str | int, ...], Any] | None:
    """Choose a low-collision singleton-object fixture.

    Large object roots such as audioMetadata contain thousands of zero/one
    fields. A long string is much more selective when recovering its pointer
    recipe through the native loader.
    """
    strings: list[tuple[int, tuple[str | int, ...], str]] = []
    fallback: list[tuple[tuple[str | int, ...], Any]] = []

    def visit(item: Any, item_path: tuple[str | int, ...]) -> None:
        if isinstance(item, str):
            strings.append((len(item.encode("utf-8")), item_path, item))
        elif isinstance(item, bool):
            fallback.append((item_path, not item))
        elif isinstance(item, int):
            fallback.append(
                (item_path, item + 1 if item < 2**31 - 1 else item - 1)
            )
        elif isinstance(item, float):
            fallback.append((item_path, item + 0.5))
        elif isinstance(item, dict):
            for key, nested in item.items():
                visit(nested, (*item_path, key))
        elif isinstance(item, list):
            for index, nested in enumerate(item):
                visit(nested, (*item_path, index))

    visit(value, path)
    if strings:
        _length, selected_path, selected = max(
            strings, key=lambda item: item[0]
        )
        return selected_path, selected + " "
    return fallback[0] if fallback else None


class EncoderVerifier:
    def __init__(
        self,
        profile: BuildProfile,
        compiler: FsdCompiler,
        document_loader: DocumentLoader | None = None,
        native_host: NativeLoaderHost | None = None,
    ) -> None:
        self.profile = profile
        self.compiler = compiler
        self.documents = document_loader or DocumentLoader(profile)
        self.native = native_host or NativeLoaderHost(profile)

    def _load_payload(
        self,
        table_name: str,
        payload: bytes,
        probes: list[dict] | None = None,
        *,
        semantic: bool = True,
    ):
        normalized_probes = []
        for probe in probes or []:
            normalized = dict(probe)
            if isinstance(normalized.get("key"), str):
                normalized["keyBytes"] = True
            normalized_probes.append(normalized)
        with tempfile.TemporaryDirectory(prefix="elysian-encoder-proof-") as temporary:
            path = Path(temporary) / f"{table_name}.fsdbinary"
            path.write_bytes(payload)
            return self.native.verify_table(
                table_name,
                resource_path=path,
                probes=normalized_probes,
                persist=False,
                semantic=semantic,
            )

    def verify(self, table_name: str) -> EncoderVerificationReport:
        table = self.profile.table(table_name)
        registered = self.compiler._encoders.get(table.name.casefold())
        if not registered:
            raise EncoderVerificationError(f"{table.name} has no registered encoder")
        compiler_id, _encoder = registered
        result = EncoderVerificationReport(table.name, compiler_id, False)
        try:
            baseline = self.native.verify_table(
                table.name, persist=False
            )
            if not baseline.success or not baseline.semantic_sha256:
                raise EncoderVerificationError(baseline.error or "Baseline native load failed")
            document = self.documents.load(table.name)
            first = self.compiler.compile(document, require_verified=False)
            second = self.compiler.compile(document, require_verified=False)
            result.deterministic = first.sha256 == second.sha256
            if not result.deterministic:
                raise EncoderVerificationError("No-op compilation is not deterministic")
            if first.schema_fingerprint != table.schema_fingerprint:
                raise EncoderVerificationError("No-op compilation changed the schema fingerprint")
            compiled = self._load_payload(table.name, first.payload)
            result.baseline_semantic_sha256 = baseline.semantic_sha256
            result.compiled_semantic_sha256 = compiled.semantic_sha256
            result.compiled_sha256 = first.sha256
            result.noop_parity = bool(
                compiled.success
                and (
                    compiled.semantic_sha256 == baseline.semantic_sha256
                    or first.payload == table.resource_path.read_bytes()
                )
                and compiled.row_count == baseline.row_count
                and compiled.root_type == baseline.root_type
            )
            if not result.noop_parity:
                raise EncoderVerificationError("No-op native semantic parity failed")
            table.verification_state = VerificationState.NOOP_VERIFIED
            if document.schema.metadata.get("singletonObjectRoot"):
                result.mutations = self._verify_object_mutation(document)
                result.mutation_parity = result.mutations == {"edit": True}
            else:
                result.mutations = self._verify_keyed_mutations(
                    document, baseline.row_count
                )
                result.mutation_parity = (
                    all(result.mutations.values())
                    and len(result.mutations) == 3
                )
            if not result.mutation_parity:
                raise EncoderVerificationError(
                    "Native mutation parity failed"
                )
            table.verification_state = VerificationState.MUTATION_VERIFIED
            result.success = True
            save_compiler_proof(
                self.profile,
                table.name,
                {
                    "compilerId": compiler_id,
                    "deterministic": True,
                    "noopParity": True,
                    "mutationParity": True,
                    "baselineSemanticSha256": result.baseline_semantic_sha256,
                    "compiledSemanticSha256": result.compiled_semantic_sha256,
                    "compiledSha256": result.compiled_sha256,
                    "mutations": result.mutations,
                },
            )
        except Exception as exc:
            result.errors.append(str(exc))
            if table.verification_state in {
                VerificationState.NOOP_VERIFIED,
                VerificationState.MUTATION_VERIFIED,
            }:
                table.verification_state = VerificationState.NATIVE_READABLE
        return result

    def _verify_object_mutation(
        self, base_document: FsdDocument
    ) -> dict[str, bool]:
        mutation = _object_fixture_path(base_document.records)
        if mutation is None:
            raise EncoderVerificationError(
                "Could not derive a singleton-object primitive edit"
            )
        path, new_value = mutation
        edit = copy.deepcopy(base_document)
        edit.update_root_value(path, new_value)
        payload = self.compiler.compile(edit, require_verified=False).payload
        report = self._load_payload(
            edit.table_name,
            payload,
            [
                {
                    "root": True,
                    "path": list(path),
                    "includeValue": False,
                }
            ],
            semantic=False,
        )
        probe = report.probes[0] if report.probes else {}
        return {
            "edit": bool(
                report.success
                and "pathError" not in probe
                and _semantic_scalar_equal(
                    probe.get("pathValue"),
                    _normalize_nested(new_value),
                )
            )
        }

    def _verify_keyed_mutations(
        self, base_document: FsdDocument, baseline_count: int | None
    ) -> dict[str, bool]:
        if not isinstance(base_document.records, dict) or not base_document.records:
            raise EncoderVerificationError(
                "This root is not a non-empty keyed map; its profile needs explicit mutation fixtures"
            )
        source_key = next(iter(base_document.records))
        source_value = base_document.records[source_key]
        target_key = _new_key(base_document.records)
        layout = None
        buckets = 1
        try:
            table = self.profile.table(base_document.table_name)
            layout = infer_root_layout(
                table.resource_path.read_bytes(),
                base_document.records,
            )
            buckets = int(layout.bucket_count or 1)
            if buckets > 1 and isinstance(source_key, int):
                while target_key % buckets == source_key % buckets:
                    target_key += 1
            elif buckets > 1 and isinstance(source_key, str):
                source_bucket = (
                    cfsd_string_key_hash(source_key) % buckets
                )
                for candidate in (
                    "b",
                    "probe",
                    "elysianA",
                    "elysianB",
                    "__elysian_probe_a__",
                    "__elysian_probe_b__",
                ):
                    if (
                        candidate not in base_document.records
                        and cfsd_string_key_hash(candidate) % buckets
                        != source_bucket
                    ):
                        target_key = candidate
                        break
        except Exception:
            pass

        def bucket_for(key: Any) -> int:
            if isinstance(key, int) and not isinstance(key, bool):
                return key % buckets
            return cfsd_string_key_hash(str(key)) % buckets

        def keys_in_bucket(key: Any, *, omit: Any = object()) -> list[Any]:
            bucket = bucket_for(key)
            return [
                candidate
                for candidate in base_document.records
                if candidate != omit and bucket_for(candidate) == bucket
            ]

        def digest_probe(keys: list[Any]) -> dict:
            return {
                "keysDigest": keys,
                "recordFields": sorted(base_document.schema.fields),
            }

        def value_digest_probe(key: Any) -> dict:
            return {
                "valuesDigest": [key],
                "recordFields": sorted(base_document.schema.fields),
            }

        def preserved(
            before_probe: dict,
            after_probe: dict,
            keys: list[Any],
        ) -> bool:
            return bool(
                before_probe.get("keysDigestCount") == len(keys)
                and after_probe.get("keysDigestCount") == len(keys)
                and before_probe.get("keysDigestSha256")
                == after_probe.get("keysDigestSha256")
            )

        insert = copy.deepcopy(base_document)
        insert.clone_record(source_key, target_key)
        insert_payload = self.compiler.compile(insert, require_verified=False).payload
        target_neighbors = keys_in_bucket(target_key)
        insert_report = self._load_payload(
            insert.table_name,
            insert_payload,
            [
                value_digest_probe(source_key),
                value_digest_probe(target_key),
                digest_probe(target_neighbors),
            ],
            semantic=False,
        )
        baseline_target_report = self._load_payload(
            insert.table_name,
            self.profile.table(insert.table_name).resource_path.read_bytes(),
            [digest_probe(target_neighbors)],
            semantic=False,
        )
        source_probe = (
            insert_report.probes[0]
            if len(insert_report.probes) > 0
            else {}
        )
        insert_probe = (
            insert_report.probes[1]
            if len(insert_report.probes) > 1
            else {}
        )
        inserted = bool(
            insert_report.success
            and source_probe.get("valuesDigestCount") == 1
            and insert_probe.get("valuesDigestCount") == 1
            and insert_probe.get("valuesDigestSha256")
            == source_probe.get("valuesDigestSha256")
            and preserved(
                (
                    baseline_target_report.probes[0]
                    if baseline_target_report.probes
                    else {}
                ),
                (
                    insert_report.probes[2]
                    if len(insert_report.probes) > 2
                    else {}
                ),
                target_neighbors,
            )
            and (
                baseline_count is None
                or insert_report.row_count == baseline_count + 1
            )
        )

        edited = False
        mutations = _primitive_mutations(
            base_document.records[source_key]
        )
        if not mutations:
            # An explicitly empty schema value has no legal leaf to mutate;
            # insert/delete parity is its complete mutation surface.
            edited = True
        edit_errors: list[str] = []
        for path, new_value in mutations[:64]:
            edit = copy.deepcopy(base_document)
            edit.update_value(source_key, path, new_value)
            try:
                edit_payload = self.compiler.compile(
                    edit, require_verified=False
                ).payload
            except Exception as exc:
                edit_errors.append(str(exc))
                continue
            edit_report = self._load_payload(
                edit.table_name,
                edit_payload,
                [
                    {
                        "key": source_key,
                        "path": list(path),
                        "includeValue": False,
                    },
                    digest_probe(
                        keys_in_bucket(source_key, omit=source_key)
                    ),
                ],
                semantic=False,
            )
            edit_probe = (
                edit_report.probes[0] if edit_report.probes else {}
            )
            edited = bool(
                edit_report.success
                and edit_probe.get("present")
                and "pathError" not in edit_probe
                and _semantic_scalar_equal(
                    edit_probe.get("pathValue"),
                    _normalize_nested(new_value),
                )
                and edit_report.row_count == baseline_count
            )
            edit_neighbors = keys_in_bucket(source_key, omit=source_key)
            if edited and edit_neighbors:
                baseline_edit_neighbors = self._load_payload(
                    edit.table_name,
                    self.profile.table(edit.table_name).resource_path.read_bytes(),
                    [digest_probe(edit_neighbors)],
                    semantic=False,
                )
                edited = preserved(
                    (
                        baseline_edit_neighbors.probes[0]
                        if baseline_edit_neighbors.probes
                        else {}
                    ),
                    (
                        edit_report.probes[1]
                        if len(edit_report.probes) > 1
                        else {}
                    ),
                    edit_neighbors,
                )
            if edited:
                break
        if not edited and edit_errors:
            raise EncoderVerificationError(edit_errors[-1])

        delete = copy.deepcopy(base_document)
        delete.delete_record(source_key)
        delete_payload = self.compiler.compile(delete, require_verified=False).payload
        delete_neighbors = keys_in_bucket(source_key, omit=source_key)
        delete_report = self._load_payload(
            delete.table_name,
            delete_payload,
            [{"key": source_key}, digest_probe(delete_neighbors)],
            semantic=False,
        )
        baseline_delete_neighbors = self._load_payload(
            delete.table_name,
            self.profile.table(delete.table_name).resource_path.read_bytes(),
            [digest_probe(delete_neighbors)],
            semantic=False,
        )
        delete_probe = delete_report.probes[0] if delete_report.probes else {}
        deleted = bool(
            delete_report.success
            and not delete_probe.get("present", True)
            and preserved(
                (
                    baseline_delete_neighbors.probes[0]
                    if baseline_delete_neighbors.probes
                    else {}
                ),
                (
                    delete_report.probes[1]
                    if len(delete_report.probes) > 1
                    else {}
                ),
                delete_neighbors,
            )
            and (
                baseline_count is None
                or delete_report.row_count == baseline_count - 1
            )
        )
        return {"insert": inserted, "edit": edited, "delete": deleted}
