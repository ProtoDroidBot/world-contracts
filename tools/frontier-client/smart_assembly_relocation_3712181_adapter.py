"""Owner controls for relocating intact assemblies in Stillness 3712181."""

import builtins
from functools import wraps
from html import escape
import logging
import math
import time


_V1_RELOCATABLE_ASSEMBLIES = frozenset((87160, 87566))
_STANDALONE_FITTING_TYPES_3712181 = frozenset((
    87160, 87566, 88098, 88099, 88100, 88101, 89775, 89776, 89777, 89778, 89779, 89780,
))
_relocation_log = logging.getLogger(__name__)


def _relocation_runtime_value(namespace, name):
    return namespace.get(name) or getattr(builtins, name, None)


def _relocation_field(row, name, default=None):
    if isinstance(row, dict):
        return row.get(name, default)
    return getattr(row, name, default)


def _relocation_xyz(row):
    if isinstance(row, (tuple, list)):
        values = tuple(row)
    else:
        values = tuple(_relocation_field(row, axis) for axis in ("x", "y", "z"))
    if len(values) != 3 or not all(
        isinstance(value, (int, float)) and math.isfinite(value) for value in values
    ):
        raise ValueError("The server returned an invalid assembly position or rotation.")
    return values


class _AssemblyRelocation:
    def __init__(self, remote, item_id):
        self.remote = remote
        self.item_id = item_id
        self.state = None
        self.preview = None

    def _decode(self, row):
        phase, revision = _relocation_field(row, "phase"), _relocation_field(row, "revision")
        if (_relocation_field(row, "itemID") != self.item_id
                or phase not in ("anchored", "unanchoring", "unanchored", "anchoring")
                or type(revision) is not int or revision < 0):
            raise ValueError("The server returned an invalid relocation state.")
        return {
            "phase": phase,
            "revision": revision,
            "position": _relocation_xyz(_relocation_field(row, "position")),
            "rotation": _relocation_xyz(_relocation_field(row, "rotation")),
            "error": _relocation_field(row, "error"),
            "power_retained": _relocation_field(row, "powerRetained", False),
        }

    def refresh(self):
        self.state = None
        self.preview = None
        protocol = self.remote.get_assembly_relocation_protocol()
        if _relocation_field(protocol, "version") != 1 or _relocation_field(protocol, "position_frame") != "world":
            raise ValueError("This server does not support assembly relocation.")
        self.state = self._decode(self.remote.get_assembly_relocation(self.item_id))
        if self.state["error"]:
            return f"Relocation paused. {self.state['error']}"
        return "Assembly location refreshed."

    def set_anchored(self, anchored):
        self.preview = None
        expected = "unanchored" if anchored else "anchored"
        if self.state is None or self.state["phase"] != expected:
            raise ValueError("Refresh the assembly before changing its anchor state.")
        action = self.remote.anchor_assembly if anchored else self.remote.unanchor_assembly
        self.state = self._decode(action(self.item_id, self.state["revision"]))
        if self.state["error"]:
            return f"Relocation paused. {self.state['error']}"
        if self.state["phase"] in ("unanchoring", "anchoring"):
            return "Waiting for Sui confirmation. Refresh to check this step."
        return "Assembly anchored." if anchored else "Assembly unanchored."

    def preview_move(self, offsets):
        self.preview = None
        state = self.state
        if state is None or state["phase"] != "unanchored":
            raise ValueError("Unanchor the assembly before previewing a move.")
        try:
            offset = tuple(float(value) for value in offsets)
            destination = tuple(source + delta for source, delta in zip(state["position"], offset))
            if len(offset) != 3 or not all(map(math.isfinite, destination)) or not any(offset):
                raise ValueError()
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("Enter a finite, nonzero displacement in meters.") from error
        # The optional RPC rotation is omitted to preserve the assembly's current orientation.
        preview = self._decode(self.remote.preview_assembly_move(self.item_id, destination))
        if preview["phase"] != "unanchored" or preview["revision"] != state["revision"]:
            raise ValueError("The assembly location changed. Refresh and preview again.")
        self.preview = preview
        return "Move preview accepted."

    def move(self):
        preview, self.preview = self.preview, None
        if preview is None:
            raise ValueError("Preview the destination before moving.")
        self.state = self._decode(self.remote.move_assembly(
            self.item_id, preview["revision"], preview["position"],
        ))
        return "Assembly moved. Anchor it when ready."


