"""Standard legacy ship entry points for the native 3712181 Creation fitting view."""

import builtins
from functools import partial, wraps
from html import escape
import logging
from types import SimpleNamespace


_REFLEX_CLIENT_BUILD = 3712181
_REFLEX_PREVIEW_LOG = logging.getLogger(__name__)
_REFLEX_PREVIEW_MENU_LABEL = "Preview Creation Layout"
_REFLEX_FITTING_MENU_LABEL = "Fitting"
_REFLEX_PREVIEW_ERRORS = {
    "LEGACY_SHIP_CREATION_BUILD_UNSUPPORTED": "This server build does not support the Creation layout preview.",
    "LEGACY_SHIP_MIGRATION_SHIP_NOT_FOUND": "The server could not find the ship you selected.",
}
_REFLEX_FITTING_ERRORS = {
    "LEGACY_SHIP_CREATION_BUILD_UNSUPPORTED": "This server build does not support legacy ship Creation fitting.",
    "LEGACY_SHIP_LAYOUT_REVISION_MISMATCH": "The staged client and server have different layouts for this ship.",
    "LEGACY_SHIP_BOX_REVISION_MISMATCH": "Update the staged client to open Creation fitting with legacy modules.",
    "LEGACY_SHIP_ACTIVE_REQUIRED": "Make this ship active before opening its Creation fitting.",
    "LEGACY_SHIP_MIGRATION_LAYOUT_INVALID": "The Creation layout could not be validated.",
    "LEGACY_SHIP_MIGRATION_CARGO_OVERFLOW": "Remove some cargo before converting this ship.",
    "LEGACY_SHIP_MIGRATION_FUEL_BAY_OVERFLOW": "Remove some fuel from the fuel bay before converting this ship.",
    "LEGACY_SHIP_MIGRATION_FUEL_OVERFLOW": "The Creation fuel tank cannot hold the stored fuel charge.",
    "LEGACY_SHIP_MIGRATION_CAPACITOR_OVERFLOW": "The Creation capacitor cannot hold the stored charge.",
}
_REFLEX_PREVIEW_BLOCKERS = {
    "PACKAGED_HULL": "Assemble the hull first.",
    "HULL_OUTSIDE_STATION_HANGAR": "Move this ship to a station hangar.",
    "HULL_NOT_IN_CURRENT_STATION": "Move this ship to your current station.",
    "EXISTING_CREATION_STATE": "The hull already has Creation state.",
    "FOREIGN_CONTENTS": "Foreign-owned items are inside the hull.",
    "NESTED_CONTENTS_UNSUPPORTED": "An item inside the hull contains other items.",
    "UNSUPPORTED_LEGACY_SLOT": "Unsupported legacy slot.",
    "UNSUPPORTED_LOADED_CHARGE": "Unload this charge before conversion.",
    "DUPLICATE_LEGACY_MODULE_SLOT": "Multiple modules occupy one legacy slot.",
    "UNMAPPED_LEGACY_MODULE": "The installed module has no Creation mapping.",
    "LEGACY_MODULE_NOT_SINGLETON": "The installed item is a stack.",
    "REPAIRER_PLACEMENT_UNAVAILABLE": "The layout has space for one reused Hull Repairer.",
    "UNSUPPORTED_INVENTORY_FLAG": "The item is in an unsupported inventory location.",
}


def _evejs_fit_preview_turrets(scene, hull_type_id, reused_turrets):
    import evetypes
    from frontier.creation.client.turrets import fit_hardpoint_turrets
    from frontier.creation.common.model import Quaternion, Vector3
    from fsdBuiltData.common.graphicIDs import GetSofFactionName

    hardpoints = []
    for turret in reused_turrets:
        try:
            hardpoints.append(SimpleNamespace(
                hardpoint_type="weapon",
                attached_item_id=turret["itemID"],
                attached_type_id=turret["type_id"],
                position=Vector3(*turret["position"]),
                rotation=Quaternion(*turret["rotation"]),
            ))
        except (KeyError, TypeError, ValueError):
            _REFLEX_PREVIEW_LOG.exception("Could not read a legacy turret placement for the layout preview")
    # The retail grid scene assigns this name to its single untransformed hull part.
    model = next((node for node in scene.objects if node.name == "creation_grid_part"), None)
    faction = GetSofFactionName(evetypes.GetGraphicID(hull_type_id))
    fitted = fit_hardpoint_turrets(model, hardpoints, faction)
    return len(fitted)


def _evejs_reflex_runtime(namespace, name):
    return namespace.get(name, getattr(builtins, name, None))


