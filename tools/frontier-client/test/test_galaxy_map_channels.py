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
        good_system = dict(systemID=1, counts=COUNTS)
        bad_system = dict(systemID=2, counts=dict(node={}))
        route = dict(id="visible", kind="gate", status="active", sourceSystemID=1, destinationSystemID=2)
        invalid_route = dict(route, id="invalid", destinationSystemID="2")
        source_only = dict(route, id="redacted", destinationSystemID=None)
        pages = {
            None: dict(systems=[good_system, bad_system], links=[route, invalid_route], nextCursor="next"),
            "next": dict(systems=[good_system], links=[source_only], nextCursor=None),
        }
        systems, links = adapter._read_galaxy_channel(pages.__getitem__, lambda: True)
        self.assertEqual(systems, {1: PARSED_COUNTS})
        self.assertEqual(links, {"visible": ("gate", "active", 1, 2), "redacted": ("gate", "active", 1, None)})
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
            {system_id: PARSED_COUNTS for system_id in (1, 2, 3, 4, 5)},
            {"gate": ("gate", "active", 1, 2), "hidden": ("catapult", "active", 1, 3),
             "no_position": ("gate", "active", 2, 4), "redacted": ("catapult", "unknown", 2, None)},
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
