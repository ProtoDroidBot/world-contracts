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
import patch_3712181_legacy_chemistry as legacy
import patch_3712181_local_shipyard as shipyard
import patch_3712181_optional_production as production
import prepare_3767371_rasp_berth_catalog as preparer


RETAIL = Path(os.environ.get("EVEJS_TEST_3767371_ARCHIVE", TOOLS.parents[2] /
    "EveJS-Frontier/clientbuilds/EF-3767371/EVE Frontier/stillness/code.ccp"))
CATALOG = Path(os.environ.get("EVEJS_TEST_3767371_CATALOG", TOOLS.parents[1] /
    "_local/frontier-catalogs/3767371"))
COST = {98176: 12, 98210: 240, 98214: 1200, 98376: 40, 98381: 4}


class RaspCatalogPreparationTests(unittest.TestCase):
    def test_local_legacy_hulls_are_assigned_only_to_eligible_target_berths(self):
        target = legacy.local_recipe_catalog(legacy.TARGET_BUILD)
        donor = legacy.local_recipe_catalog(legacy.BUILD)
        recipes = {row["recipeID"]: row for row in legacy._read_catalog(legacy.TARGET_LEGACY_SHIPYARD_RECIPES)}
        self.assertEqual({recipe_id: row["facilityTypeIDs"] for recipe_id, row in recipes.items()},
                         {10084213: [88069], 10077799: [88069], 10082431: [88070, 88071],
                          10081810: [88070], 10082427: [88070], 10082483: [88071],
                          10081906: [88071], 10081907: [88071]})
        for recipe_id, recipe in recipes.items():
            self.assertEqual({facility_id for facility_id, rows in target.items() if recipe_id in rows},
                             set(recipe["facilityTypeIDs"]))
            self.assertFalse(any(recipe_id in rows for rows in donor.values()))

    def test_rejects_in_place_and_unknown_source_without_writing(self):
        with tempfile.TemporaryDirectory() as scratch:
            source = Path(scratch) / "stock.ccp"
            output = Path(scratch) / "output.ccp"
            source.write_bytes(b"not the exact retail archive")
            with self.assertRaisesRegex(ValueError, "separate archive output"):
                preparer.prepare_archive(source, source)
            with self.assertRaisesRegex(ValueError, "differs from exact retail"):
                preparer.prepare_archive(source, output)
            self.assertEqual(source.read_bytes(), b"not the exact retail archive")
            self.assertFalse(output.exists())


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(),
                     "Requires CPython 3.12 and the retail 3767371 archive")