def _evejs_reflex_menu_item(entry, character_id, layout_revisions):
    if not character_id:
        return None
    node = getattr(entry.sr, "node", None)
    item = node.item if node else entry.rec
    if (getattr(item, "typeID", None) not in layout_revisions
            or getattr(item, "ownerID", None) != character_id
            or not getattr(item, "itemID", None)
            or getattr(item, "customInfo", None) == "onchain"):
        return None
    if node:
        selected = node.scroll.GetSelectedNodes(node)
        if len(selected) != 1 or selected[0] is not node or node.Get("viewOnly", False):
            return None
    elif entry.viewOnly:
        return None
    return item


def _evejs_reflex_notice(namespace, message):
    try:
        _evejs_reflex_runtime(namespace, "eve").Message("CustomNotify", {"notify": message})
    except Exception:
        _REFLEX_PREVIEW_LOG.warning("%s", message)


def _evejs_reflex_fitting_context(namespace):
    session = _evejs_reflex_runtime(namespace, "session")
    character_id = getattr(session, "charid", None)
    ship_id = getattr(session, "shipid", None)
    if character_id and ship_id:
        return character_id, ship_id, getattr(session, "stationid", None), getattr(session, "locationid", None)
    return None


def _evejs_reflex_active_item(manager, ship_id):
    try:
        dogma = manager.GetService("clientDogmaIM").GetDogmaLocation()
        item = dogma.GetShip()
        if getattr(item, "itemID", None) == ship_id:
            return item
    except Exception:
        _REFLEX_PREVIEW_LOG.debug("Active ship Dogma item is unavailable", exc_info=True)
    return manager.GetService("invCache").GetInventoryFromId(ship_id).GetItem()


def _evejs_reflex_fitting_error(result):
    for blocker in result.get("blockers", ()):
        message = _REFLEX_PREVIEW_BLOCKERS.get(blocker.get("code"))
        if message:
            return message
    error = result.get("errorMsg")
    message = _REFLEX_FITTING_ERRORS.get(error) or _REFLEX_PREVIEW_ERRORS.get(error)
    return message or "The server could not open Creation fitting for this ship."


def _evejs_prepare_active_reflex_fitting(namespace):
    context = _evejs_reflex_fitting_context(namespace)
    if context is None:
        return True
    character_id, ship_id, station_id, _location_id = context
    manager = _evejs_reflex_runtime(namespace, "sm")
    try:
        ship = _evejs_reflex_active_item(manager, ship_id)
    except Exception:
        _REFLEX_PREVIEW_LOG.debug("Cannot look up the active ship for Creation fitting", exc_info=True)
        return True
    ship_type_id = getattr(ship, "typeID", None)
    revision = namespace["_evejs_legacy_ship_layout_revisions"].get(ship_type_id)
    if (revision is None
            or getattr(ship, "ownerID", None) != character_id
            or getattr(ship, "itemID", None) != ship_id):
        return True
    try:
        creation = manager.GetService("creation")
        from frontier.creation.common.data_loader import get_creation_part, get_creation_template

        if get_creation_part(ship_type_id) is None or get_creation_template(ship_type_id) is None:
            if station_id:
                _evejs_reflex_notice(namespace, "The staged client is missing this ship's Creation layout.")
            return not station_id
        active = creation.get_active_creation()
        if (getattr(active, "item_id", None) == ship_id
                and getattr(active, "type_id", None) == ship_type_id):
            return True
        result = manager.RemoteSvc("creation").activate_legacy_ship_fitting(
            ship_id, revision, namespace["_evejs_legacy_ship_box_revision"],
        )
        if _evejs_reflex_fitting_context(namespace) != context:
            return False
        if not result.get("success"):
            if not station_id and result.get("errorMsg") == "LEGACY_SHIP_MIGRATION_BLOCKED":
                return True
            _evejs_reflex_notice(namespace, _evejs_reflex_fitting_error(result))
            return False
        data = result["data"]
        snapshot = data["snapshot"]
        if (data["layoutRevision"] != revision
                or snapshot["item_id"] != ship_id or snapshot["type_id"] != ship_type_id
                or snapshot["owner_id"] != character_id):
            raise ValueError("Unexpected server snapshot for legacy ship Creation fitting")
        if not creation.holds_creation(ship_id):
            # The first activation may also arrive through the native event. A
            # synchronous cache fill lets the next view open on this response.
            creation.OnCreationChanged(ship_id, snapshot)
        return True
    except Exception:
        _REFLEX_PREVIEW_LOG.exception("Could not prepare native Creation fitting for the active legacy ship")
        if not station_id:
            return True
        _evejs_reflex_notice(namespace, "Creation fitting could not be opened for this ship.")
        return False


