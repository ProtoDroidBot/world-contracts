from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from elysian_fsd.discovery import discover_build_profile
from elysian_fsd.exports import discover_export_root, table_export_path
from elysian_fsd.jsonlines import load_jsonl_table
from elysian_fsd.models import BuildProfile
from elysian_fsd.resource_index import ResourceIndex
from elysian_fsd.evejs import server_data_root, local_export_root
from elysian_fsd.paths import REPO_ROOT

from .localization import localization_records, read_language_payload


# Fields a client FSD ``types`` record shares with a server itemTypes row.
# ``categoryID``, ``groupName`` and ``name`` are server-side conveniences: the
# client table carries categoryID on groups, and identity through message IDs
# that the compiler assigns itself.
_SERVER_TYPE_FIELDS = (
    "groupID",
    "mass",
    "volume",
    "capacity",
    "portionSize",
    "raceID",
    "basePrice",
    "marketGroupID",
    "iconID",
    "soundID",
    "graphicID",
    "radius",
)


@dataclass(frozen=True, slots=True)
class CatalogItem:
    type_id: int
    name: str
    group_id: int
    group_name: str
    category_id: int
    icon_id: int | None
    market_group_id: int | None
    published: bool
    client_record: dict[str, Any]
    dogma_record: dict[str, Any] | None
    # True when the type exists only in the server authority documents. The
    # Serenity Importer writes its ships there and into compiled client FSD
    # binaries, but never refreshes the cached JSONL export this catalog reads,
    # so imported hulls are invisible unless they are recovered from the server
    # side. Their records are reconstructed and carry no client-only fields.
    server_only: bool = False


@dataclass(frozen=True, slots=True)
class CatalogIcon:
    icon_id: int
    logical_path: str
    available: bool
    used_by: tuple[str, ...]

    @property
    def search_text(self) -> str:
        return " ".join(
            (str(self.icon_id), self.logical_path, *self.used_by)
        ).casefold()

    @property
    def label(self) -> str:
        if self.used_by:
            return self.used_by[0]
        return Path(self.logical_path).stem.replace("_", " ")


def client_record_from_server(
    type_id: int,
    server: dict[str, Any],
) -> dict[str, Any]:
    """Reconstruct a client FSD ``types`` record from a server itemTypes row."""
    record: dict[str, Any] = {
        name: server[name]
        for name in _SERVER_TYPE_FIELDS
        if server.get(name) is not None
    }
    record["typeID"] = type_id
    record["published"] = 1 if server.get("published") else 0
    return record


def dogma_record_from_server(
    type_id: int,
    server_dogma: dict[str, Any],
) -> dict[str, Any] | None:
    """Rebuild a client typedogma record from the server dogma row.

    Without this a clone of a server-only type would compile with an empty
    attribute list, silently dropping everything that makes the hull what it
    is — which for an imported ship is its entire fitting profile.
    """
    row = server_dogma.get(str(type_id))
    if not isinstance(row, dict):
        return None
    return {
        "dogmaAttributes": [
            {"attributeID": int(key), "value": float(value)}
            for key, value in sorted(
                row.get("attributes", {}).items(),
                key=lambda entry: int(entry[0]),
            )
        ],
        "dogmaEffects": [
            {"effectID": int(value), "isDefault": False}
            for value in row.get("effects", [])
        ],
    }


def server_only_items(
    client_type_ids: set[int],
    server_types: dict[int, dict[str, Any]],
    server_dogma: dict[str, Any],
) -> list[CatalogItem]:
    """Catalog entries for published types the client export does not carry.

    The Serenity Importer writes its ships into the server authority documents
    and into compiled client FSD binaries, but never refreshes the cached JSONL
    export the catalog reads, and that export is keyed by a build number an
    import does not change. Recovering these from the server side is what makes
    imported hulls visible to Item Forge at all.
    """
    result: list[CatalogItem] = []
    for type_id, server in server_types.items():
        if type_id in client_type_ids or not server.get("published"):
            continue
        result.append(
            CatalogItem(
                type_id=type_id,
                name=str(server.get("name") or f"Type {type_id}"),
                group_id=int(server.get("groupID") or 0),
                group_name=str(server.get("groupName") or "Unknown group"),
                category_id=int(server.get("categoryID") or 0),
                icon_id=(
                    int(server["iconID"])
                    if server.get("iconID") is not None
                    else None
                ),
                market_group_id=(
                    int(server["marketGroupID"])
                    if server.get("marketGroupID") is not None
                    else None
                ),
                published=True,
                client_record=client_record_from_server(type_id, server),
                dogma_record=dogma_record_from_server(type_id, server_dogma),
                server_only=True,
            )
        )
    return result


