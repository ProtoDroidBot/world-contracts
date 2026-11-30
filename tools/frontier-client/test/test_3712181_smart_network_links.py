"""Verify Smart Network Links follows the stock tactical grid lifecycle."""

from dataclasses import dataclass
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import smart_network_links_3712181_adapter as adapter


@dataclass(frozen=True)
class BallKey:
    ball_id: int


@dataclass(frozen=True)
class BracketStatus:
    text: str
    color: object = None
    blink: object = None


class Signal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def disconnect(self, callback):
        self.callbacks.remove(callback)

    def fire(self, *args):
        for callback in self.callbacks[:]:
            callback(*args)


class BracketFilter(set):
    def __init__(self, ids):
        super().__init__(BallKey(item_id) for item_id in ids)
        self.on_added = Signal()
        self.on_removed = Signal()


class SceneObjects(list):
    fremove = list.remove


class SmartNetworkLinksTests(unittest.TestCase):
    def setUp(self):
        self.node_id = 1
        self.session = SimpleNamespace(charid=7, solarsystemid2=123)
        self.selection = SimpleNamespace(selected=BallKey(self.node_id), on_selected_changed=Signal())
        self.filter = BracketFilter(range(1, 6))
        self.balls = {item_id: object() for item_id in range(1, 7)}
        self.node = SimpleNamespace(typeID=88092, ownerID=7)
        self.michelle = SimpleNamespace(GetCrData=lambda _: self.node, GetBall=self.balls.get)
        self.controllers = {BallKey(i): SimpleNamespace(status=None) for i in range(2, 7)}
        self.scene = SimpleNamespace(uiObjects=SceneObjects())
        self.manager = SimpleNamespace(RemoteSvc=lambda _: SimpleNamespace(get_smart_network_links=self.read))
        self.tasks = []
        self.reads = []
        self.remote_error = None
        self.during_read = None
        self.rows = [
            dict(itemID=2, assemblyLink="valid", creationLink="valid"),
            dict(itemID=3, assemblyLink="disconnected", creationLink=None),
            dict(itemID=4, assemblyLink="other_node", creationLink="unverified"),
            dict(itemID=5, assemblyLink="unverified", creationLink="valid"),
            dict(itemID=6, assemblyLink="valid", creationLink=None),
            dict(itemID=200, assemblyLink="malformed", creationLink=None),
        ]
        self.connectors = []
        test = self

        class Connector:
            def __init__(self, container, target, source, scale):
                self.container = container
                self.target, self.source, self.scale = target, source, scale
                container.connectors.append(self)
                test.connectors.append(self)

            def dispose(self):
                self.container.connectors.remove(self)

        class GridOverlay:
            def __init__(self, michelle, scene, service_manager, selection_state, bracket_filter):
                self.stock_calls = []

            def activate(self):
                self.stock_calls.append("activate")

            def deactivate(self):
                self.stock_calls.append("deactivate")

            def OnSessionChanged(self, *args):
                self.stock_calls.append("session")

        self.enterContext(patch.dict(sys.modules, {
            "uthread2": SimpleNamespace(start_tasklet=lambda *args: self.tasks.append(args), sleep=lambda _: None),
            "trinity": SimpleNamespace(Load=lambda _: SimpleNamespace(connectors=[])),
            "frontier.hud.scene_overlay.selection_line": SimpleNamespace(SelectionLineConnector=Connector),
            "frontier.hud.bracket.status": SimpleNamespace(BracketStatus=BracketStatus),
        }))
        self.enterContext(patch.object(adapter, "_get_network_bracket_controller", self.controllers.get))
        adapter._evejs_install_3712181_smart_network_links({
            "GridOverlay": GridOverlay, "BallKey": BallKey, "session": self.session,
        })
        self.overlay = GridOverlay(self.michelle, self.scene, self.manager, self.selection, self.filter)

    def read(self, node_id):
        self.reads.append(node_id)
        if self.during_read:
            self.during_read()
        if self.remote_error:
            raise self.remote_error
        return dict(networkNodeID=node_id, assets=self.rows)

    def refresh_once(self):
        companion = self.overlay._evejs_network_links
        companion._refresh(companion._generation, self.node_id)

    def test_labels_and_lines_are_limited_to_visible_targets_and_valid_edges(self):
        self.overlay.activate()
        self.assertEqual(self.reads, [])
        self.assertEqual(len(self.tasks), 1)
        self.refresh_once()
        self.assertEqual(self.reads, [self.node_id])
        self.assertEqual({line.target for line in self.connectors}, {self.balls[2], self.balls[5]})
        self.assertTrue(all(line.source is self.balls[1] and line.scale == 1.0 for line in self.connectors))
        self.assertEqual(self.controllers[BallKey(2)].status.text, "Assembly: Valid · Creation: Valid")
        self.assertEqual(self.controllers[BallKey(3)].status.text, "Assembly: Disconnected")
        self.assertEqual(self.controllers[BallKey(4)].status.text,
                         "Assembly: Linked to another node · Creation: Unverified")
        self.assertIsNone(self.controllers[BallKey(6)].status)

        self.refresh_once()
        self.assertEqual(len(self.connectors), 2)
        self.filter.remove(BallKey(2))
        self.filter.on_removed.fire(BallKey(2))
        self.assertIsNone(self.controllers[BallKey(2)].status)
        self.assertEqual([line.target for line in self.scene.uiObjects[0].connectors], [self.balls[5]])

        self.selection.selected = None
        self.selection.on_selected_changed.fire()
        self.assertEqual(self.scene.uiObjects, [])
        self.assertTrue(all(controller.status is None for controller in self.controllers.values()))
        self.overlay.deactivate()
        self.assertEqual(self.overlay.stock_calls, ["activate", "deactivate"])
        self.assertEqual(self.selection.on_selected_changed.callbacks, [])
        self.assertEqual(self.filter.on_added.callbacks, [])
        self.assertEqual(self.filter.on_removed.callbacks, [])

    def test_native_status_survives_and_refresh_failure_clears_topology(self):
        controller = self.controllers[BallKey(2)]
        original = controller.status = BracketStatus("Operational status", color="blue")
        self.overlay.activate()
        self.refresh_once()
        self.assertTrue(controller.status.text.startswith("Operational status · Assembly: Valid"))
        self.assertEqual(controller.status.color, "blue")
        self.remote_error = RuntimeError("Topology unavailable")
        with self.assertLogs(adapter._link_log, "DEBUG"):
            self.refresh_once()
        self.assertIs(controller.status, original)
        self.assertEqual(self.scene.uiObjects[0].connectors, [])
        self.remote_error = None
        self.refresh_once()
        replacement = controller.status = BracketStatus("Updated native status")
        self.overlay.deactivate()
        self.assertIs(controller.status, replacement)
        self.assertEqual(self.scene.uiObjects, [])

    def test_scope_change_during_rpc_discards_the_late_snapshot(self):
        self.overlay.activate()
        self.during_read = self.overlay.deactivate
        self.refresh_once()
        self.assertEqual(self.scene.uiObjects, [])
        self.assertTrue(all(controller.status is None for controller in self.controllers.values()))

    def test_another_owner_never_starts_a_refresh(self):
        self.node.ownerID = 8
        self.overlay.activate()
        self.assertEqual(self.tasks, [])
        self.assertEqual(self.overlay.stock_calls, ["activate"])


if __name__ == "__main__":
    unittest.main()
