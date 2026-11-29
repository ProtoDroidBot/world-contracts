"""Exercise the legacy ship fitting overlay and exact 3712181 archive adapters."""

from hashlib import file_digest
import json
import marshal
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import patch_3712181_reflex_creation as patcher
import reflex_creation_3712181_adapter as fitting
import reflex_creation_3712181_catalog_adapter as adapter
from verify_3693609_stage import verify_archive


REPO_ROOT = Path(__file__).resolve().parents[3]
RETAIL = REPO_ROOT / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp"
STAGED = REPO_ROOT / "clientbuilds/EF-Staging-3712181/code.ccp"
CAPSULE_STAGE = REPO_ROOT / "_local/frontier-3712181-integration/stage/3712181/code.ccp"
CAPACITOR = 95325
NATIVE_WEAPON = 95317
REFLEX = 87847
WEND = 87698
NATIVE_REIVER = 97520
AUTOCANNON = 92402
LEGACY_ENGINE = 77753
CAPSULE = 670
REPEATER = 95679
AUTOHELM = 95767


def archive_hash(path):
    with path.open("rb") as archive:
        return file_digest(archive, "sha256").hexdigest()


def previous_archive(staged=STAGED, states=patcher.PREVIOUS_MEMBER_HASHES):
    if staged.is_file() and patcher.inspect_archive(staged) in states:
        return staged
    marker_path = staged.with_name(".evejs-frontier-stage.json")
    if not marker_path.is_file():
        return None
    receipt = json.loads(marker_path.read_bytes()).get("legacyShipCreationFitting")
    if not receipt:
        return None
    backup = Path(receipt["clientPatchBackup"]).resolve()
    if backup.parent != (staged.parent / ".evejs-backups").resolve():
        return None
    archive = backup / staged.name
    if (archive.is_file() and archive_hash(archive) == receipt["prePatchHashes"][staged.name]
            and patcher.inspect_archive(archive) in states):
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
        exterior = type("exterior", (), {"compatible_hardpoints": ("weapon",)})
        self.capacitor = SimpleNamespace(
            occupancy=SimpleNamespace(length=1, width=2, height=3),
            placement=interior(), behavior="capacitor", capability="capacitor", system="engineering",
        )
        self.weapon = SimpleNamespace(placement=exterior(), system="weapons")
        self.native = {CAPACITOR: self.capacitor, NATIVE_WEAPON: self.weapon, 95316: object()}
        self.load_modules = adapter._reflex_creation_modules_with_legacy_types(lambda: self.native, self.boxes)
        loader = ModuleType("frontier.creation.common.data_loader")
        loader.get_creation_module = lambda type_id: self.load_modules().get(type_id)
        self.native_modules = patch.dict(sys.modules, {loader.__name__: loader})

    def test_boxes_reuse_native_occupancy_without_changing_inventory_types(self):
        modules = self.load_modules()
        self.assertIs(modules, self.load_modules())
        self.assertIs(modules[CAPACITOR], self.capacitor)
        self.assertIs(modules[95316], self.native[95316])
        box = modules[LEGACY_ENGINE]
        self.assertIs(box.occupancy, self.capacitor.occupancy)
        self.assertIs(box.placement, self.capacitor.placement)
        self.assertEqual(box.behavior, "generic")
        self.assertFalse(hasattr(box, "capability"))
        self.assertNotIn(LEGACY_ENGINE, self.native)
        self.assertNotIn(REFLEX, modules)

    def test_legacy_turrets_reuse_native_exterior_placement_without_box_occupancy(self):
        modules = self.load_modules()
        self.assertIs(modules[NATIVE_WEAPON], self.weapon)
        for type_id in self.boxes["legacy_turret_type_ids"]:
            with self.subTest(type_id=type_id):
                turret = modules[type_id]
                self.assertIs(turret.placement, self.weapon.placement)
                self.assertEqual(type(turret.placement).__name__, "exterior")
                self.assertEqual(turret.placement.compatible_hardpoints, ("weapon",))
                self.assertFalse(hasattr(turret, "occupancy"))
                self.assertNotIn(type_id, self.native)

    def test_mesh_reuses_capacitor_path_and_copes_with_missing_carbon_resources(self):
        donor_path = "res:/dx9/model/ui/creation/module_placeholder/capacitor.red"
        native_paths = {CAPACITOR: donor_path, 95316: "native-repairer.red"}
        namespace = {"placeholder_path": native_paths.get}
        adapter._evejs_install_3712181_legacy_creation_mesh(namespace, self.boxes)
        with self.native_modules:
            self.assertEqual(namespace["placeholder_path"](LEGACY_ENGINE), donor_path)
            self.assertIsNone(namespace["placeholder_path"](AUTOCANNON))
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
        entries = tuple(SimpleNamespace(type_id=type_id) for type_id in (AUTOCANNON, LEGACY_ENGINE, 95316))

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
            self.assertEqual(view._add_entries(), entries[2:])
            for type_id in (WEND, REFLEX, self.unpublished_type_id):
                with self.subTest(type_id=type_id):
                    view.ship_type = type_id
                    self.assertIs(view._add_entries(), entries)

    def test_missing_native_capacitor_keeps_other_catalog_rows_usable(self):
        self.native.pop(CAPACITOR)
        with self.assertLogs(adapter.__name__, level="ERROR"):
            modules = self.load_modules()
        self.assertNotIn(LEGACY_ENGINE, modules)
        self.assertIs(modules[95316], self.native[95316])
        self.assertIs(modules[AUTOCANNON].placement, self.weapon.placement)

    def test_missing_native_weapon_keeps_interior_boxes_usable(self):
        self.native.pop(NATIVE_WEAPON)
        with self.assertLogs(adapter.__name__, level="ERROR"):
            modules = self.load_modules()
        self.assertNotIn(AUTOCANNON, modules)
        self.assertIs(modules[LEGACY_ENGINE].placement, self.capacitor.placement)

    def test_preview_uses_native_turret_renderer_with_original_type_and_locator(self):
        evetypes = ModuleType("evetypes")
        evetypes.GetGraphicID = Mock(return_value=28320)
        graphics = ModuleType("fsdBuiltData.common.graphicIDs")
        graphics.GetSofFactionName = Mock(return_value="shortbow")
        renderer = ModuleType("frontier.creation.client.turrets")
        renderer.fit_hardpoint_turrets = Mock(return_value={123: object()})
        creation_model = ModuleType("frontier.creation.common.model")
        creation_model.Vector3 = lambda *coords: coords
        creation_model.Quaternion = lambda *coords: coords
        modules = [evetypes, graphics, renderer, creation_model]
        model = SimpleNamespace(name="creation_grid_part")
        rows = [
            {"itemID": 321},
            {"itemID": 123, "type_id": AUTOCANNON, "position": [1, 2, 3], "rotation": [0, 0, 0, 1]},
        ]
        with patch.dict(sys.modules, {module.__name__: module for module in modules}), \
                self.assertLogs(fitting.__name__, level="ERROR"):
            self.assertEqual(fitting._evejs_fit_preview_turrets(SimpleNamespace(objects=[model]), REFLEX, rows), 1)
        render_model, hardpoints, faction = renderer.fit_hardpoint_turrets.call_args.args
        self.assertIs(render_model, model)
        self.assertEqual(faction, "shortbow")
        self.assertEqual([vars(hardpoint) for hardpoint in hardpoints], [{
            "hardpoint_type": "weapon", "attached_item_id": 123, "attached_type_id": AUTOCANNON,
            "position": (1, 2, 3), "rotation": (0, 0, 0, 1),
        }])

    def test_overlapping_turret_and_box_ids_are_rejected(self):
        with self.assertRaises(patcher.CreationTransformPatchError):
            patcher._load_box_catalog(json.dumps({
                **self.boxes, "legacy_turret_type_ids": sorted((AUTOCANNON, LEGACY_ENGINE)),
            }))

    def test_capsule_catalog_uses_two_cells_on_the_stock_root(self):
        _, capsule = patcher._read_capsule_catalog()
        namespace = {
            "get_creation_parts": lambda: {},
            "get_creation_templates": lambda: {},
            "get_creation_modules": lambda: self.native,
        }
        adapter._evejs_install_3712181_reflex_creation_catalog(namespace, {
            "build": patcher.BUILD, "ships": {str(CAPSULE): capsule}, "legacy_boxes": self.boxes,
        })
        part = namespace["get_creation_parts"]()[CAPSULE]
        template = namespace["get_creation_templates"]()[CAPSULE]
        self.assertEqual(template.parts[0].type_id, CAPSULE)
        self.assertEqual(part.cell_origin, (-1, -2, -1))
        self.assertEqual([(cell.x, cell.y, cell.z) for cell in part.cells], [(0, 0, 0), (0, 1, 0)])
        self.assertFalse(part.hardpoints)
        self.assertFalse(template.interior_modules)

    def test_capsule_fitting_uses_station_hangar_and_preserves_other_ship_cargo(self):
        entries = tuple(SimpleNamespace(type_id=type_id) for type_id in (REPEATER, AUTOHELM, 95316))

        class View:
            def __init__(self):
                self.creation = SimpleNamespace(item_id=77, type_id=CAPSULE)
                self.session = SimpleNamespace(shipid=77, stationid=6001)
                self.native_removals = []
                self._draft_session = SimpleNamespace(_session=self.session, _draft_change=Mock())
                self._present_errors = Mock()

            def _scene_creation(self):
                return self.creation

            def _creation_id(self):
                return self.creation.item_id

            def _add_entries(self):
                return entries

            def _can_uninstall(self, _item_id):
                return True

            def _remove_interior(self, item_id):
                self.native_removals.append(item_id)

        class Inventory:
            def __init__(self, view):
                self._creation_id = view._creation_id
                self._source_flag_id = 5
                self._inventory_cache_service = SimpleNamespace(GetInventoryFromId=Mock(
                    return_value=SimpleNamespace(List=Mock(return_value=[])),
                ))
                self.industry = SimpleNamespace(get_industry_modules=Mock())

            def _update_real(self):
                loaded_id = self._creation_id()
                self._inventory_cache_service.GetInventoryFromId(loaded_id).List(self._source_flag_id)
                self.industry.get_industry_modules(loaded_id)
                self._loaded_id = loaded_id

            def source_for(self, item_id, type_id):
                return SimpleNamespace(item_id=item_id, type_id=type_id,
                                       location_id=self._loaded_id, flag_id=self._source_flag_id)

        adapter._evejs_install_3712181_legacy_creation_menu({
            "ManagementViewIntegration": View,
            "InventoryIntegration": Inventory,
            "HeldModuleInventorySource": SimpleNamespace,
            "inventorycommon": SimpleNamespace(const=SimpleNamespace(flagHangar=4)),
        }, {
            **self.boxes, "ship_type_ids": self.ship_ids,
            "capsule_type_id": CAPSULE, "capsule_module_type_ids": [REPEATER, AUTOHELM],
        })
        view = View()
        inventory = Inventory(view)
        self.assertEqual(view._add_entries(), entries[:2])
        inventory._update_real()
        cache_lookup = inventory._inventory_cache_service.GetInventoryFromId
        cache_lookup.assert_called_once_with(6001)
        cache_lookup.return_value.List.assert_called_once_with(4)
        inventory.industry.get_industry_modules.assert_called_once_with(77)
        self.assertEqual((inventory._loaded_id, inventory._source_flag_id), (6001, 5))
        self.assertEqual(vars(inventory.source_for(321, REPEATER)), {
            "item_id": 321, "type_id": REPEATER, "location_id": 6001, "flag_id": 4,
        })
        self.assertIsNone(inventory.source_for(321, 95316))

        changes = ModuleType("frontier.creation.common.management_changes")
        changes.RemoveChange = SimpleNamespace
        with patch.dict(sys.modules, {changes.__name__: changes}):
            view._remove_interior(321)
        self.assertEqual(vars(view._draft_session._draft_change.call_args.args[0]), {
            "module_item_id": 321, "dest_location_id": 6001, "dest_flag_id": 4,
        })

        view.session.stationid = None
        self.assertIsNone(inventory.source_for(321, REPEATER))
        self.assertFalse(view._can_uninstall(321))
        view._remove_interior(321)
        self.assertEqual(view._draft_session._draft_change.call_count, 1)

        view.creation.type_id = WEND
        self.assertIs(view._add_entries(), entries)
        inventory._update_real()
        cache_lookup.assert_called_with(77)
        cache_lookup.return_value.List.assert_called_with(5)
        inventory.industry.get_industry_modules.assert_called_with(77)
        self.assertEqual(inventory._loaded_id, 77)
        self.assertEqual(inventory.source_for(321, 95316).flag_id, 5)
        view._remove_interior(321)
        self.assertEqual(view.native_removals, [321])

    def test_capsule_sandbox_recognizes_only_the_synthetic_root_without_legacy_revision(self):
        class Location:
            creation_id = 77

            def GetClassForItem(self, _item):
                return object

        class Ship:
            typeID = CAPSULE

        class Module:
            def IsValidFittingLocation(self, _location):
                return False

        namespace = {"SandboxCreationDogmaLocation": Location,
                     "SandboxCreationDogmaItem": Ship, "SandboxModuleDogmaItem": Module}
        fitting._evejs_install_reflex_creation_preview(namespace, {
            "layout_revisions": self.layout_revisions, "legacy_box_revision": self.boxes["revision"],
            "capsule_type_id": CAPSULE,
        })
        self.assertNotIn(CAPSULE, namespace["_evejs_legacy_ship_layout_revisions"])
        self.assertIs(Location().GetClassForItem(SimpleNamespace(itemID=77, typeID=CAPSULE)), Ship)
        self.assertIs(Location().GetClassForItem(SimpleNamespace(itemID=78, typeID=CAPSULE)), object)
        self.assertTrue(Module().IsValidFittingLocation(Ship()))

    def test_previous_unpublished_roster_receipt_matches_only_exact_identity(self):
        state = "previous-unpublished-fitting"
        receipt = patcher.PREVIOUS_ROSTER_RECEIPTS[state]
        self.assertEqual(patcher.previous_roster_fitting_state(receipt), state)
        self.assertIsNone(patcher.previous_roster_fitting_state({**receipt, "unpublishedSha256": "0" * 64}))
        self.assertIsNone(patcher.previous_roster_fitting_state({**receipt, "capsuleRevision": 1}))

    def test_previous_capsule_receipt_matches_only_exact_identity(self):
        state = "previous-capsule-fitting"
        receipt = patcher.PREVIOUS_ROSTER_RECEIPTS[state]
        self.assertEqual(patcher.previous_roster_fitting_state(receipt), state)
        self.assertIsNone(patcher.previous_roster_fitting_state({**receipt, "capsuleRevision": 2}))
        self.assertIsNone(patcher.previous_roster_fitting_state({**receipt, "capsuleSha256": "0" * 64}))

    def test_previous_interior_box_receipt_keeps_legacy_catalog_revision_one(self):
        state = "previous-interior-box-fitting"
        receipt = patcher.PREVIOUS_ROSTER_RECEIPTS[state]
        self.assertEqual(patcher.previous_roster_fitting_state(receipt), state)
        self.assertIsNone(patcher.previous_roster_fitting_state({**receipt, "legacyBoxRevision": 2}))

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
            with ZipFile(candidate) as archive:
                def payload(member):
                    wrapper = marshal.loads(archive.read(member)[16:])
                    return json.loads(next(value for value in wrapper.co_consts
                                           if isinstance(value, bytes) and value.startswith(b"{")))

                self.assertIn(str(CAPSULE), payload(patcher.CATALOG_MEMBER)["ships"])
                self.assertNotIn(str(CAPSULE), payload(patcher.COMMAND_MEMBER)["layout_revisions"])
                self.assertNotIn(str(CAPSULE), payload(patcher.INVENTORY_MEMBER)["layout_revisions"])
                self.assertEqual(payload(patcher.SANDBOX_MEMBER)["capsule_type_id"], CAPSULE)
                self.assertEqual(payload(patcher.MENU_MEMBER)["capsule_module_type_ids"], [REPEATER, AUTOHELM])
                self.assertEqual(payload(patcher.COMMAND_MEMBER)["legacy_box_revision"], 2)
                self.assertIn(AUTOCANNON, payload(patcher.MENU_MEMBER)["legacy_turret_type_ids"])
                self.assertNotIn(AUTOCANNON, payload(patcher.MESH_MEMBER)["legacy_box_type_ids"])
                self.assertIn(REFLEX, payload(patcher.CR_CLASS_MAP_MEMBER)["ship_type_ids"])
                self.assertNotIn(NATIVE_REIVER, payload(patcher.CR_CLASS_MAP_MEMBER)["ship_type_ids"])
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

    def test_upgrade_previous_capsule_fitting_on_a_disposable_copy(self):
        state = "previous-capsule-fitting"
        previous = previous_archive(CAPSULE_STAGE, {state})
        if previous is None:
            self.skipTest("Requires the previous 3712181 Capsule fitting candidate")
        source_hash = archive_hash(previous)
        with TemporaryDirectory() as scratch:
            candidate = Path(scratch) / "code.ccp"
            copyfile(previous, candidate)
            self.assertEqual(patcher.inspect_archive(candidate), state)
            self.assertEqual(patcher.patch_archive(candidate), "patched")
            self.assertEqual(patcher.expected_member_hashes(candidate), patcher.expected_member_hashes(RETAIL))
        self.assertEqual(archive_hash(previous), source_hash)

    def test_upgrade_previous_interior_box_fitting_on_a_disposable_copy(self):
        state = "previous-interior-box-fitting"
        previous = previous_archive(STAGED, {state}) or previous_archive(CAPSULE_STAGE, {state})
        if previous is None:
            self.skipTest("Requires the previous interior-box stage")
        source_hash = archive_hash(previous)
        with TemporaryDirectory() as scratch:
            candidate = Path(scratch) / "code.ccp"
            copyfile(previous, candidate)
            self.assertTrue(patcher.is_previous_archive(candidate, state))
            self.assertEqual(patcher.patch_archive(candidate), "patched")
            self.assertEqual(patcher.expected_member_hashes(candidate), patcher.expected_member_hashes(RETAIL))
        self.assertEqual(archive_hash(previous), source_hash)

    def test_upgrade_the_pinned_exterior_fitting_patch(self):
        state = "previous-exterior-fitting"
        prior_members = {member: patcher.MODULES[member] for member in patcher.PREVIOUS_MEMBER_HASHES[state]}
        with TemporaryDirectory() as scratch:
            candidate = Path(scratch) / "code.ccp"
            with ZipFile(candidate, "w") as archived, ZipFile(RETAIL) as retail:
                for member in patcher.MODULES:
                    archived.writestr(member, retail.read(member))
            with patch.dict(patcher.MODULES, prior_members, clear=True):
                self.assertEqual(patcher.patch_archive(candidate), "patched")
            self.assertTrue(patcher.is_previous_archive(candidate, state))
            self.assertEqual(patcher.inspect_archive(candidate), state)
            self.assertEqual(patcher.patch_archive(candidate), "patched")
            self.assertEqual(patcher.expected_member_hashes(candidate), patcher.expected_member_hashes(RETAIL))

    def test_upgrade_the_exact_unnegotiated_space_patch_on_a_disposable_copy(self):
        state = "previous-unnegotiated-space-fitting"
        previous = previous_archive(STAGED, {state})
        if previous is None:
            self.skipTest("Requires the previous space turret stage")
        source_hash = archive_hash(previous)
        with TemporaryDirectory() as scratch:
            candidate = Path(scratch) / "code.ccp"
            copyfile(previous, candidate)
            self.assertTrue(patcher.is_previous_archive(candidate, state))
            self.assertEqual(patcher.patch_archive(candidate), "patched")
            self.assertEqual(patcher.expected_member_hashes(candidate), patcher.expected_member_hashes(RETAIL))
        self.assertEqual(archive_hash(previous), source_hash)

    def test_upgrade_the_audited_space_patch_with_legacy_aim_on_a_disposable_copy(self):
        state = "previous-space-fitting"
        previous = previous_archive(STAGED, {state})
        if previous is None:
            self.skipTest("Requires the previous stage with turret rendering and no manual aim")
        source_hash = archive_hash(previous)
        with TemporaryDirectory() as scratch:
            candidate = Path(scratch) / "code.ccp"
            copyfile(previous, candidate)
            self.assertTrue(patcher.is_previous_archive(candidate, state))
            self.assertEqual(patcher.patch_archive(candidate), "patched")
            new_aim_members = (patcher.AIM_PROFILE_MEMBER, patcher.AIM_HELD_BEAM_MEMBER, patcher.AIM_GODMA_MEMBER,
                               patcher.SHIP_MEMBER, patcher.CR_CLASS_MAP_MEMBER, patcher.CREATION_SERVICE_MEMBER)
            expected = patcher.expected_member_hashes(RETAIL)
            verify_archive(previous, candidate, {name: expected[name] for name in new_aim_members}, patcher.BUILD)
        self.assertEqual(archive_hash(previous), source_hash)
