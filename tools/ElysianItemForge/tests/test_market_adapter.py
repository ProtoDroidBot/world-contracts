from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from elysian_item_forge.market_adapter import (
    apply_market_plan,
    capture_market_baseline,
    restore_market_baseline,
    verify_market_plan,
)


SCHEMA = """
CREATE TABLE stations (
  station_id INTEGER PRIMARY KEY,
  solar_system_id INTEGER,
  constellation_id INTEGER,
  region_id INTEGER
);
CREATE TABLE market_types (
  type_id INTEGER PRIMARY KEY,
  group_id INTEGER,
  category_id INTEGER,
  market_group_id INTEGER,
  name TEXT,
  group_name TEXT,
  base_price REAL,
  volume REAL,
  portion_size INTEGER,
  published INTEGER
);
CREATE TABLE seed_stock (
  station_id INTEGER,
  solar_system_id INTEGER,
  constellation_id INTEGER,
  region_id INTEGER,
  type_id INTEGER,
  price REAL,
  quantity INTEGER,
  initial_quantity INTEGER,
  price_version INTEGER,
  updated_at TEXT
);
CREATE TABLE region_summaries (
  region_id INTEGER,
  type_id INTEGER,
  best_ask_price REAL,
  total_ask_quantity INTEGER,
  best_ask_station_id INTEGER,
  best_bid_price REAL,
  total_bid_quantity INTEGER,
  best_bid_station_id INTEGER,
  updated_at TEXT
);
CREATE TABLE system_seed_summaries (
  solar_system_id INTEGER,
  type_id INTEGER,
  best_ask_price REAL,
  total_ask_quantity INTEGER,
  best_ask_station_id INTEGER,
  best_bid_price REAL,
  total_bid_quantity INTEGER,
  best_bid_station_id INTEGER,
  updated_at TEXT
);
"""


class MarketAdapterTests(unittest.TestCase):
    def test_apply_and_exact_row_restore(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "market.sqlite"
            connection = sqlite3.connect(database)
            try:
                connection.executescript(SCHEMA)
                connection.execute(
                    "INSERT INTO stations VALUES (?, ?, ?, ?)",
                    (60_003_760, 30_000_142, 20_000_020, 10_000_002),
                )
                connection.commit()
            finally:
                connection.close()
            plan = {
                "schemaVersion": 1,
                "items": [
                    {
                        "typeID": 340_000,
                        "groupID": 52,
                        "categoryID": 7,
                        "marketGroupID": 1936,
                        "name": "Elysian Warp Scrambler",
                        "groupName": "Warp Scramblers",
                        "basePrice": 69_420_000.0,
                        "volume": 5.0,
                        "portionSize": 1,
                        "published": True,
                        "stationID": 60_003_760,
                        "price": 69_420_000.0,
                        "quantity": 100_000,
                    }
                ],
            }
            baseline = capture_market_baseline(database, plan)
            self.assertTrue(
                all(not rows for rows in baseline["tables"].values())
            )

            apply_market_plan(database, plan)
            self.assertEqual(verify_market_plan(database, plan), {340_000: True})

            connection = sqlite3.connect(database)
            try:
                connection.execute(
                    "UPDATE seed_stock SET price = ? WHERE type_id = ?",
                    (75_000_000.0, 340_000),
                )
                connection.commit()
            finally:
                connection.close()
            self.assertEqual(
                verify_market_plan(database, plan), {340_000: False}
            )
            self.assertEqual(
                verify_market_plan(
                    database, plan, require_exact_price=False
                ),
                {340_000: True},
            )

            restore_market_baseline(baseline)
            connection = sqlite3.connect(database)
            try:
                for table_name in baseline["tables"]:
                    count = connection.execute(
                        f"SELECT COUNT(*) FROM {table_name} "
                        "WHERE type_id = 340000"
                    ).fetchone()[0]
                    self.assertEqual(count, 0, table_name)
            finally:
                connection.close()


if __name__ == "__main__":
    unittest.main()
