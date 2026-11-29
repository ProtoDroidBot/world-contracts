"""Verify in-space legacy Creation turret meshes use native ship hardpoints."""

import marshal
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import legacy_ship_turrets_3712181_adapter as adapter


REFLEX = 87847
WEND = 87698
REIVER = 97520
AUTOCANNON = 92402
PLASMA = 92403
RETAIL = Path(__file__).resolve().parents[3] / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp"


def composition(*turrets):
    return {
        "parts": [{"part_id": 0, "type_id": REFLEX}],
        "hardpoints": [dict(hardpoint_type="weapon", attached_item_id=item_id, attached_type_id=type_id,
                            position=[0, 1.5, 2], rotation={"x": 0, "y": 0, "z": 0, "w": 1})
                       for item_id, type_id in turrets],
    }


def hull():
    return SimpleNamespace(locators=[SimpleNamespace(name="loc_exhaust"), SimpleNamespace(name="locator_turret_1b")],
                           turretSets=[], RebuildTurretPositions=Mock(), GetLocalBoundingBox=Mock())


class ShipTurretTests(unittest.TestCase):
    def setUp(self):
        class Ship:
            def __init__(self):
                self.model = hull()
                self.typeData = {"crData": SimpleNamespace(composition=None), "sofFactionName": "dataist"}
                self.fittingThread = None
                self.modules = {5: object()}
                self.turrets = []
                self.release_count = 0
                self.native_fits = []
                self.fitted = False
                self.released = False

            def _FitHardpoints(self, model=None):
                self.native_fits.append(model or self.model)
                self.fitted = True

            def FitHardpoints(self):
                if getattr(self.fittingThread, "alive", False):
                    self.fittingThread.kill()
                self._FitHardpoints(self.model)

            def OnCRDataUpdated(self, update):
                for key, (_, value) in update.items():
                    setattr(self.typeData["crData"], key, value)

            def PostChangingSkin(self):
                return "skin changed"

            def Release(self):
                self.release_count += 1
                self.released = True

        self.audio = Mock()
        adapter._evejs_install_legacy_ship_turrets({"Ship": Ship, "setupTurretMovementAudio": self.audio})
        self.ship = Ship()

        def clear(model):
            model.locators = [locator for locator in model.locators if not locator.name.startswith("locator_turret_")]
            model.turretSets.clear()

        def fit(model, hardpoints, _faction):
            clear(model)
            fitted = {}
            for number, point in enumerate(hardpoints, 1):
                turret = SimpleNamespace(type_id=point["attached_type_id"], GetTurretSet=Mock())
                model.locators.append(SimpleNamespace(name=f"locator_turret_{number}a"))
                model.turretSets.append(turret)
                fitted[point["attached_item_id"]] = turret
            return fitted

        native_renderer = ModuleType("frontier.creation.client.turrets")
        self.fit = native_renderer.fit_hardpoint_turrets = Mock(side_effect=fit)
        self.clear = native_renderer.clear_creation_turrets = Mock(side_effect=clear)
        native_parser = ModuleType("frontier.creation.common.composition")
        native_parser.Composition = SimpleNamespace(from_dict=Mock(
            side_effect=lambda value: SimpleNamespace(hardpoints=value["hardpoints"]),
        ))
        self.native_modules = patch.dict(sys.modules, {module.__name__: module for module in (native_renderer, native_parser)})
        self.native_modules.start()
        self.addCleanup(self.native_modules.stop)

    def send_composition(self, next_value):
        self.ship.OnCRDataUpdated({"composition": (self.ship.typeData["crData"].composition, next_value)})

    def test_conventional_fit_unaffected_by_other_cr_changes(self):
        self.ship.FitHardpoints()
        self.ship.OnCRDataUpdated({"name": (None, "reflex")})
        self.assertEqual(self.ship.native_fits, [self.ship.model])
        self.fit.assert_not_called()
        self.clear.assert_not_called()

    def test_initial_and_updated_mounts_register_original_items_for_effects(self):
        initial = composition((331, AUTOCANNON))
        self.ship.typeData["crData"].composition = initial
        self.ship.FitHardpoints()
        self.fit.assert_called_once_with(self.ship.model, initial["hardpoints"], "dataist")
        self.assertEqual(self.ship._composition.hardpoints, initial["hardpoints"])
        self.assertEqual(self.ship.modules[331].type_id, AUTOCANNON)
        self.ship.FitHardpoints()
        self.assertEqual(self.fit.call_count, 1)
        self.send_composition(composition((332, PLASMA)))
        self.assertNotIn(331, self.ship.modules)
        self.assertEqual(self.ship.modules[332].type_id, PLASMA)
        self.assertIn(5, self.ship.modules)

    def test_clear_restores_stock_locators_and_native_fitting(self):
        original = self.ship.model.locators[-1]
        self.send_composition(composition((331, AUTOCANNON)))
        self.assertNotIn(original, self.ship.model.locators)
        self.send_composition(None)
        self.assertEqual(set(self.ship.modules), {5})
        self.assertEqual(self.ship.model.turretSets, [])
        self.assertIsNone(self.ship._composition)
        self.assertIs(self.ship.model.locators[-1], original)
        self.assertEqual(self.ship.native_fits, [self.ship.model])

    def test_skin_swap_refits_the_replaced_model_and_ignores_the_old_one(self):
        self.send_composition(composition((331, AUTOCANNON)))
        old_model, self.ship.model = self.ship.model, hull()
        self.ship._FitHardpoints(old_model)
        self.assertEqual(self.fit.call_count, 1)
        self.assertEqual(self.ship.PostChangingSkin(), "skin changed")
        self.assertIs(self.fit.call_args.args[0], self.ship.model)
        self.assertEqual(self.fit.call_count, 2)

    def test_stale_worker_never_publishes_modules_and_release_cancels_tasklet(self):
        self.ship.fittingThread = SimpleNamespace(alive=True, kill=Mock())

        def fit_with_release(*_):
            self.ship.Release()
            return {331: object()}

        self.fit.side_effect = fit_with_release
        self.send_composition(composition((331, AUTOCANNON)))
        self.ship.fittingThread.kill.assert_called()
        self.assertEqual(self.ship.release_count, 1)
        self.assertEqual(set(self.ship.modules), {5})
        self.assertEqual(self.ship.turrets, [])

    def test_renderer_failure_restores_the_default_model_fitting(self):
        self.fit.side_effect = ValueError("missing turret resource")
        with self.assertLogs(adapter.__name__, level="ERROR"):
            self.send_composition(composition((331, AUTOCANNON)))
        self.assertEqual(self.ship.native_fits, [self.ship.model])
        self.assertEqual(set(self.ship.modules), {5})
        self.assertIsNone(self.ship._evejs_turret_fit)


