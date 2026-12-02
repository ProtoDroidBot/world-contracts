"""Show Smart Assembly channels in the native System View."""

import builtins
from collections import Counter
from datetime import datetime, timezone
from functools import wraps
from html import escape
import logging
from math import hypot, isfinite
from time import monotonic
import weakref


_solar_map_log = logging.getLogger(__name__)
_SOLAR_CHANNELS = {
    "ownedActive": "Your active", "ownedInactive": "Your inactive",
    "tribeActive": "Tribe active", "tribeInactive": "Tribe inactive", "discoveries": "Discoveries",
}
_SOLAR_CATEGORIES = {"node": "Network Nodes", "assembly": "Smart Assemblies"}
_SOLAR_STATUS = {
    "online": ("Online", (0.45, 0.88, 0.61, 1.0)),
    "producing": ("Producing", (0.97, 0.85, 0.38, 1.0)),
    "productionIdle": ("Production idle", (1.0, 0.68, 0.36, 1.0)),
    "offline": ("Offline", (1.0, 0.49, 0.45, 1.0)),
    "unanchored": ("Unanchored", (0.67, 0.69, 0.68, 1.0)),
    "destroyed": ("Destroyed", (0.67, 0.69, 0.68, 1.0)),
    "unknown": ("Status unknown", (0.92, 0.92, 0.89, 1.0)),
}
_SOLAR_LINKS = {
    "power": ("Power", "→"),
    "creation": ("Creation resources", "→"),
    "network": ("Network link", "↔"),
    "production": ("Production and storage", "→"),
    "gate": ("Smart Gate", "↔"),
    "catapult": ("Catapult", "→"),
}
_SOLAR_LINK_STATUS = {"active": "Active", "inactive": "Unavailable", "unknown": "Status unknown"}
_SOLAR_REFRESH_SECONDS = 15
_SOLAR_MAX_PAGES = 32
_SOLAR_PERSONAL_CHANNELS = ("ownedActive", "ownedInactive")
_SOLAR_BRACKET_ICON_ROOT = "res:/ui/texture/classes/frontier/hud/bracket/icon/"
_SOLAR_GALAXY_CHANNEL = {
    "ownedActive": "owned", "ownedInactive": "owned",
    "tribeActive": "tribe", "tribeInactive": "tribe", "discoveries": "discoveries",
}


def _solar_asset_id(value):
    return isinstance(value, str) and value.isascii() and value.isdecimal() and not value.startswith("0")


def _solar_observation_label(row):
    observed = row.get("lastObservedAtMs")
    if type(observed) is int and observed > 0:
        try:
            return datetime.fromtimestamp(observed / 1000, timezone.utc).strftime("Last observed %Y-%m-%d %H:%M UTC")
        except (ValueError, OverflowError, OSError):
            pass
    return ""


def _solar_row_key(row, name, options):
    value = row.get(name)
    return isinstance(value, str) and value in options


def _solar_icon(row):
    travel = row.get("travelKind") in ("gate", "catapult")
    try:
        from brackets.client import get_icon_texture

        texture = get_icon_texture(84955 if row.get("travelKind") == "catapult" else row.get("typeID"))
        if texture:
            return texture
    except Exception:
        _solar_map_log.debug("Could not resolve a native Smart Assembly glyph", exc_info=True)
    return _SOLAR_BRACKET_ICON_ROOT + ("smart_gate_16.png" if travel else "smart_assembly_16.png")


def _solar_can_handoff(row):
    source, destination = row.get("sourceSystemID"), row.get("destinationSystemID")
    return (row.get("kind") in ("gate", "catapult") and bool(row.get("id"))
            and type(source) is int and source > 0
            and type(destination) is int and destination > 0 and source != destination)


def _solar_channel_pages(read_page, is_current, channel, system_id, character_id=None):
    assets, links, cursors, fallback = {}, {}, set(), set()
    cursor = None
    refresh_seconds = _SOLAR_REFRESH_SECONDS
    for _ in range(_SOLAR_MAX_PAGES):
        if not is_current():
            return None
        page = read_page(channel, system_id, cursor)
        if not is_current():
            return None
        if not isinstance(page, dict) or any(not isinstance(page.get(key), (list, tuple))
                                             for key in ("assets", "links")):
            raise ValueError("System View channel is unavailable")
        for key, expected in (("characterID", character_id), ("systemID", system_id), ("channel", channel)):
            if expected is not None and key in page and page[key] != expected:
                raise ValueError("System View channel response does not match the active view")
        server_now, deadline = page.get("serverNowMs"), page.get("nextRefreshAtMs")
        if type(server_now) is int and type(deadline) is int and deadline >= server_now:
            refresh_seconds = min(refresh_seconds, max(0.2, (deadline - server_now) / 1000))
        for row in page["assets"]:
            if not isinstance(row, dict) or not _solar_asset_id(row.get("itemID")) or row.get("systemID") != system_id:
                continue
            if (_solar_row_key(row, "category", _SOLAR_CATEGORIES) and _solar_row_key(row, "status", _SOLAR_STATUS)):
                previous = assets.get(row["itemID"])
                if previous is None or previous.get("context") is True:
                    assets[row["itemID"]] = row
            else:
                fallback.add(row["itemID"])
        for row in page["links"]:
            if (isinstance(row, dict) and isinstance(row.get("id"), str)
                    and _solar_row_key(row, "kind", _SOLAR_LINKS)
                    and _solar_row_key(row, "status", _SOLAR_LINK_STATUS)
                    and system_id in (row.get("sourceSystemID"), row.get("destinationSystemID"))):
                links[row["id"]] = row
        cursor = page.get("nextCursor")
        if cursor is None:
            return assets, links, fallback.difference(assets), refresh_seconds
        if not isinstance(cursor, str) or not cursor or cursor in cursors:
            raise ValueError("Invalid System View channel cursor")
        cursors.add(cursor)
    raise ValueError("System View channel exceeded its page limit")


