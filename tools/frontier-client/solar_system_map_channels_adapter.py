"""Show Smart Assembly channels in the native System View."""

import builtins
from collections import Counter
from datetime import datetime, timezone
from functools import wraps
from html import escape
import logging
from math import isfinite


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
    "gate": ("Smart Gate", "↔"),
    "catapult": ("Catapult", "→"),
}
_SOLAR_LINK_STATUS = {"active": "Active", "inactive": "Unavailable", "unknown": "Status unknown"}
_SOLAR_REFRESH_SECONDS = 15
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


def _solar_can_handoff(row):
    source, destination = row.get("sourceSystemID"), row.get("destinationSystemID")
    return (row.get("kind") in ("gate", "catapult") and bool(row.get("id"))
            and type(source) is int and source > 0
            and type(destination) is int and destination > 0 and source != destination)


def _solar_channel_pages(read_page, is_current, channel, system_id):
    assets, links, cursors = {}, {}, set()
    cursor = None
    while is_current():
        page = read_page(channel, system_id, cursor)
        if not is_current():
            return None
        if not isinstance(page, dict) or any(not isinstance(page.get(key), (list, tuple))
                                             for key in ("assets", "links")):
            raise ValueError("System View channel is unavailable")
        for row in page["assets"]:
            if (isinstance(row, dict) and _solar_asset_id(row.get("itemID"))
                    and row.get("systemID") == system_id
                    and _solar_row_key(row, "category", _SOLAR_CATEGORIES)
                    and _solar_row_key(row, "status", _SOLAR_STATUS)):
                previous = assets.get(row["itemID"])
                if previous is None or previous.get("context") is True:
                    assets[row["itemID"]] = row
        for row in page["links"]:
            if (isinstance(row, dict) and isinstance(row.get("id"), str)
                    and _solar_row_key(row, "kind", _SOLAR_LINKS)
                    and _solar_row_key(row, "status", _SOLAR_LINK_STATUS)
                    and system_id in (row.get("sourceSystemID"), row.get("destinationSystemID"))):
                links[row["id"]] = row
        cursor = page.get("nextCursor")
        if cursor is None:
            return assets, links
        if not isinstance(cursor, str) or not cursor or cursor in cursors:
            raise ValueError("Invalid System View channel cursor")
        cursors.add(cursor)
    return None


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
        path = tuple(sorted((source, destination)))
        historical = row.get("lastObservedAtMs") is not None
        active = row["status"] == "active" and not historical
        previous = paths.get(path)
        if previous is None or (active and not previous[2]):
            paths[path] = (markers[source], markers[destination], active, historical)
    return tuple(paths.values())


