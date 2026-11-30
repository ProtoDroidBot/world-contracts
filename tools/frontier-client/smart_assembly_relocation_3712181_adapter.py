"""Owner context actions for intact assemblies in Stillness 3712181."""

import builtins
from functools import wraps
from html import escape
import logging
import math
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


_STANDALONE_FITTING_TYPES_3712181 = frozenset((
    87160, 87566, 88098, 88099, 88100, 88101, 89775, 89776, 89777, 89778, 89779, 89780,
))
_POWER_BINDING_ACTIONS = {
    "delink": ("Delink from Network", "GetAssemblyPowerDelinkCandidate"),
    "link": ("Link to Network", "GetAssemblyPowerLinkCandidate"),
}
_RELOCATION_PHASES = ("anchored", "unanchoring", "unanchored", "anchoring")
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


def _relocation_mobility(row):
    if row is None:
        return None
    ready = _relocation_field(row, "ready")
    fuel, capacity, throttle, speed = (_relocation_field(row, key) for key in
                                      ("fuelQuantity", "fuelCapacity", "throttle", "speed"))
    if (type(ready) is not bool or not all(type(value) in (int, float) and math.isfinite(value) and value >= 0
                                         for value in (fuel, capacity, throttle, speed)) or throttle > 1):
        return None
    sources = {}
    candidates = _relocation_field(row, "fuelSources", ())
    if isinstance(candidates, (list, tuple)):
        for stack in candidates:
            item_id, type_id, quantity = (_relocation_field(stack, key) for key in ("itemID", "typeID", "quantity"))
            if all(type(value) is int and value > 0 for value in (item_id, type_id, quantity)):
                sources[item_id] = (type_id, quantity)
    return {"ready": ready, "fuel": fuel, "capacity": capacity, "throttle": throttle, "speed": speed,
            "sources": sources}


