"""Show owned Smart Assembly channels in the native System View."""

import builtins
from collections import Counter
from functools import wraps
from html import escape
import logging


_solar_map_log = logging.getLogger(__name__)
_SOLAR_CHANNELS = {"ownedActive": "Your active", "ownedInactive": "Your inactive"}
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


def _solar_asset_id(value):
    return isinstance(value, str) and value.isascii() and value.isdecimal() and not value.startswith("0")


def _solar_row_key(row, name, options):
    value = row.get(name)
    return isinstance(value, str) and value in options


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


class _SolarMapPanel:
    def __init__(self, layer, select, refresh):
        from carbonui import Align, uiconst
        from carbonui.control.button import Button
        from carbonui.control.scrollContainer import ScrollContainer
        from carbonui.primitives.container import Container
        from carbonui.primitives.fill import Fill
        from eve.client.script.ui.control.eveLabel import EveLabelMedium

        self._label = EveLabelMedium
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
            self._buttons = {}
            for channel, text in _SOLAR_CHANNELS.items():
                self._buttons[channel] = Button(parent=choices, align=Align.TOLEFT, label=text,
                                                padRight=4, func=select, args=(channel,))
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
        for key, button in self._buttons.items():
            button.enabled = key != channel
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
            self._line("No assets in this channel")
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
                self._line(f"{kind} · {endpoints} · {status}")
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


class _SolarMapChannel:
    def __init__(self, view_state, manager, current_session, selections, start_tasklet, sleep):
        self._view_state = view_state
        self._manager = manager
        self._current_session = current_session
        self._selections = selections
        self._start_tasklet = start_tasklet
        self._sleep = sleep
        self._signals = []
        self._registered = False
        self._closed = False
        self._hidden = False
        self._generation = 0
        self._busy = False
        self._scope = None
        self._last_render = None
        self.panel = None

    def open(self, layer, system_changed):
        self.panel = _SolarMapPanel(layer, self.select, self.refresh)
        for signal in (self._view_state.on_active_changed, system_changed):
            try:
                signal.connect(self.sync_scope)
                self._signals.append(signal)
            except Exception:
                _solar_map_log.debug("Could not subscribe to System View changes", exc_info=True)
        try:
            self._manager.RegisterForNotifyEvent(self, "OnSessionChanged")
            self._registered = True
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
        for signal in self._signals:
            try:
                signal.disconnect(self.sync_scope)
            except Exception:
                _solar_map_log.debug("Could not unsubscribe from System View changes", exc_info=True)
        if self._registered:
            try:
                self._manager.UnregisterForNotifyEvent(self, "OnSessionChanged")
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
                self._render(channel, "System View channel is unavailable")
            else:
                self._render(channel, "", *result)

    def _render(self, channel, message, assets=None, links=None):
        result = (channel, message, assets or {}, links or {})
        if self._closed or self.panel is None or self.panel.root.destroyed or result == self._last_render:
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

    layer.OnOpenView = open_view
    layer.OnCloseView = close_view
    layer._set_hide_ui_display = set_display
    layer._evejs_solar_map_channels_installed = True