def _evejs_open_reflex_fitting_menu(namespace, ship_id, character_id):
    context = _evejs_reflex_fitting_context(namespace)
    if context is None or not context[2] or context[:2] != (character_id, ship_id):
        _evejs_reflex_notice(namespace, "Make this ship active at a station to open its Creation fitting.")
        return
    try:
        _evejs_reflex_runtime(namespace, "sm").GetService("cmd").OpenFitting()
    except Exception:
        _REFLEX_PREVIEW_LOG.exception("Could not invoke the native legacy ship fitting command")
        _evejs_reflex_notice(namespace, "Creation fitting could not be opened for this ship.")


def _evejs_reflex_preview_window(namespace):
    window_type = namespace.get("_evejs_reflex_creation_preview_window")
    if window_type is not None:
        return window_type

    import eveui
    import evetypes
    from carbonui.control.scrollContainer import ScrollContainer
    from carbonui.control.window import Window
    from frontier.creation.client.cells import placed_box
    from frontier.creation.client.qa.grid_draft import GridDiff
    from frontier.creation.client.qa.grid_scene import PartGridScene
    from frontier.creation.client.scene import overlay
    from frontier.creation.common.data_loader import get_creation_part
    from frontier.creation.common.model import Rotation

    def module_name(type_id):
        try:
            return escape(evetypes.GetName(type_id))
        except Exception:
            return "Type {}".format(type_id)

    class LegacyShipPreviewScene(PartGridScene):
        def _click(self, _position):
            pass

        def _stroke_begin(self, _position):
            return False

    class LegacyShipCreationPreviewWindow(Window):
        default_windowID = "evejs_reflex_creation_preview"
        default_caption = "Creation Layout"
        default_width = 830
        default_height = 650
        default_minSize = (520, 420)
        __notifyevents__ = ["OnSessionChanged"]

        def ApplyAttributes(self, attributes):
            super().ApplyAttributes(attributes)
            align = eveui.Align
            root = eveui.Container(parent=self.GetMainArea(), align=align.to_all, padding=(12, 8, 12, 8))
            self._summary = eveui.EveLabelMediumBold(parent=root, align=align.to_top, text="")
            self._level_toolbar = eveui.Container(parent=root, align=align.to_top, height=30, padTop=6)
            details = ScrollContainer(parent=root, align=align.to_bottom, height=130, padTop=6)
            self._details = eveui.EveLabelMedium(parent=details, align=align.to_top, text="")
            self._scene = LegacyShipPreviewScene(
                parent=root,
                align=align.to_all,
                on_toggle=lambda *_args: None,
                on_stroke_begin=lambda *_args: None,
                on_stroke_move=lambda *_args: None,
                on_stroke_end=lambda *_args: None,
            )
            self._origin = (0, 0, 0)
            self._cells = frozenset()
            self._modules = ()
            self._reused = frozenset()

        def OnSessionChanged(self, _is_remote, _session, change):
            if "charid" in change:
                self.Close()

        def show_preview(self, data):
            type_id = data["typeID"]
            revision = namespace["_evejs_legacy_ship_layout_revisions"][type_id]
            layout = data["layout"]
            template = layout["template"]
            part = layout["parts"][str(type_id)]
            root = template["parts"]["0"]
            if (layout["build"] != _REFLEX_CLIENT_BUILD or layout["revision"] != revision
                    or template["_key"] != type_id
                    or len(template["parts"]) != 1 or root["type_id"] != type_id
                    or tuple(root["position"]) != (0, 0, 0)
                    or tuple(root["rotation"]) != (0, 0, 0, 1) or root.get("mirrored")):
                raise ValueError("Unsupported legacy ship preview layout")

            native_part = get_creation_part(type_id)
            self._origin = tuple(native_part.cell_origin)
            self._cells = frozenset((cell.x, cell.y, cell.z) for cell in native_part.cells)
            if (self._origin != tuple(part["cell_origin"])
                    or self._cells != frozenset((cell["x"], cell["y"], cell["z"]) for cell in part["cells"])):
                raise ValueError("Staged cells differ from the server preview")
            self.SetCaption("{} Creation Layout".format(module_name(type_id)))
            self._modules = template["interior_modules"]
            reused_modules = layout.get("reusedModules")
            if reused_modules is None:
                reused = layout.get("reusedModule")
                reused_modules = (reused,) if reused else ()
            self._reused = frozenset((module["type_id"], tuple(module["position"])) for module in reused_modules)
            reused_turrets = layout.get("reusedTurrets", ())
            levels = sorted({cell[2] for cell in self._cells})
            default_level = min(levels, key=abs) if levels else 0
            self._summary.text = "Read-only preview · Revision {} · {} interior cells · {} proposed modules".format(
                layout["revision"], len(self._cells), len(self._modules) + len(reused_turrets)
            )
            lines = []
            if self._reused:
                lines.append("Highlighted boxes mark your reused modules.")
            for blocker in data.get("blockers", ()):
                code = blocker["code"]
                description = _REFLEX_PREVIEW_BLOCKERS.get(code, escape(str(code)))
                item_type = blocker.get("typeID")
                if item_type is not None:
                    description = "{} {}".format(description, module_name(item_type))
                lines.append(description)
            for diagnostic in layout.get("diagnostics", ()):
                lines.append("Layout issue · {}".format(escape(str(diagnostic["code"]))))
            module_labels = [module_name(module["type_id"]) for module in self._modules]
            lines.append("Interior modules · " + ", ".join(module_labels))
            if reused_turrets:
                lines.append("Exterior turrets · " + ", ".join(module_name(turret["type_id"]) for turret in reused_turrets))
            self._details.text = "<br>".join(lines)
            self._level_toolbar.Flush()
            if not self._scene.set_part(type_id):
                self._details.text += "<br>The hull model could not be loaded."
                return
            if reused_turrets:
                try:
                    shown = _evejs_fit_preview_turrets(self._scene._scene_container.scene, type_id, reused_turrets)
                    if shown < len(reused_turrets):
                        self._details.text += "<br>Some exterior turret models could not be loaded."
                except Exception:
                    _REFLEX_PREVIEW_LOG.exception("Could not render legacy turrets on the layout preview")
                    self._details.text += "<br>The exterior turret models could not be loaded."
            if levels:
                eveui.Combo(
                    parent=self._level_toolbar,
                    align=eveui.Align.to_left,
                    width=140,
                    options=[("Level {}".format(level), level) for level in levels],
                    select=default_level,
                    callback=self._choose_level,
                )
            self._draw_level(default_level)

        def _choose_level(self, _combo, _label, level):
            try:
                self._draw_level(level)
            except Exception:
                _REFLEX_PREVIEW_LOG.exception("Could not redraw a legacy ship preview level")
                _evejs_reflex_notice(namespace, "The Creation preview could not show that level.")

        def _draw_level(self, level):
            self._scene.draw(GridDiff(shared=self._cells, added=frozenset(), removed=frozenset()), self._origin, level)
            boxes = []
            for module in self._modules:
                try:
                    type_id = module["type_id"]
                    position = tuple(module["position"])
                    bounds = placed_box(type_id, position, Rotation(*module["rotation"]))
                    if bounds is None:
                        continue
                    is_reused = (type_id, position) in self._reused
                    color = overlay.SELECTED_MODULE_COLOR if is_reused else overlay.MODULE_COLOR
                    boxes.append(overlay.module_box(*bounds, color, self._origin, type_id=type_id))
                except Exception:
                    _REFLEX_PREVIEW_LOG.exception("Could not render one legacy ship preview module")
            if boxes:
                self._scene._cells_root.effectChildren.append(overlay.module_group(boxes))

    namespace["_evejs_reflex_creation_preview_window"] = LegacyShipCreationPreviewWindow
    return LegacyShipCreationPreviewWindow


