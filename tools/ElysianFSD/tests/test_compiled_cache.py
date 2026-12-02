from __future__ import annotations

import unittest
from types import SimpleNamespace

from elysian_fsd.deployment import (
    FsdDeploymentBlocked,
    _validated_precompiled_resource,
)
from elysian_fsd.hashing import md5_bytes, sha256_bytes, stable_value_hash
from elysian_fsd.models import (
    ChangeOperation,
    CompiledResource,
    FsdChange,
    FsdChangeSet,
)


class CompiledResourceCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.table = SimpleNamespace(
            name="typeDogma",
            logical_path="res:/staticdata/typeDogma.fsdbinary",
            schema_fingerprint="11" * 16,
        )
        self.profile = SimpleNamespace(table=lambda _name: self.table)
        self.changes = FsdChangeSet(
            "typeDogma",
            "baseline",
            [
                FsdChange(
                    ChangeOperation.UPDATE,
                    1002,
                    ("dogmaEffects",),
                    [],
                    "before",
                )
            ],
        )
        self.payload = bytes.fromhex(self.table.schema_fingerprint) + b"payload"
        self.compiled = CompiledResource(
            table_name=self.table.name,
            logical_path=self.table.logical_path,
            payload=self.payload,
            sha256=sha256_bytes(self.payload),
            md5=md5_bytes(self.payload),
            schema_fingerprint=self.table.schema_fingerprint,
            compiler_id="test",
            change_set_hash=stable_value_hash(self.changes.to_dict()),
        )

    def validate(self, resource: CompiledResource) -> CompiledResource | None:
        return _validated_precompiled_resource(
            self.profile,
            "typeDogma",
            self.changes,
            {"TYPEDOGMA": resource},
        )

    def test_exact_cached_compilation_is_reused(self) -> None:
        self.assertIs(self.validate(self.compiled), self.compiled)

    def test_cache_is_rejected_after_change_set_changes(self) -> None:
        self.changes.changes.append(
            FsdChange(ChangeOperation.DELETE, 1003, before_hash="old")
        )
        with self.assertRaisesRegex(FsdDeploymentBlocked, "change set"):
            self.validate(self.compiled)

    def test_cache_is_rejected_when_payload_digest_is_corrupt(self) -> None:
        corrupt = CompiledResource(
            table_name=self.compiled.table_name,
            logical_path=self.compiled.logical_path,
            payload=self.compiled.payload + b"corrupt",
            sha256=self.compiled.sha256,
            md5=self.compiled.md5,
            schema_fingerprint=self.compiled.schema_fingerprint,
            compiler_id=self.compiled.compiler_id,
            change_set_hash=self.compiled.change_set_hash,
        )
        with self.assertRaisesRegex(FsdDeploymentBlocked, "SHA-256"):
            self.validate(corrupt)


if __name__ == "__main__":
    unittest.main()
