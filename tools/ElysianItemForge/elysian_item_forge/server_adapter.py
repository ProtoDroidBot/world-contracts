from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .catalog import ClientCatalog
from .models import ItemPack
from elysian_fsd.evejs import server_data_root


@dataclass(frozen=True, slots=True)
class ServerCompileResult:
    item_types: dict[str, Any]
    type_dogma: dict[str, Any]
    elysian_items: dict[str, Any]
    parity: list[dict[str, Any]]


def compile_server_documents(pack: ItemPack, catalog: ClientCatalog) -> ServerCompileResult:
    data_root = server_data_root(catalog.server_root)
    item_types_path = data_root / "itemTypes" / "data.json"
    type_dogma_path = data_root / "typeDogma" / "data.json"
    item_document = json.loads(item_types_path.read_text("utf-8"))
    dogma_document = copy.deepcopy(catalog.server_dogma_document)
    type_rows = list(item_document["types"])
    by_id = {int(row["typeID"]): row for row in type_rows}
    dogma_rows = dogma_document["typesByTypeID"]
    elysian_rows: list[dict[str, Any]] = []
    parity: list[dict[str, Any]] = []

    for item in pack.items:
        if item.target_type_id is None or item.effective_icon_id is None:
            raise ValueError(f"{item.name} has not been allocated")
        if item.source_type_id not in by_id:
            raise ValueError(
                f"{item.name} clones source type {item.source_type_id}, which "
                "is not in the server's itemTypes authority. Apply the bundle "
                "that provides it before this one."
            )
        source = copy.deepcopy(by_id[item.source_type_id])
        source.update(item.field_overrides)
        source.update(
            {
                "typeID": item.target_type_id,
                "name": item.name,
                "iconID": item.effective_icon_id,
                "published": item.published,
            }
        )
        if item.market_group_id is not None:
            source["marketGroupID"] = item.market_group_id
        type_rows.append(source)

        source_dogma = copy.deepcopy(dogma_rows.get(str(item.source_type_id)))
        if source_dogma is None:
            catalog_source = catalog.by_type_id.get(item.source_type_id)
            source_dogma = {
                "typeID": item.source_type_id,
                "typeName": (
                    catalog_source.name
                    if catalog_source
                    else str(source.get("name") or f"Type {item.source_type_id}")
                ),
                "attributeCount": 0,
                "effectCount": 0,
                "attributes": {},
                "effects": [],
            }
        source_dogma["typeID"] = item.target_type_id
        source_dogma["typeName"] = item.name
        for attribute_id, value in item.dogma_overrides.items():
            source_dogma["attributes"][str(attribute_id)] = value
        source_dogma["attributeCount"] = len(source_dogma["attributes"])
        source_dogma["effectCount"] = len(source_dogma["effects"])
        dogma_rows[str(item.target_type_id)] = source_dogma
        seed_price = item.market_seed_price
        if seed_price is None:
            seed_price = max(
                100.0,
                float(source.get("basePrice") or 0.0),
            )
        elysian_rows.append(
            {
                "itemId": item.item_id,
                "typeID": item.target_type_id,
                "sourceTypeID": item.source_type_id,
                "presentationTypeID": (
                    item.presentation_type_id or item.source_type_id
                ),
                "name": item.name,
                "published": item.published,
                "grantQuantity": 1,
                "marketSeed": {
                    "stationID": item.market_seed_station_id,
                    "price": seed_price,
                    "quantity": item.market_seed_quantity,
                },
            }
        )
        parity.append(
            {
                "itemId": item.item_id,
                "sourceTypeId": item.source_type_id,
                "targetTypeId": item.target_type_id,
                "targetIconId": item.effective_icon_id,
                "presentationTypeId": (
                    item.presentation_type_id or item.source_type_id
                ),
                "attributes": source_dogma["attributes"],
                "effects": source_dogma["effects"],
                "gmGrantCommand": f"/giveitem {item.target_type_id} 1",
                "gmGrantAliases": [
                    f"/createitem {item.target_type_id} 1",
                    f"/create {item.target_type_id} 1",
                ],
                "dependencies": {
                    "groupID": source.get("groupID"),
                    "categoryID": source.get("categoryID"),
                    "marketGroupID": source.get("marketGroupID"),
                    "graphicID": source.get("graphicID"),
                },
            }
        )

    type_rows.sort(key=lambda row: int(row["typeID"]))
    item_document["types"] = type_rows
    item_document["count"] = len(type_rows)
    dogma_document.setdefault("counts", {})["types"] = len(dogma_rows)
    elysian_document = {
        "schemaVersion": 1,
        "build": pack.build,
        "projectId": pack.project_id,
        "packName": pack.name,
        "items": sorted(elysian_rows, key=lambda value: int(value["typeID"])),
    }
    return ServerCompileResult(
        item_document,
        dogma_document,
        elysian_document,
        parity,
    )


def write_server_documents(
    result: ServerCompileResult,
    item_path: Path,
    dogma_path: Path,
    elysian_path: Path | None = None,
) -> None:
    item_path.write_text(json.dumps(result.item_types, indent=2, ensure_ascii=False) + "\n", "utf-8")
    dogma_path.write_text(json.dumps(result.type_dogma, indent=2, ensure_ascii=False) + "\n", "utf-8")
    if elysian_path is not None:
        elysian_path.parent.mkdir(parents=True, exist_ok=True)
        elysian_path.write_text(
            json.dumps(result.elysian_items, indent=2, ensure_ascii=False) + "\n",
            "utf-8",
        )
