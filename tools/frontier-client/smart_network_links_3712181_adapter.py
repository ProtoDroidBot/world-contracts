"""Show the selected Network Node's links on the stock tactical grid."""

import builtins
from functools import wraps
import logging


_NETWORK_NODE_TYPE_ID = 88092
_LINK_REFRESH_SECONDS = 5.0
_LINK_LABELS = {
    "valid": "Valid",
    "disconnected": "Disconnected",
    "other_node": "Linked to another node",
    "unverified": "Unverified",
}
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
        assembly = _network_field(row, "assemblyLink")
        creation = _network_field(row, "creationLink")
        if (type(item_id) is int and item_id > 0 and item_id != node_id
                and isinstance(assembly, str) and assembly in _LINK_LABELS
                and (creation is None or isinstance(creation, str) and creation in _LINK_LABELS)):
            links[item_id] = (assembly, creation)
    return links


def _get_network_bracket_controller(key):
    from carbonui.uicore import uicore
    from frontier.hud.bracket.layer import HUD_BRACKET_LAYER_ID

    layer = uicore.layer.GetLayer(HUD_BRACKET_LAYER_ID)
    view = getattr(layer, "_bracket_view", None)
    bracket = view.get_bracket_for_key(key) if view is not None else None
    return getattr(bracket, "_bracket_controller", None)


