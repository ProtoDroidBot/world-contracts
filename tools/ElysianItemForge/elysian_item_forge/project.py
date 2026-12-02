from __future__ import annotations

import json
import os
import tempfile
import zipfile
from pathlib import Path

from elysian_fsd.models import utc_now

from .models import CustomItem, ItemPack


def save_item_pack(pack: ItemPack, path: Path, icon_masters: dict[str, Path] | None = None) -> Path:
    path = Path(path)
    if path.suffix.casefold() != ".elysianitempack":
        path = path.with_suffix(".elysianitempack")
    path.parent.mkdir(parents=True, exist_ok=True)
    pack.updated_at = utc_now()
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "manifest.json",
                json.dumps(pack.to_manifest(), indent=2, ensure_ascii=False) + "\n",
            )
            for item_id, source in (icon_masters or {}).items():
                archive.write(source, f"icons/{item_id}{source.suffix.casefold()}")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def load_item_pack(path: Path, extract_icons_to: Path | None = None) -> ItemPack:
    with zipfile.ZipFile(path, "r") as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if manifest.get("format") != "elysian-item-pack" or int(manifest.get("version", 0)) != 1:
            raise ValueError("Unsupported Elysian item pack")
        pack = ItemPack(
            project_id=str(manifest["projectId"]),
            name=str(manifest["name"]),
            build=int(manifest.get("build", 3444265)),
            notes=str(manifest.get("notes", "")),
            created_at=str(manifest.get("createdAt", utc_now())),
            updated_at=str(manifest.get("updatedAt", utc_now())),
            items=[CustomItem.from_dict(item) for item in manifest.get("items", [])],
        )
        if extract_icons_to:
            extract_icons_to.mkdir(parents=True, exist_ok=True)
            for member in archive.namelist():
                member_path = Path(member)
                if len(member_path.parts) == 2 and member_path.parts[0] == "icons":
                    output = extract_icons_to / member_path.name
                    output.write_bytes(archive.read(member))
                    item_id = member_path.stem
                    for item in pack.items:
                        if item.item_id == item_id:
                            item.icon_master = str(output)
        return pack
