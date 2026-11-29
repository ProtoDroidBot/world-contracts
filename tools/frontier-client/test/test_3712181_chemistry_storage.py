import hashlib
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import zipfile


TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import chemistry_storage_adapter as adapter
import patch_3712181_chemistry_storage as patcher


RETAIL = TOOLS.parent.parent / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp"


class StorageItem:
    def __init__(self, type_id, stacksize, singleton, owner_id, flag_id,
                 location_id, is_owner, variant_id, unit_volume):
        self.item = SimpleNamespace(itemID=None, typeID=type_id, ownerID=owner_id,
                                    flagID=flag_id, locationID=location_id, stacksize=stacksize)
        self.quantity = stacksize
        self.variant_id = variant_id
        self.unit_volume = unit_volume
        self.is_owner = is_owner
        self.singleton = singleton

    @property
    def itemID(self):
        return self.item.itemID

    def __getitem__(self, index):
        return "stock field"


class StorageInventory:
    locationFlag = 66

    def __init__(self, ss_controller, itemID):
        self.smart_storage_controller = ss_controller
        self.itemID = itemID

    def GetItems(self):
        return self._GetItems()

    def GetInvID(self):
        return self.invID


class StorageLocation:
    def __init__(self, storage_controller):
        self.storage_controller = storage_controller

    def get_label(self):
        return self.storage_controller.assembly_name

    @property
    def key(self):
        return ("SmartStorage", self.storage_controller.assembly_id)


class AvailableLocations:
    def __init__(self):
        self._keys = ()
        self._by_key = {}
        self.refresh()

    @property
    def locations(self):
        return tuple(self._by_key[key] for key in self._keys)

    def refresh(self):
        entries = self._scan(cr_datas=getattr(self, "candidates", ()))
        self._by_key = {entry.key: self._by_key.get(entry.key) or entry.build() for entry in entries}
        self._keys = tuple(self._by_key)

    def deactivate(self):
        pass


class StorageGrid:
    def __init__(self, **attributes):
        self.itemID = attributes["itemID"]
        self.invController = self._GetInvController(SimpleNamespace(**attributes))
        self.on_refresh = mock.Mock()

    def on_inventory_change(self, assembly_id):
        if assembly_id == self.itemID:
            self.on_refresh(self.invController.GetItems())


class InventoryPanel:
    def __init__(self, location_source, **_attributes):
        self._current = location_source.locations[0]
        self._body_slot = object()
        self.on_filter_changed = mock.Mock()
        self.on_item_hovered = mock.Mock()
        self.set_tooltip_shortcuts = mock.Mock()
        self.anim_appear = mock.Mock()
        self._bind_grid = mock.Mock()
        self._build_body(self._current.key)

    def _build_body(self, inv_id):
        self.inv_cont = ("native", inv_id)