def _remove_relocation_ghost(ghost):
    if ghost is None:
        return
    scene, model = ghost
    try:
        scene.objects.fremove(model)
    except Exception:
        _relocation_log.exception("Could not remove the assembly relocation preview")


def _prepare_relocation_ghost(manager, item_id, type_id, source, preview):
    # Convert the server displacement relative to the matching live ball. Its
    # render position shares the scene frame even when the ballpark is rebased.
    import geo2
    import mathext
    import trinity
    from frontier.smart_assemblies.client.bases.ghost import build_ghost_model

    michelle = manager.GetService("michelle")
    ballpark = michelle.GetBallpark()
    scene_manager = manager.GetService("sceneManager")
    scene = scene_manager.GetRegisteredScene("default")
    if ballpark is None or scene is None:
        return None
    source_ball = _relocation_xyz(ballpark.GetBallPosition(item_id))
    position = tuple(ball + (position - origin) for ball, position, origin
                     in zip(source_ball, preview["position"], source))
    model = build_ghost_model(type_id)
    if (model is None or michelle.GetBallpark() is not ballpark
            or scene_manager.GetRegisteredScene("default") is not scene):
        return None
    model.name = "EveJSAssemblyRelocationPreview"
    model.isPickable = False
    model.translationCurve = trinity.Tr2TranslationAdapter()
    model.translationCurve.value = geo2.Vector(*position)
    model.modelRotationCurve = trinity.Tr2RotationAdapter()
    # The response exposes the stored placement angles in degrees.
    model.modelRotationCurve.value = mathext.quat_from_yaw_pitch_roll(
        *(math.radians(angle) for angle in preview["rotation"])
    )
    return scene, model