class _AssemblyRelocation:
    def __init__(self, remote, item_id):
        self.remote = remote
        self.item_id = item_id
        self.state = None
        self.preview = None
        self.revision = -1

    def observe(self, phase, revision):
        if phase not in _RELOCATION_PHASES or type(revision) is not int or revision <= self.revision:
            return False
        self.revision = revision
        self.state = None
        self.preview = None
        return True

    def _decode(self, row):
        phase, revision = _relocation_field(row, "phase"), _relocation_field(row, "revision")
        if (_relocation_field(row, "itemID") != self.item_id
                or phase not in _RELOCATION_PHASES
                or type(revision) is not int or revision < 0):
            raise ValueError("The server returned an invalid relocation state.")
        speed = _relocation_field(row, "speed")
        if type(speed) not in (int, float) or not math.isfinite(speed) or speed < 0:
            speed = None
        return {
            "phase": phase,
            "revision": revision,
            "position": _relocation_xyz(_relocation_field(row, "position")),
            "rotation": _relocation_xyz(_relocation_field(row, "rotation")),
            "error": _relocation_field(row, "error"),
            "power_retained": _relocation_field(row, "powerRetained", False),
            "speed": speed,
            "mobility": _relocation_mobility(_relocation_field(row, "mobility")),
        }

    def _accept(self, row):
        state = self._decode(row)
        if state["revision"] < self.revision:
            raise ValueError("The assembly changed. Refresh to read its current state.")
        self.revision = state["revision"]
        self.state = state
        return state

    def refresh(self):
        self.state = None
        self.preview = None
        protocol = self.remote.get_assembly_relocation_protocol()
        if _relocation_field(protocol, "version") != 1 or _relocation_field(protocol, "position_frame") != "world":
            raise ValueError("This server does not support assembly relocation.")
        self._accept(self.remote.get_assembly_relocation(self.item_id))
        if self.state["error"]:
            return f"Relocation paused. {self.state['error']}"
        return "Assembly location refreshed."

    def set_anchored(self, anchored):
        self.preview = None
        expected = "unanchored" if anchored else "anchored"
        if self.state is None or self.state["phase"] != expected:
            raise ValueError("Refresh the assembly before changing its anchor state.")
        action = self.remote.anchor_assembly if anchored else self.remote.unanchor_assembly
        self._accept(action(self.item_id, self.state["revision"]))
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
        # Collisions and coasting can move the ball without an anchor revision change.
        state = self._accept(self.remote.get_assembly_relocation(self.item_id))
        if state["phase"] != "unanchored":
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
        if preview["phase"] != "unanchored" or preview["revision"] != self.revision:
            raise ValueError("The assembly location changed. Refresh and preview again.")
        self.preview = preview
        return "Move preview accepted."

    def move(self):
        preview, self.preview = self.preview, None
        if preview is None:
            raise ValueError("Preview the destination before moving.")
        self._accept(self.remote.move_assembly(
            self.item_id, preview["revision"], preview["position"],
        ))
        return "Assembly moved. Anchor it when ready."

    def drive(self, direction, percent):
        self.preview = None
        state = self.state
        mobility = state["mobility"] if state is not None and state["phase"] == "unanchored" else None
        if mobility is None or not mobility["ready"]:
            raise ValueError("Unanchor an assembly with fueled and powered propulsion before applying thrust.")
        try:
            heading = tuple(float(value) for value in direction)
            throttle = float(percent) / 100.0
            magnitude = math.hypot(*heading)
            if len(heading) != 3 or not math.isfinite(magnitude) or magnitude == 0 or not 0 < throttle <= 1:
                raise ValueError()
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("Enter a nonzero world direction and a throttle above 0% and up to 100%.") from error
        result = self._accept(self.remote.drive_assembly(self.item_id, state["revision"], list(heading), throttle))
        return result["error"] or "Heading and throttle sent."

    def stop(self):
        self.preview = None
        state = self.state
        if state is None or state["phase"] != "unanchored" or state["mobility"] is None:
            raise ValueError("Refresh the released assembly before stopping.")
        result = self._accept(self.remote.stop_assembly(self.item_id, state["revision"]))
        return result["error"] or "Thrust stopped. Let the assembly settle before anchoring."

    def load_fuel(self, stack_id, quantity_text):
        self.preview = None
        state = self.state
        mobility = state["mobility"] if state is not None and state["phase"] == "anchored" else None
        source = mobility["sources"].get(stack_id) if mobility is not None else None
        if source is None:
            raise ValueError("Select compatible ship cargo fuel while the assembly is anchored and offline.")
        remaining = min(source[1], math.floor(mobility["capacity"] - mobility["fuel"]))
        if remaining <= 0:
            raise ValueError("The Fuel Bay has no room for another unit.")
        try:
            if type(quantity_text) not in (str, int):
                raise ValueError()
            quantity = int(quantity_text)
            if not 0 < quantity <= remaining:
                raise ValueError()
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(f"Enter a whole number of fuel units from 1 to {remaining}.") from error
        result = self._accept(self.remote.load_assembly_fuel(self.item_id, state["revision"], stack_id, quantity))
        return result["error"] or "Fuel loaded."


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
        default_height = 358
        default_minSize = (500, 358)
        __notifyevents__ = ["OnSessionChanged", "DoBallRemove", "DoBallsRemove", "OnSmartAssemblyRelocationChanged"]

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
            self._refresh_after_notice = False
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

            def button(label, action, width, parent=actions):
                return eveui.Button(parent=parent, align=align.to_left, width=width, padRight=5,
                                    label=label, func=lambda *_args: self._run(action))

            self._unanchor = button("Unanchor", lambda: self._model.set_anchored(False), 84)
            self._preview = button("Preview Move", self._preview_move, 95)
            self._move = button("Move Assembly", lambda: self._model.move(), 105)
            self._anchor = button("Anchor", lambda: self._model.set_anchored(True), 68)
            self._refresh = button("Refresh", self._refresh_state, 65)
            self._mobility = eveui.EveLabelMedium(parent=root, align=align.to_top, text="", padTop=12)
            self._heading_controls = eveui.Container(parent=root, align=align.to_top, height=98, padTop=4)
            eveui.EveLabelMedium(parent=self._heading_controls, align=align.to_top,
                                 text="Heading in world axes. Throttle is a percentage.")
            heading_row = eveui.Container(parent=self._heading_controls, align=align.to_top, height=30, padTop=4)
            self._heading = [SingleLineEditText(parent=heading_row, align=align.to_left, width=78,
                                               padRight=5, hintText=axis, maxLength=18) for axis in ("X", "Y", "Z")]
            self._throttle = SingleLineEditText(parent=heading_row, align=align.to_left, width=145,
                                                padRight=5, hintText="Throttle % (25 default)", maxLength=6)
            propulsion = eveui.Container(parent=self._heading_controls, align=align.to_top, height=30, padTop=4)
            self._drive = button("Apply Thrust", self._drive_assembly, 108, propulsion)
            self._stop = button("Stop Thrust", lambda: self._model.stop(), 103, propulsion)

            self._fuel_controls = eveui.Container(parent=root, align=align.to_top, height=56, padTop=4)
            self._fuel_hint = eveui.EveLabelMedium(parent=self._fuel_controls, align=align.to_top, text="")
            fuel_actions = eveui.Container(parent=self._fuel_controls, align=align.to_top, height=30, padTop=4)
            self._fuel_source_parent = eveui.Container(parent=fuel_actions, align=align.to_left, width=242, padRight=5)
            self._fuel_selection = None
            self._fuel_source_rows = {}
            self._fuel_quantity = SingleLineEditText(parent=fuel_actions, align=align.to_left, width=105,
                                                     padRight=5, hintText="Units (1 default)", maxLength=12)
            self._load_fuel = button("Load Fuel", self._load_assembly_fuel, 95, fuel_actions)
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

        def _drive_assembly(self):
            direction = [field.GetValue(registerHistory=False).strip() or "0" for field in self._heading]
            throttle = self._throttle.GetValue(registerHistory=False).strip() or "25"
            return self._model.drive(direction, throttle)

        def _load_assembly_fuel(self):
            stack_id = self._fuel_selection.GetValue() if self._fuel_selection is not None else None
            quantity = self._fuel_quantity.GetValue(registerHistory=False).strip() or "1"
            return self._model.load_fuel(stack_id, quantity)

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
                notice = _relocation_field(getattr(error, "dict", None), "notify")
                status = notice or str(error) or "The relocation action failed. Refresh and retry."
            finally:
                self._busy = False
            if not self._closed:
                if self._refresh_after_notice:
                    self._refresh_after_notice = False
                    if self._model.state is None:
                        self._run(self._refresh_state)
                        return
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
            if phase == "unanchored" and state["mobility"] is None and state["speed"] is not None:
                label += " · Speed {:.1f} m/s".format(state["speed"])
            self._phase.text = label
            self._unanchor.enabled = not self._busy and phase == "anchored"
            self._preview.enabled = not self._busy and phase == "unanchored"
            self._move.enabled = self._preview.enabled and self._model.preview is not None
            self._anchor.enabled = not self._busy and phase == "unanchored"
            self._refresh.enabled = not self._busy
            try:
                self._render_mobility(state, phase)
            except Exception:
                self._heading_controls.display = False
                self._fuel_controls.display = False
                _relocation_log.exception("Could not display assembly propulsion controls")

        def _render_mobility(self, state, phase):
            mobility = state["mobility"] if state is not None else None
            self._mobility.display = mobility is not None
            self._heading_controls.display = mobility is not None and phase == "unanchored"
            self._fuel_controls.display = mobility is not None and phase == "anchored"
            if mobility is None:
                return
            self._mobility.text = "Propulsion fuel {:g} / {:g}".format(mobility["fuel"], mobility["capacity"])
            if self._heading_controls.display:
                self._mobility.text += " · Throttle {:g}% · Speed {:.1f} m/s".format(
                    100 * mobility["throttle"], mobility["speed"])
                self._drive.enabled = not self._busy and mobility["ready"]
                self._stop.enabled = not self._busy
                if not mobility["ready"]:
                    self._mobility.text += " · Thrust unavailable"
            if not self._fuel_controls.display:
                return
            free = math.floor(mobility["capacity"] - mobility["fuel"])
            sources = mobility["sources"] if free > 0 else {}
            if sources != self._fuel_source_rows:
                self._render_fuel_sources(sources)
            self._fuel_source_parent.display = bool(sources)
            self._fuel_quantity.display = bool(sources)
            self._load_fuel.display = bool(sources)
            self._load_fuel.enabled = not self._busy and bool(sources) and self._fuel_selection is not None
            self._fuel_hint.text = ("Select fuel from ship cargo." if sources else
                                   "Fit a Fuel Bay and take the assembly offline to load fuel." if free <= 0 and not mobility["capacity"]
                                   else "The fitted Fuel Bay is full." if free <= 0
                                   else "Take the assembly offline and bring compatible fuel in ship cargo.")

        def _render_fuel_sources(self, sources):
            def type_label(type_id):
                try:
                    import evetypes
                    return escape(evetypes.GetName(type_id))
                except Exception:
                    return f"Type {type_id}"

            previous = self._fuel_selection.GetValue() if self._fuel_selection is not None else None
            self._fuel_source_parent.Flush()
            self._fuel_selection = None
            self._fuel_source_rows = {}
            if sources:
                options = [(f"{type_label(type_id)} ×{count} · Stack {item_id}", item_id)
                           for item_id, (type_id, count) in sources.items()]
                self._fuel_selection = eveui.Combo(parent=self._fuel_source_parent, align=eveui.Align.to_all,
                                                   options=options, select=previous if previous in sources else options[0][1])
                self._fuel_source_rows = sources

        def OnSmartAssemblyRelocationChanged(self, item_id, phase, revision):
            if self._closed or item_id != self._item_id or self._model is None or not self._model.observe(phase, revision):
                return
            self._draft_revision += 1
            self._clear_ghost()
            if self._busy:
                self._refresh_after_notice = True
            else:
                self._run(self._refresh_state)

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


