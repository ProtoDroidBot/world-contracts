"""Expose authorized, itemized SSU inventories in the 3712181 recipe page."""

from functools import partial
import logging
from time import monotonic


_storage_logger = logging.getLogger(__name__)
_BERTH_TYPES = frozenset((88069, 88070, 88071))
_SHELTER_TYPES = frozenset((88093, 88094))
_PLAIN_MATERIALS_BY_FACILITY = {
    **dict.fromkeys(_BERTH_TYPES, frozenset((89978, 89979))),
    87119: frozenset((88782, 99016, *range(89980, 89990))),
    87161: frozenset((95829, 95834, 99013)),
    87162: frozenset((88782, 99013, 99016)),
    87120: frozenset((88782,)),
    88063: frozenset((99013, 95829, 95834)),
    88064: frozenset((95829, 95834)),
    88067: frozenset((88782,)),
    95302: frozenset((88782,)),
    95486: frozenset((99013,)),
    97517: frozenset((88782,)),
    97518: frozenset((99013, 95829, 95834)),
    190000002: frozenset((88782,)),
    190000003: frozenset((95829, 95834)),
}


def _evejs_install_chemistry_storage(namespace, member):
    if member == "controller":
        _evejs_patch_chemistry_storage_controller(namespace["RecipePageController"])
    else:
        _evejs_patch_chemistry_storage_panel(namespace)


def _evejs_patch_chemistry_storage_controller(controller_type):
    original_items = controller_type._items_in_transfer_range
    original_item_changed = controller_type.OnItemChanged
    original_location_name = controller_type._location_name
    original_prime_items = controller_type.prime_items

    def plain_input_types(controller):
        type_id = getattr(controller, "_facility_type_id", None)
        if type_id is None:
            type_id = getattr(controller._facility, "_facility_type_id", None)
        return _PLAIN_MATERIALS_BY_FACILITY.get(type_id, ())

    def items_in_range(self):
        items = list(original_items(self))
        if getattr(self, "_evejs_fitted_onboard_chemistry_location", None) is not None:
            return items
        location_source = getattr(self, "_evejs_chemistry_locations", None)
        for location in getattr(location_source, "locations", ()):
            if getattr(location, "_evejs_chemistry_storage", False):
                try:
                    self.validate_transfer_range(location.storage_controller.assembly_id)
                    items.extend(location.invController.GetItems())
                except Exception:
                    _storage_logger.debug("Unable to read a nearby chemistry storage inventory", exc_info=True)
        return items

    def on_item_changed(self, item, change, location):
        if getattr(item, "typeID", None) in plain_input_types(self):
            try:
                from neotype.client import variantdetails
                variantdetails.mark_stale(item.itemID)
            except Exception:
                _storage_logger.debug("Unable to invalidate a plain Chemistry input stack", exc_info=True)
        source = getattr(self, "_evejs_chemistry_locations", None)
        if source is not None:
            try:
                source.invalidate_item(item, change)
            except Exception:
                _storage_logger.debug("Unable to invalidate a chemistry storage inventory", exc_info=True)
        return original_item_changed(self, item, change, location)

    def location_name(self, location_id):
        source = getattr(self, "_evejs_chemistry_locations", None)
        for location in getattr(source, "locations", ()):
            if (getattr(location, "_evejs_chemistry_storage", False)
                    and location.storage_controller.assembly_id == location_id):
                try:
                    return location.get_label()
                except Exception:
                    _storage_logger.debug("Unable to show a chemistry storage location name", exc_info=True)
        return original_location_name(self, location_id)

    def prime_items(self, items):
        plain_materials = plain_input_types(self)
        if not plain_materials:
            return original_prime_items(self, items)
        items = tuple(items)
        result = original_prime_items(self, items)
        item_ids = [item.itemID for item in items if getattr(item, "typeID", None) in plain_materials
                    and not getattr(item, "singleton", False) and getattr(item, "itemID", None)]
        if item_ids:
            try:
                from neotype.client import variantdetails
                variantdetails.ensure_loaded(item_ids)
            except Exception:
                _storage_logger.debug("Unable to describe a plain Chemistry input stack", exc_info=True)
        return result

    controller_type._items_in_transfer_range = items_in_range
    controller_type.OnItemChanged = on_item_changed
    controller_type._location_name = location_name
    controller_type.prime_items = prime_items