def _relocation_window_type(namespace):
    existing = namespace.get("_evejs_assembly_relocation_window")
    if existing is not None:
        return existing

    import eveui
    from carbonui.control.singlelineedits.singleLineEditText import SingleLineEditText
    from carbonui.control.window import Window

    class AssemblyRelocationWindow(Window):
        default_windowID = "evejs_assembly_relocation"
        default_caption = "Relocate Assembly"
        default_width = 500
        default_height = 230
        default_minSize = (500, 230)
        __notifyevents__ = ["OnSessionChanged", "DoBallRemove", "DoBallsRemove"]

        def ApplyAttributes(self, attributes):
            super().ApplyAttributes(attributes)
            self._manager = _relocation_runtime_value(namespace, "sm")
            self._item_id = _relocation_field(attributes, "assembly_item_id")
            self._type_id = _relocation_field(attributes, "assembly_type_id")
            self._model = None
            self._ghost = None
            self._busy = False
            self._closed = False
            self._draft_revision = 0
            align = eveui.Align
            root = eveui.Container(parent=self.GetMainArea(), align=align.to_all, padding=(16, 12, 16, 12))
            self._phase = eveui.EveLabelMedium(parent=root, align=align.to_top, text="")
            eveui.EveLabelMedium(parent=root, align=align.to_top,
                                text="Displacement in meters along the world X, Y, and Z axes.", padTop=8)
            entry = eveui.Container(parent=root, align=align.to_top, height=32, padTop=4)
            self._offsets = []
            for axis in ("X", "Y", "Z"):
                edit = SingleLineEditText(parent=entry, align=align.to_left, width=125,
                                          padRight=8, hintText=axis + " offset", maxLength=18)
                self._offsets.append(edit)
                edit.OnChange = self._discard_preview
            actions = eveui.Container(parent=root, align=align.to_top, height=30, padTop=8)

            def button(label, action, width):
                return eveui.Button(parent=actions, align=align.to_left, width=width, padRight=5,
                                    label=label, func=lambda *_args: self._run(action))

            self._unanchor = button("Unanchor", lambda: self._model.set_anchored(False), 84)
            self._preview = button("Preview Move", self._preview_move, 95)
            self._move = button("Move Assembly", lambda: self._model.move(), 105)
            self._anchor = button("Anchor", lambda: self._model.set_anchored(True), 68)
            self._refresh = button("Refresh", self._refresh_state, 65)
            self._status = eveui.EveLabelMedium(parent=root, align=align.to_top, text="", padTop=8)
            self._run(self._refresh_state)

        def _refresh_state(self):
            if self._model is None:
                self._model = _AssemblyRelocation(self._manager.RemoteSvc("smartAssemblyService"), self._item_id)
            return self._model.refresh()

        def _clear_ghost(self):
            ghost, self._ghost = getattr(self, "_ghost", None), None
            _remove_relocation_ghost(ghost)

        def _discard_preview(self, *_args):
            self._draft_revision += 1
            self._clear_ghost()
            if self._model is not None and self._model.preview is not None:
                self._model.preview = None
                self._status.text = "Preview the new destination before moving."
            self._render()

        def _preview_move(self):
            generation = self._draft_revision
            offsets = [edit.GetValue(registerHistory=False).strip() or "0" for edit in self._offsets]
            status = self._model.preview_move(offsets)
            preview = self._model.preview
            if self._closed or generation != self._draft_revision:
                self._model.preview = None
                return "Preview the updated displacement."
            try:
                ghost = _prepare_relocation_ghost(self._manager, self._item_id, self._type_id,
                                             self._model.state["position"], preview)
                if not self._closed and self._model.preview is preview and ghost is not None:
                    scene, model = ghost
                    scene.objects.append(model)
                    self._ghost = ghost
                    return status
            except Exception:
                _relocation_log.exception("Could not render the assembly relocation preview")
            return status + " The visual preview is unavailable."

        def _run(self, action):
            if self._busy or self._closed:
                return
            self._busy = True
            self._clear_ghost()
            try:
                self._render()
                status = action()
            except Exception as error:
                if self._model is not None:
                    self._model.preview = None
                status = str(error) or "The relocation action failed. Refresh and retry."
            finally:
                self._busy = False
            if not self._closed:
                self._status.text = escape(status)
                self._render()

        def _render(self):
            if self._closed:
                return
            state = self._model.state if self._model is not None else None
            phase = state["phase"] if state is not None else None
            label = phase.capitalize() if phase is not None else "Assembly state unavailable"
            if state is not None and state.get("power_retained"):
                label += " (power retained)"
            self._phase.text = label
            self._unanchor.enabled = not self._busy and phase == "anchored"
            self._preview.enabled = not self._busy and phase == "unanchored"
            self._move.enabled = self._preview.enabled and self._model.preview is not None
            self._anchor.enabled = not self._busy and phase == "unanchored"
            self._refresh.enabled = not self._busy

        def OnSessionChanged(self, _is_remote, _session, change):
            if any(key in change for key in ("charid", "shipid", "solarsystemid", "stationid", "structureid")):
                self.Close()

        def DoBallRemove(self, _ball, cr_data, _terminal):
            if _relocation_field(cr_data, "itemID") == self._item_id:
                self._discard_preview()

        def DoBallsRemove(self, python_balls, is_release):
            if is_release:
                self.Close()
            elif any(_relocation_field(cr_data, "itemID") == self._item_id
                     for _, cr_data, _ in python_balls):
                self._discard_preview()

        def Close(self, *args, **kwargs):
            self._closed = True
            self._clear_ghost()
            return super().Close(*args, **kwargs)

    namespace["_evejs_assembly_relocation_window"] = AssemblyRelocationWindow
    return AssemblyRelocationWindow


