"""Draw visible Network Nodes' assembly links on the stock tactical grid."""

import builtins
from functools import wraps
import logging


_NETWORK_NODE_TYPE_ID = 88092
_LINK_REFRESH_SECONDS = 5.0
_LINK_LABELS = {
    "online": "Online Link",
    "offline": "Offline Link",
    "disconnected": "Disconnected",
}
_LEGACY_LINK_STATES = ("valid", "disconnected", "other_node", "unverified")
_link_log = logging.getLogger(__name__)


def _network_field(row, name):
    return row.get(name) if isinstance(row, dict) else getattr(row, name, None)


def _read_network_link_rows(result, node_id):
    rows = _network_field(result, "assets")
    if _network_field(result, "networkNodeID") != node_id or not isinstance(rows, (list, tuple)):
        raise ValueError("Unexpected smart network links response")
    links = {}
    for row in rows:
        item_id = _network_field(row, "itemID")
        if type(item_id) is not int or item_id <= 0 or item_id == node_id:
            continue
        status = _network_field(row, "linkStatus")
        if status is None:
            assembly = _network_field(row, "assemblyLink")
            creation = _network_field(row, "creationLink")
            if assembly not in _LEGACY_LINK_STATES or (creation is not None and creation not in _LEGACY_LINK_STATES):
                continue
            network = _network_field(row, "networkLink")
            status = "offline" if "valid" in (assembly, creation, network) else "disconnected"
        if isinstance(status, str) and status in _LINK_LABELS:
            links[item_id] = status
    return links


def _get_network_bracket_controller(key):
    from carbonui.uicore import uicore
    from frontier.hud.bracket.layer import HUD_BRACKET_LAYER_ID

    layer = uicore.layer.GetLayer(HUD_BRACKET_LAYER_ID)
    view = getattr(layer, "_bracket_view", None)
    bracket = view.get_bracket_for_key(key) if view is not None else None
    return getattr(bracket, "_bracket_controller", None)


def _make_network_status(status, original):
    from frontier.hud.bracket.status import BracketStatus

    text = _LINK_LABELS[status]
    if original is not None:
        return BracketStatus(f"{original.text} · {text}", color=original.color, blink=original.blink)
    return BracketStatus(text)


def _network_line_style(status):
    if status == "online":
        from frontier.hud.color import HudColor

        return HudColor.SELECTION.rgba, 2.0
    return (0.62, 0.66, 0.72, 0.68), 1.0


