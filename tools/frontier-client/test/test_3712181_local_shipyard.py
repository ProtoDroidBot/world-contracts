"""Verify the scoped shipyard UI and the native 3712181 recipe model."""

from hashlib import file_digest, sha256
import json
import marshal
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory
from types import CodeType, FunctionType, ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import local_shipyard_3712181_adapter as adapter
import patch_3712181_local_shipyard as patcher
from verify_3693609_stage import EXPECTED_PATCHED_MEMBERS, verify_archive


RETAIL = (Path(__file__).resolve().parents[3]
          / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp")
DONOR = Path(__file__).resolve().parents[3] / "server/src/services/frontier/industryStaticData.json"
MINI_BERTH = 88069
BERTH = 88070
HEAVY_BERTH = 88071
SHELTER = 88093
HEAVY_SHELTER = 88094
REFLEX = 87847
RUNNER = 84216
REFLEX_RECIPE = 1009
RUNNER_RECIPE = 10084216
CREATION_BERTH_RECIPES = {
    10097520: (97520, "Reiver", 96050, 60, {98214: 30, 98376: 3, 98210: 18, 98381: 1}),
    10095276: (95276, "LAI", 97511, 300, {98214: 300, 98376: 10, 98210: 60, 98381: 2, 98176: 4}),
    10098269: (98269, "EREV", 98460, 1200, {98214: 1200, 98376: 40, 98210: 240, 98381: 4, 98176: 12}),
    10098324: (98324, "VATRA", 98461, 1500, {98214: 1500, 98376: 50, 98210: 300, 98381: 4, 98176: 16, 98185: 20}),
    10098323: (98323, "RASP", None, 1800, {98214: 1800, 98376: 60, 98210: 360, 98381: 6, 98176: 18}),
    10095968: (95968, "Creation", None, 90, {98214: 45, 98376: 5, 98210: 24, 98381: 1}),
    10097521: (97521, "Refuge Ship", None, 120, {98214: 60, 98376: 6, 98210: 36, 98381: 1, 98176: 2}),
    10095735: (95735, "OLD Refuge Ship", None, 360, {98214: 360, 98376: 14, 98210: 84, 98381: 2, 98176: 6}),
    10097231: (97231, "Thunderdome Brawler", None, 360, {98214: 360, 98376: 13, 98210: 78, 98381: 3, 98176: 6}),
    10097232: (97232, "Thunderdome Ranger", None, 360, {98214: 360, 98376: 13, 98210: 78, 98381: 3, 98176: 6}),
    10097233: (97233, "Racetrack Runner", None, 330, {98214: 330, 98376: 12, 98210: 72, 98381: 3, 98176: 5}),
}


def recipe(blueprint_id, output, run_time=50, costs=None, input_runs=6):
    def slot(type_id, amount, runs):
        return {"type_id": type_id, "quantity_per_run": amount, "max_storable_quantity": amount * runs}

    costs = costs if costs is not None else {78418: 1, 84182: 12, 89258: 20}
    definition = {
        "blueprint_id": blueprint_id,
        "run_time": run_time,
        "inputs": {type_id: slot(type_id, quantity, input_runs) for type_id, quantity in costs.items()},
        "outputs": {output: slot(output, 1, 1)},
    }
    return dict(definition, content_hash=blueprint_hash(definition))


def blueprint_hash(definition):
    content = json.dumps(definition, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(content.encode()).hexdigest()


def profile(*, build=True, production=True, recipes=None):
    return {"facility_type_id": MINI_BERTH, "build_enabled": build, "production_enabled": production,
            "blueprints": recipes if recipes is not None else [recipe(REFLEX_RECIPE, REFLEX), recipe(RUNNER_RECIPE, RUNNER)]}


def expanded_profile():
    catalog = json.loads(DONOR.read_text(encoding="utf-8"))

    def slots(items, runs):
        return {row["typeID"]: {"type_id": row["typeID"], "quantity_per_run": row["quantity"],
                                "max_storable_quantity": row["quantity"] * runs} for row in items}

    def donor_recipe(assignment):
        blueprint_id = assignment["blueprintID"]
        blueprint = catalog["blueprints"][str(blueprint_id)]
        data = {"blueprint_id": blueprint_id, "run_time": blueprint["runTime"],
                "inputs": slots(blueprint["inputs"], assignment["maxInputRuns"]),
                "outputs": slots(blueprint["outputs"], assignment["maxOutputRuns"])}
        return dict(data, primary_type_id=blueprint["primaryTypeID"], content_hash=blueprint_hash(data))

    facilities = [dict(profile(recipes=[donor_recipe(row) for row in catalog["facilities"][str(type_id)]["blueprints"]]),
                       facility_type_id=type_id) for type_id in (MINI_BERTH, BERTH, HEAVY_BERTH)]
    facilities[0]["blueprints"].append(dict(recipe(RUNNER_RECIPE, RUNNER), primary_type_id=RUNNER))
    facilities[1]["blueprints"].append(next(row for row in facilities[2]["blueprints"] if row["blueprint_id"] == 1233))
    return dict(profile(), facilities=facilities)


def creation_profile():
    expanded = expanded_profile()
    regular_berth = next(row for row in expanded["facilities"] if row["facility_type_id"] == BERTH)
    for blueprint_id, (type_id, _, _, run_time, costs) in CREATION_BERTH_RECIPES.items():
        blueprint = recipe(blueprint_id, type_id, run_time, costs, input_runs=1)
        regular_berth["blueprints"].append(dict(blueprint, primary_type_id=type_id))
    return expanded


def runtime(result):
    remote = Mock()
    remote.get_local_shipyard_profile.return_value = result
    session = SimpleNamespace(charid=42, sid="test")
    return {"sm": SimpleNamespace(RemoteSvc=Mock(return_value=remote)), "session": session}, remote


def industry_namespace(result):
    scope, remote = runtime(result)
    native = {type_id: SimpleNamespace(blueprints=[]) for type_id in (MINI_BERTH, BERTH, HEAVY_BERTH, 87119)}
    scope.update(get_facility_data=native.__getitem__, get_blueprint_data={1495: "native"}.__getitem__)
    adapter._evejs_install_local_shipyard(scope, "industry")
    return scope, remote, native


class ShipyardAdapterTests(unittest.TestCase):
    def test_build_menu_only_relaxes_publication_when_server_allows_mini_berth(self):
        for state, visible in [(profile(), [MINI_BERTH, 87160]), (profile(build=False), [87160]), (None, [87160])]:
            with self.subTest(state=state):
                scope, remote = runtime(state)
                native_types = SimpleNamespace(IsPublished=lambda type_id: type_id == 87160)
                scope["evetypes"] = native_types
                exec("class BrowseViewMode:\n"
                     "    def _initialize_build_entries(self):\n"
                     "        self._build_entries = [type_id for type_id in (88069, 88070, 87484, 87160)\n"
                     "                               if evetypes.IsPublished(type_id)]\n", scope)
                adapter._evejs_install_local_shipyard(scope, "build")
                view = scope["BrowseViewMode"]()
                view._service_manager = scope["sm"]
                view._session = scope["session"]
                view._build_entries = []
                view._initialize_build_entries()
                self.assertEqual(view._build_entries, visible)
                self.assertIs(scope["evetypes"], native_types)
                self.assertFalse(native_types.IsPublished(MINI_BERTH))
                remote.get_local_shipyard_profile.assert_called_once_with()

    def test_preserves_native_data_and_displays_enabled_mini_berth_recipe(self):
        scope, remote, native = industry_namespace(profile())
        self.assertEqual(scope["get_blueprint_data"](1495), "native")
        self.assertIs(scope["get_facility_data"](87119), native[87119])
        remote.get_local_shipyard_profile.assert_not_called()

        facility = scope["get_facility_data"](MINI_BERTH)
        self.assertEqual([row.blueprintID for row in facility.blueprints], [REFLEX_RECIPE, RUNNER_RECIPE])
        self.assertIs(scope["get_facility_data"](BERTH), native[BERTH])
        runner = scope["get_blueprint_data"](RUNNER_RECIPE)
        self.assertEqual(runner.primaryTypeID, RUNNER)
        self.assertEqual(facility.blueprints[1].maxInputRuns, 6)
        self.assertEqual(facility.blueprints[1].maxOutputRuns, 1)
        self.assertEqual([(item.typeID, item.quantity) for item in runner.outputs], [(RUNNER, 1)])
        remote.get_local_shipyard_profile.assert_called_once_with()

    def test_rollback_hides_choices_but_preserves_recovery_metadata(self):
        scope, remote, native = industry_namespace(profile(build=False, production=False))
        self.assertIs(scope["get_facility_data"](MINI_BERTH), native[MINI_BERTH])
        self.assertEqual(scope["get_blueprint_data"](RUNNER_RECIPE).primaryTypeID, RUNNER)

        scope["session"].charid = 0
        with self.assertRaises(KeyError):
            scope["get_blueprint_data"](RUNNER_RECIPE)
        remote.get_local_shipyard_profile.assert_called_once_with()

    def test_expanded_assignments_preserve_exact_legacy_outputs_and_recovery(self):
        expanded = expanded_profile()
        expanded["facilities"][2]["production_enabled"] = False
        scope, remote, native = industry_namespace(expanded)

        def assigned_ids(type_id):
            return {row.blueprintID for row in scope["get_facility_data"](type_id).blueprints}

        self.assertEqual(assigned_ids(MINI_BERTH), {1009, 1224, 1226, 1227, 1470, 1471, RUNNER_RECIPE})
        self.assertEqual(assigned_ids(BERTH), {1228, 1229, 1230, 1231, 1232, 1233, 1483})
        self.assertIs(scope["get_facility_data"](HEAVY_BERTH), native[HEAVY_BERTH])
        self.assertEqual(scope["get_blueprint_data"](1224).primaryTypeID, 87848)
        self.assertEqual(scope["get_blueprint_data"](1483).primaryTypeID, 82425)
        self.assertEqual(scope["get_blueprint_data"](1233).primaryTypeID, 82430)
        self.assertEqual(scope["get_blueprint_data"](1234).primaryTypeID, 81611)
        remote.get_local_shipyard_profile.assert_called_once_with()

    def test_malformed_recipe_leaves_other_choice_and_lookup_failure_preserves_native(self):
        corrupt = dict(recipe(REFLEX_RECIPE, REFLEX), content_hash="wrong")
        scope, remote, native = industry_namespace(profile(recipes=[corrupt, recipe(RUNNER_RECIPE, RUNNER)]))
        facility = scope["get_facility_data"](MINI_BERTH)
        self.assertEqual([row.blueprintID for row in facility.blueprints], [RUNNER_RECIPE])
        with self.assertRaises(KeyError):
            scope["get_blueprint_data"](REFLEX_RECIPE)

        scope["session"].sid = "reconnected"
        remote.get_local_shipyard_profile.side_effect = RuntimeError("old deployment service")
        self.assertIs(scope["get_facility_data"](MINI_BERTH), native[MINI_BERTH])
        with self.assertRaises(KeyError):
            scope["get_blueprint_data"](RUNNER_RECIPE)


def code_objects(code):
    yield code
    for child in code.co_consts:
        if isinstance(child, CodeType):
            yield from code_objects(child)


def native_module(archive, name):
    return {code.co_name: code for code in code_objects(marshal.loads(archive.read(name)[16:]))}


def archive_hash(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(),
                     "Requires CPython 3.12 and the retail 3712181 archive")
class NativeShipyardAdapterTests(unittest.TestCase):
    def test_verified_archive_changes_only_the_two_declared_members(self):
        original_hash = archive_hash(RETAIL)
        with TemporaryDirectory() as folder:
            candidate = Path(folder) / "code.ccp"
            copyfile(RETAIL, candidate)
            self.assertEqual(patcher.inspect_archive(candidate), "source")
            patcher.patch_archive(candidate)
            self.assertEqual(patcher.inspect_archive(candidate), "patched")
            expected = {name: EXPECTED_PATCHED_MEMBERS[patcher.BUILD][name] for name in patcher.MEMBERS}
            verify_archive(RETAIL, candidate, expected, patcher.BUILD)
            first_patch = archive_hash(candidate)
            patcher.patch_archive(candidate)
            self.assertEqual(archive_hash(candidate), first_patch)
        self.assertEqual(archive_hash(RETAIL), original_hash)

    def test_native_build_menu_creates_only_server_enabled_site_cards(self):
        with ZipFile(RETAIL) as archive:
            initialize = native_module(archive, "frontier/base_building/client/build/browse_mode/view_mode.pyc")[
                "_initialize_build_entries"]
        expanded = creation_profile()
        expanded["facilities"][1]["build_enabled"] = False
        expanded["shelters"] = [{"facility_type_id": type_id, "build_enabled": True}
                                for type_id in (SHELTER, HEAVY_SHELTER, 87097)]
        scope, _ = runtime(expanded)
        retail_depots = {type_id: depot for type_id, _, depot, *_ in CREATION_BERTH_RECIPES.values() if depot is not None}
        shelter_depots = {SHELTER: 91709, HEAVY_SHELTER: 91710}
        site_types = {MINI_BERTH: 91705, BERTH: 91706, HEAVY_BERTH: 91707, 87160: 91751,
                      **retail_depots, **shelter_depots, 87097: 99999}
        published = {87160, *retail_depots}
        costs = {91705: {84180: 5, 84182: 20, 84210: 10}, 91709: {89089: 20}, 91710: {89089: 130}}
        scope.update(
            evetypes=SimpleNamespace(IsPublished=lambda type_id: type_id in published),
            BuildEntryController=SimpleNamespace,
            inv_const=SimpleNamespace(typeNetworkNode=88063),
            get_portable_assembly_types=lambda: (),
            get_construction_site_type_ids=lambda: tuple(site_types.values()),
            get_assembly_site_type_ids_dict=lambda _: site_types,
            get_construction_cost=lambda type_id: costs.get(type_id, {}),
        )
        browse = type("BrowseViewMode", (), {"_initialize_build_entries": FunctionType(initialize, scope)})
        scope["BrowseViewMode"] = browse
        adapter._evejs_install_local_shipyard(scope, "build")
        view = browse()
        view._service_manager = scope["sm"]
        view._session = scope["session"]
        view._build_entries = []
        view._build_mode_controller = SimpleNamespace(is_zone_owner=True)
        view._smart_assembly_service = SimpleNamespace(get_energy_usage=Mock())
        for name in ("_on_entry_clicked", "_update_placement_rule", "_update_available_materials", "_update_claimed_packs"):
            setattr(view, name, Mock())
        view._initialize_build_entries()
        self.assertEqual([entry.type_id for entry in view._build_entries],
                         [88063, MINI_BERTH, HEAVY_BERTH, 87160, *retail_depots, *shelter_depots])
        card = view._build_entries[1]
        self.assertEqual(card.site_type_id, 91705)
        self.assertEqual(card.required_materials, {84180: 5, 84182: 20, 84210: 10})
        self.assertIs(card.on_click, view._on_entry_clicked)
        self.assertEqual(view._build_entries[2].site_type_id, 91707)
        for entry in view._build_entries[4:]:
            self.assertEqual(entry.site_type_id, site_types[entry.type_id])
        self.assertEqual([entry.required_materials for entry in view._build_entries[-2:]],
                         [{89089: 20}, {89089: 130}])

        expanded["shelters"][0]["build_enabled"] = False
        view._build_entries = []
        view._initialize_build_entries()
        self.assertNotIn(SHELTER, [entry.type_id for entry in view._build_entries])
        self.assertIn(HEAVY_SHELTER, [entry.type_id for entry in view._build_entries])

    def test_native_industry_reconstructs_the_projected_content_hash(self):
        with ZipFile(RETAIL) as archive:
            model_code = marshal.loads(archive.read("frontier/industry/common/model.pyc")[16:])
            native_functions = native_module(archive, "frontier/industry/common/utility.pyc")
            native_ui = native_module(archive, "frontier/industry/client/utility.pyc")
        model = ModuleType("_local_shipyard_test_model")
        with patch.dict(sys.modules, {model.__name__: model}):
            exec(model_code, model.__dict__)
        expanded = creation_profile()
        scope, _, _ = industry_namespace(expanded)
        native_globals = dict(vars(model), data_loader=SimpleNamespace(**scope))
        native_globals["_construct_item_slots"] = FunctionType(native_functions["_construct_item_slots"], native_globals)
        construct = FunctionType(native_functions["_construct_blueprints_for_facility"], native_globals)
        restored = {}
        for facility in expanded["facilities"]:
            type_id = facility["facility_type_id"]
            blueprints = construct(scope["get_facility_data"](type_id))
            restored[type_id] = blueprints
            self.assertEqual({key: value.content_hash for key, value in blueprints.items()},
                             {value["blueprint_id"]: value["content_hash"] for value in facility["blueprints"]})
        self.assertEqual(restored[BERTH][1233], restored[HEAVY_BERTH][1233])

        names = {type_id: name for type_id, name, *_ in CREATION_BERTH_RECIPES.values()}
        ui_globals = {"get_blueprint_data": scope["get_blueprint_data"],
                      "evetypes": SimpleNamespace(GetName=names.__getitem__, GetCategoryID=lambda _: 6)}
        native_name = FunctionType(native_ui["get_blueprint_name"], ui_globals)
        native_category = FunctionType(native_ui["get_blueprint_category_id"], ui_globals)
        for blueprint_id, (type_id, name, _, run_time, costs) in CREATION_BERTH_RECIPES.items():
            self.assertNotIn(blueprint_id, restored[MINI_BERTH])
            self.assertNotIn(blueprint_id, restored[HEAVY_BERTH])
            blueprint = restored[BERTH][blueprint_id]
            self.assertEqual(blueprint.run_time, run_time)
            self.assertEqual({key: slot.max_storable_quantity for key, slot in blueprint.inputs.items()}, costs)
            self.assertEqual(set(blueprint.outputs), {type_id})
            self.assertEqual(native_name(blueprint), name)
            self.assertEqual(native_category(blueprint), 6)

    def test_native_station_assemble_accepts_packaged_unpublished_creation_hulls(self):
        with ZipFile(RETAIL) as archive:
            base = native_module(archive, "menucheckers/baseCheckers.pyc")
            offer = native_module(archive, "menucheckers/itemCheckers.pyc")["OfferAssembleShip"]
            assemble = native_module(archive, "eve/client/script/ui/services/menuSvcExtras/invItemFunctions.pyc")[
                "AssembleShip"]
        inventory = SimpleNamespace(IsItemLocked=Mock(return_value=False),
                                    IsItemLocked_NoLock=Mock(return_value=(False,)))
        ship_access = SimpleNamespace(AssembleShip=Mock())
        manager = SimpleNamespace(GetService=Mock(return_value=inventory),
                                  StartService=Mock(return_value=SimpleNamespace(GetShipAccess=lambda: ship_access)))
        items = [SimpleNamespace(itemID=10000000001 + index, typeID=type_id, categoryID=6, groupID=5128, singleton=0)
                 for index, type_id in enumerate((98323, 97233))]
        checks = type("ItemChecker", (), {
            "IsShip": FunctionType(base["IsShip"], {"invConst": SimpleNamespace(categoryShip=6)}),
            "IsSingleton": FunctionType(base["IsSingleton"], {}),
            "IsOwnedByMe": lambda _: True,
            "IsInPilotLocation": lambda _: True,
            "IsDirectlyInPersonalHangar": lambda _: True,
            "OfferAssembleShip": FunctionType(offer, {}),
        })()
        checks.session = SimpleNamespace(IsPilotDocked=lambda: True)
        checks.sm = manager

        for item in items:
            checks.item = item
            self.assertTrue(checks.OfferAssembleShip())
        action = FunctionType(assemble, {"sm": manager,
                                        "cfg": SimpleNamespace(evelocations=SimpleNamespace(RemoveFromKnowLuzers=Mock()))})
        with patch.dict(sys.modules, {"scheduler": SimpleNamespace()}):
            action(items)
        ship_access.AssembleShip.assert_called_once_with([item.itemID for item in items])
        for item in items:
            checks.item = item
            item.singleton = 1
            self.assertFalse(checks.OfferAssembleShip())


if __name__ == "__main__":
    unittest.main()
