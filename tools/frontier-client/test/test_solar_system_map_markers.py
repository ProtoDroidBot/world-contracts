"""Exercise the System View overlay with the native renderer interfaces stubbed."""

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
        self.projectBracket = SimpleNamespace()
        if isinstance(fields.get("parent"), Widget):
            fields["parent"].widgets.append(self)

    def Close(self):
        self.destroyed = True
        for child in self.widgets:
            child.Close()


class NativeBracketSource:
    active = True
    _system_id = SYSTEM

    def __init__(self):
        self._assembly_ids = {int(NODE_ID)}
        self._published_assembly_ids = {int(ASSEMBLY_ID), 123}
        self._structure_ids = {200}
        self.refreshes = 0

    def _clear_assemblies(self):
        self._assembly_ids.clear()

    def _on_removed(self, _key):
        pass

    def _load_assemblies(self):
        self._assembly_ids.add(int(NODE_ID))

    def _reload_assemblies(self):
        self.refreshes += 1
        self._clear_assemblies()
        self._load_assemblies()

    def _fetch_published_assembly_ids(self):
        return {int(ASSEMBLY_ID), 123}

    def _remove_published_assembly(self, item_id):
        self._published_assembly_ids.remove(item_id)

    def _reload_published_assemblies(self):
        self._published_assembly_ids = self._fetch_published_assembly_ids()

    def _fetch_structure_ids(self):
        possible = {int(ASSEMBLY_ID), 200}
        return possible - self._published_assembly_ids

    def _remove_structure(self, item_id):
        self._structure_ids.remove(item_id)

    def _reload_structures(self):
        self._structure_ids = self._fetch_structure_ids()


class SolarSystemMapMarkerTests(unittest.TestCase):
    def setUp(self):
        self.stock = NativeBracketSource()
        self.scene = SimpleNamespace(objects=SceneObjects())
        self.controller = SimpleNamespace(_system_id=SYSTEM, _suspended=False, trinity_scene=self.scene, scale=SCALE)
        self.state = SimpleNamespace(active=True, _system_scene_controller=self.controller,
                                     _bracket_state=SimpleNamespace(_system_view_bracket_source=self.stock))
        self.tasks = []
        self.overlay = adapter._SolarSceneOverlay(Widget(), self.state,
                                                  lambda callback, *args: self.tasks.append((callback, args)))
        self.enterContext(patch.dict(sys.modules, {
            "carbonui": SimpleNamespace(Align=SimpleNamespace(TOALL="all", CENTER="center", CENTERLEFT="label"),
                                         uiconst=SimpleNamespace(UI_DISABLED="disabled")),
            "carbonui.primitives.container": SimpleNamespace(Container=Widget),
            "carbonui.primitives.bracket": SimpleNamespace(Bracket=Widget),
            "carbonui.primitives.sprite": SimpleNamespace(Sprite=Widget),
            "eve.client.script.ui.control.eveLabel": SimpleNamespace(EveLabelSmall=Widget),
            "brackets.client": SimpleNamespace(get_icon_texture=lambda _type_id: "type.png"),
            "trinity": SimpleNamespace(Load=lambda _path: LineSet()),
            "frontier.hud.bracket.system_view.key": SimpleNamespace(SystemViewAssemblyKey=SimpleNamespace),
        }))

    def run_tasks(self):
        for task, args in self.tasks:
            task(*args)
        self.tasks.clear()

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
                "historical": link(destination="33", lastObservedAtMs=100)}
        self.assertEqual(adapter._solar_local_links(rows, positions, SYSTEM),
                         (((0, 0, 0), (4, 5, 6), True, False), ((0, 0, 0), (10, 10, 10), False, True)))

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
        self.assertEqual(self.stock._assembly_ids, set())
        self.assertEqual(self.stock._published_assembly_ids, {123})
        self.assertEqual(self.stock._fetch_structure_ids(), {200})

        self.overlay.render(SCOPE, assets, rows)
        self.assertIs(self.scene.objects[0], first_line)
        self.assertIs(self.overlay._markers[NODE_ID][0], marker)
        self.controller.trinity_scene = SimpleNamespace(objects=SceneObjects())
        self.overlay.sync()
        self.assertEqual(self.scene.objects, [])
        self.assertTrue(marker.destroyed)
        self.assertEqual(len(self.controller.trinity_scene.objects), 1)
        self.run_tasks()
        self.assertEqual(self.stock.refreshes, 0)

        self.overlay.clear()
        self.run_tasks()
        self.assertEqual(self.controller.trinity_scene.objects, [])
        self.assertEqual(self.stock._assembly_ids, {int(NODE_ID)})
        self.assertEqual(self.stock._published_assembly_ids, {int(ASSEMBLY_ID), 123})
        self.assertEqual(self.stock._structure_ids, {200})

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
        self.assertEqual(self.stock._assembly_ids, {int(NODE_ID)})
        self.assertEqual(self.stock._published_assembly_ids, {123})
        self.controller._suspended = True
        self.overlay.sync()
        self.run_tasks()
        self.assertEqual(self.overlay._markers, {})
        self.assertEqual(self.stock._assembly_ids, {int(NODE_ID)})


if __name__ == "__main__":
    unittest.main()