class ChemistryStorageTests(unittest.TestCase):
    def setUp(self):
        class Facility:
            facility_id = 1000
            _remote_service = mock.Mock()

        class Controller:
            _facility = Facility()
            _candidates = {}
            _reachable_items = ()
            native_change = mock.Mock()
            native_prime = mock.Mock()

            def _items_in_transfer_range(self):
                if hasattr(self, "_evejs_fitted_onboard_chemistry_location"):
                    return [row for inventory in self.get_nearby_inventories() for row in inventory.GetItems()]
                return ["native cargo row"]

            def OnItemChanged(self, item, change, location):
                self.native_change(item, change, location)

            def _location_name(self, location_id):
                return "native location"

            def validate_transfer_range(self, location_id):
                if location_id == 90:
                    raise RuntimeError("out of range")

            def get_nearby_inventories(self):
                return [SimpleNamespace(GetInvID=lambda: ("ShipCargo", 10))]

            def prime_items(self, items):
                self.native_prime(items)

        class ActivePanel:
            destroyed = False
            _controller = Controller()
            _cargo_box = object()
            _hide_assigned_stacks = mock.Mock()
            _offer_slot_filters = mock.Mock()
            _show_selected_slot = mock.Mock()
            _slot_tooltip_shortcuts = mock.Mock()
            _on_item_hovered = mock.Mock()

            def _construct_cargo(self):
                return "native panel"

        class OutcomePanel:
            _get_destination = mock.Mock()

            def _withdraw(self):
                return "native delivery"

        candidates = [
            SimpleNamespace(itemID=80, typeID=8000, ownerID=100, name="Storage"),
            SimpleNamespace(itemID=90, typeID=8000, ownerID=100, name="Out of range"),
        ]
        self.candidates = mock.Mock(return_value=candidates)
        self.available_inventories = mock.Mock()
        self.ensure_loaded = mock.Mock()
        self.mark_stale = mock.Mock()
        self.prompt = mock.Mock()

        def storage_location(item_id, type_id, owner_id, name):
            return StorageLocation(SimpleNamespace(
                assembly_id=item_id, assembly_name=name, type_id=type_id, owner_id=owner_id,
                on_inventory_change=mock.Mock(),
            ))

        self.inv_controllers = SimpleNamespace()
        self.inv_containers = SimpleNamespace()
        modules = {
            "appConst": SimpleNamespace(ixItemID=0, ixCustomInfo=8, ixLocationID=3),
            "eve.client.script.environment": SimpleNamespace(invControllers=self.inv_controllers),
            "eve.client.script.ui.shared.inventory": SimpleNamespace(invContainers=self.inv_containers),
            "eve.client.script.ui.shared.inventory.invContainers": SimpleNamespace(
                SmartStorageUnitInventory=StorageGrid,
            ),
            "frontier.inventory.client.available": SimpleNamespace(
                AvailableLocations=AvailableLocations,
                LocationEntry=lambda key, build: SimpleNamespace(key=key, build=build),
                get_available_inventories=self.available_inventories,
                get_available_storage_units=self.candidates,
            ),
            "neotype.client": SimpleNamespace(variantdetails=SimpleNamespace(ensure_loaded=self.ensure_loaded,
                                                                             mark_stale=self.mark_stale)),
            "frontier.smart_assemblies.client.storage.location": SimpleNamespace(
                SmartStorageLocation=StorageLocation,
                storage_location_for_assembly=storage_location,
                storage_location_key=lambda item_id: ("SmartStorage", item_id),
            ),
            "frontier.smart_assemblies.client.storage.smart_storage_inventory": SimpleNamespace(
                SmartStorageUnitInventory=StorageInventory, StorageInventoryItem=StorageItem,
            ),
            "utillib": SimpleNamespace(KeyVal=SimpleNamespace),
            "frontier.digitalchemistry.client.facility": SimpleNamespace(AssemblyClientFacility=Facility),
            "frontier.digitalchemistry.client.utility": SimpleNamespace(prompt_error_message=self.prompt),
            "frontier.digitalchemistry.common.errors": SimpleNamespace(
                ErrorHeaders=SimpleNamespace(COMPLETE="deliver"), JobErrorReason=SimpleNamespace(
                    DESTINATION_REFUSED="destination refused",
                ),
            ),
        }
        fake_imports = mock.patch.dict(sys.modules, modules)
        fake_imports.start()
        self.addCleanup(fake_imports.stop)
        adapter._evejs_install_chemistry_storage({"RecipePageController": Controller}, "controller")
        self.panel_namespace = {
            "ActiveRecipePanel": ActivePanel, "OutcomePanel": OutcomePanel,
            "InventoryPanel": InventoryPanel, "StandardInventoryLocation": lambda key: SimpleNamespace(key=key),
            "Align": SimpleNamespace(TOALL="all", TOBOTTOM="bottom"),
            "_CARGO_HEIGHT": 10, "_CARGO_EXPANDED_HEIGHT": 20,
        }
        adapter._evejs_install_chemistry_storage(self.panel_namespace, "panel")
        self.page = ActivePanel()
        self.controller = self.page._controller
        self.outcome = OutcomePanel()
        self.rpc = self.controller._facility._remote_service.get_storage_inventory
        self.row = {
            "itemID": 700, "typeID": 98214, "ownerID": 100, "locationID": 80, "flagID": 66,
            "quantity": -2, "stacksize": 1, "singleton": 1, "customInfo": "variant",
            "unitVolume": 2, "variantID": 550, "variantQuantity": 1.5,
        }
        self.rpc.return_value = {"capacity": 420, "used": 10, "items": [self.row]}

    def test_onboard_smart_storage_is_exclusive_and_round_trips_through_the_stock_variant_picker(self):
        candidate = SimpleNamespace(itemID=80, typeID=88082, ownerID=100, name="Owner partition")
        read_inventory = mock.Mock(return_value={"capacity": 420, "used": 10, "items": [self.row]})
        release = self.panel_namespace["_evejs_bind_onboard_chemistry_storage"](
            self.controller, candidate, read_inventory)
        self.controller._facility = SimpleNamespace(facility_id=1234)
        self.page._construct_cargo()
        location, = self.controller._evejs_chemistry_locations.locations
        inventory, = self.controller.get_nearby_inventories()
        self.assertIs(location.invController, inventory)
        self.assertIs(self.page._cargo_panel.inv_cont.invController, inventory)
        self.candidates.assert_not_called()

        # The stock repository and grid each reconstruct using the paired inventory ID.
        name, item_id = inventory.GetInvID()
        self.assertEqual(item_id, 80)
        selected = getattr(self.inv_controllers, name)(itemID=item_id)
        grid = getattr(self.inv_containers, name)(itemID=item_id)
        self.assertIs(selected, inventory)
        self.assertIs(grid.invController, inventory)
        self.assertEqual([row.itemID for row in self.controller._items_in_transfer_range()], [700])
        self.assertEqual([row.itemID for row in selected.GetItems()], [700])
        self.assertEqual(selected.GetCapacity().capacity, 420)
        read_inventory.assert_called_once_with(80)

        release()
        self.assertFalse(self.controller.get_nearby_inventories())
        with self.assertRaises(KeyError):
            getattr(self.inv_controllers, name)(itemID=item_id)
        self.assertFalse(selected.GetItems())

    def locations(self):
        self.page._construct_cargo()
        return self.controller._evejs_chemistry_locations

    def test_native_dropdown_and_recipe_share_the_same_real_storage_rows(self):
        locations = self.locations()
        self.assertEqual(locations.locations[0].key, ("ShipCargo", 10))
        storage = locations.locations[1]
        self.assertEqual(len(locations.locations), 2)
        self.assertEqual(self.controller._location_name(80), "Storage")
        panel = self.page._cargo_panel
        self.assertEqual(panel.inv_cont, ("native", ("ShipCargo", 10)))
        self.page._hide_assigned_stacks.assert_called_once()
        self.page._offer_slot_filters.assert_called_once()
        panel._current = storage
        panel._build_body(storage.storage_controller.assembly_id)
        panel._bind_grid.assert_called_once_with(panel.inv_cont)
        rows = self.controller._items_in_transfer_range()
        self.assertEqual(rows[0], "native cargo row")
        row = rows[1]
        self.assertIs(row, panel.inv_cont.invController.GetItems()[0])
        self.assertEqual((row.itemID, row[0], row[8], row.quantity, row.variant_id),
                         (700, 700, "variant", 1.5, 550))
        capacity = panel.inv_cont.invController.GetCapacity()
        self.assertEqual((capacity.capacity, capacity.used), (420, 10))
        self.rpc.assert_called_once_with(1000, 80)

    def test_bad_row_is_ignored_and_authoritative_change_refreshes_selected_storage(self):
        self.rpc.return_value["items"].extend([{"itemID": 71}, {**self.row, "locationID": 90}])
        storage = self.locations().locations[1]
        self.assertEqual(len(storage.invController.GetItems()), 1)
        self.rpc.return_value = {"capacity": 420, "used": 0, "items": []}
        self.controller.OnItemChanged(SimpleNamespace(locationID=10), {3: 80}, 10)
        storage.storage_controller.on_inventory_change.assert_called_once_with(80)
        self.assertEqual(storage.invController.GetItems(), [])
        self.controller.native_change.assert_called_once()

    def test_moved_out_of_range_or_unavailable_storage_leaves_ship_cargo_usable(self):
        locations = self.locations()
        self.rpc.side_effect = RuntimeError("server rejected the storage read")
        self.assertEqual(self.controller._items_in_transfer_range(), ["native cargo row"])
        self.candidates.return_value = []
        locations.refresh()
        self.assertEqual(len(locations.locations), 1)
        self.assertIsNone(self.controller._reachable_items)
        locations.deactivate()
        self.assertIsNone(self.controller._evejs_chemistry_locations)

    def test_ssu_and_ordinary_destinations_keep_native_delivery(self):
        self.outcome._get_destination.return_value = self.locations().locations[1].invController
        self.assertEqual(self.outcome._withdraw(), "native delivery")
        self.outcome._get_destination.return_value = SimpleNamespace()
        self.assertEqual(self.outcome._withdraw(), "native delivery")

    def test_creation_uses_native_picker(self):
        self.controller._facility = SimpleNamespace()
        self.assertEqual(self.page._construct_cargo(), "native panel")
        self.candidates.assert_not_called()

    def test_assembly_fitted_picker_uses_its_own_authorized_storage_reader(self):
        self.controller._facility = SimpleNamespace()
        reader = mock.Mock(return_value=self.rpc.return_value)
        candidates = mock.Mock(return_value=[SimpleNamespace(itemID=80, typeID=8000, ownerID=100, name="Storage")])
        self.controller._evejs_fitted_chemistry_storage_reader = reader
        self.controller._evejs_fitted_chemistry_storage_candidates = candidates
        storage = self.locations().locations[1]
        self.assertEqual(storage.invController.GetItems()[0].itemID, 700)
        candidates.assert_called_once_with(())
        reader.assert_called_once_with(80)
        self.candidates.assert_not_called()
        self.rpc.assert_not_called()

    def test_berth_adds_only_native_shelter_holds_to_cargo_picker(self):
        self.controller._facility._facility_type_id = 88070
        normal_cargo = SimpleNamespace(GetInvID=lambda: ("ShipCargo", 10))
        shelter_inventory = SimpleNamespace(GetInvID=lambda: ("SmartHangarInventory", 50))
        broken_inventory = SimpleNamespace(GetInvID=mock.Mock(side_effect=RuntimeError("stale hangar")))
        self.available_inventories.return_value = [normal_cargo, broken_inventory, shelter_inventory]
        locations = self.locations()
        shelter = SimpleNamespace(typeID=88093, itemID=50)
        heavy_shelter = SimpleNamespace(typeID=88094, itemID=60)
        locations.candidates = [shelter, SimpleNamespace(typeID=91978), heavy_shelter]
        locations.refresh()
        self.available_inventories.assert_called_once_with(include_ship_hangars=True, include_nest=False,
                                                           cr_datas=[shelter, heavy_shelter])
        self.assertEqual([location.key for location in locations.locations],
                         [("ShipCargo", 10), ("SmartHangarInventory", 50), ("SmartStorage", 80)])
        self.assertEqual([inv.GetInvID() for inv in self.controller.get_nearby_inventories()], [("ShipCargo", 10)])
        self.controller._facility._facility_type_id = 88068
        locations.refresh()
        self.assertEqual([location.key for location in locations.locations], [("ShipCargo", 10), ("SmartStorage", 80)])

    def test_berth_primes_plain_stride_and_carom_materials_as_discrete_candidates(self):
        self.controller._facility._facility_type_id = 88069
        materials = [SimpleNamespace(itemID=700, typeID=89978), SimpleNamespace(itemID=701, typeID=89979),
                     SimpleNamespace(itemID=702, typeID=89979, singleton=True),
                     SimpleNamespace(itemID=703, typeID=98214)]
        self.controller.prime_items(iter(materials))
        self.controller.native_prime.assert_called_once_with(tuple(materials))
        self.ensure_loaded.assert_called_once_with([700, 701])
        self.controller.OnItemChanged(materials[1], {}, 10)
        self.mark_stale.assert_called_once_with(701)
        self.controller.native_change.assert_called_once_with(materials[1], {}, 10)
        self.controller._facility._facility_type_id = 88068
        self.controller.prime_items(materials)
        self.ensure_loaded.assert_called_once()
        self.controller.OnItemChanged(materials[0], {}, 10)
        self.mark_stale.assert_called_once()

    def test_field_assemblies_prime_and_refresh_only_their_ordinary_legacy_inputs(self):
        materials = [SimpleNamespace(itemID=type_id + 10, typeID=type_id)
                     for type_id in (95829, 99013, 95834, 99016, 88782)]
        for facility_id, indexes in ((87161, (0, 1, 2)), (87162, (1, 3, 4))):
            with self.subTest(facility_id=facility_id):
                self.ensure_loaded.reset_mock()
                self.mark_stale.reset_mock()
                self.controller._facility._facility_type_id = facility_id
                self.controller.prime_items(materials)
                for item in materials:
                    self.controller.OnItemChanged(item, {}, 10)
                self.ensure_loaded.assert_called_once_with([materials[i].itemID for i in indexes])
                self.assertEqual(self.mark_stale.call_args_list, [mock.call(materials[i].itemID) for i in indexes])

    def test_printers_and_refineries_fetch_their_own_ordinary_legacy_inputs(self):
        materials = [SimpleNamespace(itemID=type_id, typeID=type_id)
                     for type_id in (88782, 95829, 95834, 99013, 99016, *range(89980, 89990))]
        cases = {87119: (88782, 99016, *range(89980, 89990)), 87120: (88782,),
                 88063: (95829, 95834, 99013), 88064: (95829, 95834), 88067: (88782,)}
        for facility_id, expected in cases.items():
            with self.subTest(facility_id=facility_id):
                self.ensure_loaded.reset_mock()
                self.mark_stale.reset_mock()
                self.controller._facility._facility_type_id = facility_id
                self.controller.prime_items(materials)
                for item in materials:
                    self.controller.OnItemChanged(item, {}, 10)
                self.ensure_loaded.assert_called_once_with(list(expected))
                self.assertEqual(self.mark_stale.call_args_list, [mock.call(item_id) for item_id in expected])

    def test_fitted_crafting_uses_the_controllers_module_type_without_a_strategy_type(self):
        # Native CreationModuleClientFacility stores only its IDs and service.
        # The controller carries the explicit module type in both fitted UIs.
        self.controller._facility = SimpleNamespace(facility_id=1000, _creation_id=2000)
        materials = [SimpleNamespace(itemID=type_id, typeID=type_id)
                     for type_id in (88782, 95829, 95834, 99013)]
        cases = {95302: (88782,), 95486: (99013,), 97517: (88782,), 97518: (95829, 95834, 99013),
                 190000002: (88782,), 190000003: (95829, 95834)}
        for facility_id, expected in cases.items():
            with self.subTest(facility_id=facility_id):
                self.ensure_loaded.reset_mock()
                self.mark_stale.reset_mock()
                self.controller._facility_type_id = facility_id
                self.controller.prime_items(materials)
                for item in materials:
                    self.controller.OnItemChanged(item, {}, 10)
                self.ensure_loaded.assert_called_once_with(list(expected))
                self.assertEqual(self.mark_stale.call_args_list, [mock.call(item_id) for item_id in expected])


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(),
                     "Requires CPython 3.12 and the retail 3712181 archive")
class ChemistryStorageArchiveTests(unittest.TestCase):
    def test_archive_patch_preserves_other_members_and_is_repeatable(self):
        with zipfile.ZipFile(RETAIL) as source, tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "fixture.ccp"
            with zipfile.ZipFile(path, "w") as archive:
                for name, (_, sha256) in patcher.MEMBERS.items():
                    member = source.read(name)
                    self.assertEqual(hashlib.sha256(member).hexdigest(), sha256)
                    archive.writestr(name, member)
                archive.writestr("untouched.pyc", b"untouched")
            self.assertEqual(patcher.inspect_archive(path), "source")
            patcher.patch_archive(path)
            self.assertEqual(patcher.inspect_archive(path), "patched")
            patched = path.read_bytes()
            patcher.patch_archive(path)
            self.assertEqual(path.read_bytes(), patched)
            with zipfile.ZipFile(path) as archive:
                self.assertEqual(archive.read("untouched.pyc"), b"untouched")
