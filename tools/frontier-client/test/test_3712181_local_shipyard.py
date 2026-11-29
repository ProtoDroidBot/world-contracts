"""Verify the scoped Mini Berth UI and the native 3712181 recipe model."""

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
MINI_BERTH = 88069
REFLEX = 87847
RUNNER = 84216
REFLEX_RECIPE = 1009
RUNNER_RECIPE = 10084216


def recipe(blueprint_id, output):
    def slot(type_id, amount, runs):
        return {"type_id": type_id, "quantity_per_run": amount, "max_storable_quantity": amount * runs}

    definition = {
        "blueprint_id": blueprint_id,
        "run_time": 50,
        "inputs": {78418: slot(78418, 1, 6), 84182: slot(84182, 12, 6), 89258: slot(89258, 20, 6)},
        "outputs": {output: slot(output, 1, 1)},
    }
    content = json.dumps(definition, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return dict(definition, content_hash=sha256(content.encode()).hexdigest())


def profile(*, build=True, production=True, recipes=None):
    return {"facility_type_id": MINI_BERTH, "build_enabled": build, "production_enabled": production,
            "blueprints": recipes if recipes is not None else [recipe(REFLEX_RECIPE, REFLEX), recipe(RUNNER_RECIPE, RUNNER)]}


def runtime(result):
    remote = Mock()
    remote.get_local_shipyard_profile.return_value = result
    session = SimpleNamespace(charid=42, sid="test")
    return {"sm": SimpleNamespace(RemoteSvc=Mock(return_value=remote)), "session": session}, remote


def industry_namespace(result):
    scope, remote = runtime(result)
    native = {MINI_BERTH: SimpleNamespace(blueprints=[]), 88070: SimpleNamespace(blueprints=[])}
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
        self.assertIs(scope["get_facility_data"](88070), native[88070])
        remote.get_local_shipyard_profile.assert_not_called()

        facility = scope["get_facility_data"](MINI_BERTH)
        self.assertEqual([row.blueprintID for row in facility.blueprints], [REFLEX_RECIPE, RUNNER_RECIPE])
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

    def test_native_build_menu_creates_the_authored_site_card(self):
        with ZipFile(RETAIL) as archive:
            native_module = marshal.loads(archive.read("frontier/base_building/client/build/browse_mode/view_mode.pyc")[16:])
        initialize = next(code for code in code_objects(native_module) if code.co_name == "_initialize_build_entries")
        scope, _ = runtime(profile())
        scope.update(
            evetypes=SimpleNamespace(IsPublished=lambda type_id: type_id == 87160),
            BuildEntryController=SimpleNamespace,
            inv_const=SimpleNamespace(typeNetworkNode=88063),
            get_portable_assembly_types=lambda: (),
            get_construction_site_type_ids=lambda: (91705, 91706, 91751),
            get_assembly_site_type_ids_dict=lambda _: {MINI_BERTH: 91705, 88070: 91706, 87160: 91751},
            get_construction_cost=lambda type_id: {84180: 5, 84182: 20, 84210: 10} if type_id == 91705 else {},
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
        self.assertEqual([entry.type_id for entry in view._build_entries], [88063, MINI_BERTH, 87160])
        card = view._build_entries[1]
        self.assertEqual(card.site_type_id, 91705)
        self.assertEqual(card.required_materials, {84180: 5, 84182: 20, 84210: 10})
        self.assertIs(card.on_click, view._on_entry_clicked)

    def test_native_industry_reconstructs_the_projected_content_hash(self):
        with ZipFile(RETAIL) as archive:
            model_code = marshal.loads(archive.read("frontier/industry/common/model.pyc")[16:])
            utility_code = marshal.loads(archive.read("frontier/industry/common/utility.pyc")[16:])
        model = ModuleType("_local_shipyard_test_model")
        with patch.dict(sys.modules, {model.__name__: model}):
            exec(model_code, model.__dict__)
        definitions = [recipe(REFLEX_RECIPE, REFLEX), recipe(RUNNER_RECIPE, RUNNER)]
        scope, _, _ = industry_namespace(profile(recipes=definitions))
        native_globals = dict(vars(model), data_loader=SimpleNamespace(**scope))
        native_functions = {code.co_name: code for code in code_objects(utility_code)}
        native_globals["_construct_item_slots"] = FunctionType(native_functions["_construct_item_slots"], native_globals)
        construct = FunctionType(native_functions["_construct_blueprints_for_facility"], native_globals)
        blueprints = construct(scope["get_facility_data"](MINI_BERTH))
        self.assertEqual({key: value.content_hash for key, value in blueprints.items()},
                         {value["blueprint_id"]: value["content_hash"] for value in definitions})


if __name__ == "__main__":
    unittest.main()