def _owned_assembly_type(namespace, item_id, cr_data=None):
    if type(item_id) is not int or item_id <= 0:
        return None
    session = _relocation_runtime_value(namespace, "session")
    if not getattr(session, "shipid", None) or not getattr(session, "solarsystemid", None):
        return None
    if cr_data is None:
        manager = _relocation_runtime_value(namespace, "sm")
        cr_data = manager.GetService("michelle").GetCrData(item_id)
    type_id = _relocation_field(cr_data, "typeID")
    owner_id = getattr(session, "charid", None)
    owner = _relocation_field(cr_data, "charID") or _relocation_field(cr_data, "ownerID")
    status = _relocation_field(cr_data, "assembly_status")
    category = _relocation_field(cr_data, "categoryID")
    activation = _relocation_field(cr_data, "component_activate")
    active = activation in (True,) or (isinstance(activation, (tuple, list)) and bool(activation) and activation[0] in (True,))
    if (_relocation_field(cr_data, "itemID", item_id) != item_id
            or type(type_id) is not int or type_id <= 0 or not owner_id
            or (owner and owner != owner_id) or category not in (None, 22)
            or status not in (None, 1, 2)
            or (status is None and category != 22 and not active)
            or (activation is not None and not active)):
        return None
    return type_id


class _AssemblyRelocationMenuState:
    __notifyevents__ = ["OnSmartAssemblyRelocationChanged", "OnSessionChanged", "DoBallsRemove"]

    def __init__(self, namespace):
        self.namespace = namespace
        self.actor = None
        self.snapshot_generation = 0
        self.registered = False
        self.states = {}
        self.capabilities = {}
        self.refresh_at = {}

    def _clear(self):
        self.snapshot_generation += 1
        self.states.clear()
        self.capabilities.clear()
        self.refresh_at.clear()

    def _current_actor(self):
        actor = _power_binding_actor(self.namespace)
        if actor != self.actor:
            self.actor = actor
            self._clear()
        return actor

    def _remember(self, item_id, phase, revision):
        if (type(item_id) is not int or item_id <= 0 or phase not in _RELOCATION_PHASES
                or type(revision) is not int or revision < 0):
            return
        existing = self.states.get(item_id)
        if existing is None or revision > existing[1]:
            self.states[item_id] = (phase, revision)
            self.capabilities.pop(item_id, None)
            self.refresh_at.pop(item_id, None)

    def OnSmartAssemblyRelocationChanged(self, item_id, phase, revision):
        if self._current_actor() is not None:
            self._remember(item_id, phase, revision)

    def OnSessionChanged(self, _is_remote, _session, change):
        if any(key in change for key in ("charid", "shipid", "solarsystemid", "stationid", "structureid")):
            self._clear()

    def DoBallsRemove(self, _python_balls, is_release):
        if is_release:
            self._clear()

    def read(self, item_id, refresh=False):
        if self._current_actor() is None:
            return None
        if not refresh and time.monotonic() < self.refresh_at.get(item_id, 0):
            return self.capabilities.get(item_id)
        manager = _relocation_runtime_value(self.namespace, "sm")
        if not self.registered:
            try:
                manager.RegisterNotify(self)
                self.registered = True
            except Exception:
                _relocation_log.debug("Assembly relocation notifications are unavailable", exc_info=True)
        generation = self.snapshot_generation
        try:
            row = manager.RemoteSvc("smartAssemblyService").get_assembly_action_capabilities(item_id)
        except Exception:
            _relocation_log.debug("Assembly action capability is unavailable", exc_info=True)
            row = None
        self._current_actor()
        if generation != self.snapshot_generation:
            return None
        self.capabilities.pop(item_id, None)
        phase = _relocation_field(row, "relocationPhase")
        revision = _relocation_field(row, "relocationRevision")
        can_relocate = _relocation_field(row, "canRelocate") is True
        can_fit = _relocation_field(row, "canFit") is True
        if (_relocation_field(row, "itemID") == item_id and phase in _RELOCATION_PHASES
                and type(revision) is int and revision >= 0):
            self._remember(item_id, phase, revision)
            if self.states.get(item_id) == (phase, revision):
                self.capabilities[item_id] = (can_relocate, can_fit and phase == "anchored")
            else:
                # A notice received while this RPC was in flight is newer.
                return None
        elif (_relocation_field(row, "itemID") == item_id and phase is None and revision is None
                and can_fit and not can_relocate and not self.is_released(item_id)):
            self.capabilities[item_id] = (False, True)
        # A construction/activation denial must be retried on the next menu.
        if any(self.capabilities.get(item_id, ())):
            self.refresh_at[item_id] = time.monotonic() + 5
        else:
            self.refresh_at.pop(item_id, None)
        return self.capabilities.get(item_id)

    def is_released(self, item_id):
        current = self.states.get(item_id)
        return current is not None and current[0] != "anchored"


