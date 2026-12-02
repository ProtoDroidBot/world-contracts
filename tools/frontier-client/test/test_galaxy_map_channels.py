"""Exercise the native galaxy assembly channel adapter without client startup."""

import builtins
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import galaxy_map_channels_adapter as adapter


COUNTS = dict(node=dict(online=1, offline=0, unknown=0), assembly=dict(online=0, offline=1, unknown=2))
PARSED_COUNTS = (1, 0, 0, 0, 1, 2)
OBSERVED = 1735689600000


class MarkerHandler:
    def __init__(self):
        self.markers = {(7, 1): SimpleNamespace(markerID=(7, 1))}

    def GetMarkerByID(self, marker_id):
        return self.markers.get(marker_id)

    def GetMarkersByType(self, marker_type):
        return [marker for key, marker in self.markers.items() if key[0] == marker_type]

    def AddSolarSystemBasedMarker(self, marker_id, _marker_class, **attributes):
        if marker_id[1] == 5:
            raise ValueError("bad marker")
        self.markers[marker_id] = SimpleNamespace(markerID=marker_id, **attributes)

    def RemoveMarker(self, marker_id):
        self.markers.pop(marker_id, None)


class LineSet:
    def __init__(self):
        self.lineEffect = SimpleNamespace(parameters=[])
        self.geometry = []

    def AddStraightLine(self, start, _color, end, _end_color, _width):
        self.geometry.append((start, end))

    def SubmitChanges(self):
        pass


