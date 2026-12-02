from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from elysian_fsd import discovery, schema_registry
from elysian_fsd.cfsd_shadow import CfsdEncodingError
from elysian_fsd.documents import DocumentLoader
from elysian_fsd.models import CompatibilityState, FsdKind, FsdSchema, VerificationState
from elysian_fsd.resource_index import ResourceIndex, normalize_client_root
from elysian_fsd.root_profile import infer_root_layout


def mapping_payload() -> bytes:
    body = struct.pack("<QQQQQII", 24, 1, 1, 40, 1, 7, 42)
    return bytes(range(16)) + bytes(8) + struct.pack("<Q", len(body)) + body


def create_client(
    root: Path,
    *,
    flat: bool = False,
    channel_name: str = "stillness",
) -> Path:
    channel = root if flat else root / channel_name
    (channel / "bin64").mkdir(parents=True)
    (root / "ResFiles" / "ab").mkdir(parents=True)
    (channel / "start.ini").write_text(
        "\ufeff[main]\nbuild=3502403\nversion=20.04\ncodename=cycle-6\n"
        "appname=FRONTIER\nbranch=//frontier/cycle-6\n",
        encoding="utf-8",
    )
    rows = []
    for name in ("types", "creation_parts"):
        (channel / "bin64" / f"{name}Loader.pyd").write_bytes(b"fixture")
        payload = mapping_payload()
        (root / "ResFiles" / "ab" / name).write_bytes(payload)
        rows.append(f"res:/staticdata/{name}.fsdbinary,ab/{name},{'a' * 32},{len(payload)},1")
    (channel / "resfileindex.txt").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return channel


class FrontierDiscoveryTests(unittest.TestCase):
    def test_shared_cache_and_channel_paths_select_stillness(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            shared = parent / "EVE Frontier"
            channel = create_client(shared)
            for path in (parent, shared, channel):
                self.assertEqual(normalize_client_root(path), (shared, channel))
                index = ResourceIndex.load(path)
                self.assertEqual(index.physical_path(index.fsd_records()[0]).parent, shared / "ResFiles" / "ab")

    def test_flat_staged_client_uses_its_own_resfiles(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            create_client(root, flat=True)
            self.assertEqual(normalize_client_root(root), (root, root))

    def test_historical_frontier_channel_paths_are_discovered_from_parent(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            for channel_name in ("nebula", "nova"):
                shared = parent / channel_name
                channel = create_client(shared, channel_name=channel_name)
                self.assertEqual(normalize_client_root(shared), (shared, channel))
                self.assertEqual(normalize_client_root(channel), (shared, channel))

    def test_project_awakening_nebula_is_discovered_from_build_folder(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            build = Path(temporary) / "phase3-base"
            shared = build / "Project Awakening"
            channel = create_client(shared, channel_name="nebula")

            for selected in (build, shared, channel):
                self.assertEqual(
                    normalize_client_root(selected), (shared, channel)
                )

    def test_profile_count_is_per_build_and_never_grants_write_proofs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            channel = create_client(root / "client")
            profiles = root / "profiles"
            with (
                mock.patch.object(discovery, "PROFILES_ROOT", profiles),
                mock.patch.object(schema_registry, "PROFILES_ROOT", profiles),
                mock.patch("elysian_fsd.verification_store.load_cached_verification"),
            ):
                baseline = discovery.discover_build_profile(channel)
                self.assertEqual(baseline.compatibility, CompatibilityState.READ_ONLY_BUILD)
                saved = schema_registry.save_profile_manifest(baseline)
                self.assertEqual(json.loads(saved.read_text())["expectedTableCount"], 2)
                for table in baseline.tables.values():
                    schema_registry.save_schema(baseline, table.name, FsdSchema(table.name, FsdKind.OBJECT))
                profile = discovery.discover_build_profile(channel.parent)
                self.assertEqual(profile.compatibility, CompatibilityState.SUPPORTED)
                self.assertTrue(profile.is_frontier)
                self.assertTrue(discovery.build_has_encoder_profile(profile))
                self.assertEqual(profile.writable_count, 0)
                self.assertFalse(profile.release_gate_passed)
                for table in profile.tables.values():
                    table.verification_state = VerificationState.MUTATION_VERIFIED
                self.assertTrue(profile.release_gate_passed)

    def test_missing_resource_is_a_diagnostic_not_a_discovery_crash(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            channel = create_client(root)
            (root / "ResFiles" / "ab" / "types").unlink()
            with mock.patch.object(discovery, "_profile_manifest", return_value=None):
                profile = discovery.discover_build_profile(channel)
            self.assertEqual(len(profile.tables), 2)
            self.assertEqual(profile.table("types").schema_fingerprint, "")
            self.assertTrue(any("types.fsdbinary" in item for item in profile.diagnostics))

    def test_schema_metadata_must_match_selected_build(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            channel = create_client(root / "client")
            profile = discovery.discover_build_profile(channel)
            with mock.patch.object(schema_registry, "PROFILES_ROOT", root / "profiles"):
                path = schema_registry.save_schema(profile, "types", FsdSchema("types", FsdKind.OBJECT))
                self.assertIsNotNone(schema_registry.load_schema(profile, "types"))
                content = json.loads(path.read_text())
                content["build"] = 3444265
                path.write_text(json.dumps(content), encoding="utf-8")
                self.assertIsNone(schema_registry.load_schema(profile, "types"))


class FrontierRootLayoutTests(unittest.TestCase):
    def test_empty_native_mapping_retains_its_root_kind(self) -> None:
        loader = object.__new__(DocumentLoader)
        loader.overrides = {"agentsinspace": {"emptyMappingRoot": True}}
        self.assertEqual(loader._apply_root_projection("agentsinspace", []), ({}, False, False))
        self.assertEqual(loader._apply_root_projection("agentsinspace", {7: {}}), ({7: {}}, False, False))

    def test_layout_is_validated_against_every_exported_key(self) -> None:
        layout = infer_root_layout(mapping_payload(), {7: {"value": 42}})
        self.assertEqual((layout.kind, layout.key_kind, layout.stride), ("optimized-dict", "integer", 8))
        with self.assertRaises(CfsdEncodingError):
            infer_root_layout(mapping_payload(), {8: {"value": 42}})

    def test_out_of_bounds_bucket_pointer_fails_before_unpacking(self) -> None:
        payload = bytearray(mapping_payload())
        struct.pack_into("<Q", payload, 32 + 24, len(payload) * 10)
        with self.assertRaisesRegex(CfsdEncodingError, "pointer is invalid"):
            infer_root_layout(bytes(payload), {7: {"value": 42}})

    def test_empty_root_requires_explicit_mutation_fixture(self) -> None:
        with self.assertRaisesRegex(CfsdEncodingError, "explicit profile override"):
            infer_root_layout(mapping_payload(), {})


if __name__ == "__main__":
    unittest.main()