class ShipCompositionTests(unittest.TestCase):
    def test_cr_class_extends_only_selected_ordinary_ship_types(self):
        class CRShip:
            __slots__ = ()

        class CRCreation(CRShip):
            __slots__ = ()
            composition = property(lambda _: None)

        class CREjectedShip(CRShip):
            __slots__ = ()

        def original(type_id, _group_id=None, _category_id=None):
            return {REIVER: CRCreation, REFLEX: CREjectedShip}.get(type_id, CRShip)

        namespace = {"CRShip": CRShip, "get_class_or_default": original}
        adapter._evejs_install_legacy_ship_composition(namespace, {"ship_type_ids": [REFLEX, WEND, REIVER]})
        get_type = namespace["get_class_or_default"]
        self.assertIs(get_type(REIVER), CRCreation)
        self.assertIs(get_type(9999), CRShip)
        self.assertIsInstance(get_type(WEND)(), CRShip)
        cr_data = get_type(REFLEX)()
        self.assertIsInstance(cr_data, CREjectedShip)
        self.assertIsNone(cr_data.composition)
        value = composition((331, AUTOCANNON))
        cr_data.composition = value
        cr_data.composition = "malformed data"
        self.assertIs(cr_data.composition, value)
        cr_data.composition = None
        self.assertIsNone(cr_data.composition)

    @unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(), "Requires retail 3712181")
    def test_retail_cr_update_requires_the_extension_for_composition(self):
        package = "frontier.crdata.common.objects"
        base = "frontier.crdata.cr_base_object"
        native_ship = package + ".cr_ship"
        manager = "frontier.crdata.client.cr_data_manager"
        evetypes = ModuleType("evetypes")
        evetypes.Exists = lambda _: True
        evetypes.GetCategoryID = lambda _: 6
        evetypes.GetGroupID = lambda _: 25
        common = ModuleType("frontier.crdata.common")
        common.space_component_classes = lambda _: ()
        common.get_class_or_default = lambda _: None
        scene_modules = {common.__name__: common, "evetypes": evetypes, "log": ModuleType("log")}
        with ZipFile(RETAIL) as archive, patch.dict(sys.modules, scene_modules):
            for name in (base, package + ".cr_structure", native_ship, manager):
                loaded = ModuleType(name)
                loaded.__package__ = name.rpartition(".")[0]
                sys.modules[name] = loaded
                member = archive.read(name.replace(".", "/") + ".pyc")
                exec(marshal.loads(member[16:]), loaded.__dict__)
            cr_ship = sys.modules[native_ship].CRShip
            ejected_ship = sys.modules[native_ship].CREjectedShip
            update = sys.modules[manager].CRDataMgr._Update
            data = composition()
            with self.assertRaises(AttributeError):
                update(77, ejected_ship(REFLEX), {"composition": data})
            namespace = {"CRShip": cr_ship, "get_class_or_default": lambda *_: ejected_ship}
            adapter._evejs_install_legacy_ship_composition(namespace, {"ship_type_ids": [REFLEX]})
            extended = namespace["get_class_or_default"](REFLEX)(REFLEX)
            self.assertIsInstance(extended, ejected_ship)
            self.assertEqual(update(77, extended, {"composition": data}), {"composition": (None, data)})
            self.assertEqual(update(77, extended, {"composition": None}), {"composition": (data, None)})


