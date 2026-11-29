"""Fitting and presets for an explicitly targeted build-3712181 Mini Printer."""

import builtins
from functools import wraps
from html import escape
from itertools import product
import logging
from types import SimpleNamespace


_ASSEMBLY_FITTING_TYPE_3712181 = 87119
_ASSEMBLY_FITTING_AXES = ("x", "y", "z")
_ASSEMBLY_FITTING_OFFLINE = 1
_ASSEMBLY_FITTING_ONLINE = 2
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

    cargo = model.snapshot.get("onboard_cargo")
    if cargo is not None:
        location_id = cargo["location_id"]
        if location_id != model.assembly_id or cargo["flag_id"] != inv_const.flagCargo:
            raise ValueError("Unsupported onboard cargo location")
        onboard = invControllers.SpaceComponentInventory(itemID=location_id)
        controller.get_nearby_inventories = lambda: [onboard]
        if not cargo.get("allow_take"):
            controller._items_in_transfer_range = lambda: []

        def display_withdrawal_error(error):
            from frontier.digitalchemistry.client.utility import prompt_error_message
            from frontier.digitalchemistry.common.errors import ErrorHeaders

            prompt_error_message(error.msg, ErrorHeaders.COMPLETE, error.dict)

        controller._jettison_instead = display_withdrawal_error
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
                        inventories.append(invControllers.SpaceComponentInventory(itemID=candidate.itemID))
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
        self.preview = None
        self.selected_preset = None
        self.stale = True
        self.generation = 0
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
    def cells(self):
        snapshot = self.snapshot or {}
        part = snapshot.get("layout", {}).get("parts", {}).get(0, {})
        definition = snapshot.get("part_definitions", {}).get(str(part.get("type_id")), {})
        return {_assembly_fitting_xyz(cell) for cell in definition.get("cells", ())}

    @property
    def can_apply_preset(self):
        return bool(self.editable and not self.draft and self.preview and self.preview.get("success") and
                    (self.preview.get("data") or {}).get("previewToken"))

    def invalidate(self, status="The fitting changed. Refresh before applying changes."):
        self.preview = None
        self.stale = True
        self.generation += 1
        self.status = status

    def refresh(self):
        self.stale = True
        self.preview = None
        generation = self.generation
        snapshot = self.remote.get_creation(self.assembly_id)
        if self.generation != generation:
            return
        if (snapshot.get("item_id"), snapshot.get("type_id")) != (self.assembly_id, self.type_id):
            raise ValueError("Assembly snapshot does not match this panel")
        revision = snapshot.get("revision")
        if type(revision) is not int or revision < 0:
            raise ValueError("Assembly snapshot revision is absent")
        if self.snapshot and revision != self.snapshot["revision"]:
            self.draft.clear()
        self.snapshot = snapshot
        self.stale = False
        self.status = "" if self.editable else "Bring the assembly offline to change its fitting."
        try:
            ship_id, flag_id, rows = self.cargo_provider()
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
            self.cargo.clear()
            self.status = "Ship cargo is unavailable. Refresh to retry."
            _assembly_fitting_log.exception("Could not read cargo for assembly fitting")

    def item_type(self, item_id):
        if item_id in self.installed:
            return self.installed[item_id]["type_id"]
        return self.cargo.get(item_id, (None,))[0]

    def footprint(self, item_id, position, rotation):
        definition = self.definitions.get(str(self.item_type(item_id)))
        return _assembly_fitting_footprint(definition, position, rotation) if definition else set()

    def edit_position(self, item_id):
        placement = self.draft.get(item_id) or self.placements.get(item_id, {})
        if "position" in placement:
            return (_assembly_fitting_xyz(placement["position"]),
                    tuple(angle % 360 for angle in _assembly_fitting_xyz(placement["rotation"])))
        cells = self.cells
        origin = next((cell for cell in sorted(cells)
                       if self.footprint(item_id, cell, (0, 0, 0)) <= cells), min(cells, default=(0, 0, 0)))
        return origin, (0, 0, 0)

    def stage(self, item_id, position, rotation):
        if not self.editable or not self.item_type(item_id):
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
        if not self.editable:
            return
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
        changes = sorted(self.draft.values(), key=lambda change: change["op"] != "remove")
        diagnostics = self.remote.commit_management_draft(self.assembly_id, changes, self.snapshot["revision"])
        if diagnostics:
            reason = _assembly_fitting_diagnostic(diagnostics, "The fitting was rejected.")
            if any(row.get("params", {}).get("reason") == "ASSEMBLY_LAYOUT_STALE" for row in diagnostics):
                self.invalidate()
            self.status = reason
            return
        self.draft.clear()
        self.invalidate("Fitting applied. Refresh to reload it.")
        self.refresh()
        self.status = "Fitting applied."

    def refresh_presets(self):
        self.preview = None
        result = self.remote.list_assembly_presets(self.assembly_id)
        if not result.get("success"):
            self.status = _assembly_fitting_diagnostic(result, "Unable to load presets.")
            return
        self.presets = result.get("data", {}).get("presets", [])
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
        if action == "save":
            result = self.remote.save_assembly_preset(self.assembly_id, name)
        elif action == "rename":
            result = self.remote.rename_assembly_preset(self.assembly_id, self.selected_preset, name)
        else:
            result = self.remote.delete_assembly_preset(self.assembly_id, self.selected_preset)
        if result.get("success"):
            self.selected_preset = result.get("data", {}).get("presetID") if action != "delete" else None
            self.refresh_presets()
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
        result = self.remote.apply_assembly_preset(self.assembly_id, self.selected_preset, token)
        if result.get("success"):
            self.invalidate("Preset applied. Refresh to reload it.")
            self.refresh()
            self.status = "Preset applied."
        else:
            self.status = _assembly_fitting_diagnostic(result, "Preset cannot be applied. Preview again.")

    def set_module_online(self, item_id, online):
        if self.stale or self.draft or item_id not in self.installed:
            return
        self.remote.activate_ability(self.assembly_id, item_id, "online" if online else "offline")
        self.invalidate("Module power updated. Refresh to reload it.")
        self.refresh()
        self.status = "Module brought online." if online else "Module brought offline."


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
        __notifyevents__ = ["OnSmartAssemblyFittingChanged"]

        def __init__(self, window):
            super().__init__(parent=window.sr.main, align=Align.TOALL, idx=0, padTop=64, padBottom=32)
            self._window = window
            window._evejs_assembly_fitting_panel = self
            self._notifying = False
            self._recipe_host = None
            self._recipe_binding = None
            self._content = None
            self._model = _SmartAssemblyFitting3712181(window.controller.item_id, window.controller.type_id,
                                                     runtime("sm").RemoteSvc("creation"), cargo)
            self._selected_item = None
            self._position = (0, 0, 0)
            self._rotation = (0, 0, 0)
            self._busy = False
            self._pending_delete = None
            Fill(bgParent=self, color=(0.06, 0.065, 0.07, 0.98))
            bar = Container(parent=self, align=Align.TOTOP, height=32, padding=(12, 8, 12, 0))
            label(bar, "Fit Modules", Align.CENTERLEFT)
            button(bar, "Close fitting", self.Close, align=Align.TORIGHT)
            button(bar, "Refresh", lambda: self._run(self._refresh), align=Align.TORIGHT)
            self._status = label(self, "")
            self._status.padding = (12, 0, 12, 0)
            content = Container(parent=self, align=Align.TOALL, padding=(12, 8, 12, 6))
            self._content = content
            fitting = Container(parent=content, align=Align.TOLEFT, width=415, padRight=12)
            presets = Container(parent=content, align=Align.TOALL)

            label(fitting, "Installed and compatible cargo modules")
            self._items = ScrollContainer(parent=fitting, align=Align.TOTOP, height=106, top=5)
            self._grid = Container(parent=fitting, align=Align.TOTOP, height=108, top=6)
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

            try:
                runtime("sm").RegisterNotify(self)
                self._notifying = True
            except Exception:
                _assembly_fitting_log.exception("Cannot subscribe to assembly fitting changes")

        def _refresh(self):
            self._model.refresh()
            try:
                self._model.refresh_presets()
            except Exception:
                _assembly_fitting_log.exception("Could not load one assembly's presets")
                self._model.status = "Presets unavailable. Fitting can still be edited."

        def _run(self, operation):
            if self._busy or self.destroyed:
                return
            self._busy = True
            try:
                operation()
            except Exception as error:
                _assembly_fitting_log.exception("Assembly fitting operation failed")
                reason = getattr(error, "msg", None)
                self._model.preview = None
                self._model.status = str(reason or "Operation failed. Refresh and try again.")
            finally:
                self._busy = False
            if not self.destroyed:
                self._render_safely()

        def _render_safely(self):
            try:
                self._render()
            except Exception:
                _assembly_fitting_log.exception("Could not display assembly fitting")
                self._status.text = "Unable to display part of this fitting. Refresh to retry."

        def _choose_item(self, item_id):
            if self._busy:
                return
            self._selected_item = item_id
            self._position, self._rotation = self._model.edit_position(item_id)
            self._render_safely()

        def _choose_preset(self, row):
            if self._busy:
                return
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
            if self._busy:
                return
            values = list(self._rotation if rotate else self._position)
            values[axis] = (values[axis] + delta) % 360 if rotate else values[axis] + delta
            if rotate:
                self._rotation = tuple(values)
            else:
                self._position = tuple(values)
            self._render_grid()

        def _choose_cell(self, cell):
            if self._busy:
                return
            self._position = cell
            self._render_grid()

        def _render_grid(self):
            self._grid.Flush()
            self._transform.Flush()
            cells = self._model.cells
            if not cells:
                return
            placed = self._model.footprint(self._selected_item, self._position, self._rotation)
            layer = self._position[2]
            label(self._grid, "Fitting grid · Z {}{}".format(layer, "  (outside grid)" if not any(c[2] == layer for c in cells) else ""))
            for y in sorted({cell[1] for cell in cells}):
                row = Container(parent=self._grid, align=Align.TOTOP, height=27)
                label(row, "Y {}".format(y), Align.TOLEFT)
                for cell in sorted(cell for cell in cells if cell[1:] == (y, layer)):
                    marker = "●" if cell == self._position else "■" if cell in placed else "·"
                    button(row, "{} {}".format(cell[0], marker), lambda cell=cell: self._choose_cell(cell), 43)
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
                state = ("Online" if ready else "Power enabled") if power_by_item.get(item_id) else "Offline"
                items.append((item_id, row["type_id"], "Fitted · " + state))
            items += [(item_id, row[0], "Cargo ×{}".format(row[1])) for item_id, row in model.cargo.items()]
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
            mod = model.installed.get(self._selected_item, {})
            power = power_by_item.get(self._selected_item, False)
            for control, enabled in (
                (self._queue, model.editable and bool(model.item_type(self._selected_item))),
                (self._remove, model.editable and (self._selected_item in model.installed or self._selected_item in model.draft)),
                (self._apply, model.editable and bool(model.draft)), (self._discard, bool(model.draft)),
                (self._power, clean and "online" in mod.get("abilities", [])),
                (self._recipe_button, clean and ready and power and "digital_chemistry_list_recipes" in mod.get("abilities", [])),
                (self._save, clean), (self._rename, clean and bool(model.selected_preset)),
                (self._delete, clean and bool(model.selected_preset)),
                (self._preview, model.editable and clean and bool(model.selected_preset)),
                (self._apply_preset, model.can_apply_preset),
            ):
                (control.Enable if enabled else control.Disable)()

        def OnSmartAssemblyFittingChanged(self, assembly_id, _snapshot):
            if assembly_id == self._model.assembly_id:
                self._model.invalidate()
                if not self._busy and not self.destroyed:
                    self._render_safely()

        def _open_recipes(self):
            from frontier.digitalchemistry.client.facility import resolve_client_facility

            model, item_id = self._model, self._selected_item
            type_id = model.installed[item_id]["type_id"]
            services = runtime("sm")
            service = services.GetService("digitalChemistry")
            facility = resolve_client_facility(model.assembly_id, item_id, type_id)
            overlay = Container(parent=self, align=Align.TOALL, idx=0, padding=(12, 8, 12, 6))
            self._recipe_host = overlay
            service._facilities[item_id] = facility
            self._recipe_binding = (service, item_id, facility)
            try:
                toolbar = Container(parent=overlay, align=Align.TOTOP, height=32)
                button(toolbar, "Back to fitting", self._close_recipes, 130, Align.TORIGHT)
                label(toolbar, "Fitted recipes", Align.CENTERLEFT)
                controller = namespace["RecipePageController"](creation_id=model.assembly_id,
                    facility_id=item_id, facility_type_id=type_id)
                _assembly_fitting_bind_recipe_cargo(controller, model, facility, services, runtime("session"), namespace["inv_const"])
                namespace["DigitalChemistryRecipePage"](parent=overlay, align=Align.TOALL,
                    controller=controller, assembly_controller=self._window.controller)
                self._content.display = False
            except Exception:
                self._close_recipes()
                raise

        def _close_recipes(self):
            try:
                if self._recipe_host is not None and not self._recipe_host.destroyed:
                    self._recipe_host.Close()
            finally:
                self._recipe_host = None
                if self._recipe_binding is not None:
                    service, item_id, facility = self._recipe_binding
                    if service._facilities.get(item_id) is facility:
                        service._facilities.pop(item_id)
                    self._recipe_binding = None
                if self._content is not None:
                    self._content.display = True

        def Close(self):
            if self.destroyed:
                return
            try:
                self._close_recipes()
            except Exception:
                _assembly_fitting_log.exception("Could not close the fitted recipe page")
            if self._notifying:
                try:
                    runtime("sm").UnregisterNotify(self)
                except Exception:
                    _assembly_fitting_log.exception("Could not unregister assembly fitting notices")
                self._notifying = False
            stock = self._window.main_container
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

    @wraps(original_layout)
    def layout(window, *args, **kwargs):
        close_fitting(window, remove_button=True)
        result = original_layout(window, *args, **kwargs)
        try:
            controller = window.controller
            if controller.is_owner and controller.type_id == _ASSEMBLY_FITTING_TYPE_3712181:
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
        if any(key in change for key in ("charid", "shipid", "locationid", "solarsystemid", "solarsystemid2", "stationid")):
            close_fitting(window)
        return original_session(window, remote, session, change)

    layout._evejs_assembly_fitting = True
    window_type._layout = layout
    window_type.Close = close
    window_type.OnSessionChanged = session_changed
