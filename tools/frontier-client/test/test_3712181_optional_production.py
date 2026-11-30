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
        self.value = attrs.get("select", attrs.get("setvalue", 0))
        self.mainCont = self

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

    def GetValue(self, **_kwargs):
        return self.value

    def SetValue(self, value):
        self.value = value
        callback = getattr(self, "OnChange", None)
        if callback:
            callback(value)

    def Flush(self):
        pass


UI = {
    "eveui": SimpleNamespace(ContainerAutoSize=Widget, EveLabelSmallBold=Widget,
                             Combo=Widget, Button=Widget, EveLabelSmall=Widget,
                             ScrollContainer=Widget, SingleLineEditText=Widget),
    "Align": SimpleNamespace(TOTOP="top"),
}
MATERIALS = {"choices": [{"type_id": 77801, "quantity_per_run": 2, "bonus_percent": 4,
                           "items": [{"item_id": 700, "quantity": 10}]}]}
PREVIEW = {"optional_input": {"item_id": 700, "quantity": 2,
                             "stat": {"name": "Repair amount", "base_value": 300, "value": 312}}}


class ChemistryHardpointPreviewTests(TestCase):
    def setUp(self):
        self.affected = True
        self.native_start = mock.Mock(return_value=True)
        self.calls = []
        self.decline = False
        self.overclocker = False
        self.deny_power = False

        def activate(ship_id, module_id, ability, **params):
            self.calls.append((ship_id, module_id, ability, params))
            if ability.endswith("list_optional_inputs"):
                return {"optional_inputs": MATERIALS}
            if ability.endswith("preview"):
                if self.deny_power:
                    raise ValueError("DigitalChemistryFacilityError_OverclockerPowerRequired")
                runs = params["requested_multiplier"]
                run_seconds = (80 if self.overclocker else 288) if self.affected else 320
                plan = {"duration": run_seconds * runs}
                if params["optional_input_item_id"]:
                    plan.update(PREVIEW)
                if self.affected:
                    hardpoint = {"run_seconds": run_seconds, "base_run_seconds": 320,
                                 "quote": "quote-{}-{}".format(runs, params["optional_input_item_id"])}
                    if self.overclocker:
                        hardpoint.update(type_id=190000006, name="Overclocker", power_grid_mw=5)
                    return {"plan": plan, "hardpoint": hardpoint}
                return {"plan": plan}
            if self.decline:
                raise ValueError("DigitalChemistryPlanError_HardpointPreviewRequired")
            return {"recipe_job_id": 22}

        class Controller:
            start = self.native_start

        class Outcome:
            _build_action = Close = mock.Mock()

        class RecipePanel:
            _on_recipe_changed = _on_plan_changed = _on_runs_changed = _on_jobs_changed = mock.Mock()

        adapter._patch_optional_chemistry(Controller, {**UI, "OutcomePanel": Outcome, "ActiveRecipePanel": RecipePanel})
        self.controller = Controller()
        self.controller.recipe_id = 80
        self.controller._facility_type_id = 95302
        self.controller._facility_id = 721
        self.controller._facility = SimpleNamespace(facility_id=721, _creation_id=50,
                                                   _creation_service=SimpleNamespace(activate_ability=activate))
        self.controller.assignments = {0: SimpleNamespace(item_ids=[300])}
        self.controller.multiplier = 3
        self.controller.block_reason = None
        self.controller._rederive = self.controller.refresh_jobs = self.controller.on_plan_changed = mock.Mock()
        self.outcome = Outcome()
        self.outcome._controller = self.controller
        self.outcome._action_box = Widget()
        self.destination = SimpleNamespace(itemID=900, locationFlag=5)

    def test_preview_shows_server_times_and_start_carries_the_displayed_quote(self):
        self.outcome._build_action()
        hardpoint = self.controller._evejs_chemistry_hardpoint_preview
        self.assertEqual(hardpoint.status.text, "Cycle Controller  ·  320 s → 288 s per run  ·  864 s for this batch")
        self.assertTrue(self.controller.start(self.destination))
        self.assertEqual(self.calls[-1], (50, 721, "digital_chemistry_start", {
            "recipe_id": 80, "input_item_ids": {0: [300]}, "requested_multiplier": 3,
            "destination_id": 900, "destination_flag_id": 5, "optional_input_item_id": None,
            "hardpoint_quote": "quote-3-None",
        }))
        self.native_start.assert_not_called()

    def test_changed_and_declined_quotes_require_another_confirmed_preview(self):
        self.outcome._build_action()
        self.controller.multiplier = 4
        self.assertFalse(self.controller.start(self.destination))
        hardpoint = self.controller._evejs_chemistry_hardpoint_preview
        self.assertIn("1152 s", hardpoint.status.text)
        self.assertFalse(any(call[2].endswith("start") for call in self.calls))
        self.decline = True
        self.assertFalse(self.controller.start(self.destination))
        self.assertIn("Job did not start", hardpoint.status.text)
        self.decline = False
        self.assertFalse(self.controller.start(self.destination))
        self.assertTrue(self.controller.start(self.destination))

    def test_optional_material_and_controller_share_the_same_quote(self):
        self.outcome._build_action()
        section = self.controller._evejs_optional_materials
        section.combo.SelectItemByValue(700)
        self.assertIn("300 → 312", section.status.text)
        self.assertTrue(self.controller.start(self.destination))
        self.assertEqual(self.calls[-1][-1]["hardpoint_quote"], "quote-3-700")
        self.assertEqual(self.calls[-1][-1]["optional_input_item_id"], 700)

    def test_unaffected_plan_uses_native_start(self):
        self.affected = False
        self.outcome._build_action()
        self.assertFalse(self.controller._evejs_chemistry_hardpoint_preview.status.display)
        self.assertTrue(self.controller.start(self.destination))
        self.native_start.assert_called_once_with(self.controller, self.destination)

    def test_overclocker_preview_shows_tradeoffs_and_quotes_a_nonpilot_recipe(self):
        self.overclocker = True
        self.controller._facility_type_id = 97518
        self.controller.recipe_id = 94
        self.outcome._build_action()
        preview = self.controller._evejs_chemistry_hardpoint_preview
        self.assertIn("Overclocker  ·  320 s → 80 s per run  ·  240 s", preview.status.text)
        self.assertIn("+5 MW · Builds thermal signature", preview.status.text)
        self.assertTrue(self.controller.start(self.destination))
        self.assertEqual(self.calls[-1][-1]["hardpoint_quote"], "quote-3-None")
        self.assertEqual(self.calls[-1][-1]["recipe_id"], 94)

    def test_overclocker_power_denial_does_not_fall_back_to_native_start(self):
        self.overclocker = self.deny_power = True
        self.outcome._build_action()
        preview = self.controller._evejs_chemistry_hardpoint_preview
        self.assertIn("spare generator capacity and fuel", preview.status.text)
        self.assertFalse(self.controller.start(self.destination))
        self.native_start.assert_not_called()
        self.assertFalse(any(call[2].endswith("start") for call in self.calls))
        self.deny_power = False
        self.assertFalse(self.controller.start(self.destination))
        self.assertTrue(self.controller.start(self.destination))

    def test_selecting_an_optional_material_replaces_a_stale_quote_with_the_power_denial(self):
        self.overclocker = True
        self.outcome._build_action()
        preview = self.controller._evejs_chemistry_hardpoint_preview
        self.assertIsNotNone(preview.quote)
        self.deny_power = True
        self.controller._evejs_optional_materials.combo.SelectItemByValue(700)
        self.assertIsNone(preview.quote)
        self.assertIn("spare generator capacity and fuel", preview.status.text)
        self.assertFalse(self.controller.start(self.destination))
        self.native_start.assert_not_called()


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


