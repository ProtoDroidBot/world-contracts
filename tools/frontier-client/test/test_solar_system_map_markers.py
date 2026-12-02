"""Exercise the System View overlay with the native renderer interfaces stubbed."""

from dataclasses import dataclass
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
SCALE = 0.00001
SCOPE = (11, 17, SYSTEM, "ownedActive")


def asset(item_id, *, x=500000, system_id=SYSTEM, status="online"):
    return dict(itemID=item_id, typeID=88092, systemID=system_id, category="assembly",
                status=status, position=dict(x=x, y=300000, z=-200000), name="<Test & asset>")


def link(kind="power", status="active", destination=ASSEMBLY_ID, system_id=SYSTEM, **fields):
    return dict(kind=kind, status=status, sourceSystemID=SYSTEM, sourceItemID=NODE_ID,
                destinationSystemID=system_id, destinationItemID=destination, **fields)


class SceneObjects(list):
    def fremove(self, value):
        self.remove(value)


class LineSet:
    def __init__(self):
        self.segments = []
        self.submitted = False

    def AddStraightLine(self, start, _start_color, end, _end_color, width):
        self.segments.append((start, end, width))

    def SubmitChanges(self):
        self.submitted = True


class Widget:
    def __init__(self, **fields):
        self.fields = fields
        self.widgets = []
        self.destroyed = False
        self.display = True
        self.projectBracket = SimpleNamespace()
        if isinstance(fields.get("parent"), Widget):
            fields["parent"].widgets.append(self)

    def Close(self):
        self.destroyed = True
        for child in self.widgets:
            child.Close()


@dataclass(frozen=True)
class AssetKey:
    item_id: int


class PublishedKey(AssetKey):
    pass


class StructureKey(AssetKey):
    pass


class CelestialKey(AssetKey):
    pass


class ScannerKey(AssetKey):
    pass


class NativeBracketSource:
    active = True
    _system_id = SYSTEM

    def __init__(self):
        self._session = SimpleNamespace(charid=SCOPE[1], solarsystemid2=SYSTEM)
        self.owned = type("SystemViewAssemblyKey", (AssetKey,), {})
        self.keys = [self.owned(int(NODE_ID)), PublishedKey(int(ASSEMBLY_ID)),
                     PublishedKey(123), StructureKey(200), ScannerKey(201)]
        self.added, self.removed = [], []

    def __contains__(self, key):
        return key in self.keys

    def __iter__(self):
        return iter(self.keys)

    def on_removed(self, key):
        self.removed.append(key)

    def on_added(self, key):
        self.added.append(key)


