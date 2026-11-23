import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import creation_preset_scene_3712181_adapter as adapter


COLORS = {
    "added": (0.46, 0.90, 0.54, 1.0),
    "removed": (1.0, 0.47, 0.47, 1.0),
    "modified": (1.0, 0.82, 0.29, 1.0),
}


class EffectChildren(list):
    def removeAt(self, index):
        del self[index]


def endpoint(part, position, rotation=(0, 0, 0), *, kind="interior"):
    return {
        "partID": part,
        "kind": kind,
        "position": dict(zip("xyz", position)),
        "rotation": dict(zip("xyzw", rotation)),
    }


def change(action, type_id, before=None, after=None):
    return {"action": action, "typeID": type_id, "before": before, "after": after}


class CreationPresetSceneTests(unittest.TestCase):
    def setUp(self):
        class NativeScene:
            def __init__(self, parent):
                self.parent = parent
                self.destroyed = False
                self._module_boxes = {"native-pick-map": object()}
                self._drawn = [
                    SimpleNamespace(
                        part_id=part_id,
                        cell_origin=(10.0, 20.0, 30.0),
                        overlay_root=SimpleNamespace(effectChildren=EffectChildren()),
                    )
                    for part_id in (0, 2, 4)
                ]

            def _redraw_overlay(self):
                for drawn in self._drawn:
                    children = drawn.overlay_root.effectChildren
                    if children:
                        children.removeAt(-1)
                    children.append(SimpleNamespace(name="native"))
                return "native redraw result"

        self.native_scene = NativeScene
        self.bounds_calls = []
        self.box_calls = []

        def group(name, center):
            return SimpleNamespace(name=name, center=center, objects=[])

        def painted_box(name, center, size, color, fill_alpha, edge_alpha):
            if center[0] == 99:
                raise RuntimeError("failed to create one overlay")
            return SimpleNamespace(
                name=name, center=center, size=size, color=color,
                fill_alpha=fill_alpha, edge_alpha=edge_alpha,
            )

        def placed_box(type_id, anchor, rotation):
            self.box_calls.append((type_id, anchor, rotation))
            return None if type_id == 17 else (anchor, (1, 2, 3))

        def box_bounds(low, size, origin):
            self.bounds_calls.append((low, size, origin))
            center = tuple(offset + value for offset, value in zip(origin, low))
            return center, tuple(length * 4.0 for length in size)

        names = ["frontier", "frontier.creation", "frontier.creation.client",
                 "frontier.creation.client.cells", "frontier.creation.client.scene",
                 "frontier.creation.client.scene.view", "frontier.creation.common",
                 "frontier.creation.common.model"]
        modules = {name: ModuleType(name) for name in names}
        modules["frontier.creation.client.cells"].placed_box = placed_box
        modules["frontier.creation.client.cells"].box_bounds = box_bounds
        modules["frontier.creation.client.scene"].overlay = SimpleNamespace(
            _container=group, _painted_box=painted_box, EXTERIOR_BOX_METRES=5.0,
        )
        modules["frontier.creation.client.scene.view"].CreationSceneView = NativeScene
        modules["frontier.creation.common.model"].Rotation = lambda *axes: axes
        self.native_modules = patch.dict(sys.modules, modules)
        self.native_modules.start()
        self.addCleanup(self.native_modules.stop)
        self.view = SimpleNamespace(_part_scene=None)

    def attach_scene(self):
        scene = self.native_scene(self.view)
        scene._redraw_overlay()
        self.view._part_scene = scene
        return scene

    def marks(self, scene):
        return {
            drawn.part_id: [node for group in drawn.overlay_root.effectChildren
                            if group.name != "native" for node in group.objects]
            for drawn in scene._drawn
        }

    def test_uses_the_right_endpoint_and_coordinate_frame_for_each_color(self):
        scene = self.attach_scene()
        pick_map = scene._module_boxes
        renderer = adapter._evejs_make_3712181_creation_preset_highlights(self.view, COLORS)
        renderer.render([
            change("added", 8, after=endpoint(0, (1, 2, 3), (90, 0, 270))),
            change("removed", 9, before=endpoint(2, (0.5, -3.0, 4.25), kind="exterior")),
            change("modified", 10, before=endpoint(2, (1, 3, 4)),
                   after=endpoint(4, (-6, 8, 5), (0, 90, 90))),
        ])
        marks = self.marks(scene)
        self.assertEqual(self.box_calls, [(8, (1, 2, 3), (90, 0, 270)),
                                          (10, (-6, 8, 5), (0, 90, 90))])
        self.assertEqual(self.bounds_calls[0], ((1, 2, 3), (1, 2, 3), (10, 20, 30)))
        for part, action, center in (
            (0, "added", (11, 22, 33)), (2, "removed", (0.5, -3.0, 4.25)),
            (4, "modified", (4, 28, 35)),
        ):
            [node] = marks[part]
            self.assertEqual(node.color, COLORS[action])
            self.assertEqual(node.center, center)
            self.assertEqual((node.fill_alpha, node.edge_alpha), (0.0, 1.0))
        self.assertIs(scene._module_boxes, pick_map)
        self.assertEqual(scene._module_boxes.keys(), {"native-pick-map"})

    def test_survives_async_scene_creation_and_redraw_then_clears_only_own_marks(self):
        renderer = adapter._evejs_make_3712181_creation_preset_highlights(self.view, COLORS)
        renderer.render([change("added", 8, after=endpoint(0, (1, 2, 3)))])
        scene = self.attach_scene()
        self.assertEqual(len(self.marks(scene)[0]), 1)
        first_node = self.marks(scene)[0][0]
        self.assertEqual(scene._redraw_overlay(), "native redraw result")
        self.assertEqual(len(self.marks(scene)[0]), 1)
        self.assertIs(self.marks(scene)[0][0], first_node)
        self.assertEqual(len(self.box_calls), 1)

        renderer.clear()
        self.assertEqual(self.marks(scene)[0], [])
        self.assertEqual([child.name for child in scene._drawn[0].overlay_root.effectChildren], ["native"])
        scene._redraw_overlay()
        self.assertEqual(self.marks(scene)[0], [])
        renderer.close()
        self.assertFalse(hasattr(self.view, "_evejs_3712181_preset_highlights"))

    def test_one_bad_marker_does_not_hide_replacement_or_other_scenes(self):
        scene = self.attach_scene()
        renderer = adapter._evejs_make_3712181_creation_preset_highlights(self.view, COLORS)
        slot = endpoint(2, (1, 2, 3), kind="exterior")
        with self.assertLogs(adapter._EVEJS_PRESET_SCENE_LOG, level="ERROR"):
            renderer.render([
                change("unknown", 9),
                change("added", 17, after=endpoint(0, (1, 2, 3))),
                change("added", 9, after=endpoint(2, (99, 0, 0), kind="exterior")),
                change("removed", 9, before=slot),
                change("added", 9, after=slot),
            ])
        removed, added = self.marks(scene)[2]
        self.assertEqual(removed.center, added.center)
        self.assertLess(removed.size[0], added.size[0])
        self.assertEqual(self.marks(scene)[0], [])

        other_scene = self.native_scene(SimpleNamespace())
        other_scene._redraw_overlay()
        self.assertEqual(self.marks(other_scene), {0: [], 2: [], 4: []})


if __name__ == "__main__":
    unittest.main()
