"""Render assembly channels in the native Frontier galaxy map."""

import builtins
from datetime import datetime, timezone
from functools import wraps
import logging
from math import isfinite, sqrt
from time import monotonic


_galaxy_channel_log = logging.getLogger(__name__)
_GALAXY_REFRESH_SECONDS = 8.0
_GALAXY_MAX_PAGES = 512
_GALAXY_HANDOFF_SECONDS = 20.0
_GALAXY_CHANNELS = {"off": "Assembly channels off", "owned": "Your assets", "tribe": "Tribe assets",
                    "discoveries": "Discoveries"}
_GALAXY_TRIBE_SCOPED_CHANNELS = ("tribe", "discoveries")
_GALAXY_TRIBE_CHANGE = "OnAssemblyMapTribeChanged"
_GALAXY_TRIBE_EVENTS = (_GALAXY_TRIBE_CHANGE, "OnCorporationMemberChanged")
_GALAXY_POWER = ("online", "offline", "unknown")
_GALAXY_ROUTES = {"gate": "Smart Gate", "catapult": "Catapult"}
_GALAXY_ROUTE_STATUS = {"active": "Available", "inactive": "Unavailable", "unknown": "Status unknown"}
_GALAXY_ASSET_ICON = "res:/ui/texture/classes/frontier/hud/bracket/icon/smart_assembly_16.png"


def _galaxy_system_id(value):
    return type(value) is int and value > 0


def _galaxy_observation_time(value):
    return value if type(value) is int and 0 < value <= 253402300799999 else None