def _make_network_status(links, original):
    from frontier.hud.bracket.status import BracketStatus

    assembly, creation = links
    text = f"Assembly: {_LINK_LABELS[assembly]}"
    if creation is not None:
        text += f" · Creation: {_LINK_LABELS[creation]}"
    if original is not None:
        return BracketStatus(f"{original.text} · {text}", color=original.color, blink=original.blink)
    return BracketStatus(text)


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
        self._rows = {}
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
        self.update_selection()

    def deactivate(self):
        if not self._active:
            return
        self._active = False
        self.update_selection()
        for signal, callback in self._signals:
            try:
                signal.disconnect(callback)
            except Exception:
                _link_log.debug("Could not unsubscribe from a tactical link signal", exc_info=True)

    def _selected_scope(self):
        key = self._selection.selected
        if not isinstance(key, self._ball_key):
            return None
        session = self._current_session()
        character = getattr(session, "charid", None)
        system = getattr(session, "solarsystemid2", None) or getattr(session, "solarsystemid", None)
        if not character or not system:
            return None
        node = self._michelle.GetCrData(key.ball_id)
        owner = _network_field(node, "charID") or _network_field(node, "ownerID")
        if owner == character and _network_field(node, "typeID") == _NETWORK_NODE_TYPE_ID:
            return character, system, key.ball_id
        return None

    def update_selection(self, *_args):
        try:
            scope = self._selected_scope() if self._active else None
        except Exception:
            _link_log.debug("Could not identify the selected Network Node", exc_info=True)
            scope = None
        if scope == self._scope:
            return
        self._scope = scope
        self._generation += 1
        self._rows.clear()
        self._clear_visuals()
        if scope is not None:
            try:
                import uthread2
                uthread2.start_tasklet(self._watch, self._generation, scope[-1], uthread2.sleep)
            except Exception:
                self._scope = None
                _link_log.debug("Could not start the tactical link refresh", exc_info=True)

    def _watch(self, generation, node_id, sleep):
        while self._active and self._generation == generation:
            self._refresh(generation, node_id)
            if self._active and self._generation == generation:
                sleep(_LINK_REFRESH_SECONDS)

    def _visible_ball(self, item_id):
        if self._ball_key(item_id) in self._filter:
            return self._michelle.GetBall(item_id)
        return None

    def _refresh(self, generation, node_id):
        try:
            if self._visible_ball(node_id) is None:
                if self._generation == generation:
                    self._rows.clear()
                    self._clear_visuals()
                return
            remote = self._service_manager.RemoteSvc("smartAssemblyService")
            rows = _read_network_link_rows(remote.get_smart_network_links(node_id), node_id)
        except Exception:
            _link_log.debug("Could not refresh the tactical network links", exc_info=True)
            rows = {}
        if self._generation != generation:
            return
        self.update_selection()
        if self._generation == generation:
            self._rows = rows
            self._render(node_id)

    def _render(self, node_id):
        for item_id in self._labels.keys() | self._lines.keys() | self._rows.keys():
            self._render_asset(node_id, item_id)

    def _render_asset(self, node_id, item_id):
        try:
            links = self._rows.get(item_id)
            source = self._visible_ball(node_id) if links is not None else None
            target = self._visible_ball(item_id) if source is not None else None
        except Exception:
            _link_log.debug("Could not resolve a tactical network link", exc_info=True)
            target = None
        if target is None:
            self._remove_asset(item_id)
            return

        try:
            self._update_label(item_id, links)
        except Exception:
            _link_log.debug("Could not label a tactical network link", exc_info=True)

        old_line = self._lines.get(item_id)
        if "valid" not in links:
            self._remove_line(item_id)
        elif old_line is None or old_line[0] is not source or old_line[1] is not target:
            self._remove_line(item_id)
            try:
                self._lines[item_id] = (source, target, self._make_line(source, target))
            except Exception:
                _link_log.debug("Could not draw a tactical network link", exc_info=True)

    def _make_line(self, source, target):
        import trinity
        from frontier.hud.scene_overlay.selection_line import SelectionLineConnector

        if self._container is None:
            container = trinity.Load("res:/dx9/model/ui/lineContainer.red")
            container.name = "Smart Network Links"
            self._scene.uiObjects.append(container)
            self._container = container
        return SelectionLineConnector(self._container, target, source, 1.0)

    def _update_label(self, item_id, links):
        controller = _get_network_bracket_controller(self._ball_key(item_id))
        old_label = self._labels.get(item_id)
        if (old_label is not None and old_label[0] is controller and old_label[1] == links
                and controller.status is old_label[2]):
            return
        self._remove_label(item_id)
        if controller is not None:
            original = controller.status
            status = _make_network_status(links, original)
            self._labels[item_id] = (controller, links, status, original)
            controller.status = status

    def _on_bracket_added(self, key):
        if not isinstance(key, self._ball_key):
            return
        if self._scope is None:
            if key == self._selection.selected:
                self.update_selection()
            return
        node_id = self._scope[-1]
        if key.ball_id == node_id:
            self._render(node_id)
        elif key.ball_id in self._rows:
            self._render_asset(node_id, key.ball_id)

    def _on_bracket_removed(self, key):
        if self._scope is None or not isinstance(key, self._ball_key):
            return
        if key.ball_id == self._scope[-1]:
            self._rows.clear()
            self._clear_visuals()
        else:
            self._remove_asset(key.ball_id)

    def _remove_asset(self, item_id):
        self._remove_label(item_id)
        self._remove_line(item_id)

    def _remove_label(self, item_id):
        label = self._labels.pop(item_id, None)
        if label is not None:
            try:
                controller, _, status, original = label
                if controller.status is status:
                    controller.status = original
            except Exception:
                _link_log.debug("Could not close a tactical link label", exc_info=True)

    def _remove_line(self, item_id):
        line = self._lines.pop(item_id, None)
        if line is not None:
            try:
                line[2].dispose()
            except Exception:
                _link_log.debug("Could not remove a tactical network line", exc_info=True)

    def _clear_visuals(self):
        for item_id in self._labels.keys() | self._lines.keys():
            self._remove_asset(item_id)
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
                self._evejs_network_links.update_selection()
            except Exception:
                _link_log.debug("Could not update the tactical network links for the session", exc_info=True)
        return result

    overlay.__init__ = init
    overlay.activate = activate
    overlay.deactivate = deactivate
    overlay.OnSessionChanged = session_changed
    overlay._evejs_smart_network_links_installed = True
