"""Search source type IDs using native static data and localized names."""
from __future__ import annotations

import tempfile
from pathlib import Path

from .core import load_clients, client_info


def scan_types(source: Path, target: Path, query: str = "", category_id: int | None = None) -> dict:
    from .data import DataConversionError, _Planner, _primitive_pickle

    src, dst = load_clients(source, target)
    with tempfile.TemporaryDirectory(prefix="elysian-eo-catalog-") as directory:
        planner = _Planner(src.tq_root, dst.tq_root, Path(directory))
        types = planner.table("types", source=True)
        groups = planner.table("groups", source=True)
        categories = planner.table("categories", source=True)
        existing = planner.table("types", source=False)
        localization = planner.source_index.get("res:/localizationfsd/localization_fsd_en-us.pickle")
        if localization is None:
            raise DataConversionError("Source English localization is required to browse item and ship names")
        _language, messages = _primitive_pickle(planner.source_index.read(localization, verify=True))

        def localized(message_id):
            value = messages.get(message_id)
            if isinstance(value, (list, tuple)) and value:
                value = value[0]
            if isinstance(value, bytes):
                return value.decode("utf-8", "replace")
            return value if isinstance(value, str) else ""

        rows = []
        search = query.strip().casefold()
        for key, record in types.items():
            group_id = record.get("groupID")
            group = groups.get(group_id, {})
            category = group.get("categoryID")
            if category_id is not None and category != category_id:
                continue
            name = localized(record.get("typeNameID")) or str(key)
            if search not in f"{key} {name}".casefold():
                continue
            rows.append({"typeID": key, "name": name, "groupID": group_id,
                         "groupName": localized(group.get("groupNameID")),
                         "categoryID": category,
                         "categoryName": localized(categories.get(category, {}).get("categoryNameID")),
                         "published": bool(record.get("published")),
                         "alreadyInFrontier": key in existing,
                         "status": "already-in-frontier" if key in existing else "source-only"})
        rows.sort(key=lambda row: (row["name"].casefold(), row["typeID"]))
        return {"source": client_info(src), "target": client_info(dst), "types": rows,
                "counts": {"total": len(rows), "sourceOnly": sum(not row["alreadyInFrontier"] for row in rows),
                           "published": sum(row["published"] for row in rows),
                           "publishedSourceOnly": sum(row["published"] and not row["alreadyInFrontier"] for row in rows)},
                "note": "Absent IDs are candidates; full compatibility is checked during staging."}