def _relocation_menu_context(namespace, item_id, cr_data=None, refresh=False):
    type_id = _owned_assembly_type(namespace, item_id, cr_data)
    if type_id is None:
        return None, None
    state = namespace["_evejs_assembly_relocation_menu_state"]
    return type_id, state.read(item_id, refresh=refresh)


def _open_assembly_relocation(namespace, item_id):
    try:
        type_id, capabilities = _relocation_menu_context(namespace, item_id, refresh=True)
        if capabilities is None or not capabilities[0]:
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


def _power_binding_actor(namespace):
    session = _relocation_runtime_value(namespace, "session")
    actor = tuple(getattr(session, key, None) for key in ("charid", "shipid", "solarsystemid"))
    return actor if all(actor) else None


def _power_binding_candidate(namespace, item_id, action, cr_data=None):
    actor = _power_binding_actor(namespace)
    if actor is None or type(item_id) is not int or not 0 < item_id <= 9_007_199_254_740_991:
        return None
    manager = _relocation_runtime_value(namespace, "sm")
    if cr_data is None:
        cr_data = manager.GetService("michelle").GetCrData(item_id)
    owner = _relocation_field(cr_data, "charID") or _relocation_field(cr_data, "ownerID")
    if owner != actor[0] or _relocation_field(cr_data, "assembly_status") != 1:
        return None
    remote = manager.RemoteSvc("smartAssemblyService")
    result = getattr(remote, _POWER_BINDING_ACTIONS[action][1])(item_id)
    candidate_id = _relocation_field(_relocation_field(result, "data"), "assemblyID")
    if (_relocation_field(result, "success") is not True or type(candidate_id) is not int
            or candidate_id != item_id or _power_binding_actor(namespace) != actor):
        return None
    return actor