class _TacticalNetworkLinks:
    def __init__(self, michelle, scene, service_manager, selection, bracket_filter, ball_key, current_session):
        self._michelle = michelle
        self._scene = scene
        self._service_manager = service_manager
        self._selection = selection
        self._filter = bracket_filter
        self._ball_key = ball_key
        self._current_session = current_session
        self._active = False
        self._scope = None
        self._generation = 0
        self._topology = {}
        self._labels = {}
        self._lines = {}
        self._container = None
        self._signals = (
            (selection.on_selected_changed, self.update_selection),
            (bracket_filter.on_added, self._on_bracket_added),
            (bracket_filter.on_removed, self._on_bracket_removed),
        )

    def activate(self):
        if self._active:
            return
        self._active = True
        for signal, callback in self._signals:
            try:
                signal.connect(callback)
            except Exception:
                _link_log.debug("Could not subscribe to a tactical link signal", exc_info=True)
        self.update_session()

    def deactivate(self):
        if not self._active:
            return
        self._active = False
        self.update_session()
        for signal, callback in self._signals:
            try:
                signal.disconnect(callback)
            except Exception:
                _link_log.debug("Could not unsubscribe from a tactical link signal", exc_info=True)

    def _session_scope(self):
        session = self._current_session()
        character = getattr(session, "charid", None)
        system = getattr(session, "solarsystemid2", None) or getattr(session, "solarsystemid", None)
        return (character, system) if character and system else None

    def update_session(self):
        try:
            scope = self._session_scope() if self._active else None
        except Exception:
            _link_log.debug("Could not resolve the tactical link session", exc_info=True)
            scope = None
        if scope == self._scope:
            return
        self._scope = scope
        self._generation += 1
        self._topology.clear()
        self._clear_visuals()
        if scope is not None:
            try:
                import uthread2
                uthread2.start_tasklet(self._watch, self._generation, uthread2.sleep)
            except Exception:
                self._scope = None
                _link_log.debug("Could not start the tactical link refresh", exc_info=True)

    def _watch(self, generation, sleep):
        while self._active and self._generation == generation:
            self._refresh(generation)
            if self._active and self._generation == generation:
                sleep(_LINK_REFRESH_SECONDS)

    def _visible_ball(self, item_id):
        if self._ball_key(item_id) in self._filter:
            return self._michelle.GetBall(item_id)
        return None

    def _refresh(self, generation):
        if self._generation != generation or self._scope is None:
            return
        character, _ = self._scope
        snapshot = {}
        for key in tuple(self._filter):
            if self._generation != generation:
                return
            if not isinstance(key, self._ball_key):
                continue
            node_id = key.ball_id
            try:
                node = self._michelle.GetCrData(node_id)
                owner = _network_field(node, "charID") or _network_field(node, "ownerID")
                if owner != character or _network_field(node, "typeID") != _NETWORK_NODE_TYPE_ID:
                    continue
                source = self._visible_ball(node_id)
                if source is None:
                    continue
                remote = self._service_manager.RemoteSvc("smartAssemblyService")
                rows = _read_network_link_rows(remote.get_smart_network_links(node_id), node_id)
                if self._visible_ball(node_id) is source:
                    snapshot[node_id] = (source, rows)
            except Exception:
                _link_log.debug("Could not refresh tactical links for Network Node %s", node_id, exc_info=True)
        self.update_session()
        if self._generation == generation:
            self._topology = snapshot
            self._render_lines()
            self.update_selection()

    def _current_node_rows(self, node_id):
        entry = self._topology.get(node_id)
        if entry is not None:
            try:
                if self._visible_ball(node_id) is entry[0]:
                    return entry[1]
            except Exception:
                _link_log.debug("Could not resolve Network Node %s", node_id, exc_info=True)
        return {}

    def _render_lines(self):
        visible_edges = set()
        for node_id, (source, _) in self._topology.items():
            for item_id, status in self._current_node_rows(node_id).items():
                if status in ("online", "offline"):
                    edge = (node_id, item_id)
                    if self._render_line(edge, source, status):
                        visible_edges.add(edge)
        for edge in self._lines.keys() - visible_edges:
            self._remove_line(edge)

    def _render_line(self, edge, source, status):
        try:
            target = self._visible_ball(edge[1])
            if target is None:
                return False
            old_line = self._lines.get(edge)
            if old_line is None or old_line[0] is not source or old_line[1] is not target:
                self._remove_line(edge)
                connector = self._make_line(source, target, status)
                self._lines[edge] = (source, target, status, connector)
            elif old_line[2] != status:
                connector = old_line[3]
                connector.color, connector.lineWidth = _network_line_style(status)
                self._lines[edge] = (source, target, status, connector)
            return True
        except Exception:
            _link_log.debug("Could not draw tactical network link %s", edge, exc_info=True)
            return False

    def _make_line(self, source, target, status):
        import trinity

        if self._container is None:
            container = trinity.Load("res:/dx9/model/ui/lineContainer.red")
            container.name = "Smart Network Links"
            self._scene.uiObjects.append(container)
            self._container = container

        # Match the tactical navigation lines' ball curves in scene coordinates.
        connector = trinity.Load("res:/dx9/model/ui/lineConnectorGeneric.red")
        connector.type = trinity.EveConnectorStyle.PointToPoint
        connector.sourceObject = source
        connector.destObject = target
        connector.color, connector.lineWidth = _network_line_style(status)
        self._container.connectors.append(connector)
        return connector

    def update_selection(self, *_args):
        key = self._selection.selected
        rows = self._current_node_rows(key.ball_id) if isinstance(key, self._ball_key) else {}
        for item_id in self._labels.keys() - rows.keys():
            self._remove_label(item_id)
        for item_id, status in rows.items():
            try:
                if self._visible_ball(item_id) is not None:
                    self._update_label(item_id, status)
                else:
                    self._remove_label(item_id)
            except Exception:
                _link_log.debug("Could not label a tactical network link", exc_info=True)

    def _update_label(self, item_id, link_status):
        controller = _get_network_bracket_controller(self._ball_key(item_id))
        old_label = self._labels.get(item_id)
        if (old_label is not None and old_label[0] is controller and old_label[1] == link_status
                and controller.status is old_label[2]):
            return
        self._remove_label(item_id)
        if controller is not None:
            original = controller.status
            status = _make_network_status(link_status, original)
            self._labels[item_id] = (controller, link_status, status, original)
            controller.status = status

    def _on_bracket_added(self, key):
        if isinstance(key, self._ball_key) and any(key.ball_id in rows for _, rows in self._topology.values()):
            self._render_lines()
            self.update_selection()

    def _on_bracket_removed(self, key):
        if not isinstance(key, self._ball_key):
            return
        self._topology.pop(key.ball_id, None)
        self._remove_label(key.ball_id)
        for edge in list(self._lines):
            if key.ball_id in edge:
                self._remove_line(edge)
        if key == self._selection.selected:
            self.update_selection()

    def _remove_label(self, item_id):
        label = self._labels.pop(item_id, None)
        if label is not None:
            try:
                controller, _, status, original = label
                if controller.status is status:
                    controller.status = original
            except Exception:
                _link_log.debug("Could not close a tactical link label", exc_info=True)

    def _remove_line(self, edge):
        line = self._lines.pop(edge, None)
        if line is not None:
            try:
                self._container.connectors.fremove(line[3])
            except Exception:
                _link_log.debug("Could not remove a tactical network line", exc_info=True)

    def _clear_visuals(self):
        for item_id in list(self._labels):
            self._remove_label(item_id)
        for edge in list(self._lines):
            self._remove_line(edge)
        if self._container is not None:
            container, self._container = self._container, None
            try:
                self._scene.uiObjects.fremove(container)
            except Exception:
                _link_log.debug("Could not remove the tactical network links container", exc_info=True)