def _solar_marker_rows(assets, system_id, scale):
    for item_id, row in assets.items():
        position = row.get("position")
        if row.get("systemID") != system_id or not isinstance(position, dict):
            continue
        xyz = tuple(position.get(axis) for axis in ("x", "y", "z"))
        try:
            if not all(type(value) in (float, int) and isfinite(value) for value in xyz):
                continue
            scene_position = tuple(value * scale for value in xyz)
        except OverflowError:
            continue
        if all(isfinite(value) for value in scene_position):
            yield item_id, scene_position, row


def _solar_local_links(links, markers, system_id):
    # A power binding and a Creation binding can share a path. Show one line
    # for that path and keep their individual statuses in the panel.
    paths = {}
    for row in links.values():
        if (row.get("sourceSystemID") != system_id or row.get("destinationSystemID") != system_id
                or row.get("kind") == "catapult"):
            continue
        source, destination = row.get("sourceItemID"), row.get("destinationItemID")
        if not _solar_asset_id(source) or not _solar_asset_id(destination):
            continue
        if source not in markers or destination not in markers or markers[source] == markers[destination]:
            continue
        kind = row["kind"]
        if kind in ("power", "creation"):
            path = ("network", *sorted((source, destination)))
        else:
            path = (kind, source, destination)
        historical = row.get("lastObservedAtMs") is not None
        active = row["status"] == "active" and not historical
        previous = paths.get(path)
        if previous is None or (active and not previous[2]):
            direction = 2 if kind == "gate" else int(kind == "production")
            paths[path] = (markers[source], markers[destination], active, historical, direction)
    return tuple(paths.values())


def _solar_screen_groups(positions):
    groups = {}
    for item_id, (x, y) in positions.items():
        groups.setdefault((round(x / 38), round(y / 38)), []).append(item_id)
    return tuple(tuple(group) for group in groups.values() if len(group) > 1)


def _solar_native_hidden(source, key):
    suppression = getattr(source, "_evejs_solar_suppression", None)
    if suppression is None:
        return False
    try:
        from frontier.hud.bracket.system_view.key import (
            ResolvedCelestialKey, SystemViewAssemblyKey, SystemViewPublishedAssemblyKey, SystemViewStructureKey,
        )

        character_id, system_id, plotted, fallback = suppression
        session = source._session
        current_system = getattr(session, "solarsystemid2", None) or getattr(session, "solarsystemid", None)
        if source._system_id != system_id or session.charid != character_id:
            return False
        item_id = getattr(key, "item_id", None)
        if item_id in fallback:
            return False
        if isinstance(key, SystemViewAssemblyKey):
            return current_system == system_id
        if isinstance(key, (SystemViewPublishedAssemblyKey, SystemViewStructureKey)):
            return item_id in plotted
        if isinstance(key, ResolvedCelestialKey):
            from frontier.crdata.client.resolved_celestial import ResolvedSmartGate

            celestial = source.resolved_system_svc.get_resolved_celestial(system_id, item_id)
            return isinstance(celestial, ResolvedSmartGate) and (item_id in plotted or (
                current_system == system_id and celestial.owner_id == character_id
            ))
    except Exception:
        _solar_map_log.debug("Could not reconcile a native System View bracket", exc_info=True)
    return False


def _solar_install_native_filter(source_class):
    if hasattr(source_class, "_evejs_solar_native_keys"):
        return
    original_contains, original_iter = source_class.__contains__, source_class.__iter__

    def hidden(source, key):
        if _solar_native_hidden(source, key):
            source._evejs_solar_hidden_keys.add(key)
            return True
        return False

    @wraps(original_contains)
    def contains(self, key):
        return original_contains(self, key) and not hidden(self, key)

    @wraps(original_iter)
    def iterate(self):
        for key in original_iter(self):
            if not hidden(self, key):
                yield key

    source_class._evejs_solar_native_keys = original_iter
    source_class.__contains__, source_class.__iter__ = contains, iterate


def _solar_set_native_filter(source, suppression):
    if getattr(source, "_evejs_solar_suppression", None) == suppression:
        return
    # Keep native collections and their refresh methods intact, including scans.
    keys = set(source._evejs_solar_native_keys())
    previous = getattr(source, "_evejs_solar_hidden_keys", set())
    source._evejs_solar_suppression = suppression
    current = {key for key in keys if _solar_native_hidden(source, key)}
    source._evejs_solar_hidden_keys = current
    for callback, changed in ((source.on_removed, current - previous), (source.on_added, (previous - current) & keys)):
        for key in changed:
            try:
                callback(key)
            except Exception:
                _solar_map_log.debug("Could not refresh a native System View bracket", exc_info=True)


