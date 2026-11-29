from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock
import hashlib
import sys
import tempfile
import zipfile


TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

import optional_production_3712181_adapter as adapter
import patch_3712181_optional_production as patcher


class Widget:
    def __init__(self, **attrs):
        self.destroyed = False
        self.display = True
        self.text = attrs.get("text")
        self.options = attrs.get("options", [])
        self.callback = attrs.get("callback")
        self.value = 0

    def Hide(self):
        self.display = False

    def Show(self):
        self.display = True

    def Close(self):
        self.destroyed = True

    def SetText(self, text):
        self.text = text

    def LoadOptions(self, options, select):
        self.options = options
        self.value = select

    def SelectItemByValue(self, value, triggerCallback=True):
        self.value = value
        if triggerCallback:
            self.callback(self, "", value)

    def GetValue(self):
        return self.value


UI = {
    "eveui": SimpleNamespace(ContainerAutoSize=Widget, EveLabelSmallBold=Widget,
                             Combo=Widget, Button=Widget, EveLabelSmall=Widget),
    "Align": SimpleNamespace(TOTOP="top"),
}
MATERIALS = {"choices": [{"type_id": 77801, "quantity_per_run": 2, "bonus_percent": 4,
                           "items": [{"item_id": 700, "quantity": 10}]}]}
PREVIEW = {"optional_input": {"item_id": 700, "quantity": 2,
                             "stat": {"name": "Repair amount", "base_value": 300, "value": 312}}}