def _evejs_open_reflex_creation_preview(namespace, ship_id, character_id, type_id):
    try:
        session = _evejs_reflex_runtime(namespace, "session")
        if getattr(session, "charid", None) != character_id:
            return
        manager = _evejs_reflex_runtime(namespace, "sm")
        result = manager.RemoteSvc("creation").preview_legacy_ship_conversion(ship_id)
        if getattr(session, "charid", None) != character_id:
            return
        if not result.get("success"):
            _evejs_reflex_notice(namespace, _REFLEX_PREVIEW_ERRORS.get(
                result.get("errorMsg"), "The server could not preview this ship."
            ))
            return
        data = result["data"]
        if data["shipItemID"] != ship_id or data["typeID"] != type_id:
            raise ValueError("Unexpected ship in Creation preview")
        _evejs_reflex_preview_window(namespace).Open().show_preview(data)
    except Exception:
        _REFLEX_PREVIEW_LOG.exception("Could not open the legacy ship Creation preview")
        _evejs_reflex_notice(namespace, "The Creation preview could not be opened.")


def _evejs_install_reflex_inventory_menu(namespace):
    try:
        item_type = namespace["InvItem"]
        original_menu = item_type.GetMenu
        if getattr(original_menu, "_evejs_reflex_creation_preview", False):
            return
    except (AttributeError, KeyError):
        _REFLEX_PREVIEW_LOG.exception("Could not attach the Creation preview to the inventory menu")
        return

    @wraps(original_menu)
    def get_menu(entry, *args, **kwargs):
        menu = original_menu(entry, *args, **kwargs)
        try:
            session = _evejs_reflex_runtime(namespace, "session")
            character_id = getattr(session, "charid", None)
            item = _evejs_reflex_menu_item(entry, character_id, namespace["_evejs_legacy_ship_layout_revisions"])
            if item is not None:
                context = _evejs_reflex_fitting_context(namespace)
                if context is not None and context[2] and context[:2] == (character_id, item.itemID):
                    label = _REFLEX_FITTING_MENU_LABEL
                    callback = partial(_evejs_open_reflex_fitting_menu, namespace, item.itemID, character_id)
                else:
                    label = _REFLEX_PREVIEW_MENU_LABEL
                    callback = partial(_evejs_open_reflex_creation_preview, namespace, item.itemID, character_id, item.typeID)
                if hasattr(menu, "AddEntry"):
                    menu.AddEntry(label, func=callback)
                elif isinstance(menu, list):
                    menu.append((label, callback, ()))
        except Exception:
            _REFLEX_PREVIEW_LOG.exception("Could not add the Creation inventory action")
        return menu

    get_menu._evejs_reflex_creation_preview = True
    item_type.GetMenu = get_menu


