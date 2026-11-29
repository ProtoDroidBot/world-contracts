import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cycle_controller_type_3712181_adapter import _evejs_install_cycle_controller_type


class CycleControllerTypeTests(unittest.TestCase):
    def test_local_item_projects_cargo_metadata_and_preserves_stock_lookup(self):
        repository = Path(__file__).resolve().parents[3]
        definition = json.loads((repository / "server/src/services/frontier/data/chemistryCycleController3712181.json")
                                .read_text(encoding="utf-8"))
        type_id = definition["typeID"]
        donor = SimpleNamespace(groupID=332, iconID=2225, volume=0.04)
        stock_types = {11457: donor}
        names = {11457: "Stock tool"}
        namespace = dict(GetType=stock_types.__getitem__, Exists=stock_types.__contains__,
                         RaiseIFNotExists=stock_types.__getitem__, GetName=names.__getitem__,
                         GetDescription=names.__getitem__)
        _evejs_install_cycle_controller_type(namespace)

        self.assertTrue(namespace["Exists"](str(type_id)))
        self.assertIsNone(namespace["RaiseIFNotExists"](type_id))
        self.assertEqual(namespace["GetName"](typeID=type_id), definition["name"])
        self.assertEqual(namespace["GetDescription"](type_id), definition["description"])
        projected = namespace["GetType"](type_id)
        for field in ("typeID", "published", "groupID", "iconID", "mass", "volume", "capacity", "portionSize"):
            self.assertEqual(getattr(projected, field), definition[field])
        self.assertIs(namespace["GetType"](11457), donor)
        self.assertEqual(namespace["GetName"](11457), "Stock tool")
        self.assertFalse(namespace["Exists"](42))
        with self.assertRaises(KeyError):
            namespace["RaiseIFNotExists"](42)
