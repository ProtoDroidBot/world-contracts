import hashlib
import json
import marshal
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest import mock
import zipfile


TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import legacy_chemistry_3712181_adapter as adapter
import patch_3712181_legacy_chemistry as patcher


RETAIL = TOOLS.parent.parent / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp"
LEGACY = json.loads((patcher.FRONTIER / "industryStaticData.json").read_text(encoding="utf-8"))
STOCK_CHEMISTRY = json.loads((patcher.FRONTIER / "data/chemistry3712181.json").read_text(encoding="utf-8"))
SHIPYARDS = json.loads((patcher.FRONTIER / "data/localShipyardBlueprints3712181.json").read_text(encoding="utf-8"))
RECIPE_IDS = {facility_id: sorted(row["blueprintID"] for row in LEGACY["facilities"][str(facility_id)]["blueprints"])
              for facility_id in (88068, 91978)}
RECIPE_IDS.update({int(facility_id): row["blueprintIDs"] for facility_id, row in SHIPYARDS["facilities"].items()})


def loader_fixture():
    stock = {
        "RecipeData": {80: SimpleNamespace(duration=30, nameID=25, recipeType="manufacturing")},
        "RecipeFacilitiesData": {87119: SimpleNamespace(recipes=[SimpleNamespace(recipeID=80,
                                                                                 maxMultiplier=15)])},
    }

    class BuiltDataLoader:
        @classmethod
        def GetData(cls):
            return stock.get(cls.__name__, {})

    return stock, BuiltDataLoader


class LegacyChemistryDataTests(unittest.TestCase):
    def test_bad_local_recipe_preserves_valid_rows_and_native_data(self):
        stock, base = loader_fixture()
        namespace = {name: type(name, (base,), {}) for name in
                     ("RecipeData", "RecipeInputData", "RecipeOutputData", "RecipeOutputTransformData",
                      "RecipeFacilitiesData")}
        catalog = patcher.local_recipe_catalog()
        catalog[88068][1011] = {"duration": 1}
        with self.assertLogs(adapter.__name__, "ERROR"):
            adapter._evejs_install_legacy_chemistry(namespace, catalog)
        recipes = namespace["RecipeData"].GetData()
        self.assertIs(recipes[80], stock["RecipeData"][80])
        self.assertNotIn(1011, recipes)
        expected = {recipe_id for recipe_ids in RECIPE_IDS.values() for recipe_id in recipe_ids}
        self.assertEqual(set(recipes), {80, *expected} - {1011})
        facilities = namespace["RecipeFacilitiesData"].GetData()
        self.assertIs(facilities[87119], stock["RecipeFacilitiesData"][87119])
        self.assertEqual([row.recipeID for row in facilities[88068].recipes],
                         [recipe_id for recipe_id in RECIPE_IDS[88068] if recipe_id != 1011])


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(),
                     "Requires CPython 3.12 and the retail 3712181 archive")
