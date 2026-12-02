"""Compiler proofs stay valid when only profiled table content has changed."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from elysian_fsd import compiler_proofs
from elysian_fsd.models import (
    BuildProfile,
    CompatibilityState,
    FsdTableProfile,
    VerificationState,
)


class CompilerProofTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        table = FsdTableProfile(
            name="typedogma",
            logical_path="res:/staticdata/typedogma.fsdbinary",
            hashed_path="aa/baseline",
            resource_md5="b" * 32,
            uncompressed_size=1024,
            compressed_size=512,
            loader_module="typeDogmaLoader",
            loader_path=self.root / "typeDogmaLoader.pyd",
            resource_path=self.root / "typedogma.fsdbinary",
            schema_fingerprint="f" * 32,
            data_hash="d" * 16,
        )
        self.profile = BuildProfile(
            profile_id="client-3502403",
            build=3_502_403,
            version="",
            codename="",
            client_root=self.root,
            tq_root=self.root,
            bin_root=self.root,
            resfiles_root=self.root,
            resource_index_path=self.root / "resfileindex.txt",
            tables={"typedogma": table},
            compatibility=CompatibilityState.SUPPORTED,
        )
        proof = {
            "format": "elysian-fsd-compiler-proof",
            "version": 1,
            "build": self.profile.build,
            "table": "typedogma",
            "schemaFingerprint": table.schema_fingerprint,
            # The proof was captured from pristine content, while the live
            # table above represents a merged client with the same layout.
            "resourceMd5": "a" * 32,
            "compilerId": "elysian-general-cfsd-v4",
            "deterministic": True,
            "noopParity": True,
            "mutationParity": True,
        }
        proof_path = (
            self.root
            / f"build-{self.profile.build}"
            / "compiler-proofs"
            / "typedogma.json"
        )
        proof_path.parent.mkdir(parents=True)
        proof_path.write_text(json.dumps(proof), encoding="utf-8")
        self.profiles_patch = mock.patch.object(
            compiler_proofs, "PROFILES_ROOT", self.root
        )
        self.profiles_patch.start()
        self.addCleanup(self.profiles_patch.stop)

    def test_content_drift_does_not_invalidate_a_layout_proof(self) -> None:
        proof = compiler_proofs.load_compiler_proof(
            self.profile, "typedogma", "elysian-general-cfsd-v4"
        )
        self.assertIsNotNone(proof)
        self.assertTrue(
            compiler_proofs.apply_compiler_proof(
                self.profile, "typedogma", "elysian-general-cfsd-v4"
            )
        )
        self.assertEqual(
            self.profile.table("typedogma").verification_state,
            VerificationState.MUTATION_VERIFIED,
        )

    def test_schema_drift_still_invalidates_the_proof(self) -> None:
        self.profile.table("typedogma").schema_fingerprint = "0" * 32
        self.assertIsNone(
            compiler_proofs.load_compiler_proof(
                self.profile, "typedogma", "elysian-general-cfsd-v4"
            )
        )

    def test_proof_cannot_claim_a_different_table(self) -> None:
        path = compiler_proofs.proof_path(self.profile, "typedogma")
        value = json.loads(path.read_text("utf-8"))
        value["table"] = "types"
        path.write_text(json.dumps(value), encoding="utf-8")
        self.assertIsNone(
            compiler_proofs.load_compiler_proof(
                self.profile, "typedogma", "elysian-general-cfsd-v4"
            )
        )


if __name__ == "__main__":
    unittest.main()
