from __future__ import annotations

import copy
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .server_adapter import ServerCompileResult
from elysian_fsd.evejs import market_database


MARKET_TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "market_types": (
        "type_id",
        "group_id",
        "category_id",
        "market_group_id",
        "name",
        "group_name",
        "base_price",
        "volume",
        "portion_size",
        "published",
    ),
    "seed_stock": (
        "station_id",
        "solar_system_id",
        "constellation_id",
        "region_id",
        "type_id",
        "price",
        "quantity",
        "initial_quantity",
        "price_version",
        "updated_at",
    ),
    "region_summaries": (
        "region_id",
        "type_id",
        "best_ask_price",
        "total_ask_quantity",
        "best_ask_station_id",
        "best_bid_price",
        "total_bid_quantity",
        "best_bid_station_id",
        "updated_at",
    ),
    "system_seed_summaries": (
        "solar_system_id",
        "type_id",
        "best_ask_price",
        "total_ask_quantity",
        "best_ask_station_id",
        "best_bid_price",
        "total_bid_quantity",
        "best_bid_station_id",
        "updated_at",
    ),
}


def default_market_database(server_root: Path) -> Path:
    return market_database(server_root.resolve().parent)


def build_market_plan(result: ServerCompileResult) -> dict[str, Any]:
    types_by_id = {
        int(value["typeID"]): value
        for value in result.item_types.get("types", [])
    }
    rows: list[dict[str, Any]] = []
    for item in result.elysian_items.get("items", []):
        type_id = int(item["typeID"])
        item_type = types_by_id[type_id]
        market_group_id = item_type.get("marketGroupID")
        seed = item.get("marketSeed") or {}
        if not item.get("published") or market_group_id is None:
            continue
        rows.append(
            {
                "typeID": type_id,
                "groupID": int(item_type.get("groupID", 0)),
                "categoryID": int(item_type.get("categoryID", 0)),
                "marketGroupID": int(market_group_id),
                "name": str(item_type.get("name") or item["name"]),
                "groupName": str(item_type.get("groupName") or "Elysian Items"),
                "basePrice": (
                    float(item_type["basePrice"])
                    if item_type.get("basePrice") is not None
                    else None
                ),
                "volume": (
                    float(item_type["volume"])
                    if item_type.get("volume") is not None
                    else None
                ),
                "portionSize": max(1, int(item_type.get("portionSize", 1))),
                "published": True,
                "stationID": int(seed.get("stationID", 60_003_760)),
                "price": max(0.01, float(seed.get("price", 100.0))),
                "quantity": max(1, int(seed.get("quantity", 100_000))),
            }
        )
    return {
        "schemaVersion": 1,
        "items": sorted(rows, key=lambda value: value["typeID"]),
    }


