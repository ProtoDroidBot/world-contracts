from __future__ import annotations

import hashlib
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from elysian_fsd import ownership, transaction
from elysian_fsd.client_merge import (
    ClientMergeReport,
    ClientMergeError,
    ImportedFsdEntry,
    PreparedClientMerge,
    PreparedFsdReviewContext,
    ResourceAssetImport,
    ResourceAssetTransformResult,
    TableMergeReport,
    _allocate_conflicting_id_migrations,
    _aligned_record_transforms,
    _convert_integer_records_from_templates,
    _drop_bit_positions,
    _fixed_float_path_storage,
    _insert_zero_bit_positions,
    _integer_mapping,
    _keyed_mapping,
    _matching_id_value_counts,
    _remap_fsd_references,
    _remap_table_record,
    _resolve_fixed_record_transform,
    _semantic_conversion_records,
    _root_id_migrations,
    _shared_scalar_comparison,
    _shrinking_record_transforms,
    _validate_stored_id_migrations,
    _verification_expected_records,
    _widening_record_transforms,
    _verification_keys,
    _validate_resource_asset_plan,
    _validate_native_candidate,
    _unavoidable_native_conversion_work,
    classify_tables,
    classify_resource_assets,
    finalize_deferred_resource_operations,
    load_prepared_fsd_review,
    normalize_fsd_id_migrations,
    prepare_client_merge,
    revise_prepared_fsd_rows,
)
from elysian_fsd.client_manifest import manifest_file_digest, resource_index_digest
from elysian_fsd.models import (
    CompatibilityState,
    FsdChangeSet,
    FsdDocument,
)
from elysian_fsd.schema import infer_table_schema
from elysian_fsd.semantic_conversion import SemanticConversionError
from elysian_fsd.resource_index import ResourceIndex, ResourceRecord
from elysian_fsd.deployment import (
    FsdDeploymentBlocked,
    apply_prepared_fsd_bundle,
    rollback_active_fsd_bundle,
)


def table(name: str, fingerprint: str, *, loader: bool = True):
    return SimpleNamespace(
        name=name,
        logical_path=f"res:/staticdata/{name}.fsdbinary",
        schema_fingerprint=fingerprint,
        loader_module=f"{name}Loader" if loader else None,
    )


def profile(*tables):
    values = {item.name: item for item in tables}

    def find(name):
        normalized = name.casefold()
        for item in values.values():
            if normalized in {item.name.casefold(), item.logical_path.casefold()}:
                return item
        raise KeyError(name)

    return SimpleNamespace(tables=values, table=find)


def optimized_payload(records: list[bytes]) -> bytes:
    body = bytearray(struct.pack("<QQQ", 24, len(records), 1))
    body.extend(struct.pack("<Q", 40))
    body.extend(struct.pack("<Q", len(records)))
    for record in records:
        body.extend(record)
    return bytes(bytes(range(16)) + bytes(8) + struct.pack("<Q", len(body)) + body)