class LegacyChemistryArchiveTests(unittest.TestCase):
    def test_verified_archive_overlay_routes_native_data_and_keeps_stock_rows(self):
        with zipfile.ZipFile(RETAIL) as retail, tempfile.TemporaryDirectory() as scratch:
            source = retail.read(patcher.MEMBER)
            self.assertEqual(hashlib.sha256(source).hexdigest(), patcher.SOURCE_SHA256)
            archive_path = Path(scratch) / "fixture.ccp"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr(patcher.MEMBER, source)
                archive.writestr("untouched.pyc", b"untouched")
            self.assertEqual(patcher.inspect_archive(archive_path), "source")
            patcher.patch_archive(archive_path)
            self.assertEqual(patcher.inspect_archive(archive_path), "patched")
            first = archive_path.read_bytes()
            patcher.patch_archive(archive_path)
            self.assertEqual(archive_path.read_bytes(), first)
            with zipfile.ZipFile(archive_path) as archive:
                self.assertEqual(archive.read("untouched.pyc"), b"untouched")
                data = self.load_native_data(archive.read(patcher.MEMBER))

            self.assertTrue(data.is_recipe_facility(87119))
            self.assertEqual(data.get_recipe_ids_for_facility(87119), [80])
            self.assertEqual(data.get_recipe_max_multiplier(87119, 80), 15)
            self.assertFalse(data.is_recipe_facility(88093))
            catalog = patcher.local_recipe_catalog()
            self.assertEqual({facility_id: len(rows) for facility_id, rows in catalog.items()},
                             {88068: 117, 91978: 3, 88069: 7, 88070: 18, 88071: 2})
            self.assertEqual(len(set().union(*(set(rows) for rows in catalog.values()))), 146)
            self.assertEqual(catalog[88070][1233], catalog[88071][1233])
            for facility_id, recipe_ids in RECIPE_IDS.items():
                self.assertTrue(data.is_recipe_facility(facility_id))
                self.assertEqual(data.get_recipe_ids_for_facility(facility_id), recipe_ids)
                for recipe_id in recipe_ids:
                    with self.subTest(facility=facility_id, recipe=recipe_id):
                        row = catalog[facility_id][recipe_id]
                        self.assertEqual(data.get_recipe_name(recipe_id), f"message:{row['nameID']}")
                        self.assertEqual(data.get_recipe(recipe_id).duration, row["duration"])
                        self.assertEqual(data.get_recipe(recipe_id).recipeType, "manufacturing")
                        self.assertEqual(data.get_recipe_max_multiplier(facility_id, recipe_id), row["maxMultiplier"])
                        self.assertEqual([(item.inputIndex, item.typeID, item.quantity)
                                          for item in data.get_recipe_inputs(recipe_id)],
                                         [(slot, item["typeID"], item["quantity"])
                                          for slot, item in enumerate(row["inputs"])])
                        self.assertEqual([(item.outputIndex, item.typeID, item.quantity)
                                          for item in data.get_recipe_outputs(recipe_id)],
                                         [(slot, item["typeID"], item["quantity"])
                                          for slot, item in enumerate(row["outputs"])])
            self.check_native_plans(catalog, data)

    def test_known_previous_adapter_upgrades_uncatalogued_bytes_are_rejected(self):
        with zipfile.ZipFile(RETAIL) as retail, tempfile.TemporaryDirectory() as scratch:
            source = retail.read(patcher.MEMBER)
            subset = {88068: {}, 91978: {}}
            with mock.patch.object(patcher, "local_recipe_catalog", return_value=subset):
                previous_member = patcher.patched_member(source)
            previous_hash = hashlib.sha256(previous_member).hexdigest()
            archive_path = Path(scratch) / "previous.ccp"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr(patcher.MEMBER, previous_member)
                archive.writestr("untouched.pyc", b"untouched")
            with self.assertRaisesRegex(ValueError, "differs from the exact"):
                patcher.inspect_archive(archive_path)
            with mock.patch.object(patcher, "PREVIOUS_SHA256", {previous_hash}):
                self.assertEqual(patcher.inspect_archive(archive_path), "outdated")
                patcher.patch_archive(archive_path)
                self.assertEqual(patcher.inspect_archive(archive_path), "patched")
            with zipfile.ZipFile(archive_path) as archive:
                self.assertEqual(archive.read("untouched.pyc"), b"untouched")

    def check_native_plans(self, catalog, data):
        with mock.patch.dict(sys.modules, {"neotype.data": data, "evetypes": SimpleNamespace()}), \
                mock.patch.object(sys, "path", [str(RETAIL), *sys.path]):
            from neotype.recipecatalog import read_recipe_duration, read_recipe_rows
            from neotype.recipeplan import plan_recipe

            kinds = {row["typeID"]: row["quantityKind"] for row in STOCK_CHEMISTRY["types"]
                     if row["quantityKind"] is not None}
            defaults = {int(type_id): {int(prop): value for prop, value in row.items()}
                        for type_id, row in STOCK_CHEMISTRY["defaultProperties"].items()}
            ranges = {int(type_id): {int(prop): (bound["min"], bound["max"]) for prop, bound in row.items()}
                      for type_id, row in STOCK_CHEMISTRY["propertyRanges"].items()}
            for recipes in catalog.values():
                for recipe_id, recipe in recipes.items():
                    with self.subTest(recipe=recipe_id):
                        rows = read_recipe_rows(recipe_id)
                        slots = {slot: {"type_id": type_id, "available_quantity": quantity,
                                        "properties": defaults.get(type_id, {}),
                                        "trait_ids": []} for slot, type_id, quantity in rows["inputs"]}
                        bounds = {slot: ranges.get(type_id, {}) for slot, type_id, _ in rows["outputs"]}
                        recipe_kinds = {type_id: kinds.get(type_id) for _, type_id, _ in rows["inputs"] + rows["outputs"]}
                        plan = plan_recipe(recipe_id, rows, slots, bounds, recipe_kinds, read_recipe_duration(recipe_id),
                                           requested_multiplier=1)
                        self.assertEqual(plan["duration"], recipe["duration"])
                        self.assertEqual([material["consumed"] for material in plan["inputs"].values()],
                                         [item["quantity"] for item in recipe["inputs"]])
                        self.assertEqual([output["type_id"] for output in plan["outputs"].values()],
                                         [item["typeID"] for item in recipe["outputs"]])
                        self.assertEqual([output["quantity"] for output in plan["outputs"].values()],
                                         [item["quantity"] for item in recipe["outputs"]])
                        for output in plan["outputs"].values():
                            type_id = output["type_id"]
                            self.assertEqual(output["properties"],
                                             {prop: defaults[type_id][prop] for prop in ranges.get(type_id, {})})

    def load_native_data(self, payload):
        _, base = loader_fixture()

        def memoize(func=None, **kwargs):
            return func if callable(func) else lambda wrapped: wrapped

        stubs = {
            "localization": SimpleNamespace(GetByMessageID=lambda message_id: f"message:{message_id}"),
            "caching": ModuleType("caching"),
            "caching.memoize": SimpleNamespace(Memoize=memoize),
            "fsdBuiltData": ModuleType("fsdBuiltData"),
            "fsdBuiltData.common": ModuleType("fsdBuiltData.common"),
            "fsdBuiltData.common.base": SimpleNamespace(BuiltDataLoader=base),
        }
        data = ModuleType("neotype.data")
        with mock.patch.dict(sys.modules, stubs):
            exec(marshal.loads(payload[16:]), vars(data))
        return data
