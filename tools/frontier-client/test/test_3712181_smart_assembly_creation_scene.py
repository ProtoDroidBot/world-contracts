"""Exercise the assembly adapter at the native Creation scene boundary."""

from dataclasses import dataclass
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_3712181_smart_assembly_fitting import (
    ASSEMBLY_ID, ASSEMBLY_TYPE, CARGO_ID, FITTED_ID, PART_TYPE, PRINTER_TYPE, SHIP_ID,
    Remote, _SmartAssemblyFitting3712181, item, snapshot,
)
from smart_assembly_creation_scene_3712181_adapter import _SmartAssemblyCreationScene3712181


ORIGIN = (-4, -25, 18)


@dataclass(frozen=True)
class Rotation:
    x: int = 0
    y: int = 0
    z: int = 0


class CellPosition(Rotation):
    def as_tuple(self):
        return self.x, self.y, self.z


@dataclass(frozen=True)
class ArmedModule:
    type_id: int
    item_id: int
    location_id: int | None = None
    flag_id: int | None = None
    installed_item_id: int | None = None
    rotation: Rotation = Rotation()
    source_item_id: int | None = None


@dataclass(frozen=True)
class Ghost:
    part_id: int
    type_id: int
    anchor: tuple
    cells: frozenset
    rotation: Rotation
    fits: bool
    snapped: bool = False


class NativeController:
    def __init__(self, _creation_source):
        self._focused_part_id = None
        self._active_level = 0
        self._armed = None
        self._ghost = None

    @property
    def active_level(self):
        return self._active_level

    @property
    def armed(self):
        return self._armed

    @property
    def ghost(self):
        return self._ghost

    def arm(self, module):
        self._armed = module

    def disarm(self):
        self._armed = None
        self._ghost = None

    def focus(self, part_id, level=None):
        self._focused_part_id = part_id
        self._active_level = 0 if level is None else level

    def set_part_view(self, view):
        self.part_view = view

    def on_ghost_changed(self, _controller):
        pass


class WidgetController:
    def __init__(self, **values):
        self.__dict__.update(values)

    def click(self):
        self.handler_click(self)


class NativeScene:
    def __init__(self, part_controllers, **attributes):
        self.__dict__.update(attributes)
        self.destroyed = False
        self._draw_generation = 0
        self._drawn = []
        self.framed_part = None
        self._scene_container = SimpleNamespace(scene=object(), AddToScene=lambda *_args, **_kwargs: None)
        self.draw(part_controllers)

    @property
    def scene_container(self):
        return self._scene_container

    def _watch_parts(self, _parts):
        pass

    def _apply_part_visibility(self):
        pass

    def _frame_camera(self):
        pass

    def _frame_focused_part(self):
        self.framed_part = self._drawn[0].part_id

    def _redraw_overlay(self):
        pass

    def Close(self):
        self.destroyed = True


