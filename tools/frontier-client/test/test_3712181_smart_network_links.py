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
        self.cr_data = {self.node_id: self.node}
        self.michelle = SimpleNamespace(GetCrData=self.cr_data.get, GetBall=self.balls.get)
        self.controllers = {BallKey(i): SimpleNamespace(status=None) for i in range(2, 7)}
        self.scene = SimpleNamespace(uiObjects=SceneObjects())
        self.manager = SimpleNamespace(RemoteSvc=lambda _: SimpleNamespace(get_smart_network_links=self.read))
        self.tasks = []
        self.reads = []
        self.failed_nodes = set()
        self.during_read = None
        self.rows = [
            dict(itemID=2, linkStatus="online"),
            dict(itemID=3, linkStatus="disconnected", assemblyLink="valid"),
            dict(itemID=4, linkStatus="disconnected"),
            dict(itemID=5, linkStatus="offline"),
            dict(itemID=6, linkStatus="online"),
        ]
        self.node_rows = {self.node_id: self.rows}
        self.failed_target = None
        self.point_to_point = object()
        self.hud_selection_rgba = (1.0, 0.4, 0.1, 1.0)
        test = self

        class Connector:
            @property
            def destObject(self):
                return self.destination

            @destObject.setter
            def destObject(self, target):
                if target is test.failed_target:
                    raise RuntimeError("Cannot attach endpoint")
                self.destination = target

        def load(path):
            if path == "res:/dx9/model/ui/lineContainer.red":
                return SimpleNamespace(connectors=SceneObjects())
            if path == "res:/dx9/model/ui/lineConnectorGeneric.red":
                return Connector()
            raise AssertionError(f"Unexpected Trinity resource: {path}")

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
            "trinity": SimpleNamespace(Load=load, EveConnectorStyle=SimpleNamespace(PointToPoint=self.point_to_point)),
            "frontier.hud.bracket.status": SimpleNamespace(BracketStatus=BracketStatus),
            "frontier.hud.color": SimpleNamespace(HudColor=SimpleNamespace(
                SELECTION=SimpleNamespace(rgba=self.hud_selection_rgba),
            )),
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
        if node_id in self.failed_nodes:
            raise RuntimeError("Topology unavailable")
        return dict(networkNodeID=node_id, assets=self.node_rows[node_id])

    def refresh_once(self):
        companion = self.overlay._evejs_network_links
        companion._refresh(companion._generation)

    def add_node(self, node_id, rows, owner=7):
        self.cr_data[node_id] = SimpleNamespace(typeID=88092, ownerID=owner)
        self.balls[node_id] = object()
        self.node_rows[node_id] = rows
        key = BallKey(node_id)
        self.filter.add(key)
        self.filter.on_added.fire(key)

    def connectors(self):
        return [line for container in self.scene.uiObjects for line in container.connectors]

    def endpoints(self):
        return {(line.sourceObject, line.destObject) for line in self.connectors()}

    def line_styles(self):
        return {(line.sourceObject, line.destObject): (line.color, line.lineWidth) for line in self.connectors()}

    def test_labels_and_lines_are_limited_to_visible_targets_and_connected_edges(self):
        self.overlay.activate()
        self.assertEqual(self.reads, [])
        self.assertEqual(len(self.tasks), 1)
        self.refresh_once()
        self.assertEqual(self.reads, [self.node_id])
        original_lines = self.connectors()
        self.assertEqual(len(original_lines), 2)
        self.assertEqual(self.endpoints(), {(self.balls[1], self.balls[target]) for target in (2, 5)})
        self.assertTrue(all(line.type is self.point_to_point for line in original_lines))
        self.assertEqual(self.controllers[BallKey(2)].status.text, "Online Link")
        self.assertEqual(self.controllers[BallKey(3)].status.text, "Disconnected")
        self.assertEqual(self.controllers[BallKey(4)].status.text, "Disconnected")
        self.assertEqual(self.controllers[BallKey(5)].status.text, "Offline Link")
        self.assertIsNone(self.controllers[BallKey(6)].status)

        self.refresh_once()
        self.assertEqual(self.connectors(), original_lines)
        self.filter.remove(BallKey(2))
        self.filter.on_removed.fire(BallKey(2))
        self.assertIsNone(self.controllers[BallKey(2)].status)
        self.assertEqual(self.endpoints(), {(self.balls[1], self.balls[5])})

        self.selection.selected = None
        self.selection.on_selected_changed.fire()
        self.assertEqual(self.endpoints(), {(self.balls[1], self.balls[5])})
        self.assertTrue(all(controller.status is None for controller in self.controllers.values()))
        self.overlay.deactivate()
        self.assertEqual(self.scene.uiObjects, [])
        self.assertEqual(self.overlay.stock_calls, ["activate", "deactivate"])
        self.assertEqual(self.selection.on_selected_changed.callbacks, [])
        self.assertEqual(self.filter.on_added.callbacks, [])
        self.assertEqual(self.filter.on_removed.callbacks, [])

    def test_link_style_and_label_follow_status_changes_with_the_same_endpoints(self):
        self.overlay.activate()
        self.refresh_once()
        changing_edge = (self.balls[1], self.balls[2])
        offline_edge = (self.balls[1], self.balls[5])
        original_styles = self.line_styles()
        self.assertEqual(original_styles[changing_edge], (self.hud_selection_rgba, 2.0))
        self.assertEqual(original_styles[offline_edge], ((0.62, 0.66, 0.72, 0.68), 1.0))
        original_lines = self.connectors()

        self.rows[0]["linkStatus"] = "offline"
        self.refresh_once()
        self.assertEqual(self.line_styles()[changing_edge], original_styles[offline_edge])
        self.assertEqual(self.controllers[BallKey(2)].status.text, "Offline Link")
        self.assertEqual(self.connectors(), original_lines)

        self.rows[0]["linkStatus"] = "disconnected"
        self.refresh_once()
        self.assertEqual(self.endpoints(), {offline_edge})
        self.assertEqual(self.controllers[BallKey(2)].status.text, "Disconnected")

        self.rows[0]["linkStatus"] = "online"
        self.refresh_once()
        self.assertEqual(self.line_styles(), original_styles)
        self.assertEqual(self.controllers[BallKey(2)].status.text, "Online Link")

    def test_legacy_rows_keep_confirmed_connections_and_ignore_unknown_explicit_statuses(self):
        self.rows[:] = [
            dict(itemID=2, assemblyLink="valid", assemblyStatus=2, creationLink=None),
            dict(itemID=3, assemblyLink="other_node", creationLink="valid"),
            dict(itemID=4, assemblyLink="other_node", creationLink="unverified"),
            dict(itemID=5, assemblyLink="other_node", creationLink=None, networkLink="valid"),
            dict(itemID=6, assemblyLink="valid", linkStatus="unknown"),
        ]
        self.filter.add(BallKey(6))
        self.overlay.activate()
        self.refresh_once()

        self.assertEqual(self.endpoints(), {(self.balls[1], self.balls[target]) for target in (2, 3, 5)})
        for item_id in (2, 3, 5):
            self.assertEqual(self.controllers[BallKey(item_id)].status.text, "Offline Link")
        self.assertEqual(self.controllers[BallKey(4)].status.text, "Disconnected")
        self.assertIsNone(self.controllers[BallKey(6)].status)

    def test_visible_nodes_show_their_own_links_even_without_selection(self):
        self.selection.selected = None
        self.overlay.activate()
        self.add_node(7, [
            dict(itemID=2, linkStatus="offline", assemblyLink="other_node", networkLink="valid"),
            dict(itemID=4, linkStatus="online"),
        ])
        self.add_node(8, [dict(itemID=3, linkStatus="online")], owner=9)
        self.refresh_once()
        self.assertCountEqual(self.reads, [1, 7])
        self.assertEqual(self.endpoints(), {
            (self.balls[1], self.balls[2]), (self.balls[1], self.balls[5]),
            (self.balls[7], self.balls[2]), (self.balls[7], self.balls[4]),
        })
        self.assertTrue(all(controller.status is None for controller in self.controllers.values()))

        self.selection.selected = BallKey(7)
        self.selection.on_selected_changed.fire()
        self.assertEqual(self.controllers[BallKey(2)].status.text, "Offline Link")
        self.filter.remove(BallKey(7))
        self.filter.on_removed.fire(BallKey(7))
        self.assertEqual(self.endpoints(), {(self.balls[1], self.balls[target]) for target in (2, 5)})
        self.assertTrue(all(controller.status is None for controller in self.controllers.values()))

    def test_a_failed_endpoint_leaves_other_links_usable(self):
        self.failed_target = self.balls[2]
        self.overlay.activate()
        with self.assertLogs(adapter._link_log, "DEBUG"):
            self.refresh_once()
        self.assertEqual(self.endpoints(), {(self.balls[1], self.balls[5])})
        self.assertEqual(self.controllers[BallKey(2)].status.text, "Online Link")

        self.failed_target = None
        self.refresh_once()
        self.assertEqual(self.endpoints(), {(self.balls[1], self.balls[target]) for target in (2, 5)})

    def test_a_failed_node_read_preserves_other_nodes(self):
        self.add_node(7, [dict(itemID=4, linkStatus="online")])
        self.overlay.activate()
        self.refresh_once()
        self.assertEqual(len(self.connectors()), 3)
        self.failed_nodes.add(self.node_id)
        with self.assertLogs(adapter._link_log, "DEBUG"):
            self.refresh_once()
        self.assertEqual(self.endpoints(), {(self.balls[7], self.balls[4])})
        self.assertTrue(all(controller.status is None for controller in self.controllers.values()))

    def test_a_node_ball_replaced_during_another_read_uses_a_fresh_snapshot(self):
        self.add_node(7, [dict(itemID=4, linkStatus="online")])
        self.overlay.activate()
        self.refresh_once()
        self.reads.clear()

        def replace_earlier_ball():
            if len(self.reads) == 2:
                self.balls[self.reads[0]] = object()

        self.during_read = replace_earlier_ball
        self.refresh_once()
        self.assertEqual({source for source, _ in self.endpoints()}, {self.balls[self.reads[1]]})

        self.during_read = None
        self.refresh_once()
        self.assertEqual({source for source, _ in self.endpoints()}, {self.balls[1], self.balls[7]})

    def test_native_status_survives_and_refresh_failure_clears_topology(self):
        controller = self.controllers[BallKey(2)]
        original = controller.status = BracketStatus("Operational status", color="blue", blink=True)
        self.overlay.activate()
        self.refresh_once()
        self.assertEqual(controller.status, BracketStatus("Operational status · Online Link", color="blue", blink=True))
        self.failed_nodes.add(self.node_id)
        with self.assertLogs(adapter._link_log, "DEBUG"):
            self.refresh_once()
        self.assertIs(controller.status, original)
        self.assertEqual(self.connectors(), [])
        self.failed_nodes.clear()
        self.refresh_once()
        replacement = controller.status = BracketStatus("Updated native status")
        self.overlay.deactivate()
        self.assertIs(controller.status, replacement)
        self.assertEqual(self.scene.uiObjects, [])

    def test_scope_change_during_rpc_discards_the_late_snapshot(self):
        self.overlay.activate()
        self.refresh_once()
        self.assertEqual(len(self.connectors()), 2)

        def change_system():
            self.session.solarsystemid2 = 124
            self.overlay.OnSessionChanged(False, self.session, {"solarsystemid2": (123, 124)})

        self.during_read = change_system
        self.refresh_once()
        self.assertEqual(len(self.tasks), 2)
        self.assertEqual(self.overlay.stock_calls, ["activate", "session"])
        self.assertEqual(self.scene.uiObjects, [])
        self.assertTrue(all(controller.status is None for controller in self.controllers.values()))

    def test_another_owner_never_requests_topology(self):
        self.node.ownerID = 8
        self.overlay.activate()
        self.refresh_once()
        self.assertEqual(self.reads, [])
        self.assertEqual(self.connectors(), [])
        self.assertEqual(self.overlay.stock_calls, ["activate"])


if __name__ == "__main__":
    unittest.main()
