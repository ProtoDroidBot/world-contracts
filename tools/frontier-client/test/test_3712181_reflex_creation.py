"""Exercise the legacy ship fitting overlay and exact 3712181 archive adapters."""

from hashlib import file_digest
import json
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import patch_3712181_reflex_creation as patcher
import reflex_creation_3712181_adapter as fitting
import reflex_creation_3712181_catalog_adapter as adapter
from verify_3693609_stage import verify_archive


REPO_ROOT = Path(__file__).resolve().parents[3]
RETAIL = REPO_ROOT / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp"
STAGED = REPO_ROOT / "clientbuilds/EF-Staging-3712181/code.ccp"
CAPACITOR = 95325
REFLEX = 87847
WEND = 87698
NATIVE_REIVER = 97520
AUTOCANNON = 92402
LEGACY_ENGINE = 77753


def archive_hash(path):
    with path.open("rb") as archive:
        return file_digest(archive, "sha256").hexdigest()


def previous_archive():
    if STAGED.is_file() and patcher.inspect_archive(STAGED) in patcher.PREVIOUS_MEMBER_HASHES:
        return STAGED
    marker_path = STAGED.with_name(".evejs-frontier-stage.json")
    if not marker_path.is_file():
        return None
    receipt = json.loads(marker_path.read_bytes()).get("legacyShipCreationFitting")
    if not receipt:
        return None
    backup = Path(receipt["clientPatchBackup"]).resolve()
    if backup.parent != (STAGED.parent / ".evejs-backups").resolve():
        return None
    archive = backup / STAGED.name
    if (archive.is_file() and archive_hash(archive) == receipt["prePatchHashes"][STAGED.name]
            and patcher.inspect_archive(archive) in patcher.PREVIOUS_MEMBER_HASHES):
        return archive
    return None