def _evejs_install_3712181_smart_network_links(namespace):
    overlay = namespace.get("GridOverlay")
    if overlay is None or getattr(overlay, "_evejs_smart_network_links_installed", False):
        return
    original_init = overlay.__init__
    original_activate = overlay.activate
    original_deactivate = overlay.deactivate
    original_session_changed = overlay.OnSessionChanged

    @wraps(original_init)
    def init(self, michelle, scene, service_manager, selection_state, bracket_filter):
        original_init(self, michelle, scene, service_manager, selection_state, bracket_filter)
        try:
            self._evejs_network_links = _TacticalNetworkLinks(
                michelle, scene, service_manager, selection_state, bracket_filter, namespace["BallKey"],
                lambda: namespace.get("session") or getattr(builtins, "session", None),
            )
        except Exception:
            _link_log.debug("Could not prepare tactical network links", exc_info=True)

    @wraps(original_activate)
    def activate(self):
        result = original_activate(self)
        if getattr(self, "_evejs_network_links", None) is not None:
            try:
                self._evejs_network_links.activate()
            except Exception:
                _link_log.debug("Could not activate tactical network links", exc_info=True)
        return result

    @wraps(original_deactivate)
    def deactivate(self):
        if getattr(self, "_evejs_network_links", None) is not None:
            try:
                self._evejs_network_links.deactivate()
            except Exception:
                _link_log.debug("Could not deactivate tactical network links", exc_info=True)
        return original_deactivate(self)

    @wraps(original_session_changed)
    def session_changed(self, is_remote, session, changes):
        result = original_session_changed(self, is_remote, session, changes)
        if getattr(self, "_evejs_network_links", None) is not None:
            try:
                self._evejs_network_links.update_session()
            except Exception:
                _link_log.debug("Could not update the tactical network links for the session", exc_info=True)
        return result

    overlay.__init__ = init
    overlay.activate = activate
    overlay.deactivate = deactivate
    overlay.OnSessionChanged = session_changed
    overlay._evejs_smart_network_links_installed = True
