import collections
import hashlib
import json
import marshal
import os
from pathlib import Path
import sys
import tempfile
from types import CodeType, FunctionType, ModuleType, SimpleNamespace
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
PROCESSOR_RECIPE = json.loads((patcher.FRONTIER / "data/exotronicProcessorRecipe3712181.json").read_text(encoding="utf-8"))
OPTIONAL_INPUT_RECIPE = json.loads((patcher.FRONTIER / "data/optionalInputUpgradeRecipe3712181.json").read_text(encoding="utf-8"))
FIELD_ALIASES = {int(key): source for key, source in json.loads((patcher.FRONTIER /
    "data/fieldChemistryEquivalentFacilities3712181.json").read_text(encoding="utf-8")).items()}
FITTED_SOURCES = {int(key): source for key, source in json.loads((patcher.FRONTIER /
    "data/fittedChemistryLegacyFacilities3712181.json").read_text(encoding="utf-8")).items()}
HEAVY_FITTED_SOURCES = {row["typeID"]: row["assemblyTypeID"] for row in json.loads((patcher.FRONTIER /
    "data/heavyCreationModules3712181.json").read_text(encoding="utf-8"))}
PRINTER_REFINERY_TYPES = (87119, 87120, 88063, 88064, 88067)
RECIPE_IDS = {facility_id: sorted(row["blueprintID"] for row in LEGACY["facilities"][str(facility_id)]["blueprints"])
              for facility_id in (88068, 91978, *FIELD_ALIASES, *FIELD_ALIASES.values(), *PRINTER_REFINERY_TYPES)}
for target_id, source_id in FIELD_ALIASES.items():
    RECIPE_IDS[target_id] = list(dict.fromkeys([*RECIPE_IDS[target_id], *RECIPE_IDS[source_id]]))
RECIPE_IDS.update({int(facility_id): row["blueprintIDs"] for facility_id, row in SHIPYARDS["facilities"].items()})
RECIPE_IDS.update({facility_id: RECIPE_IDS[source]
                   for facility_id, source in {**FITTED_SOURCES, **HEAVY_FITTED_SOURCES}.items()})
processor_facility = PROCESSOR_RECIPE["facilityTypeID"]
RECIPE_IDS[processor_facility] = [*RECIPE_IDS[processor_facility], PROCESSOR_RECIPE["recipeID"]]
for facility_id in OPTIONAL_INPUT_RECIPE["facilityTypeIDs"]:
    RECIPE_IDS[facility_id] = [*RECIPE_IDS[facility_id], OPTIONAL_INPUT_RECIPE["recipeID"]]


def loader_fixture():
    stock = {
        "RecipeData": {80: SimpleNamespace(duration=30, nameID=25, name="Hull Repairer", recipeType="manufacturing")},
        "RecipeFacilitiesData": {},
    }
    for source in (*FIELD_ALIASES.values(), *PRINTER_REFINERY_TYPES, *FITTED_SOURCES):
        stock["RecipeFacilitiesData"][source] = SimpleNamespace(recipes=[
            SimpleNamespace(recipeID=int(recipe_id), maxMultiplier=cap)
            for recipe_id, cap in STOCK_CHEMISTRY["facilities"][str(source)].items()
        ])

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
        native_printer = stock["RecipeFacilitiesData"][87119].recipes
        merged_printer = facilities[87119].recipes
        self.assertEqual(merged_printer[:len(native_printer)], native_printer)
        self.assertEqual([row.recipeID for row in merged_printer[len(native_printer):]], RECIPE_IDS[87119])
        self.assertEqual([row.recipeID for row in facilities[88068].recipes],
                         [recipe_id for recipe_id in RECIPE_IDS[88068] if recipe_id != 1011])

    def test_incomplete_native_alias_preserves_valid_rows_and_leaves_stock_unchanged(self):
        stock, base = loader_fixture()
        original = stock["RecipeFacilitiesData"][95302]
        original.recipes.insert(0, SimpleNamespace())
        del stock["RecipeFacilitiesData"][95486]
        namespace = {name: type(name, (base,), {}) for name in
                     ("RecipeData", "RecipeInputData", "RecipeOutputData", "RecipeOutputTransformData",
                      "RecipeFacilitiesData")}
        adapter._evejs_install_legacy_chemistry(namespace, patcher.local_recipe_catalog(), FIELD_ALIASES)
        with self.assertLogs(adapter.__name__, "ERROR"):
            facilities = namespace["RecipeFacilitiesData"].GetData()
        self.assertIs(stock["RecipeFacilitiesData"][95302], original)
        self.assertEqual(facilities[95302].recipes[:len(original.recipes) - 1], original.recipes[1:])
        self.assertEqual([row.recipeID for row in facilities[95302].recipes[len(original.recipes) - 1:]],
                         RECIPE_IDS[95302])
        self.assertEqual(facilities[87162].recipes[len(RECIPE_IDS[87162]):], original.recipes[1:])
        self.assertEqual([row.recipeID for row in facilities[87161].recipes], RECIPE_IDS[87161])


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(),
                     "Requires CPython 3.12 and the retail 3712181 archive")