class SolarSystemMapMarkerTests(unittest.TestCase):
    def setUp(self):
        self.stock = NativeBracketSource()
        self.scene = SimpleNamespace(objects=SceneObjects())
        self.controller = SimpleNamespace(_system_id=SYSTEM, _suspended=False, trinity_scene=self.scene, scale=SCALE)
        self.state = SimpleNamespace(active=True, _system_scene_controller=self.controller,
                                     _bracket_state=SimpleNamespace(_system_view_bracket_source=self.stock))
        self.handoffs = []
        self.overlay = adapter._SolarSceneOverlay(Widget(), self.state, lambda *args: self.handoffs.append(args))
        self.enterContext(patch.dict(sys.modules, {
            "carbonui": SimpleNamespace(
                Align=SimpleNamespace(TOALL="all", TOTOP="top", TOPLEFT="top-left", TOPRIGHT="top-right",
                                      CENTER="center", CENTERLEFT="label"),
                uiconst=SimpleNamespace(UI_DISABLED="disabled", UI_PICKCHILDREN="children")),
            "carbonui.primitives.container": SimpleNamespace(Container=Widget),
            "carbonui.primitives.bracket": SimpleNamespace(Bracket=Widget),
            "carbonui.primitives.sprite": SimpleNamespace(Sprite=Widget),
            "carbonui.primitives.fill": SimpleNamespace(Fill=Widget),
            "carbonui.control.button": SimpleNamespace(Button=Widget),
            "eve.client.script.ui.control.eveLabel": SimpleNamespace(EveLabelSmall=Widget),
            "brackets.client": SimpleNamespace(get_icon_texture=lambda _type_id: "type.png"),
            "trinity": SimpleNamespace(Load=lambda _path: LineSet()),
            "frontier.hud.bracket.system_view.key": SimpleNamespace(
                SystemViewAssemblyKey=self.stock.owned, SystemViewPublishedAssemblyKey=PublishedKey,
                SystemViewStructureKey=StructureKey, ResolvedCelestialKey=CelestialKey),
        }))

    def test_projection_scales_only_authorized_finite_local_positions(self):
        assets = {
            NODE_ID: asset(NODE_ID),
            ASSEMBLY_ID: asset(ASSEMBLY_ID, x=float("inf")),
            "33": asset("33", system_id=NEIGHBOR),
            "34": asset("34", x=10**400),
            "35": asset("35", x=True),
            "36": dict(asset("36"), position=None),
        }
        [(item_id, position, row)] = list(adapter._solar_marker_rows(assets, SYSTEM, SCALE))
        self.assertEqual(item_id, NODE_ID)
        self.assertIs(row, assets[NODE_ID])
        for actual, expected in zip(position, (5.0, 3.0, -2.0)):
            self.assertAlmostEqual(actual, expected)

    def test_local_links_coalesce_and_leave_redacted_or_remote_endpoints_out(self):
        positions = {NODE_ID: (0, 0, 0), ASSEMBLY_ID: (4, 5, 6), "33": (10, 10, 10)}
        rows = {"inactive": link(status="inactive"), "active": link(kind="creation"),
                "hidden": link(kind="gate", destination=None, system_id=None),
                "remote": link(kind="gate", system_id=NEIGHBOR),
                "historical": link(destination="33", lastObservedAtMs=100),
                "directed": link(kind="production")}
        self.assertEqual(adapter._solar_local_links(rows, positions, SYSTEM),
                         (((0, 0, 0), (4, 5, 6), True, False, 0),
                          ((0, 0, 0), (10, 10, 10), False, True, 0),
                          ((0, 0, 0), (4, 5, 6), True, False, 1)))

    def test_native_projection_and_line_set_rebind_and_restore_stock(self):
        assets = {NODE_ID: asset(NODE_ID), ASSEMBLY_ID: asset(ASSEMBLY_ID, x=1000000)}
        rows = {"power": link()}
        self.overlay.render(SCOPE, assets, rows)
        marker = self.overlay._markers[NODE_ID][0]
        first_line = self.scene.objects[0]
        self.assertEqual(marker.projectBracket.trackPosition[0], 5.0)
        self.assertEqual(marker.fields["state"], "disabled")
        self.assertEqual(marker.widgets[-1].fields["text"], "&lt;Test &amp; asset&gt; · Online")
        self.assertTrue(first_line.submitted)
        self.assertIsNone(first_line.pickEffect)
        self.assertEqual(len(first_line.segments), 1)
        self.assertEqual(list(self.stock), self.stock.keys[2:])
        self.assertCountEqual(self.stock.removed, self.stock.keys[:2])

        self.overlay.render(SCOPE, assets, rows)
        self.assertIs(self.scene.objects[0], first_line)
        self.assertIs(self.overlay._markers[NODE_ID][0], marker)
        self.controller.trinity_scene = SimpleNamespace(objects=SceneObjects())
        self.overlay.sync()
        self.assertEqual(self.scene.objects, [])
        self.assertTrue(marker.destroyed)
        self.assertEqual(len(self.controller.trinity_scene.objects), 1)

        self.overlay.clear()
        self.assertEqual(self.controller.trinity_scene.objects, [])
        self.assertEqual(list(self.stock), self.stock.keys)
        self.assertEqual(len(self.stock.keys), 5)

    def test_one_failed_projection_preserves_other_rows_without_false_geometry(self):
        create = self.overlay._create_marker

        def create_marker(position, row):
            if row["itemID"] == NODE_ID:
                raise RuntimeError("native marker failed")
            return create(position, row)

        self.overlay._create_marker = create_marker
        self.overlay.render(SCOPE, {NODE_ID: asset(NODE_ID), ASSEMBLY_ID: asset(ASSEMBLY_ID)}, {"power": link()})
        self.assertEqual(list(self.overlay._markers), [ASSEMBLY_ID])
        self.assertEqual(self.scene.objects, [])
        self.assertEqual(list(self.stock), [self.stock.keys[0], *self.stock.keys[2:]])
        self.controller._suspended = True
        self.overlay.sync()
        self.assertEqual(self.overlay._markers, {})
        self.assertEqual(list(self.stock), self.stock.keys)

    def test_cluster_expands_and_route_indicator_only_hands_off_disclosed_route(self):
        callbacks = []
        self.controller._camera = SimpleNamespace(on_updated=SimpleNamespace(
            connect=callbacks.append, disconnect=callbacks.remove))
        repository = SimpleNamespace(_curve_set=object(), scale=SCALE,
                                     viewport=SimpleNamespace(left=2, top=3))
        self.state._bracket_state.get_system_view_projector_repository = lambda: repository
        self.enterContext(patch.dict(sys.modules, {
            "frontier.hud.bracket.system_view.projector": SimpleNamespace(
                SystemViewProjectedPosition=lambda *_: SimpleNamespace(in_front=True, screen_position=(100, 100))),
        }))
        assets = {NODE_ID: asset(NODE_ID), ASSEMBLY_ID: asset(ASSEMBLY_ID)}
        routes = {"remote": link(kind="catapult", system_id=NEIGHBOR, id="remote"),
                  "redacted": link(kind="gate", system_id=None, destination=None, id="redacted")}
        self.overlay.render(SCOPE, assets, routes)
        self.assertEqual(len(callbacks), 1)
        group, cluster = next(iter(self.overlay._clusters.items()))
        self.assertEqual(len(group), 2)
        self.assertFalse(cluster._evejs_members.display)
        self.assertFalse(self.overlay._markers[NODE_ID][0].display)
        self.overlay._toggle_cluster(group)
        self.assertTrue(cluster._evejs_members.display)
        self.assertTrue(self.overlay._markers[NODE_ID][0].display)
        self.assertEqual(list(self.overlay._route_widgets), ["remote"])
        widget = self.overlay._route_widgets["remote"][1]
        widget.fields["func"](*widget.fields["args"])
        self.assertEqual(self.handoffs, [("ownedActive", routes["remote"])])
        self.overlay.clear()
        self.assertFalse(callbacks)


if __name__ == "__main__":
    unittest.main()