class ClientCatalog:
    def __init__(
        self,
        profile: BuildProfile,
        export_root: Path,
        server_root: Path,
        types: dict[Any, Any],
        icons: dict[Any, Any],
        dogma: dict[Any, Any],
        server_types: dict[int, dict[str, Any]],
        server_dogma: dict[str, Any],
        *,
        groups: dict[Any, Any] | None = None,
        messages: dict[int, Any] | None = None,
        attributes: dict[Any, Any] | None = None,
    ) -> None:
        self.profile = profile
        self.export_root = export_root
        self.server_root = server_root
        self.types = {int(key): value for key, value in types.items()}
        self.icons = {int(key): value for key, value in icons.items()}
        self.dogma = {int(key): value for key, value in dogma.items()}
        self.server_types = server_types
        self.server_dogma_document = server_dogma
        self.server_dogma = dict(server_dogma.get("typesByTypeID", {}))
        self.attribute_types = dict(server_dogma.get("attributeTypesByID", {}))
        self.attribute_types.update({str(key): value for key, value in (attributes or {}).items()})
        self.groups = {int(key): value for key, value in (groups or {}).items()}
        self.messages = messages or {}
        self.index = ResourceIndex.load(profile.tq_root)
        self.items = self._make_items()
        self.by_type_id = {item.type_id: item for item in self.items}
        self.icon_items = self._make_icons()
        self.by_icon_id = {item.icon_id: item for item in self.icon_items}

    @classmethod
    def load(cls, client_root: Path, server_root: Path) -> "ClientCatalog":
        profile = discover_build_profile(client_root)
        export_root = discover_export_root(profile.build)
        from elysian_fsd.native_export import export_client_tables, export_is_current

        if not export_root or (profile.is_frontier and not export_is_current(profile, export_root)):
            export_root = local_export_root(REPO_ROOT, profile.build)
            export_client_tables(profile, destination=export_root)

        def table(name: str) -> dict[Any, Any]:
            path = table_export_path(export_root, name)
            if not path:
                raise FileNotFoundError(f"Missing {name}.jsonl")
            value = load_jsonl_table(path)
            if not isinstance(value, dict):
                raise TypeError(f"{name} is not a keyed table")
            return value

        server_types: dict[int, dict[str, Any]] = {}
        server_dogma: dict[str, Any] = {}
        if not profile.is_frontier:
            data_root = server_data_root(server_root)
            item_types_path = data_root / "itemTypes" / "data.json"
            type_dogma_path = data_root / "typeDogma" / "data.json"
            if item_types_path.is_file():
                item_document = json.loads(item_types_path.read_text("utf-8"))
                server_types = {int(item["typeID"]): item for item in item_document["types"]}
            if type_dogma_path.is_file():
                server_dogma = json.loads(type_dogma_path.read_text("utf-8"))
        # Frontier and EVE Online share numeric IDs but not item identity. A
        # legacy EveJS database must never supply Frontier labels or dogma.
        index = ResourceIndex.load(profile.tq_root)
        english = next((record for record in localization_records(index)
                        if record.logical_path.casefold().endswith("_en-us.pickle")), None)
        messages = read_language_payload(index.read(english))[1] if english else {}
        return cls(
            profile,
            export_root,
            server_root,
            table("types"),
            table("iconids"),
            table("typedogma"),
            server_types,
            server_dogma,
            groups=table("groups") if table_export_path(export_root, "groups") else {},
            messages=messages,
            attributes=table("dogmaattributes") if table_export_path(export_root, "dogmaattributes") else {},
        )

    def _message(self, message_id: Any) -> str:
        value = self.messages.get(message_id)
        if not isinstance(value, (list, tuple)) or not value:
            return ""
        return value[0].decode("utf-8", "replace") if isinstance(value[0], bytes) else str(value[0])

    def _make_items(self) -> list[CatalogItem]:
        result: list[CatalogItem] = []
        for type_id, record in self.types.items():
            server = self.server_types.get(type_id, {})
            group_id = int(record.get("groupID", server.get("groupID", 0)))
            group = self.groups.get(group_id, {})
            published = bool(record.get("published", server.get("published", False)))
            if not published:
                continue
            result.append(
                CatalogItem(
                    type_id=type_id,
                    name=str(self._message(record.get("typeNameID")) or server.get("name") or f"Type {type_id}"),
                    group_id=group_id,
                    group_name=str(self._message(group.get("groupNameID")) or server.get("groupName") or "Unknown group"),
                    category_id=int(group.get("categoryID", server.get("categoryID", 0))),
                    icon_id=(
                        int(record["iconID"])
                        if record.get("iconID") is not None
                        else (int(server["iconID"]) if server.get("iconID") is not None else None)
                    ),
                    market_group_id=(
                        int(record["marketGroupID"])
                        if record.get("marketGroupID") is not None
                        else (
                            int(server["marketGroupID"])
                            if server.get("marketGroupID") is not None
                            else None
                        )
                    ),
                    published=published,
                    client_record=record,
                    dogma_record=self.dogma.get(type_id),
                )
            )
        result.extend(
            server_only_items(
                set(self.types), self.server_types, self.server_dogma
            )
        )
        return sorted(result, key=lambda item: (item.name.casefold(), item.type_id))

    def icon_logical_path(self, type_id: int) -> str | None:
        item = self.by_type_id.get(type_id)
        if not item or item.icon_id is None:
            return None
        record = self.icons.get(item.icon_id)
        return str(record.get("iconFile")) if isinstance(record, dict) and record.get("iconFile") else None

    def icon_payload(self, type_id: int) -> bytes | None:
        logical = self.icon_logical_path(type_id)
        record = self.index.get(logical) if logical else None
        if not record:
            return None
        return self.index.read(record)

    def icon_payload_by_id(self, icon_id: int) -> bytes | None:
        value = self.icons.get(icon_id)
        logical = (
            str(value.get("iconFile"))
            if isinstance(value, dict) and value.get("iconFile")
            else None
        )
        record = self.index.get(logical) if logical else None
        return self.index.read(record) if record else None

    def _make_icons(self) -> list[CatalogIcon]:
        used: dict[int, list[str]] = {}
        for item in self.items:
            if item.icon_id is not None:
                values = used.setdefault(item.icon_id, [])
                if item.name not in values and len(values) < 8:
                    values.append(item.name)
        result: list[CatalogIcon] = []
        for icon_id, value in sorted(self.icons.items()):
            if not isinstance(value, dict) or not value.get("iconFile"):
                continue
            logical = str(value["iconFile"])
            result.append(
                CatalogIcon(
                    icon_id=icon_id,
                    logical_path=logical,
                    available=self.index.get(logical) is not None,
                    used_by=tuple(used.get(icon_id, ())),
                )
            )
        return result

    def attributes_for(self, type_id: int) -> dict[int, float]:
        server = self.server_dogma.get(str(type_id), {})
        if server.get("attributes"):
            return {int(key): float(value) for key, value in server["attributes"].items()}
        client = self.dogma.get(type_id, {})
        return {
            int(item["attributeID"]): float(item["value"])
            for item in client.get("dogmaAttributes", [])
        }

    def effects_for(self, type_id: int) -> list[int]:
        server = self.server_dogma.get(str(type_id), {})
        if "effects" in server:
            return [int(value) for value in server["effects"]]
        return [int(item["effectID"]) for item in self.dogma.get(type_id, {}).get("dogmaEffects", [])]

    def attribute_label(self, attribute_id: int) -> str:
        value = self.attribute_types.get(str(attribute_id), {})
        return str(self._message(value.get("displayNameID")) or value.get("displayName") or value.get("attributeName") or value.get("name") or attribute_id)