class LegacyChemistryArchiveTests(unittest.TestCase):
    def test_verified_archive_overlay_routes_native_data_and_keeps_stock_rows(self):
        with zipfile.ZipFile(RETAIL) as retail, tempfile.TemporaryDirectory() as scratch:
            source = retail.read(patcher.MEMBER)
            recipe_source = retail.read(patcher.RECIPE_MEMBER)
            self.assertEqual(hashlib.sha256(source).hexdigest(), patcher.SOURCE_SHA256)
            archive_path = Path(scratch) / "fixture.ccp"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr(patcher.MEMBER, source)
                archive.writestr(patcher.RECIPE_MEMBER, recipe_source)
                archive.writestr("untouched.pyc", b"untouched")
            self.assertEqual(patcher.inspect_archive(archive_path), "source")
            patcher.patch_archive(archive_path)
            self.assertEqual(patcher.inspect_archive(archive_path), "patched")
            first = archive_path.read_bytes()
            patcher.patch_archive(archive_path)
            self.assertEqual(archive_path.read_bytes(), first)
            with zipfile.ZipFile(archive_path) as archive:
                self.assertEqual(archive.read("untouched.pyc"), b"untouched")
                for name, digest in patcher.expected_member_hashes(RETAIL).items():
                    self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), digest)
                data = self.load_native_data(archive.read(patcher.MEMBER))

            self.assertTrue(data.is_recipe_facility(87119))
            self.assertEqual(data.get_recipe_max_multiplier(87119, 80), STOCK_CHEMISTRY["facilities"]["87119"]["80"])
            self.assertFalse(data.is_recipe_facility(88093))
            catalog = patcher.local_recipe_catalog()
            self.assertEqual({facility_id: len(rows) for facility_id, rows in catalog.items()},
                             {88068: 117, 91978: 3, 88069: 7, 88070: 18, 88071: 2, 87161: 26, 87162: 69,
                              87119: 67, 87120: 21, 88063: 38, 88064: 23, 88067: 34, 97517: 32, 97518: 38,
                              190000002: 21, 190000003: 23, 95302: 58, 95486: 22})
            self.assertEqual(len(set().union(*(set(rows) for rows in catalog.values()))), 294)
            self.assertEqual(catalog[88070][1233], catalog[88071][1233])
            local_recipes = {PROCESSOR_RECIPE["recipeID"], OPTIONAL_INPUT_RECIPE["recipeID"]}
            self.assertEqual(catalog[97517], {recipe_id: row for recipe_id, row in catalog[88067].items()
                                             if recipe_id not in local_recipes})
            self.assertEqual(catalog[97518], catalog[88063])
            for fitted_id, source_id in HEAVY_FITTED_SOURCES.items():
                self.assertEqual(catalog[fitted_id], catalog[source_id])
                self.assertTrue(set(data.get_recipe_ids_for_facility(fitted_id)).isdisjoint(
                    map(int, STOCK_CHEMISTRY["facilities"][str(source_id)])))
            for field_id, emergency_id in FIELD_ALIASES.items():
                authored = STOCK_CHEMISTRY["facilities"][str(emergency_id)]
                direct = {row["blueprintID"]: min(row["maxInputRuns"], row["maxOutputRuns"])
                          for row in LEGACY["facilities"][str(field_id)]["blueprints"]}
                self.assertEqual(len(data.get_recipe_ids_for_facility(field_id)), {87161: 97, 87162: 100}[field_id])
                self.assertEqual(len(data.get_recipe_ids_for_facility(emergency_id)), {95302: 89, 95486: 93}[emergency_id])
                for recipe_id, row in catalog[emergency_id].items():
                    self.assertEqual(data.get_recipe_max_multiplier(field_id, recipe_id),
                                     direct.get(recipe_id, row["maxMultiplier"]))
                for recipe_id, cap in authored.items():
                    self.assertEqual(data.get_recipe_max_multiplier(field_id, int(recipe_id)), cap)
            for fitted, heavy in ((97517, 87120), (97518, 88064)):
                heavy_only = set(catalog[heavy]) - set(catalog[FITTED_SOURCES[fitted]])
                self.assertTrue(heavy_only)
                self.assertTrue(heavy_only.isdisjoint(data.get_recipe_ids_for_facility(fitted)))
            self.assertEqual(data.get_recipe(1033).recipeType, "manufacturing")
            self.assertEqual(data.get_recipe(1497).recipeType, "manufacturing")
            self.assertEqual(data.get_recipe(1184).recipeType, "reprocessing")
            for facility_id, recipe_ids in RECIPE_IDS.items():
                self.assertTrue(data.is_recipe_facility(facility_id))
                native_caps = STOCK_CHEMISTRY["facilities"].get(str(FIELD_ALIASES.get(facility_id, facility_id)), {})
                expected = ([*recipe_ids, *map(int, native_caps)] if facility_id in FIELD_ALIASES
                            else [*map(int, native_caps), *recipe_ids])
                self.assertEqual(data.get_recipe_ids_for_facility(facility_id), expected)
                for recipe_id, cap in native_caps.items():
                    self.assertEqual(data.get_recipe_max_multiplier(facility_id, int(recipe_id)), cap)
                for recipe_id in recipe_ids:
                    with self.subTest(facility=facility_id, recipe=recipe_id):
                        row = catalog[facility_id][recipe_id]
                        expected_name = row["name"] if row["nameID"] is None else f"message:{row['nameID']}"
                        self.assertEqual(data.get_recipe_name(recipe_id), expected_name)
                        self.assertEqual(data.get_recipe(recipe_id).duration, row["duration"])
                        self.assertEqual(data.get_recipe(recipe_id).recipeType, row["recipeType"])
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

    def test_exact_pre_upgrade_catalog_adds_optional_input_module_to_deployed_printers(self):
        with zipfile.ZipFile(RETAIL) as retail, tempfile.TemporaryDirectory() as scratch:
            source = retail.read(patcher.MEMBER)
            recipe = patcher.patched_recipe_member(retail.read(patcher.RECIPE_MEMBER))
            with mock.patch.object(patcher, "LOCAL_MANUFACTURING_RECIPES", patcher.LOCAL_MANUFACTURING_RECIPES[:1]):
                previous_catalog = patcher.patched_member(source)
            self.assertEqual(hashlib.sha256(previous_catalog).hexdigest(),
                             "3cca2d16e1a5f77ffb2a22ecf2b09e7b0103f70b8d35379b86975161d0af64f3")
            archive_path = Path(scratch) / "previous.ccp"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr(patcher.MEMBER, previous_catalog)
                archive.writestr(patcher.RECIPE_MEMBER, recipe)
            self.assertEqual(patcher.inspect_archive(archive_path), "outdated")
            patcher.patch_archive(archive_path)
            self.assertEqual(patcher.inspect_archive(archive_path), "patched")
            with zipfile.ZipFile(archive_path) as archive:
                data = self.load_native_data(archive.read(patcher.MEMBER))
                self.assertEqual(archive.read(patcher.RECIPE_MEMBER), recipe)
            recipe_id = OPTIONAL_INPUT_RECIPE["recipeID"]
            self.assertEqual(data.get_recipe_name(recipe_id), "Optional Input Module")
            for facility_id in (87119, 87162, 88067):
                self.assertIn(recipe_id, data.get_recipe_ids_for_facility(facility_id))
                self.assertEqual(data.get_recipe_max_multiplier(facility_id, recipe_id), 5)
            for facility_id in (95302, 97517, 88063):
                self.assertNotIn(recipe_id, data.get_recipe_ids_for_facility(facility_id))

    def test_stock_recipe_slot_reader_loads_the_extended_catalog(self):
        with zipfile.ZipFile(RETAIL) as retail:
            data = self.load_native_data(patcher.patched_member(retail.read(patcher.MEMBER)))
            families = ModuleType("frontier.digitalchemistry.common.families")
            exec(marshal.loads(retail.read(families.__name__.replace(".", "/") + ".pyc")[16:]), vars(families))
            catalog = marshal.loads(retail.read("frontier/digitalchemistry/common/catalog.pyc")[16:])
        body = next(code for code in catalog.co_consts if isinstance(code, CodeType) and code.co_name == "_read_slots")
        read_slots = FunctionType(body, {"collections": collections, "data": data,
                                         "family_of": families.family_of, "RecipeSlot": SimpleNamespace})
        slots = collections.defaultdict(list)
        for slot in read_slots():
            slots[slot.recipe_id].append(slot)
        for recipes in patcher.local_recipe_catalog().values():
            for recipe_id, recipe in recipes.items():
                with self.subTest(recipe=recipe_id):
                    self.assertEqual(data.get_recipe(recipe_id).name, recipe["name"])
                    self.assertEqual([(slot.input_index, slot.type_id, slot.family, slot.product_type_id)
                                      for slot in slots[recipe_id]],
                                     [(index, row["typeID"], families.family_of(recipe["name"]),
                                       recipe["outputs"][0]["typeID"])
                                      for index, row in enumerate(recipe["inputs"])])

    def test_recognized_predecessors_upgrade_and_mixed_members_are_rejected(self):
        with zipfile.ZipFile(RETAIL) as retail, tempfile.TemporaryDirectory() as scratch:
            source = retail.read(patcher.MEMBER)
            recipe_source = retail.read(patcher.RECIPE_MEMBER)
            current_catalog = patcher.patched_member(source)
            patched_recipe = patcher.patched_recipe_member(recipe_source)
            archive_path = Path(scratch) / "previous.ccp"

            def write_archive(catalog, recipe):
                with zipfile.ZipFile(archive_path, "w") as archive:
                    archive.writestr(patcher.MEMBER, catalog)
                    archive.writestr(patcher.RECIPE_MEMBER, recipe)
                    archive.writestr("untouched.pyc", b"untouched")

            subset = {88068: {}, 91978: {}}
            with mock.patch.object(patcher, "local_recipe_catalog", return_value=subset):
                previous_member = patcher.patched_member(source)
            previous_hash = hashlib.sha256(previous_member).hexdigest()
            for catalog, recipe in ((source, patched_recipe), (current_catalog, recipe_source), (previous_member, patched_recipe),
                                    (current_catalog, patched_recipe + b"unknown"), (previous_member, recipe_source)):
                write_archive(catalog, recipe)
                with self.assertRaisesRegex(ValueError, "differs from the exact"):
                    patcher.inspect_archive(archive_path)
            write_archive(previous_member, recipe_source)
            with mock.patch.object(patcher, "PREVIOUS_SHA256", {previous_hash}):
                self.assertEqual(patcher.inspect_archive(archive_path), "outdated")
                patcher.patch_archive(archive_path)
                self.assertEqual(patcher.inspect_archive(archive_path), "patched")
            write_archive(previous_member, patched_recipe)
            predecessor_pair = (previous_hash, hashlib.sha256(patched_recipe).hexdigest())
            with mock.patch.object(patcher, "PREVIOUS_PATCHED_PAIRS", {predecessor_pair}):
                self.assertEqual(patcher.inspect_archive(archive_path), "outdated")
                patcher.patch_archive(archive_path)
                self.assertEqual(patcher.inspect_archive(archive_path), "patched")
            with zipfile.ZipFile(archive_path) as archive:
                self.assertEqual(archive.read(patcher.MEMBER), current_catalog)
                self.assertEqual(archive.read("untouched.pyc"), b"untouched")

    def test_native_ship_recipe_page_discovers_and_selects_saved_heavy_recipe(self):
        def method(name, class_name, method_name, globals_):
            root = marshal.loads(retail.read(name)[16:])
            cls = next(code for code in root.co_consts
                       if isinstance(code, CodeType) and code.co_name == class_name)
            body = next(code for code in cls.co_consts
                        if isinstance(code, CodeType) and code.co_name == method_name)
            return FunctionType(body, globals_)

        with zipfile.ZipFile(RETAIL) as retail:
            data = self.load_native_data(patcher.patched_member(retail.read(patcher.MEMBER)))
            list_ability = "digital_chemistry_list_recipes"
            get_facilities = method("frontier/digitalchemistry/client/recipe_svc.pyc",
                                    "RecipeService", "get_recipe_facilities",
                                    {"data": data, "AbilityId": SimpleNamespace(DIGITAL_CHEMISTRY_LIST_RECIPES=list_ability)})
            load_page = method("frontier/digitalchemistry/client/controller.pyc", "RecipePageController", "load", {})
            modules = {
                type_id: SimpleNamespace(type_id=type_id, abilities={list_ability})
                for type_id in HEAVY_FITTED_SOURCES
            }
            service = SimpleNamespace(creation=SimpleNamespace(get_creation=lambda _: SimpleNamespace(modules=modules)))
            self.assertEqual(get_facilities(service, 1), list(modules.values()))
            for type_id in modules:
                with self.subTest(type=type_id):
                    available = data.get_recipe_ids_for_facility(type_id)
                    recipes = [{"recipe_id": recipe_id, "max_multiplier": data.get_recipe_max_multiplier(type_id, recipe_id)}
                               for recipe_id in available]
                    controller = SimpleNamespace(
                        _facility_id=type_id, facility_job_recipe_id=None, select_recipe=mock.Mock(),
                        _selection_state=SimpleNamespace(recipe_id=available[-1]), refresh_jobs=mock.Mock(),
                        _service=SimpleNamespace(get_recipes=mock.Mock(return_value=recipes)),
                    )
                    load_page(controller)
                    self.assertEqual(controller._recipes, recipes)
                    self.assertIsNone(controller._refusal)
                    controller.refresh_jobs.assert_called_once()
                    controller._service.get_recipes.assert_called_once_with(type_id)
                    controller.select_recipe.assert_called_once_with(available[-1])

    @unittest.skipUnless(os.name == "nt", "Requires the installed Windows 3712181 FSD loaders")
    def test_native_authoring_gate_accepts_crude_extractor_and_preserves_retail_derivations(self):
        def code_at(root, *names):
            for name in names:
                root = next(code for code in root.co_consts if isinstance(code, CodeType) and code.co_name == name)
            return root

        with os.add_dll_directory(str(RETAIL.parent / "bin64")), mock.patch.dict(sys.modules), mock.patch.object(sys, "path", [
                str(TOOLS.parent / "frontier-static"), str(RETAIL.parent / "bin64"), str(RETAIL), *sys.path]):
            from export_chemistry_3712181 import io, load_tables, verify_source
            import neotype
            from neotype import recipereport
            from neotype.rangecheck import RangeValidationError, validate_properties_in_range

            catalog_source = {"archiveSHA256": verify_source(RETAIL.parent, patcher.BUILD), "tables": {}}
            io.dump.install_blue_stub()
            tables, _ = load_tables(RETAIL.parent, catalog_source)
            resource_index = io.helpers.index_rows(RETAIL.parent / "resfileindex.txt")
            raw_tables = {}
            for name, provenance in catalog_source["tables"].items():
                if name not in ("types", "groups"):
                    resource, _ = io.helpers.verify_resource(RETAIL.parent.parent,
                        resource_index[f"res:/staticdata/{name}.fsdbinary"])
                    raw_tables[name] = sys.modules[Path(provenance["loader"]).stem].load(str(resource))

            class VerifiedDataLoader:
                @classmethod
                def GetData(cls):
                    return raw_tables[cls.__name__.removesuffix("Data").lower()]

            evetypes = SimpleNamespace(GetName=lambda type_id: str(type_id),
                GetQuantityKind=lambda type_id: getattr(tables["types"][type_id], "quantityKind", None))
            defaults = {int(type_id): {int(prop): value for prop, value in row.items()}
                        for type_id, row in STOCK_CHEMISTRY["defaultProperties"].items()}
            with zipfile.ZipFile(RETAIL) as retail:
                data = self.load_native_data(patcher.patched_member(retail.read(patcher.MEMBER)), VerifiedDataLoader)
                recipe_source = retail.read(patcher.RECIPE_MEMBER)
                controller = code_at(marshal.loads(retail.read("frontier/digitalchemistry/client/controller.pyc")[16:]),
                                     "RecipePageController")
                error_module = marshal.loads(retail.read("frontier/digitalchemistry/common/errors.pyc")[16:])

            reasons = {"__name__": "native_chemistry_gate"}
            exec(code_at(error_module, "PlanErrorReason"), reasons)
            plan_errors = SimpleNamespace(**{key: value for key, value in reasons.items() if key.isupper()})
            reason = {"__name__": "native_chemistry_gate"}
            exec(code_at(error_module, "InputErrorReason"), reason)
            input_errors = SimpleNamespace(**{key: value for key, value in reason.items() if key.isupper()})
            plan_values = FunctionType(code_at(controller, "_plan_values"), {})
            plan_refusal = FunctionType(code_at(controller, "_plan_refusal"), {
                "RangeValidationError": RangeValidationError, "validate_properties_in_range": validate_properties_in_range,
                "PlanErrorReason": plan_errors,
            })
            rederive = FunctionType(code_at(controller, "_rederive"), {"recipereport": recipereport,
                "get_game_catalog": lambda: SimpleNamespace(default_properties=defaults.get), "InputErrorReason": input_errors})

            def load_planner(payload):
                module = ModuleType("neotype.recipecatalog")
                with mock.patch.object(neotype, "data", data, create=True), mock.patch.dict(sys.modules, {"evetypes": evetypes}):
                    exec(marshal.loads(payload[16:]), vars(module))
                return module

            def evaluate(planner, recipe_id, facility_cap):
                rows = planner.read_recipe_rows(recipe_id)
                outputs = [SimpleNamespace(index=index, declared_ranges={int(prop): (bound["min"], bound["max"])
                    for prop, bound in STOCK_CHEMISTRY["propertyRanges"][str(type_id)].items()},
                    transforms=[SimpleNamespace(property_id=prop) for output, prop, *_ in rows["transforms"] if output == index])
                    for index, type_id, _ in rows["outputs"]]
                model = SimpleNamespace(_rows=rows, _catalog=planner.read_catalog(recipe_id),
                    _description=SimpleNamespace(inputs=rows["inputs"], outputs=outputs), facility_max_multiplier=facility_cap)
                model._plan_values = lambda index: plan_values(model, index)
                model._plan_refusal = lambda: plan_refusal(model)
                model._assignments = {index: SimpleNamespace(type_id=type_id, values=defaults[type_id], quantity=quantity * 7)
                                      for index, type_id, quantity in rows["inputs"]}
                rederive(model)
                return model

            original = load_planner(recipe_source)
            patched = load_planner(patcher.patched_recipe_member(recipe_source))
            cap = data.get_recipe_max_multiplier(87119, 1115)
            before = evaluate(original, 1115, cap)
            after = evaluate(patched, 1115, cap)
            self.assertEqual(before._block_reason, plan_errors.TRANSFORM_MISSING)
            self.assertEqual(set(before._plan_values(0)), {142})
            self.assertIsNone(after._block_reason)
            self.assertEqual(after._plan_values(0), defaults[95503])
            self.assertEqual(after._max_multiplier, 5)
            self.assertEqual(after._rows["inputs"], [(0, 84180, 3), (1, 84210, 5)])
            self.assertEqual(after._rows["outputs"], [(0, 95503, 1)])
            self.assertEqual(patched.read_recipe_duration(1115), 120)
            self.assertNotIn("derivation_errors", after._rows)
            with mock.patch.dict(after._description.outputs[0].declared_ranges, {179: (0, 1)}):
                rederive(after)
                self.assertEqual(after._block_reason, plan_errors.OUTPUT_OUT_OF_RANGE)
            after._assignments[0].quantity = 2
            rederive(after)
            self.assertEqual(after._block_reason, input_errors.NOT_ENOUGH_MATERIAL)
            del after._assignments[0]
            rederive(after)
            self.assertEqual(after._block_reason, input_errors.SLOT_EMPTY)

            control = evaluate(original, 102, 5)
            updated_control = evaluate(patched, 102, 5)
            self.assertIsNone(control._block_reason)
            self.assertIsNone(updated_control._block_reason)
            self.assertEqual(updated_control._rows, control._rows)
            self.assertEqual(updated_control._simulated, control._simulated)
            with mock.patch.object(data, "get_recipe", side_effect=RuntimeError("lookup failed")):
                with self.assertLogs(patched.__name__, "ERROR"):
                    self.assertEqual(patched.read_recipe_rows(1115), before._rows)
                self.assertEqual(patched.read_recipe_rows(102), control._rows)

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

    def load_native_data(self, payload, base=None):
        if base is None:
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