def _galaxy_observed_label(value):
    if value is not None:
        try:
            time = datetime.fromtimestamp(value // 1000, timezone.utc)
            return f"Last observed {time:%Y-%m-%d %H:%M UTC}"
        except (OSError, OverflowError, ValueError):
            pass
    return ""


def _galaxy_counts(row):
    counts = row.get("counts")
    if isinstance(counts, dict):
        values = []
        for category in ("node", "assembly"):
            bucket = counts.get(category)
            if not isinstance(bucket, dict):
                return None
            values.extend(bucket.get(status) for status in _GALAXY_POWER)
        if all(type(value) is int and value >= 0 for value in values) and any(values):
            return tuple(values)
    return None


def _read_galaxy_channel(fetch, current):
    systems, links, cursors = {}, {}, set()
    cursor = None
    for _ in range(_GALAXY_MAX_PAGES):
        if not current():
            return None
        page = fetch(cursor)
        if not current():
            return None
        if not isinstance(page, dict):
            raise ValueError("Missing galaxy assembly channel page")
        system_rows, link_rows = page.get("systems"), page.get("links")
        if not isinstance(system_rows, (list, tuple)) or not isinstance(link_rows, (list, tuple)):
            raise ValueError("Invalid galaxy assembly channel page")
        for row in system_rows:
            if isinstance(row, dict) and _galaxy_system_id(row.get("systemID")):
                counts = _galaxy_counts(row)
                if counts is not None:
                    systems[row["systemID"]] = (counts, _galaxy_observation_time(row.get("lastObservedAtMs")))
        for row in link_rows:
            if not isinstance(row, dict):
                continue
            key, kind, status = row.get("id"), row.get("kind"), row.get("status")
            source, destination = row.get("sourceSystemID"), row.get("destinationSystemID")
            if (isinstance(key, str) and key and isinstance(kind, str) and kind in _GALAXY_ROUTES
                    and isinstance(status, str) and status in _GALAXY_ROUTE_STATUS and _galaxy_system_id(source)
                    and (destination is None or _galaxy_system_id(destination))):
                links[key] = (kind, status, source, destination, _galaxy_observation_time(row.get("lastObservedAtMs")))
        cursor = page.get("nextCursor")
        if cursor is None:
            return systems, links
        if not isinstance(cursor, str) or not cursor or cursor in cursors:
            break
        cursors.add(cursor)
    raise ValueError("Invalid galaxy assembly channel continuation")


def _galaxy_route_lines(source, destination, kind, status, historical=False):
    delta = tuple(end - start for start, end in zip(source, destination))
    distance = sqrt(sum(value * value for value in delta))
    if distance == 0:
        return
    unit = tuple(value / distance for value in delta)
    sideways = (-unit[2], 0.0, unit[0])
    span = sqrt(sum(value * value for value in sideways))
    sideways = tuple(value / span for value in sideways) if span else (1.0, 0.0, 0.0)
    color = {"active": (0.36, 0.85, 0.94, 0.9), "inactive": (0.64, 0.65, 0.68, 0.5),
             "unknown": (0.7, 0.7, 0.7, 0.65)}[status]

    def point(frac, offset=0):
        return tuple(start + frac * diff + offset * side
                     for start, diff, side in zip(source, delta, sideways))

    if historical:
        color = (0.82, 0.76, 0.51, 0.8)
        for step in range(0, 36, 3):
            yield point(step / 36), point((step + 1) / 36), color
    elif status == "active":
        yield source, destination, color
    else:
        for step in range(0, 12, 2):
            yield point(step / 12), point((step + 1) / 12), color
    direction = [(0.75, 0.66)] if kind == "catapult" else [(0.75, 0.66), (0.25, 0.34)]
    for tip, tail in direction:
        for side in (-1, 1):
            yield point(tip), point(tail, distance * 0.035 * side), color


def _galaxy_marker_class(native_marker, ui, label_class):
    class GalaxyAssemblyMarker(native_marker):
        def __init__(self, counts, observed, route_hints, **attributes):
            self._assembly_counts = counts
            self._assembly_observed = observed
            self._assembly_route_hints = route_hints
            super().__init__(typeID=88092, texturePath=_GALAXY_ASSET_ICON, **attributes)
            self.projectBracket.offsetY = -12

        def Load(self):
            if self.isLoaded:
                return
            super().Load()
            try:
                label_class(parent=self.markerContainer, align=ui.CENTERLEFT, state=ui.UI_DISABLED,
                            left=18, text=str(sum(self._assembly_counts)))
            except Exception:
                _galaxy_channel_log.debug("Could not label an assembly marker count", exc_info=True)

        def GetLabelText(self):
            nodes = self._assembly_counts[:3]
            assemblies = self._assembly_counts[3:]
            node_text = " / ".join(f"{count} {status}" for count, status in zip(nodes, _GALAXY_POWER))
            assembly_text = " / ".join(f"{count} {status}" for count, status in zip(assemblies, _GALAXY_POWER))
            sections = [f"Network Nodes {node_text}", f"Smart Assemblies {assembly_text}"]
            observed = _galaxy_observed_label(self._assembly_observed)
            if observed:
                sections.append(observed)
            sections.extend(self._assembly_route_hints)
            return "<br>".join(sections)

        def GetBracketLabelText(self):
            return str(sum(self._assembly_counts))

        def ClickMarker(self):
            try:
                self.markerHandler.mapView.SetActiveItemID(itemID=self.solarSystemID, zoomToItem=True)
            except Exception:
                _galaxy_channel_log.debug("Could not select an assembly marker system", exc_info=True)

    return GalaxyAssemblyMarker


class _GalaxyAssemblyChannel:
    def __init__(self, view, native):
        self.view = view
        self.native = native
        self._channel = "off"
        self._generation = 0
        self._closed = False
        self._snapshot = None
        self._snapshot_scope = None
        self._markers = {}
        self._marker_handler = None
        self._line_object = None
        self._line_key = None
        self._status_label = None
        self._combo = None
        self._tribe_notify_manager = None
        self._tribe_notify_events = []
        self._pending_route = None
        self._route_deadline = None
        self._focused_route = None
        self._route_message = ""
        self.stock_suppressed = False

    def install_controls(self):
        from carbonui.control.combo import Combo
        from eve.client.script.ui.control.eveLabel import EveLabelSmall

        ui = self.native["uiconst"]
        self._marker_class = _galaxy_marker_class(self.native["MarkerOwnBase"], ui, EveLabelSmall)
        controls = self.native["Container"](parent=self.view.overlayTools, align=ui.BOTTOMLEFT,
                                            width=210, height=50, idx=0)
        try:
            self._status_label = EveLabelSmall(parent=controls, align=ui.TOPLEFT, state=ui.UI_DISABLED)
            self._combo = Combo(parent=controls, align=ui.TOPLEFT, top=17, width=190,
                                options=[(label, channel) for channel, label in _GALAXY_CHANNELS.items()],
                                select="off", callback=self._select)
        except Exception:
            controls.Close()
            raise
        self._tribe_notify_manager = getattr(builtins, "sm", None)
        for event in _GALAXY_TRIBE_EVENTS:
            try:
                self._tribe_notify_manager.RegisterForNotifyEvent(self, event)
                self._tribe_notify_events.append(event)
            except Exception:
                _galaxy_channel_log.debug("Could not subscribe to tribe map changes", exc_info=True)

    def _select(self, control, _key, value):
        try:
            if (not self._closed and value in _GALAXY_CHANNELS and control.GetValue() == value
                    and value != self._channel):
                self._channel = value
                self.restart()
        except Exception:
            _galaxy_channel_log.debug("Could not select a galaxy assembly channel", exc_info=True)

    def _status(self, text):
        try:
            if self._status_label is not None and not self._status_label.destroyed:
                self._status_label.text = text
        except Exception:
            _galaxy_channel_log.debug("Could not update the galaxy assembly channel status", exc_info=True)

    def _scope(self):
        session = getattr(builtins, "session", None)
        return getattr(session, "userid", None), getattr(session, "charid", None)

    def _current(self, generation, scope):
        return (not self._closed and not self.view.destroyed and self._channel != "off"
                and self._generation == generation and self._scope() == scope)

    def reset(self, restore_stock=True):
        self._generation += 1
        self._snapshot = None
        self._snapshot_scope = None
        self._pending_route = None
        self._route_deadline = None
        self._focused_route = None
        self._route_message = ""
        self._clear_markers()
        self._clear_lines()
        self._restore_stock(restore_stock)

    def restart(self, route=None, expected_scope=None):
        generation = self._generation + 1
        self.reset()
        if generation != self._generation:
            return False
        if self._closed or self._channel == "off":
            self._status("")
            return False
        scope = self._scope()
        if expected_scope is not None and scope != expected_scope:
            return False
        if not scope[1]:
            self._status("Select a character")
            return False
        self._pending_route = route
        if route is not None:
            self._route_deadline = monotonic() + _GALAXY_HANDOFF_SECONDS
        self._status("Loading assembly route…" if route is not None else "Loading assembly channel…")
        try:
            self.native["uthread2"].start_tasklet(self._watch, generation, scope)
        except Exception:
            self._pending_route = None
            self._status("Assembly channel unavailable")
            _galaxy_channel_log.debug("Could not start the galaxy assembly refresh", exc_info=True)
            return False
        return True

    def focus_route(self, channel, route_id, kind, source, destination, scope):
        if (self._closed or self.view.destroyed or self._combo is None or scope != self._scope() or not scope[1]
                or channel not in _GALAXY_CHANNELS or channel == "off"
                or kind not in _GALAXY_ROUTES or not isinstance(route_id, str) or not route_id
                or not _galaxy_system_id(source) or not _galaxy_system_id(destination) or source == destination):
            return False
        self._combo.SelectItemByValue(channel, triggerCallback=False)
        if scope != self._scope() or self._closed or self.view.destroyed:
            return False
        self._channel = channel
        return self.restart((route_id, kind, source, destination), expected_scope=scope)

    def OnAssemblyMapTribeChanged(self, *_unused):
        if not self._closed and self._channel in _GALAXY_TRIBE_SCOPED_CHANNELS:
            self.restart()

    def OnCorporationMemberChanged(self, corporation_id, _character_id, _changes):
        if corporation_id == getattr(getattr(builtins, "session", None), "corpid", None):
            self.OnAssemblyMapTribeChanged()

    def close(self):
        self._closed = True
        if self._tribe_notify_manager is not None:
            manager, self._tribe_notify_manager = self._tribe_notify_manager, None
            for event in self._tribe_notify_events:
                try:
                    manager.UnregisterForNotifyEvent(self, event)
                except Exception:
                    _galaxy_channel_log.debug("Could not unsubscribe from tribe map changes", exc_info=True)
        self.reset(restore_stock=False)

    def _watch(self, generation, scope):
        def current():
            return self._current(generation, scope)

        while current():
            try:
                remote_map = builtins.sm.RemoteSvc("map")
                snapshot = _read_galaxy_channel(
                    lambda cursor: remote_map.GetAssemblyMapChannel("galaxy", self._channel, None, cursor), current,
                )
            except Exception:
                _galaxy_channel_log.debug("Could not read the galaxy assembly channel", exc_info=True)
                snapshot = None
            if not current():
                return
            self._snapshot = snapshot
            self._snapshot_scope = scope
            self.render()
            if current():
                self.native["uthread2"].sleep(_GALAXY_REFRESH_SECONDS)

    def _clear_markers(self):
        for marker_id in self._markers:
            self._remove_marker(marker_id)
        self._markers.clear()
        self._marker_handler = None

    def _remove_marker(self, marker_id):
        try:
            self._marker_handler.RemoveMarker(marker_id)
        except Exception:
            _galaxy_channel_log.debug("Could not remove a galaxy assembly marker", exc_info=True)

    def _clear_lines(self):
        line_object, self._line_object = self._line_object, None
        self._line_key = None
        if line_object is not None:
            root, lines = line_object
            try:
                root.children.remove(lines)
            except Exception:
                try:
                    lines.display = False
                except Exception:
                    _galaxy_channel_log.debug("Could not remove the galaxy assembly route lines", exc_info=True)

    def _restore_stock(self, refresh=True):
        previously_suppressed = self.stock_suppressed
        self.stock_suppressed = False
        if previously_suppressed and refresh:
            try:
                self.view.RefreshOwnBaseMarkers()
            except Exception:
                _galaxy_channel_log.debug("Could not restore the native asset markers", exc_info=True)

    def render(self):
        if self._closed or self._channel == "off" or self.view.destroyed:
            return
        try:
            if self._snapshot is None or self._snapshot_scope != self._scope():
                self._pending_route = None
                self._focused_route = None
                self._route_message = ""
                self._clear_markers()
                self._clear_lines()
                self._restore_stock()
                self._status("Assembly channel unavailable")
            elif self.view.markersHandler is not None and self.view.mapRoot is not None:
                self._render_snapshot()
            elif self._pending_route is not None and monotonic() >= self._route_deadline:
                self._pending_route = None
                self._status("Assembly route unavailable")
        except Exception:
            _galaxy_channel_log.debug("Could not update the galaxy assembly overlay", exc_info=True)
            self._clear_markers()
            self._clear_lines()
            self._restore_stock()
            self._status("Assembly channel unavailable")

    def _render_snapshot(self):
        epoch = self.native["mapViewData"].GetEpoch()
        layout = self.view.layoutHandler
        systems, links = self._snapshot
        positions, route_hints, visible_routes = {}, {}, {}

        def position(system_id):
            if system_id not in positions:
                positions[system_id] = None
                try:
                    node = layout.GetNodeBySolarSystemID(system_id) if epoch.has_system(system_id) else None
                    if node is not None:
                        xyz = tuple(node.position)
                        if len(xyz) == 3 and all(isfinite(value) for value in xyz):
                            positions[system_id] = xyz
                except Exception:
                    _galaxy_channel_log.debug("Could not locate a galaxy assembly system", exc_info=True)
            return positions[system_id]

        for route_id, (kind, status, source_id, destination_id, observed) in links.items():
            source = position(source_id)
            if source is None:
                continue
            destination = position(destination_id) if destination_id is not None else None
            route_name = _GALAXY_ROUTES[kind]
            if destination is None:
                hint = f"{route_name} · Destination unknown"
            else:
                hint = f"{route_name} · {_GALAXY_ROUTE_STATUS[status]}"
                visible_routes[route_id] = (source, destination, kind, status, observed is not None)
            observation = _galaxy_observed_label(observed)
            if observation:
                hint += f" · {observation}"
            route_hints.setdefault(source_id, []).append(hint)
        marker_type = self.native["mapViewConst"].MARKERID_OWN_BASE
        marker_rows = {(marker_type, system_id, "evejsAssemblyChannel"): (counts, observed, tuple(route_hints.get(system_id, ())))
                       for system_id, (counts, observed) in systems.items() if position(system_id) is not None}
        self._render_markers(marker_rows, positions, marker_type)
        self._update_route_focus(links, visible_routes)
        focused = self._focused_route[0] if self._focused_route is not None else None
        self._render_lines(tuple((*route, route_id == focused) for route_id, route in visible_routes.items()))
        empty = "No discoveries" if self._channel == "discoveries" else "No visible assets"
        self._status(self._route_message or ("" if marker_rows else empty))

    def _update_route_focus(self, links, visible_routes):
        requested = self._pending_route or self._focused_route
        if requested is None:
            return
        route_id, kind, source, destination = requested
        current = links.get(route_id)
        matches = current and current[0] == kind and (
            current[2:4] == (source, destination) or (kind == "gate" and current[2:4] == (destination, source))
        )
        expired = self._pending_route is not None and monotonic() >= self._route_deadline
        if not matches or expired or (self._focused_route is not None and route_id not in visible_routes):
            self._pending_route = None
            self._focused_route = None
            self._route_message = "Assembly route unavailable"
        elif self._pending_route is not None:
            self._route_message = "Waiting for route positions…"
            if route_id not in visible_routes or not getattr(self.view.mapRoot, "display", True):
                return
            try:
                if self.view.FocusCameraOnMultipleSystems((source, destination), animate=True):
                    self._pending_route = None
                    self._focused_route = requested
                    self._route_message = f"Showing {_GALAXY_ROUTES[kind]} route"
            except Exception:
                _galaxy_channel_log.debug("Could not focus the assembly route", exc_info=True)

    def _render_markers(self, rows, positions, marker_type):
        handler = self.view.markersHandler
        if self._marker_handler is not handler:
            self._clear_markers()
            self._marker_handler = handler
        for marker_id, previous_row in tuple(self._markers.items()):
            if rows.get(marker_id) != previous_row or handler.GetMarkerByID(marker_id) is None:
                self._remove_marker(marker_id)
                self._markers.pop(marker_id)
        for marker_id, (counts, observed, route_hints) in rows.items():
            if marker_id in self._markers:
                continue
            system_id = marker_id[1]
            try:
                handler.AddSolarSystemBasedMarker(
                    marker_id, self._marker_class, solarSystemID=system_id, counts=counts, observed=observed, route_hints=route_hints,
                    mapPositionLocal=(0.0, 0.0, 0.0), mapPositionSolarSystem=positions[system_id],
                )
                self._markers[marker_id] = (counts, observed, route_hints)
            except Exception:
                self._remove_marker(marker_id)
                _galaxy_channel_log.debug("Could not add a galaxy assembly marker", exc_info=True)
        if rows and not self._markers:
            raise RuntimeError("No galaxy assembly markers could be rendered")
        for marker in handler.GetMarkersByType(marker_type):
            if len(marker.markerID) == 2:
                self._remove_marker(marker.markerID)
        self.stock_suppressed = True

    def _render_lines(self, routes):
        root = self.view.mapRoot
        if self._line_key == (root, routes):
            return
        self._clear_lines()
        if not routes:
            return
        try:
            lines = self.native["mapViewUtil"].CreateLineSet(pickEnabled=False)
            lines.name = "AssemblyChannelRoutes"
            lines.lineEffect.effectFilePath = self.native["LINE_EFFECT"]
            if self.view.distanceRangeLines is not None:
                lines.lineEffect.parameters.append(self.view.distanceRangeLines)
            for route in routes:
                try:
                    geometry, focus = route[:-1], route[-1]
                    for start, end, color in _galaxy_route_lines(*geometry):
                        lines.AddStraightLine(start, color, end, color, 5 if focus else 2.5)
                except Exception:
                    _galaxy_channel_log.debug("Could not draw a galaxy assembly route", exc_info=True)
            lines.SubmitChanges()
            root.children.append(lines)
            self._line_object = (root, lines)
            self._line_key = (root, routes)
        except Exception:
            _galaxy_channel_log.debug("Could not create the galaxy assembly line set", exc_info=True)


def _evejs_install_galaxy_map_channels(native):
    cls = native["MapView"]
    original_apply = cls.ApplyAttributes
    original_close = cls.Close
    original_session = cls.OnSessionChanged
    original_layout = cls.LayoutChangeCompleted
    original_refresh = cls.RefreshOwnBaseMarkers

    @wraps(original_apply)
    def apply(view, attributes):
        result = original_apply(view, attributes)
        try:
            if (view.mapViewID == native["MAPVIEW_PRIMARY_ID"] and view.cloneSelectionController is None
                    and getattr(view, "overlayTools", None) is not None):
                channel = _GalaxyAssemblyChannel(view, native)
                channel.install_controls()
                view._evejs_galaxy_channel = channel
        except Exception:
            _galaxy_channel_log.debug("Could not install the galaxy assembly channel controls", exc_info=True)
        return result

    @wraps(original_close)
    def close(view):
        channel = getattr(view, "_evejs_galaxy_channel", None)
        if channel is not None:
            channel.close()
        return original_close(view)

    @wraps(original_session)
    def on_session_changed(view, is_remote, session, change):
        channel = getattr(view, "_evejs_galaxy_channel", None)
        if channel is not None and ("charid" in change or "userid" in change or (
                "corpid" in change and channel._channel in _GALAXY_TRIBE_SCOPED_CHANNELS)):
            channel.reset(restore_stock=False)
            try:
                return original_session(view, is_remote, session, change)
            finally:
                channel.restart()
        return original_session(view, is_remote, session, change)

    @wraps(original_layout)
    def on_layout_completed(view, changed_systems):
        result = original_layout(view, changed_systems)
        channel = getattr(view, "_evejs_galaxy_channel", None)
        if channel is not None and channel._snapshot is not None:
            channel.render()
        return result

    @wraps(original_refresh)
    def refresh_native_assets(view):
        channel = getattr(view, "_evejs_galaxy_channel", None)
        if channel is None or not channel.stock_suppressed:
            return original_refresh(view)

    cls.ApplyAttributes = apply
    cls.Close = close
    cls.OnSessionChanged = on_session_changed
    cls.LayoutChangeCompleted = on_layout_completed
    cls.RefreshOwnBaseMarkers = refresh_native_assets