def _relocatable_assembly_types(namespace, session):
    current_session = (session.charid, session.shipid, session.solarsystemid)
    now = time.monotonic()
    cached = namespace.get("_evejs_relocatable_assembly_types")
    if cached is not None and cached[0] == current_session and now < cached[1]:
        return cached[2]
    types = _V1_RELOCATABLE_ASSEMBLIES
    try:
        manager = _relocation_runtime_value(namespace, "sm")
        protocol = manager.RemoteSvc("smartAssemblyService").get_assembly_relocation_protocol()
        supported = _relocation_field(protocol, "relocatable_type_ids")
        if _relocation_field(protocol, "version") == 1 and isinstance(supported, (list, tuple)):
            types = frozenset(type_id for type_id in supported if type(type_id) is int and type_id > 0)
    except Exception:
        _relocation_log.debug("Assembly relocation capability is unavailable", exc_info=True)
    namespace["_evejs_relocatable_assembly_types"] = (current_session, now + 5, types)
    return types


def _owned_relocatable_assembly_type(namespace, item_id, cr_data=None):
    if not isinstance(item_id, int) or item_id <= 0:
        return None
    session = _relocation_runtime_value(namespace, "session")
    if not getattr(session, "shipid", None) or not getattr(session, "solarsystemid", None):
        return None
    if cr_data is None:
        manager = _relocation_runtime_value(namespace, "sm")
        cr_data = manager.GetService("michelle").GetCrData(item_id)
    type_id = _relocation_field(cr_data, "typeID")
    owner_id = getattr(session, "charid", None)
    if (_relocation_field(cr_data, "ownerID") != owner_id or not owner_id
            or (type_id not in _V1_RELOCATABLE_ASSEMBLIES
                and _relocation_field(cr_data, "assembly_status") not in (1, 2))):
        return None
    if type_id in _relocatable_assembly_types(namespace, session):
        return type_id
    return None


def _open_assembly_relocation(namespace, item_id):
    try:
        type_id = _owned_relocatable_assembly_type(namespace, item_id)
        if type_id is None:
            return
        window = _relocation_window_type(namespace)
        existing = window.GetIfOpen()
        if existing is not None and existing._item_id != item_id:
            existing.Close()
        window.Open(assembly_item_id=item_id, assembly_type_id=type_id)
    except Exception:
        _relocation_log.exception("Could not open the assembly relocation window")
        try:
            _relocation_runtime_value(namespace, "eve").Message(
                "CustomNotify", {"notify": "Assembly relocation controls could not be opened."},
            )
        except Exception:
            _relocation_log.exception("Could not show the assembly relocation error")


def _evejs_install_3712181_smart_assembly_relocation(namespace):
    try:
        menu_type = namespace["MenuSvc"]
        original = menu_type.CelestialMenu
        if getattr(original, "_evejs_assembly_relocation", False):
            return
    except Exception:
        _relocation_log.exception("Could not install assembly relocation controls")
        return

    @wraps(original)
    def celestial_menu(self, itemID, mapItem=None, crData=None, typeID=None, parentID=None, hint=None):
        menu = original(self, itemID, mapItem, crData, typeID, parentID, hint)
        if mapItem is not None or type(itemID) is not int or itemID <= 0:
            return menu
        try:
            session = _relocation_runtime_value(namespace, "session")
            if not getattr(session, "shipid", None) or not getattr(session, "solarsystemid", None):
                return menu
            if crData is None:
                manager = _relocation_runtime_value(namespace, "sm")
                crData = manager.GetService("michelle").GetCrData(itemID)
            if _owned_relocatable_assembly_type(namespace, itemID, crData) is not None:
                menu.append(["Relocate Assembly", _open_assembly_relocation, (namespace, itemID)])
        except Exception:
            _relocation_log.exception("Could not add the assembly relocation action")
        try:
            if _relocation_field(crData, "typeID") in _STANDALONE_FITTING_TYPES_3712181:
                from frontier.smart_assemblies.client.window.window import _evejs_assembly_fitting_context_entry
                entry = _evejs_assembly_fitting_context_entry(itemID, crData)
                if entry is not None:
                    menu.append(entry)
        except ImportError:
            # An older fitting window still supports the normal stock and relocation actions.
            _relocation_log.debug("Assembly fitting action unavailable", exc_info=True)
        except Exception:
            _relocation_log.exception("Could not add the assembly fitting action")
        return menu

    celestial_menu._evejs_assembly_relocation = True
    menu_type.CelestialMenu = celestial_menu
