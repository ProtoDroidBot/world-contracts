"""Display-only preset highlights for the build 3712181 Creation scene."""

from functools import wraps
import logging
from math import isfinite
from typing import NamedTuple


_EVEJS_PRESET_SCENE_LOG = logging.getLogger(__name__)
_EVEJS_PRESET_SCENE_GROUP = "evejs_creation_preset_highlights"
_EVEJS_PRESET_ENDPOINT = {"added": "after", "removed": "before", "modified": "after"}
# Separate the outlines when a replacement occupies exactly the same cells.
_EVEJS_PRESET_EDGE_SCALE = {"added": 1.10, "removed": 1.04, "modified": 1.07}


class _EvejsPresetSceneMark3712181(NamedTuple):
    action: str
    part_id: int
    type_id: int
    exterior: bool
    position: tuple
    rotation: tuple | None


def _evejs_preset_scene_xyz3712181(point):
    values = tuple(point[axis] for axis in ("x", "y", "z"))
    if not all(type(value) in (int, float) and isfinite(value) for value in values):
        raise ValueError("Invalid preset placement coordinates")
    return values


def _evejs_preset_scene_mark3712181(change):
    action = change["action"]
    placement = change[_EVEJS_PRESET_ENDPOINT[action]]
    kind = placement["kind"]
    if kind not in ("interior", "exterior"):
        raise ValueError("Unknown preset placement kind")
    part_id, type_id = placement["partID"], change["typeID"]
    if type(part_id) is not int or part_id < 0 or type(type_id) is not int or type_id <= 0:
        raise ValueError("Invalid preset placement identity")
    exterior = kind == "exterior"
    position = _evejs_preset_scene_xyz3712181(placement["position"])
    rotation = None if exterior else _evejs_preset_scene_xyz3712181(placement["rotation"])
    if not exterior:
        if not all(value == int(value) for value in position):
            raise ValueError("Interior preset placement is outside the integer grid")
        if not all(value % 90 == 0 for value in rotation):
            raise ValueError("Interior preset rotation is not a quarter turn")
        position = tuple(int(value) for value in position)
        rotation = tuple(int(value) for value in rotation)
    return _EvejsPresetSceneMark3712181(action, part_id, type_id, exterior, position, rotation)


class _EvejsCreationPresetHighlights3712181:
    def __init__(self, view, colors, overlay, box_bounds, placed_box, rotation_type):
        self._view = view
        self._colors = colors
        self._overlay = overlay
        self._box_bounds = box_bounds
        self._placed_box = placed_box
        self._rotation_type = rotation_type
        self._marks_by_part = {}
        self._groups = {}

    def render(self, module_changes):
        self.clear()
        for change in module_changes:
            try:
                mark = _evejs_preset_scene_mark3712181(change)
            except (KeyError, TypeError, ValueError, OverflowError):
                # A missing placement or an unusable row cannot affect another mark.
                continue
            self._marks_by_part.setdefault(mark.part_id, []).append(mark)
        self._draw(getattr(self._view, "_part_scene", None))

    def clear(self):
        self._marks_by_part.clear()
        self._groups.clear()
        self._detach(getattr(self._view, "_part_scene", None))

    def _detach(self, scene):
        for drawn in getattr(scene, "_drawn", ()):
            try:
                children = drawn.overlay_root.effectChildren
                for index in reversed(range(len(children))):
                    if getattr(children[index], "name", None) == _EVEJS_PRESET_SCENE_GROUP:
                        children.removeAt(index)
            except Exception:
                _EVEJS_PRESET_SCENE_LOG.exception("Failed to clear one Creation preset highlight group")

    def close(self):
        self.clear()
        if getattr(self._view, "_evejs_3712181_preset_highlights", None) is self:
            del self._view._evejs_3712181_preset_highlights

    def _draw(self, scene):
        if not self._marks_by_part or getattr(scene, "destroyed", False):
            return
        for drawn in getattr(scene, "_drawn", ()):
            try:
                marks = self._marks_by_part.get(drawn.part_id)
                if not marks:
                    continue
                # The native root already has the part rotation and translation.
                # Its effect children use part-local metres.
                origin = tuple(drawn.cell_origin)
                key = drawn.part_id, origin
                if key not in self._groups:
                    self._groups[key] = self._build_group(marks, origin)
                group = self._groups[key]
                if group is not None:
                    drawn.overlay_root.effectChildren.append(group)
            except Exception:
                _EVEJS_PRESET_SCENE_LOG.exception("Failed to draw one Creation preset highlight group")

    def _build_group(self, marks, origin):
        group = self._overlay._container(_EVEJS_PRESET_SCENE_GROUP, (0.0, 0.0, 0.0))
        for mark in marks:
            try:
                if mark.exterior:
                    # Native exterior markers use authored metres directly.
                    center = mark.position
                    dimensions = (self._overlay.EXTERIOR_BOX_METRES,) * 3
                else:
                    bounds = self._placed_box(
                        mark.type_id, mark.position, self._rotation_type(*mark.rotation),
                    )
                    if bounds is None:
                        continue
                    center, dimensions = self._box_bounds(*bounds, origin)
                scale = _EVEJS_PRESET_EDGE_SCALE[mark.action]
                node = self._overlay._painted_box(
                    "creation_preset_{}".format(mark.action), center,
                    tuple(length * scale for length in dimensions),
                    self._colors[mark.action], 0.0, 1.0,
                )
                group.objects.append(node)
            except Exception:
                _EVEJS_PRESET_SCENE_LOG.exception("Failed to draw one Creation preset placement")
        return group if len(group.objects) else None


def _evejs_hook_3712181_creation_preset_redraw(scene_type):
    original = scene_type._redraw_overlay
    if getattr(original, "_evejs_3712181_preset_highlights", False):
        return

    @wraps(original)
    def redraw(scene, *args, **kwargs):
        renderer = None
        try:
            renderer = getattr(scene.parent, "_evejs_3712181_preset_highlights", None)
            if renderer is not None and renderer._marks_by_part:
                # Keep the native redraw's last-child removal scoped to its own overlay.
                renderer._detach(scene)
        except Exception:
            _EVEJS_PRESET_SCENE_LOG.exception("Failed to detach Creation preset highlights before redraw")
        result = original(scene, *args, **kwargs)
        try:
            if renderer is not None:
                renderer._draw(scene)
        except Exception:
            _EVEJS_PRESET_SCENE_LOG.exception("Failed to restore Creation preset highlights during redraw")
        return result

    redraw._evejs_3712181_preset_highlights = True
    scene_type._redraw_overlay = redraw


def _evejs_make_3712181_creation_preset_highlights(view, color_map):
    from frontier.creation.client.cells import box_bounds, placed_box
    from frontier.creation.client.scene import overlay
    from frontier.creation.client.scene.view import CreationSceneView
    from frontier.creation.common.model import Rotation

    _evejs_hook_3712181_creation_preset_redraw(CreationSceneView)
    renderer = _EvejsCreationPresetHighlights3712181(
        view, color_map, overlay, box_bounds, placed_box, Rotation,
    )
    view._evejs_3712181_preset_highlights = renderer
    return renderer