def _connect(database_path: Path) -> sqlite3.Connection:
    if not database_path.is_file():
        raise FileNotFoundError(
            f"Market database does not exist: {database_path}"
        )
    connection = sqlite3.connect(database_path, timeout=60.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 60000")
    return connection


def _type_ids(plan: dict[str, Any]) -> list[int]:
    return sorted(
        {
            int(value["typeID"])
            for value in plan.get("items", [])
            if int(value.get("typeID", 0)) > 0
        }
    )


def capture_market_baseline(
    database_path: Path,
    plan: dict[str, Any],
) -> dict[str, Any]:
    type_ids = _type_ids(plan)
    if not type_ids:
        return {
            "databasePath": str(database_path.resolve()),
            "typeIDs": [],
            "tables": {},
        }
    placeholders = ",".join("?" for _ in type_ids)
    tables: dict[str, list[dict[str, Any]]] = {}
    connection = _connect(database_path)
    try:
        for table_name in MARKET_TABLE_COLUMNS:
            rows = connection.execute(
                f"SELECT * FROM {table_name} "
                f"WHERE type_id IN ({placeholders})",
                type_ids,
            ).fetchall()
            tables[table_name] = [dict(value) for value in rows]
    finally:
        connection.close()
    return {
        "databasePath": str(database_path.resolve()),
        "typeIDs": type_ids,
        "tables": tables,
    }


def _delete_type_rows(
    connection: sqlite3.Connection,
    type_ids: list[int],
) -> None:
    if not type_ids:
        return
    placeholders = ",".join("?" for _ in type_ids)
    for table_name in MARKET_TABLE_COLUMNS:
        connection.execute(
            f"DELETE FROM {table_name} WHERE type_id IN ({placeholders})",
            type_ids,
        )


def apply_market_plan(
    database_path: Path,
    plan: dict[str, Any],
) -> None:
    type_ids = _type_ids(plan)
    if not type_ids:
        return
    now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        _delete_type_rows(connection, type_ids)
        for item in plan.get("items", []):
            type_id = int(item["typeID"])
            station_id = int(item["stationID"])
            station = connection.execute(
                "SELECT solar_system_id, constellation_id, region_id "
                "FROM stations WHERE station_id = ?",
                (station_id,),
            ).fetchone()
            if station is None:
                raise ValueError(
                    f"Market seed station {station_id} does not exist"
                )
            solar_system_id = int(station["solar_system_id"])
            constellation_id = int(station["constellation_id"])
            region_id = int(station["region_id"])
            price = float(item["price"])
            quantity = int(item["quantity"])
            connection.execute(
                "INSERT INTO market_types ("
                "type_id, group_id, category_id, market_group_id, name, "
                "group_name, base_price, volume, portion_size, published"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    type_id,
                    int(item["groupID"]),
                    int(item["categoryID"]),
                    int(item["marketGroupID"]),
                    str(item["name"]),
                    str(item["groupName"]),
                    item.get("basePrice"),
                    item.get("volume"),
                    int(item["portionSize"]),
                    1,
                ),
            )
            connection.execute(
                "INSERT INTO seed_stock ("
                "station_id, solar_system_id, constellation_id, region_id, "
                "type_id, price, quantity, initial_quantity, price_version, "
                "updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
                (
                    station_id,
                    solar_system_id,
                    constellation_id,
                    region_id,
                    type_id,
                    price,
                    quantity,
                    quantity,
                    now,
                ),
            )
            connection.execute(
                "INSERT INTO region_summaries ("
                "region_id, type_id, best_ask_price, total_ask_quantity, "
                "best_ask_station_id, best_bid_price, total_bid_quantity, "
                "best_bid_station_id, updated_at"
                ") VALUES (?, ?, ?, ?, ?, NULL, 0, NULL, ?)",
                (
                    region_id,
                    type_id,
                    price,
                    quantity,
                    station_id,
                    now,
                ),
            )
            connection.execute(
                "INSERT INTO system_seed_summaries ("
                "solar_system_id, type_id, best_ask_price, "
                "total_ask_quantity, best_ask_station_id, best_bid_price, "
                "total_bid_quantity, best_bid_station_id, updated_at"
                ") VALUES (?, ?, ?, ?, ?, NULL, 0, NULL, ?)",
                (
                    solar_system_id,
                    type_id,
                    price,
                    quantity,
                    station_id,
                    now,
                ),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def restore_market_baseline(baseline: dict[str, Any]) -> None:
    database_path = Path(str(baseline["databasePath"]))
    type_ids = [int(value) for value in baseline.get("typeIDs", [])]
    if not type_ids:
        return
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        _delete_type_rows(connection, type_ids)
        for table_name, columns in MARKET_TABLE_COLUMNS.items():
            placeholders = ", ".join("?" for _ in columns)
            column_sql = ", ".join(columns)
            for row in baseline.get("tables", {}).get(table_name, []):
                connection.execute(
                    f"INSERT INTO {table_name} ({column_sql}) "
                    f"VALUES ({placeholders})",
                    tuple(row.get(column) for column in columns),
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def verify_market_plan(
    database_path: Path,
    plan: dict[str, Any],
    *,
    require_exact_price: bool = True,
) -> dict[int, bool]:
    results: dict[int, bool] = {}
    connection = _connect(database_path)
    try:
        for item in plan.get("items", []):
            type_id = int(item["typeID"])
            station_id = int(item["stationID"])
            row = connection.execute(
                "SELECT price, quantity FROM seed_stock "
                "WHERE station_id = ? AND type_id = ?",
                (station_id, type_id),
            ).fetchone()
            market_type = connection.execute(
                "SELECT published, market_group_id FROM market_types "
                "WHERE type_id = ?",
                (type_id,),
            ).fetchone()
            results[type_id] = bool(
                row
                and (
                    not require_exact_price
                    or float(row["price"]) == float(item["price"])
                )
                and int(row["quantity"]) > 0
                and market_type
                and int(market_type["published"]) == 1
                and int(market_type["market_group_id"])
                == int(item["marketGroupID"])
            )
    finally:
        connection.close()
    return results


def clone_market_plan(plan: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(plan)