def _evejs_chemistry_storage_types(namespace):
    from appConst import ixCustomInfo, ixItemID, ixLocationID
    from eve.client.script.ui.shared.inventory.invContainers import SmartStorageUnitInventory as StorageGrid
    from frontier.inventory.client.available import (
        AvailableLocations, LocationEntry, get_available_inventories, get_available_storage_units,
    )
    from frontier.smart_assemblies.client.storage.location import (
        SmartStorageLocation, storage_location_for_assembly, storage_location_key,
    )
    from frontier.smart_assemblies.client.storage.smart_storage_inventory import (
        SmartStorageUnitInventory, StorageInventoryItem,
    )
    from utillib import KeyVal

    class ChemistryItem(StorageInventoryItem):
        def __getitem__(self, index):
            if index == ixItemID:
                return self.itemID
            if index == ixCustomInfo:
                return self.item.customInfo
            return super().__getitem__(index)

    class ChemistryInventory(SmartStorageUnitInventory):
        _evejs_chemistry_storage = True

        def __init__(self, storage_controller, read_inventory):
            super().__init__(ss_controller=storage_controller, itemID=storage_controller.assembly_id)
            self._read_inventory = read_inventory
            self._snapshot = ((), 0, 0)
            self._valid_until = 0
            self._reading = False
            self._revision = 0

        def invalidate(self):
            self._revision += 1
            self._valid_until = 0

        def _contents(self):
            if self._reading or monotonic() < self._valid_until:
                return self._snapshot
            self._reading = True
            revision = self._revision
            try:
                snapshot = self._read_inventory(self.itemID)
                rows = []
                for entry in snapshot["items"]:
                    try:
                        if entry["locationID"] != self.itemID or entry["flagID"] != self.locationFlag:
                            continue
                        logical_quantity = entry.get("variantQuantity")
                        row = ChemistryItem(
                            entry["typeID"], entry["stacksize"], entry["singleton"],
                            entry["ownerID"], entry["flagID"], entry["locationID"], True,
                            entry.get("variantID"), entry["unitVolume"],
                        )
                        row.item.itemID = entry["itemID"]
                        row.item.customInfo = entry.get("customInfo")
                        row.item.quantity = entry["quantity"]
                        if logical_quantity is not None:
                            row.quantity = logical_quantity
                        rows.append(row)
                    except Exception:
                        _storage_logger.debug("Unable to display a chemistry storage item", exc_info=True)
                if revision == self._revision:
                    self._snapshot = (tuple(rows), snapshot["capacity"], snapshot["used"])
                    self._valid_until = monotonic() + 2
            except Exception:
                # Access can change while the selected SSU is being opened.
                if revision == self._revision:
                    self._snapshot = ((), 0, 0)
                    self._valid_until = monotonic() + 1
                _storage_logger.debug("Unable to open chemistry storage inventory", exc_info=True)
            finally:
                self._reading = False
            return self._snapshot

        def _GetItems(self):
            return list(self._contents()[0])

        def GetCapacity(self):
            _, capacity, used = self._contents()
            return KeyVal(capacity=capacity, used=used)

    class ChemistryLocation(SmartStorageLocation):
        _evejs_chemistry_storage = True

        def __init__(self, candidate, read_inventory):
            location = storage_location_for_assembly(
                candidate.itemID, candidate.typeID, candidate.ownerID, candidate.name,
            )
            super().__init__(location.storage_controller)
            self._inv_controller = ChemistryInventory(self.storage_controller, read_inventory)

        @property
        def invController(self):
            return self._inv_controller

    class ChemistryGrid(StorageGrid):
        def _GetInvController(self, attributes):
            return attributes.chemistry_inventory

        def on_inventory_change(self, assembly_id):
            if assembly_id == self.itemID:
                self.invController.invalidate()
            return super().on_inventory_change(assembly_id)

    class ChemistryPanel(namespace["InventoryPanel"]):
        def _build_body(self, inv_id):
            location = self._current
            if not getattr(location, "_evejs_chemistry_storage", False):
                return super()._build_body(inv_id)
            grid = ChemistryGrid(
                parent=self._body_slot, align=namespace["Align"].TOALL,
                itemID=location.storage_controller.assembly_id,
                ss_controller=location.storage_controller, chemistry_inventory=location.invController,
            )
            self.inv_cont = grid
            self._bind_grid(grid)

    class ChemistryLocations(AvailableLocations):
        def __init__(self, controller):
            self._recipe_controller = controller
            super().__init__()

        def refresh(self):
            self._scan = self._scan_chemistry_locations
            try:
                previous = self._keys
                super().refresh()
                controller = self._recipe_controller
                if previous != self._keys and getattr(controller, "_evejs_chemistry_locations", None) is self:
                    controller._reachable_items = None
                    controller._candidates.clear()
            except Exception:
                _storage_logger.debug("Unable to update nearby chemistry inventories", exc_info=True)

        def deactivate(self):
            try:
                return super().deactivate()
            finally:
                controller = self._recipe_controller
                if getattr(controller, "_evejs_chemistry_locations", None) is self:
                    controller._evejs_chemistry_locations = None
                    controller._reachable_items = None
                    controller._candidates.clear()

        def _scan_chemistry_locations(self, cr_datas):
            controller = self._recipe_controller
            onboard = getattr(controller, "_evejs_fitted_onboard_chemistry_location", None)
            if onboard is not None:
                return [LocationEntry(onboard.key, lambda: onboard)]
            locations = []
            for inventory in controller.get_nearby_inventories():
                try:
                    inv_id = inventory.GetInvID()
                    locations.append(LocationEntry(inv_id, partial(namespace["StandardInventoryLocation"], inv_id)))
                except Exception:
                    _storage_logger.debug("Unable to display a nearby cargo location", exc_info=True)
            if getattr(controller._facility, "_facility_type_id", None) in _BERTH_TYPES:
                shelters = [row for row in cr_datas if getattr(row, "typeID", None) in _SHELTER_TYPES]
                if shelters:
                    try:
                        hangars = get_available_inventories(include_ship_hangars=True, include_nest=False,
                                                            cr_datas=shelters)
                    except Exception:
                        _storage_logger.debug("Unable to discover shipyard delivery Shelters", exc_info=True)
                        hangars = ()
                    for hangar in hangars:
                        try:
                            inv_id = hangar.GetInvID()
                            if inv_id[0] == "SmartHangarInventory":
                                locations.append(LocationEntry(inv_id, partial(namespace["StandardInventoryLocation"], inv_id)))
                        except Exception:
                            _storage_logger.debug("Unable to display a shipyard delivery Shelter", exc_info=True)
            try:
                fitted_candidates = getattr(controller, "_evejs_fitted_chemistry_storage_candidates", None)
                candidates = (fitted_candidates(cr_datas) if fitted_candidates is not None
                              else get_available_storage_units(cr_datas=cr_datas))
            except Exception:
                _storage_logger.debug("Unable to discover nearby chemistry storage", exc_info=True)
                return locations
            for candidate in candidates:
                try:
                    storage_id = candidate.itemID
                    controller.validate_transfer_range(storage_id)
                    build = partial(ChemistryLocation, candidate, self._read_inventory)
                    locations.append(LocationEntry(storage_location_key(storage_id), build))
                except Exception:
                    _storage_logger.debug("Unable to display a nearby storage location", exc_info=True)
            return locations

        def _read_inventory(self, storage_id):
            fitted_reader = getattr(self._recipe_controller, "_evejs_fitted_chemistry_storage_reader", None)
            if fitted_reader is not None:
                return fitted_reader(storage_id)
            facility = self._recipe_controller._facility
            return facility._remote_service.get_storage_inventory(facility.facility_id, storage_id)

        def invalidate_item(self, item, change):
            locations = {getattr(item, "locationID", None), change.get(ixLocationID)}
            for location in self.locations:
                if getattr(location, "_evejs_chemistry_storage", False):
                    storage = location.storage_controller
                    if storage.assembly_id in locations:
                        location.invController.invalidate()
                        storage.on_inventory_change(storage.assembly_id)

    return ChemistryPanel, ChemistryLocations, ChemistryLocation, ChemistryGrid