def _power_binding_url(smart_assembly_service, item_id, action):
    url = urlsplit(smart_assembly_service.get_network_node_monitor_url(item_id))
    query = dict(parse_qsl(url.query, keep_blank_values=True))
    if (url.scheme not in ("http", "https") or not url.hostname or url.username or url.password
            or not url.path.rstrip("/").endswith("/client/networknode/monitor")
            or query.get("itemId") != str(item_id) or not query.get("tenant")):
        raise ValueError("The game returned an invalid Network Node monitor URL.")
    params = (("itemId", item_id), ("bindingAction", action), ("tenant", query["tenant"]))
    return urlunsplit(url._replace(query=urlencode(params)))


def _power_binding_window_type(namespace):
    existing_type = namespace.get("_evejs_power_binding_window")
    if existing_type is not None:
        return existing_type
    from carbonui import Align
    from carbonui.control.window import Window
    from carbonui.primitives.browser import Browser
    from frontier.web3.client.approval.context import ApprovalPromptContext

    class AssemblyPowerBindingWindow(Window):
        # Keep the window ID so its existing size and position carry forward.
        default_windowID = "EveJSAssemblyPowerDelink"
        default_caption = _POWER_BINDING_ACTIONS["delink"][0]
        default_width = 1024
        default_height = 768
        default_minSize = (650, 460)
        __notifyevents__ = ["OnSessionChanged"]

        def ApplyAttributes(self, attributes):
            super().ApplyAttributes(attributes)
            try:
                item_id = _relocation_field(attributes, "assembly_id")
                action = _relocation_field(attributes, "binding_action")
                self._binding_key = (item_id, action)
                self.caption = _POWER_BINDING_ACTIONS[action][0]
                url = _relocation_field(attributes, "monitor_url")
                wallet = _relocation_field(attributes, "sui_wallet")
                self._approval_context = ApprovalPromptContext(parent=self.GetMainArea(), align=Align.TOALL)
                self._browser = Browser(
                    parent=self._approval_context.content, align=Align.TOALL, url=url,
                    extensions=[wallet.create_wallet_provider_extension(self._approval_context.queue)],
                )
            except Exception:
                self.Close()
                raise

        def OnSessionChanged(self, _is_remote, _session, change):
            if any(key in change for key in ("charid", "shipid", "solarsystemid")):
                self.Close()

    namespace["_evejs_power_binding_window"] = AssemblyPowerBindingWindow
    return AssemblyPowerBindingWindow


