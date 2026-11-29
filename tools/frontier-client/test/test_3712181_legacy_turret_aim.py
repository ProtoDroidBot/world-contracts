"""Verify the 3712181 legacy turret types use the retail Skillshot pipeline."""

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
import legacy_turret_aim_3712181_adapter as adapter
import patch_3712181_reflex_creation as patcher
import frontier_windows_client as core
from verify_3693609_stage import verify_archive


AUTOCANNON = 92402
AMMOLESS_MINER = 73194
THREADER = 88425
EM_DISINTEGRATOR = 82034
SHIP_ID = 50
MODULE_ID = 51
HIGH_SLOT = 27
CREATION_FITTING = 183
CREATION_MODULE_CHARGE = 184
RETAIL = Path(__file__).resolve().parents[3] / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp"


def _code_objects(code):
    yield code
    for child in code.co_consts:
        if isinstance(child, CodeType):
            yield from _code_objects(child)


class LegacyAimUnitTests(unittest.TestCase):
    def setUp(self):
        self.catalog = patcher._load_box_catalog(patcher.BOX_CATALOG_PATH.read_bytes())

    def test_existing_profiles_preserved_and_donor_failures_isolated(self):
        existing = object()
        mining = object()
        namespace = {"_PROFILES": {95503: mining, AUTOCANNON: existing}, "TYPE_CRUDE_EXTRACTOR": 95503}
        catalog = {**self.catalog, "legacy_turret_type_ids": [AUTOCANNON, 92403, AMMOLESS_MINER]}
        with self.assertLogs(adapter.__name__, level="ERROR"):
            adapter._evejs_register_legacy_turret_aim_profiles(namespace, catalog)
        self.assertIs(namespace["_PROFILES"][AUTOCANNON], existing)
        self.assertIs(namespace["_PROFILES"][AMMOLESS_MINER], mining)

    def test_default_ordinary_turret_activation_selects_native_aim_mode(self):
        normal_calls = []
        module = SimpleNamespace(typeID=AUTOCANNON, locationID=SHIP_ID, flagID=HIGH_SLOT)

        class Manager:
            invitems = {MODULE_ID: module}

            def GetDefaultEffect(self, _type_id):
                return SimpleNamespace(effectName="projectileFired")

            def Activate(self, *args):
                normal_calls.append(args)
                return "stock Dogma"

        system = SimpleNamespace(can_activate=Mock(return_value=True), active_mode_key=None,
                                 focused_module_id=None, toggle_focused_fire=Mock(), activate=Mock())
        services = SimpleNamespace(GetService=Mock(return_value=SimpleNamespace(get_skill_shot_system=lambda: system)))
        session = SimpleNamespace(shipid=SHIP_ID, solarsystemid=1)
        adapter._evejs_route_legacy_turret_godma_activation({"StateManager": Manager, "sm": services, "session": session},
                                                        self.catalog)
        modes = ModuleType("frontier.skillshot.client.mode")
        modes.get_skill_shot_mode_key = Mock(return_value="normal native aim")
        beta = ModuleType("frontier.skillshot.beta")
        beta.skill_shot_enabled = SimpleNamespace(is_enabled=Mock(return_value=True))
        manager = Manager()
        with patch.dict(sys.modules, {modes.__name__: modes, beta.__name__: beta}):
            self.assertIsNone(manager.Activate(MODULE_ID, "projectileFired", 99, 1000))
            system.activate.assert_called_once_with("normal native aim", focused_module_id=MODULE_ID)
            self.assertEqual(normal_calls, [])
            system.active_mode_key = "normal native aim"
            system.focused_module_id = MODULE_ID
            self.assertIsNone(manager.Activate(MODULE_ID, "projectileFired", 99, 1000))
            system.toggle_focused_fire.assert_called_once_with()
            self.assertEqual(manager.Activate(MODULE_ID, "online", None, 0), "stock Dogma")
            module.flagID = 5
            self.assertEqual(manager.Activate(MODULE_ID, "projectileFired", None, 0), "stock Dogma")
            module.flagID = HIGH_SLOT
            beta.skill_shot_enabled.is_enabled.return_value = False
            self.assertEqual(manager.Activate(MODULE_ID, "projectileFired", None, 0), "stock Dogma")
        self.assertEqual(normal_calls, [(MODULE_ID, "online", None, 0), (MODULE_ID, "projectileFired", None, 0),
                                        (MODULE_ID, "projectileFired", None, 0)])

    def test_held_beam_charge_gate_only_exempts_audited_miners(self):
        state = SimpleNamespace(GetSubLocation=Mock(return_value=None))
        module = SimpleNamespace(typeID=AMMOLESS_MINER, locationID=SHIP_ID, flagID=HIGH_SLOT)

        class Unit:
            module_id = MODULE_ID
            _godma = SimpleNamespace(GetItem=lambda _: module, GetStateManager=lambda: state)
            _session = SimpleNamespace(shipid=SHIP_ID)
            native_result = False

            def _has_loaded_charge(self):
                return self.native_result

        adapter._evejs_handle_legacy_held_beam_charge({"HeldBeamFireUnit": Unit}, self.catalog)
        unit = Unit()
        self.assertTrue(unit._has_loaded_charge())
        module.flagID = CREATION_FITTING
        self.assertTrue(unit._has_loaded_charge())
        module.locationID = 9876
        self.assertFalse(unit._has_loaded_charge())
        module.typeID = THREADER
        module.locationID = SHIP_ID
        module.flagID = HIGH_SLOT
        self.assertFalse(unit._has_loaded_charge())
        state.GetSubLocation.assert_called_once_with(SHIP_ID, HIGH_SLOT)
        state.GetSubLocation.return_value = SimpleNamespace(quantity=3)
        self.assertTrue(unit._has_loaded_charge())
        module.typeID = EM_DISINTEGRATOR
        self.assertTrue(unit._has_loaded_charge())
        state.GetSubLocation.return_value = SimpleNamespace(quantity=0)
        self.assertFalse(unit._has_loaded_charge())
        state.GetSubLocation.return_value = None
        self.assertFalse(unit._has_loaded_charge())
        module.flagID = CREATION_FITTING
        self.assertFalse(unit._has_loaded_charge())
        unit.native_result = True
        self.assertTrue(unit._has_loaded_charge())


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(), "Requires retail 3712181 and CPython 3.12")
class NativeAimTests(unittest.TestCase):
    def test_default_3712181_archive_and_legacy_aim_can_be_staged_together(self):
        with TemporaryDirectory() as scratch:
            default = Path(scratch) / "default.ccp"
            candidate = Path(scratch) / "candidate.ccp"
            copyfile(RETAIL, default)
            expected_states = core.expected_code_states(patcher.BUILD, "patched")
            self.assertEqual(core.patch_code_archive(default, patcher.BUILD), expected_states)
            self.assertEqual(patcher.inspect_archive(default), "source")
            copyfile(default, candidate)
            self.assertEqual(patcher.patch_archive(candidate), "patched")
            self.assertEqual(core.code_patch_states(candidate, patcher.BUILD), expected_states)
            verify_archive(default, candidate, patcher.expected_member_hashes(RETAIL), patcher.BUILD)

    def test_native_effect_uses_the_original_turret_and_receiver_muzzle(self):
        with ZipFile(RETAIL) as retail:
            body = marshal.loads(retail.read("eve/client/script/environment/effects/skillshot.pyc")[16:])
        methods = {code.co_name: FunctionType(code, {}) for code in _code_objects(body)
                   if code.co_qualname in ("_SkillShotSession.setup", "_SkillShotSession._get_weapon_muzzle_offset")}
        muzzle = (1.0, 2.5, -3.0)
        hardpoint = SimpleNamespace(hardpoint_type="weapon", attached_item_id=MODULE_ID,
                                    position=SimpleNamespace(as_tuple=lambda: muzzle))
        turret = SimpleNamespace(SetSourceSpaceObject=Mock())
        ship = SimpleNamespace(FitHardpoints=Mock(), fitted=True, modules={MODULE_ID: turret},
                               _composition=SimpleNamespace(hardpoints=[hardpoint]))
        effect = SimpleNamespace(ship_id=SHIP_ID, module_id=MODULE_ID, turret_set=None,
                                 _fx_sequencer=SimpleNamespace(GetBall=lambda _: ship),
                                 charge_visuals=SimpleNamespace(swap_firing_effect=Mock()), _set_hit_surface=Mock(),
                                 _should_use_center_stretch_fallback=Mock(return_value=False),
                                 _setup_endpoint=Mock(return_value=True), _apply_is_hitting=Mock())
        self.assertTrue(methods["setup"](effect, (0.0, 0.0, 0.0), 999, True))
        self.assertIs(effect.turret_set, turret)
        self.assertEqual(methods["_get_weapon_muzzle_offset"](effect, ship), muzzle)
        ship.FitHardpoints.assert_called_once_with(blocking=True)
        effect.charge_visuals.swap_firing_effect.assert_called_once_with(turret)

    def test_native_profile_mode_and_fitted_item_selection_for_both_ship_models(self):
        with ZipFile(RETAIL) as retail:
            profile_code = marshal.loads(retail.read(patcher.AIM_PROFILE_MEMBER)[16:])
            modes_code = marshal.loads(retail.read("frontier/skillshot/client/mode/__init__.pyc")[16:])
            controller_code = marshal.loads(retail.read("frontier/skillshot/client/controller.pyc")[16:])
            interactor_code = marshal.loads(retail.read("frontier/hud/action_bar/module/interactor.pyc")[16:])
        profile_module = ModuleType("evejs_test_retail_skillshot_profile")
        catalog = patcher._load_box_catalog(patcher.BOX_CATALOG_PATH.read_bytes())
        with patch.dict(sys.modules, {profile_module.__name__: profile_module}):
            exec(profile_code, profile_module.__dict__)
            native_profiles = dict(profile_module._PROFILES)
            adapter._evejs_register_legacy_turret_aim_profiles(profile_module.__dict__, catalog)
        modes_globals = {**profile_module.__dict__, "AUTO_CANNON_MODE_KEY": "autocannon",
                         "HELD_BEAM_MODE_KEY": "beam", "REMOTE_REPAIR_MODE_KEY": "repair"}
        get_mode = FunctionType(next(code for code in _code_objects(modes_code)
                                     if code.co_name == "get_skill_shot_mode_key"), modes_globals)
        disintegrators = {
            81656, 81657, 82034, 82090, 82091, 82094, 82095, 82106, 82107, 93795, 93796, 93797, 93798, 93799, 93800,
        }
        self.assertEqual(set(catalog["legacy_disintegrator_turret_type_ids"]), disintegrators)
        mining = set(catalog["legacy_mining_turret_type_ids"])
        for type_id in catalog["legacy_turret_type_ids"]:
            with self.subTest(type_id=type_id):
                self.assertEqual(get_mode(type_id), "beam" if type_id in mining | disintegrators else "autocannon")
                donor = profile_module.TYPE_AUTOCANNON
                if type_id in mining:
                    donor = profile_module.TYPE_CRUDE_EXTRACTOR
                elif type_id in disintegrators:
                    donor = profile_module.TYPE_SMALL_COMBAT_LASER
                self.assertIs(profile_module._PROFILES[type_id], native_profiles[donor])
        self.assertEqual(len(catalog["legacy_turret_type_ids"]), 160)
        for type_id, profile in native_profiles.items():
            self.assertIs(profile_module._PROFILES[type_id], profile)
        self.assertIsNone(get_mode(77753))

        interactor_globals = {"skill_shot_enabled": SimpleNamespace(is_enabled=lambda: True),
                              "get_skill_shot_mode_key": get_mode}
        toggle_mode = FunctionType(next(code for code in _code_objects(interactor_code)
                                        if code.co_name == "_toggle_skill_shot_mode"), interactor_globals)
        converted_system = SimpleNamespace(active_mode_key=None, activate=Mock())
        converted = SimpleNamespace(_module=SimpleNamespace(item_id=MODULE_ID, type_id=EM_DISINTEGRATOR),
                                    _skill_shot_system=converted_system, _scanner_state=None)
        self.assertTrue(toggle_mode(converted))
        converted_system.activate.assert_called_once_with("beam", focused_module_id=MODULE_ID)

        flags = (HIGH_SLOT, CREATION_FITTING, 5, 5, HIGH_SLOT)
        rows = [SimpleNamespace(itemID=item_id, typeID=type_id, flagID=flag)
                for item_id, type_id, flag in zip(range(5), (
                    AUTOCANNON, EM_DISINTEGRATOR, AUTOCANNON, THREADER, EM_DISINTEGRATOR,
                ), flags)]
        ship_inventory = SimpleNamespace(List=lambda: rows)
        cache = SimpleNamespace(GetInventoryFromId=lambda _: ship_inventory)
        services = SimpleNamespace(GetService=lambda _: cache)
        controller_globals = {**profile_module.__dict__, "session": SimpleNamespace(shipid=SHIP_ID),
                              "_SKILL_SHOT_MODULE_FLAGS": (*range(27, 35), CREATION_FITTING)}
        methods = {
            code.co_name: FunctionType(code, controller_globals) for code in _code_objects(controller_code)
            if code.co_name in ("_find_fitted_modules", "_find_fitted_skill_shot_module_ids", "_find_fitted_held_beam_module_ids")
        }
        controller = type("Controller", (), {**methods, "_service_manager": services, "module_id": 1})()
        self.assertEqual(controller._find_fitted_skill_shot_module_ids([0, 2]), [0])
        self.assertEqual(controller._find_fitted_held_beam_module_ids(), [1])
        controller.module_id = 4
        self.assertEqual(controller._find_fitted_held_beam_module_ids(), [4])

    def test_combat_held_beam_lookup_uses_native_charge_location_for_each_fitting(self):
        with ZipFile(RETAIL) as retail:
            code = marshal.loads(retail.read(patcher.AIM_HELD_BEAM_MEMBER)[16:])
        native_charge_gate = FunctionType(next(value for value in _code_objects(code)
                                               if value.co_name == "_has_loaded_charge"), {
            "flagCreationModuleCharge": CREATION_MODULE_CHARGE, "categoryCharge": 8,
        })
        module = SimpleNamespace(typeID=EM_DISINTEGRATOR, locationID=SHIP_ID, flagID=HIGH_SLOT)
        charges = {(SHIP_ID, HIGH_SLOT): SimpleNamespace(quantity=1)}
        state = SimpleNamespace(GetSubLocation=Mock(side_effect=lambda *location: charges.get(location)),
                                GetItemsInLocation=lambda _: ())
        godma = SimpleNamespace(GetItem=lambda _: module, GetStateManager=lambda: state)
        unit_type = type("HeldBeamFireUnit", (), {"_has_loaded_charge": native_charge_gate, "_godma": godma,
                        "_session": SimpleNamespace(shipid=SHIP_ID), "module_id": MODULE_ID})
        catalog = patcher._load_box_catalog(patcher.BOX_CATALOG_PATH.read_bytes())
        adapter._evejs_handle_legacy_held_beam_charge({"HeldBeamFireUnit": unit_type}, catalog)
        unit = unit_type()
        self.assertTrue(unit._has_loaded_charge())
        state.GetSubLocation.assert_called_once_with(SHIP_ID, HIGH_SLOT)

        module.flagID = CREATION_FITTING
        state.GetSubLocation.reset_mock()
        self.assertFalse(unit._has_loaded_charge())
        state.GetSubLocation.assert_called_once_with(MODULE_ID, CREATION_MODULE_CHARGE)
        charges[MODULE_ID, CREATION_MODULE_CHARGE] = SimpleNamespace(quantity=1)
        self.assertTrue(unit._has_loaded_charge())