def _evejs_patch_chemistry_storage_panel(namespace):
    panel_type = namespace["ActiveRecipePanel"]
    original_cargo = panel_type._construct_cargo
    storage_types = None
    onboard_locations = {}
    onboard_alias = "EvejsFittedSmartStorageChemistryInventory"

    def get_storage_types():
        nonlocal storage_types
        if storage_types is None:
            storage_types = _evejs_chemistry_storage_types(namespace)
        return storage_types

    def bind_onboard_storage(controller, candidate, read_inventory):
        from eve.client.script.environment import invControllers
        from eve.client.script.ui.shared.inventory import invContainers

        _, _, location_class, grid_class = get_storage_types()
        item_id = candidate.itemID

        def read_onboard(storage_id):
            if onboard_locations.get(storage_id) is not location:
                raise ValueError("Fitted Smart Storage inventory is no longer open")
            return read_inventory(storage_id)

        location = location_class(candidate, read_onboard)
        inventory = location.invController
        inventory.invID = (onboard_alias, item_id)
        onboard_locations[item_id] = location

        def registered_inventory(itemID):
            return onboard_locations[itemID].invController

        def registered_grid(itemID, **attributes):
            selected = onboard_locations[itemID]
            return grid_class(itemID=itemID, ss_controller=selected.storage_controller,
                              chemistry_inventory=selected.invController, **attributes)

        # Both the stock variant repository and its tree grid reconstruct from GetInvID().
        setattr(invControllers, onboard_alias, registered_inventory)
        setattr(invContainers, onboard_alias, registered_grid)
        controller._evejs_fitted_onboard_chemistry_location = location
        controller._evejs_fitted_chemistry_storage_candidates = lambda _cr_datas: ()
        controller.get_nearby_inventories = lambda: [inventory]

        def release():
            if onboard_locations.get(item_id) is location:
                onboard_locations.pop(item_id)
            inventory.invalidate()
            controller._evejs_fitted_onboard_chemistry_location = None
            controller.get_nearby_inventories = lambda: []

        return release

    def construct_cargo(self):
        controller = self._controller
        try:
            from frontier.digitalchemistry.client.facility import AssemblyClientFacility
            fitted_reader = getattr(controller, "_evejs_fitted_chemistry_storage_reader", None)
            onboard = getattr(controller, "_evejs_fitted_onboard_chemistry_location", None)
            if self.destroyed or (not isinstance(controller._facility, AssemblyClientFacility) and
                                  fitted_reader is None and onboard is None):
                return original_cargo(self)
            panel_class, locations_class, _, _ = get_storage_types()
            locations = locations_class(controller)
            if not locations.locations:
                return original_cargo(self)
            self._cargo_panel = panel_class(
                parent=self._cargo_box, align=namespace["Align"].TOBOTTOM, height=namespace["_CARGO_HEIGHT"],
                expanded_height=namespace["_CARGO_EXPANDED_HEIGHT"], location_source=locations, show_toolbar=True,
            )
        except Exception:
            _storage_logger.debug("Unable to construct the chemistry storage picker", exc_info=True)
            return original_cargo(self)
        controller._evejs_chemistry_locations = locations
        controller._reachable_items = None
        self._hide_assigned_stacks()
        self._offer_slot_filters()
        self._cargo_panel.on_filter_changed.connect(self._show_selected_slot)
        self._cargo_panel.set_tooltip_shortcuts(self._slot_tooltip_shortcuts)
        self._cargo_panel.on_item_hovered.connect(self._on_item_hovered)
        self._cargo_panel.anim_appear()

    panel_type._construct_cargo = construct_cargo
    namespace["_evejs_bind_onboard_chemistry_storage"] = bind_onboard_storage