class ChemistryOptionalSlotTests(TestCase):
    def setUp(self):
        self.remote = mock.Mock()
        self.remote.list_optional_input_slots.return_value = {
            "slots": [{"module_item_id": 101}, {"module_item_id": 102}],
            "items": [{"item_id": 201, "type_id": 77801, "quantity": 8, "quantity_kind": "discrete"},
                      {"item_id": 202, "type_id": 12345, "quantity": 3.5, "quantity_kind": "continuous"}],
        }
        self.remote.preview_with_optional_input_slots.side_effect = self._plan
        self.remote.start_with_optional_input_slots.return_value = {"recipe_job_id": 1}
        self.original_start = mock.Mock(return_value=True)

        class Controller:
            start = self.original_start

        class Outcome:
            _build_action = Close = refresh_job = mock.Mock()

        class RecipePanel:
            _on_recipe_changed = _on_plan_changed = _on_runs_changed = _on_jobs_changed = mock.Mock()

        adapter._patch_optional_chemistry(Controller, {**UI, "OutcomePanel": Outcome, "ActiveRecipePanel": RecipePanel})
        self.controller = Controller()
        self.controller._facility = SimpleNamespace(facility_id=320, _remote_service=self.remote,
                                                     _evejs_chemistry_lane_id=2)
        self.controller._facility_id = 320
        self.controller.recipe_id = 80
        self.controller.multiplier = 2
        self.controller.block_reason = None
        self.controller.assignments = {0: SimpleNamespace(item_ids=[99])}
        self.controller._rederive = self.controller.refresh_jobs = self.controller.on_plan_changed = mock.Mock()
        self.outcome = Outcome()
        self.outcome._controller = self.controller
        self.outcome._action_box = Widget()
        self.destination = SimpleNamespace(itemID=900, locationFlag=5)
        self.outcome._build_action()
        self.section = self.outcome._evejs_optional_slots

    def _plan(self, _facility, _recipe, _inputs, _runs, selected, _lane):
        types = {201: 77801, 202: 12345}
        return {"optional_inputs": [{**row, "type_id": types[row["item_id"]]} for row in selected],
                "optional_stats": [{"name": "Repair amount", "base_value": 300, "value": 324}]}

    def test_two_slots_preview_total_quantities_and_start_against_correct_lane(self):
        self.remote.list_optional_input_slots.assert_called_once_with(320, 80, 2)
        self.remote.list_optional_inputs.assert_not_called()
        self.assertTrue(self.controller.start(self.destination))
        self.original_start.assert_called_once()
        first, second = (self.section.rows[key] for key in (101, 102))
        first[0].SelectItemByValue(201)
        first[1].SetValue("4")
        second[0].SelectItemByValue(202)
        second[1].SetValue("1.2500")
        self.assertTrue(self.section.verify())
        self.assertIn("300 → 324", self.section.status.text)
        selected = [{"module_item_id": 101, "item_id": 201, "quantity": 4},
                    {"module_item_id": 102, "item_id": 202, "quantity": 1.25}]
        self.remote.preview_with_optional_input_slots.assert_called_once_with(320, 80, {0: [99]}, 2, selected, 2)
        self.assertTrue(self.controller.start(self.destination))
        self.remote.start_with_optional_input_slots.assert_called_once_with(320, 80, {0: [99]}, 2, selected, 2)
        self.assertFalse(self.section.selection())

    def test_invalid_quantity_never_starts_standard_until_cleared(self):
        combo, edit = self.section.rows[101]
        combo.SelectItemByValue(201)
        edit.SetValue("1.25")
        self.assertFalse(self.controller.start(self.destination))
        self.remote.preview_with_optional_input_slots.assert_not_called()
        self.original_start.assert_not_called()
        self.section.clear()
        self.assertTrue(self.controller.start(self.destination))
        self.original_start.assert_called_once()

    def test_neutral_preview_is_accepted_and_explains_the_stat_result(self):
        def plan(*args):
            return {**self._plan(*args), "optional_stats": [{"name": "Repair amount", "base_value": 300, "value": 300}]}

        self.remote.preview_with_optional_input_slots.side_effect = plan
        self.section.rows[101][0].SelectItemByValue(201)
        self.assertTrue(self.section.verify())
        self.assertEqual(self.section.status.text, "No stat change")
        self.assertTrue(self.section.ready_to_start())

    def test_paid_job_displays_saved_choices_and_hides_picker_until_withdrawal(self):
        self.outcome._job = SimpleNamespace(frozen_plan=self._plan(320, 80, {}, 2, [
            {"module_item_id": 101, "item_id": 201, "quantity": 4},
        ], 2))
        self.outcome.refresh_job()
        summary = self.outcome._evejs_paid_optional_inputs
        self.assertTrue(summary.display)
        self.assertIn("× 4", summary.text)
        self.assertIn("300 → 324", summary.text)
        self.assertFalse(self.section.box.display)
        self.outcome._job = None
        self.outcome.refresh_job()
        self.assertFalse(summary.display)
        self.assertTrue(self.section.box.display)

    def test_fitted_wire_sends_optional_slot_selection_only(self):
        crew = mock.Mock()
        crew.activate_ability.side_effect = [
            {"optional_input_slots": {"slots": [], "items": []}}, {"plan": {}}, {"recipe_job_id": 3},
        ]
        self.controller._facility = SimpleNamespace(facility_id=320, _creation_id=300, _creation_service=crew)
        self.assertEqual(adapter._chemistry_slot_catalog(self.controller), {"slots": [], "items": []})
        selection = ((101, 201, 2),)
        adapter._chemistry_preview(self.controller, selection)
        adapter._chemistry_start(self.controller, self.destination, selection, "existing quote")
        self.assertEqual([call.args[2] for call in crew.activate_ability.call_args_list], [
            "digital_chemistry_list_optional_input_slots", "digital_chemistry_preview", "digital_chemistry_start",
        ])
        for call in crew.activate_ability.call_args_list[1:]:
            self.assertNotIn("optional_input_item_id", call.kwargs)
            self.assertEqual(call.kwargs["optional_input_slots"], [{"module_item_id": 101, "item_id": 201, "quantity": 2}])
        self.assertEqual(crew.activate_ability.call_args.kwargs["hardpoint_quote"], "existing quote")