class _SolarSceneOverlay:
    def __init__(self, layer, view_state, start_tasklet):
        self._layer = layer
        self._view_state = view_state
        self._start_tasklet = start_tasklet
        self._root = None
        self._scene = None
        self._markers = {}
        self._line_set = None
        self._paths = ()
        self._stock = None
        self._scope = None
        self._snapshot = None

    def render(self, scope, assets, links):
        if scope != self._scope:
            self.clear()
        self._scope = scope
        self._snapshot = (assets, links)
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
            assets, links = self._snapshot
            rows = {item_id: (position, row) for item_id, position, row in _solar_marker_rows(assets, system_id, scale)}
            self._update_markers(rows)
            positions = {item_id: position for item_id, (_, position, _) in self._markers.items()}
            self._update_paths(_solar_local_links(links, positions, system_id))
            self._replace_native_markers(system_id, positions.keys(), rows.keys() - positions.keys())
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
                                   align=Align.TOALL, state=uiconst.UI_DISABLED)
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
                from brackets.client import get_icon_texture

                texture = get_icon_texture(row.get("typeID"))
                if texture:
                    Sprite(parent=marker, align=Align.CENTER, width=16, height=16, texturePath=texture, color=color)
                else:
                    EveLabelSmall(parent=marker, align=Align.CENTER, text="◆", color=color)
            except Exception:
                EveLabelSmall(parent=marker, align=Align.CENTER, text="◆", color=color)
            title = _SolarMapPanel._name(row)
            EveLabelSmall(parent=marker, align=Align.CENTERLEFT, left=22,
                          text=escape(f"{title} · {status}", quote=False), color=color)
        except Exception:
            self._close_widget(marker)
            raise
        return marker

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
            for start, end, active, historical in paths:
                try:
                    self._add_path(lines, start, end, active, historical)
                except Exception:
                    _solar_map_log.debug("Could not draw a System View assembly connection", exc_info=True)
            lines.SubmitChanges()
            self._scene.objects.append(lines)
            self._line_set, self._paths = lines, paths
        except Exception:
            _solar_map_log.debug("Could not create the System View assembly line set", exc_info=True)

    @staticmethod
    def _add_path(lines, start, end, active, historical):
        if active:
            color = (0.40, 0.85, 0.72, 0.85)
            lines.AddStraightLine(start, color, end, color, 2.0)
            return
        color = (0.67, 0.69, 0.72, 0.55)
        delta = tuple(b - a for a, b in zip(start, end))
        for index in range(12):
            first = index / 12
            last = (index + (0.27 if historical else 0.6)) / 12
            source = tuple(a + first * d for a, d in zip(start, delta))
            destination = tuple(a + last * d for a, d in zip(start, delta))
            lines.AddStraightLine(source, color, destination, color, 1.5)

    def _replace_native_markers(self, system_id, plotted, unrendered):
        try:
            source = self._view_state._bracket_state._system_view_bracket_source
            if source is None or not source.active or source._system_id != system_id:
                self._restore_native_markers()
                return
            plotted_ids = {int(item_id) for item_id in plotted}
            unrendered_ids = {int(item_id) for item_id in unrendered}
            if self._stock is None or self._stock[:3] != (source, plotted_ids, unrendered_ids):
                self._restore_native_markers(refresh=self._stock is not None and self._stock[0] is not source)
                load_owned = source._load_assemblies
                fetch_published = source._fetch_published_assembly_ids
                fetch_structures = source._fetch_structure_ids

                def load_unrendered_owned():
                    if unrendered_ids:
                        load_owned()
                        if self._stock is not None and self._stock[0] is source:
                            self._clear_native_duplicates(*self._stock[:3])

                overrides = {"_load_assemblies": load_unrendered_owned,
                             "_fetch_published_assembly_ids": lambda: fetch_published() - plotted_ids,
                             "_fetch_structure_ids": lambda: fetch_structures() - plotted_ids}
                originals = {name: source.__dict__.get(name) for name in overrides}
                self._stock = (source, plotted_ids, unrendered_ids, originals, overrides)
                for name, override in overrides.items():
                    setattr(source, name, override)
                if unrendered_ids - source._assembly_ids:
                    self._start_tasklet(self._reload_native_markers, source, system_id, self._stock)
            self._clear_native_duplicates(source, plotted_ids, unrendered_ids)
        except Exception:
            _solar_map_log.debug("Could not reconcile native System View assembly brackets", exc_info=True)
            self._restore_native_markers()

    @staticmethod
    def _clear_native_duplicates(source, plotted_ids, unrendered_ids):
        if source._assembly_ids and not unrendered_ids:
            source._clear_assemblies()
        elif source._assembly_ids - unrendered_ids:
            from frontier.hud.bracket.system_view.key import SystemViewAssemblyKey

            for item_id in tuple(source._assembly_ids - unrendered_ids):
                source._on_removed(SystemViewAssemblyKey(item_id=item_id))
                source._assembly_ids.discard(item_id)
        for item_id in tuple(source._published_assembly_ids & plotted_ids):
            source._remove_published_assembly(item_id)
        for item_id in tuple(source._structure_ids & plotted_ids):
            source._remove_structure(item_id)

    def _restore_native_markers(self, refresh=True):
        stock, self._stock = self._stock, None
        if stock is None:
            return
        source, _, _, originals, overrides = stock
        try:
            for name, original in originals.items():
                if source.__dict__.get(name) is overrides[name]:
                    if original is None:
                        delattr(source, name)
                    else:
                        setattr(source, name, original)
            if refresh and source.active:
                # Native on-demand reads can yield. Keep overlay teardown
                # synchronous so a late restore cannot clear the next scope.
                self._start_tasklet(self._reload_native_markers, source, source._system_id)
        except Exception:
            _solar_map_log.debug("Could not restore native System View assembly brackets", exc_info=True)

    def _reload_native_markers(self, source, system_id, expected_stock=None):
        try:
            current_stock = self._stock if self._stock is not None and self._stock[0] is source else None
            if not source.active or source._system_id != system_id or current_stock is not expected_stock:
                return
            source._reload_assemblies()
            if source.active and source._system_id == system_id:
                source._reload_published_assemblies()
            if source.active and source._system_id == system_id:
                source._reload_structures()
            if self._stock is not None and self._stock[0] is source:
                self._clear_native_duplicates(*self._stock[:3])
        except Exception:
            _solar_map_log.debug("Could not reload native System View assembly brackets", exc_info=True)


