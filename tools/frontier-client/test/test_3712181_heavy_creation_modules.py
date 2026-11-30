"""Exercise local Heavy fitting rows and their retail donors."""

import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import heavy_creation_modules_3712181_adapter as adapter
import patch_3712181_creation_presets as patcher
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

    def test_exact_inventory_adapter_exposes_overclocker_as_a_tool(self):
        definition = patcher._module_data()[patcher.TYPE_MEMBER]["overclocker"]
        donor = SimpleNamespace(typeID=11457, groupID=332, categoryID=17, published=True, marketGroupID=1)
        loader = loader_for({11457: donor})
        namespace = {"__name__": __name__, "Types": loader,
                     "GetType": lambda type_id: loader.GetData()[int(type_id)],
                     "Exists": lambda type_id: int(type_id) in loader.GetData(),
                     "RaiseIFNotExists": lambda type_id: loader.GetData()[int(type_id)],
                     "GetName": lambda type_id: f"stock {type_id}",
                     "GetDescription": lambda type_id: f"description {type_id}"}
        creation_loader = loader_for({})
        target = "frontier.creation.common.data_loader"
        with patch.dict(sys.modules, {target: SimpleNamespace(CreationModulesLoader=creation_loader)}):
            for path in (*patcher.TYPE_SUPPORT_SOURCES, patcher.HEAVY_ADAPTER):
                exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), namespace)
            namespace[patcher.TYPE_MODULE[2]](namespace, {
                "overclocker": definition, "creation_modules": [], "published_ship_type_ids": [],
            })

        type_id = definition["typeID"]
        self.assertTrue(namespace["Exists"](type_id))
        self.assertEqual(namespace["GetName"](str(type_id)), "Overclocker")
        self.assertEqual(namespace["GetDescription"](type_id), definition["description"])
        self.assertEqual(namespace["GetName"](190000001), "Cycle Controller I")
        item = namespace["GetType"](type_id)
        self.assertEqual((item.typeID, item.groupID, item.categoryID), (type_id, 332, 17))
        self.assertEqual((item.mass, item.volume, item.iconID), (definition["mass"], definition["volume"], 2225))
        self.assertFalse(item.published)
        self.assertIsNone(item.marketGroupID)
        self.assertIs(namespace["GetType"](11457), donor)
        self.assertNotIn(type_id, creation_loader.GetData())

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

    def test_optional_input_module_uses_the_authored_type_fitting_and_dogma(self):
        data = patcher._module_data()
        module = data[patcher.DOGMA_MEMBER]["optional_input_module"]
        self.assertIn(module, data[patcher.TYPE_MEMBER]["creation_modules"])
        source, type_id = module["sourceTypeID"], module["typeID"]
        types = loader_for({source: SimpleNamespace(groupID=538, categoryID=7)})
        donor = SimpleNamespace(behavior="generic", system="engineering")
        creation = loader_for({source: donor})
        namespace = {"Types": types, "GetName": str, "GetDescription": str}
        with patch.dict(sys.modules, {"frontier.creation.common.data_loader": SimpleNamespace(CreationModulesLoader=creation)}):
            adapter._evejs_install_heavy_creation_types(namespace, [module])
        self.assertEqual(namespace["GetName"](type_id), "Optional Input Module")
        self.assertEqual(types.GetData()[type_id].graphicID, 35860)
        self.assertEqual(vars(creation.GetData()[type_id].occupancy), {"length": 1, "width": 1, "height": 3})
        self.assertEqual(creation.GetData()[type_id].system, "engineering")

        dogma_data = data[patcher.DOGMA_MEMBER]
        dogma = loader_for({source: SimpleNamespace(), dogma_data["exotronic_processor"]["sourceTypeID"]: SimpleNamespace()})
        adapter_module = {"__name__": "test_optional_input_module"}
        exec("\n".join(path.read_text(encoding="utf-8") for path in (*patcher.DOGMA_SUPPORT_SOURCES, patcher.HEAVY_ADAPTER)),
             adapter_module)
        adapter_module["_evejs_install_3712181_creation_dogma"]({"TypeDogma": dogma}, {**dogma_data, "heavy_modules": []})
        row = dogma.GetData()[type_id]
        self.assertEqual({attribute.attributeID: attribute.value for attribute in row.dogmaAttributes}, {30: 1, 50: 5})
        self.assertEqual([(effect.effectID, effect.isDefault) for effect in row.dogmaEffects], [(16, False)])
