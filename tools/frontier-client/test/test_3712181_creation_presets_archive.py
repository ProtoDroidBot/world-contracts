"""Verify the Creation fitting and local module patch against build 3712181."""

from hashlib import file_digest, sha256
import importlib.util
import json
import marshal
from pathlib import Path
from shutil import copyfile
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import patch_3712181_chemistry_storage as storage
import patch_3712181_creation_presets as patcher
import patch_3712181_legacy_chemistry as legacy
import patch_3712181_local_shipyard as shipyard
import patch_3712181_optional_production as production
from patch_frontier_creation_transform import CreationTransformPatchError, PREVIOUS_WRAPPER_SHA256
from verify_3693609_stage import expected_core_members, verify_archive


RETAIL = (Path(__file__).resolve().parents[3]
          / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp")
RETAIL_MEMBER_HASHES = {
    "frontier/creation/client/management/view.pyc": "32fe460a4807809b4709fa4f66685052c2cf063f8fa29e8cbc8622bdcf68635e",
    "evetypes/__init__.pyc": "85d91886b286c4d13759f20c97b6436ab9dc666b434d4fa903fa013dd243ec85",
    "dogma/data.pyc": "98f989185fbc27839d75cead4a819d6a5dae75c557bbb5c1a1543c7bd55f7b25",
}


def archive_hash(archive):
    with archive.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


class Build3767371CreationPresetsArchiveTests(unittest.TestCase):
    def test_replaces_previous_full_roster_with_the_target_policy(self):
        with tempfile.TemporaryDirectory() as scratch:
            scratch = Path(scratch)
            candidate = scratch / "code.ccp"
            policy = scratch / "publication.json"
            selected_ids = [84213, 84216]
            policy.write_text(json.dumps({"publishedShipTypeIDs": selected_ids}), encoding="utf-8")
            build = patcher.TARGET_BUILD
            legacy_data = patcher._module_data(patcher.BUILD)
            source = {
                name: importlib.util.MAGIC_NUMBER + b"\x00" * 12 + marshal.dumps(compile("pass", name, "exec"))
                for name in patcher.BUILD_MEMBERS[build]
            }
            member_config = {
                name: ((sha256(source[name]).hexdigest(), *config[1:]), support_sources)
                for name, (config, support_sources) in patcher.BUILD_MEMBERS[build].items()
            }
            with patch.dict(patcher.BUILD_MEMBERS, {build: member_config}), \
                    patch.object(patcher, "TARGET_PUBLICATION_CATALOG", policy):
                previous = {
                    name: patcher._updated_member(name, original, legacy_data, build)
                    for name, original in source.items()
                }
                with ZipFile(candidate, "w") as archive:
                    for name, member in previous.items():
                        archive.writestr(name, member)
                target_data = patcher._module_data(build)
                self.assertEqual(target_data[patcher.TYPE_MEMBER]["published_ship_type_ids"], tuple(selected_ids))
                self.assertEqual(len(legacy_data[patcher.TYPE_MEMBER]["published_ship_type_ids"]), 58)
                with self.assertRaises(CreationTransformPatchError):
                    patcher.inspect_archive(candidate, build)
                previous_type_hash = sha256(previous[patcher.TYPE_MEMBER]).hexdigest()
                with patch.object(patcher, "PREVIOUS_TARGET_TYPE_SHA256", (previous_type_hash,)):
                    state, members = patcher.inspect_archive(candidate, build)
                    self.assertEqual(state, "outdated")
                    self.assertEqual({name for name, (state, _) in members.items() if state == "outdated"},
                                     {patcher.TYPE_MEMBER})
                    patcher.patch_archive(candidate, build)
                self.assertEqual(patcher.inspect_archive(candidate, build)[0], "patched")
                with ZipFile(candidate) as archive:
                    self.assertEqual({name for name, member in previous.items() if archive.read(name) != member},
                                     {patcher.TYPE_MEMBER})
                    self.assertEqual(patcher.expected_member_hashes(candidate, build),
                                     {name: sha256(archive.read(name)).hexdigest() for name in source})
                updated_hash = archive_hash(candidate)
                patcher.patch_archive(candidate, build)
                self.assertEqual(archive_hash(candidate), updated_hash)


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(),
                     "Requires CPython 3.12 and the retail 3712181 archive")