class _SolarSceneOverlay:
    def __init__(self, layer, view_state, show_route):
        self._layer = layer
        self._view_state = view_state
        self._show_route = show_route
        self._root = None
        self._scene = None
        self._markers = {}
        self._projectors = {}
        self._clusters = {}
        self._expanded = None
        self._repository = None
        self._camera_signal = None
        self._route_widgets = {}
        self._line_set = None
        self._paths = ()
        self._stock = None
        self._scope = None
        self._snapshot = None

    def render(self, scope, assets, links, fallback=()):
        if scope != self._scope:
            self.clear()
        self._scope = scope
        self._snapshot = (assets, links, fallback)
        self.sync()

    def sync(self):
        if self._scope is None or self._snapshot is None:
            return
        try:
            system_id = self._scope[2]
            controller = self._view_state._system_scene_controller
            if (not self._view_state.active or controller is None or controller._system_id != system_id
                    or controller._suspended or controller.trinity_scene is None):
                self._clear_visuals()
                return
            scale = controller.scale
            if not isfinite(scale) or scale <= 0:
                self._clear_visuals()
                return
            scene = controller.trinity_scene
            if scene is not self._scene:
                self._clear_visuals()
                self._scene = scene
                self._bind_camera(controller)
            assets, links, rejected = self._snapshot
            rows = {item_id: (position, row) for item_id, position, row in _solar_marker_rows(assets, system_id, scale)}
            self._update_markers(rows)
            self._refresh_clusters()
            positions = {item_id: position for item_id, (_, position, _) in self._markers.items()}
            self._update_paths(_solar_local_links(links, positions, system_id))
            fallback = set(rejected) | {item_id for item_id, row in assets.items() if row.get("position") is not None}
            self._replace_native_markers(system_id, positions, fallback.difference(positions))
            self._update_route_indicators(system_id, links)
        except Exception:
            _solar_map_log.debug("Could not update the System View scene overlay", exc_info=True)
            self._clear_visuals()

    def clear(self):
        self._scope = None
        self._snapshot = None
        self._clear_visuals()

    def _clear_visuals(self):
        self._restore_native_markers()
        self._remove_lines()
        signal, self._camera_signal = self._camera_signal, None
        if signal is not None:
            try:
                signal.disconnect(self._refresh_clusters)
            except Exception:
                _solar_map_log.debug("Could not unsubscribe the System View camera", exc_info=True)
        self._repository = None
        self._projectors.clear()
        self._clusters.clear()
        self._route_widgets.clear()
        self._expanded = None
        for item_id in tuple(self._markers):
            self._remove_marker(item_id)
        root, self._root = self._root, None
        self._scene = None
        if root is not None:
            self._close_widget(root)

    @staticmethod
    def _close_widget(widget):
        try:
            if not widget.destroyed:
                widget.Close()
        except Exception:
            _solar_map_log.debug("Could not close a System View scene marker", exc_info=True)

    def _remove_marker(self, item_id):
        self._projectors.pop(item_id, None)
        widget, _, _ = self._markers.pop(item_id)
        self._close_widget(widget)

    def _update_markers(self, rows):
        for item_id, (widget, position, row) in tuple(self._markers.items()):
            if rows.get(item_id) != (position, row) or widget.destroyed:
                self._remove_marker(item_id)
        if rows and (self._root is None or self._root.destroyed):
            from carbonui import Align, uiconst
            from carbonui.primitives.container import Container

            self._root = Container(parent=self._layer, name="assemblyMapProjectedMarkers",
                                   align=Align.TOALL, state=uiconst.UI_PICKCHILDREN)
        for item_id, (position, row) in rows.items():
            if item_id in self._markers:
                continue
            try:
                widget = self._create_marker(position, row)
                self._markers[item_id] = (widget, position, row)
            except Exception:
                _solar_map_log.debug("Could not project a System View assembly", exc_info=True)
        if rows and not self._markers:
            raise RuntimeError("Could not project any System View assemblies")

    def _create_marker(self, position, row):
        from carbonui import Align, uiconst
        from carbonui.primitives.bracket import Bracket
        from carbonui.primitives.sprite import Sprite
        from eve.client.script.ui.control.eveLabel import EveLabelSmall

        marker = Bracket(parent=self._root, width=20, height=20, state=uiconst.UI_DISABLED, dock=False)
        try:
            # The native System View projector tracks local metres multiplied
            # by the scene scale using the HUD's default bracket curve set.
            marker.projectBracket.trackPosition = position
            status, color = _SOLAR_STATUS[row["status"]]
            try:
                if row["status"] == "unknown":
                    EveLabelSmall(parent=marker, align=Align.CENTER, text="?", color=color)
                else:
                    Sprite(parent=marker, align=Align.CENTER, width=16, height=16, texturePath=_solar_icon(row), color=color)
            except Exception:
                EveLabelSmall(parent=marker, align=Align.CENTER, text="◆", color=color)
            title = _SolarMapPanel._name(row)
            EveLabelSmall(parent=marker, align=Align.CENTERLEFT, left=22,
                          text=escape(f"{title} · {status}", quote=False), color=color)
        except Exception:
            self._close_widget(marker)
            raise
        return marker

    def _bind_camera(self, controller):
        try:
            repository = self._view_state._bracket_state.get_system_view_projector_repository()
            signal = controller._camera.on_updated
            signal.connect(self._refresh_clusters)
            self._repository, self._camera_signal = repository, signal
        except Exception:
            _solar_map_log.debug("Could not initialize System View marker clustering", exc_info=True)

    def _refresh_clusters(self, *_unused):
        repository = self._repository
        if repository is None:
            return
        try:
            from frontier.hud.bracket.system_view.projector import SystemViewProjectedPosition

            viewport = repository.viewport
            positions = {}
            for item_id, (widget, _, row) in self._markers.items():
                widget.display = True
                try:
                    projector = self._projectors.get(item_id)
                    if projector is None:
                        position = row["position"]
                        projector = SystemViewProjectedPosition(
                            repository._curve_set, tuple(position[axis] for axis in ("x", "y", "z")),
                            repository.scale, viewport,
                        )
                        self._projectors[item_id] = projector
                    projector.viewport = viewport
                    screen = projector.screen_position
                    if projector.in_front and screen is not None and all(isfinite(value) for value in screen):
                        positions[item_id] = (screen[0] + viewport.left, screen[1] + viewport.top)
                except Exception:
                    _solar_map_log.debug("Could not cluster a System View marker", exc_info=True)
            groups = _solar_screen_groups(positions)
            for group in tuple(self._clusters):
                if group not in groups:
                    self._close_widget(self._clusters.pop(group))
            if self._expanded not in groups:
                self._expanded = None
            for group in groups:
                try:
                    widget = self._clusters.get(group)
                    if widget is None:
                        widget = self._create_cluster(group)
                        self._clusters[group] = widget
                    x, y = positions[group[0]]
                    widget.left, widget.top = round(x) - 14, round(y) - 14
                    widget.display = True
                    widget._evejs_members.display = self._expanded == group
                    for item_id in group:
                        self._markers[item_id][0].display = self._expanded == group
                except Exception:
                    _solar_map_log.debug("Could not display a System View marker cluster", exc_info=True)
        except Exception:
            _solar_map_log.debug("Could not update System View marker clusters", exc_info=True)

    def _create_cluster(self, group):
        from carbonui import Align, uiconst
        from carbonui.control.button import Button
        from carbonui.primitives.container import Container
        from carbonui.primitives.fill import Fill
        from eve.client.script.ui.control.eveLabel import EveLabelSmall

        root = Container(parent=self._root, align=Align.TOPLEFT, state=uiconst.UI_PICKCHILDREN,
                         width=28, height=28, idx=0)
        try:
            Button(parent=root, align=Align.TOALL, label=str(len(group)), hint="Show nearby assemblies",
                   func=self._toggle_cluster, args=(group,))
            members = Container(parent=root, align=Align.TOPLEFT, top=29, width=216,
                                height=19 * len(group), state=uiconst.UI_DISABLED)
            Fill(bgParent=members, color=(0.035, 0.045, 0.05, 0.92))
            for item_id in group:
                row = self._markers[item_id][2]
                title = _SolarMapPanel._name(row)
                status, color = _SOLAR_STATUS[row["status"]]
                EveLabelSmall(parent=members, align=Align.TOTOP, maxLines=1, height=19,
                              text=escape(f"{title} · {status}", quote=False), color=color)
            root._evejs_members = members
        except Exception:
            self._close_widget(root)
            raise
        return root

    def _toggle_cluster(self, group, *_unused):
        self._expanded = None if group == self._expanded else group
        self._refresh_clusters()

    def _update_route_indicators(self, system_id, links):
        if self._root is None:
            return
        routes = {
            route_id: row for route_id, row in links.items()
            if _solar_can_handoff(row) and system_id in (row["sourceSystemID"], row["destinationSystemID"])
        }
        for route_id, (row, widget) in tuple(self._route_widgets.items()):
            if routes.get(route_id) != row:
                self._route_widgets.pop(route_id)
                self._close_widget(widget)
        for index, (route_id, row) in enumerate(routes.items()):
            try:
                if route_id not in self._route_widgets:
                    from carbonui import Align
                    from carbonui.control.button import Button

                    remote_id = row["destinationSystemID"] if system_id == row["sourceSystemID"] else row["sourceSystemID"]
                    try:
                        remote_name = builtins.cfg.evelocations.Get(remote_id).name
                    except Exception:
                        remote_name = f"System {remote_id}"
                    kind, arrow = _SOLAR_LINKS[row["kind"]]
                    widget = Button(parent=self._root, align=Align.TOPRIGHT, left=16, fixedwidth=188,
                                    label=escape(f"{kind} {arrow} {remote_name}", quote=False),
                                    hint="Show route on Galaxy Map", func=self._show_route, args=(self._scope[-1], row))
                    self._route_widgets[route_id] = (row, widget)
                self._route_widgets[route_id][1].top = 100 + index * 24
            except Exception:
                _solar_map_log.debug("Could not display a System View route indicator", exc_info=True)

    def _remove_lines(self):
        lines, self._line_set = self._line_set, None
        self._paths = ()
        if lines is not None:
            try:
                self._scene.objects.fremove(lines)
            except Exception:
                try:
                    lines.display = False
                except Exception:
                    _solar_map_log.debug("Could not remove System View assembly lines", exc_info=True)

    def _update_paths(self, paths):
        if self._paths == paths:
            return
        self._remove_lines()
        if not paths:
            return
        try:
            import trinity

            lines = trinity.Load("res:/dx9/model/ui/lineSetTransparent.red")
            lines.name = "Assembly map connections"
            lines.additive = True
            lines.display = True
            lines.scaling = (1.0, 1.0, 1.0)
            lines.pickEffect = None
            for start, end, active, historical, direction in paths:
                try:
                    self._add_path(lines, start, end, active, historical, direction)
                except Exception:
                    _solar_map_log.debug("Could not draw a System View assembly connection", exc_info=True)
            lines.SubmitChanges()
            self._scene.objects.append(lines)
            self._line_set, self._paths = lines, paths
        except Exception:
            _solar_map_log.debug("Could not create the System View assembly line set", exc_info=True)

    @staticmethod
    def _add_path(lines, start, end, active, historical, direction):
        delta = tuple(b - a for a, b in zip(start, end))
        if active:
            color = (0.40, 0.85, 0.72, 0.85)
            lines.AddStraightLine(start, color, end, color, 2.0)
        else:
            color = (0.67, 0.69, 0.72, 0.55)
            for index in range(12):
                first = index / 12
                last = (index + (0.27 if historical else 0.6)) / 12
                source = tuple(a + first * d for a, d in zip(start, delta))
                destination = tuple(a + last * d for a, d in zip(start, delta))
                lines.AddStraightLine(source, color, destination, color, 1.5)
        if direction:
            _SolarSceneOverlay._add_arrow(lines, start, delta, color)
        if direction == 2:
            _SolarSceneOverlay._add_arrow(lines, end, tuple(-part for part in delta), color)

    @staticmethod
    def _add_arrow(lines, start, delta, color):
        length = hypot(*delta)
        perpendicular = (-delta[2], 0, delta[0]) if hypot(delta[0], delta[2]) else (delta[1], 0, 0)
        width = hypot(*perpendicular)
        if not length or not width:
            return
        size = min(length * 0.07, 0.1)
        tip = tuple(a + 0.74 * d for a, d in zip(start, delta))
        for sign in (-1, 1):
            wing = tuple(t - size * d / length + sign * 0.55 * size * p / width
                         for t, d, p in zip(tip, delta, perpendicular))
            lines.AddStraightLine(wing, color, tip, color, 1.5)

    def _replace_native_markers(self, system_id, plotted, fallback):
        try:
            source = self._view_state._bracket_state._system_view_bracket_source
            if source is None or not source.active or source._system_id != system_id:
                self._restore_native_markers()
                return
            if source is not self._stock:
                self._restore_native_markers()
                _solar_install_native_filter(type(source))
                self._stock = source
            _solar_set_native_filter(source, (
                self._scope[1], system_id, frozenset(map(int, plotted)), frozenset(map(int, fallback)),
            ))
        except Exception:
            _solar_map_log.debug("Could not reconcile native System View assembly brackets", exc_info=True)
            self._restore_native_markers()

    def _restore_native_markers(self):
        source, self._stock = self._stock, None
        if source is not None:
            try:
                _solar_set_native_filter(source, None)
            except Exception:
                _solar_map_log.debug("Could not restore native System View assembly brackets", exc_info=True)