class OptionalProductionTests(TestCase):
    def setUp(self):
        self.scope = (80, 1)
        self.plan = (1, ())
        self.list_materials = mock.Mock(return_value=MATERIALS)
        self.preview = mock.Mock(return_value=PREVIEW)
        self.section = adapter._OptionalMaterials(
            UI, Widget(), lambda: self.scope, self.list_materials, lambda: self.plan,
            self.preview, "Optional materials change every run.",
        )

    def test_material_is_opt_in_and_a_changed_plan_requires_a_new_preview(self):
        self.section.update()
        self.assertEqual(self.section.selection(), 0)
        self.assertEqual(self.section.combo.options[0], ("Standard production", 0))
        self.assertIn("2/run · +4% · 10 held", self.section.combo.options[1][0])
        self.preview.assert_not_called()
        self.section.combo.SelectItemByValue(700)
        self.assertIn("300 → 312", self.section.status.text)
        self.assertTrue(self.section.ready_to_start())
        self.plan = (2, ())
        self.section.update()
        self.assertIn("changed", self.section.status.text)
        self.assertFalse(self.section.ready_to_start())
        self.assertTrue(self.section.ready_to_start())
        self.section.combo.SelectItemByValue(0)
        self.assertEqual(self.section.selection(), 0)

    def test_unavailable_stack_and_late_lane_response_clear_selection(self):
        self.section.update()
        self.section.combo.SelectItemByValue(700)
        self.list_materials.return_value = None
        self.section.update(force=True)
        self.assertEqual(self.section.selection(), 0)
        self.assertFalse(self.section.box.display)

        def list_changed_lane():
            if self.scope[1] == 1:
                self.scope = (80, 2)
                self.section.update()
                return None
            return MATERIALS

        self.list_materials.side_effect = list_changed_lane
        self.section.update(force=True)
        self.assertTrue(self.section.box.display)
        self.assertEqual(self.section.current_scope, (80, 2))

    def test_malformed_choice_does_not_prevent_valid_choices_or_standard_path(self):
        self.list_materials.return_value = {"choices": [{}, *MATERIALS["choices"]]}
        self.section.update()
        self.assertEqual([item_id for _, item_id in self.section.combo.options], [0, 700])
        self.preview.side_effect = ValueError("stale material")
        self.section.combo.SelectItemByValue(700)
        self.assertFalse(self.section.ready_to_start())
        self.assertIn("Standard production", self.section.status.text)
        self.section.combo.SelectItemByValue(0)
        self.assertEqual(self.section.selection(), 0)

    def test_chemistry_wire_uses_the_selected_lane_and_item(self):
        remote = mock.Mock()
        facility = SimpleNamespace(_remote_service=remote, facility_id=320, _evejs_chemistry_lane_id=2)
        controller = SimpleNamespace(_facility=facility, recipe_id=80, multiplier=3,
                                     assignments={0: SimpleNamespace(item_ids=[10])})
        inventory = SimpleNamespace(itemID=900, locationFlag=5)
        adapter._chemistry_list(controller)
        remote.list_optional_inputs.assert_called_once_with(320, 80, 2)
        adapter._chemistry_preview(controller, 700)
        remote.preview_with_optional_inputs.assert_called_once_with(320, 80, {0: [10]}, 3, 700, 2)
        adapter._chemistry_start(controller, inventory, 700)
        remote.start_with_optional_inputs.assert_called_once_with(320, 80, {0: [10]}, 3, 700, 2)
        facility._creation_service = mock.Mock()
        facility._creation_service.activate_ability.return_value = {"plan": PREVIEW}
        facility._creation_id = 900
        self.assertEqual(adapter._chemistry_preview(controller, 700), PREVIEW)
        facility._creation_service.activate_ability.assert_called_once_with(
            900, 320, "digital_chemistry_preview", recipe_id=80, input_item_ids={0: [10]},
            requested_multiplier=3, optional_input_item_id=700,
        )

    def test_industry_uses_existing_base_start_and_exact_selected_item_start(self):
        remote = mock.Mock()
        strategy = SimpleNamespace(facility_id=320, _remote_service=remote)
        blueprint = SimpleNamespace(blueprint_id=1515, content_hash="native hash")
        original_start = mock.Mock()

        class Controller:
            start_production = original_start

        class Panel:
            _layout = Close = _on_items_changed = _on_production_changed = mock.Mock()

        with mock.patch.object(adapter, "_patch_optional_industry_blueprints"):
            adapter._patch_optional_industry({**UI, "ProductionContainer": Panel, "FacilityPageController": Controller})
        controller = Controller()
        controller._facility_id = 320
        controller._service = SimpleNamespace(get_facility_strategy=lambda _: strategy)
        controller.active_blueprint = blueprint
        controller.facility_instance = SimpleNamespace(requesting=False, set_requesting=mock.Mock(),
                                                       update_production_state=mock.Mock())
        controller.check_start_errors = lambda: True
        controller.start_production()
        original_start.assert_called_once()
        remote.start_with_optional_inputs.assert_not_called()
        controller._evejs_optional_materials = self.section
        self.section.update()
        self.section.combo.SelectItemByValue(700)
        controller.start_production()
        remote.start_with_optional_inputs.assert_called_once_with(320, 1515, "native hash", None, 700, 1)
        self.assertEqual(self.section.selection(), 0)

    def test_extra_material_and_exact_output_choose_explicit_stock_and_destination(self):
        remote = mock.Mock()
        remote.deposit_input_items.return_value = ({77801: 2}, {})
        remote.get_optional_output_items.return_value = [
            {"item_id": 800, "type_id": 95316, "properties": {114: 312}},
            {"item_id": 801, "type_id": 95317, "properties": {183: 15.6},
             "stat": {"name": "Mining amount", "value": 15.6}},
        ]
        remote.get_optional_inputs.return_value = MATERIALS
        strategy = SimpleNamespace(facility_id=320, _remote_service=remote)
        item = SimpleNamespace(typeID=77801, singleton=0, stacksize=10, itemID=500)
        inventory = SimpleNamespace(itemID=900, locationFlag=5, GetName=lambda: "Cargo", GetItems=lambda: [item])
        controller = SimpleNamespace(_facility_id=320,
                                     _service=SimpleNamespace(get_facility_strategy=lambda _: strategy),
                                     get_nearby_inventories=lambda: [inventory])
        self.section.update()
        extra = adapter._IndustryExtraMaterials(UI, self.section, controller)
        extra._find()
        extra.combo.SelectItemByValue(500, triggerCallback=False)
        extra._deposit()
        remote.deposit_input_items.assert_called_once_with(320, {500: 2}, 1)
        panel = adapter._IndustryOptionalOutputs(UI, Widget(), controller)
        panel._find()
        self.assertIn("Repair amount 312", panel.outputs.options[1][0])
        self.assertIn("Mining amount 15.6", panel.outputs.options[2][0])
        panel.outputs.SelectItemByValue(801, triggerCallback=False)
        panel.destinations.SelectItemByValue((900, 5), triggerCallback=False)
        panel._withdraw()
        remote.withdraw_optional_output_items.assert_called_once_with(320, {801: 1}, 900, 5, 1)

    def test_optional_blueprints_preserve_native_items_and_use_server_primary_output(self):
        native = SimpleNamespace(blueprint_id=1031, outputs={82126: object()})
        pilot = SimpleNamespace(blueprint_id=1515, outputs={95316: object()})
        cutting_laser = SimpleNamespace(blueprint_id=1512, outputs={83463: object(), 95317: object()})
        blueprints = {1515: pilot, 1512: cutting_laser, 1031: native}
        native_details = {1031: object()}
        utility = SimpleNamespace(get_blueprint_data=lambda blueprint_id: native_details[blueprint_id])
        remote = mock.Mock()
        remote.get_optional_blueprints.return_value = [
            {"blueprint_id": 1031}, {}, {"blueprint_id": 1515},
            {"blueprint_id": 1512, "primary_type_id": 95317},
        ]
        strategy = SimpleNamespace(facility_id=320, _remote_service=remote)

        class Controller:
            @property
            def available_blueprints(self):
                return [native]

        controller = Controller()
        controller._facility_id = 320
        controller._service = SimpleNamespace(get_facility_strategy=lambda _: strategy)
        frontier = SimpleNamespace(industry=SimpleNamespace(client=SimpleNamespace(utility=utility)))
        modules = {
            "frontier": frontier,
            "frontier.industry": frontier.industry,
            "frontier.industry.client": frontier.industry.client,
            "frontier.industry.common.model": SimpleNamespace(
                FacilityBlueprint=SimpleNamespace(from_dict=lambda data: blueprints[data["blueprint_id"]]),
            ),
        }
        with mock.patch.dict(sys.modules, modules):
            adapter._patch_optional_industry_blueprints(Controller)
            self.assertEqual(controller.available_blueprints, [native, pilot, cutting_laser])
            self.assertEqual(controller.available_blueprints, [native, pilot, cutting_laser])
            self.assertEqual(utility.get_blueprint_data(1515).primaryTypeID, 95316)
            self.assertEqual(utility.get_blueprint_data(1512).primaryTypeID, 95317)
            self.assertIs(utility.get_blueprint_data(1031), native_details[1031])
            remote.get_optional_blueprints.assert_called_once_with(320, 1)
            remote.get_optional_pilot_blueprint.assert_not_called()

    def test_optional_blueprint_discovery_only_falls_back_if_plural_response_unavailable(self):
        remote = mock.Mock()
        strategy = SimpleNamespace(facility_id=320, _remote_service=remote)
        pilot = {"blueprint_id": 1515}
        remote.get_optional_blueprints.side_effect = RuntimeError("Unknown method")
        remote.get_optional_pilot_blueprint.return_value = pilot
        self.assertEqual(adapter._industry_optional_blueprints(strategy, 2), [pilot])
        remote.get_optional_blueprints.assert_called_once_with(320, 2)
        remote.get_optional_pilot_blueprint.assert_called_once_with(320, 2)

        crew = mock.Mock()
        crew.activate_ability.return_value = {"blueprints": []}
        fitted = SimpleNamespace(creation_id=1, facility_id=2, _creation_service=crew)
        self.assertEqual(adapter._industry_optional_blueprints(fitted, 1), [])
        crew.activate_ability.assert_called_once_with(1, 2, "industry_get_optional_blueprints", lane_id=1)
        crew.activate_ability.reset_mock()
        crew.activate_ability.side_effect = [ValueError("Unknown ability"), {"blueprint": pilot}]
        self.assertEqual(adapter._industry_optional_blueprints(fitted, 1), [pilot])
        self.assertEqual(crew.activate_ability.call_args_list, [
            mock.call(1, 2, "industry_get_optional_blueprints", lane_id=1),
            mock.call(1, 2, "industry_get_optional_pilot_blueprint", lane_id=1),
        ])


