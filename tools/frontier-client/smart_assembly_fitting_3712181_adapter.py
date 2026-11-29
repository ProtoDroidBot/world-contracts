"""Fitting and presets for supported build-3712181 assemblies."""

import builtins
from functools import wraps
from html import escape
from itertools import product
import logging
from math import isfinite
from types import SimpleNamespace


_ASSEMBLY_FITTING_FIELD_STORAGE = 87566
_ASSEMBLY_FITTING_MISC_TYPES = frozenset((88098, 88099, 88100, 88101, 89775, 89776, 89777, 89778, 89779, 89780))
_ASSEMBLY_FITTING_LOCAL_TYPES = _ASSEMBLY_FITTING_MISC_TYPES | frozenset((87160, _ASSEMBLY_FITTING_FIELD_STORAGE))
_ASSEMBLY_FITTING_STORAGE_TYPES = frozenset((77917, 88082, 88083))
_ASSEMBLY_FITTING_TYPES_3712181 = (_ASSEMBLY_FITTING_LOCAL_TYPES | _ASSEMBLY_FITTING_STORAGE_TYPES |
    frozenset((84955, 87119, 87120, 88063, 88064, 88067, 88086, 88092, 90184, 91871, 92279, 92401, 92404, 95627, 95677)))
_ASSEMBLY_FITTING_AXES = ("x", "y", "z")
_ASSEMBLY_PROPULSION_ENGINE = 95320
_ASSEMBLY_EXTERNAL_THRUSTER = 95326
_ASSEMBLY_FITTING_OFFLINE = 1
_ASSEMBLY_FITTING_ONLINE = 2
_ASSEMBLY_FITTING_SESSION_KEYS = ("charid", "shipid", "locationid", "solarsystemid", "solarsystemid2", "stationid")
_ASSEMBLY_HARDPOINT_STATUS = {
    "ASSEMBLY_NOT_OFFLINE": "Take the assembly offline to change its controller.",
    "CHEMISTRY_HARDPOINT_ASSEMBLY_ONLINE": "Take the assembly offline to change its controller.",
    "CHEMISTRY_HARDPOINT_MODULE_ONLINE": "Switch the Emergency Printer off to change its controller.",
    "CHEMISTRY_HARDPOINT_JOB_PENDING": "Withdraw the paid Chemistry job before changing the controller.",
    "CHEMISTRY_HARDPOINT_REVISION_CHANGED": "The controller changed. Refresh and try again.",
    "CHEMISTRY_HARDPOINT_DISABLED": "The Cycle Controller pilot is disabled.",
    "CHEMISTRY_HARDPOINT_INVALID": "The installed controller needs repair.",
    "CHEMISTRY_HARDPOINT_SOURCE_UNAVAILABLE": "The selected controller is no longer available in ship cargo.",
    "CHEMISTRY_HARDPOINT_CARGO_FULL": "Free cargo space for the returned controller.",
    "NOT_ENOUGH_CARGO_SPACE": "Free cargo space for the returned controller.",
}
_assembly_fitting_log = logging.getLogger(__name__)


def _assembly_fitting_value(row, key, default=None):
    return row.get(key, default) if isinstance(row, dict) else getattr(row, key, default)


def _assembly_fitting_xyz(vector):
    return tuple(int(vector[axis]) for axis in _ASSEMBLY_FITTING_AXES)


def _assembly_fitting_diagnostic(result, fallback):
    diagnostics = result.get("diagnostics", []) if isinstance(result, dict) else result
    reasons = []
    for row in diagnostics or ():
        reason = row.get("params", {}).get("reason") or row.get("code")
        if reason:
            reasons.append(str(reason).replace("_", " ").capitalize())
    return ", ".join(dict.fromkeys(reasons)) or fallback


def _assembly_fitting_hardpoint_status(code, fallback):
    return _ASSEMBLY_HARDPOINT_STATUS.get(code, fallback)