class RaspNativeCatalogTests(unittest.TestCase):
    def test_standard_production_adapters_upgrade_the_scoped_archive(self):
        build = preparer.BUILD
        patchers = (legacy, shipyard, production)
        names = {name for patcher in patchers for name in patcher.MEMBERS}
        with tempfile.TemporaryDirectory() as scratch, zipfile.ZipFile(RETAIL) as retail:
            candidate = Path(scratch) / "code.ccp"
            support = {name for name in retail.namelist() if name.startswith("neotype/")}
            originals = {name: retail.read(name) for name in sorted(names | support)}
            with zipfile.ZipFile(candidate, "w") as archive:
                for name, payload in originals.items():
                    archive.writestr(name, payload)
                archive.writestr("untouched.pyc", b"untouched")

            expected = {}
            for patcher in patchers:
                self.assertEqual(patcher.inspect_archive(candidate, build), "source")
                with self.assertRaises(ValueError):
                    patcher.inspect_archive(candidate, 3712181)
                expected.update(patcher.expected_member_hashes(candidate, build))

            prepared = {
                legacy.MEMBER: preparer.patched_member(originals[legacy.MEMBER], preparer.read_recipe()),
                preparer.DEPLOYMENT_MEMBER: preparer.patched_deployment_member(originals[preparer.DEPLOYMENT_MEMBER]),
            }
            with zipfile.ZipFile(candidate, "w") as archive:
                for name, payload in originals.items():
                    archive.writestr(name, prepared.get(name, payload))
                archive.writestr("untouched.pyc", b"untouched")

            self.assertEqual(legacy.inspect_archive(candidate, build), "outdated")
            self.assertEqual(shipyard.inspect_archive(candidate, build), "outdated")
            for patcher in patchers:
                patcher.patch_archive(candidate, build)
                self.assertEqual(patcher.inspect_archive(candidate, build), "patched")
            with zipfile.ZipFile(candidate) as archive:
                self.assertEqual(archive.read("untouched.pyc"), b"untouched")
                self.assertEqual({name: hashlib.sha256(archive.read(name)).hexdigest() for name in names}, expected)

            patched_hash = self.digest(candidate)
            for patcher in patchers:
                patcher.patch_archive(candidate, build)
            self.assertEqual(self.digest(candidate), patched_hash)

            stock = self.stock_tables()
            aliases = legacy._read_catalog("data/fieldChemistryEquivalentFacilities3712181.json")
            for source in aliases.values():
                stock["RecipeFacilitiesData"].setdefault(source, SimpleNamespace(recipes=[]))
            with self.native_environment(candidate, stock):
                from neotype import data, recipecatalog

                self.assertIs(data.get_recipe(31), stock["RecipeData"][31])
                self.assertIn(1010, data.get_recipe_ids_for_facility(87119))
                self.assertTrue(data.is_recipe_facility(88069))
                self.assertTrue(data.is_recipe_facility(88071))
                self.assertEqual(data.get_recipe_max_multiplier(88070, 10098323), 1)
                rows = recipecatalog.read_recipe_rows(10098323)
                self.assertEqual(rows["inputs"], [(i, key, qty) for i, (key, qty) in enumerate(COST.items())])
                transforms = data.RecipeOutputTransformData.GetData()[1010].transforms
                self.assertEqual(next(row.fixedValue for row in transforms if row.propertyID == 142), 447.3265)
                for recipe in legacy._read_catalog(legacy.TARGET_LEGACY_SHIPYARD_RECIPES):
                    recipe_id = recipe["recipeID"]
                    with self.subTest(recipe=recipe_id):
                        self.assertEqual(data.get_recipe_name(recipe_id), recipe["name"])
                        self.assertEqual(recipecatalog.read_recipe_duration(recipe_id), recipe["duration"])
                        rows = recipecatalog.read_recipe_rows(recipe_id)
                        for key in ("inputs", "outputs"):
                            self.assertEqual(rows[key], [(index, row["typeID"], row["quantity"])
                                                         for index, row in enumerate(recipe[key])])
                        for facility_id in (88069, 88070, 88071):
                            eligible = facility_id in recipe["facilityTypeIDs"]
                            self.assertEqual(recipe_id in data.get_recipe_ids_for_facility(facility_id), eligible)
                            if eligible:
                                self.assertEqual(data.get_recipe_max_multiplier(facility_id, recipe_id), recipe["maxMultiplier"])

    def test_previous_target_catalogs_upgrade_with_only_the_catalog_member_changed(self):
        build = legacy.TARGET_BUILD
        first_recipes = {10084213, 10077799, 10082431}
        next_recipes = first_recipes | {10081810, 10082427, 10082483}
        for previous_recipe_ids in (set(), first_recipes, next_recipes):
            load = legacy._read_catalog

            def read_previous_catalog(filename):
                data = load(filename)
                if filename == legacy.TARGET_LEGACY_SHIPYARD_RECIPES:
                    return [row for row in data if row["recipeID"] in previous_recipe_ids]
                return data

            with self.subTest(previous_recipe_ids=previous_recipe_ids), \
                    tempfile.TemporaryDirectory() as scratch, zipfile.ZipFile(RETAIL) as retail:
                candidate = Path(scratch) / "code.ccp"
                with zipfile.ZipFile(candidate, "w") as archive:
                    for name in legacy.MEMBERS:
                        archive.writestr(name, retail.read(name))
                with mock.patch.object(legacy, "_read_catalog", side_effect=read_previous_catalog):
                    legacy.patch_archive(candidate, build)
                with zipfile.ZipFile(candidate) as archive:
                    old = {name: archive.read(name) for name in legacy.MEMBERS}
                self.assertIn(tuple(hashlib.sha256(old[member]).hexdigest() for member in legacy.MEMBERS),
                              legacy.PREVIOUS_TARGET_PATCHED_PAIRS)
                self.assertEqual(legacy.inspect_archive(candidate, build), "outdated")
                legacy.patch_archive(candidate, build)
                self.assertEqual(legacy.inspect_archive(candidate, build), "patched")
                with zipfile.ZipFile(candidate) as archive:
                    self.assertEqual({name for name, member in old.items() if archive.read(name) != member},
                                     {legacy.MEMBER})

    def test_exact_archive_adds_one_native_recipe_and_preserves_stock(self):
        row = preparer.read_recipe()
        with tempfile.TemporaryDirectory() as scratch:
            output = Path(scratch) / "code.ccp"
            preparer.prepare_archive(RETAIL, output)
            preparer.prepare_archive(RETAIL, output, check=True)
            before = self.digest(output)
            with self.assertRaises(FileExistsError):
                preparer.prepare_archive(RETAIL, output)
            self.assertEqual(self.digest(output), before)
            self.assertEqual(self.digest(RETAIL), row["source"]["archiveSHA256"])

            stock = self.stock_tables()
            with self.native_environment(output, stock):
                from neotype import data, recipecatalog, recipeplan

                self.assertEqual(set(data.RecipeFacilitiesData.GetData()), {87119, 88070})
                self.assertEqual(data.get_recipe_ids_for_facility(88070), [10098323])
                self.assertEqual(data.get_recipe_max_multiplier(88070, 10098323), 1)
                self.assertFalse(data.is_recipe_facility(88069))
                self.assertFalse(data.is_recipe_facility(88071))
                self.assertEqual(data.get_recipe_ids_for_facility(87119), [31])
                self.assertIs(data.get_recipe(31), stock["RecipeData"][31])
                self.assertNotIn(88070, stock["RecipeFacilitiesData"])
                self.assertNotIn(10098323, stock["RecipeData"])

                self.assertEqual(data.get_recipe_name(10098323), "message:1059797")
                rows = recipecatalog.read_recipe_rows(10098323)
                self.assertEqual(rows["inputs"], [(i, key, qty) for i, (key, qty) in enumerate(COST.items())])
                self.assertEqual(rows["outputs"], [(0, 98323, 1)])
                slots = {index: {"type_id": type_id, "available_quantity": quantity,
                                 "properties": row["defaultProperties"][str(type_id)], "trait_ids": []}
                         for index, type_id, quantity in rows["inputs"]}
                kinds = {typ: "discrete" for typ in COST}
                duration = recipecatalog.read_recipe_duration(10098323)
                native = recipeplan.plan_recipe(10098323, rows, slots, {0: {}}, kinds, duration,
                                                requested_multiplier=1)
                self.assertEqual(native["duration"], 1800)
                self.assertEqual(native["max_multiplier"], 1)
                self.assertEqual(native["outputs"], {0: {"type_id": 98323, "properties": {}, "quantity": 1, "yield": 1}})

    def test_native_assembly_calls_use_one_lane_and_cargo_delivery(self):
        with zipfile.ZipFile(RETAIL) as archive:
            module = marshal.loads(archive.read("frontier/digitalchemistry/client/facility.pyc")[16:])
        body = next(code for code in module.co_consts
                    if isinstance(code, CodeType) and code.co_name == "AssemblyClientFacility")
        methods = {code.co_name: code for code in body.co_consts if isinstance(code, CodeType)}
        errors = SimpleNamespace(PREVIEW="preview", START="start", COMPLETE="complete", JOBS="jobs")
        scope = {"ErrorHeaders": errors, "_RAISED_BY_COMPLETE": frozenset({"DESTINATION_FULL"})}
        wire = []
        client = SimpleNamespace(facility_id=6001, _call=lambda *args, **kwargs: wire.append((args, kwargs)))
        items = {0: [401], 1: [402]}
        FunctionType(methods["preview"], scope)(client, 10098323, items, 1)
        FunctionType(methods["start"], scope)(client, 10098323, items, 7001, 5, 1)
        FunctionType(methods["get_facility_job"], scope)(client)
        FunctionType(methods["complete"], scope)(client, 7001, 5)
        self.assertEqual([args for args, _ in wire], [
            ("preview", "preview", 6001, 10098323, items, 1),
            ("start", "start", 6001, 10098323, items, 1),
            ("get_facility_job", "jobs", 6001),
            ("complete", "complete", 6001, 7001, 5),
        ])

    @unittest.skipUnless((CATALOG / "manifest.json").is_file(), "Requires the target catalog export")
    def test_target_stock_owner_panels_and_scoped_berth_build_menu(self):
        manifest = json.loads((CATALOG / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["build"], preparer.BUILD)
        self.assertEqual(manifest["archiveSHA256"], preparer.read_recipe()["source"]["archiveSHA256"])

        def table(path, keys=None):
            payload = (CATALOG / path).read_bytes()
            self.assertEqual(hashlib.sha256(payload).hexdigest(), manifest["outputs"][path]["sha256"])
            rows = (json.loads(line) for line in payload.splitlines())
            return {row["_key"]: row for row in rows if keys is None or row["_key"] in keys}

        facilities = table("sidecars/native/recipefacilities.jsonl")
        industry = table("frontierIndustryFacilities.jsonl")
        types = table("types.jsonl", {87119, 88069, 88070, 88071, 91700, 91705, 91706, 91707})
        components = table("spaceComponentsByType.jsonl", {87119, 88069, 88070, 88071})
        portable = table("typeLists.jsonl", {939})[939]["includedTypeIDs"]
        stock = {
            "RecipeFacilitiesData": {type_id: SimpleNamespace(recipes=[SimpleNamespace(**recipe)
                                                                      for recipe in row["recipes"]])
                                     for type_id, row in facilities.items()},
        }
        with tempfile.TemporaryDirectory() as scratch:
            output = Path(scratch) / "code.ccp"
            preparer.prepare_archive(RETAIL, output, berth_deployment=True)
            preparer.prepare_archive(RETAIL, output, check=True, berth_deployment=True)
            with self.assertRaisesRegex(ValueError, "Unexpected prepared archive member"):
                preparer.prepare_archive(RETAIL, output, check=True)

            with zipfile.ZipFile(RETAIL) as archive, self.native_environment(RETAIL, stock):
                from neotype import data
                self.assertEqual(self.owner_panel(archive, data, industry, 88070, is_owner=True), "Industry")
                self.assertEqual(self.owner_panel(archive, data, industry, 87119, is_owner=True), "Chemistry")

            with zipfile.ZipFile(output) as archive, self.native_environment(output, stock):
                from neotype import data
                self.assertEqual(set(data.RecipeFacilitiesData.GetData()), {*facilities, 88070})
                self.assertEqual(len(facilities), 9)
                for type_id, row in facilities.items():
                    self.assertEqual(data.get_recipe_ids_for_facility(type_id),
                                     [recipe["recipeID"] for recipe in row["recipes"]])
                    for recipe in row["recipes"]:
                        self.assertEqual(data.get_recipe_max_multiplier(type_id, recipe["recipeID"]),
                                         recipe["maxMultiplier"])
                self.assertEqual(self.owner_panel(archive, data, industry, 88070, is_owner=True), "Chemistry")
                self.assertEqual(self.owner_panel(archive, data, industry, 87119, is_owner=True), "Chemistry")
                self.assertEqual(self.owner_panel(archive, data, industry, 88070, is_owner=False), "Assembly")
                self.verify_build_menu(archive, types, components, portable)

    def verify_build_menu(self, archive, types, components, portable):
        class BrowseViewMode:
            pass

        self.assertFalse(types[88070]["published"])
        self.assertFalse(types[91706]["published"])
        self.assertNotIn(88070, portable)
        config = {}
        exec(marshal.loads(archive.read("frontier/base_building/common/build/static_data.pyc")[16:]), config)
        self.assertIn(types[88070]["groupID"], config["BUILD_GROUPS"])

        deployables = {key: row["smartDeployable"] for key, row in components.items()}
        site_to_type = {row["constructionSite"]: key for key, row in deployables.items()}
        native_types = SimpleNamespace(
            IsPublished=lambda type_id: types.get(type_id, {}).get("published", False),
            GetGroupID=lambda type_id: types.get(type_id, {}).get("groupID"),
            GetTypeIDsByGroup=lambda group: [row["_key"] for row in types.values() if row["groupID"] == group],
        )
        native_cost = FunctionType(self.code(archive, "frontier/base_building/common/build/util.pyc",
                                             "get_construction_cost"), {
            "evetypes": native_types,
            "inv_const": SimpleNamespace(groupAssemblyConstructionSite=5021),
            "get_assembly_type_from_construction": site_to_type.get,
            "get_space_component_for_type": lambda type_id, _: SimpleNamespace(constructionCost={
                int(key): value for key, value in deployables.get(type_id, {}).get("constructionCost", {}).items()
            }),
            "_CREATION_SHIP_BUILD_RECIPES": {},
            "SMART_DEPLOYABLE": "smartDeployable",
        })
        client_util = "frontier/base_building/client/build/util.pyc"
        native_sites = FunctionType(self.code(archive, client_util, "get_construction_site_type_ids"), {
            "evetypes": native_types, "groupAssemblyConstructionSite": 5021,
        })
        native_site_types = FunctionType(self.code(archive, client_util, "get_assembly_site_type_ids_dict"), {
            "get_assembly_type_from_construction": site_to_type.get,
        })
        scope = {
            "BrowseViewMode": BrowseViewMode,
            "inv_const": SimpleNamespace(typeNetworkNode=88080),
            "BuildEntryController": SimpleNamespace,
            "get_construction_cost": native_cost,
            "get_construction_site_type_ids": native_sites,
            "get_assembly_site_type_ids_dict": native_site_types,
            "get_portable_assembly_types": lambda: portable,
            "get_building_pack_for_type_id": lambda _: None,
            "evetypes": native_types,
        }
        wrapped = marshal.loads(archive.read(preparer.DEPLOYMENT_MEMBER)[16:])
        artifacts = {hashlib.sha256(value).hexdigest(): value for value in wrapped.co_consts if isinstance(value, bytes)}
        original = marshal.loads(artifacts[preparer.DEPLOYMENT_MEMBER_SHA256][16:])
        browse_class = self.child_code(original, "BrowseViewMode")
        for name in ("_initialize_build_entries", "_update_claimed_packs"):
            setattr(BrowseViewMode, name, FunctionType(self.child_code(browse_class, name), scope))
        adapter = next(value for digest, value in artifacts.items() if digest != preparer.DEPLOYMENT_MEMBER_SHA256)
        exec(marshal.loads(adapter), scope)
        scope["_evejs_install_rasp_berth_deployment"](scope)

        authorized = {"type_id": 88070, "construction_site_type_id": 91706, "build_enabled": True,
                      "construction_cost": {89088: 1, 89089: 20}}
        self.assertEqual(native_cost(91706), authorized["construction_cost"])
        cases = {
            "authorized": ([authorized], True),
            "role denied": ([dict(authorized, build_enabled=False)], False),
            "wrong site": ([dict(authorized, construction_site_type_id=91707)], False),
            "wrong cost": ([dict(authorized, construction_cost={89089: 20})], False),
            "other berth": ([dict(authorized, type_id=88069)], False),
            "target unavailable": (None, False),
            "old server": (AttributeError("unknown RPC"), False),
        }
        for name, (rows, exposes_berth) in cases.items():
            with self.subTest(name=name):
                read_catalog = mock.Mock(side_effect=rows if isinstance(rows, Exception) else None,
                                         return_value=rows)
                menu = BrowseViewMode()
                menu._build_entries = []
                menu._session = SimpleNamespace(charid=1001)
                menu._service_manager = SimpleNamespace(RemoteSvc=mock.Mock(return_value=SimpleNamespace(
                    get_local_smart_assembly_build_catalog=read_catalog)))
                menu._build_mode_controller = SimpleNamespace(is_zone_owner=False)
                menu._smart_assembly_service = SimpleNamespace(get_energy_usage=mock.Mock())
                menu._building_service = SimpleNamespace(get_claimed_packs=mock.Mock(return_value=[]))
                menu._update_placement_rule = mock.Mock()
                menu._update_available_materials = mock.Mock()
                menu._on_entry_clicked = mock.Mock()
                menu._initialize_build_entries()
                entries = {entry.type_id: entry for entry in menu._build_entries}
                self.assertIn(88080, entries)
                self.assertIn(87119, entries)
                self.assertNotIn(88069, entries)
                self.assertNotIn(88071, entries)
                self.assertEqual(88070 in entries, exposes_berth)
                if exposes_berth:
                    self.assertEqual(entries[88070].site_type_id, 91706)
                    self.assertEqual(entries[88070].required_materials, authorized["construction_cost"])
                    self.assertIs(entries[88070].on_click, menu._on_entry_clicked)
                    self.assertTrue(entries[88070].has_totem_access)
                menu._update_available_materials.assert_called_once()
                menu._building_service.get_claimed_packs.assert_called_once()
                read_catalog.assert_called_once()
                menu._initialize_build_entries()
                menu._update_available_materials.assert_called_once()
                read_catalog.assert_called_once()
                self.assertFalse(native_types.IsPublished(88070))
                self.assertFalse(native_types.IsPublished(91706))

    @classmethod
    def owner_panel(cls, archive, data, industry, type_id, *, is_owner):
        industry_check = FunctionType(cls.code(archive, "frontier/industry/common/utility.pyc", "is_industry_facility"), {
            "data_loader": SimpleNamespace(get_facilities=lambda: industry),
        })
        layout = FunctionType(cls.code(archive, "frontier/smart_assemblies/client/window/window.pyc", "_layout",
                                       "AssemblyDockablePanel"), {
            "is_industry_facility": industry_check,
            "is_recipe_facility": data.is_recipe_facility,
            "DigitalChemistryRecipePage": lambda **_: "Chemistry",
            "IndustryFacilityPage": lambda **_: "Industry",
            "ContainerAutoSize": lambda **_: "Assembly",
            "RecipePageController": SimpleNamespace,
            "HasSmartStorageUnitComponent": lambda _: False,
            "Align": SimpleNamespace(TOALL=1, CENTER_STRETCH_VERTICAL=2, TOLEFT=3),
        })
        panel = SimpleNamespace(
            controller=SimpleNamespace(is_owner=is_owner, type_id=type_id, item_id=6001),
            sr=SimpleNamespace(main=object()), main_container=None,
            _teardown_storage_coupler=mock.Mock(), _construct_base_configuration=mock.Mock(),
            _construct_main=mock.Mock(), _construct_ship_cargo=mock.Mock(),
        )
        layout(panel)
        return panel.main_container

    @classmethod
    def code(cls, archive, member, name, class_name=None):
        module = marshal.loads(archive.read(member)[16:])
        return cls.child_code(cls.child_code(module, class_name) if class_name else module, name)

    @staticmethod
    def child_code(parent, name):
        return next(value for value in parent.co_consts if isinstance(value, CodeType) and value.co_name == name)

    @staticmethod
    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    @staticmethod
    def stock_tables():
        return {
            "RecipeData": {31: SimpleNamespace(duration=1, nameID=999, recipeType="manufacturing")},
            "RecipeFacilitiesData": {87119: SimpleNamespace(recipes=[SimpleNamespace(recipeID=31, maxMultiplier=5)])},
        }

    @staticmethod
    def native_environment(archive, stock):
        class BuiltDataLoader:
            @classmethod
            def GetData(cls):
                return stock.get(cls.__name__, {})

        def memoize(func=None, **_kwargs):
            return func if callable(func) else lambda wrapped: wrapped

        modules = {
            "localization": SimpleNamespace(GetByMessageID=lambda message_id: f"message:{message_id}"),
            "caching": ModuleType("caching"),
            "caching.memoize": SimpleNamespace(Memoize=memoize),
            "fsdBuiltData": ModuleType("fsdBuiltData"),
            "fsdBuiltData.common": ModuleType("fsdBuiltData.common"),
            "fsdBuiltData.common.base": SimpleNamespace(BuiltDataLoader=BuiltDataLoader),
            "evetypes": SimpleNamespace(),
        }
        return mock.patch.multiple(sys, path=[str(archive), *sys.path], modules={**sys.modules, **modules})


if __name__ == "__main__":
    unittest.main()