class GalaxyMapChannelTests(unittest.TestCase):
    def test_pages_deduplicate_rows_and_leave_malformed_rows_out(self):
        good_system = dict(systemID=1, counts=COUNTS, lastObservedAtMs=OBSERVED)
        bad_system = dict(systemID=2, counts=dict(node={}))
        route = dict(id="visible", kind="gate", status="active", sourceSystemID=1,
                     destinationSystemID=2, lastObservedAtMs=OBSERVED)
        invalid_route = dict(route, id="invalid", destinationSystemID="2")
        source_only = dict(route, id="redacted", destinationSystemID=None, lastObservedAtMs="invalid")
        pages = {
            None: dict(systems=[good_system, bad_system], links=[route, invalid_route], nextCursor="next"),
            "next": dict(systems=[good_system], links=[source_only], nextCursor=None),
        }
        systems, links = adapter._read_galaxy_channel(pages.__getitem__, lambda: True)
        self.assertEqual(systems, {1: (PARSED_COUNTS, OBSERVED)})
        self.assertEqual(links, {"visible": ("gate", "active", 1, 2, OBSERVED),
                                 "redacted": ("gate", "active", 1, None, None)})
        self.assertEqual(adapter._galaxy_observed_label(OBSERVED), "Last observed 2025-01-01 00:00 UTC")
        with self.assertRaisesRegex(ValueError, "continuation"):
            adapter._read_galaxy_channel(lambda _: pages[None], lambda: True)

    def test_discard_page_from_a_previous_character(self):
        channel, view, tasks = self.make_channel()
        session = SimpleNamespace(userid=7, charid=11)

        def fetch(*args):
            self.assertEqual(args, ("galaxy", "owned", None, None))
            session.charid = 12
            return dict(systems=[dict(systemID=1, counts=COUNTS)], links=[], nextCursor=None)

        remote = SimpleNamespace(RemoteSvc=lambda _: SimpleNamespace(GetAssemblyMapChannel=fetch))
        with patch.object(builtins, "session", session, create=True), patch.object(builtins, "sm", remote, create=True):
            channel.restart()
            target, args = tasks.pop()
            target(*args)
        self.assertIsNone(channel._snapshot)
        self.assertEqual(set(view.markersHandler.markers), {(7, 1)})
        self.assertFalse(view.mapRoot.children)

    def test_overlay_uses_native_visibility_and_restores_stock_on_failure(self):
        channel, view, _ = self.make_channel()
        snapshot = (
            {system_id: (PARSED_COUNTS, None) for system_id in (1, 2, 3, 4, 5)},
            {"gate": ("gate", "active", 1, 2, None), "hidden": ("catapult", "active", 1, 3, None),
             "no_position": ("gate", "active", 2, 4, None), "redacted": ("catapult", "unknown", 2, None, None)},
        )
        channel._snapshot = snapshot
        channel._snapshot_scope = channel._scope()
        channel.render()
        markers = view.markersHandler.markers
        self.assertEqual(set(markers), {(7, 1, "evejsAssemblyChannel"), (7, 2, "evejsAssemblyChannel")})
        self.assertEqual(markers[(7, 1, "evejsAssemblyChannel")].route_hints,
                         ("Smart Gate · Available", "Catapult · Destination unknown"))
        self.assertEqual(len(view.mapRoot.children), 1)
        self.assertEqual(len(view.mapRoot.children[0].geometry), 5)
        self.assertTrue(channel.stock_suppressed)

        channel._snapshot = None
        channel.render()
        self.assertEqual(set(markers), {(7, 1)})
        self.assertFalse(view.mapRoot.children)
        self.assertFalse(channel.stock_suppressed)

    def test_catapult_has_one_arrow_and_inactive_shaft_is_segmented(self):
        source, target = (0.0, 0.0, 0.0), (20.0, 0.0, 0.0)
        active = list(adapter._galaxy_route_lines(source, target, "catapult", "active"))
        self.assertEqual([segment[0][0] for segment in active], [0.0, 15.0, 15.0])
        self.assertEqual(len(list(adapter._galaxy_route_lines(source, target, "catapult", "inactive"))), 8)
        self.assertEqual(len(list(adapter._galaxy_route_lines(source, target, "catapult", "inactive", True))), 14)

    def test_handoff_selects_matching_channel_and_only_focuses_a_fresh_route(self):
        channel, view, tasks = self.make_channel()
        session = SimpleNamespace(userid=7, charid=11)
        focus = []
        selected = []
        before = ({1: (PARSED_COUNTS, None)}, {"route": ("gate", "active", 1, 2, None)})
        channel._snapshot = before
        channel._combo = SimpleNamespace(SelectItemByValue=lambda value, **_: selected.append(value))
        view.FocusCameraOnMultipleSystems = lambda systems, **_: focus.append(systems) or True

        def fetch(*args):
            self.assertEqual(args, ("galaxy", "tribe", None, None))
            route = dict(id="route", kind="gate", status="active", sourceSystemID=1, destinationSystemID=2)
            return dict(systems=[dict(systemID=1, counts=COUNTS)], links=[route], nextCursor=None)

        def sleep(_seconds):
            session.charid = 99

        channel.native["uthread2"].sleep = sleep
        remote = SimpleNamespace(RemoteSvc=lambda _: SimpleNamespace(GetAssemblyMapChannel=fetch))
        with patch.object(builtins, "session", session, create=True), patch.object(builtins, "sm", remote, create=True):
            self.assertTrue(channel.focus_route("tribe", "route", "gate", 2, 1, (7, 11)))
            self.assertIsNone(channel._snapshot)
            self.assertFalse(focus)
            task, args = tasks.pop()
            task(*args)

        self.assertEqual(selected, ["tribe"])
        self.assertEqual(focus, [(2, 1)])
        self.assertEqual(channel._route_message, "Showing Smart Gate route")

    def test_handoff_refuses_hidden_and_retargeted_destinations(self):
        channel, view, _ = self.make_channel()
        with patch.object(builtins, "session", SimpleNamespace(userid=7, charid=11), create=True):
            channel._combo = SimpleNamespace(SelectItemByValue=lambda *_args, **_options: None)
            view.FocusCameraOnMultipleSystems = lambda *_args, **_options: self.fail("Focused an unauthorized route")
            self.assertTrue(channel.focus_route("owned", "route", "catapult", 1, 2, (7, 11)))
            channel._snapshot_scope = channel._scope()
            channel._snapshot = ({}, {"route": ("catapult", "active", 1, 3, None)})
            channel.render()
            self.assertIsNone(channel._pending_route)
            self.assertEqual(channel._route_message, "Assembly route unavailable")
            self.assertFalse(view.mapRoot.children)

            self.assertTrue(channel.focus_route("owned", "route", "catapult", 1, 3, (7, 11)))
            channel._snapshot_scope = channel._scope()
            channel._snapshot = ({}, {"route": ("catapult", "active", 1, 3, None)})
            channel.render()
            self.assertIsNotNone(channel._pending_route)
            self.assertEqual(channel._route_message, "Waiting for route positions…")
            self.assertFalse(view.mapRoot.children)

    def test_tribe_notice_and_membership_change_clear_the_discovery_scope(self):
        channel, view, tasks = self.make_channel()
        session = SimpleNamespace(userid=7, charid=11)
        notices = []
        channel._tribe_notify_manager = SimpleNamespace(UnregisterForNotifyEvent=lambda *args: notices.append(args))
        channel._tribe_notify_events = list(adapter._GALAXY_TRIBE_EVENTS)
        stock_calls = []
        channel.native["MapView"] = SimpleNamespace(
            ApplyAttributes=lambda *_: None, Close=lambda *_: None, LayoutChangeCompleted=lambda *_: None,
            RefreshOwnBaseMarkers=lambda *_: None,
            OnSessionChanged=lambda *_: stock_calls.append(channel._snapshot),
        )
        adapter._evejs_install_galaxy_map_channels(channel.native)
        view._evejs_galaxy_channel = channel
        live = ({1: (PARSED_COUNTS, OBSERVED)}, {})

        with patch.object(builtins, "session", session, create=True):
            channel._snapshot = live
            channel.OnAssemblyMapTribeChanged()
            self.assertIs(channel._snapshot, live)
            self.assertFalse(tasks)

            channel._channel = "discoveries"
            channel._snapshot_scope = channel._scope()
            channel.render()
            self.assertIn((7, 1, "evejsAssemblyChannel"), view.markersHandler.markers)
            channel.OnAssemblyMapTribeChanged()
            self.assertIsNone(channel._snapshot)
            self.assertEqual(set(view.markersHandler.markers), {(7, 1)})
            self.assertEqual(len(tasks), 1)

            channel._snapshot = live
            channel.native["MapView"].OnSessionChanged(view, False, session, {"corpid": (1, 2)})
            self.assertEqual(stock_calls, [None])
            self.assertEqual(len(tasks), 2)

        channel.close()
        self.assertEqual(notices, [(channel, "OnAssemblyMapTribeChanged"), (channel, "OnCorporationMemberChanged")])

    def make_channel(self):
        handler = MarkerHandler()
        catalog = {system: SimpleNamespace(position=(system * 10.0, 0.0, 0.0)) for system in (1, 2, 3, 5)}
        tasks = []

        def restore_stock():
            handler.markers[(7, 1)] = SimpleNamespace(markerID=(7, 1))

        view = SimpleNamespace(
            destroyed=False, markersHandler=handler, mapRoot=SimpleNamespace(children=[]),
            layoutHandler=SimpleNamespace(GetNodeBySolarSystemID=catalog.get), distanceRangeLines=None,
            RefreshOwnBaseMarkers=restore_stock,
        )
        native = dict(
            mapViewData=SimpleNamespace(GetEpoch=lambda: SimpleNamespace(has_system=lambda system: system != 3)),
            mapViewConst=SimpleNamespace(MARKERID_OWN_BASE=7),
            mapViewUtil=SimpleNamespace(CreateLineSet=lambda *, pickEnabled: LineSet()), LINE_EFFECT="line effect",
            uthread2=SimpleNamespace(start_tasklet=lambda target, *args: tasks.append((target, args))),
        )
        channel = adapter._GalaxyAssemblyChannel(view, native)
        channel._channel = "owned"
        channel._marker_class = object
        return channel, view, tasks


if __name__ == "__main__":
    unittest.main()
