"""Exercise local Heavy fitting rows and their retail donors."""

import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import heavy_creation_modules_3712181_adapter as adapter
from patch_3712181_creation_presets import HEAVY_CATALOG


def loader_for(rows):
    class Loader:
        @classmethod
        def GetData(cls):
            return rows

    return Loader


class HeavyCreationModuleTests(unittest.TestCase):
    def setUp(self):
        self.modules = json.loads(HEAVY_CATALOG.read_text(encoding="utf-8"))

    def test_inventory_and_creation_loaders_preserve_retail_donors(self):
        donor = SimpleNamespace(groupID=538, categoryID=7, published=True, marketGroupID=1)
        inventory = {row["sourceTypeID"]: donor for row in self.modules}
        loader = loader_for(inventory)
        namespace = {
            "Types": loader,
            "GetName": lambda type_id: f"stock name {type_id}",
            "GetDescription": lambda type_id: f"stock description {type_id}",
        }
        creation_donor = SimpleNamespace(behavior="industry", system="stowage_crafting")
        creation = {row["sourceTypeID"]: creation_donor for row in self.modules}
        creation_loader = loader_for(creation)
        target = "frontier.creation.common.data_loader"
        with patch.dict(sys.modules, {target: SimpleNamespace(CreationModulesLoader=creation_loader)}):
            adapter._evejs_install_heavy_creation_types(namespace, self.modules)

        for module in self.modules:
            type_id = module["typeID"]
            source_id = module["sourceTypeID"]
            with self.subTest(type=type_id):
                item = loader.GetData()[type_id]
                self.assertIs(loader.GetData()[source_id], donor)
                self.assertEqual(namespace["GetName"](str(type_id)), module["name"])
                self.assertEqual(namespace["GetDescription"](type_id), module["description"])
                for name in ("mass", "volume", "graphicID", "iconID"):
                    self.assertEqual(getattr(item, name), module[name])
                self.assertEqual(item.groupID, donor.groupID)
                self.assertEqual(item.categoryID, donor.categoryID)
                self.assertFalse(item.published)
                fitting = creation_loader.GetData()[type_id]
                self.assertIs(creation_loader.GetData()[source_id], creation_donor)
                self.assertEqual(vars(fitting.occupancy), module["occupancy"])
                self.assertEqual((fitting.behavior, fitting.system), ("industry", "stowage_crafting"))
        self.assertEqual(namespace["GetName"](97517), "stock name 97517")
        self.assertEqual(namespace["GetDescription"](97518), "stock description 97518")
        self.assertEqual(set(inventory), {97517, 97518})
        self.assertEqual(set(creation), {97517, 97518})

    def test_higher_grid_cost_preserves_cpu_and_online_effect_after_a_bad_row(self):
        attributes = [SimpleNamespace(attributeID=30, value=0.1), SimpleNamespace(attributeID=50, value=0)]
        effects = [SimpleNamespace(effectID=16, isDefault=False)]
        donor = SimpleNamespace(dogmaAttributes=attributes, dogmaEffects=effects)
        rows = {row["sourceTypeID"]: donor for row in self.modules}
        loader = loader_for(rows)
        broken_module = {"typeID": 190000099, "sourceTypeID": 5, "powerGrid": 0.5}
        adapter._evejs_install_heavy_creation_dogma({"TypeDogma": loader}, [broken_module, *self.modules])
        with self.assertLogs(adapter.__name__, "ERROR"):
            overlay = loader.GetData()
        self.assertIs(overlay, loader.GetData())
        self.assertNotIn(broken_module["typeID"], overlay)
        for module in self.modules:
            type_id = module["typeID"]
            row = overlay[type_id]
            self.assertEqual(row.typeID, type_id)
            self.assertEqual({attr.attributeID: attr.value for attr in row.dogmaAttributes}, {30: 0.5, 50: 0})
            self.assertIs(row.dogmaEffects, effects)
            self.assertIs(overlay[module["sourceTypeID"]], donor)
        self.assertEqual(attributes[0].value, 0.1)