def _assembly_fitting_footprint(definition, position, rotation):
    """Project the known Creation grid convention, with server validation on commit."""
    occupancy = definition["occupancy"]
    turns_x, turns_y, turns_z = (int(angle) % 360 // 90 for angle in rotation)
    cells = set()
    for x, y, z in product(*(range(occupancy[key]) for key in ("length", "width", "height"))):
        for _ in range(turns_x):
            y, z = -z, y
        for _ in range(turns_y):
            x, z = z, -x
        for _ in range(turns_z):
            x, y = -y, x
        cells.add((x + position[0], y + position[1], z + position[2]))
    return cells


def _assembly_fitting_bind_recipe_cargo(controller, model, facility, services, session, inv_const):
    """Use native inventory controllers with the fitted facility's assembly-centered range."""
    from eve.client.script.environment import invControllers

    def component_inventory(item_id, type_id):
        if type_id != _ASSEMBLY_FITTING_FIELD_STORAGE:
            return invControllers.SpaceComponentInventory(itemID=item_id)
        inventory_class = getattr(invControllers, "EvejsFieldStorageChemistryInventory", None)
        if inventory_class is None:
            # The cargo panel and variant picker recreate controllers by the class name in GetInvID.
            from eve.client.script.ui.shared.inventory import invContainers

            class EvejsFieldStorageChemistryInventory(invControllers.SpaceComponentInventory):
                __guid__ = "invCtrl.EvejsFieldStorageChemistryInventory"
                locationFlag = inv_const.flagNone

                def _GetItems(self):
                    # BaseInvContainer treats flag 0 as an unfiltered List().
                    return self._GetInvCacheContainer().List(flag=self.locationFlag)

            class FieldStorageChemistryGrid(invContainers.SpaceComponentInventory):
                __guid__ = "invCont.EvejsFieldStorageChemistryInventory"
                __invControllerClass__ = EvejsFieldStorageChemistryInventory

            inventory_class = EvejsFieldStorageChemistryInventory
            invControllers.EvejsFieldStorageChemistryInventory = inventory_class
            invContainers.EvejsFieldStorageChemistryInventory = FieldStorageChemistryGrid
        return inventory_class(itemID=item_id)

    cargo = model.snapshot.get("onboard_cargo")
    if cargo is not None:
        location_id = cargo["location_id"]
        if location_id != model.assembly_id:
            raise ValueError("Unsupported onboard cargo location")
        def display_withdrawal_error(error):
            from frontier.digitalchemistry.client.utility import prompt_error_message
            from frontier.digitalchemistry.common.errors import ErrorHeaders

            prompt_error_message(error.msg, ErrorHeaders.COMPLETE, error.dict)

        controller._jettison_instead = display_withdrawal_error
        if cargo.get("inventory_kind") == "smart_storage":
            if model.type_id not in _ASSEMBLY_FITTING_STORAGE_TYPES or cargo["flag_id"] != inv_const.flagSmartStorageUnit:
                raise ValueError("Unsupported onboard Smart Storage location")
            from frontier.digitalchemistry.client.ui.active_recipe_panel import _evejs_bind_onboard_chemistry_storage

            cr_data = services.GetService("michelle").GetCrData(location_id)
            candidate = SimpleNamespace(itemID=location_id, typeID=model.type_id, ownerID=session.charid,
                                        name=_assembly_fitting_value(cr_data, "name") or "Smart Storage")
            return _evejs_bind_onboard_chemistry_storage(controller, candidate, lambda storage_id:
                model.remote.get_assembly_fitted_chemistry_storage_inventory(model.assembly_id, facility.facility_id, storage_id))
        onboard = component_inventory(location_id, model.type_id)
        if cargo["flag_id"] != onboard.locationFlag:
            raise ValueError("Unsupported onboard cargo location")
        controller.get_nearby_inventories = lambda: [onboard]
        if not cargo.get("allow_take"):
            controller._items_in_transfer_range = lambda: []
        return

    from frontier.inventory.client.available import _ball_cr_datas
    from spacecomponents.common.componentConst import CARGO_BAY
    from spacecomponents.common.data import get_space_component_for_type
    from spacecomponents.common.helper import IsActiveComponent

    def nearby_candidates(cr_datas=None):
        bp = services.GetService("michelle").GetBallpark()
        if bp is None:
            return
        for candidate in _ball_cr_datas(bp, cr_datas):
            try:
                if candidate.ownerID != session.charid or candidate.itemID == model.assembly_id:
                    continue
                facility.validate_transfer_range(candidate.itemID)
                yield bp, candidate
            except Exception:
                _assembly_fitting_log.debug("Cannot use one fitted chemistry inventory", exc_info=True)

    def active_deployable(bp, candidate):
        return candidate.categoryID == inv_const.categoryDeployable and IsActiveComponent(
            bp.componentRegistry, candidate.typeID, candidate.ballID,
        )

    def nearby_inventories():
        inventories = []
        try:
            ship_id = session.shipid
            facility.validate_transfer_range(ship_id)
            inventories.append(invControllers.ShipCargo(itemID=ship_id))
        except Exception:
            _assembly_fitting_log.debug("Pilot cargo is outside fitted chemistry range", exc_info=True)
        for bp, candidate in nearby_candidates():
            try:
                if candidate.groupID in inv_const.playerDeployedContainers:
                    inventories.append(invControllers.ItemFloatingCargo(itemID=candidate.itemID))
                elif active_deployable(bp, candidate):
                    component = get_space_component_for_type(candidate.typeID, CARGO_BAY)
                    if component and not component.hidden:
                        inventories.append(component_inventory(candidate.itemID, candidate.typeID))
            except Exception:
                _assembly_fitting_log.debug("Cannot display one fitted chemistry inventory", exc_info=True)
        return inventories

    def storage_candidates(cr_datas=None):
        candidates = []
        for bp, candidate in nearby_candidates(cr_datas):
            try:
                if candidate.groupID == inv_const.groupAssemblyStorage and active_deployable(bp, candidate):
                    candidates.append(candidate)
            except Exception:
                _assembly_fitting_log.debug("Cannot display one fitted chemistry Smart Storage Unit", exc_info=True)
        return candidates

    def with_container_flag(action):
        @wraps(action)
        def select_destination(inventory):
            # The stock floating-cargo controller lists without a flag. The
            # chemistry RPC identifies the same inventory with flagNone (0).
            if isinstance(inventory, invControllers.ItemFloatingCargo) and inventory.locationFlag is None:
                inventory = SimpleNamespace(itemID=inventory.itemID, locationFlag=inv_const.flagNone)
            return action(inventory)

        return select_destination

    controller.get_nearby_inventories = nearby_inventories
    controller.start = with_container_flag(controller.start)
    controller.withdraw = with_container_flag(controller.withdraw)
    controller._evejs_fitted_chemistry_storage_candidates = storage_candidates
    controller._evejs_fitted_chemistry_storage_reader = lambda storage_id: (
        model.remote.get_assembly_fitted_chemistry_storage_inventory(model.assembly_id, facility.facility_id, storage_id)
    )


class _SmartAssemblyFitting3712181:
    """Server snapshot and unpublished draft for one immutable assembly ID."""

    def __init__(self, assembly_id, type_id, remote, cargo_provider):
        self.assembly_id = assembly_id
        self.type_id = type_id
        self.remote = remote
        self.cargo_provider = cargo_provider
        self.snapshot = None
        self.cargo = {}
        self.draft = {}
        self.presets = []
        self.presets_loaded = False
        self.preview = None
        self.selected_preset = None
        self.stale = True
        self.generation = 0
        self.relocation_revision = None
        self.relocation_phase = None
        self.status = ""

    @property
    def editable(self):
        return bool(not self.stale and self.snapshot and
                    self.snapshot["assembly_status"] == _ASSEMBLY_FITTING_OFFLINE)

    @property
    def installed(self):
        return (self.snapshot or {}).get("modules", {})

    @property
    def placements(self):
        return (self.snapshot or {}).get("interior_placements", {})

    @property
    def definitions(self):
        return (self.snapshot or {}).get("module_definitions", {})

    @property
    def root_definition(self):
        snapshot = self.snapshot or {}
        part = snapshot.get("layout", {}).get("parts", {}).get(0, {})
        return snapshot.get("part_definitions", {}).get(str(part.get("type_id")), {})

    @property
    def cells(self):
        return {_assembly_fitting_xyz(cell) for cell in self.root_definition.get("cells", ())}

    @property
    def preview_geometry(self):
        definition = self.root_definition
        model = definition.get("preview_model")
        if not isinstance(model, dict):
            return None
        origin = definition.get("cell_origin")
        graphic_id = model.get("graphic_id")
        if (type(graphic_id) is not int or graphic_id <= 0 or not isinstance(origin, (list, tuple)) or
                len(origin) != 3 or not all(type(value) in (int, float) and isfinite(value) for value in origin)):
            return None
        return graphic_id, tuple(origin), model.get("mesh_sha256"), self.snapshot.get("layout_fingerprint")

    @property
    def can_apply_preset(self):
        return bool(self.editable and not self.draft and self.preview and self.preview.get("success") and
                    (self.preview.get("data") or {}).get("previewToken"))

    def invalidate(self, status="The fitting changed. Refresh before applying changes."):
        self.preview = None
        self.stale = True
        self.generation += 1
        self.status = status

    def observe_relocation(self, phase, revision):
        if (phase not in ("anchored", "unanchoring", "unanchored", "anchoring") or
                type(revision) is not int or revision < 0 or
                (self.relocation_revision is not None and revision <= self.relocation_revision)):
            return False
        self.relocation_revision = revision
        self.relocation_phase = phase
        self.draft.clear()
        self.cargo.clear()
        self.presets = []
        self.presets_loaded = False
        self.selected_preset = None
        self.invalidate("Assembly anchored. Refreshing fitting." if phase == "anchored" else
                        "Fitting will be available after the assembly is anchored.")
        return True

    def refresh(self):
        self.stale = True
        self.preview = None
        generation = self.generation
        snapshot = self.remote.get_creation(self.assembly_id)
        if self.generation != generation:
            return False
        if (snapshot.get("item_id"), snapshot.get("type_id")) != (self.assembly_id, self.type_id):
            raise ValueError("Assembly snapshot does not match this panel")
        revision = snapshot.get("revision")
        if type(revision) is not int or revision < 0:
            raise ValueError("Assembly snapshot revision is absent")
        relocation_revision = snapshot.get("relocation_revision")
        if ("relocation_revision" in snapshot and
                (type(relocation_revision) is not int or relocation_revision < 0)):
            raise ValueError("Assembly snapshot relocation revision is invalid")
        if (self.relocation_revision is not None and
                (relocation_revision is None or relocation_revision < self.relocation_revision or
                 (relocation_revision == self.relocation_revision and self.relocation_phase != "anchored"))):
            return False
        moved = self.snapshot is not None and relocation_revision != self.snapshot.get("relocation_revision")
        discarded_draft = bool(moved and self.draft)
        if relocation_revision is not None:
            self.observe_relocation("anchored", relocation_revision)
            generation = self.generation
        if self.snapshot and (moved or revision != self.snapshot["revision"]):
            self.draft.clear()
        self.snapshot = snapshot
        self.stale = False
        self.status = "" if self.editable else "Bring the assembly offline to change its fitting."
        if discarded_draft:
            self.status = "The assembly location changed. The previous fitting draft was cleared."
        try:
            ship_id, flag_id, rows = self.cargo_provider()
            if self.generation != generation:
                return False
            self.cargo.clear()
            for row in rows:
                try:
                    item_id = int(_assembly_fitting_value(row, "itemID"))
                    item_type = int(_assembly_fitting_value(row, "typeID"))
                    if str(item_type) not in self.definitions:
                        continue
                    count = int(_assembly_fitting_value(row, "stacksize", 1))
                    if item_id > 0 and count > 0:
                        self.cargo[item_id] = (item_type, count, ship_id, flag_id)
                except (TypeError, ValueError):
                    _assembly_fitting_log.warning("Skipping an invalid assembly fitting cargo row")
        except Exception:
            if self.generation != generation:
                return False
            self.cargo.clear()
            self.status = "Ship cargo is unavailable. Refresh to retry."
            _assembly_fitting_log.exception("Could not read cargo for assembly fitting")
        return self.generation == generation

    def item_type(self, item_id):
        if item_id in self.installed:
            return self.installed[item_id]["type_id"]
        return self.cargo.get(item_id, (None,))[0]

    def exterior_item(self, item_id):
        definition = self.definitions.get(str(self.item_type(item_id)), {})
        return bool(definition.get("placement", {}).get("compatible_hardpoints"))

    def booster_slots(self, engine_id):
        change = self.draft.get(engine_id, {}).get("op")
        if (self.item_type(engine_id) != _ASSEMBLY_PROPULSION_ENGINE or change == "remove" or
                (engine_id not in self.installed and change != "add")):
            return {}
        definition = self.definitions.get(str(_ASSEMBLY_PROPULSION_ENGINE), {})
        slots = {slot: None for slot, kind in enumerate(definition.get("placement", {}).get("hardpoints", ()))
                 if kind == "booster"}
        for row in self.snapshot.get("hardpoints", ()):
            if (isinstance(row, dict) and row.get("interior_item_id") == engine_id and row.get("hardpoint_index") in slots and
                    row.get("attached_item_id") in self.installed):
                slots[row["hardpoint_index"]] = row["attached_item_id"]
        return slots

    def pending_thruster(self, engine_id, slot):
        return next((item_id for item_id, change in self.draft.items()
                     if change["op"] == "attach" and
                     (change["interiorItemID"], change["hardpointIndex"]) == (engine_id, slot)), None)

    def thruster_sources(self):
        definition = self.definitions.get(str(_ASSEMBLY_EXTERNAL_THRUSTER), {})
        if "booster" not in definition.get("placement", {}).get("compatible_hardpoints", ()):
            return {}
        return {item_id: row for item_id, row in self.cargo.items()
                if row[0] == _ASSEMBLY_EXTERNAL_THRUSTER and item_id not in self.draft}

    def stage_thruster(self, engine_id, slot, source_id):
        if not self.editable:
            return
        slots = self.booster_slots(engine_id)
        attached = slots.get(slot)
        if (slot not in slots or self.pending_thruster(engine_id, slot) is not None or
                (attached is not None and self.draft.get(attached, {}).get("op") != "detach") or
                source_id not in self.thruster_sources()):
            self.status = "Select an empty booster slot and an available External Thruster."
            return
        self.draft[source_id] = {"op": "attach", "interiorItemID": engine_id, "hardpointIndex": slot,
                                 "attachedItemID": source_id, "typeID": _ASSEMBLY_EXTERNAL_THRUSTER}
        self.preview = None
        self.status = "Thruster attachment staged."

    def detach_thruster(self, engine_id, slot):
        if not self.editable:
            return
        pending = self.pending_thruster(engine_id, slot)
        attached = self.booster_slots(engine_id).get(slot)
        if pending is not None:
            del self.draft[pending]
        elif attached is not None and self.draft.get(attached, {}).get("op") == "detach":
            del self.draft[attached]
            self.status = "Staged thruster detachment cleared."
            return
        elif attached is not None and attached not in self.draft:
            self.draft[attached] = {"op": "detach", "attachedItemID": attached}
        else:
            return
        self.preview = None
        self.status = "Thruster detachment staged." if pending is None else "Staged thruster attachment cleared."

    def footprint(self, item_id, position, rotation):
        if self.exterior_item(item_id):
            return set()
        definition = self.definitions.get(str(self.item_type(item_id)))
        return _assembly_fitting_footprint(definition, position, rotation) if definition else set()

    def edit_position(self, item_id):
        placement = self.draft.get(item_id) or self.placements.get(item_id, {})
        if "position" in placement:
            return (_assembly_fitting_xyz(placement["position"]),
                    tuple(angle % 360 for angle in _assembly_fitting_xyz(placement["rotation"])))
        cells = self.cells
        candidates = sorted(cells)
        for rotation in product((0, 90, 180, 270), repeat=3):
            origin = next((cell for cell in candidates if self.footprint(item_id, cell, rotation) <= cells), None)
            if origin is not None:
                return origin, rotation
        return next(iter(candidates), (0, 0, 0)), (0, 0, 0)

    def stage(self, item_id, position, rotation):
        if not self.editable or not self.item_type(item_id) or self.exterior_item(item_id):
            self.status = "Select a compatible module on an offline assembly."
            return
        if not self.footprint(item_id, position, rotation) <= self.cells:
            self.status = "The module footprint extends outside the fitting grid."
            return
        change = {"op": "move", "itemID": item_id, "partID": 0,
                  "position": dict(zip(_ASSEMBLY_FITTING_AXES, position)),
                  "rotation": dict(zip(_ASSEMBLY_FITTING_AXES, rotation))}
        if item_id not in self.installed:
            item_type, _, ship_id, flag_id = self.cargo[item_id]
            change.update(op="add", typeID=item_type, sourceLocationID=ship_id, sourceFlagID=flag_id)
        self.draft[item_id] = change
        self.preview = None
        self.status = "Placement staged."

    def remove(self, item_id):
        if not self.editable or self.exterior_item(item_id):
            return
        slots = self.booster_slots(item_id)
        if any(attached is not None and self.draft.get(attached, {}).get("op") != "detach"
               for attached in slots.values()):
            self.status = "Stage detachment of all External Thrusters before removing the engine."
            return
        for slot in slots:
            pending = self.pending_thruster(item_id, slot)
            if pending is not None:
                del self.draft[pending]
        if item_id in self.installed:
            self.draft[item_id] = {"op": "remove", "itemID": item_id}
        elif item_id in self.draft:
            del self.draft[item_id]
        self.preview = None
        self.status = "Draft updated."

    def discard(self):
        self.draft.clear()
        self.preview = None
        self.status = "Draft discarded."

    def commit(self):
        if not self.editable or not self.draft:
            return
        # Detach before removing a provider, and add the provider before attaching to its slots.
        order = {"detach": 0, "remove": 1, "attach": 3}
        changes = sorted(self.draft.values(), key=lambda change: order.get(change["op"], 2))
        revisions = (self.snapshot["revision"],)
        if "relocation_revision" in self.snapshot:
            revisions += (self.snapshot["relocation_revision"],)
        relocation_revision = self.relocation_revision
        diagnostics = self.remote.commit_management_draft(self.assembly_id, changes, *revisions)
        if relocation_revision != self.relocation_revision:
            return
        if diagnostics:
            reason = _assembly_fitting_diagnostic(diagnostics, "The fitting was rejected.")
            codes = {row.get("params", {}).get("reason") or row.get("code") for row in diagnostics}
            if "ASSEMBLY_RELOCATION_STALE" in codes:
                self.invalidate("The assembly location changed. Refresh before applying changes.")
            elif "ASSEMBLY_LAYOUT_STALE" in codes:
                self.invalidate(reason)
            else:
                self.status = reason
            return
        self.draft.clear()
        self.invalidate("Fitting applied. Refresh to reload it.")
        if self.refresh() and relocation_revision == self.relocation_revision:
            self.status = "Fitting applied."

    def refresh_presets(self):
        if self.stale:
            return
        self.preview = None
        self.presets_loaded = False
        generation = self.generation
        result = self.remote.list_assembly_presets(self.assembly_id)
        if self.generation != generation:
            return
        if not result.get("success"):
            self.status = _assembly_fitting_diagnostic(result, "Unable to load presets.")
            return
        self.presets = result.get("data", {}).get("presets", [])
        self.presets_loaded = True
        if not any(row["presetID"] == self.selected_preset for row in self.presets):
            self.selected_preset = None

    def preset_action(self, action, name=""):
        if self.stale or self.draft:
            self.status = "Refresh and finish the fitting draft first."
            return
        self.preview = None
        name = name.strip()
        if action != "save" and self.selected_preset is None:
            self.status = "Select a preset first."
            return
        if action in ("save", "rename") and not name:
            self.status = "Enter a preset name."
            return
        relocation_revision = self.relocation_revision
        if action == "save":
            result = self.remote.save_assembly_preset(self.assembly_id, name)
        elif action == "rename":
            result = self.remote.rename_assembly_preset(self.assembly_id, self.selected_preset, name)
        else:
            result = self.remote.delete_assembly_preset(self.assembly_id, self.selected_preset)
        if relocation_revision != self.relocation_revision:
            return
        if result.get("success"):
            self.selected_preset = result.get("data", {}).get("presetID") if action != "delete" else None
            self.refresh_presets()
            if relocation_revision == self.relocation_revision:
                self.status = {"save": "Preset saved.", "rename": "Preset renamed.", "delete": "Preset deleted."}[action]
        else:
            self.status = _assembly_fitting_diagnostic(result, "Preset change rejected.")

    def preview_preset(self):
        self.preview = None
        if not self.editable or self.draft or self.selected_preset is None:
            return
        generation = self.generation
        preview = self.remote.preview_assembly_preset(self.assembly_id, self.selected_preset)
        if self.generation != generation:
            return
        self.preview = preview
        self.status = "Preset preview ready." if self.can_apply_preset else _assembly_fitting_diagnostic(
            self.preview, "Preset cannot be applied.")

    def apply_preset(self):
        if not self.can_apply_preset:
            return
        token = self.preview["data"]["previewToken"]
        self.preview = None
        relocation_revision = self.relocation_revision
        result = self.remote.apply_assembly_preset(self.assembly_id, self.selected_preset, token)
        if relocation_revision != self.relocation_revision:
            return
        if result.get("success"):
            self.invalidate("Preset applied. Refresh to reload it.")
            if self.refresh() and relocation_revision == self.relocation_revision:
                self.status = "Preset applied."
        else:
            self.status = _assembly_fitting_diagnostic(result, "Preset cannot be applied. Preview again.")

    def set_module_online(self, item_id, online):
        ability = "online" if online else "offline"
        if self.stale or self.draft or ability not in self.module_abilities(item_id):
            return
        relocation_revision = self.relocation_revision
        self.remote.activate_ability(self.assembly_id, item_id, ability)
        if relocation_revision != self.relocation_revision:
            return
        self.invalidate("Module power updated. Refresh to reload it.")
        if self.refresh() and relocation_revision == self.relocation_revision:
            self.status = "Module brought online." if online else "Module brought offline."

    def module_abilities(self, item_id):
        return self.installed.get(item_id, {}).get("abilities", ())

    def can_open_recipes(self, item_id):
        snapshot = self.snapshot or {}
        return (not self.stale and not self.draft and snapshot.get("assembly_status") == _ASSEMBLY_FITTING_ONLINE and
                snapshot.get("module_online", {}).get(item_id, False) and
                "digital_chemistry_list_recipes" in self.module_abilities(item_id))

    def set_local_assembly_power(self):
        status = (self.snapshot or {}).get("assembly_status")
        if (self.type_id not in _ASSEMBLY_FITTING_LOCAL_TYPES or self.stale or self.draft or
                status not in (_ASSEMBLY_FITTING_ONLINE, _ASSEMBLY_FITTING_OFFLINE)):
            self.status = "Refresh and apply or discard the draft before changing assembly power."
            return False
        relocation_revision = self.relocation_revision
        result = self.remote.set_local_assembly_fitting_power(self.assembly_id, status == _ASSEMBLY_FITTING_OFFLINE)
        if relocation_revision != self.relocation_revision:
            return False
        if not result.get("success"):
            self.status = _assembly_fitting_diagnostic(result, "Could not change assembly power.")
            return False
        return True


def _evejs_install_3712181_smart_assembly_fitting(namespace):
    """Keep the stock assembly layout and its service available independently."""
    try:
        window_type = namespace["AssemblyDockablePanel"]
        if getattr(window_type._layout, "_evejs_assembly_fitting", False):
            return
        from carbonui.control.button import Button
        from carbonui.control.scrollContainer import ScrollContainer
        from carbonui.control.singlelineedits.singleLineEditText import SingleLineEditText
        from carbonui.primitives.fill import Fill

        Align, Container = namespace["Align"], namespace["Container"]
        Label, evetypes = namespace["EveLabelMediumBold"], namespace["evetypes"]
        flag_cargo = namespace["inv_const"].flagCargo
        original_layout = window_type._layout
        original_close = window_type.Close
        original_session = window_type.OnSessionChanged
    except Exception:
        _assembly_fitting_log.exception("Cannot install the assembly fitting view")
        return

    def runtime(name):
        return namespace.get(name, getattr(builtins, name, None))

    def cargo():
        session = runtime("session")
        ship_id = session.shipid
        inventory = runtime("sm").GetService("invCache").GetInventoryFromId(ship_id)
        rows = [row for row in inventory.List(flag_cargo)
                if _assembly_fitting_value(row, "ownerID") == session.charid]
        return ship_id, flag_cargo, rows

    def name_for(type_id):
        try:
            return escape(evetypes.GetName(type_id))
        except Exception:
            return "Type {}".format(type_id)

    def button(parent, label, action, width=105, align=None):
        return Button(parent=parent, align=align or Align.TOLEFT, width=width, height=27, padRight=5,
                      label=label, func=lambda *_args: action())

    def label(parent, value, align=None):
        return Label(parent=parent, align=align or Align.TOTOP, text=value, top=4)

    class FittingPanel(Container):
        __notifyevents__ = ["OnSmartAssemblyFittingChanged", "OnSmartAssemblyRelocationChanged"]

        def __init__(self, window, parent=None):
            self._standalone = parent is not None
            super().__init__(parent=parent if self._standalone else window.sr.main, align=Align.TOALL, idx=0,
                             padTop=0 if self._standalone else 64, padBottom=0 if self._standalone else 32)
            self._window = window
            window._evejs_assembly_fitting_panel = self
            self._notifying = False
            self._recipe_host = None
            self._recipe_binding = None
            self._release_recipe_inventory = None
            self._recipe_selection_states = {}
            self._active_recipe = None
            self._recipe_to_restore = None
            self._preset_preview_to_restore = None
            self._handled_relocation_revision = None
            self._refresh_after_relocation = False
            self._closing = False
            self._assembly_state_signal = None
            self._model_preview = None
            self._model_preview_task = None
            self._model_preview_geometry = None
            self._model_preview_host = None
            self._model_preview_status = None
            self._content = None
            self._model = _SmartAssemblyFitting3712181(window.controller.item_id, window.controller.type_id,
                                                     runtime("sm").RemoteSvc("creation"), cargo)
            self._selected_item = None
            self._hardpoint = None
            self._position = (0, 0, 0)
            self._rotation = (0, 0, 0)
            self._busy = False
            self._pending_delete = None
            Fill(bgParent=self, color=(0.06, 0.065, 0.07, 0.98))
            bar = Container(parent=self, align=Align.TOTOP, height=32, padding=(12, 8, 12, 0))
            label(bar, "Fit Modules", Align.CENTERLEFT)
            button(bar, "Close fitting", window.Close if self._standalone else self.Close, align=Align.TORIGHT)
            button(bar, "Refresh", lambda: self._run(self._refresh), align=Align.TORIGHT)
            self._assembly_power = None
            if self._model.type_id in _ASSEMBLY_FITTING_LOCAL_TYPES:
                self._assembly_power = button(bar, "Take assembly offline", lambda: self._run(self._toggle_assembly_power),
                                              width=165, align=Align.TORIGHT)
            self._status = label(self, "")
            self._status.padding = (12, 0, 12, 0)
            content = Container(parent=self, align=Align.TOALL, padding=(12, 8, 12, 6))
            self._content = content
            fitting = Container(parent=content, align=Align.TOLEFT, width=415, padRight=12)
            presets = Container(parent=content, align=Align.TOALL)

            label(fitting, "Installed and compatible cargo modules")
            self._items = ScrollContainer(parent=fitting, align=Align.TOTOP, height=106, top=5)
            self._grid_layer = label(fitting, "")
            self._grid = ScrollContainer(parent=fitting, align=Align.TOTOP, height=89, top=2)
            self._transform = Container(parent=fitting, align=Align.TOTOP, height=64, top=4)
            edit = Container(parent=fitting, align=Align.TOTOP, height=31)
            self._queue = button(edit, "Stage placement", lambda: self._run(self._stage), 135)
            self._remove = button(edit, "Stage removal", lambda: self._run(self._remove_selected), 128)
            draft = Container(parent=fitting, align=Align.TOTOP, height=31)
            self._apply = button(draft, "Apply fitting", lambda: self._run(self._model.commit))
            self._discard = button(draft, "Discard draft", lambda: self._run(self._model.discard))
            self._power = button(draft, "Toggle power", lambda: self._run(self._toggle_power))
            self._recipe_button = button(fitting, "Open fitted recipes", lambda: self._run(self._open_recipes), 162, Align.TOTOP)
            self._draft_text = label(fitting, "")

            label(presets, "Presets")
            self._preset_selection = ScrollContainer(parent=presets, align=Align.TOTOP, height=100, top=5)
            self._preset_name = SingleLineEditText(parent=presets, align=Align.TOTOP, height=28,
                                                   top=5, hintText="Preset name", maxLength=50)
            actions = Container(parent=presets, align=Align.TOTOP, height=31, top=4)
            self._save = button(actions, "Save", lambda: self._run(lambda: self._preset_edit("save")), 66)
            self._rename = button(actions, "Rename", lambda: self._run(lambda: self._preset_edit("rename")), 80)
            self._delete = button(actions, "Delete", lambda: self._run(self._delete_preset), 72)
            preview = Container(parent=presets, align=Align.TOTOP, height=31)
            self._preview = button(preview, "Preview", lambda: self._run(self._model.preview_preset), 85)
            self._apply_preset = button(preview, "Apply preset", lambda: self._run(self._model.apply_preset))
            self._preset_preview = label(presets, "")

            self._controller_panel = Container(parent=presets, align=Align.TOTOP, height=58, top=5)
            self._controller_panel.display = False
            self._controller_status = label(self._controller_panel, "")
            controller_actions = Container(parent=self._controller_panel, align=Align.TOTOP, height=30, top=4)
            self._controller_mount = button(controller_actions, "Install", lambda: self._run(self._mount_controller))
            self._controller_remove = button(controller_actions, "Remove", lambda: self._run(self._remove_controller))

            self._booster_panel = Container(parent=presets, align=Align.TOTOP, height=175, top=5)
            self._booster_panel.display = False
            self._booster_title = label(self._booster_panel, "External Thrusters")
            self._booster_cargo = Container(parent=self._booster_panel, align=Align.TOTOP, height=29, top=3)
            self._booster_source = None
            self._booster_rows = ScrollContainer(parent=self._booster_panel, align=Align.TOTOP, height=120, top=3)

            self._model_preview_button = button(presets, "3D preview", self._toggle_model_preview, 105, Align.TOTOP)
            self._model_preview_button.display = False
            self._model_preview_status = label(presets, "")
            self._model_preview_host = Container(parent=presets, align=Align.TOALL, padTop=4)
            self._model_preview_host.display = False

            try:
                runtime("sm").RegisterNotify(self)
                self._notifying = True
            except Exception:
                _assembly_fitting_log.exception("Cannot subscribe to assembly fitting changes")
            try:
                state_signal = getattr(window.controller, "on_state_changed", None)
                if state_signal is not None:
                    state_signal.connect(self._on_assembly_state_changed)
                    self._assembly_state_signal = state_signal
            except Exception:
                _assembly_fitting_log.exception("Cannot subscribe to assembly power changes")

        def _refresh(self):
            preset_preview = self._restorable_preset_preview()
            initial = self._model.snapshot is None
            if not self._model.refresh():
                return
            self._retire_relocation_views(preset_preview, initial=initial)
            if self._standalone:
                self._window.controller.state = self._model.snapshot["assembly_status"]
            relocation_revision = self._model.relocation_revision
            try:
                self._model.refresh_presets()
            except Exception:
                _assembly_fitting_log.exception("Could not load one assembly's presets")
                if self._model.relocation_revision == relocation_revision:
                    self._model.status = "Presets unavailable. Fitting can still be edited."

        def _run(self, operation):
            if self._busy or self._closing or self.destroyed:
                return
            self._busy = True
            model = self._model
            relocation_revision = model.relocation_revision
            preset_preview = self._restorable_preset_preview()
            try:
                operation()
                self._retire_relocation_views(preset_preview)
                if not self._refresh_after_relocation and not self._closing and not self.destroyed:
                    self._restore_relocation_views()
                    self._refresh_hardpoint()
            except Exception as error:
                _assembly_fitting_log.exception("Assembly fitting operation failed")
                if relocation_revision == model.relocation_revision and model.relocation_phase in (None, "anchored"):
                    reason = getattr(error, "msg", None)
                    model.preview = None
                    model.status = str(reason or "Operation failed. Refresh and try again.")
            finally:
                self._busy = False
            self._render_or_refresh()

        def _render_or_refresh(self):
            if self._busy or self._closing or self.destroyed:
                return
            if self._refresh_after_relocation:
                self._refresh_after_relocation = False
                self._run(self._refresh)
            else:
                self._render_safely()

        def _render_safely(self):
            try:
                self._render()
            except Exception:
                _assembly_fitting_log.exception("Could not display assembly fitting")
                self._status.text = "Unable to display part of this fitting. Refresh to retry."

        def _choose_item(self, item_id):
            def select():
                if self._model.stale:
                    return
                if self._recipe_to_restore and item_id != self._recipe_to_restore[0]:
                    self._recipe_to_restore = None
                self._selected_item = item_id
                if not self._model.exterior_item(item_id):
                    self._position, self._rotation = self._model.edit_position(item_id)

            self._run(select)

        def _refresh_hardpoint(self):
            if self._recipe_host is not None:
                return
            self._hardpoint = None
            model, item_id = self._model, self._selected_item
            if model.stale or model.installed.get(item_id, {}).get("type_id") != 95302:
                return
            generation = model.generation
            try:
                result = model.remote.get_chemistry_hardpoint(model.assembly_id, item_id)
                if model.generation == generation and result.get("success"):
                    data = result["data"]
                    if (data["host_id"], data["module_item_id"], data["slot_id"]) == (model.assembly_id, item_id, "controller"):
                        self._hardpoint = data
            except Exception:
                _assembly_fitting_log.debug("Could not read the selected assembly's Chemistry hardpoint", exc_info=True)

        def _mount_controller(self):
            data = self._hardpoint or {}
            sources = data.get("eligible_items", ())
            if data.get("can_install") and sources:
                self._edit_controller("replace" if data.get("installed") else "install", sources[0]["item_id"])

        def _remove_controller(self):
            data = self._hardpoint or {}
            if data.get("can_edit") and data.get("installed"):
                self._edit_controller("remove", None)

        def _edit_controller(self, operation, source_item_id):
            model, data = self._model, self._hardpoint
            if model.stale or model.draft or data["module_item_id"] != self._selected_item:
                return
            relocation_revision = model.relocation_revision
            try:
                result = model.remote.edit_chemistry_hardpoint(model.assembly_id, self._selected_item, data["slot_id"],
                                                              operation, data["revision"], source_item_id)
            except Exception:
                if relocation_revision == model.relocation_revision:
                    model.status = "Could not change the Cycle Controller. Refresh and try again."
                _assembly_fitting_log.debug("Could not edit the selected assembly's Chemistry hardpoint", exc_info=True)
                return
            if relocation_revision != model.relocation_revision:
                return
            model.status = "Cycle Controller fitting updated." if result.get("success") else _assembly_fitting_hardpoint_status(
                result.get("error"), "Cycle Controller fitting was rejected.")

        def _render_hardpoint(self, clean):
            data = self._hardpoint or {}
            self._controller_panel.display = bool(data) and not self._model.stale
            if not self._controller_panel.display:
                return
            try:
                installed = data.get("installed")
                title = installed.get("name", "Cycle Controller I") if installed else "Cycle Controller slot empty"
                status = _assembly_fitting_hardpoint_status(data.get("blocker"), "")
                available = bool(data.get("eligible_items"))
                if not status and data.get("can_install") and not available:
                    status = "No controller in ship cargo."
                if not status and installed:
                    status = ("Raises host EM during Chemistry work" if installed.get("active")
                              else "Pilot disabled")
                self._controller_status.text = escape(title + (" · " + status if status else ""))
                self._controller_mount.SetLabel("Replace" if installed else "Install")
                for control, enabled in ((self._controller_mount, data.get("can_install") and available),
                                         (self._controller_remove, data.get("can_edit") and installed)):
                    (control.Enable if clean and enabled else control.Disable)()
            except Exception:
                self._controller_panel.display = False
                _assembly_fitting_log.debug("Could not display the selected assembly's Chemistry hardpoint", exc_info=True)

        def _stage_booster(self, engine_id, slot):
            source_id = self._booster_source.GetValue() if self._booster_source is not None else None
            self._model.stage_thruster(engine_id, slot, source_id)

        def _render_boosters(self):
            model, engine_id = self._model, self._selected_item
            slots = model.booster_slots(engine_id)
            self._booster_panel.display = bool(slots) and not model.stale
            if not self._booster_panel.display:
                return
            sources = model.thruster_sources()
            previous = self._booster_source.GetValue() if self._booster_source is not None else None
            self._booster_cargo.Flush()
            self._booster_source = None
            self._booster_rows.Flush()
            if sources and model.editable:
                try:
                    from carbonui.control.combo import Combo

                    options = [("{} ×{} · Stack {}".format(name_for(row[0]), row[1], item_id), item_id)
                               for item_id, row in sources.items()]
                    self._booster_source = Combo(parent=self._booster_cargo, align=Align.TOTOP, options=options,
                                                 select=previous if previous in sources else options[0][1])
                except Exception:
                    _assembly_fitting_log.exception("Could not display cargo for assembly booster slots")
            elif model.editable:
                label(self._booster_cargo, "No External Thrusters available in ship cargo.")
            else:
                label(self._booster_cargo, "Take the assembly offline to edit booster slots.")
            for slot, attached in slots.items():
                row = Container(parent=self._booster_rows, align=Align.TOTOP, height=28)
                pending = model.pending_thruster(engine_id, slot)
                detached = attached is not None and model.draft.get(attached, {}).get("op") == "detach"
                title = ("Attachment staged" if pending is not None else "Detachment staged" if detached else
                         "External Thruster" if attached is not None else "Empty")
                label(row, "Booster {} · {}".format(slot + 1, title), Align.TOLEFT)
                if model.editable and (attached is not None or pending is not None):
                    action_label = "Undo" if pending is not None or detached else "Stage detachment"
                    button(row, action_label, lambda slot=slot: self._run(lambda: model.detach_thruster(engine_id, slot)),
                           130, Align.TORIGHT)
                if model.editable and self._booster_source is not None and (attached is None or detached) and pending is None:
                    button(row, "Stage attachment", lambda slot=slot: self._run(lambda: self._stage_booster(engine_id, slot)),
                           130, Align.TORIGHT)

        def _choose_preset(self, row):
            if self._busy or self._model.stale or row not in self._model.presets:
                return
            self._preset_preview_to_restore = None
            self._model.selected_preset = row["presetID"]
            self._model.preview = None
            self._preset_name.SetValue(row["name"])
            self._pending_delete = None
            self._model.status = ""
            self._render_safely()

        def _stage(self):
            self._model.stage(self._selected_item, self._position, self._rotation)

        def _remove_selected(self):
            self._model.remove(self._selected_item)

        def _toggle_power(self):
            online = self._model.snapshot["module_online"].get(self._selected_item, False)
            self._model.set_module_online(self._selected_item, not online)

        def _toggle_assembly_power(self):
            if self._model.set_local_assembly_power():
                self._refresh()

        def _preset_edit(self, action):
            self._pending_delete = None
            self._model.preset_action(action, self._preset_name.GetValue(registerHistory=False))

        def _delete_preset(self):
            if self._pending_delete != self._model.selected_preset:
                self._pending_delete = self._model.selected_preset
                self._model.status = "Press Delete again to confirm."
                return
            self._preset_edit("delete")

        def _step(self, axis, delta, rotate=False):
            if self._busy or self._model.stale:
                return
            values = list(self._rotation if rotate else self._position)
            values[axis] = (values[axis] + delta) % 360 if rotate else values[axis] + delta
            if rotate:
                self._rotation = tuple(values)
            else:
                self._position = tuple(values)
            self._render_grid()

        def _choose_cell(self, cell):
            if self._busy or self._model.stale:
                return
            self._position = cell
            self._render_grid()

        def _render_grid(self):
            self._grid.Flush()
            self._transform.Flush()
            if self._model.exterior_item(self._selected_item):
                self._grid_layer.text = "Mounted on an exterior booster slot."
                return
            cells = self._model.cells
            if not cells:
                self._grid_layer.text = ""
                return
            placed = self._model.footprint(self._selected_item, self._position, self._rotation)
            layer = self._position[2]
            layers = {cell[1] for cell in cells if cell[2] == layer}
            self._grid_layer.text = "Fitting grid · Z {}{}".format(layer, "" if layers else "  (outside grid)")
            selected_row = None
            for y in sorted(layers):
                row = Container(parent=self._grid, align=Align.TOTOP, height=27)
                label(row, "Y {}".format(y), Align.TOLEFT)
                for cell in sorted(cell for cell in cells if cell[1:] == (y, layer)):
                    marker = "●" if cell == self._position else "■" if cell in placed else "·"
                    button(row, "{} {}".format(cell[0], marker), lambda cell=cell: self._choose_cell(cell), 39)
                    if cell == self._position:
                        selected_row = row
            if selected_row is not None:
                try:
                    self._grid.ScrollToRevealChildVertical(selected_row)
                except Exception:
                    _assembly_fitting_log.debug("Could not scroll to the selected fitting cell", exc_info=True)
            for values, rotate in ((self._position, False), (self._rotation, True)):
                row = Container(parent=self._transform, align=Align.TOTOP, height=30)
                for axis, value in enumerate(values):
                    step = 90 if rotate else 1
                    delta_button = lambda delta, axis=axis, rotate=rotate: self._step(axis, delta, rotate)
                    button(row, "−", lambda run=delta_button, step=step: run(-step), 30)
                    label(row, "{} {}{}".format(_ASSEMBLY_FITTING_AXES[axis].upper(), value, "°" if rotate else ""), Align.TOLEFT)
                    button(row, "+", lambda run=delta_button, step=step: run(step), 30)

        def _render(self):
            model = self._model
            self._status.text = escape(model.status)
            self._items.Flush()
            snapshot = model.snapshot or {}
            power_by_item = snapshot.get("module_online", {})
            ready = snapshot.get("assembly_status") == _ASSEMBLY_FITTING_ONLINE
            items = []
            for item_id, row in model.installed.items():
                if "online" in model.module_abilities(item_id) or "offline" in model.module_abilities(item_id):
                    state = ("Online" if ready else "Power enabled") if power_by_item.get(item_id) else "Offline"
                else:
                    state = "Passive"
                source = "Exterior booster slot" if model.exterior_item(item_id) else "Fitted · " + state
                items.append((item_id, row["type_id"], source))
            items += [(item_id, row[0], "Cargo ×{}".format(row[1])) for item_id, row in model.cargo.items()
                      if not model.exterior_item(item_id)]
            for item_id, type_id, source in items:
                try:
                    prefix = "● " if item_id == self._selected_item else ""
                    button(self._items, "{}{} · {}".format(prefix, name_for(type_id), source),
                           lambda item_id=item_id: self._choose_item(item_id), 335, Align.TOTOP)
                except Exception:
                    _assembly_fitting_log.exception("Could not display one fitting module")
            if not items:
                label(self._items, "No compatible modules in ship cargo.")
            self._render_grid()
            self._draft_text.text = "{} staged change{}".format(len(model.draft), "" if len(model.draft) == 1 else "s")

            self._preset_selection.Flush()
            for row in model.presets:
                try:
                    prefix = "● " if row["presetID"] == model.selected_preset else ""
                    button(self._preset_selection, prefix + escape(row["name"]), lambda row=row: self._choose_preset(row),
                           220, Align.TOTOP)
                except Exception:
                    _assembly_fitting_log.exception("Could not display one fitting preset")
            if not model.presets:
                label(self._preset_selection, "No saved presets.")
            data = (model.preview or {}).get("data", {}) or {}
            details = []
            for change in data.get("moduleChanges", []):
                try:
                    text = "{} {}".format(escape(change["action"].capitalize()), name_for(change["typeID"]))
                    placement = change.get("after") or change.get("before")
                    if placement and placement.get("position"):
                        text += " at {}".format(_assembly_fitting_xyz(placement["position"]))
                    details.append(text)
                except Exception:
                    _assembly_fitting_log.exception("Could not display one assembly preset change")
            for missing in data.get("missing", []):
                try:
                    details.append("Missing {} × {}".format(escape(str(missing["quantity"])), name_for(missing["typeID"])))
                except Exception:
                    _assembly_fitting_log.exception("Could not display one missing assembly preset module")
            self._preset_preview.text = "<br>".join(details) or ("No fitting changes." if model.can_apply_preset else "")
            clean = not model.stale and not model.draft
            self._render_hardpoint(clean)
            self._render_boosters()
            if self._assembly_power is not None:
                self._assembly_power.SetLabel("Take assembly offline" if ready else "Bring assembly online")
                if clean and snapshot.get("assembly_status") in (_ASSEMBLY_FITTING_OFFLINE, _ASSEMBLY_FITTING_ONLINE):
                    self._assembly_power.Enable()
                else:
                    self._assembly_power.Disable()
            abilities = model.module_abilities(self._selected_item)
            next_power = "offline" if power_by_item.get(self._selected_item, False) else "online"
            self._power.display = "online" in abilities or "offline" in abilities
            self._recipe_button.display = "digital_chemistry_list_recipes" in abilities
            interior = not model.exterior_item(self._selected_item)
            for control, enabled in (
                (self._queue, model.editable and interior and bool(model.item_type(self._selected_item))),
                (self._remove, model.editable and interior and (self._selected_item in model.installed or self._selected_item in model.draft)),
                (self._apply, model.editable and bool(model.draft)), (self._discard, bool(model.draft)),
                (self._power, clean and next_power in abilities),
                (self._recipe_button, model.can_open_recipes(self._selected_item)),
                (self._save, clean), (self._rename, clean and bool(model.selected_preset)),
                (self._delete, clean and bool(model.selected_preset)),
                (self._preview, model.editable and clean and bool(model.selected_preset)),
                (self._apply_preset, model.can_apply_preset),
            ):
                (control.Enable if enabled else control.Disable)()
            geometry = model.preview_geometry
            self._model_preview_button.display = geometry is not None
            if self._model_preview is not None and self._model_preview_geometry != geometry:
                self._close_model_preview()

        def _toggle_model_preview(self):
            if self._model_preview is not None:
                self._close_model_preview()
                return
            geometry = self._model.preview_geometry
            if geometry is None or self.destroyed:
                return
            try:
                import uthread2
                from eve.client.script.ui.shared.preview import PreviewContainer

                if evetypes.GetGraphicID(self._model.type_id) != geometry[0]:
                    raise ValueError("Assembly graphic differs from the fitting layout")
                self._model_preview_geometry = geometry
                self._model_preview_status.text = "Loading 3D preview…"
                self._model_preview_host.display = True
                self._model_preview = PreviewContainer(parent=self._model_preview_host, align=Align.TOALL,
                                                       OnStopLoading=self._model_preview_loaded)
                self._model_preview_task = uthread2.start_tasklet(self._load_model_preview, self._model_preview)
            except Exception:
                _assembly_fitting_log.exception("Could not open the assembly model preview")
                self._close_model_preview("3D preview unavailable. Use the fitting grid.")

        def _load_model_preview(self, preview):
            try:
                from evegraphics.utils import BuildSOFDNAFromTypeID

                dna = BuildSOFDNAFromTypeID(self._model.type_id)
                if not dna:
                    raise ValueError("Assembly model is unavailable")
                if not self.destroyed and self._model_preview is preview:
                    preview.PreviewSofDna(dna)
            except Exception:
                _assembly_fitting_log.exception("Could not load the assembly model")
                if not self.destroyed and self._model_preview is preview:
                    self._model_preview_loaded(preview, False)

        def _model_preview_loaded(self, preview, success):
            if self.destroyed or self._model_preview is not preview:
                return
            # A stock device reset can reload the same preview context.
            try:
                model = preview.context.GetModel() if success and preview.context else None
            except Exception:
                _assembly_fitting_log.exception("Could not read the assembly preview model")
                model = None
            self._model_preview_host.display = model is not None
            if model is None:
                self._model_preview_status.text = "3D preview unavailable. Use the fitting grid."
                return
            try:
                from frontier.creation.client.scene import overlay
                from frontier.creation.client.scene.shell import FOCUSED_SHELL_COLOR, HullShell
                from frontier.creation.common.model import Quaternion

                model.FreezeHighDetailMesh()
                origin = self._model_preview_geometry[1]
                root = overlay.part_root("assembly_fitting_cells", (0.0, 0.0, 0.0), Quaternion(0.0, 0.0, 0.0, 1.0))
                root.effectChildren.append(overlay.cell_dots("assembly_cells", sorted(self._model.cells),
                                                             overlay.FITTING_CELL_COLOR, origin))
                preview.sceneContainer.AddToScene(root, clear=False)
                HullShell(model).apply(FOCUSED_SHELL_COLOR)
                self._model_preview_status.text = ""
            except Exception:
                _assembly_fitting_log.exception("Could not display mapped assembly cells")
                self._model_preview_status.text = "3D cells unavailable. Use the fitting grid."

        def _close_model_preview(self, status=""):
            task = self._model_preview_task
            preview = self._model_preview
            self._model_preview_task = None
            self._model_preview = None
            self._model_preview_geometry = None
            if task is not None:
                try:
                    if task.is_alive():
                        task.kill()
                except Exception:
                    _assembly_fitting_log.exception("Could not stop the assembly preview load")
            if preview is not None:
                try:
                    if not preview.destroyed:
                        preview.Close()
                except Exception:
                    _assembly_fitting_log.exception("Could not close the assembly model preview")
            if self._model_preview_host is not None:
                try:
                    self._model_preview_host.Flush()
                except Exception:
                    _assembly_fitting_log.exception("Could not release the assembly preview controls")
                self._model_preview_host.display = False
            if self._model_preview_status is not None:
                self._model_preview_status.text = status

        def OnSmartAssemblyFittingChanged(self, assembly_id, snapshot):
            model = self._model
            revision = snapshot.get("relocation_revision") if isinstance(snapshot, dict) else None
            if (assembly_id != model.assembly_id or self._closing or model.relocation_phase not in (None, "anchored") or
                    (type(revision) is int and model.relocation_revision is not None and
                     revision < model.relocation_revision)):
                return
            model.invalidate()
            if not self._on_assembly_state_changed():
                self._render_or_refresh()

        def _on_assembly_state_changed(self):
            if (not self._closing and self._model.relocation_phase == "anchored" and
                    (self._recipe_to_restore is not None or self._preset_preview_to_restore is not None)):
                self._refresh_after_relocation = True
                self._render_or_refresh()
                return True
            return False

        def OnSmartAssemblyRelocationChanged(self, assembly_id, phase, revision):
            model = self._model
            if self._closing or self.destroyed or assembly_id != model.assembly_id:
                return
            preset_preview = self._restorable_preset_preview()
            if not model.observe_relocation(phase, revision):
                return
            self._refresh_after_relocation = phase == "anchored"
            self._retire_relocation_views(preset_preview)
            self._render_or_refresh()

        def _restorable_preset_preview(self):
            return self._model.selected_preset if self._model.can_apply_preset else None

        def _retire_relocation_views(self, preset_preview, initial=False):
            revision = self._model.relocation_revision
            if self._handled_relocation_revision == revision:
                return
            self._handled_relocation_revision = revision
            if initial:
                return
            if self._active_recipe is not None:
                self._recipe_to_restore = self._active_recipe
            if preset_preview is not None:
                self._preset_preview_to_restore = preset_preview
            for item_id, (service, selection) in self._recipe_selection_states.items():
                states = getattr(service, "_selection_states_by_facility", {})
                if states.get(item_id) is selection:
                    states.pop(item_id, None)
            self._recipe_selection_states.clear()
            try:
                self._close_recipes()
            except Exception:
                _assembly_fitting_log.exception("Could not close the relocated assembly recipe page")
            self._close_model_preview()
            self._hardpoint = None
            self._pending_delete = None
            self._selected_item = None
            self._position = (0, 0, 0)
            self._rotation = (0, 0, 0)
            self._preset_name.SetValue("")

        def _restore_relocation_views(self):
            model = self._model
            if model.stale:
                return
            preset_id = self._preset_preview_to_restore
            if preset_id is not None and model.presets_loaded and model.editable and not model.draft:
                revision = model.relocation_revision
                row = next((row for row in model.presets if row["presetID"] == preset_id), None)
                if row is not None:
                    model.selected_preset = preset_id
                    self._preset_name.SetValue(row["name"])
                    model.preview_preset()
                    if revision != model.relocation_revision:
                        return
                    if not model.can_apply_preset:
                        model.selected_preset = None
                        model.preview = None
                        self._preset_name.SetValue("")
                self._preset_preview_to_restore = None
            if self._recipe_to_restore is None:
                return
            item_id, type_id = self._recipe_to_restore
            if (model.installed.get(item_id, {}).get("type_id") != type_id or
                    "digital_chemistry_list_recipes" not in model.module_abilities(item_id)):
                self._recipe_to_restore = None
            elif model.can_open_recipes(item_id):
                self._selected_item = item_id
                self._position, self._rotation = model.edit_position(item_id)
                self._open_recipes()

        def _leave_recipes(self):
            self._recipe_to_restore = None
            self._close_recipes()

        def _open_recipes(self):
            model, item_id = self._model, self._selected_item
            if self._recipe_host is not None or not model.can_open_recipes(item_id):
                return
            from frontier.digitalchemistry.client.facility import resolve_client_facility

            generation, relocation_revision = model.generation, model.relocation_revision
            type_id = model.installed[item_id]["type_id"]
            services = runtime("sm")
            service = services.GetService("digitalChemistry")
            facility = resolve_client_facility(model.assembly_id, item_id, type_id)
            if self._closing or self.destroyed or model.generation != generation:
                return
            overlay = Container(parent=self, align=Align.TOALL, idx=0, padding=(12, 8, 12, 6))
            self._recipe_host = overlay
            service._facilities[item_id] = facility
            self._recipe_binding = (service, item_id, facility)

            def still_open():
                return not self._closing and self._recipe_host is overlay and model.relocation_revision == relocation_revision

            def guard(action):
                def guarded(*args, **kwargs):
                    if still_open():
                        return action(*args, **kwargs)
                return guarded

            # Native discontinue and jettison can wait for a confirmation after the
            # original action started. Fence the service dispatch as well.
            class RecipeServiceBinding:
                def __init__(self, service):
                    self._service = service

                def __getattr__(self, name):
                    value = getattr(self._service, name)
                    return guard(value) if name in ("start", "complete", "discontinue", "jettison") else value

            try:
                toolbar = Container(parent=overlay, align=Align.TOTOP, height=32)
                button(toolbar, "Back to fitting", guard(self._leave_recipes), 130, Align.TORIGHT)
                label(toolbar, "Fitted recipes", Align.CENTERLEFT)
                controller = namespace["RecipePageController"](creation_id=model.assembly_id,
                    facility_id=item_id, facility_type_id=type_id)
                selection = getattr(controller, "_selection_state", None)
                if not still_open():
                    close = getattr(controller, "close", None)
                    if close is not None:
                        close()
                    states = getattr(service, "_selection_states_by_facility", {})
                    if selection is not None and states.get(item_id) is selection:
                        states.pop(item_id, None)
                    return
                if selection is not None:
                    self._recipe_selection_states[item_id] = (service, selection)
                release_inventory = _assembly_fitting_bind_recipe_cargo(
                    controller, model, facility, services, runtime("session"), namespace["inv_const"])
                if not still_open():
                    if release_inventory is not None:
                        release_inventory()
                    close = getattr(controller, "close", None)
                    if close is not None:
                        close()
                    return
                self._release_recipe_inventory = release_inventory
                native_service = getattr(controller, "_service", None)
                if native_service is not None:
                    controller._service = RecipeServiceBinding(native_service)
                for name in ("start", "withdraw", "discontinue", "select_recipe", "assign_slot",
                             "add_dropped_stacks", "set_stack_checked", "clear_slot", "set_multiplier"):
                    action = getattr(controller, name, None)
                    if action is not None:
                        setattr(controller, name, guard(action))
                page = namespace["DigitalChemistryRecipePage"](parent=overlay, align=Align.TOALL,
                    controller=controller, assembly_controller=self._window.controller)
                if still_open():
                    self._active_recipe = (item_id, type_id)
                    self._recipe_to_restore = None
                    self._content.display = False
                elif not page.destroyed:
                    page.Close()
            except Exception:
                if self._recipe_host is overlay:
                    self._close_recipes()
                raise

        def _close_recipes(self):
            overlay, self._recipe_host = self._recipe_host, None
            binding, self._recipe_binding = self._recipe_binding, None
            release_inventory, self._release_recipe_inventory = self._release_recipe_inventory, None
            self._active_recipe = None
            try:
                if overlay is not None and not overlay.destroyed:
                    overlay.Close()
            finally:
                if release_inventory is not None:
                    try:
                        release_inventory()
                    except Exception:
                        _assembly_fitting_log.exception("Could not release the fitted recipe inventory")
                if binding is not None:
                    service, item_id, facility = binding
                    if service._facilities.get(item_id) is facility:
                        service._facilities.pop(item_id)
                if self._content is not None and self._recipe_host is None:
                    self._content.display = True

        def Close(self):
            if self._closing or self.destroyed:
                return
            self._closing = True
            self._close_model_preview()
            try:
                self._close_recipes()
            except Exception:
                _assembly_fitting_log.exception("Could not close the fitted recipe page")
            if self._assembly_state_signal is not None:
                try:
                    self._assembly_state_signal.disconnect(self._on_assembly_state_changed)
                except Exception:
                    _assembly_fitting_log.exception("Could not unsubscribe from assembly power changes")
            if self._notifying:
                try:
                    runtime("sm").UnregisterNotify(self)
                except Exception:
                    _assembly_fitting_log.exception("Could not unregister assembly fitting notices")
                self._notifying = False
            stock = getattr(self._window, "main_container", None)
            if stock is not None and not stock.destroyed:
                stock.display = True
            super().Close()

    def close_fitting(window, remove_button=False):
        panel = getattr(window, "_evejs_assembly_fitting_panel", None)
        if panel is not None:
            try:
                panel.Close()
            except Exception:
                _assembly_fitting_log.exception("Could not close assembly fitting")
            window._evejs_assembly_fitting_panel = None
        if remove_button:
            control = getattr(window, "_evejs_assembly_fitting_button", None)
            if control is not None and not control.destroyed:
                try:
                    control.Close()
                except Exception:
                    _assembly_fitting_log.exception("Could not remove the old assembly fitting button")
            window._evejs_assembly_fitting_button = None

    def standalone_target(item_id, cr_data=None):
        if type(item_id) is not int or item_id <= 0:
            return None
        session = runtime("session")
        owner_id = getattr(session, "charid", None)
        if not owner_id or not getattr(session, "shipid", None) or not getattr(session, "solarsystemid", None):
            return None
        if cr_data is None:
            cr_data = runtime("sm").GetService("michelle").GetCrData(item_id)
        type_id = _assembly_fitting_value(cr_data, "typeID")
        status = _assembly_fitting_value(cr_data, "assembly_status")
        if (_assembly_fitting_value(cr_data, "itemID", item_id) != item_id or
                _assembly_fitting_value(cr_data, "categoryID") != namespace["inv_const"].categoryDeployable or
                type_id not in _ASSEMBLY_FITTING_LOCAL_TYPES or
                _assembly_fitting_value(cr_data, "ownerID") != owner_id or
                status not in (None, _ASSEMBLY_FITTING_OFFLINE, _ASSEMBLY_FITTING_ONLINE) or
                (status is None and type_id in _ASSEMBLY_FITTING_MISC_TYPES)):
            return None
        activation = _assembly_fitting_value(cr_data, "component_activate")
        if isinstance(activation, (tuple, list)) and activation and not activation[0]:
            return None
        return type_id, owner_id

    def standalone_window_type():
        cached = namespace.get("_evejs_assembly_standalone_fitting_window")
        if cached is not None:
            return cached
        from carbonui.control.window import Window

        class AssemblyFittingWindow(Window):
            default_windowID = "evejs_assembly_fitting"
            default_caption = "Fit Modules"
            default_width = 850
            default_height = 600
            default_minSize = (770, 520)
            __notifyevents__ = ["OnSessionChanged"]

            def ApplyAttributes(self, attributes):
                super().ApplyAttributes(attributes)
                self._target_id = _assembly_fitting_value(attributes, "assembly_item_id")
                type_id = _assembly_fitting_value(attributes, "assembly_type_id")
                owner_id = _assembly_fitting_value(attributes, "assembly_owner_id")
                self._notifying = False
                self.controller = namespace["AssemblyController"](
                    self._target_id, type_id, owner_id, None)
                panel = FittingPanel(self, parent=self.GetMainArea())
                try:
                    runtime("sm").RegisterNotify(self)
                    self._notifying = True
                except Exception:
                    _assembly_fitting_log.exception("Could not watch the fitting window session")
                panel._run(panel._refresh)

            def OnSessionChanged(self, _remote, _session, change):
                if any(key in change for key in _ASSEMBLY_FITTING_SESSION_KEYS):
                    self.Close()

            def Close(self, *args, **kwargs):
                close_fitting(self)
                if getattr(self, "_notifying", False):
                    try:
                        runtime("sm").UnregisterNotify(self)
                    except Exception:
                        _assembly_fitting_log.exception("Could not unregister the fitting window")
                    self._notifying = False
                return super().Close(*args, **kwargs)

        namespace["_evejs_assembly_standalone_fitting_window"] = AssemblyFittingWindow
        return AssemblyFittingWindow

    def open_standalone_fitting(item_id):
        try:
            target = standalone_target(item_id)
            if target is None:
                return
            type_id, owner_id = target
            stand_alone = standalone_window_type()
            previous = stand_alone.GetIfOpen()
            if previous is not None and previous._target_id != item_id:
                previous.Close()
            stand_alone.Open(assembly_item_id=item_id, assembly_type_id=type_id, assembly_owner_id=owner_id)
        except Exception:
            _assembly_fitting_log.exception("Could not open the assembly fitting window")
            try:
                runtime("eve").Message("CustomNotify", {"notify": "Assembly fitting could not be opened."})
            except Exception:
                _assembly_fitting_log.debug("Could not show the assembly fitting error", exc_info=True)

    def fitting_context_entry(item_id, cr_data):
        if standalone_target(item_id, cr_data) is not None:
            return ["Fit Modules", open_standalone_fitting, (item_id,)]

    @wraps(original_layout)
    def layout(window, *args, **kwargs):
        close_fitting(window, remove_button=True)
        result = original_layout(window, *args, **kwargs)
        try:
            controller = window.controller
            if controller.is_owner and controller.type_id in _ASSEMBLY_FITTING_TYPES_3712181:
                assembly_id = controller.item_id

                def toggle(*_args):
                    try:
                        if window.destroyed or window.controller.item_id != assembly_id or not window.controller.is_owner:
                            return
                        old = getattr(window, "_evejs_assembly_fitting_panel", None)
                        if old is not None and not old.destroyed:
                            close_fitting(window)
                            return
                        panel = FittingPanel(window)
                        if window.main_container is not None:
                            window.main_container.display = False
                        panel._run(panel._refresh)
                    except Exception:
                        _assembly_fitting_log.exception("Could not open the assembly fitting view")
                        close_fitting(window)

                window._evejs_assembly_fitting_button = Button(parent=window.headerParent, align=Align.TOPRIGHT,
                    left=72, width=120, height=26, label="Fit Modules", func=toggle)
        except Exception:
            _assembly_fitting_log.exception("Could not attach the assembly fitting button")
        return result

    @wraps(original_close)
    def close(window, *args, **kwargs):
        close_fitting(window, remove_button=True)
        return original_close(window, *args, **kwargs)

    @wraps(original_session)
    def session_changed(window, remote, session, change):
        if any(key in change for key in _ASSEMBLY_FITTING_SESSION_KEYS):
            close_fitting(window)
        return original_session(window, remote, session, change)

    layout._evejs_assembly_fitting = True
    window_type._layout = layout
    window_type.Close = close
    window_type.OnSessionChanged = session_changed
    namespace["_evejs_assembly_fitting_context_entry"] = fitting_context_entry