class _SolarMapPanel:
    def __init__(self, layer, select, refresh, show_route, set_share, toggle):
        from carbonui import Align, uiconst
        from carbonui.control.button import Button
        from carbonui.control.combo import Combo
        from carbonui.control.scrollContainer import ScrollContainer
        from carbonui.primitives.container import Container
        from carbonui.primitives.fill import Fill
        from eve.client.script.ui.control.eveLabel import EveLabelMedium

        self._label = EveLabelMedium
        self._button = Button
        self._show_route = show_route
        self._set_share = set_share
        self._align = Align
        self._container = Container
        self.root = Container(parent=layer, name="assemblyMapChannels", align=Align.CENTERLEFT,
                              pos=(16, 0, 328, 320), padding=8, state=uiconst.UI_PICKCHILDREN)
        try:
            Fill(bgParent=self.root, color=(0.035, 0.045, 0.05, 0.86))
            header = Container(parent=self.root, align=Align.TOTOP, height=30)
            self._toggle = Button(parent=header, align=Align.CENTERLEFT, label="Assembly channels",
                                  hint="Toggle the assembly overlay", func=toggle)
            Button(parent=header, align=Align.CENTERRIGHT, label="Refresh", func=refresh)
            choices = Container(parent=self.root, align=Align.TOTOP, height=32)
            self._choice = Combo(parent=choices, align=Align.CENTERLEFT, width=196,
                                 options=[(text, channel) for channel, text in _SOLAR_CHANNELS.items()],
                                 select="ownedActive", callback=lambda _control, _label, channel: select(channel))
            self._body = ScrollContainer(parent=self.root, align=Align.TOALL, showUnderlay=False)
        except Exception:
            self.close()
            raise

    def close(self):
        if not self.root.destroyed:
            self.root.Close()

    def _line(self, text, **attributes):
        self._label(parent=self._body, align=self._align.TOTOP, padBottom=3,
                    text=escape(text, quote=False), **attributes)

    def render(self, channel, message, assets, links):
        if channel in _SOLAR_CHANNELS and self._choice.GetValue() != channel:
            self._choice.SelectItemByValue(channel, triggerCallback=False)
        self._body.Flush()
        if message:
            self._line(message)
            return
        counts = Counter((row["category"], row["status"]) for row in assets.values()
                         if row.get("context") is not True)
        for category, label in _SOLAR_CATEGORIES.items():
            status_counts = [f"{counts[category, status]} {status_label}"
                             for status, (status_label, _) in _SOLAR_STATUS.items()
                             if counts[category, status]]
            count = sum(counts[category, status] for status in _SOLAR_STATUS)
            self._line(" · ".join([f"{label} ({count})", *status_counts]))
        if not assets and not links:
            self._line("No discoveries" if channel == "discoveries" else "No assets in this channel")
        for row in assets.values():
            try:
                self._asset(row)
            except Exception:
                _solar_map_log.debug("Could not display a System View assembly", exc_info=True)
        if links:
            self._line("Connections")
        for row in links.values():
            try:
                kind, arrow = _SOLAR_LINKS[row["kind"]]
                source = self._endpoint(row.get("sourceItemID"), row.get("sourceSystemID"), assets)
                destination_id = row.get("destinationSystemID")
                if type(destination_id) is int and destination_id > 0:
                    destination = self._endpoint(row.get("destinationItemID"), destination_id, assets)
                    endpoints = f"{source} {arrow} {destination}"
                else:
                    endpoints = f"{source} · Destination unknown"
                status = _SOLAR_LINK_STATUS[row["status"]]
                details = _solar_observation_label(row)
                self._line(" · ".join(part for part in (kind, endpoints, status, details) if part))
                if _solar_can_handoff(row):
                    self._button(parent=self._body, align=self._align.TOTOP, padBottom=5,
                                 label="Show route on Galaxy Map", func=self._show_route, args=(channel, row))
            except Exception:
                _solar_map_log.debug("Could not display a System View connection", exc_info=True)

    @staticmethod
    def _name(row):
        name = row.get("name")
        if isinstance(name, str) and name.strip():
            return name
        return "Network Node" if row["category"] == "node" else "Smart Assembly"

    def _endpoint(self, item_id, system_id, assets):
        if _solar_asset_id(item_id) and item_id in assets:
            return self._name(assets[item_id])
        if type(system_id) is not int or system_id <= 0:
            return "Destination unknown"
        try:
            return builtins.cfg.evelocations.Get(system_id).name
        except Exception:
            return f"System {system_id}"

    def _asset(self, row):
        status, color = _SOLAR_STATUS[row["status"]]
        text = f"{self._name(row)} · {status}"
        if row.get("context") is True:
            text += " · Linked asset"
        if row.get("lastAnchored") is True:
            text += " · Last anchored position"
        if type(row.get("activeLaneCount")) is int and row["activeLaneCount"] > 0:
            text += f" · {row['activeLaneCount']} executing"
        observation = _solar_observation_label(row)
        entry = self._container(parent=self._body, align=self._align.TOTOP, height=22)
        self._label(parent=entry, align=self._align.CENTERLEFT, left=23, maxLines=1,
                    text=escape(text, quote=False), hint=escape(text, quote=False), color=color)
        try:
            from carbonui.primitives.sprite import Sprite

            if row["status"] == "unknown":
                self._label(parent=entry, align=self._align.CENTERLEFT, text="?", color=color)
            else:
                Sprite(parent=entry, align=self._align.CENTERLEFT, width=16, height=16,
                       texturePath=_solar_icon(row), color=color)
        except Exception:
            _solar_map_log.debug("Could not load a System View assembly icon", exc_info=True)
        if observation:
            owner_category = {"player": "Player", "npc": "NPC"}.get(row.get("ownerCategory"))
            self._line(f"{owner_category} · {observation}" if owner_category else observation)
        if type(row.get("tribeShared")) is bool:
            self._button(parent=self._body, align=self._align.TOTOP, padBottom=5,
                         label="Stop sharing" if row["tribeShared"] else "Share with tribe",
                         func=self._set_share, args=(row,))