def _evejs_install_reflex_fitting_commands(namespace):
    command_type = namespace["EveCommandService"]

    def route(original_command):
        @wraps(original_command)
        def open_fitting(command, *args, **kwargs):
            if _evejs_prepare_active_reflex_fitting(namespace):
                return original_command(command, *args, **kwargs)
            return None

        open_fitting._evejs_reflex_creation_fitting = True
        return open_fitting

    for name in ("OpenFitting", "OpenFittingInstallModules", "ToggleFittingManagement"):
        original = getattr(command_type, name, None)
        if original is not None and not getattr(original, "_evejs_reflex_creation_fitting", False):
            setattr(command_type, name, route(original))


def _evejs_install_reflex_fitting_sandbox(namespace, capsule_type_id=None):
    location_type = namespace["SandboxCreationDogmaLocation"]
    ship_type = namespace["SandboxCreationDogmaItem"]
    module_type = namespace["SandboxModuleDogmaItem"]
    original_class_for_item = location_type.GetClassForItem
    original_valid_location = module_type.IsValidFittingLocation
    fitting_type_ids = set(namespace["_evejs_legacy_ship_layout_revisions"])
    if capsule_type_id is not None:
        fitting_type_ids.add(capsule_type_id)
    if getattr(original_class_for_item, "_evejs_reflex_creation_fitting", False):
        return

    @wraps(original_class_for_item)
    def get_class_for_item(location, item):
        # load_creation sets creation_id before creating the synthetic root.
        # Live items still follow normal type-based client classification.
        if item.itemID == location.creation_id and item.typeID in fitting_type_ids:
            return ship_type
        return original_class_for_item(location, item)

    @wraps(original_valid_location)
    def is_valid_fitting_location(module, location):
        if isinstance(location, ship_type) and location.typeID in fitting_type_ids:
            return True
        return original_valid_location(module, location)

    get_class_for_item._evejs_reflex_creation_fitting = True
    location_type.GetClassForItem = get_class_for_item
    module_type.IsValidFittingLocation = is_valid_fitting_location


def _evejs_install_reflex_creation_preview(namespace, catalog):
    namespace["_evejs_legacy_ship_layout_revisions"] = {
        int(type_id): revision for type_id, revision in catalog["layout_revisions"].items()
    }
    namespace["_evejs_legacy_ship_box_revision"] = catalog["legacy_box_revision"]
    if "EveCommandService" in namespace:
        _evejs_install_reflex_fitting_commands(namespace)
    elif "SandboxCreationDogmaLocation" in namespace:
        _evejs_install_reflex_fitting_sandbox(namespace, catalog.get("capsule_type_id"))
    else:
        _evejs_install_reflex_inventory_menu(namespace)