class IndustryRecoveryTests(TestCase):
    def test_recovery_reads_migrated_blueprint_metadata_without_restoring_new_job_choices(self):
        legacy = SimpleNamespace(evejsMigratedIndustry=True, primaryTypeID=95317, nameID=123456)
        stock = SimpleNamespace(primaryTypeID=82221, nameID=123457)
        native_rows = {}
        utility = SimpleNamespace(get_blueprint_data=native_rows.__getitem__)
        crew = mock.Mock()
        crew.activate_ability.return_value = {"blueprints": []}
        fitted = SimpleNamespace(creation_id=1, facility_id=2, _creation_service=crew)

        class Controller:
            _facility_id = 2
            _facility_type_id = 95302
            _strategy = fitted
            _service = SimpleNamespace(get_facility_strategy=lambda _: fitted)

            @property
            def available_blueprints(self):
                return []

        frontier = SimpleNamespace(industry=SimpleNamespace(client=SimpleNamespace(utility=utility)))
        data = SimpleNamespace(get_recipe={1512: legacy, 801: stock}.__getitem__)
        modules = {
            "frontier": frontier,
            "frontier.industry": frontier.industry,
            "frontier.industry.client": frontier.industry.client,
            "frontier.industry.common.model": SimpleNamespace(FacilityBlueprint=mock.Mock()),
            "neotype": SimpleNamespace(data=data),
            "neotype.data": data,
        }
        with mock.patch.dict(sys.modules, modules):
            adapter._patch_optional_industry_blueprints(Controller)
            self.assertEqual(Controller().available_blueprints, [])
            crew.activate_ability.assert_not_called()
            self.assertEqual(vars(utility.get_blueprint_data(1512)),
                             {"primaryTypeID": 95317, "name": 123456, "icon": None})
            with self.assertRaises(KeyError):
                utility.get_blueprint_data(801)

    def test_recovery_hides_start_and_deposit_withdrawals_work_while_offline(self):
        states = SimpleNamespace(IDLE=object(), RUNNING=object(), DISCONTINUING=object())

        class Controller:
            _facility_type_id = 95302
            _strategy = SimpleNamespace(_creation_service=object())
            is_online = False
            facility_instance = SimpleNamespace(production_state=states.IDLE)

            def _update_slot_controllers(self):
                self.input_slots = [SimpleNamespace(_deposit=mock.Mock(), _withdraw=mock.Mock())]
                self.output_slots = [SimpleNamespace(_withdraw=mock.Mock())]

        class Production:
            def _update_cta_button(self):
                self._cta_button = SimpleNamespace(display=True)

        class Panel:
            def _on_drop_input(self, payload):
                return payload

        class Coupler:
            def _input_type_ids(self):
                return {88782}

        with mock.patch.dict(sys.modules, {"frontier.industry.common.model": SimpleNamespace(ProductionState=states)}):
            adapter._patch_emergency_industry_recovery({
                "FacilityPageController": Controller, "ProductionContainer": Production,
                "ActiveBlueprintPanel": Panel, "BlueprintCargoCoupler": Coupler,
            })
        controller = Controller()
        production, panel, coupler = Production(), Panel(), Coupler()
        production._controller = panel._controller = coupler._controller = controller
        for type_id in (95302, 95486):
            with self.subTest(type_id=type_id):
                controller._facility_type_id = type_id
                controller._update_slot_controllers()
                self.assertIsNone(controller.input_slots[0]._deposit)
                self.assertIsNone(panel._on_drop_input("materials"))
                self.assertFalse(coupler._input_type_ids())
                for slot in (*controller.input_slots, *controller.output_slots):
                    slot._withdraw()
                    slot._withdraw.assert_called_once()
                for state, visible in ((states.IDLE, False), (states.RUNNING, True), (states.DISCONTINUING, False)):
                    controller.facility_instance.production_state = state
                    production._update_cta_button()
                    self.assertEqual(production._cta_button.display, visible)
        controller._facility_type_id = 97517
        controller._update_slot_controllers()
        self.assertIsNotNone(controller.input_slots[0]._deposit)
        self.assertEqual(panel._on_drop_input("materials"), "materials")
        self.assertEqual(coupler._input_type_ids(), {88782})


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