class _SolarMapChannel:
    def __init__(self, view_state, manager, current_session, selections, start_tasklet, sleep):
        self._view_state = view_state
        self._manager = manager
        self._current_session = current_session
        self._selections = selections
        self._start_tasklet = start_tasklet
        self._sleep = sleep
        self._signals = []
        self._registered = []
        self._pending_shares = set()
        self._closed = False
        self._hidden = False
        self._enabled = True
        self._scene_paused = False
        self._generation = 0
        self._busy = False
        self._next_refresh = monotonic()
        self._scope = None
        self._last_render = None
        self._scene_overlay = None
        self.panel = None

    def open(self, layer, system_changed):
        self.panel = _SolarMapPanel(layer, self.select, self.refresh, self.show_route, self.set_share, self.toggle)
        self._scene_overlay = _SolarSceneOverlay(layer, self._view_state, self.show_route)
        for signal in (self._view_state.on_active_changed, system_changed):
            try:
                signal.connect(self.sync_scope)
                self._signals.append(signal)
            except Exception:
                _solar_map_log.debug("Could not subscribe to System View changes", exc_info=True)
        for event in ("OnSessionChanged", "OnAssemblyMapTribeChanged", "OnCorporationMemberChanged"):
            try:
                self._manager.RegisterForNotifyEvent(self, event)
                self._registered.append(event)
            except Exception:
                _solar_map_log.debug("Could not subscribe to System View session changes", exc_info=True)
        self.sync_scope()
        try:
            self._start_tasklet(self._watch)
        except Exception:
            _solar_map_log.debug("Could not schedule System View channel refreshes", exc_info=True)

    def close(self):
        self._closed = True
        self._generation += 1
        if self._scene_overlay is not None:
            self._scene_overlay.clear()
        for signal in self._signals:
            try:
                signal.disconnect(self.sync_scope)
            except Exception:
                _solar_map_log.debug("Could not unsubscribe from System View changes", exc_info=True)
        for event in self._registered:
            try:
                self._manager.UnregisterForNotifyEvent(self, event)
            except Exception:
                _solar_map_log.debug("Could not unsubscribe from System View session changes", exc_info=True)
        if self.panel is not None:
            self.panel.close()

    def set_hidden(self, hidden):
        self._hidden = hidden
        self.panel.root.display = not hidden
        self.sync_scope()

    def OnSessionChanged(self, _remote, _session, changes):
        if any(key in changes for key in ("charid", "userid", "solarsystemid", "solarsystemid2")):
            self.refresh()
        elif "corpid" in changes:
            self.OnAssemblyMapTribeChanged()

    def OnAssemblyMapTribeChanged(self):
        if self._current_scope() is not None:
            self.refresh()

    def OnCorporationMemberChanged(self, corporation_id, _character_id, _changes):
        if corporation_id == getattr(self._current_session(), "corpid", None):
            self.OnAssemblyMapTribeChanged()

    def _current_scope(self):
        if self._closed or self._hidden or not self._enabled or self._scene_paused or not self._view_state.active:
            return None
        scene = getattr(self._view_state, "_system_scene_controller", None)
        if scene is not None:
            scene._evejs_solar_map_channel = weakref.ref(self)
            if scene._suspended:
                return None
        session = self._current_session()
        character_id = getattr(session, "charid", None)
        system_id = self._view_state.system_id
        if not character_id or not system_id:
            return None
        account = getattr(session, "userid", None), character_id
        return (*account, system_id, self._selections.get(account, "ownedActive"))

    def _available_in_view(self, scope):
        if scope[-1] not in _SOLAR_PERSONAL_CHANNELS:
            return True
        session = self._current_session()
        current_system = getattr(session, "solarsystemid2", None) or getattr(session, "solarsystemid", None)
        return current_system == scope[2]

    def pause_scene(self):
        self._scene_paused = True
        self.sync_scope()

    def resume_scene(self):
        self._scene_paused = False
        self.sync_scope()
        if self._scene_overlay is not None:
            self._scene_overlay.sync()

    def toggle(self, *_unused):
        self._enabled = not self._enabled
        self.refresh()

    def sync_scope(self, *_unused):
        scope = self._current_scope()
        if scope != self._scope:
            self._scope = scope
            self.refresh()

    def select(self, channel, *_unused):
        scope = self._current_scope()
        if scope is not None and channel in _SOLAR_CHANNELS:
            self._selections[scope[:2]] = channel
            self.sync_scope()

    def show_route(self, channel, row, *_unused):
        scope = self._current_scope()
        galaxy_channel = _SOLAR_GALAXY_CHANNEL.get(channel)
        if (scope is None or scope != self._scope or channel != scope[-1] or galaxy_channel is None
                or not self._available_in_view(scope)
                or not _solar_can_handoff(row) or self._last_render is None
                or self._last_render[3].get(row["id"]) != row):
            return
        try:
            from eve.client.script.ui.shared.mapView.mapViewPanel import MapViewPanel

            # Follow the System View's own transition. Its initial map focus uses
            # the viewed system. The Galaxy overlay verifies both route endpoints.
            self._view_state._open_universe_map()
            session = self._current_session()
            if (getattr(session, "userid", None), getattr(session, "charid", None)) != scope[:2]:
                return
            panel = MapViewPanel.GetIfOpen()
            if panel.IsMinimized():
                panel.Maximize()
            overlay = panel.mapView._evejs_galaxy_channel
            if overlay.focus_route(galaxy_channel, row["id"], row["kind"],
                                   row["sourceSystemID"], row["destinationSystemID"], scope[:2]):
                return
        except Exception:
            _solar_map_log.debug("Could not open the assembly route in the Galaxy Map", exc_info=True)
        try:
            from eve.client.script.ui.control.message import ShowQuickMessage
            ShowQuickMessage("Assembly route unavailable")
        except Exception:
            _solar_map_log.debug("Could not show the assembly route status", exc_info=True)

    def set_share(self, row, *_unused):
        scope = self._current_scope()
        item_id = row.get("itemID")
        if (scope is None or scope != self._scope or scope[-1] not in _SOLAR_PERSONAL_CHANNELS
                or not self._available_in_view(scope)
                or not _solar_asset_id(item_id) or type(row.get("tribeShared")) is not bool
                or self._last_render is None or self._last_render[2].get(item_id) != row):
            return
        key = (scope[1], item_id)
        if key in self._pending_shares:
            return
        self._pending_shares.add(key)
        try:
            self._start_tasklet(self._save_share, scope, key, not row["tribeShared"])
        except Exception:
            self._pending_shares.discard(key)
            self._share_failed()

    def _save_share(self, scope, key, shared):
        try:
            if scope != self._current_scope() or not self._available_in_view(scope):
                return
            result = self._manager.RemoteSvc("map").SetAssemblyMapTribeShare(key[1], shared)
            if scope == self._current_scope() and self._available_in_view(scope):
                if isinstance(result, dict) and result.get("success") is True:
                    self.refresh()
                else:
                    self._share_failed()
        except Exception:
            _solar_map_log.debug("Could not change tribe map sharing", exc_info=True)
            if scope == self._current_scope():
                self._share_failed()
        finally:
            self._pending_shares.discard(key)

    @staticmethod
    def _share_failed():
        try:
            from eve.client.script.ui.control.message import ShowQuickMessage
            ShowQuickMessage("Could not update tribe map sharing")
        except Exception:
            _solar_map_log.debug("Could not show the map sharing status", exc_info=True)

    def refresh(self, *_unused, background=False):
        scope = self._current_scope()
        if background and self._busy and scope == self._scope:
            return
        self._scope = scope
        self._generation += 1
        self._busy = False
        self._next_refresh = monotonic() + _SOLAR_REFRESH_SECONDS
        if scope is None:
            self._render(None, "Assembly overlay off" if not self._enabled else "System View channel is unavailable")
            return
        if not self._available_in_view(scope):
            self._render(scope[-1], "Personal channels are available in your current system")
            return
        self._busy = True
        if not background:
            self._render(scope[-1], "Loading assemblies…")
        try:
            self._start_tasklet(self._load, self._generation, scope)
        except Exception:
            self._busy = False
            self._render(scope[-1], "System View channel is unavailable")
            _solar_map_log.debug("Could not start the System View channel query", exc_info=True)

    def _watch(self):
        while not self._closed:
            self._sleep(max(0.2, min(1.0, self._next_refresh - monotonic())))
            if self._closed:
                return
            scope = self._current_scope()
            if scope != self._scope:
                self.sync_scope()
            elif scope is not None and not self._busy and monotonic() >= self._next_refresh:
                self.refresh(background=True)

    def _load(self, generation, scope):
        def is_current():
            return generation == self._generation and scope == self._current_scope() and self._available_in_view(scope)

        if not is_current():
            return
        _, _, system_id, channel = scope
        try:
            remote = self._manager.RemoteSvc("map")
            result = _solar_channel_pages(
                lambda key, target, cursor: remote.GetAssemblyMapChannel("system", key, target, cursor),
                is_current, channel, system_id, scope[1],
            )
        except Exception:
            result = None
            _solar_map_log.debug("Could not query the System View channel", exc_info=True)
        if is_current():
            self._busy = False
            if result is None:
                message = "Tribe assets are unavailable" if channel.startswith("tribe") else "System View channel is unavailable"
                self._render(channel, message)
            else:
                assets, links, fallback, refresh_seconds = result
                self._next_refresh = monotonic() + refresh_seconds
                self._render(channel, "", assets, links, fallback=fallback)

    def _render(self, channel, message, assets=None, links=None, *, fallback=()):
        result = (channel, message, assets or {}, links or {})
        if self._closed:
            return
        if self._scene_overlay is not None:
            if message or self._scope is None:
                self._scene_overlay.clear()
            else:
                self._scene_overlay.render(self._scope, result[2], result[3], fallback)
        if self.panel is None or self.panel.root.destroyed or result == self._last_render:
            return
        self._last_render = None
        try:
            self.panel.render(*result)
        except Exception:
            _solar_map_log.debug("Could not refresh the System View panel", exc_info=True)
            if self._scene_overlay is not None:
                self._scene_overlay.clear()
        else:
            self._last_render = result