class OptionalProductionArchiveTests(TestCase):
    def test_patch_changes_only_two_known_members_and_is_repeatable(self):
        retail = TOOLS.parents[1] / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp"
        if sys.version_info[:2] != (3, 12) or not retail.is_file():
            self.skipTest("Requires CPython 3.12 and the retail archive")
        with zipfile.ZipFile(retail) as source, tempfile.TemporaryDirectory() as scratch:
            archive = Path(scratch) / "optional.ccp"
            with zipfile.ZipFile(archive, "w") as fixture:
                for name in patcher.MEMBERS:
                    fixture.writestr(name, source.read(name))
                fixture.writestr("untouched.pyc", b"untouched")
            self.assertEqual(patcher.inspect_archive(archive), "source")
            patcher.patch_archive(archive)
            first = archive.read_bytes()
            patcher.patch_archive(archive)
            self.assertEqual(archive.read_bytes(), first)
            with zipfile.ZipFile(archive) as actual:
                self.assertEqual(actual.read("untouched.pyc"), b"untouched")
                self.assertEqual(set(actual.namelist()), {*patcher.MEMBERS, "untouched.pyc"})

    def test_upgrade_requires_both_audited_previous_wrappers(self):
        retail = TOOLS.parents[1] / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp"
        if sys.version_info[:2] != (3, 12) or not retail.is_file():
            self.skipTest("Requires CPython 3.12 and the retail archive")
        with zipfile.ZipFile(retail) as source, tempfile.TemporaryDirectory() as scratch:
            archive = Path(scratch) / "optional.ccp"
            previous_adapter = Path(scratch) / "previous.py"
            previous_adapter.write_text("def _evejs_install_optional_production(*args): pass\n", encoding="utf-8")
            with mock.patch.object(patcher, "ADAPTER", previous_adapter):
                old = {name: patcher.patched_member(source.read(name), kind)
                       for name, (kind, _) in patcher.MEMBERS.items()}
            old_hashes = {kind: hashlib.sha256(old[name]).hexdigest()
                          for name, (kind, _) in patcher.MEMBERS.items()}

            def write_fixture(patched):
                with zipfile.ZipFile(archive, "w") as fixture:
                    for name in patcher.MEMBERS:
                        fixture.writestr(name, old[name] if name in patched else source.read(name))
                    fixture.writestr("untouched.pyc", b"untouched")

            write_fixture(old)
            with self.assertRaisesRegex(ValueError, "differs from the exact"):
                patcher.inspect_archive(archive)
            with mock.patch.object(patcher, "PREVIOUS_SHA256", old_hashes):
                self.assertEqual(patcher.inspect_archive(archive), "outdated")
                patcher.patch_archive(archive)
                self.assertEqual(patcher.inspect_archive(archive), "patched")
                with zipfile.ZipFile(archive) as upgraded:
                    self.assertEqual(upgraded.read("untouched.pyc"), b"untouched")
                write_fixture([next(iter(old))])
                before = archive.read_bytes()
                with self.assertRaisesRegex(ValueError, "partially installed"):
                    patcher.patch_archive(archive)
                self.assertEqual(archive.read_bytes(), before)
