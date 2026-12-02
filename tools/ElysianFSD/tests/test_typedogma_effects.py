from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from elysian_fsd.cfsd_shadow import ShadowContext, finalize_cfsd_payload
from elysian_fsd.general_compiler import (
    GeneralCfsdDocumentEncoder,
    GeneralCompilerError,
)
from elysian_fsd.models import FsdChangeSet, FsdDocument, FsdSchema
from elysian_fsd.root_profile import RootLayout


class TypeDogmaEffectResizeTests(unittest.TestCase):
    def fixture(self):
        old = [
            {"effectID": 12, "isDefault": 0},
            {"effectID": 16, "isDefault": 0},
            {"effectID": 101, "isDefault": 1},
        ]
        # A complete two-bucket optimized root. The second bucket is empty and
        # gives the first bucket a physical graph boundary.
        body = bytearray(120)
        struct.pack_into("<QQQ", body, 0, 24, 1, 2)
        struct.pack_into("<2Q", body, 24, 48, 120)
        struct.pack_into("<Q", body, 40, 1)
        record_offset = 48
        struct.pack_into("<II", body, record_offset, 22782, 0)
        struct.pack_into("<Q", body, record_offset + 8, 80)
        struct.pack_into("<Q", body, 72, 0)
        old_pointer = 88
        struct.pack_into("<Q", body, record_offset + 16, old_pointer)
        struct.pack_into("<Q", body, old_pointer - 8, len(old))
        for index, item in enumerate(old):
            struct.pack_into(
                "<II",
                body,
                old_pointer + index * 8,
                item["effectID"],
                item["isDefault"],
            )
        payload = finalize_cfsd_payload(bytes(32) + body)
        context = ShadowContext(
            22782,
            record_offset,
            record_offset,
            1,
            24,
            record_offset,
            72,
            112,
            72,
            112,
        )
        encoder = GeneralCfsdDocumentEncoder.__new__(
            GeneralCfsdDocumentEncoder
        )
        layout = RootLayout("optimized-dict", "integer", 24, 1, 2)
        return encoder, payload, context, layout, old

    @staticmethod
    def decoded_effects(candidate: bytes, context: ShadowContext):
        body = candidate[32:]
        pointer = struct.unpack_from(
            "<Q", body, context.record_offset + 16
        )[0]
        count = struct.unpack_from("<Q", body, pointer - 8)[0]
        return [
            dict(zip(("effectID", "isDefault"), struct.unpack_from(
                "<II", body, pointer + index * 8
            )))
            for index in range(count)
        ]

    def test_append_rewrites_the_effect_vector_and_checks_native_value(self):
        encoder, source, context, layout, old = self.fixture()
        wanted = [*old, {"effectID": 3001, "isDefault": 0}]

        def probe(_table, candidate, _key, path):
            self.assertEqual(path, ("dogmaEffects",))
            return True, self.decoded_effects(candidate, context), None

        with (
            patch.object(
                encoder, "_private_record", return_value=(source, context)
            ),
            patch.object(encoder, "_probe", side_effect=probe),
        ):
            compiled = encoder._patch_leaf(
                "typedogma",
                source,
                layout,
                22782,
                ("dogmaEffects",),
                old,
                wanted,
                set(),
            )

        self.assertEqual(self.decoded_effects(compiled, context), wanted)

    def test_native_rejection_never_returns_the_candidate(self):
        encoder, source, context, layout, old = self.fixture()
        wanted = [*old, {"effectID": 3001, "isDefault": 0}]
        with (
            patch.object(
                encoder, "_private_record", return_value=(source, context)
            ),
            patch.object(
                encoder, "_probe", return_value=(False, None, "wrong field")
            ),
        ):
            with self.assertRaisesRegex(
                GeneralCompilerError, "no native-verified"
            ):
                encoder._patch_leaf(
                    "typedogma",
                    source,
                    layout,
                    22782,
                    ("dogmaEffects",),
                    old,
                    wanted,
                    set(),
                )

    def test_non_uint32_effect_entry_is_not_encoded(self):
        encoder, source, context, layout, old = self.fixture()
        wanted = [*old, {"effectID": -1, "isDefault": 0}]
        with (
            patch.object(
                encoder, "_private_record", return_value=(source, context)
            ),
            patch.object(
                encoder,
                "_probe",
                side_effect=AssertionError("invalid vector was probed"),
            ),
        ):
            with self.assertRaisesRegex(
                GeneralCompilerError, "no native-verified"
            ):
                encoder._patch_leaf(
                    "typedogma",
                    source,
                    layout,
                    22782,
                    ("dogmaEffects",),
                    old,
                    wanted,
                    set(),
                )

    def test_removal_rewrites_the_attribute_vector(self):
        old = [
            {"attributeID": 1, "value": 5.0},
            {"attributeID": 99, "value": 8.0},
            {"attributeID": 2, "value": 3.0},
        ]
        wanted = [old[0], old[2]]
        body = bytearray(360)
        record_offset = 32
        old_pointer = 304
        struct.pack_into("<Q", body, record_offset + 8, old_pointer)
        struct.pack_into("<Q", body, old_pointer - 8, len(old))
        for index, item in enumerate(old):
            struct.pack_into(
                "<dII",
                body,
                old_pointer + index * 16,
                item["value"],
                item["attributeID"],
                0,
            )
        payload = finalize_cfsd_payload(bytes(32) + body)
        context = ShadowContext(
            22782,
            record_offset,
            record_offset,
            1,
            24,
            record_offset,
            record_offset + 24,
            record_offset + 24,
            record_offset + 24,
            len(body),
        )
        encoder = GeneralCfsdDocumentEncoder.__new__(
            GeneralCfsdDocumentEncoder
        )
        layout = RootLayout("optimized-dict", "integer", 24, 1, 1)

        def decoded_attributes(candidate):
            candidate_body = candidate[32:]
            pointer = struct.unpack_from(
                "<Q", candidate_body, record_offset + 8
            )[0]
            count = struct.unpack_from("<Q", candidate_body, pointer - 8)[0]
            return [
                {
                    "attributeID": struct.unpack_from(
                        "<I", candidate_body, pointer + index * 16 + 8
                    )[0],
                    "value": struct.unpack_from(
                        "<d", candidate_body, pointer + index * 16
                    )[0],
                }
                for index in range(count)
            ]

        def probe(_table, candidate, _key, path):
            self.assertEqual(path, ("dogmaAttributes",))
            return True, decoded_attributes(candidate), None

        with (
            patch.object(
                encoder, "_private_record", return_value=(payload, context)
            ),
            patch.object(encoder, "_probe", side_effect=probe),
        ):
            compiled = encoder._patch_leaf(
                "typedogma",
                payload,
                layout,
                22782,
                ("dogmaAttributes",),
                old,
                wanted,
                set(),
            )

        self.assertEqual(decoded_attributes(compiled), wanted)

    def test_cleanup_compilation_batches_native_verification(self):
        encoder, source, context, layout, old = self.fixture()
        wanted = [old[0], old[2]]
        baseline = FsdDocument(
            "typedogma",
            "res:/staticdata/typedogma.fsdbinary",
            "0" * 64,
            FsdSchema("typedogma"),
            {
                22782: {
                    "dogmaAttributes": [],
                    "dogmaEffects": old,
                }
            },
            FsdChangeSet("typedogma", "0" * 64),
        )
        edited = FsdDocument(
            baseline.table_name,
            baseline.logical_path,
            baseline.source_sha256,
            baseline.schema,
            {
                22782: {
                    "dogmaAttributes": [],
                    "dogmaEffects": old,
                }
            },
            FsdChangeSet("typedogma", "0" * 64),
        )
        edited_record = {
            "dogmaAttributes": [],
            "dogmaEffects": wanted,
        }
        edited.update_value(22782, (), edited_record)

        with tempfile.TemporaryDirectory() as temporary:
            resource = Path(temporary) / "typedogma.fsdbinary"
            resource.write_bytes(source)
            table = SimpleNamespace(resource_path=resource)
            encoder.profile = SimpleNamespace(table=lambda _name: table)
            encoder.documents = SimpleNamespace(load=lambda _name: baseline)
            with (
                patch.object(encoder, "layout", return_value=layout),
                patch.object(
                    encoder,
                    "_private_record",
                    return_value=(source, context),
                ),
                patch.object(
                    encoder,
                    "_probe",
                    side_effect=AssertionError(
                        "per-mutation native probe should be batched"
                    ),
                ),
                patch.object(
                    encoder, "_verify_typedogma_cleanup"
                ) as verify,
            ):
                compiled = encoder.compile(edited, source)

        self.assertNotEqual(compiled, source)
        verify.assert_called_once()
        self.assertEqual(verify.call_args.args[3], (22782,))

    def test_cleanup_rewrites_colliding_records_in_one_bucket_copy(self):
        first_key, second_key = 2, 4
        first_old = [
            {"effectID": 10, "isDefault": 1},
            {"effectID": 99, "isDefault": 0},
        ]
        second_old = [
            {"effectID": 10, "isDefault": 1},
            {"effectID": 98, "isDefault": 0},
        ]
        body = bytearray(168)
        struct.pack_into("<QQQ", body, 0, 24, 2, 2)
        struct.pack_into("<2Q", body, 24, 48, 168)
        struct.pack_into("<Q", body, 40, 2)
        struct.pack_into("<IIQQ", body, 48, first_key, 0, 104, 112)
        struct.pack_into("<IIQQ", body, 72, second_key, 0, 136, 144)
        struct.pack_into("<Q", body, 96, 0)
        struct.pack_into("<Q", body, 104, len(first_old))
        for index, item in enumerate(first_old):
            struct.pack_into(
                "<II",
                body,
                112 + index * 8,
                item["effectID"],
                item["isDefault"],
            )
        struct.pack_into("<Q", body, 128, 0)
        struct.pack_into("<Q", body, 136, len(second_old))
        for index, item in enumerate(second_old):
            struct.pack_into(
                "<II",
                body,
                144 + index * 8,
                item["effectID"],
                item["isDefault"],
            )
        source = finalize_cfsd_payload(bytes(32) + body)
        records = {
            first_key: {
                "dogmaAttributes": [],
                "dogmaEffects": first_old,
            },
            second_key: {
                "dogmaAttributes": [],
                "dogmaEffects": second_old,
            },
        }
        baseline = FsdDocument(
            "typedogma",
            "res:/staticdata/typedogma.fsdbinary",
            "0" * 64,
            FsdSchema("typedogma"),
            records,
            FsdChangeSet("typedogma", "0" * 64),
        )
        edited = FsdDocument(
            baseline.table_name,
            baseline.logical_path,
            baseline.source_sha256,
            baseline.schema,
            {key: dict(value) for key, value in records.items()},
            FsdChangeSet("typedogma", "0" * 64),
        )
        edited.update_value(
            first_key,
            ("dogmaEffects",),
            [first_old[0]],
        )
        edited.update_value(
            second_key,
            ("dogmaEffects",),
            [second_old[0]],
        )
        encoder = GeneralCfsdDocumentEncoder.__new__(
            GeneralCfsdDocumentEncoder
        )
        table = SimpleNamespace(
            resource_path=SimpleNamespace(read_bytes=lambda: source)
        )
        encoder.profile = SimpleNamespace(table=lambda _name: table)
        encoder.documents = SimpleNamespace(load=lambda _name: baseline)
        layout = RootLayout("optimized-dict", "integer", 24, 2, 2)

        with (
            patch.object(encoder, "layout", return_value=layout),
            patch.object(encoder, "_verify_typedogma_cleanup"),
        ):
            compiled = encoder.compile(edited, source)

        compiled_body = compiled[32:]
        root_offset = struct.unpack_from("<Q", compiled_body, 0)[0]
        pointer = struct.unpack_from("<Q", compiled_body, root_offset)[0]
        count = struct.unpack_from("<Q", compiled_body, pointer - 8)[0]
        effects_by_key = {}
        for index in range(count):
            record = pointer + index * 24
            key = struct.unpack_from("<I", compiled_body, record)[0]
            effects = struct.unpack_from("<Q", compiled_body, record + 16)[0]
            effect_count = struct.unpack_from(
                "<Q", compiled_body, effects - 8
            )[0]
            effects_by_key[key] = [
                dict(zip(("effectID", "isDefault"), struct.unpack_from(
                    "<II", compiled_body, effects + item * 8
                )))
                for item in range(effect_count)
            ]

        self.assertEqual(effects_by_key[first_key], [first_old[0]])
        self.assertEqual(effects_by_key[second_key], [second_old[0]])
        self.assertEqual(len(compiled), 352)


if __name__ == "__main__":
    unittest.main()