def _solar_wrap_lifecycle(owner_type, name, before=None, after=None, *, scene=False):
    original = getattr(owner_type, name, None)
    if original is None or getattr(original, "_evejs_solar_lifecycle", False):
        return

    def optional(instance, hook):
        if hook is None:
            return
        try:
            reference = getattr(instance, "_evejs_solar_map_channel", None)
            overlay = reference() if isinstance(reference, weakref.ReferenceType) else None
            if overlay is not None and (not scene or overlay._view_state._system_scene_controller is instance):
                getattr(overlay, hook)()
        except Exception:
            _solar_map_log.debug("Could not update the optional System View lifecycle", exc_info=True)

    @wraps(original)
    def wrapped(self, *args, **kwargs):
        optional(self, before)
        result = original(self, *args, **kwargs)
        optional(self, after)
        return result

    wrapped._evejs_solar_lifecycle = True
    setattr(owner_type, name, wrapped)


def _solar_install_runtime_hooks(view_state):
    from frontier.hud.system_view.scene_new.system_scene_controller import SystemSceneController

    for name, before, after in (
        ("_activate_system_scene", None, "resume_scene"),
        ("_rebuild_system_scene_controller", "pause_scene", "resume_scene"),
        ("handle_hide_view", "pause_scene", None),
    ):
        _solar_wrap_lifecycle(type(view_state), name, before, after)
    for name, before, after in (
        ("_load_system", "pause_scene", "resume_scene"),
        ("cleanup_renderers", "pause_scene", None),
        ("initialize_renderers", None, "resume_scene"),
        ("suspend", "pause_scene", None),
        ("resume", None, "resume_scene"),
        ("deactivate", "pause_scene", None),
    ):
        _solar_wrap_lifecycle(SystemSceneController, name, before, after, scene=True)


