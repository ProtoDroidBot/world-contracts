"""Exercise the System View assembly panel without the game renderer."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import solar_system_map_channels_adapter as adapter


SYSTEM = 30000012
NEIGHBOR = 30000013
NODE_ID = "9007199254740993"
ASSEMBLY_ID = "9007199254740994"


def asset(item_id=NODE_ID, category="node", status="online", context=False):
    return dict(itemID=item_id, typeID=88092, systemID=SYSTEM, category=category,
                status=status, context=context, name="Test asset")


def link(destination_system_id=SYSTEM):
    return dict(id="route-1", kind="gate", status="active", sourceSystemID=SYSTEM,
                sourceItemID=NODE_ID, destinationSystemID=destination_system_id,
                destinationItemID=ASSEMBLY_ID if destination_system_id is not None else None)


def page(assets=(), links=(), cursor=None):
    return dict(assets=list(assets), links=list(links), nextCursor=cursor)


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


class Panel:
    def __init__(self, *_args):
        self.root = SimpleNamespace(destroyed=False, display=True)
        self.rendered = []

    def render(self, *args):
        self.rendered.append(args)

    def close(self):
        self.root.destroyed = True


class SolarSystemMapChannelsTests(unittest.TestCase):
    def setUp(self):
        self.session = SimpleNamespace(userid=11, charid=17, solarsystemid2=SYSTEM)
        self.state = SimpleNamespace(active=True, system_id=SYSTEM, on_active_changed=Signal())
        self.system_changed = Signal()
        self.notifications = {}
        self.reads = []
        self.tasks = []
        self.response = page([asset()])
        self.during_read = None
        self.selections = {}
        self.manager = SimpleNamespace(
            RemoteSvc=lambda name: SimpleNamespace(GetAssemblyMapChannel=self.read),
            RegisterForNotifyEvent=lambda instance, event: self.notifications.update({event: instance}),
            UnregisterForNotifyEvent=lambda instance, event: self.notifications.pop(event),
        )
        self.panel_type = adapter._SolarMapPanel
        self.enterContext(patch.object(adapter, "_SolarMapPanel", Panel))
        self.overlay = adapter._SolarMapChannel(self.state, self.manager, lambda: self.session,
                                                self.selections, self.enqueue, lambda _: None)

    def enqueue(self, callback, *args):
        if callback.__name__ != "_watch":
            self.tasks.append((callback, args))

    def run_next(self):
        callback, args = self.tasks.pop(0)
        callback(*args)

    def read(self, view, channel, system_id, cursor):
        self.reads.append((view, channel, system_id, cursor))
        if self.during_read is not None:
            change, self.during_read = self.during_read, None
            change()
        return self.response

    def test_pages_keep_decimal_ids_and_prefer_primary_rows(self):
        additional_link = dict(link(), id="network-1", kind="network")
        assets, links, fallback, refresh = adapter._solar_channel_pages(
            lambda _channel, _system, cursor: {
                None: page([asset(context=True), asset("0"), asset("44", status=[])], [link()], "second"),
                "second": page([asset(), asset(ASSEMBLY_ID, "assembly")], [link(), additional_link]),
            }[cursor], lambda: True, "ownedActive", SYSTEM,
        )
        self.assertEqual(list(assets), [NODE_ID, ASSEMBLY_ID])
        self.assertIs(assets[NODE_ID]["context"], False)
        self.assertEqual(list(links), ["route-1", "network-1"])
        self.assertFalse(adapter._solar_can_handoff(links["network-1"]))
        self.assertEqual(fallback, {"44"})
        self.assertEqual(refresh, 15)
        with self.assertRaisesRegex(ValueError, "Invalid System View channel cursor"):
            adapter._solar_channel_pages(lambda *_args: page(cursor="repeat"), lambda: True,
                                         "ownedActive", SYSTEM)

    def test_inflight_channel_change_stops_pagination_and_personal_scope_keeps_native_visited_view(self):
        self.overlay.open(object(), self.system_changed)
        self.response = page([asset()], cursor="next")
        self.during_read = lambda: self.overlay.select("ownedInactive")
        self.run_next()
        self.assertEqual(self.reads, [("system", "ownedActive", SYSTEM, None)])
        self.assertEqual(self.overlay.panel.rendered[-1][0], "ownedInactive")
        self.assertFalse(self.overlay.panel.rendered[-1][2])

        self.state.system_id = NEIGHBOR
        self.system_changed.fire(NEIGHBOR)
        self.response = page()
        self.run_next()
        self.assertEqual(len(self.reads), 1)
        self.assertEqual(self.overlay.panel.rendered[-1][1], "Personal channels are available in your current system")
        self.overlay.select("tribeActive")
        self.run_next()
        self.assertEqual(self.reads[-1], ("system", "tribeActive", NEIGHBOR, None))
        self.assertEqual(self.selections, {(11, 17): "tribeActive"})

    def test_scope_metadata_deadlines_and_overlay_disable(self):
        response = {**page([asset()]), "serverNowMs": 1000, "nextRefreshAtMs": 1400,
                    "characterID": 17, "systemID": SYSTEM, "channel": "ownedActive"}
        for key, value in (("characterID", 18), ("systemID", NEIGHBOR), ("channel", "ownedInactive")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "active view"):
                adapter._solar_channel_pages(lambda *_: {**response, key: value},
                                             lambda: True, "ownedActive", SYSTEM, 17)
        parsed = adapter._solar_channel_pages(lambda *_: response, lambda: True, "ownedActive", SYSTEM, 17)
        self.assertEqual(parsed[-1], 0.4)
        self.overlay.open(object(), self.system_changed)
        self.response = response
        self.during_read = self.overlay.toggle
        self.run_next()
        self.assertEqual(self.overlay.panel.rendered[-1], (None, "Assembly overlay off", {}, {}))
        self.overlay.toggle()
        self.run_next()
        self.assertIn(NODE_ID, self.overlay.panel.rendered[-1][2])

    def test_suspension_drops_pending_result_and_resume_starts_new_query(self):
        self.overlay.open(object(), self.system_changed)
        self.during_read = self.overlay.pause_scene
        self.run_next()
        self.assertFalse(self.overlay.panel.rendered[-1][2])
        self.overlay.resume_scene()
        self.run_next()
        self.assertIn(NODE_ID, self.overlay.panel.rendered[-1][2])

    def test_character_change_hide_and_failure_clear_owned_rows(self):
        self.overlay.open(object(), self.system_changed)
        self.run_next()
        self.assertIn(NODE_ID, self.overlay.panel.rendered[-1][2])

        self.response = None
        self.overlay.refresh(background=True)
        self.run_next()
        self.assertEqual(self.overlay.panel.rendered[-1], (
            "ownedActive", "System View channel is unavailable", {}, {},
        ))

        self.response = page([asset()])
        self.overlay.select("ownedInactive")
        self.session.charid = 18
        self.notifications["OnSessionChanged"].OnSessionChanged(False, self.session, {"charid": (17, 18)})
        self.run_next()
        self.run_next()
        self.assertEqual(self.reads[-1][1], "ownedActive")

        self.overlay.set_hidden(True)
        self.assertFalse(self.overlay.panel.root.display)
        self.assertFalse(self.overlay.panel.rendered[-1][2])
        self.overlay.set_hidden(False)
        self.assertTrue(self.overlay.panel.root.display)
        self.during_read = self.overlay.close
        self.run_next()
        self.assertTrue(self.overlay.panel.root.destroyed)
        self.assertFalse(self.overlay.panel.rendered[-1][2])
        self.assertEqual(self.notifications, {})
        self.assertEqual(self.state.on_active_changed.callbacks, [])
        self.assertEqual(self.system_changed.callbacks, [])

    def test_counts_exclude_link_context_and_redacted_link_displays_without_arrow(self):
        panel = object.__new__(self.panel_type)
        lines = []
        selected = []
        panel._choice = SimpleNamespace(GetValue=lambda: "ownedActive",
                                        SelectItemByValue=lambda key, **_: selected.append(key))
        panel._body = SimpleNamespace(Flush=lines.clear)
        panel._line = lines.append

        def render_asset(row):
            if row["category"] == "node":
                raise RuntimeError("Optional row failed")
            lines.append(row["itemID"])

        panel._asset = render_asset
        assets = {NODE_ID: asset(status="unknown"), ASSEMBLY_ID: asset(ASSEMBLY_ID, "assembly", context=True)}
        panel.render("ownedInactive", "", assets, {"route-1": link(None)})
        self.assertEqual(lines, ["Network Nodes (1) · 1 Status unknown", "Smart Assemblies (0)", ASSEMBLY_ID,
                                 "Connections", "Smart Gate · Test asset · Destination unknown · Active"])
        self.assertEqual(selected, ["ownedInactive"])

    def test_share_requests_are_owned_and_tribe_refresh_clears_dated_rows(self):
        shares = []
        self.manager.RemoteSvc = lambda _: SimpleNamespace(
            GetAssemblyMapChannel=self.read,
            SetAssemblyMapTribeShare=lambda item, shared: shares.append((item, shared)) or {"success": True},
        )
        self.overlay.open(object(), self.system_changed)
        owned = {**asset(), "tribeShared": False}
        self.response = page([owned])
        self.run_next()
        self.overlay.set_share({**owned, "tribeShared": True})
        self.overlay.set_share(owned)
        self.overlay.set_share(owned)
        self.run_next()
        self.assertEqual(shares, [(NODE_ID, True)])
        self.run_next()

        self.overlay.select("discoveries")
        observed = {**asset(), "lastObservedAtMs": 1700000000000}
        self.response = page([observed])
        self.run_next()
        self.assertEqual(adapter._solar_observation_label(observed), "Last observed 2023-11-14 22:13 UTC")
        self.notifications["OnAssemblyMapTribeChanged"].OnAssemblyMapTribeChanged()
        self.assertEqual(self.overlay.panel.rendered[-1][2], {})

    def test_handoff_uses_the_stock_transition_and_current_disclosed_route(self):
        calls = []
        self.state._open_universe_map = lambda: calls.append("open")
        galaxy = SimpleNamespace(focus_route=lambda *args: calls.append(args) or True)
        panel = SimpleNamespace(IsMinimized=lambda: True, Maximize=lambda: calls.append("maximize"),
                                mapView=SimpleNamespace(_evejs_galaxy_channel=galaxy))
        self.enterContext(patch.dict(sys.modules, {
            "eve.client.script.ui.shared.mapView.mapViewPanel": SimpleNamespace(
                MapViewPanel=SimpleNamespace(GetIfOpen=lambda: panel)),
        }))
        self.overlay.open(object(), self.system_changed)
        route = link(NEIGHBOR)
        self.response = page([asset()], [route])
        self.run_next()

        self.overlay.show_route("ownedActive", link(None))
        self.overlay.show_route("ownedActive", link(NEIGHBOR + 1))
        self.assertFalse(calls)
        self.overlay.show_route("ownedActive", route)
        self.assertEqual(calls, ["open", "maximize", ("owned", "route-1", "gate", SYSTEM, NEIGHBOR, (11, 17))])

        self.overlay.select("ownedInactive")
        self.overlay.show_route("ownedActive", route)
        self.assertEqual(len(calls), 3)

    def test_install_preserves_stock_lifecycle_through_optional_panel_failure(self):
        stock = []

        class Layer:
            def OnOpenView(self):
                stock.append("open")

            def OnCloseView(self):
                stock.append("close")

            def _set_hide_ui_display(self, visible):
                stock.append(visible)

        service = SimpleNamespace(get_system_view_state=lambda: self.state)
        self.enterContext(patch.dict(sys.modules, {
            "frontier.hud.service": SimpleNamespace(FrontierHudService=SimpleNamespace(instance=lambda: service)),
            "frontier.hud.system_view.signals": SimpleNamespace(on_system_id_changed=self.system_changed),
            "uthread2": SimpleNamespace(start_tasklet=self.enqueue, sleep=lambda _: None),
        }))
        adapter._evejs_install_solar_system_map_channels({
            "SystemViewLayer": Layer, "sm": self.manager, "session": self.session,
        })
        layer = Layer()
        with patch.object(adapter, "_SolarMapPanel", side_effect=RuntimeError("Rendering unavailable")):
            layer.OnOpenView()
        layer.OnCloseView()
        self.assertEqual(stock, ["open", "close"])
        self.assertEqual(self.tasks, [])

        self.state.active = False
        layer.OnOpenView()
        self.assertEqual(self.tasks, [])
        self.state.active = True
        self.state.on_active_changed.fire()
        self.run_next()
        panel = layer._evejs_solar_map_channel.panel
        self.assertIn(NODE_ID, panel.rendered[-1][2])
        layer._set_hide_ui_display(False)
        self.assertFalse(panel.root.display)
        layer.OnCloseView()
        self.assertTrue(panel.root.destroyed)
        self.assertEqual(stock, ["open", "close", "open", False, "close"])


if __name__ == "__main__":
    unittest.main()