def _power_binding_notice(namespace, text):
    try:
        _relocation_runtime_value(namespace, "eve").Message("CustomNotify", {"notify": text})
    except Exception:
        _relocation_log.exception("Could not show the assembly power binding message")


def _open_power_binding(namespace, item_id, action):
    title = _POWER_BINDING_ACTIONS[action][0]
    try:
        actor = _power_binding_candidate(namespace, item_id, action)
        if actor is None:
            _power_binding_notice(namespace, f"{title} is no longer available for this assembly. Refresh the assembly and try again.")
            return
        manager = _relocation_runtime_value(namespace, "sm")
        service = manager.GetService("smartAssemblySvc")
        url = _power_binding_url(service, item_id, action)
        window = _power_binding_window_type(namespace)
        if _power_binding_actor(namespace) != actor:
            return
        existing = window.GetIfOpen()
        if existing is not None and existing._binding_key != (item_id, action):
            existing.Close()
        window.Open(assembly_id=item_id, binding_action=action, monitor_url=url, sui_wallet=service.sui_wallet)
    except Exception:
        _relocation_log.exception("Could not open %s", title)
        _power_binding_notice(namespace, f"Could not open {title}.")


def _evejs_install_3712181_smart_assembly_relocation(namespace):
    try:
        menu_type = namespace["MenuSvc"]
        original = menu_type.CelestialMenu
        if getattr(original, "_evejs_assembly_relocation", False):
            return
    except Exception:
        _relocation_log.exception("Could not install assembly relocation controls")
        return

    state = _AssemblyRelocationMenuState(namespace)
    namespace["_evejs_assembly_relocation_menu_state"] = state
    try:
        checker = namespace["CelestialChecker"]
        original_offer = checker.OfferOpenSmartAssembly

        @wraps(original_offer)
        def offer_open_assembly(self):
            offered = original_offer(self)
            if offered:
                try:
                    item_id = _relocation_field(self.item, "itemID")
                    if _owned_assembly_type(namespace, item_id, self.item) is not None:
                        state.read(item_id)
                        if state.is_released(item_id):
                            return False
                except Exception:
                    _relocation_log.exception("Could not check assembly interaction availability")
            return offered

        # Stock merged and unmerged menus use this check for the Interact action.
        checker.OfferOpenSmartAssembly = offer_open_assembly
    except (AttributeError, KeyError):
        _relocation_log.debug("Stock assembly interaction check is unavailable", exc_info=True)
    except Exception:
        _relocation_log.exception("Could not install assembly interaction gating")

    @wraps(original)
    def celestial_menu(self, itemID, mapItem=None, crData=None, typeID=None, parentID=None, hint=None):
        menu = original(self, itemID, mapItem, crData, typeID, parentID, hint)
        if mapItem is not None or type(itemID) is not int or itemID <= 0:
            return menu
        target_type, capabilities = None, None
        try:
            session = _relocation_runtime_value(namespace, "session")
            if not getattr(session, "shipid", None) or not getattr(session, "solarsystemid", None):
                return menu
            if crData is None:
                manager = _relocation_runtime_value(namespace, "sm")
                crData = manager.GetService("michelle").GetCrData(itemID)
            target_type, capabilities = _relocation_menu_context(namespace, itemID, crData)
            if capabilities is not None and capabilities[0]:
                menu.append(["Relocate Assembly", _open_assembly_relocation, (namespace, itemID)])
        except Exception:
            _relocation_log.exception("Could not add the assembly relocation action")
        try:
            if capabilities is not None and capabilities[1] and target_type in _STANDALONE_FITTING_TYPES_3712181:
                from frontier.smart_assemblies.client.window.window import _evejs_assembly_fitting_context_entry
                entry = _evejs_assembly_fitting_context_entry(itemID, crData, capability_verified=True)
                if entry is not None:
                    menu.append(entry)
        except ImportError:
            # An older fitting window still supports the normal stock and relocation actions.
            _relocation_log.debug("Assembly fitting action unavailable", exc_info=True)
        except Exception:
            _relocation_log.exception("Could not add the assembly fitting action")
        if crData is not None:
            for action, (title, _) in _POWER_BINDING_ACTIONS.items():
                try:
                    if _power_binding_candidate(namespace, itemID, action, crData) is not None:
                        menu.append([title, _open_power_binding, (namespace, itemID, action)])
                except Exception:
                    _relocation_log.debug("Could not check %s eligibility", title, exc_info=True)
        return menu

    celestial_menu._evejs_assembly_relocation = True
    menu_type.CelestialMenu = celestial_menu