class ShipTurretRegistrationTests(unittest.TestCase):
    def setUp(self):
        class CreationService:
            def Run(self):
                return "started"

            def OnSessionChanged(self):
                return "changed"

        self.session = SimpleNamespace(sid=1, charid=77, solarsystemid=300001, stationid=None)
        self.service = CreationService()
        self.enable = Mock(return_value={"success": True})
        self.service._remote = SimpleNamespace(enable_legacy_turret_rendering=self.enable)
        self.tasks = []
        self.threads = ModuleType("uthread2")
        self.threads.start_tasklet = lambda target, *args: self.tasks.append((target, args))
        self.threads.sleep = Mock()
        with patch.dict(sys.modules, {self.threads.__name__: self.threads}):
            adapter._evejs_install_legacy_turret_registration({"CreationService": CreationService, "session": self.session})

    def run_scheduled_task(self):
        target, args = self.tasks.pop(0)
        target(*args)

    def test_retry_and_register_once_per_live_connection_and_character(self):
        self.enable.side_effect = [RuntimeError("remote unavailable"), {"success": False}, {"success": True}, True]
        self.assertEqual(self.service.Run(), "started")
        self.assertEqual(self.service.OnSessionChanged(), "changed")
        self.assertEqual(len(self.tasks), 1)
        self.run_scheduled_task()
        self.assertEqual([call.args for call in self.threads.sleep.call_args_list], [(1,), (2,)])
        self.session.solarsystemid = 300002
        self.service.OnSessionChanged()
        self.assertEqual(self.tasks, [])
        self.session.sid = 2
        self.service.OnSessionChanged()
        self.run_scheduled_task()
        self.assertEqual([call.args for call in self.enable.call_args_list], [(1,), (1,), (1,), (1,)])

    def test_dock_and_superseded_sessions_do_not_register(self):
        self.session.stationid = 55
        self.service.Run()
        self.assertEqual(self.tasks, [])
        self.session.stationid = None
        self.service.OnSessionChanged()
        self.session.charid = None
        self.service.OnSessionChanged()
        self.run_scheduled_task()
        self.enable.assert_not_called()
