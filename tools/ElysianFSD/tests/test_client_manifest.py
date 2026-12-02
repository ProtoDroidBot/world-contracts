from __future__ import annotations

import hashlib
import struct
import unittest

from elysian_fsd.client_manifest import (
    ClientManifestError,
    manifest_file_digest,
    parse_client_manifest,
    resource_index_digest,
    update_manifest_file_digest,
    update_resource_index_digest,
)


def manifest_bytes(
    digest: bytes,
    *,
    name: str = "app:\\resfileindex.txt",
    trailer: bytes = b"signed-trailer",
) -> bytes:
    encoded = name.encode("utf-8")
    return (
        struct.pack("<II", 4, 1)
        + struct.pack("<II", 0, len(encoded))
        + encoded
        + struct.pack("<I", len(digest))
        + digest
        + trailer
    )


class ClientManifestTests(unittest.TestCase):
    def test_resource_index_digest_update_preserves_structure_and_trailer(self) -> None:
        old_index = b"old index\n"
        new_index = b"new index\n"
        trailer = b"opaque-signed-trailer"
        original = manifest_bytes(hashlib.sha256(old_index).digest(), trailer=trailer)

        updated = update_resource_index_digest(original, new_index)

        parsed_before = parse_client_manifest(original)
        parsed_after = parse_client_manifest(updated.payload)
        self.assertTrue(updated.changed)
        self.assertEqual(updated.entry_name, "app:\\resfileindex.txt")
        self.assertEqual(updated.original_digest, hashlib.sha256(old_index).hexdigest())
        self.assertEqual(updated.replacement_digest, hashlib.sha256(new_index).hexdigest())
        self.assertEqual(resource_index_digest(updated.payload), updated.replacement_digest)
        self.assertEqual(parsed_after.trailer, trailer)
        self.assertEqual(parsed_after.entries, parsed_before.entries)
        changed = {
            index
            for index, values in enumerate(zip(original, updated.payload, strict=True))
            if values[0] != values[1]
        }
        digest_offset = parsed_before.entries[0].digest_offset
        self.assertIsNotNone(digest_offset)
        self.assertTrue(changed.issubset(set(range(digest_offset, digest_offset + 32))))

    def test_matching_digest_is_a_verified_noop(self) -> None:
        index = b"index\n"
        original = manifest_bytes(hashlib.sha256(index).digest())

        updated = update_resource_index_digest(original, index)

        self.assertFalse(updated.changed)
        self.assertEqual(updated.payload, original)

    def test_code_archive_digest_can_be_updated_by_normalized_name(self) -> None:
        original = manifest_bytes(b"x" * 32, name="root:\\code.ccp")

        updated = update_manifest_file_digest(
            original, "root:/code.ccp", b"converted code"
        )

        self.assertIsNotNone(updated)
        self.assertEqual(
            manifest_file_digest(updated.payload, "root:/code.ccp"),
            hashlib.sha256(b"converted code").hexdigest(),
        )

    def test_optional_missing_entry_is_ignored(self) -> None:
        original = manifest_bytes(b"x" * 32)

        self.assertIsNone(
            update_manifest_file_digest(
                original,
                "app:/resfiledependencies.yaml",
                b"dependencies",
                required=False,
            )
        )

    def test_missing_resource_index_entry_is_rejected(self) -> None:
        original = manifest_bytes(b"x" * 32, name="root:\\code.ccp")

        with self.assertRaisesRegex(
            ClientManifestError, "exactly one app:/resfileindex.txt"
        ):
            update_resource_index_digest(original, b"index\n")

    def test_wrong_digest_width_is_rejected(self) -> None:
        original = manifest_bytes(b"x" * 16)

        with self.assertRaisesRegex(ClientManifestError, "Invalid digest"):
            update_resource_index_digest(original, b"index\n")

    def test_unsupported_version_is_rejected(self) -> None:
        original = bytearray(manifest_bytes(b"x" * 32))
        struct.pack_into("<I", original, 0, 3)

        with self.assertRaisesRegex(ClientManifestError, "version 3"):
            update_resource_index_digest(bytes(original), b"index\n")


if __name__ == "__main__":
    unittest.main()