def _evejs_install_solar_system_map_channels(namespace):
    layer = namespace.get("SystemViewLayer")
    if layer is None or getattr(layer, "_evejs_solar_map_channels_installed", False):
        return
    selections = {}
    original_open = layer.OnOpenView
    original_close = layer.OnCloseView
    original_display = layer._set_hide_ui_display
    original_transition_complete = getattr(layer, "notify_transition_complete", None)

    @wraps(original_open)
    def open_view(self, *args, **kwargs):
        result = original_open(self, *args, **kwargs)
        if getattr(self, "_evejs_solar_map_channel", None) is not None:
            return result
        overlay = None
        try:
            from frontier.hud.service import FrontierHudService
            from frontier.hud.system_view.signals import on_system_id_changed
            import uthread2

            manager = namespace.get("sm") or builtins.sm
            view_state = FrontierHudService.instance().get_system_view_state()
            overlay = _SolarMapChannel(view_state, manager,
                                       lambda: namespace.get("session") or getattr(builtins, "session", None),
                                       selections, uthread2.start_tasklet, uthread2.sleep)
            try:
                view_state._evejs_solar_map_channel = weakref.ref(overlay)
                _solar_install_runtime_hooks(view_state)
            except Exception:
                _solar_map_log.debug("Could not install optional System View scene hooks", exc_info=True)
            overlay.open(self, on_system_id_changed)
            self._evejs_solar_map_channel = overlay
        except Exception:
            _solar_map_log.debug("Could not open the System View channel panel", exc_info=True)
            if overlay is not None:
                close_overlay(overlay)
        return result

    def close_overlay(overlay):
        try:
            overlay.close()
        except Exception:
            _solar_map_log.debug("Could not close the System View channel panel", exc_info=True)

    @wraps(original_close)
    def close_view(self, *args, **kwargs):
        overlay = getattr(self, "_evejs_solar_map_channel", None)
        if overlay is not None:
            self._evejs_solar_map_channel = None
            close_overlay(overlay)
        return original_close(self, *args, **kwargs)

    @wraps(original_display)
    def set_display(self, display):
        result = original_display(self, display)
        overlay = getattr(self, "_evejs_solar_map_channel", None)
        if overlay is not None:
            try:
                overlay.set_hidden(not display)
            except Exception:
                _solar_map_log.debug("Could not change System View channel visibility", exc_info=True)
        return result

    if original_transition_complete is not None:
        @wraps(original_transition_complete)
        def notify_transition_complete(self, *args, **kwargs):
            result = original_transition_complete(self, *args, **kwargs)
            overlay = getattr(self, "_evejs_solar_map_channel", None)
            if overlay is not None and overlay._scene_overlay is not None:
                try:
                    if overlay._current_scope() == overlay._scope:
                        overlay._scene_overlay.sync()
                    else:
                        overlay.sync_scope()
                except Exception:
                    _solar_map_log.debug("Could not sync the System View scene overlay", exc_info=True)
            return result

        layer.notify_transition_complete = notify_transition_complete

    layer.OnOpenView = open_view
    layer.OnCloseView = close_view
    layer._set_hide_ui_display = set_display
    layer._evejs_solar_map_channels_installed = True