class _SolarMapPanel:
    def __init__(self, layer, select, refresh, show_route, set_share):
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
            self._label(parent=header, align=Align.CENTERLEFT, text="Assembly channels")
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
        observation = _solar_observation_label(row)
        entry = self._container(parent=self._body, align=self._align.TOTOP, height=22)
        self._label(parent=entry, align=self._align.CENTERLEFT, left=23, maxLines=1,
                    text=escape(text, quote=False), hint=escape(text, quote=False), color=color)
        try:
            from brackets.client import get_icon_texture
            from carbonui.primitives.sprite import Sprite

            texture = get_icon_texture(row.get("typeID"))
            if texture:
                Sprite(parent=entry, align=self._align.CENTERLEFT, width=16, height=16,
                       texturePath=texture, color=color)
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
        self._generation = 0
        self._busy = False
        self._scope = None
        self._last_render = None
        self._scene_overlay = None
        self.panel = None

    def open(self, layer, system_changed):
        self.panel = _SolarMapPanel(layer, self.select, self.refresh, self.show_route, self.set_share)
        self._scene_overlay = _SolarSceneOverlay(layer, self._view_state, self._start_tasklet)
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
        if any(key in changes for key in ("charid", "userid", "solarsystemid2")):
            self.sync_scope()
        elif "corpid" in changes:
            self.OnAssemblyMapTribeChanged()

    def OnAssemblyMapTribeChanged(self):
        if self._current_scope() is not None:
            self.refresh()

    def OnCorporationMemberChanged(self, corporation_id, _character_id, _changes):
        if corporation_id == getattr(self._current_session(), "corpid", None):
            self.OnAssemblyMapTribeChanged()

    def _current_scope(self):
        if self._closed or self._hidden or not self._view_state.active:
            return None
        session = self._current_session()
        character_id = getattr(session, "charid", None)
        system_id = self._view_state.system_id
        if not character_id or not system_id:
            return None
        return (getattr(session, "userid", None), character_id, system_id,
                self._selections.get(character_id, "ownedActive"))

    def sync_scope(self, *_unused):
        scope = self._current_scope()
        if scope != self._scope:
            self._scope = scope
            self.refresh()

    def select(self, channel, *_unused):
        scope = self._current_scope()
        if scope is not None and channel in _SOLAR_CHANNELS:
            self._selections[scope[1]] = channel
            self.sync_scope()

    def show_route(self, channel, row, *_unused):
        scope = self._current_scope()
        galaxy_channel = _SOLAR_GALAXY_CHANNEL.get(channel)
        if (scope is None or scope != self._scope or channel != scope[-1] or galaxy_channel is None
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
        if (scope is None or scope != self._scope or scope[-1] not in ("ownedActive", "ownedInactive")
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
            if scope != self._current_scope():
                return
            result = self._manager.RemoteSvc("map").SetAssemblyMapTribeShare(key[1], shared)
            if scope == self._current_scope():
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
        self._busy = scope is not None
        if scope is None:
            self._render(None, "System View channel is unavailable")
            return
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
            self._sleep(_SOLAR_REFRESH_SECONDS)
            if self._closed:
                return
            scope = self._current_scope()
            if scope != self._scope:
                self.sync_scope()
            elif scope is not None:
                self.refresh(background=True)

    def _load(self, generation, scope):
        def is_current():
            return generation == self._generation and scope == self._current_scope()

        if not is_current():
            return
        _, _, system_id, channel = scope
        try:
            remote = self._manager.RemoteSvc("map")
            result = _solar_channel_pages(
                lambda key, target, cursor: remote.GetAssemblyMapChannel("system", key, target, cursor),
                is_current, channel, system_id,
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
                self._render(channel, "", *result)

    def _render(self, channel, message, assets=None, links=None):
        result = (channel, message, assets or {}, links or {})
        if self._closed:
            return
        if self._scene_overlay is not None:
            if message or self._scope is None:
                self._scene_overlay.clear()
            else:
                self._scene_overlay.render(self._scope, result[2], result[3])
        if self.panel is None or self.panel.root.destroyed or result == self._last_render:
            return
        try:
            self.panel.render(*result)
        except Exception:
            _solar_map_log.debug("Could not refresh the System View panel", exc_info=True)
        else:
            self._last_render = result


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