class SmartAssemblyCreationSceneTests(unittest.TestCase):
    def setUp(self):
        data = snapshot(fitted=True)
        data["relocation_revision"] = 0
        part = data["part_definitions"][str(PART_TYPE)]
        part.update(cell_origin=ORIGIN, preview_model={"graphic_id": PART_TYPE, "mesh_sha256": "a" * 64})
        self.remote = Remote(data)
        self.model = _SmartAssemblyFitting3712181(ASSEMBLY_ID, ASSEMBLY_TYPE, self.remote,
                                                  lambda: (SHIP_ID, 5, (item(CARGO_ID),)))
        self.model.refresh()
        self.drawn_types = []
        self.picked_items = []
        self.cancelled = []
        self.render_asset_available = True
        self.enterContext(patch.dict(sys.modules, self.native_modules()))

    def native_modules(self):
        def load_model(type_id):
            self.drawn_types.append(type_id)
            if self.render_asset_available:
                return SimpleNamespace(FreezeHighDetailMesh=lambda: None)

        scene_view = SimpleNamespace(
            CreationSceneView=NativeScene, build_part_model=load_model, place_model=lambda *_args: None,
            _DrawnPart=SimpleNamespace, HullShell=lambda *_args: object(),
            overlay=SimpleNamespace(part_root=lambda *_args: SimpleNamespace(effectChildren=[])),
            evetypes=SimpleNamespace(GetGraphicID=lambda _type_id: PART_TYPE),
        )
        return {
            "carbonui.uiconst": SimpleNamespace(TOALL="TOALL"),
            "frontier.creation.client.cells": SimpleNamespace(
                placed_box=lambda *_args: ((0, 0, 0), (3, 1, 3))),
            "frontier.creation.client.scene": SimpleNamespace(view=scene_view),
            "frontier.creation.client.scene.controller": SimpleNamespace(
                ArmedModule=ArmedModule, Ghost=Ghost,
                PartView=SimpleNamespace(INTERIOR="interior", EXTERIOR="exterior"), SceneController=NativeController),
            "frontier.creation.client.scene.steering": SimpleNamespace(reach_of=lambda *_args: object()),
            "frontier.creation.common.model": SimpleNamespace(
                CellPosition=CellPosition,
                InteriorPlacement=lambda part_id, position, rotation: SimpleNamespace(
                    part_id=part_id, position=position, rotation=rotation),
                Quaternion=lambda *values: values,
                Rotation=Rotation),
            "frontier.creation.client.management.part.controller": SimpleNamespace(PartController=WidgetController),
            "frontier.creation.client.management.module.controller": SimpleNamespace(ModuleController=WidgetController),
            "frontier.creation.client.management.module_interaction": SimpleNamespace(
                ModuleInteractionStore=lambda: SimpleNamespace(get=lambda *_args: SimpleNamespace(hovered=False))),
        }

    def open_scene(self):
        return _SmartAssemblyCreationScene3712181(
            object(), self.model, self.picked_items.append, self.model.stage, lambda: self.cancelled.append(True),
        )

    def test_picks_and_stages_on_assembly_without_using_it_as_inventory(self):
        scene = self.open_scene()
        view = scene.view
        drawn, = view._drawn
        self.assertEqual(self.drawn_types, [ASSEMBLY_TYPE])
        self.assertEqual(drawn.cell_origin, ORIGIN)
        self.assertEqual(view.framed_part, 0)
        fitted, = drawn.controller.modules
        fitted.click()
        self.assertEqual(self.picked_items, [FITTED_ID])

        scene.update(CARGO_ID, (0, 0, 0), (0, 0, 0))
        view.scene_controller._ghost = Ghost(0, PRINTER_TYPE, (1, 0, 0), frozenset(), Rotation(0, 0, 90), True)
        view.handler_confirm()
        self.assertEqual(self.remote.calls, [("get", ASSEMBLY_ID)])
        self.model.commit()
        _, target_id, [operation], *revisions = self.remote.calls[1]
        self.assertEqual((target_id, operation["sourceLocationID"], operation["sourceFlagID"]), (ASSEMBLY_ID, SHIP_ID, 5))
        self.assertEqual(operation["position"], {"x": 1, "y": 0, "z": 0})
        self.assertEqual(operation["rotation"], {"x": 0, "y": 0, "z": 90})
        self.assertEqual(revisions, [4, 0])

    def test_late_scene_confirm_and_module_click_are_ignored_after_close(self):
        scene = self.open_scene()
        view = scene.view
        fitted, = view._drawn[0].controller.modules
        scene.update(CARGO_ID, (0, 0, 0), (0, 0, 0))
        view.scene_controller._ghost = Ghost(0, PRINTER_TYPE, (0, 0, 0), frozenset(), Rotation(), True)
        scene.close()
        fitted.click()
        view.handler_confirm()
        self.assertTrue(view.destroyed)
        self.assertEqual(self.picked_items, [])
        self.assertFalse(self.model.draft)

    def test_scene_reflects_draft_add_and_removal_without_reloading_the_model(self):
        scene = self.open_scene()
        drawn, = scene.view._drawn
        position, rotation = (0, 0, 0), (0, 0, 0)
        self.model.stage(CARGO_ID, position, rotation)
        self.model.remove(FITTED_ID)
        scene.update(None, position, rotation)
        self.assertEqual({module.item_id for module in drawn.controller.modules}, {CARGO_ID})

        self.model.discard()
        scene.update(None, position, rotation)
        self.assertEqual({module.item_id for module in drawn.controller.modules}, {FITTED_ID})
        self.assertEqual(self.drawn_types, [ASSEMBLY_TYPE])

    def test_relocation_generation_rejects_confirm_from_previous_position(self):
        scene = self.open_scene()
        scene.update(CARGO_ID, (0, 0, 0), (0, 0, 0))
        scene.view.scene_controller._ghost = Ghost(0, PRINTER_TYPE, (0, 0, 0), frozenset(), Rotation(), True)
        self.assertTrue(self.model.observe_relocation("unanchoring", 1))
        self.assertTrue(self.model.observe_relocation("anchored", 2))
        self.remote.snapshot["relocation_revision"] = 2
        self.assertTrue(self.model.refresh())

        scene.view.handler_confirm()
        self.assertFalse(self.model.draft)

    def test_unavailable_native_model_leaves_fitting_actions_usable(self):
        self.render_asset_available = False
        with self.assertRaises(ValueError):
            self.open_scene()
        self.assertEqual(self.drawn_types, [ASSEMBLY_TYPE])

        self.model.stage(CARGO_ID, (0, 0, 0), (0, 0, 0))
        self.assertEqual(self.model.draft[CARGO_ID]["op"], "add")

    def test_cancelling_held_placement_preserves_draft(self):
        scene = self.open_scene()
        self.model.remove(FITTED_ID)
        scene.update(CARGO_ID, (0, 0, 0), (0, 0, 0))
        self.assertIsNotNone(scene.view.scene_controller.armed)

        scene.view.handler_cancel()
        self.assertEqual(self.cancelled, [True])
        self.assertIsNone(scene.view.scene_controller.armed)
        self.assertEqual(self.model.draft, {FITTED_ID: {"op": "remove", "itemID": FITTED_ID}})


if __name__ == "__main__":
    unittest.main()
