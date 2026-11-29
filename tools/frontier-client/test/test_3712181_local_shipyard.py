"""Verify the scoped shipyard UI and the native 3712181 recipe model."""

import functools
from hashlib import file_digest, sha256
import json
import marshal
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory
from types import CodeType, FunctionType, ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import local_shipyard_3712181_adapter as adapter
import patch_3712181_local_shipyard as patcher
import assembly_construction_3712181_adapter as construction
from verify_3693609_stage import EXPECTED_PATCHED_MEMBERS, verify_archive


RETAIL = (Path(__file__).resolve().parents[3]
          / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp")
DONOR = Path(__file__).resolve().parents[3] / "server/src/services/frontier/industryStaticData.json"
MINI_BERTH = 88069
BERTH = 88070
HEAVY_BERTH = 88071
NETWORK_NODE = 88092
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


def build_definition(type_id, site_id, cost, *, enabled=True):
    return {"type_id": type_id, "construction_site_type_id": site_id,
            "construction_cost": cost, "build_enabled": enabled}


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
    def test_verified_archive_changes_only_the_declared_members(self):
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
            native = native_module(archive, "frontier/base_building/client/build/browse_mode/view_mode.pyc")
            threaded = native_module(archive, "threadutils/__init__.pyc")["threaded"]
        threadutils = SimpleNamespace(threaded=FunctionType(
            threaded, {"functools": functools, "uthread": SimpleNamespace(start_tasklet=lambda task, *args: task(*args))},
        ))
        expanded = creation_profile()
        expanded["facilities"][1]["build_enabled"] = False
        expanded["shelters"] = [{"facility_type_id": type_id, "build_enabled": True}
                                for type_id in (SHELTER, HEAVY_SHELTER, 87097)]
        scope, remote = runtime(expanded)
        retail_depots = {type_id: depot for type_id, _, depot, *_ in CREATION_BERTH_RECIPES.values() if depot is not None}
        shelter_depots = {SHELTER: 91709, HEAVY_SHELTER: 91710}
        field_printer = 87162
        site_types = {MINI_BERTH: 91705, BERTH: 91706, HEAVY_BERTH: 91707, 87160: 91751,
                      **retail_depots, **shelter_depots, 87097: 99999, field_printer: 91753}
        published = {87160, *retail_depots}
        pack_requirements = {MINI_BERTH: 9, 87568: 10, 97520: 11}
        costs = {91705: {84180: 5, 84182: 20, 84210: 10}, 91709: {89089: 20}, 91710: {89089: 130},
                 **{depot: {77811: 5} for depot in retail_depots.values()}}
        scope.update(
            evetypes=SimpleNamespace(IsPublished=lambda type_id: type_id in published),
            BuildEntryController=SimpleNamespace,
            inv_const=SimpleNamespace(typeNetworkNode=NETWORK_NODE),
            get_portable_assembly_types=lambda: (field_printer,),
            get_construction_site_type_ids=lambda: tuple(site_types.values()),
            get_assembly_site_type_ids_dict=lambda _: site_types,
            get_construction_cost=lambda type_id: costs.get(type_id, {}),
            get_building_pack_for_type_id=pack_requirements.get,
            threadutils=threadutils,
        )
        browse = type("BrowseViewMode", (), {
            "_initialize_build_entries": FunctionType(native["_initialize_build_entries"], scope),
            "_update_claimed_packs": threadutils.threaded(FunctionType(native["_update_claimed_packs"], scope)),
        })
        scope["BrowseViewMode"] = browse
        adapter._evejs_install_local_shipyard(scope, "build")
        view = browse()
        view._service_manager = scope["sm"]
        view._session = scope["session"]
        view._build_entries = []
        view._build_mode_controller = SimpleNamespace(is_zone_owner=True)
        view._smart_assembly_service = SimpleNamespace(get_energy_usage=Mock())
        view._building_service = SimpleNamespace(get_claimed_packs=lambda: ())
        for name in ("_on_entry_clicked", "_update_placement_rule", "_update_available_materials"):
            setattr(view, name, Mock())
        view._initialize_build_entries()
        self.assertEqual([entry.type_id for entry in view._build_entries],
                         [NETWORK_NODE, MINI_BERTH, HEAVY_BERTH, 87160, *retail_depots, *shelter_depots])
        card = view._build_entries[1]
        self.assertEqual(card.site_type_id, 91705)
        self.assertEqual(card.required_materials, {84180: 5, 84182: 20, 84210: 10})
        self.assertFalse(card.has_totem_access)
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

        remote.get_local_shipyard_profile.reset_mock()
        catalog = [
            build_definition(NETWORK_NODE, 0, {77811: 100}),
            build_definition(MINI_BERTH, 91705, {84182: 20, 84210: 10}),
            build_definition(field_printer, 0, {77811: 50}),
            build_definition(87568, 0, {89794: 1}),
            build_definition(88102, 0, {89794: 1}),
            build_definition(88103, 0, {89794: 1}, enabled=False),
            build_definition(88104, 0, {89794: True}),
            build_definition(87160, 91751, {77811: 8}, enabled=False),
        ]
        remote.get_local_smart_assembly_build_catalog.return_value = catalog

        def rebuild():
            view._build_entries = []
            view._initialize_build_entries()
            self.assertEqual(len(view._build_entries), len({entry.type_id for entry in view._build_entries}))
            return {entry.type_id: (entry.site_type_id, entry.required_materials) for entry in view._build_entries}

        expected = {NETWORK_NODE: (None, {77811: 100}), MINI_BERTH: (91705, {84182: 20, 84210: 10}),
                    field_printer: (None, {77811: 50}), 87568: (None, {89794: 1}), 88102: (None, {89794: 1}),
                    **{type_id: (depot, costs[depot]) for type_id, depot in retail_depots.items()}}
        self.assertEqual(rebuild(), expected)
        access = {entry.type_id: entry.has_totem_access for entry in view._build_entries}
        self.assertTrue(access[MINI_BERTH])
        self.assertTrue(access[87568])
        self.assertFalse(access[97520])
        self.assertEqual(scope["get_building_pack_for_type_id"](MINI_BERTH), 9)
        view._build_mode_controller.is_zone_owner = False
        self.assertEqual(rebuild(), expected)
        self.assertTrue(scope["evetypes"].IsPublished(87160))
        self.assertFalse(scope["evetypes"].IsPublished(87568))

        catalog[0]["build_enabled"] = False
        expected.pop(NETWORK_NODE)
        self.assertEqual(rebuild(), expected)
        catalog[0].update(build_enabled=True, construction_site_type_id=91713, uses_network_node_placement_mode=True)
        catalog[2].update(construction_site_type_id=91753, uses_network_node_placement_mode=True)
        catalog[3]["construction_site_type_id"] = 91713
        catalog[4]["construction_site_type_id"] = 91713
        catalog[4]["construction_cost"] = {89794: 2}
        catalog.append(build_definition(88082, 91713, {89089: 5}))
        expected.update({NETWORK_NODE: (91713, {77811: 100}), field_printer: (91753, {77811: 50}),
                         87568: (91713, {89794: 1}), 88102: (91713, {89794: 2}), 88082: (91713, {89089: 5})})
        self.assertEqual(rebuild(), expected)
        with ZipFile(RETAIL) as archive:
            build_card = native_module(archive, "frontier/base_building/client/build/browse_mode/build_card.pyc")
        panel = type("BuildInfoPanel", (), {
            "_get_cost_label_text": FunctionType(build_card["_get_cost_label_text"], {}),
        })
        adapter._evejs_install_hybrid_build_cost_label(panel)
        tooltip = panel()
        labels = {}
        for entry in view._build_entries:
            tooltip._controller = entry
            labels[entry.type_id] = tooltip._get_cost_label_text()
        self.assertEqual(labels[NETWORK_NODE], "Build or Placement Cost")
        self.assertEqual(labels[field_printer], "Build or Placement Cost")
        self.assertEqual(labels[87568], "Build Cost")
        remote.get_local_smart_assembly_build_catalog.return_value = []
        self.assertEqual(set(rebuild()), {NETWORK_NODE, 87160, *retail_depots})
        remote.get_local_shipyard_profile.assert_not_called()

    def test_native_build_tabs_show_only_populated_assembly_groups(self):
        with ZipFile(RETAIL) as archive:
            native = native_module(archive, "frontier/base_building/client/build/browse_mode/selection_container.pyc")
        native_groups = (4885, 4848, 4849, 4854, 4851, 4850, 4855, 5021, 5128)
        tabs = Mock()
        scope = {
            "BUILD_GROUPS": native_groups,
            "BUILD_GROUP_TAB_LABELS": {4849: "Storage"},
            "evetypes": SimpleNamespace(GetGroupNameByGroup={4852: "Base Management", 4856: "Mining"}.__getitem__),
            "TabGroup": Mock(return_value=tabs),
            "CategoryTab": object(),
            "uiconst": SimpleNamespace(TOTOP=0, FRAME_BORDER1_CORNER0=0),
            "BuildModeColor": SimpleNamespace(CRUDE_60=0, NEUTRAL_20=0),
            "ScrollContainer": Mock(return_value=SimpleNamespace(scrollbar_horizontal=SimpleNamespace())),
            "Frame": Mock(),
            "Align": SimpleNamespace(TOALL=0),
        }
        scope["_category_tab_label"] = FunctionType(native["_category_tab_label"], scope)
        container = type("BuildModeSelectionContainer", (), {"_layout": FunctionType(native["_layout"], scope)})
        adapter._evejs_add_assembly_build_tabs(container)
        view = container()
        view._on_selected_tab_changed = Mock()
        view._entries_by_group = {4849: [88093], 4852: [87568], 4856: [88102]}
        view._layout()
        self.assertEqual([(call.args[0], call.kwargs["tabID"]) for call in tabs.AddTab.call_args_list],
                         [("Storage", 4849), ("Base Management", 4852), ("Mining", 4856)])
        tabs.AddTab.reset_mock()
        view._entries_by_group = {4849: [88093], 4852: []}
        view._layout()
        tabs.AddTab.assert_called_once_with("Storage", view._cards_container, tabID=4849)
        self.assertIs(scope["BUILD_GROUPS"], native_groups)

    def test_network_node_preview_allows_both_sides_of_owned_zone_and_preserves_collision_checks(self):
        with ZipFile(RETAIL) as archive:
            entity_module = native_module(archive, "frontier/base_building/client/build/placement_mode/entity.pyc")
        near = {}
        positions = {}
        ballpark = SimpleNamespace(
            GetCrDataByFilter=lambda **kw: {i: cr for i, cr in near.items() if kw["filterFunction"](cr)},
            GetBallPosition=positions.__getitem__,
        )
        owned = SimpleNamespace(itemID=12, ownerID=42, typeID=NETWORK_NODE, groupID=4885,
                                assembly_status=1, component_activate=(False, None))
        near[12], positions[12] = owned, (80000, 0, 0)

        def validate_position(candidate_position, nearby_bases, nearby_stargates, min_base_distance):
            for candidates, distance, reason in ((nearby_bases, min_base_distance, "base"),
                                                 (nearby_stargates, 360000, "gate")):
                for position, cr_data in candidates:
                    if sum((a - b) ** 2 for a, b in zip(candidate_position, position)) < distance ** 2:
                        return SimpleNamespace(ok=False, reason=reason, item_id=cr_data.itemID,
                                               type_id=cr_data.typeID, min_distance=distance,
                                               distance=0, distance_to_clear=distance)
            return SimpleNamespace(ok=True)

        env = {
            "placement_rules": SimpleNamespace(validate_position=validate_position),
            "GetGroupID": {NETWORK_NODE: 4885, 87162: 4885}.__getitem__,
            "inv_const": SimpleNamespace(typeNetworkNode=NETWORK_NODE, groupCore=4885, groupStargate=10),
            "NN_MIN_DISTANCE_FROM_BASE": 360000,
            "MIN_DISTANCE_FROM_BASE": 80000,
            "_as_position_tuple": tuple,
            "DeploymentConflict": lambda reason, *args: reason,
        }
        env["_get_spatial_objects"] = FunctionType(entity_module["_get_spatial_objects"], env)
        entity_type = type("DeploymentEntity", (), {
            "_get_advisory_conflict": FunctionType(entity_module["_get_advisory_conflict"], env),
            "find_deployment_conflict": FunctionType(entity_module["find_deployment_conflict"], {
                "get_deployment_conflict_for_balls": Mock(return_value="collision"),
            }),
        })
        entity = entity_type()
        entity.type_id = NETWORK_NODE
        entity._use_network_node_grid = False
        entity.ballpark = ballpark
        entity.get_local_position = lambda _: (0, 0, 0)
        entity._michelle = SimpleNamespace(GetMyPosition=lambda: (0, 0, 0))
        entity._get_entity_data = Mock()
        entity._get_balls_and_cr_data_in_range = Mock()
        self.assertEqual(entity._get_advisory_conflict(NETWORK_NODE, (0, 0, 0), ballpark), "base")

        session = SimpleNamespace(charid=42)
        context = SimpleNamespace(session=session, character_id=42, type_ids={NETWORK_NODE})
        adapter._evejs_install_hybrid_node_preview(entity_type, context)
        self.assertIsNone(entity._get_advisory_conflict(NETWORK_NODE, (0, 0, 0), ballpark))
        self.assertEqual(entity.find_deployment_conflict(), "collision")
        self.assertIsNone(entity._get_advisory_conflict(NETWORK_NODE, (-1, 0, 0), ballpark))
        near[13], positions[13] = SimpleNamespace(itemID=13, ownerID=43, typeID=NETWORK_NODE, groupID=4885), (90000, 0, 0)
        self.assertEqual(entity._get_advisory_conflict(NETWORK_NODE, (0, 0, 0), ballpark), "base")
        near.pop(13)
        near[14], positions[14] = SimpleNamespace(itemID=14, typeID=90000, groupID=10), (90000, 0, 0)
        self.assertEqual(entity._get_advisory_conflict(NETWORK_NODE, (0, 0, 0), ballpark), "gate")
        near.pop(14)
        owned.component_activate = (False, 321)
        self.assertEqual(entity._get_advisory_conflict(NETWORK_NODE, (0, 0, 0), ballpark), "base")
        owned.component_activate = (False, None)
        session.charid = 43
        self.assertEqual(entity._get_advisory_conflict(NETWORK_NODE, (0, 0, 0), ballpark), "base")

    def test_shared_site_loads_the_target_sof_model_without_retyping_its_ball(self):
        with ZipFile(RETAIL) as archive:
            member = "eve/client/script/environment/spaceObject/spaceObject.pyc"
            native = native_module(archive, member)
            registry = native_module(archive, "evegraphics/controllers/clientControllerRegistry.pyc")
            build_mode = native_module(archive, "evegraphics/controllers/deployableBuildMode.pyc")
        render_targets = {11001: 87568, 11002: 88102, 11003: 88082}
        remote = SimpleNamespace(get_local_construction_site_render_types=Mock(
            side_effect=lambda ids: {key: render_targets[key] for key in ids if key in render_targets},
        ))
        manager = SimpleNamespace(RemoteSvc=Mock(return_value=remote))
        graphics = SimpleNamespace(BuildSOFDNAFromTypeID=lambda type_id, **kwargs: f"sof:{type_id}")
        scope = {"gfxutils": graphics}
        ball_class = type("SpaceObject", (), {
            "GetDNA": FunctionType(native["GetDNA"], scope),
            "GetTypeID": FunctionType(native["GetTypeID"], {}),
            "_LoadModelResource": FunctionType(native["_LoadModelResource"], {}, argdefs=(None, None)),
        })
        scope["SpaceObject"] = ball_class
        construction._evejs_install_assembly_construction(scope, patcher.MEMBERS[member][0])

        def site(item_id, site_type_id):
            ball = ball_class()
            ball.id = item_id
            ball.sm = manager
            ball.typeID = None
            ball.typeData = {"typeID": site_type_id}
            ball.logger = Mock()
            ball.spaceObjectFactory = SimpleNamespace(BuildFromDNA=lambda dna: SimpleNamespace(
                dna=dna, controllers=[SimpleNamespace(name="ctrl_deployable")],
            ))
            return ball

        sepulchre = site(11001, 91713)
        lift = site(11002, 91713)
        storage = site(11003, 91713)
        mini_berth = site(11004, 91705)
        model = sepulchre._LoadModelResource()
        self.assertEqual(model.dna, "sof:87568")
        self.assertEqual(lift._LoadModelResource().dna, "sof:88102")
        self.assertEqual(storage._LoadModelResource().dna, "sof:91713")
        self.assertEqual(mini_berth._LoadModelResource().dna, "sof:91705")
        self.assertEqual(sepulchre.GetDNA(), "sof:87568")
        self.assertEqual(sepulchre.GetTypeID(), 91713)
        self.assertEqual(remote.get_local_construction_site_render_types.call_args_list,
                         [call([11001]), call([11002]), call([11003])])
        model_root = SimpleNamespace(model=model, SetControllerVariable=Mock())
        clip = FunctionType(build_mode["StartBuildModeClipped"], {})
        setup = FunctionType(registry["ConstructionSiteSetup"], {"StartBuildModeClipped": clip})
        setup(model_root, None)
        model_root.SetControllerVariable.assert_called_once_with("Phase", 1)
        self.assertEqual((model.clipSphereFactor, model.activationStrength), (1.0, 0.0))

        remote.get_local_construction_site_render_types.side_effect = RuntimeError("older server")
        self.assertEqual(site(11005, 91713).GetDNA(), "sof:91713")

    def test_construction_windows_load_separate_target_costs_on_open_and_reopen(self):
        member = "frontier/base_building/client/construction_site/controllers.pyc"
        with ZipFile(RETAIL) as archive:
            code = marshal.loads(archive.read(member)[16:])
        types = {11001: 91713, 11002: 91713, 11003: 91705, 11004: 91713}
        details = {
            11001: build_definition(87568, 91713, {89794: 1}),
            11002: build_definition(88102, 91713, {89794: 2}),
            11003: build_definition(MINI_BERTH, 91705, {84182: 20, 84210: 10}),
            11004: build_definition(87568, 91705, {89794: 1}),
        }
        for row in details.values():
            row["assembly_type_id"] = row.pop("type_id")

        class DepositController:
            def __init__(self, item_id):
                self._cr_data = SimpleNamespace(typeID=types[item_id])

            @property
            def display_type_id(self):
                return self._display_type_id

        remotes = Mock()
        remotes.get_local_construction_site_details.side_effect = details.get
        dependencies = {
            "evelink.client": SimpleNamespace(owner_link=lambda owner_id: owner_id),
            "frontier.base_building.client.build.util": SimpleNamespace(get_formatted_build_time_for_type_id=str),
            "frontier.base_building.common.build.util": SimpleNamespace(
                get_assembly_type_from_construction={91713: 88082, 91705: MINI_BERTH}.__getitem__,
                get_construction_cost=lambda type_id: (type_id, "native"),
            ),
            "frontier.smart_assemblies.client.assembly_deposit_controller": SimpleNamespace(
                AssemblyDepositController=DepositController,
            ),
            "frontier.smart_assemblies.common.utils.const": SimpleNamespace(
                AssemblyStatus=SimpleNamespace(UNDER_CONSTRUCTION=0),
            ),
            "spacecomponents.common.componentConst": SimpleNamespace(ASSEMBLY_CONSTRUCTION="assemblyConstruction"),
        }
        scope = {"__name__": "_test_construction_site_controller", "sm": Mock(RemoteSvc=Mock(return_value=remotes))}
        with patch.dict(sys.modules, dependencies):
            exec(code, scope)
        construction._evejs_install_assembly_construction(scope, patcher.MEMBERS[member][0])
        controller = scope["AssemblyConstructionController"]
        sepulchre, lift, mini_berth, mismatched = [controller(item_id) for item_id in types]
        self.assertEqual((sepulchre.display_type_id, sepulchre.get_cost()), (87568, {89794: 1}))
        self.assertEqual((lift.display_type_id, lift.get_cost()), (88102, {89794: 2}))
        self.assertEqual((mini_berth.display_type_id, mini_berth.get_cost()), (MINI_BERTH, {84182: 20, 84210: 10}))
        self.assertEqual((mismatched.display_type_id, mismatched.get_cost()), (88082, (88082, "native")))
        sepulchre.get_cost()[89794] = 7
        self.assertEqual(controller(11001).get_cost(), {89794: 1})
        remotes.get_local_construction_site_details.side_effect = RuntimeError("older server")
        fallback = controller(11003)
        self.assertEqual((fallback.display_type_id, fallback.get_cost()), (MINI_BERTH, (MINI_BERTH, "native")))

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
