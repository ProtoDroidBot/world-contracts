"""Client icon art for the selection list, read straight out of ResFiles.

Nothing here is staged, converted or cached to disk. The rendered icons are
already in the source client as plain PNG bytes, and the audit already resolves
the folder that holds them: `graphicids[graphicID].iconInfo.folder` is walked
into the resource closure so the SOF payload carries it. This module reuses
that same folder to display the art rather than introducing a second notion of
where a type's picture lives.

The naming rule is the client's: inside the icon folder a rendered icon is
``<graphicID>_<size>.png``. Sizes 64 and 128 both exist for most graphics;
64 is what a list row wants.

A module or charge has no rendered model, so it takes the other path:
`types[typeID].iconID` names an `iconids` row whose `iconFile` is a logical
resource path. Both tables here are read from the SOURCE client, so a Serenity
icon the target has never had -- the one the precursor rigs share, and the
thirteen the charges bring -- displays before it is staged, which is the point
at which the operator is choosing whether to stage it.

Failure is never raised. A missing icon costs a picture, not a build, and the
list has to render for a client whose art is incomplete.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from elysian_fsd.resource_index import ResourceIndex

ICON_SIZE = 64


def _folder_for(graphic_row: Any) -> str | None:
    if not isinstance(graphic_row, dict):
        return None
    icon_info = graphic_row.get("iconInfo")
    if not isinstance(icon_info, dict):
        return None
    folder = icon_info.get("folder")
    if not isinstance(folder, str) or not folder.strip():
        return None
    return folder.replace("\\", "/").rstrip("/")


def graphic_icon_path(
    index: ResourceIndex,
    graphics: dict[int, Any],
    graphic_id: int | None,
    *,
    size: int = ICON_SIZE,
) -> Path | None:
    """The on-disk PNG for a modelled type's rendered icon, if it has one."""

    if graphic_id is None:
        return None
    folder = _folder_for(graphics.get(int(graphic_id)))
    if folder is None:
        return None
    record = index.get(f"{folder}/{int(graphic_id)}_{size}.png")
    if record is None:
        return None
    path = index.physical_path(record)
    return path if path.is_file() else None


def type_icon_path(
    index: ResourceIndex,
    icons: dict[int, Any],
    icon_id: int | None,
) -> Path | None:
    """The on-disk art for an `iconID`, the path a module's icon takes."""

    if icon_id is None:
        return None
    row = icons.get(int(icon_id))
    if not isinstance(row, dict):
        return None
    icon_file = row.get("iconFile")
    if not isinstance(icon_file, str) or not icon_file.strip():
        return None
    record = index.get(icon_file.replace("\\", "/"))
    if record is None:
        return None
    path = index.physical_path(record)
    return path if path.is_file() else None


class IconSource:
    """Lazily resolved icons for one audit, held for the window's lifetime.

    Built once per audit because the two tables it reads are the expensive
    part; resolving an individual icon afterwards is a dictionary lookup and a
    file existence check. Paths are memoised, not pixmaps -- Qt does its own
    pixmap caching and the widget layer should decide what to keep in memory.
    """

    def __init__(self, client_root: Path, export_root: Path) -> None:
        from ..data import ExportTables

        self._index = ResourceIndex.load(Path(client_root))
        tables = ExportTables(Path(export_root))
        self._graphics = tables.load("graphicids")
        self._icons = tables.load("iconids")
        self._cache: dict[tuple[str, int], Path | None] = {}

    def for_graphic(
        self, graphic_id: int | None, *, size: int = ICON_SIZE
    ) -> Path | None:
        if graphic_id is None:
            return None
        key = (f"graphic{size}", int(graphic_id))
        if key not in self._cache:
            self._cache[key] = graphic_icon_path(
                self._index, self._graphics, graphic_id, size=size
            )
        return self._cache[key]

    def for_icon_id(self, icon_id: int | None) -> Path | None:
        if icon_id is None:
            return None
        key = ("icon", int(icon_id))
        if key not in self._cache:
            self._cache[key] = type_icon_path(self._index, self._icons, icon_id)
        return self._cache[key]
