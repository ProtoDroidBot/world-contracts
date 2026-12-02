"""A Frontier project must prove every table it changes, independently of empties."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from elysian_fsd.compiler import FsdCompiler
from elysian_fsd.models import (
    BuildProfile, CompatibilityState, FsdTableProfile, VerificationState, NativeVerificationReport,
)


class FrontierWriteGateTests(TestCase):
    def setUp(self):
        self.profile = BuildProfile(
            profile_id="client-3502403", build=3502403, version="20.04", codename="cycle-6",
            client_root=Path("client"), tq_root=Path("client/stillness"),
            bin_root=Path("client/stillness/bin64"), resfiles_root=Path("client/ResFiles"),
            resource_index_path=Path("client/stillness/resfileindex.txt"),
            tables={}, compatibility=CompatibilityState.SUPPORTED,
        )
        for name in ("types", "agentsinspace"):
            self.profile.tables[name] = FsdTableProfile(
                name=name, logical_path=f"res:/staticdata/{name}.fsdbinary", hashed_path=name,
                resource_md5="0" * 32, uncompressed_size=32, compressed_size=32,
                loader_module=name + "Loader", loader_path=Path(name + "Loader.pyd"),
                resource_path=Path(name), schema_fingerprint="1" * 32, data_hash="2" * 16,
            )
        self.profile.tables["types"].verification_state = VerificationState.MUTATION_VERIFIED
        with patch("elysian_fsd.discovery.build_has_encoder_profile", return_value=False):
            self.compiler = FsdCompiler(self.profile)
        for name in self.profile.tables:
            self.compiler.register_encoder(name, "test", lambda document, source: source)

    def test_verified_project_can_compile_without_unrelated_empty_table_proof(self):
        self.assertEqual(self.compiler.release_gate_issues(["types"]), [])
        self.assertIn("agentsinspace: mutation verification has not passed",
                      self.compiler.release_gate_issues())

    def test_selecting_unproven_table_blocks_project(self):
        self.assertEqual(self.compiler.release_gate_issues(["types", "agentsinspace"]),
                         ["agentsinspace: mutation verification has not passed"])

    def test_drifted_profile_blocks_even_previously_proven_table(self):
        self.profile.compatibility = CompatibilityState.INCOMPLETE
        self.assertIn("does not match", self.compiler.release_gate_issues(["types"])[0])

    def test_empty_project_does_not_pass(self):
        self.assertEqual(self.compiler.release_gate_issues([]), ["No FSD tables selected."])

    def test_native_cache_preserves_row_count_and_root_type(self):
        from elysian_fsd.verification_store import save_verification_report, load_cached_verification

        report = NativeVerificationReport(
            "types", "typesLoader", "types", True, VerificationState.NATIVE_READABLE,
            row_count=32626, root_type="cfsd.dict",
        )
        with TemporaryDirectory() as temporary, patch(
            "elysian_fsd.verification_store.verification_path",
            return_value=Path(temporary) / "native.json",
        ):
            save_verification_report(self.profile, report)
            load_cached_verification(self.profile)
        self.assertEqual(self.profile.table("types").row_count, 32626)
        self.assertEqual(self.profile.table("types").root_type, "cfsd.dict")