class ReflexBoxTests(unittest.TestCase):
    def setUp(self):
        _, reflex, roster, self.boxes = patcher._read_catalogs()
        _, unpublished = patcher._read_unpublished_catalog(self.boxes)
        self.ships = {**roster["ships"], str(REFLEX): reflex, **unpublished["ships"]}
        self.ship_ids = set(map(int, self.ships))
        self.excluded_ids = set(map(int, unpublished["excluded"]))
        self.unpublished_type_id = int(next(iter(unpublished["ships"])))
        self.layout_revisions = {type_id: roster["revision"] for type_id in roster["ships"]}
        self.layout_revisions[str(REFLEX)] = reflex["revision"]
        self.layout_revisions.update(dict.fromkeys(unpublished["ships"], unpublished["revision"]))
        interior = type("interior", (), {})
        self.capacitor = SimpleNamespace(
            occupancy=SimpleNamespace(length=1, width=2, height=3),
            placement=interior(), behavior="capacitor", capability="capacitor", system="engineering",
        )
        self.native = {CAPACITOR: self.capacitor, 95316: object()}
        self.load_modules = adapter._reflex_creation_modules_with_boxes(lambda: self.native, self.boxes)
        loader = ModuleType("frontier.creation.common.data_loader")
        loader.get_creation_module = lambda type_id: self.load_modules().get(type_id)
        self.native_modules = patch.dict(sys.modules, {loader.__name__: loader})

    def test_boxes_reuse_native_occupancy_without_changing_inventory_types(self):
        modules = self.load_modules()
        self.assertIs(modules, self.load_modules())
        self.assertIs(modules[CAPACITOR], self.capacitor)
        self.assertIs(modules[95316], self.native[95316])
        for type_id in (AUTOCANNON, LEGACY_ENGINE):
            with self.subTest(type_id=type_id):
                box = modules[type_id]
                self.assertIs(box.occupancy, self.capacitor.occupancy)
                self.assertIs(box.placement, self.capacitor.placement)
                self.assertEqual(box.behavior, "generic")
                self.assertFalse(hasattr(box, "capability"))
                self.assertNotIn(type_id, self.native)
        self.assertNotIn(REFLEX, modules)

    def test_mesh_reuses_capacitor_path_and_copes_with_missing_carbon_resources(self):
        donor_path = "res:/dx9/model/ui/creation/module_placeholder/capacitor.red"
        native_paths = {CAPACITOR: donor_path, 95316: "native-repairer.red"}
        namespace = {"placeholder_path": native_paths.get}
        adapter._evejs_install_3712181_legacy_creation_mesh(namespace, self.boxes)
        with self.native_modules:
            self.assertEqual(namespace["placeholder_path"](AUTOCANNON), donor_path)
            self.assertEqual(namespace["placeholder_path"](95316), "native-repairer.red")
            native_paths.pop(CAPACITOR)
            self.assertIsNone(namespace["placeholder_path"](LEGACY_ENGINE))

    def test_creation_catalog_exposes_published_and_unpublished_hulls_by_existing_type(self):
        native = {NATIVE_REIVER: object()}
        namespace = {
            "get_creation_parts": lambda: native,
            "get_creation_templates": lambda: native,
            "get_creation_modules": lambda: self.native,
        }
        adapter._evejs_install_3712181_reflex_creation_catalog(namespace, {
            "build": patcher.BUILD, "ships": self.ships, "legacy_boxes": self.boxes,
        })
        parts = namespace["get_creation_parts"]()
        templates = namespace["get_creation_templates"]()
        self.assertEqual(set(parts) - native.keys(), self.ship_ids)
        self.assertEqual(set(templates) - native.keys(), self.ship_ids)
        self.assertTrue(self.excluded_ids.isdisjoint(parts))
        self.assertTrue(self.excluded_ids.isdisjoint(templates))
        self.assertIs(templates[NATIVE_REIVER], native[NATIVE_REIVER])
        for type_id in (WEND, REFLEX, self.unpublished_type_id):
            with self.subTest(type_id=type_id):
                self.assertEqual(templates[type_id].parts[0].type_id, type_id)
                self.assertTrue(parts[type_id].cells)
        self.assertNotIn(WEND, native)

    def test_install_menu_limits_boxes_to_the_legacy_ship_roster(self):
        entries = tuple(SimpleNamespace(type_id=type_id) for type_id in (AUTOCANNON, 95316))

        class View:
            def _add_entries(self):
                return entries

            def _scene_creation(self):
                return SimpleNamespace(type_id=self.ship_type)

        adapter._evejs_install_3712181_legacy_creation_menu({"ManagementViewIntegration": View}, {
            **self.boxes, "ship_type_ids": self.ship_ids,
        })
        view = View()
        with self.native_modules:
            view.ship_type = NATIVE_REIVER
            self.assertEqual(view._add_entries(), entries[1:])
            for type_id in (WEND, REFLEX, self.unpublished_type_id):
                with self.subTest(type_id=type_id):
                    view.ship_type = type_id
                    self.assertIs(view._add_entries(), entries)

    def test_missing_native_capacitor_keeps_other_catalog_rows_usable(self):
        self.native.pop(CAPACITOR)
        with self.assertLogs(adapter.__name__, level="ERROR"):
            self.assertIs(self.load_modules(), self.native)

    def test_fitting_negotiates_wend_layout_and_legacy_box_revisions(self):
        deactivated = SimpleNamespace(get_active_creation=lambda: None)
        active_ship = SimpleNamespace(typeID=WEND, itemID=77, ownerID=42)
        session = SimpleNamespace(charid=42, shipid=77, stationid=1, locationid=1)
        remote = SimpleNamespace(activate_legacy_ship_fitting=Mock(return_value={
            "success": False, "errorMsg": "LEGACY_SHIP_BOX_REVISION_MISMATCH",
        }))
        manager = SimpleNamespace(GetService=Mock(return_value=deactivated), RemoteSvc=Mock(return_value=remote))
        namespace = {"sm": manager, "session": session, "InvItem": type("InvItem", (), {"GetMenu": lambda _: []})}
        fitting._evejs_install_reflex_creation_preview(namespace, {
            "layout_revisions": self.layout_revisions, "legacy_box_revision": self.boxes["revision"],
        })
        loader = ModuleType("frontier.creation.common.data_loader")
        loader.get_creation_part = Mock(return_value=object())
        loader.get_creation_template = Mock(return_value=object())
        with patch.dict(sys.modules, {loader.__name__: loader}), \
                patch.object(fitting, "_evejs_reflex_active_item", return_value=active_ship), \
                patch.object(fitting, "_evejs_reflex_notice") as notice:
            self.assertFalse(fitting._evejs_prepare_active_reflex_fitting(namespace))
        loader.get_creation_part.assert_called_once_with(WEND)
        loader.get_creation_template.assert_called_once_with(WEND)
        remote.activate_legacy_ship_fitting.assert_called_once_with(
            77, self.layout_revisions[str(WEND)], self.boxes["revision"],
        )
        self.assertIn("Update the staged client", notice.call_args.args[1])


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(),
                     "Requires CPython 3.12 and the retail 3712181 archive")
class ReflexBoxArchiveTests(unittest.TestCase):
    def test_retail_patch_and_reapply_on_a_disposable_archive(self):
        source_hash = archive_hash(RETAIL)
        with TemporaryDirectory() as scratch:
            candidate = Path(scratch) / "code.ccp"
            copyfile(RETAIL, candidate)
            self.assertEqual(patcher.inspect_archive(candidate), "source")
            self.assertEqual(patcher.patch_archive(candidate), "patched")
            verify_archive(RETAIL, candidate, patcher.expected_member_hashes(RETAIL), patcher.BUILD)
            patched_hash = archive_hash(candidate)
            self.assertEqual(patcher.patch_archive(candidate), "patched")
            self.assertEqual(archive_hash(candidate), patched_hash)
        self.assertEqual(archive_hash(RETAIL), source_hash)

    def test_upgrade_previous_reflex_fitting_on_a_disposable_copy(self):
        previous = previous_archive()
        if previous is None:
            self.skipTest("Requires the previous 3712181 Reflex fitting stage")
        source_hash = archive_hash(previous)
        with TemporaryDirectory() as scratch:
            candidate = Path(scratch) / "code.ccp"
            copyfile(previous, candidate)
            self.assertEqual(patcher.patch_archive(candidate), "patched")
            expected = patcher.expected_member_hashes(RETAIL)
            self.assertEqual(patcher.expected_member_hashes(candidate), expected)
        self.assertEqual(archive_hash(previous), source_hash)
