from __future__ import annotations

import struct
import unittest
from unittest.mock import patch

from elysian_fsd.cfsd_shadow import ShadowContext, finalize_cfsd_payload
from elysian_fsd.general_compiler import GeneralCfsdDocumentEncoder, GeneralCompilerError
from elysian_fsd.root_profile import RootLayout


class FrontierVectorAppendTests(unittest.TestCase):
    def fixture(self):
        body = bytearray(200)
        struct.pack_into("<Q", body, 96, 192)
        struct.pack_into("<Q", body, 184, 2)
        struct.pack_into("<II", body, 192, 10, 20)
        payload = finalize_cfsd_payload(bytes(32) + body)
        context = ShadowContext(567, 32, 32, 1, 128, 32, 160, 200, 160, 200)
        encoder = GeneralCfsdDocumentEncoder.__new__(GeneralCfsdDocumentEncoder)
        layout = RootLayout("optimized-dict", "integer", 128, 1, 1)
        return encoder, payload, context, layout

    def test_append_uses_vector_contents_and_inferred_128_byte_record(self):
        encoder, source, context, layout = self.fixture()
        wanted = [10, 20, 340000]

        def probe(_table, candidate, _key, path):
            self.assertEqual(path, ("includedTypeIDs",))
            body = candidate[32:]
            pointer = struct.unpack_from("<Q", body, 96)[0]
            count = struct.unpack_from("<Q", body, pointer - 8)[0]
            values = list(struct.unpack_from(f"<{count}I", body, pointer))
            return True, values, None

        with patch.object(encoder, "_private_record", return_value=(source, context)), \
             patch.object(encoder, "_probe", side_effect=probe):
            compiled = encoder._patch_leaf("typelist", source, layout, 567,
                                           ("includedTypeIDs",), [10, 20], wanted, set())
        original_body, actual_body = source[32:], compiled[32:]
        self.assertEqual(actual_body[:96], original_body[:96])
        self.assertEqual(actual_body[104:200], original_body[104:])
        pointer = struct.unpack_from("<Q", actual_body, 96)[0]
        self.assertEqual(list(struct.unpack_from("<3I", actual_body, pointer)), wanted)

    def test_native_rejection_never_returns_unproven_candidate(self):
        encoder, source, context, layout = self.fixture()
        with patch.object(encoder, "_private_record", return_value=(source, context)), \
             patch.object(encoder, "_probe", return_value=(False, None, "wrong field")):
            with self.assertRaisesRegex(GeneralCompilerError, "no native-verified"):
                encoder._patch_leaf("typelist", source, layout, 567,
                                    ("includedTypeIDs",), [10, 20], [10, 20, 340000], set())

    def test_negative_ids_do_not_use_unsigned_vector_recipe(self):
        encoder, source, context, layout = self.fixture()
        with patch.object(encoder, "_private_record", return_value=(source, context)), \
             patch.object(encoder, "_probe", side_effect=AssertionError("Invalid vector probed")):
            with self.assertRaisesRegex(GeneralCompilerError, "no native-verified"):
                encoder._patch_leaf("typelist", source, layout, 567,
                                    ("includedTypeIDs",), [10, 20], [10, 20, -1], set())


if __name__ == "__main__":
    unittest.main()