class CreationPresetsArchiveTests(unittest.TestCase):
    def test_exact_members_are_idempotent_and_keep_retail_unchanged(self):
        retail_before = archive_hash(RETAIL)
        with tempfile.TemporaryDirectory() as scratch:
            candidate = Path(scratch) / "code.ccp"
            copyfile(RETAIL, candidate)
            state, members = patcher.inspect_archive(candidate)
            self.assertEqual(state, "source")
            self.assertEqual({name: sha256(original).hexdigest() for name, (_, original) in members.items()},
                             RETAIL_MEMBER_HASHES)
            patcher.patch_archive(candidate)
            self.assertEqual(patcher.inspect_archive(candidate)[0], "patched")
            with ZipFile(candidate) as archive:
                expected = {name: sha256(archive.read(name)).hexdigest() for name in RETAIL_MEMBER_HASHES}
            report = verify_archive(RETAIL, candidate, expected, patcher.BUILD)
            self.assertEqual({entry["member"]: entry["sourceSha256"] for entry in report["changed"]},
                             RETAIL_MEMBER_HASHES)
            patched_hash = archive_hash(candidate)
            patcher.patch_archive(candidate)
            self.assertEqual(archive_hash(candidate), patched_hash)
        self.assertEqual(archive_hash(RETAIL), retail_before)

    def test_recognized_view_only_patch_upgrades_and_verifier_reads_all_members(self):
        with tempfile.TemporaryDirectory() as scratch, ZipFile(RETAIL) as retail:
            scratch = Path(scratch)
            previous_source = scratch / patcher.MODULE[1].name
            previous_source.write_text("def _evejs_install_3712181_creation_preset_view(namespace): pass\n",
                                       encoding="utf-8")
            previous_view = patcher.patched_member(retail.read(patcher.MEMBER), previous_source,
                                                   *patcher.MODULE[2:], support_sources=patcher.SUPPORT_SOURCES)
            previous_hash = sha256(previous_view).hexdigest()
            names = {*RETAIL_MEMBER_HASHES, *storage.MEMBERS, *shipyard.MEMBERS, *production.MEMBERS, *legacy.MEMBERS}
            candidate = scratch / "code.ccp"
            with ZipFile(candidate, "w") as archive:
                for name in sorted(names):
                    archive.writestr(name, previous_view if name == patcher.MEMBER else retail.read(name))
                archive.writestr("unrelated.pyc", b"unrelated bytes")
            storage.patch_archive(candidate)
            shipyard.patch_archive(candidate)

            with self.assertRaises(CreationTransformPatchError):
                patcher.inspect_archive(candidate)
            audited = PREVIOUS_WRAPPER_SHA256[previous_source.name] | {previous_hash}
            with patch.dict(PREVIOUS_WRAPPER_SHA256, {previous_source.name: audited}):
                state, members = patcher.inspect_archive(candidate)
                self.assertEqual(state, "outdated")
                self.assertEqual({name: value[0] for name, value in members.items()},
                                 {patcher.MEMBER: "outdated", patcher.TYPE_MEMBER: "source",
                                  patcher.DOGMA_MEMBER: "source"})
                expected = expected_core_members(patcher.BUILD, RETAIL, candidate, {})
                self.assertEqual(expected[patcher.MEMBER], previous_hash)
                self.assertNotIn(patcher.TYPE_MEMBER, expected)
                self.assertNotIn(patcher.DOGMA_MEMBER, expected)
                patcher.patch_archive(candidate)

            self.assertEqual(patcher.inspect_archive(candidate)[0], "patched")
            expected = expected_core_members(patcher.BUILD, RETAIL, candidate, {})
            with ZipFile(candidate) as archive:
                self.assertEqual(archive.read("unrelated.pyc"), b"unrelated bytes")
                for name in RETAIL_MEMBER_HASHES:
                    self.assertEqual(expected[name], sha256(archive.read(name)).hexdigest())

    def test_exact_controller_only_member_upgrades(self):
        with tempfile.TemporaryDirectory() as scratch, ZipFile(RETAIL) as retail:
            candidate = Path(scratch) / "code.ccp"
            cycle_adapter = patcher.TYPE_MODULE[1].with_name("cycle_controller_type_3712181_adapter.py")
            previous_type = patcher.patched_member(retail.read(patcher.TYPE_MEMBER), cycle_adapter,
                                                  "_evejs_install_cycle_controller_type", *patcher.TYPE_MODULE[3:])
            self.assertEqual(sha256(previous_type).hexdigest(),
                             "9b3de9a47191965d9bebdbf1949e91829d295db21044934f36f4d08decb2a634")
            with ZipFile(candidate, "w") as archive:
                for name in RETAIL_MEMBER_HASHES:
                    archive.writestr(name, previous_type if name == patcher.TYPE_MEMBER else retail.read(name))
            state, members = patcher.inspect_archive(candidate)
            self.assertEqual(state, "outdated")
            self.assertEqual(members[patcher.TYPE_MEMBER][0], "outdated")
            patcher.patch_archive(candidate)
            self.assertEqual(patcher.inspect_archive(candidate)[0], "patched")

    def test_exact_heavy_inventory_member_upgrades_with_hull_publication(self):
        with tempfile.TemporaryDirectory() as scratch, ZipFile(RETAIL) as retail:
            candidate = Path(scratch) / "code.ccp"
            heavy = json.loads(patcher.HEAVY_CATALOG.read_bytes())
            previous_type = patcher.patched_member(
                retail.read(patcher.TYPE_MEMBER), patcher.HEAVY_ADAPTER,
                "_evejs_install_creation_item_types", *patcher.TYPE_MODULE[3:],
                support_sources=patcher.TYPE_SUPPORT_SOURCES[:1], adapter_data=heavy,
            )
            self.assertEqual(sha256(previous_type).hexdigest(),
                             "d9470aa51ab5e989db1318fb2a80ad4f6c050302fb37a8eb2cd02d1a8b79b0da")
            with ZipFile(candidate, "w") as archive:
                for name in RETAIL_MEMBER_HASHES:
                    archive.writestr(name, previous_type if name == patcher.TYPE_MEMBER else retail.read(name))
            state, members = patcher.inspect_archive(candidate)
            self.assertEqual(state, "outdated")
            self.assertEqual(members[patcher.TYPE_MEMBER][0], "outdated")
            patcher.patch_archive(candidate)
            self.assertEqual(patcher.inspect_archive(candidate)[0], "patched")
            with ZipFile(candidate) as archive:
                expected = patcher.expected_member_hashes(RETAIL)
                self.assertEqual(sha256(archive.read(patcher.TYPE_MEMBER)).hexdigest(), expected[patcher.TYPE_MEMBER])
