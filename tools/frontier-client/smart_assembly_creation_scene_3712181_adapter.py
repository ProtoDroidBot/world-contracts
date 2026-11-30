"""Attach the native Creation scene to a single Smart Assembly fitting session."""

import logging
from types import SimpleNamespace


_assembly_creation_scene_log = logging.getLogger(__name__)


def _assembly_scene_xyz(value):
    return tuple(value[axis] for axis in ("x", "y", "z"))


class _SmartAssemblyCreationScene3712181:
    def __init__(self, parent, model, select_item, stage_placement, cancel):
        from carbonui.uiconst import TOALL
        from frontier.creation.client.cells import placed_box
        from frontier.creation.client.management.module.controller import ModuleController
        from frontier.creation.client.management.module_interaction import ModuleInteractionStore
        from frontier.creation.client.management.part.controller import PartController
        from frontier.creation.client.scene import view as scene_view
        from frontier.creation.client.scene.controller import ArmedModule, Ghost, PartView, SceneController
        from frontier.creation.client.scene.steering import reach_of
        from frontier.creation.common.model import CellPosition, InteriorPlacement, Quaternion, Rotation

        geometry = model.preview_geometry
        if geometry is None or scene_view.evetypes.GetGraphicID(model.type_id) != geometry[0] or not model.cells:
            raise ValueError("Assembly graphic or fitting cells are unavailable")
        self._model = model
        self._select_item = select_item
        self._stage_placement = stage_placement
        self._cancel = cancel
        self.view = None
        self._selection = None
        self._armed_item = None
        self._generation = model.generation
        self._displayed = {}
        self._modules = {}
        self._store = ModuleInteractionStore()
        self._make_module = ModuleController
        self._make_position = CellPosition
        self._make_placement = InteriorPlacement
        self._make_rotation = Rotation
        self._make_armed = ArmedModule
        self._placed_box = placed_box

        owner = self

        class AssemblySceneController(SceneController):
            # The native ship catalog does not describe this assembly's fitting part.
            def _lowest_level(self, part_id):
                return min((cell[2] for cell in model.cells), default=0) if part_id == 0 else 0

            def _focused_reach(self):
                return reach_of(model.cells)

            def _level_cells(self):
                return frozenset(cell for cell in model.cells if cell[2] == self.active_level)

            def _held_levels(self):
                levels = sorted({cell[2] for cell in model.cells})
                box = placed_box(self.armed.type_id, (0, 0, 0), self.armed.rotation)
                height = box[1][2] if box else 1
                top = levels[-1] - height + 1
                return [level for level in levels if level <= top] or levels[:1]

            def _free_cells(self):
                blocked = set()
                for item_id, (_, position, rotation) in owner._displayed.items():
                    if item_id != owner._armed_item:
                        blocked.update(model.footprint(item_id, position, rotation))
                return frozenset(model.cells - blocked)

            def _find_parts_with_room(self):
                free = self._free_cells()
                rotation = (self.armed.rotation.x, self.armed.rotation.y, self.armed.rotation.z)
                for position in free:
                    if model.footprint(owner._armed_item, position, rotation) <= free:
                        return frozenset((0,))
                return frozenset()

            def exterior_hardpoints(self):
                return ()

            def show_placement(self, position, rotation):
                self._active_level = position[2]
                cells = frozenset(model.footprint(owner._armed_item, position, rotation))
                self._ghost = Ghost(part_id=0, type_id=self.armed.type_id, anchor=position, cells=cells,
                                    rotation=self.armed.rotation, fits=bool(cells) and cells <= self._free_cells(),
                                    snapped=False)
                self.on_ghost_changed(self)

        class AssemblySceneView(scene_view.CreationSceneView):
            def draw(self, part_controllers):
                for part in part_controllers:
                    # Render the actual deployable, using its server-pinned cell origin.
                    scene = self.scene_container
                    hull = scene_view.build_part_model(model.type_id)
                    if hull is None or scene.scene is None:
                        raise ValueError("The assembly model could not be loaded")
                    hull.FreezeHighDetailMesh()
                    scene_view.place_model(hull, "assembly_creation_hull", part.position, part.rotation)
                    hull.isPickable = True
                    overlay = scene_view.overlay.part_root("assembly_creation_overlay", part.position, part.rotation)
                    scene.AddToScene(hull, clear=False)
                    scene.AddToScene(overlay, clear=False)
                    self._drawn = [scene_view._DrawnPart(controller=part, part_id=0, cell_origin=geometry[1],
                                                        model=hull, shell=scene_view.HullShell(hull),
                                                        overlay_root=overlay, takes_modules=True, thrusters=())]
                    self._draw_generation += 1
                    self._watch_parts((part,))
                    self._apply_part_visibility()
                    self._frame_camera()
                    self._frame_focused_part()
                    self._redraw_overlay()

        part = model.snapshot["layout"]["parts"][0]
        self._part = PartController(cells=model.cells, type_id=part["type_id"], modules=(), exterior_modules=(),
                                    position=(0.0, 0.0, 0.0), rotation=Quaternion(0.0, 0.0, 0.0, 1.0))
        self._creation = SimpleNamespace(interior_placements={})
        self._controller = AssemblySceneController(lambda: self._creation)
        self._controller.focus(0)
        self._controller.set_part_view(PartView.INTERIOR)
        self.view = AssemblySceneView(parent=parent, align=TOALL, part_controllers=(), part_id_of=lambda _part: 0,
                                      scene_controller=self._controller, handler_select=self._select_part,
                                      handler_confirm=self._confirm, handler_cancel=self._cancel_placement)
        try:
            if self.view.destroyed:
                raise ValueError("The assembly fitting window was closed")
            self.view.draw((self._part,))
            if not self.view._drawn:
                raise ValueError("The assembly model could not be drawn")
            self.update(None, (0, 0, 0), (0, 0, 0))
        except Exception:
            self.close()
            raise

    @property
    def is_placing(self):
        return self._is_current() and self._armed_item is not None

    def update(self, selected_item, position, rotation):
        model = self._model
        if self.view is None or self.view.destroyed:
            return
        generation_changed = self._generation != model.generation
        self._generation = model.generation
        selection = selected_item, position, rotation
        displayed = {}
        for item_id in model.placements.keys() | model.draft.keys():
            try:
                change = model.draft.get(item_id, {})
                if change.get("op") in ("remove", "attach", "detach"):
                    continue
                placement = change or model.placements.get(item_id)
                item_type = model.item_type(item_id)
                if placement and item_type and not model.exterior_item(item_id):
                    displayed[item_id] = (item_type, _assembly_scene_xyz(placement["position"]),
                                          _assembly_scene_xyz(placement["rotation"]))
            except Exception:
                _assembly_creation_scene_log.exception("Could not display one assembly module placement")
        geometry_changed = displayed != self._displayed
        self._displayed = displayed
        self._creation.interior_placements = {
            item_id: self._make_placement(part_id=0, position=self._make_position(*point),
                                          rotation=self._make_rotation(*turn))
            for item_id, (_, point, turn) in displayed.items()
        }
        online = (model.snapshot or {}).get("module_online", {})
        modules = {}
        for item_id, (item_type, point, turn) in displayed.items():
            try:
                module = self._modules.get(item_id)
                shape = {tuple(value - origin for value, origin in zip(cell, point))
                         for cell in model.footprint(item_id, point, turn)}
                if module is None:
                    state = self._store.get(item_id)
                    module = self._make_module(cell=point, cells=shape, item_id=item_id, type_id=item_type,
                                               handler_click=lambda module: self._choose_module(module.item_id),
                                               handler_hover=lambda _module, hovered, state=state:
                                                   setattr(state, "hovered", hovered))
                    module.interaction_state = state
                module.cell = point
                module.cells = shape
                module.selected = item_id == selected_item
                module.is_online = online.get(item_id, False)
                modules[item_id] = module
            except Exception:
                _assembly_creation_scene_log.exception("Could not display one assembly fitting module")
        self._modules = modules
        self._part.modules = modules.values()
        if not model.editable:
            self._disarm()
            self._selection = None
        elif selection != self._selection or ((geometry_changed or generation_changed) and self._armed_item is not None):
            self._selection = selection
            self._arm_selection(*selection)

    def _arm_selection(self, item_id, position, rotation):
        self._disarm()
        item_type = self._model.item_type(item_id)
        turn = self._make_rotation(*rotation)
        if (item_type is None or self._model.draft.get(item_id, {}).get("op") == "remove" or
                self._model.exterior_item(item_id) or
                self._placed_box(item_type, position, turn) is None):
            return
        self._armed_item = item_id
        self._controller.focus(0)
        self._controller.arm(self._make_armed(type_id=item_type, item_id=item_id, rotation=turn,
                                             installed_item_id=item_id if item_id in self._displayed else None))
        self._controller.show_placement(position, rotation)

    def _choose_module(self, item_id):
        if not self._is_current() or item_id not in self._modules:
            return
        try:
            self._select_item(item_id)
            if (self._model.editable and self._armed_item is None and self._selection and
                    self._selection[0] == item_id):
                self._arm_selection(*self._selection)
        except Exception:
            _assembly_creation_scene_log.exception("Could not select the assembly fitting module")

    def _select_part(self, part):
        if self._is_current() and part is self._part:
            self._controller.focus(0)

    def _confirm(self):
        if not self._is_current():
            return
        try:
            ghost = self._controller.ghost
            item_id = self._armed_item
            if item_id is None or ghost is None or not ghost.fits or not self._model.editable:
                return
            position = tuple(ghost.anchor)
            rotation = (ghost.rotation.x, ghost.rotation.y, ghost.rotation.z)
            footprint = self._model.footprint(item_id, position, rotation)
            if not footprint or not footprint <= self._controller._free_cells():
                return
            self._disarm()
            self._selection = item_id, position, rotation
            self._stage_placement(item_id, position, rotation)
        except Exception:
            _assembly_creation_scene_log.exception("Could not stage the assembly fitting placement")

    def _cancel_placement(self):
        if not self._is_current():
            return
        try:
            self._disarm()
            self._selection = None
            self._cancel()
        except Exception:
            _assembly_creation_scene_log.exception("Could not clear the assembly fitting selection")

    def _disarm(self):
        self._armed_item = None
        self._controller.disarm()

    def _is_current(self):
        return self.view is not None and not self.view.destroyed and self._generation == self._model.generation

    def close(self):
        view, self.view = self.view, None
        if view is not None and not view.destroyed:
            view.Close()