def resource(logical: str, hashed: str, payload: bytes) -> ResourceRecord:
    return ResourceRecord(
        logical,
        hashed,
        hashlib.md5(payload).hexdigest(),
        len(payload),
        max(1, len(payload) // 2),
    )


def write_index(root: Path, records: list[ResourceRecord]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "ResFiles").mkdir()
    rendered = "\n".join(item.render() for item in records) + "\n"
    index_payload = rendered.encode("utf-8")
    (root / "resfileindex.txt").write_bytes(index_payload)
    (root / "resfileindex_prefetch.txt").write_text(rendered, "utf-8")
    entries = (
        (b"app:\\resfileindex.txt", hashlib.sha256(index_payload).digest()),
        (b"root:\\code.ccp", bytes(32)),
    )
    manifest = bytearray(struct.pack("<II", 4, len(entries)))
    for name, digest in entries:
        manifest.extend(struct.pack("<II", 0, len(name)))
        manifest.extend(name)
        manifest.extend(struct.pack("<I", len(digest)))
        manifest.extend(digest)
    manifest.extend(b"signed-trailer")
    (root / "manifest.dat").write_bytes(manifest)


def write_resource(root: Path, record: ResourceRecord, payload: bytes) -> None:
    path = root / "ResFiles" / Path(record.hashed_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def asset_profile(root: Path, build: int):
    return SimpleNamespace(
        build=build,
        app_name="frontier",
        tq_root=root,
        resfiles_root=root / "ResFiles",
        resource_index_path=root / "resfileindex.txt",
        compatibility=CompatibilityState.SUPPORTED,
        diagnostics=[],
        tables={},
    )


class ClientMergeClassificationTests(unittest.TestCase):
    def test_fsd_id_migrations_are_table_scoped_and_collision_free(self) -> None:
        self.assertEqual(
            normalize_fsd_id_migrations(
                {
                    "Types": {10: 900000},
                    "localization": {20: 990000},
                }
            ),
            {
                "types": {10: 900000},
                "localization": {20: 990000},
            },
        )
        with self.assertRaisesRegex(ClientMergeError, "must be unique"):
            normalize_fsd_id_migrations(
                {"types": {10: 900000, 11: 900000}}
            )
        with self.assertRaisesRegex(ClientMergeError, "must differ"):
            normalize_fsd_id_migrations({"types": {10: 10}})
        with self.assertRaisesRegex(ClientMergeError, "positive 32-bit"):
            normalize_fsd_id_migrations({"types": {0: 900000}})

    def test_stored_fsd_ids_must_be_absent_from_both_clients(self) -> None:
        _validate_stored_id_migrations(
            "types", {1, 2}, {1, 3}, {1: 900000}
        )
        with self.assertRaisesRegex(ClientMergeError, "missing donor"):
            _validate_stored_id_migrations(
                "types", {1, 2}, {1, 3}, {99: 900000}
            )
        with self.assertRaisesRegex(ClientMergeError, "donor types"):
            _validate_stored_id_migrations(
                "types", {1, 2}, {1, 3, 900000}, {1: 900000}
            )
        with self.assertRaisesRegex(ClientMergeError, "target types"):
            _validate_stored_id_migrations(
                "types", {1, 2, 900000}, {1, 3}, {1: 900000}
            )

    def test_conflicting_ids_are_allocated_above_each_table_namespace(self) -> None:
        migrations = _allocate_conflicting_id_migrations(
            {
                "groups": ({1, 2, 10}, {1, 2, 3}),
                "categories": ({4}, {4, 5}),
            },
            {"groups": {1: 20}},
        )

        self.assertEqual(migrations["groups"], {1: 20, 2: 21})
        self.assertEqual(migrations["categories"], {4: 6})

    def test_aligned_conflict_migrates_the_owning_type_id_once(self) -> None:
        migrations = _allocate_conflicting_id_migrations(
            {
                "types": ({1, 100}, {1, 2}),
                "typedogma": ({2, 200}, {1, 2}),
            }
        )

        self.assertEqual(migrations, {"types": {1: 201, 2: 202}})
        self.assertEqual(
            _root_id_migrations("typedogma", {1, 2}, migrations),
            {1: 201, 2: 202},
        )

    def test_conflicting_sentinel_ids_remain_root_wins(self) -> None:
        migrations = _allocate_conflicting_id_migrations(
            {
                "types": ({0, 1, 100}, {0, 1, 2}),
                "typedogma": ({0, 2, 200}, {0, 1, 2}),
                "categories": ({0, 4}, {0, 4, 5}),
            }
        )

        self.assertEqual(
            migrations,
            {
                "types": {1: 201, 2: 202},
                "categories": {4: 6},
            },
        )

    def test_fsd_reference_rewrite_changes_only_matching_id_namespaces(self) -> None:
        source = {
            "typeID": 10,
            "variationParentTypeID": 10,
            "requiredSkillTypeIDs": {"10": {"level": 3}},
            "nameID": 20,
            "descriptionID": 20,
            "iconID": 10,
            "ordinaryValue": 10,
        }

        migrated = _remap_fsd_references(
            source,
            {
                "types": {10: 900000},
                "localization": {20: 990000},
            },
        )

        self.assertEqual(migrated["typeID"], 900000)
        self.assertEqual(migrated["variationParentTypeID"], 900000)
        self.assertEqual(
            migrated["requiredSkillTypeIDs"], {"900000": {"level": 3}}
        )
        self.assertEqual(migrated["nameID"], 990000)
        self.assertEqual(migrated["descriptionID"], 990000)
        self.assertEqual(migrated["iconID"], 10)
        self.assertEqual(migrated["ordinaryValue"], 10)

    def test_type_id_migration_propagates_to_known_aligned_roots(self) -> None:
        migrations = {"types": {10: 900000, 11: 900001}}
        self.assertEqual(
            _root_id_migrations("typedogma", {10, 99}, migrations),
            {10: 900000},
        )
        self.assertEqual(
            _root_id_migrations("groups", {10, 99}, migrations),
            {},
        )
        self.assertEqual(
            _remap_table_record(
                "requiredskillsfortypes",
                {"10": 3, "12": 2},
                migrations,
            ),
            {"900000": 3, "12": 2},
        )

    def test_known_reference_fields_disambiguate_fsd_namespaces(self) -> None:
        migrated = _remap_table_record(
            "dogmaattributes",
            {"categoryID": 7, "unitID": 7, "iconID": 7},
            {
                "categories": {7: 800001},
                "dogmaattributecategories": {7: 800002},
                "dogmaunits": {7: 800003},
                "iconids": {7: 800004},
            },
        )

        self.assertEqual(
            migrated,
            {"categoryID": 800002, "unitID": 800003, "iconID": 800004},
        )

    def test_fingerprint_mismatches_are_conversion_candidates(self) -> None:
        root = profile(
            table("types", "aa"),
            table("groups", "bb"),
            table("missing", "cc"),
            table("loaderless", "dd", loader=False),
        )
        source = profile(
            table("types", "aa"),
            table("groups", "changed"),
            table("loaderless", "dd"),
        )
        candidates, reports = classify_tables(root, source)
        self.assertEqual(
            [left.name for left, _ in candidates], ["groups", "types"]
        )
        self.assertEqual(
            {item.name: item.state for item in reports},
            {
                "loaderless": "missing-loader",
                "missing": "missing-source",
            },
        )

    def test_explicit_table_selection_is_enforced(self) -> None:
        root = profile(table("types", "aa"), table("groups", "bb"))
        source = profile(table("types", "aa"), table("groups", "bb"))
        candidates, reports = classify_tables(root, source, ["groups"])
        self.assertEqual([left.name for left, _ in candidates], ["groups"])
        self.assertEqual(reports, [])
        with self.assertRaisesRegex(ClientMergeError, "no FSD table"):
            classify_tables(root, source, ["unknown"])

    def test_merge_roots_must_be_integer_keyed_mappings(self) -> None:
        self.assertEqual(_integer_mapping({1: {"name": "one"}}, "root"), {1: {"name": "one"}})

    def test_merge_roots_accept_homogeneous_string_keys(self) -> None:
        records = {"effects.JumpOut": {"duration": 1.0}}
        self.assertIs(_keyed_mapping(records, "root"), records)
        with self.assertRaisesRegex(Exception, "consistently integer- or string-keyed"):
            _keyed_mapping({1: {}, "effects.JumpOut": {}}, "root")

    def test_large_stride_mismatch_keeps_bounded_layout_probe(self) -> None:
        fixed = SimpleNamespace(
            target_stride=8,
            source_stride=8,
            description="test transform",
            apply=lambda key, value: value,
        )
        with (
            mock.patch(
                "elysian_fsd.client_merge.infer_root_layout",
                return_value=SimpleNamespace(stride=8),
            ),
            mock.patch(
                "elysian_fsd.client_merge._aligned_record_transforms",
                return_value=(fixed,),
            ),
            mock.patch(
                "elysian_fsd.client_merge._shrinking_record_transforms",
                return_value=(),
            ),
            mock.patch(
                "elysian_fsd.client_merge.transplant_integer_records",
                return_value=SimpleNamespace(payload=b"candidate"),
            ),
            mock.patch(
                "elysian_fsd.client_merge._write_staged",
                return_value=Path("candidate.fsdbinary"),
            ),
            mock.patch(
                "elysian_fsd.client_merge._validate_native_merge",
                return_value=16,
            ) as validate,
        ):
            result, samples = _resolve_fixed_record_transform(
                mock.sentinel.host,
                "large",
                b"root",
                b"source",
                {},
                {},
                tuple(range(1_000)),
                Path("."),
            )

        self.assertIs(result, fixed)
        self.assertEqual(samples, 16)
        self.assertEqual(len(validate.call_args.args[4]), 16)

    def test_large_payload_uses_learned_alignment_before_semantic_fallback(
        self,
    ) -> None:
        aligned = SimpleNamespace(
            target_stride=16,
            source_stride=8,
            description="learned alignment",
            apply=lambda key, value: value,
        )
        heuristic = SimpleNamespace(
            target_stride=16,
            source_stride=8,
            description="heuristic guess",
            apply=lambda key, value: value,
        )
        progress: list[str] = []
        with (
            mock.patch(
                "elysian_fsd.client_merge.LARGE_FIXED_LAYOUT_PROBE_BYTES",
                1,
            ),
            mock.patch(
                "elysian_fsd.client_merge.infer_root_layout",
                side_effect=(
                    SimpleNamespace(stride=16),
                    SimpleNamespace(stride=8),
                ),
            ),
            mock.patch(
                "elysian_fsd.client_merge._aligned_record_transforms",
                return_value=(aligned,),
            ),
            mock.patch(
                "elysian_fsd.client_merge._widening_record_transforms",
                return_value=(heuristic,),
            ),
            mock.patch(
                "elysian_fsd.client_merge.transplant_integer_records",
                return_value=SimpleNamespace(payload=b"candidate"),
            ) as transplant,
            mock.patch(
                "elysian_fsd.client_merge._write_staged",
                return_value=Path("candidate.fsdbinary"),
            ),
            mock.patch(
                "elysian_fsd.client_merge._validate_native_merge",
                side_effect=ClientMergeError("rejected"),
            ) as validate,
        ):
            with self.assertRaisesRegex(
                SemanticConversionError,
                "destination fixed-record layout could not be resolved",
            ):
                _resolve_fixed_record_transform(
                    mock.sentinel.host,
                    "large",
                    b"root",
                    b"source",
                    {},
                    {},
                    (1,),
                    Path("."),
                    progress=progress.append,
                )

        self.assertEqual(validate.call_count, 1)
        self.assertIs(transplant.call_args.kwargs["record_transform"], aligned.apply)
        self.assertTrue(any("testing 1 ranked" in message for message in progress))

    def test_semantic_conversion_keeps_shared_rows_and_remapped_inserts(self) -> None:
        root = {1: {"layout": "target"}, 2: {"layout": "target"}}
        source = {
            1: {"layout": "source"},
            3: {"value": "unmapped-source-only"},
        }
        expected = {30: {"value": "remapped-source-only"}}
        self.assertEqual(
            _semantic_conversion_records(root, source, expected),
            {
                1: {"layout": "source"},
                30: {"value": "remapped-source-only"},
            },
        )

    def test_matching_id_value_comparison_is_optional(self) -> None:
        root = {1: {"value": "same"}, 2: {"value": "target"}, 4: {}}
        source = {1: {"value": "same"}, 2: {"value": "donor"}, 3: {}}

        self.assertEqual(_matching_id_value_counts(root, source, False), (0, 0, 0))
        self.assertEqual(_matching_id_value_counts(root, source, True), (2, 1, 1))
        expected = {3: {"value": "imported"}}
        self.assertIsNone(_verification_expected_records(expected, False))
        self.assertIs(_verification_expected_records(expected, True), expected)
        self.assertIs(
            _verification_expected_records(expected, False, required=True),
            expected,
        )

        report = ClientMergeReport(
            1,
            "root",
            "D:/root",
            2,
            "source",
            "D:/source",
            tables=[
                TableMergeReport(
                    "types",
                    "res:/staticdata/types.fsdbinary",
                    "fingerprint",
                    "merged",
                    matching_id_compared_rows=2,
                    matching_id_equal_rows=1,
                    matching_id_different_rows=1,
                )
            ],
            compare_matching_values=True,
        ).to_dict()
        self.assertFalse(report["migrateConflictingIds"])
        self.assertTrue(report["compareMatchingValues"])
        self.assertEqual(report["summary"]["matchingIdValuesCompared"], 2)
        self.assertEqual(report["summary"]["matchingIdValuesEqual"], 1)
        self.assertEqual(report["summary"]["matchingIdValuesDifferent"], 1)

    def test_fixed_float64_path_is_learned_from_shared_rows(self) -> None:
        records = {1: {"price": 1.25}, 2: {"price": 2.5}, 3: {"price": 9.75}}
        payload = optimized_payload(
            [
                struct.pack("<IIdQ", key, 0, value["price"], 0)
                for key, value in records.items()
            ]
        )
        self.assertEqual(
            _fixed_float_path_storage(payload, 24, records, ("price",)),
            (8, 8),
        )
        with self.assertRaisesRegex(Exception, "not a keyed mapping"):
            _integer_mapping([], "source")
        with self.assertRaisesRegex(Exception, "not integer-keyed"):
            _integer_mapping({"one": 1}, "source")

    def test_verification_sample_is_bounded_and_keeps_endpoints(self) -> None:
        keys = tuple(range(10_000))
        samples = _verification_keys(keys, 128)
        self.assertEqual(len(samples), 128)
        self.assertEqual((samples[0], samples[-1]), (0, 9_999))
        self.assertEqual(_verification_keys((1, 2, 3)), (1, 2, 3))

    def test_rebased_semantic_check_accepts_loader_mapping_tokens(self) -> None:
        compared, mismatched = _shared_scalar_comparison(
            {"name": "old ship", "nested": {"7": 42}, "legacy": 9},
            {"name": "old ship", "nested": {"i:7": 42}, "newField": True},
        )
        self.assertEqual((compared, mismatched), (2, 0))

        compared, mismatched = _shared_scalar_comparison(
            {"name": "expected"}, {"name": "wrong"}
        )
        self.assertEqual((compared, mismatched), (1, 1))

    def test_matching_empty_containers_are_comparable_structure(self) -> None:
        compared, mismatched = _shared_scalar_comparison(
            {"attributes": [], "effects": {}},
            {"attributes": [], "effects": {}},
        )

        self.assertEqual((compared, mismatched), (2, 0))
        self.assertEqual(_shared_scalar_comparison([], [1]), (0, 0))

    def test_nonadjacent_removed_fields_and_presence_bits_are_projected(self) -> None:
        source_records = []
        target_records = []
        masks = (
            1 << 34,
            1 << 40,
            (1 << 35) | (1 << 41),
            (1 << 34) | (1 << 36) | (1 << 40) | (1 << 42),
        )
        for key, mask in enumerate(masks, 1):
            source_records.append(
                struct.pack(
                    "<IIIIIIQ",
                    key,
                    0,
                    100 + key,
                    900 + key,
                    200 + key,
                    800 + key,
                    mask,
                )
            )
            target_records.append(
                struct.pack(
                    "<IIIIQ",
                    key,
                    0,
                    100 + key,
                    200 + key,
                    _drop_bit_positions(mask, (34, 40)),
                )
            )

        records = {key: {} for key in range(1, len(masks) + 1)}
        transforms = _shrinking_record_transforms(
            optimized_payload(target_records),
            optimized_payload(source_records),
            records,
            records,
        )

        self.assertTrue(transforms)
        self.assertIn("offsets [12, 20]", transforms[0].description)
        self.assertIn("bits [34, 40]", transforms[0].description)
        self.assertEqual(transforms[0].apply(1, source_records[0]), target_records[0])

    def test_nonadjacent_destination_fields_and_presence_bits_are_inserted(self) -> None:
        source_records = []
        target_records = []
        # Give every occupied source bit a distinct shared-row signature. The
        # final two bits stay unused because expanding two positions cannot
        # preserve values that would be shifted past the 64-bit mask.
        source_masks = tuple(1 << bit for bit in range(62))
        for key, mask in enumerate(source_masks, 1):
            source_records.append(
                struct.pack(
                    "<IIIIQ",
                    key,
                    0,
                    100 + key,
                    200 + key,
                    mask,
                )
            )
            target_records.append(
                struct.pack(
                    "<IIIIIIQ",
                    key,
                    0,
                    100 + key,
                    0,
                    200 + key,
                    0,
                    _insert_zero_bit_positions(mask, (34, 40)),
                )
            )

        records = {key: {} for key in range(1, len(source_masks) + 1)}
        transforms = _widening_record_transforms(
            optimized_payload(target_records),
            optimized_payload(source_records),
            records,
            records,
        )

        self.assertTrue(transforms)
        self.assertIn("offsets [12, 20]", transforms[0].description)
        self.assertIn("bits [34, 40]", transforms[0].description)
        self.assertEqual(transforms[0].apply(1, source_records[0]), target_records[0])

    def test_large_widening_search_is_bounded(self) -> None:
        source_records = []
        target_records = []
        inserted_offsets = {16, 64, 256, 512, 768, 1088}
        for key in range(1, 9):
            source_chunks = [key, 0] + [index * 100 + key for index in range(272)]
            target_chunks = []
            source_index = 0
            for offset in range(0, 1120, 4):
                if offset in inserted_offsets:
                    target_chunks.append(0)
                else:
                    target_chunks.append(source_chunks[source_index])
                    source_index += 1
            source_records.append(struct.pack("<" + "I" * 274, *source_chunks) + struct.pack("<Q", 0))
            target_records.append(struct.pack("<" + "I" * 280, *target_chunks) + struct.pack("<Q", 0))

        records = {key: {} for key in range(1, 9)}
        transforms = _widening_record_transforms(
            optimized_payload(target_records),
            optimized_payload(source_records),
            records,
            records,
        )

        self.assertTrue(transforms)
        self.assertEqual(transforms[0].apply(1, source_records[0]), target_records[0])

    def test_mixed_destination_additions_and_source_removals_are_aligned(self) -> None:
        source_records = []
        target_records = []
        for key in range(1, 65):
            first = key if key % 2 else 0
            removed = key * 10 if key % 3 else 0
            second = key * 100 if key % 5 else 0
            third = key * 1_000 if key % 7 else 0
            source_records.append(
                struct.pack("<IIIIIIQ", key, 0, first, removed, second, third, 0)
            )
            target_records.append(
                struct.pack(
                    "<IIIIIIIQ", key, 0, first, second, 0, third, 0, 0
                )
            )

        records = {key: {} for key in range(1, 65)}
        transforms = _aligned_record_transforms(
            optimized_payload(target_records),
            optimized_payload(source_records),
            records,
            records,
        )

        self.assertTrue(transforms)
        self.assertEqual(transforms[0].apply(1, source_records[0]), target_records[0])
        self.assertIn("insert absent destination slots", transforms[0].description)
        self.assertIn("drop source-only slots", transforms[0].description)


class DestinationTemplatePlanningTests(unittest.TestCase):
    def test_counts_string_updates_as_unavoidable_native_work(self) -> None:
        plans = (
            SimpleNamespace(updates=((('effectID',), 10), (('effectName',), 'old')),),
            SimpleNamespace(updates=((('effectID',), 11),)),
        )

        self.assertEqual(_unavoidable_native_conversion_work(plans), (1, 3))

    def test_over_limit_string_work_fails_before_recipe_learning(self) -> None:
        plans = tuple(
            SimpleNamespace(updates=((('effectName',), f'effect-{key}'),))
            for key in range(257)
        )
        with (
            mock.patch(
                "elysian_fsd.client_merge.infer_root_layout",
                return_value=SimpleNamespace(stride=128, key_kind="integer"),
            ),
            mock.patch(
                "elysian_fsd.client_merge._fixed_uint32_path_offset",
                side_effect=AssertionError("recipe learning must not run"),
            ),
            self.assertRaisesRegex(
                SemanticConversionError,
                "514 mutation.*string, container, or unsupported scalar",
            ),
        ):
            _convert_integer_records_from_templates(
                SimpleNamespace(),
                SimpleNamespace(name="dogmaeffects"),
                b"payload",
                {},
                {},
                plans,
                source_payload=None,
                root_export=Path("unused"),
                host=SimpleNamespace(),
            )


class ClientMergeProgressTests(unittest.TestCase):
    def test_native_exports_forward_incremental_target_and_source_progress(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "root"
            source = base / "source"
            write_index(root, [])
            write_index(source, [])

            def merge_profile(path: Path, build: int):
                tables = {
                    name: SimpleNamespace(
                        name=name,
                        logical_path=f"res:/staticdata/{name}.fsdbinary",
                        schema_fingerprint="same",
                        loader_module=f"{name}Loader",
                    )
                    for name in ("one", "two")
                }
                return SimpleNamespace(
                    build=build,
                    app_name="frontier",
                    tq_root=path,
                    compatibility=CompatibilityState.SUPPORTED,
                    diagnostics=[],
                    tables=tables,
                    table=lambda name: tables[name],
                )

            def fake_export(_profile, names, **kwargs):
                names = list(names)
                callback = kwargs["progress"]
                for position, name in enumerate(names, 1):
                    callback(position, len(names), name)

            class StopAfterExports(Exception):
                pass

            events = []
            with (
                mock.patch(
                    "elysian_fsd.client_merge.export_client_tables",
                    side_effect=fake_export,
                ),
                mock.patch(
                    "elysian_fsd.client_merge.NativeLoaderHost",
                    side_effect=StopAfterExports,
                ),
                self.assertRaises(StopAfterExports),
            ):
                prepare_client_merge(
                    merge_profile(root, 1),
                    merge_profile(source, 2),
                    base / "bundle",
                    progress_detail=lambda phase, current, total: events.append(
                        (phase, current, total)
                    ),
                )

            self.assertEqual(
                events,
                [
                    ("Exporting target FSD", 0, 2),
                    ("Exporting target FSD", 1, 2),
                    ("Exporting target FSD", 2, 2),
                    ("Exporting target FSD", 2, 2),
                    ("Exporting source FSD", 0, 2),
                    ("Exporting source FSD", 1, 2),
                    ("Exporting source FSD", 2, 2),
                    ("Exporting source FSD", 2, 2),
                ],
            )


class NativeCandidateValidationTests(unittest.TestCase):
    def test_probe_failure_skips_full_native_export(self) -> None:
        with (
            mock.patch(
                "elysian_fsd.client_merge._validate_native_merge",
                side_effect=ClientMergeError("sample rejected"),
            ),
            mock.patch(
                "elysian_fsd.client_merge._validate_native_export"
            ) as full_export,
            self.assertRaisesRegex(ClientMergeError, "sample rejected"),
        ):
            _validate_native_candidate(
                mock.sentinel.host,
                mock.sentinel.profile,
                "typedogma",
                Path("candidate.fsdbinary"),
                10,
                (5,),
                work=Path("work"),
            )

        full_export.assert_not_called()

    def test_full_export_remains_mandatory_after_probe_success(self) -> None:
        events = []
        with (
            mock.patch(
                "elysian_fsd.client_merge._validate_native_merge",
                side_effect=lambda *args, **kwargs: events.append("probe"),
            ),
            mock.patch(
                "elysian_fsd.client_merge._validate_native_export",
                side_effect=lambda *args, **kwargs: (
                    events.append("full-export") or 7
                ),
            ),
        ):
            result = _validate_native_candidate(
                mock.sentinel.host,
                mock.sentinel.profile,
                "typedogma",
                Path("candidate.fsdbinary"),
                10,
                (5,),
                work=Path("work"),
            )

        self.assertEqual(result, 7)
        self.assertEqual(events, ["probe", "full-export"])


class ResourceAssetMergeTests(unittest.TestCase):
    def test_deferred_transform_can_replace_existing_resource_without_asset_candidates(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "root"
            source = base / "source"
            logical = "res:/localizationfsd/localization_fsd_en-us.pickle"
            target_payload = b"target localization"
            source_payload = b"source localization"
            compiled_payload = b"target plus donor localization"
            target_record = resource(logical, "aa/original", target_payload)
            source_record = resource(logical, "bb/source", source_payload)
            compiled_record = resource(logical, "aa/compiled", compiled_payload)
            write_index(root, [target_record])
            write_index(source, [source_record])
            write_resource(root, target_record, target_payload)
            write_resource(source, source_record, source_payload)
            compiled_path = base / "compiled.pickle"
            compiled_path.write_bytes(compiled_payload)
            transform_calls = []

            def transform(
                _root_index,
                _source_index,
                _destination,
                assets,
                _progress,
                _progress_detail,
            ):
                transform_calls.append(tuple(assets))
                return ResourceAssetTransformResult(
                    {
                        logical: ResourceAssetImport(
                            compiled_record,
                            compiled_path,
                            hashlib.sha256(compiled_payload).hexdigest(),
                        )
                    },
                    {"enabled": False, "status": "disabled"},
                    localization_merge={
                        "enabled": True,
                        "status": "merged",
                        "addedEntries": 1,
                        "languages": {"en-us": {"added": 1}},
                    },
                )

            prepared = prepare_client_merge(
                asset_profile(root, 1),
                asset_profile(source, 2),
                base / "bundle",
                table_names=(),
                server_root=base / "server",
                resource_transform=transform,
                localization_transform=True,
                defer_resource_operations=True,
            )

            self.assertTrue(prepared.can_apply)
            self.assertIsNone(prepared.bundle)
            self.assertEqual(transform_calls, [])
            self.assertEqual(
                prepared.report.localization_merge["status"],
                "deferred-to-apply",
            )

            finalize_deferred_resource_operations(prepared)

            self.assertEqual(transform_calls, [()])
            self.assertIsNotNone(prepared.bundle)
            self.assertEqual(
                prepared.report.localization_merge["status"], "merged"
            )
            staged_index = next(
                artifact.staged_path
                for artifact in prepared.bundle.artifacts
                if artifact.index_file
                and artifact.target_path.name == "resfileindex.txt"
            )
            self.assertIn(compiled_record.render(), staged_index.read_text("utf-8"))

    def test_resource_copy_transform_and_black_work_are_deferred_until_apply(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "root"
            source = base / "source"
            imported = resource(
                "res:/incoming/ship.black", "aa/source-object", b"source object"
            )
            write_index(root, [])
            write_index(source, [imported])
            write_resource(source, imported, b"source object")
            transform_calls = []

            def transform(
                _root_index,
                _source_index,
                _destination,
                assets,
                _progress,
                _progress_detail,
            ):
                transform_calls.append(tuple(assets))
                return ResourceAssetTransformResult(
                    assets,
                    {"enabled": True, "status": "not-required"},
                )

            stage_progress = []
            prepared = prepare_client_merge(
                asset_profile(root, 1),
                asset_profile(source, 2),
                base / "bundle",
                table_names=(),
                server_root=base / "server",
                resource_transform=transform,
                defer_resource_operations=True,
                progress_detail=lambda phase, current, total: stage_progress.append(
                    (phase, current, total)
                ),
            )

            self.assertTrue(prepared.can_apply)
            self.assertIsNone(prepared.bundle)
            self.assertEqual(transform_calls, [])
            self.assertEqual(prepared.report.resource_assets.imported_assets, 0)
            self.assertEqual(
                prepared.report.geometry_conversion["status"], "deferred-to-apply"
            )
            self.assertFalse(
                any(phase == "Copying resource cache" for phase, *_ in stage_progress)
            )
            self.assertFalse((base / "bundle" / "client" / "ResFiles").exists())

            apply_progress = []
            finalize_deferred_resource_operations(
                prepared,
                progress_detail=lambda phase, current, total: apply_progress.append(
                    (phase, current, total)
                ),
            )

            self.assertIsNotNone(prepared.bundle)
            self.assertIsNone(prepared.deferred_resources)
            self.assertEqual(transform_calls, [(imported.logical_path,)])
            self.assertIn(("Verifying resource cache", 1, 1), apply_progress)
            self.assertIn(("Copying resource cache", 1, 1), apply_progress)
            artifact = next(
                item
                for item in prepared.bundle.artifacts
                if item.logical_name == f"client-resource:{imported.logical_path}"
            )
            self.assertEqual(artifact.staged_path.read_bytes(), b"source object")

    def test_classification_preserves_collisions_and_deduplicates_content(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "root"
            source = base / "source"
            same = resource("res:/same.red", "aa/same", b"same")
            root_conflict = resource("res:/conflict.red", "bb/root", b"root")
            source_conflict = resource("res:/conflict.red", "bb/source", b"source")
            new = resource("res:/new.red", "cc/new", b"new")
            target_hash_duplicate = resource(
                "res:/same-hash-new-path.red", "cc/same", b"different payload"
            )
            source_hash_duplicate = resource(
                "res:/new-alias.red", "dd/new", b"new"
            )
            md5_only_duplicate = resource(
                "res:/same-md5-different-hash.red", "ee/different", b"same"
            )
            target_filename = resource(
                "res:/target/shared-name.red", "ff/target-name", b"target name"
            )
            source_filename = resource(
                "res:/source/shared-name.red", "gg/source-name", b"source name"
            )
            source_filename_duplicate = resource(
                "res:/other/new.red", "ii/unique-second", b"other new"
            )
            missing = resource("res:/not-cached.red", "dd/missing", b"missing")
            fsd = resource(
                "res:/staticdata/types.fsdbinary", "ee/types", b"fsd"
            )
            legacy_fsd = resource(
                "res:/legacy/legacy-types.fsdbinary", "hh/legacy-types", b"legacy fsd"
            )
            write_index(root, [same, root_conflict, target_filename])
            write_index(
                source,
                [
                    same,
                    source_conflict,
                    new,
                    target_hash_duplicate,
                    source_hash_duplicate,
                    md5_only_duplicate,
                    source_filename,
                    source_filename_duplicate,
                    missing,
                    fsd,
                    legacy_fsd,
                ],
            )
            write_resource(root, same, b"same")
            write_resource(root, root_conflict, b"root")
            write_resource(root, target_filename, b"target name")
            write_resource(source, same, b"same")
            write_resource(source, source_conflict, b"source")
            write_resource(source, new, b"new")
            write_resource(source, target_hash_duplicate, b"different payload")
            write_resource(source, source_hash_duplicate, b"new")
            write_resource(source, md5_only_duplicate, b"same")
            write_resource(source, source_filename, b"source name")
            write_resource(source, source_filename_duplicate, b"other new")
            write_resource(source, fsd, b"fsd")
            write_resource(source, legacy_fsd, b"legacy fsd")

            candidates, report = classify_resource_assets(
                ResourceIndex.load(root), ResourceIndex.load(source)
            )

            self.assertEqual(
                [item.logical_path for item in candidates],
                ["res:/new.red", "res:/same-md5-different-hash.red"],
            )
            self.assertEqual(report.source_assets, 9)
            self.assertEqual(report.importable_assets, 2)
            self.assertEqual(report.existing_assets, 2)
            self.assertEqual(report.identical_assets, 1)
            self.assertEqual(report.conflicting_assets, 1)
            self.assertEqual(report.matching_filename_assets, 1)
            self.assertEqual(report.to_dict()["matchingFilenameAssets"], 1)
            self.assertEqual(report.duplicate_filename_assets, 1)
            self.assertEqual(report.to_dict()["duplicateFilenameAssets"], 1)
            self.assertEqual(report.duplicate_content_assets, 2)
            self.assertEqual(report.to_dict()["duplicateContentAssets"], 2)
            self.assertEqual(report.unavailable_assets, 1)

    def test_transformed_plan_rejects_duplicate_logical_filenames(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            (root / "ResFiles").mkdir(parents=True)
            index = ResourceIndex(root, root, [])
            first = root / "first"
            second = root / "second"
            first.write_bytes(b"first")
            second.write_bytes(b"second")
            assets = {
                "res:/one/shared.red": ResourceAssetImport(
                    resource("res:/one/shared.red", "aa/first_hash", b"first"),
                    first,
                    hashlib.sha256(b"first").hexdigest(),
                ),
                "res:/two/shared.red": ResourceAssetImport(
                    resource("res:/two/shared.red", "bb/second_hash", b"second"),
                    second,
                    hashlib.sha256(b"second").hexdigest(),
                ),
            }

            with self.assertRaisesRegex(
                ClientMergeError, "duplicate planned filename"
            ):
                _validate_resource_asset_plan(index, assets)

    def test_transform_replacement_mode_keeps_unrelated_filename_guard(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            (root / "ResFiles").mkdir(parents=True)
            existing = resource(
                "res:/target/shared.red", "aa/target_hash", b"target"
            )
            index = ResourceIndex(root, root, [existing])
            source = root / "replacement"
            source.write_bytes(b"replacement")
            assets = {
                "res:/new/shared.red": ResourceAssetImport(
                    resource(
                        "res:/new/shared.red",
                        "bb/replacement_hash",
                        b"replacement",
                    ),
                    source,
                    hashlib.sha256(b"replacement").hexdigest(),
                )
            }

            with self.assertRaisesRegex(
                ClientMergeError, "filename already present in the target"
            ):
                _validate_resource_asset_plan(
                    index,
                    assets,
                    allow_existing_logical_replacements=True,
                )

    def test_existing_target_cmf_makes_source_gr2_nonconvertible(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "root"
            source = base / "source"
            existing_cmf = resource(
                "res:/geometry/ship.cmf", "aa/target-ship", b"target cmf"
            )
            source_gr2 = resource(
                "res:/geometry/ship.gr2", "bb/source-ship", b"source gr2"
            )
            write_index(root, [existing_cmf])
            write_index(source, [source_gr2])
            write_resource(root, existing_cmf, b"target cmf")
            write_resource(source, source_gr2, b"source gr2")

            candidates, report = classify_resource_assets(
                ResourceIndex.load(root), ResourceIndex.load(source)
            )

            self.assertEqual(
                [item.logical_path for item in candidates],
                ["res:/geometry/ship.gr2"],
            )
            self.assertEqual(report.importable_assets, 1)
            self.assertEqual(report.convertible_geometry_assets, 0)

    def test_asset_only_bundle_relocates_physical_collision(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "root"
            source = base / "source"
            target_record = resource(
                "res:/target.red", "aa/target-content", b"target"
            )
            logical_conflict = resource(
                "res:/keep-target.red", "bb/target", b"target logical"
            )
            source_conflict = resource(
                "res:/keep-target.red", "bb/source", b"source logical"
            )
            imported = resource("res:/import.red", "aa/shared", b"source asset")
            write_index(root, [target_record, logical_conflict])
            write_index(source, [source_conflict, imported])
            write_resource(root, target_record, b"target")
            write_resource(root, logical_conflict, b"target logical")
            orphan_collision = root / "ResFiles" / "aa" / "shared"
            orphan_collision.write_bytes(b"target")
            write_resource(source, source_conflict, b"source logical")
            write_resource(source, imported, b"source asset")

            prepare_progress = []
            prepared = prepare_client_merge(
                asset_profile(root, 1),
                asset_profile(source, 2),
                base / "bundle",
                table_names=(),
                server_root=base / "server",
                progress_detail=lambda phase, current, total: prepare_progress.append(
                    (phase, current, total)
                ),
            )

            self.assertIsNotNone(prepared.bundle)
            self.assertEqual(prepared.report.inserted_rows, 0)
            assets = prepared.report.resource_assets
            self.assertEqual(assets.imported_assets, 1)
            self.assertEqual(assets.conflicting_assets, 1)
            self.assertEqual(assets.relocated_assets, 1)
            self.assertIn(("Verifying resource cache", 1, 1), prepare_progress)
            self.assertIn(("Copying resource cache", 1, 1), prepare_progress)
            index_artifact = next(
                item
                for item in prepared.bundle.artifacts
                if item.index_file and item.target_path.name == "resfileindex.txt"
            )
            imported_line = next(
                line
                for line in index_artifact.staged_path.read_text(
                    "utf-8"
                ).splitlines()
                if line.startswith("res:/import.red,")
            )
            staged_record = ResourceRecord.parse(imported_line)
            self.assertNotEqual(staged_record.hashed_path, imported.hashed_path)
            self.assertIn(".import-", staged_record.hashed_path)
            resource_artifact = next(
                item
                for item in prepared.bundle.artifacts
                if item.logical_name == "client-resource:res:/import.red"
            )
            self.assertEqual(resource_artifact.staged_path.read_bytes(), b"source asset")
            self.assertEqual(orphan_collision.read_bytes(), b"target")

            original_index = (root / "resfileindex.txt").read_bytes()
            original_manifest = (root / "manifest.dat").read_bytes()
            manifest_artifact = next(
                item
                for item in prepared.bundle.artifacts
                if item.logical_name == "client-manifest:manifest.dat"
            )
            self.assertEqual(
                resource_index_digest(manifest_artifact.staged_path.read_bytes()),
                hashlib.sha256(index_artifact.staged_path.read_bytes()).hexdigest(),
            )
            runtime = base / "runtime"
            server = base / "server"
            server.mkdir()
            with (
                mock.patch.object(ownership, "SHARED_RUNTIME_ROOT", runtime),
                mock.patch.object(transaction, "SHARED_RUNTIME_ROOT", runtime),
                mock.patch(
                    "elysian_fsd.deployment.running_target_processes",
                    return_value=[],
                ),
            ):
                apply_progress = []
                apply_prepared_fsd_bundle(
                    prepared.bundle,
                    server_root=server,
                    progress_detail=lambda phase, current, total: apply_progress.append(
                        (phase, current, total)
                    ),
                )
                self.assertEqual(apply_progress[0][0:2], ("Applying verified merge", 0))
                self.assertEqual(apply_progress[-1][0], "Applying verified merge")
                self.assertEqual(apply_progress[-1][1], apply_progress[-1][2])
                self.assertTrue(resource_artifact.target_path.is_file())
                self.assertEqual(
                    resource_artifact.target_path.read_bytes(), b"source asset"
                )
                self.assertIn(
                    "res:/import.red,",
                    (root / "resfileindex.txt").read_text("utf-8"),
                )
                self.assertEqual(
                    resource_index_digest((root / "manifest.dat").read_bytes()),
                    hashlib.sha256((root / "resfileindex.txt").read_bytes()).hexdigest(),
                )
                self.assertEqual(
                    orphan_collision.read_bytes(), b"target"
                )

                rollback_active_fsd_bundle(server_root=server)

            self.assertEqual((root / "resfileindex.txt").read_bytes(), original_index)
            self.assertEqual((root / "manifest.dat").read_bytes(), original_manifest)
            self.assertFalse(resource_artifact.target_path.exists())
            self.assertEqual(orphan_collision.read_bytes(), b"target")

    def test_asset_transform_report_and_auxiliary_index_share_the_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "root"
            source = base / "source"
            imported = resource("res:/ship.gr2", "aa/ship", b"source mesh")
            write_index(root, [])
            write_index(source, [imported])
            write_resource(source, imported, b"source mesh")
            graph = root / "resfiledependencies.yaml"
            graph.write_text("{}\n", "utf-8")

            def transform(
                _root_index,
                _source_index,
                _destination,
                assets,
                _progress,
                _progress_detail,
            ):
                return ResourceAssetTransformResult(
                    assets,
                    {
                        "enabled": True,
                        "status": "converted",
                        "mappings": {"res:/ship.gr2": "res:/ship.cmf"},
                        "conversions": [{"source": "res:/ship.gr2"}],
                        "warnings": [],
                    },
                    {graph: b"res:/ship.black:\n- res:/ship.cmf\n"},
                )

            prepared = prepare_client_merge(
                asset_profile(root, 1),
                asset_profile(source, 2),
                base / "bundle",
                table_names=(),
                server_root=base / "server",
                resource_transform=transform,
            )

            self.assertEqual(
                prepared.report.geometry_conversion["status"], "converted"
            )
            self.assertEqual(
                prepared.report.resource_assets.convertible_geometry_assets, 1
            )
            staged_graph = next(
                item
                for item in prepared.bundle.artifacts
                if item.target_path == graph
            )
            self.assertTrue(staged_graph.index_file)
            self.assertEqual(
                staged_graph.staged_path.read_bytes(),
                b"res:/ship.black:\n- res:/ship.cmf\n",
            )

    def test_apply_rejects_primary_index_without_matching_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "root"
            source = base / "source"
            imported = resource("res:/import.red", "aa/import", b"source")
            write_index(root, [])
            write_index(source, [imported])
            write_resource(source, imported, b"source")
            server = base / "server"
            server.mkdir()
            prepared = prepare_client_merge(
                asset_profile(root, 1),
                asset_profile(source, 2),
                base / "bundle",
                table_names=(),
                server_root=server,
            )
            prepared.bundle.artifacts = [
                artifact
                for artifact in prepared.bundle.artifacts
                if artifact.logical_name != "client-manifest:manifest.dat"
            ]

            with self.assertRaisesRegex(
                FsdDeploymentBlocked, "no matching manifest.dat update"
            ):
                apply_prepared_fsd_bundle(prepared.bundle, server_root=server)

    def test_auxiliary_only_merge_can_exclude_resource_assets(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "root"
            source = base / "source"
            imported = resource("res:/not-selected.red", "aa/source", b"source")
            write_index(root, [])
            write_index(source, [imported])
            write_resource(source, imported, b"source")
            code = root / "code.ccp"
            code.write_bytes(b"target code")

            def transform(
                _root_index,
                _source_index,
                _destination,
                assets,
                _progress,
                _progress_detail,
            ):
                self.assertEqual(assets, {})
                return ResourceAssetTransformResult(
                    {},
                    {"enabled": False, "status": "code-only"},
                    {code: b"converted code"},
                )

            prepared = prepare_client_merge(
                asset_profile(root, 1),
                asset_profile(source, 2),
                base / "bundle",
                table_names=(),
                server_root=base / "server",
                resource_transform=transform,
                include_resource_assets=False,
            )

            self.assertEqual(prepared.report.resource_assets.importable_assets, 0)
            self.assertIsNotNone(prepared.bundle)
            self.assertEqual(
                {item.logical_name for item in prepared.bundle.artifacts},
                {"client-index:code.ccp", "client-manifest:manifest.dat"},
            )
            code_artifact = next(
                item
                for item in prepared.bundle.artifacts
                if item.logical_name == "client-index:code.ccp"
            )
            self.assertEqual(
                code_artifact.staged_path.read_bytes(),
                b"converted code",
            )
            manifest_artifact = next(
                item
                for item in prepared.bundle.artifacts
                if item.logical_name == "client-manifest:manifest.dat"
            )
            self.assertEqual(
                manifest_file_digest(
                    manifest_artifact.staged_path.read_bytes(), "root:/code.ccp"
                ),
                hashlib.sha256(b"converted code").hexdigest(),
            )

    def test_asset_transform_can_replace_existing_logical_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "root"
            source = base / "source"
            logical = "res:/dx9/model/spaceobjectfactory/data.black"
            existing = resource(logical, "aa/original_hash", b"target object")
            imported = resource(
                "res:/incoming/object.red", "bb/source_hash", b"source object"
            )
            write_index(root, [existing])
            write_index(source, [imported])
            write_resource(root, existing, b"target object")
            write_resource(source, imported, b"source object")
            rewritten_path = base / "rewritten.black"
            rewritten_payload = b"rewritten object"
            rewritten_path.write_bytes(rewritten_payload)
            rewritten = resource(
                logical, "cc/rewritten_hash", rewritten_payload
            )

            def transform(
                _root_index,
                _source_index,
                _destination,
                assets,
                _progress,
                _progress_detail,
            ):
                self.assertEqual(set(assets), {imported.logical_path})
                return ResourceAssetTransformResult(
                    {
                        logical: ResourceAssetImport(
                            rewritten,
                            rewritten_path,
                            hashlib.sha256(rewritten_payload).hexdigest(),
                        )
                    },
                    {"enabled": True, "status": "converted"},
                )

            prepared = prepare_client_merge(
                asset_profile(root, 1),
                asset_profile(source, 2),
                base / "bundle",
                table_names=(),
                server_root=base / "server",
                resource_transform=transform,
            )

            index_artifact = next(
                item
                for item in prepared.bundle.artifacts
                if item.index_file and item.target_path.name == "resfileindex.txt"
            )
            staged_records = [
                ResourceRecord.parse(line)
                for line in index_artifact.staged_path.read_text("utf-8").splitlines()
            ]
            self.assertEqual(staged_records, [rewritten])
            resource_artifact = next(
                item
                for item in prepared.bundle.artifacts
                if item.logical_name == f"client-resource:{logical}"
            )
            self.assertEqual(
                resource_artifact.staged_path.read_bytes(), rewritten_payload
            )


class PreparedFsdReviewTests(unittest.TestCase):
    def _prepared(self, base: Path):
        root = base / "root"
        source = base / "source"
        root.mkdir()
        source.mkdir()
        root_index = root / "resfileindex.txt"
        source_index = source / "resfileindex.txt"
        root_index.write_text("", "utf-8")
        source_index.write_text("", "utf-8")
        logical = "res:/staticdata/types.fsdbinary"
        original = ResourceRecord(logical, "aa/original", "00" * 16, 4, 4)
        replacement = ResourceRecord(logical, "bb/staged", "11" * 16, 6, 6)
        root_profile = SimpleNamespace(
            build=1,
            resource_index_path=root_index,
            tq_root=root,
        )
        source_profile = SimpleNamespace(
            build=2,
            resource_index_path=source_index,
            tq_root=source,
        )
        replacements = {logical: (replacement, b"staged")}
        context = PreparedFsdReviewContext(
            root_profile=root_profile,
            source_profile=source_profile,
            root_python=None,
            server_root=base / "server",
            root_index_sha256=hashlib.sha256(root_index.read_bytes()).hexdigest(),
            source_index_sha256=hashlib.sha256(source_index.read_bytes()).hexdigest(),
            entries={
                "types": (
                    ImportedFsdEntry("types", logical, 10, 900, True),
                )
            },
            base_replacements=dict(replacements),
            replacements=replacements,
            original_values={"types": {900: {"name": "original"}}},
            source_values={"types": {10: {"name": "donor"}}},
        )
        report = ClientMergeReport(1, "root", str(root), 2, "source", str(source))
        report.fsd_id_migrations = {"types": {10: 900}}
        deferred = SimpleNamespace(replacements=replacements)
        prepared = PreparedClientMerge(
            None,
            report,
            base / "client-merge-report.json",
            deferred,
            context,
        )
        return prepared, original

    def test_review_exposes_source_value_alongside_staged_target(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            prepared, _original = self._prepared(base)
            schema = infer_table_schema([{"name": "staged"}], "types")
            document = FsdDocument(
                "types",
                "res:/staticdata/types.fsdbinary",
                "base",
                schema,
                {900: {"name": "staged"}},
                FsdChangeSet("types", "base"),
            )
            with mock.patch(
                "elysian_fsd.client_merge._load_review_document",
                return_value=(SimpleNamespace(build=1, tables={}), document),
            ):
                review = load_prepared_fsd_review(prepared)

            self.assertEqual(review.records[0].source_value, {"name": "donor"})
            self.assertEqual(review.records[0].original_value, {"name": "staged"})
            self.assertEqual(review.records[0].current_value, {"name": "staged"})

    def test_review_edits_reject_non_imported_stored_keys(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            prepared, _original = self._prepared(Path(temporary))
            with self.assertRaisesRegex(ClientMergeError, "not an imported staged row"):
                revise_prepared_fsd_rows(
                    prepared,
                    {"types": {901: {"name": "not allowed"}}},
                )

    def test_review_edit_recompiles_verifies_and_rebuilds_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            prepared, original = self._prepared(base)
            schema = infer_table_schema([{"name": "original"}], "types")
            schema.metadata["exportPath"] = str(base / "export" / "types.jsonl")
            document = FsdDocument(
                "types",
                "res:/staticdata/types.fsdbinary",
                "base",
                schema,
                {900: {"name": "original"}},
                FsdChangeSet("types", "base"),
            )
            compiled = SimpleNamespace(payload=b"edited-payload")
            native_report = SimpleNamespace(
                success=True,
                row_count=1,
                probes=[{"present": True, "value": {"name": "changed"}}],
                error=None,
            )
            bundle = object()
            fake_index = SimpleNamespace(require=lambda _logical: original)
            with (
                mock.patch(
                    "elysian_fsd.client_merge._load_review_document",
                    return_value=(SimpleNamespace(build=1, tables={}), document),
                ),
                mock.patch("elysian_fsd.client_merge.FsdCompiler") as compiler,
                mock.patch("elysian_fsd.client_merge.NativeLoaderHost") as native,
                mock.patch(
                    "elysian_fsd.client_merge.ResourceIndex.load",
                    return_value=fake_index,
                ),
                mock.patch(
                    "elysian_fsd.client_merge._prepare_bundle",
                    return_value=bundle,
                ),
                mock.patch("elysian_fsd.client_merge.atomic_write_json"),
            ):
                compiler.return_value.compile.return_value = compiled
                native.return_value.verify_table.return_value = native_report
                actual = revise_prepared_fsd_rows(
                    prepared,
                    {"types": {900: {"name": "changed"}}},
                )

            self.assertIs(actual.bundle, bundle)
            self.assertEqual(
                actual.fsd_review.replacements[
                    "res:/staticdata/types.fsdbinary"
                ][1],
                b"edited-payload",
            )
            self.assertIs(
                actual.deferred_resources.replacements,
                actual.fsd_review.replacements,
            )
            self.assertEqual(actual.report.manual_fsd_edits["editedRows"], 1)
            self.assertEqual(
                actual.report.manual_fsd_edits["tables"]["types"]["rows"][0][
                    "storedKey"
                ],
                900,
            )

    def test_review_edit_reapplies_authoritative_migration_references(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            prepared, original = self._prepared(base)
            migrated_value = {
                "name": "original",
                "variationParentTypeID": 900,
            }
            prepared.fsd_review.original_values = {
                "types": {900: migrated_value}
            }
            schema = infer_table_schema([migrated_value], "types")
            schema.metadata["exportPath"] = str(base / "export" / "types.jsonl")
            document = FsdDocument(
                "types",
                "res:/staticdata/types.fsdbinary",
                "base",
                schema,
                {900: dict(migrated_value)},
                FsdChangeSet("types", "base"),
            )
            compiled = SimpleNamespace(payload=b"edited-payload")
            native_report = SimpleNamespace(
                success=True,
                row_count=1,
                probes=[
                    {
                        "present": True,
                        "value": {
                            "name": "changed",
                            "variationParentTypeID": 900,
                        },
                    }
                ],
                error=None,
            )
            fake_index = SimpleNamespace(require=lambda _logical: original)
            with (
                mock.patch(
                    "elysian_fsd.client_merge._load_review_document",
                    return_value=(SimpleNamespace(build=1, tables={}), document),
                ),
                mock.patch("elysian_fsd.client_merge.FsdCompiler") as compiler,
                mock.patch("elysian_fsd.client_merge.NativeLoaderHost") as native,
                mock.patch(
                    "elysian_fsd.client_merge.ResourceIndex.load",
                    return_value=fake_index,
                ),
                mock.patch(
                    "elysian_fsd.client_merge._prepare_bundle",
                    return_value=object(),
                ),
                mock.patch("elysian_fsd.client_merge.atomic_write_json"),
            ):
                compiler.return_value.compile.return_value = compiled
                native.return_value.verify_table.return_value = native_report
                actual = revise_prepared_fsd_rows(
                    prepared,
                    {
                        "types": {
                            900: {
                                "name": "changed",
                                "variationParentTypeID": 10,
                            }
                        }
                    },
                )

            self.assertEqual(
                document.records[900],
                {
                    "name": "changed",
                    "variationParentTypeID": 900,
                },
            )
            self.assertEqual(
                actual.fsd_review.manual_edits["types"][900][
                    "variationParentTypeID"
                ],
                900,
            )


if __name__ == "__main__":
    unittest.main()
