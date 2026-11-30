"""Exercise assembly fitting against explicit target RPCs and CarbonUI boundaries."""

from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_3712181_creation_presets import ScrollContainer, SingleLineEditText, Widget


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from smart_assembly_fitting_3712181_adapter import (  # noqa: E402
    _assembly_fitting_footprint, _evejs_install_3712181_smart_assembly_fitting,
    _SmartAssemblyFitting3712181,
)
from smart_assembly_relocation_3712181_adapter import _evejs_install_3712181_smart_assembly_relocation  # noqa: E402


ASSEMBLY_ID = 8001
ASSEMBLY_TYPE = 87119
FIELD_STORAGE_TYPE = 87566
REFUGE_TYPE = 87160
RELAY_TYPE = 90184
MINI_STORAGE_TYPE = 88082
WAVE_FIVE_TYPES = (88098, 88099, 88100, 88101, 89775, 89776, 89777, 89778, 89779, 89780)
PRINTER_TYPE = 95302
BRACE_TYPE = 95759
ENGINE_TYPE = 95320
THRUSTER_TYPE = 95326
SHIP_ID = 6001
OWNER_ID = 4001
FITTED_ID = 7001
CARGO_ID = 5001
PART_TYPE = 28050
MODULE = {"type_id": PRINTER_TYPE, "abilities": ["online", "offline", "digital_chemistry_list_recipes"]}


def point(x, y, z):
    return {"x": x, "y": y, "z": z}


def item(item_id, type_id=PRINTER_TYPE, owner_id=OWNER_ID):
    return SimpleNamespace(itemID=item_id, typeID=type_id, ownerID=owner_id, stacksize=2)


def snapshot(online=False, fitted=False):
    return {
        "item_id": ASSEMBLY_ID, "type_id": ASSEMBLY_TYPE, "revision": 4,
        "assembly_status": 2 if online else 1,
        "layout": {"parts": {0: {"type_id": PART_TYPE}}},
        "part_definitions": {str(PART_TYPE): {"cells": [point(x, y, z)
            for x in range(-3, 3) for y in range(3) for z in range(3)]}},
        "module_definitions": {str(PRINTER_TYPE): {"occupancy": {"length": 3, "width": 1, "height": 3}}},
        "modules": {FITTED_ID: MODULE} if fitted else {},
        "interior_placements": {FITTED_ID: {"part_id": 0, "position": point(-3, 0, 0),
            "rotation": point(0, 0, 0)}} if fitted else {},
        "module_online": {FITTED_ID: online} if fitted else {},
    }


def mobility_layout(fitting):
    fitting["module_definitions"].update({
        str(ENGINE_TYPE): {"occupancy": {"length": 1, "width": 1, "height": 1},
                           "placement": {"hardpoints": ["booster"] * 6}},
        str(THRUSTER_TYPE): {"placement": {"compatible_hardpoints": ["booster"]}},
    })
    return fitting


class Remote:
    def __init__(self, fitting):
        self.snapshot = fitting
        self.calls = []
        self.capability_reads = []
        self.can_fit = True
        self.capability_error = None
        self.diagnostics = []
        self.get_hook = None
        self.commit_hook = None
        self.preview_hook = None
        self.preview_result = {"success": True, "data": {"previewToken": "bound-token"}}
        self.presets_hook = None
        self.presets = [{"presetID": "saved", "name": "Emergency fitting"}]
        self.hardpoint = None
        self.hardpoint_error = None

    def get_assembly_action_capabilities(self, assembly_id):
        self.capability_reads.append(assembly_id)
        if self.capability_error is not None:
            raise self.capability_error
        return {"itemID": assembly_id, "canFit": self.can_fit,
                "canRelocate": self.snapshot["type_id"] in (REFUGE_TYPE, FIELD_STORAGE_TYPE),
                "relocationPhase": "anchored", "relocationRevision": 0}

    def get_creation(self, assembly_id):
        self.calls.append(("get", assembly_id))
        result = deepcopy(self.snapshot)
        if self.get_hook:
            self.get_hook()
        return result

    def commit_management_draft(self, assembly_id, changes, revision, *relocation_revision):
        self.calls.append(("commit", assembly_id, deepcopy(changes), revision, *relocation_revision))
        if not self.diagnostics:
            self.snapshot["revision"] += 1
        if self.commit_hook:
            self.commit_hook()
        return self.diagnostics

    def list_assembly_presets(self, assembly_id):
        self.calls.append(("presets", assembly_id))
        if self.presets_hook:
            self.presets_hook()
        return {"success": True, "data": {"presets": deepcopy(self.presets)}}

    def save_assembly_preset(self, assembly_id, name):
        self.calls.append(("save", assembly_id, name))
        self.presets.append({"presetID": "new", "name": name})
        return {"success": True, "data": {"presetID": "new"}}

    def rename_assembly_preset(self, assembly_id, preset_id, name):
        self.calls.append(("rename", assembly_id, preset_id, name))
        return {"success": True, "data": {"presetID": preset_id}}

    def delete_assembly_preset(self, assembly_id, preset_id):
        self.calls.append(("delete", assembly_id, preset_id))
        return {"success": True, "data": {"presetID": preset_id}}

    def preview_assembly_preset(self, assembly_id, preset_id):
        self.calls.append(("preview", assembly_id, preset_id))
        if self.preview_hook:
            self.preview_hook()
        return deepcopy(self.preview_result)

    def apply_assembly_preset(self, assembly_id, preset_id, token):
        self.calls.append(("apply", assembly_id, preset_id, token))
        return {"success": True}

    def activate_ability(self, assembly_id, module_id, action):
        self.calls.append(("power", assembly_id, module_id, action))
        self.snapshot["module_online"][module_id] = action == "online"

    def set_local_assembly_fitting_power(self, assembly_id, online):
        self.calls.append(("assembly power", assembly_id, online))
        self.snapshot["assembly_status"] = 2 if online else 1
        return {"success": True, "data": {"assembly_status": self.snapshot["assembly_status"]}}

    def get_assembly_fitted_chemistry_storage_inventory(self, assembly_id, module_id, storage_id):
        self.calls.append(("storage", assembly_id, module_id, storage_id))
        return {"items": []}

    def get_chemistry_hardpoint(self, assembly_id, module_id):
        self.calls.append(("hardpoint", assembly_id, module_id))
        return {"success": self.hardpoint is not None, "data": deepcopy(self.hardpoint)}

    def edit_chemistry_hardpoint(self, assembly_id, module_id, slot, operation, revision, source_item_id):
        self.calls.append(("edit hardpoint", assembly_id, module_id, slot, operation, revision, source_item_id))
        if self.hardpoint_error:
            return {"success": False, "error": self.hardpoint_error}
        self.hardpoint["revision"] += 1
        self.hardpoint["installed"] = None if operation == "remove" else {"name": "Cycle Controller I", "active": True}
        return {"success": True, "data": deepcopy(self.hardpoint)}


class SmartAssemblyFittingModelTests(unittest.TestCase):
    def setUp(self):
        self.remote = Remote(snapshot())
        self.model = _SmartAssemblyFitting3712181(ASSEMBLY_ID, ASSEMBLY_TYPE, self.remote,
            lambda: (SHIP_ID, 5, (item(CARGO_ID), item(CARGO_ID + 1, 999))))
        self.model.refresh()

    def test_draft_requires_owned_compatible_item_and_uses_target_revision(self):
        self.assertEqual(list(self.model.cargo), [CARGO_ID])
        start, rotation = self.model.edit_position(CARGO_ID)
        self.assertEqual(start, (-3, 0, 0))
        self.model.stage(CARGO_ID, (7, 0, 0), rotation)
        self.assertFalse(self.model.draft)
        self.model.stage(CARGO_ID, start, rotation)
        self.assertEqual(self.remote.calls, [("get", ASSEMBLY_ID)])
        self.model.commit()
        self.assertEqual(self.remote.calls[1], ("commit", ASSEMBLY_ID, [{"op": "add", "itemID": CARGO_ID,
            "partID": 0, "position": point(-3, 0, 0), "rotation": point(0, 0, 0),
            "typeID": PRINTER_TYPE, "sourceLocationID": SHIP_ID, "sourceFlagID": 5}], 4))
        self.assertEqual(self.model.snapshot["revision"], 5)
        self.assertFalse(self.model.draft)

    def test_move_and_removal_use_installed_item_and_rejected_draft_can_be_discarded(self):
        self.remote.snapshot = snapshot(fitted=True)
        self.model.refresh()
        self.model.stage(FITTED_ID, (0, 0, 0), (0, 0, 0))
        self.assertEqual(self.model.draft[FITTED_ID]["op"], "move")
        self.model.remove(FITTED_ID)
        self.assertEqual(self.model.draft[FITTED_ID], {"op": "remove", "itemID": FITTED_ID})
        self.remote.diagnostics = [{"params": {"reason": "ASSEMBLY_LAYOUT_STALE"}}]
        self.model.commit()
        self.assertFalse(self.model.editable)
        self.assertTrue(self.model.draft)
        self.model.discard()
        self.assertFalse(self.model.draft)

    def test_same_relocation_revision_retains_draft_and_sends_zero_revision(self):
        self.remote.snapshot["relocation_revision"] = 0
        self.model.refresh()
        self.model.stage(CARGO_ID, *self.model.edit_position(CARGO_ID))
        draft = deepcopy(self.model.draft)
        self.model.refresh()
        self.assertEqual(self.model.draft, draft)
        self.model.commit()
        commit, = [call for call in self.remote.calls if call[0] == "commit"]
        self.assertEqual(commit, ("commit", ASSEMBLY_ID, list(draft.values()), 4, 0))
        self.assertFalse(self.model.draft)

    def test_refresh_discards_relocated_draft_even_when_fitting_revision_is_unchanged(self):
        self.remote.snapshot["relocation_revision"] = 2
        self.model.refresh()
        self.model.stage(CARGO_ID, *self.model.edit_position(CARGO_ID))
        self.remote.snapshot["relocation_revision"] = 5
        self.model.refresh()
        self.assertFalse(self.model.draft)
        self.assertIn("previous fitting draft was cleared", self.model.status)
        self.model.commit()
        self.assertFalse(any(call[0] == "commit" for call in self.remote.calls))
        self.model.stage(CARGO_ID, *self.model.edit_position(CARGO_ID))
        self.model.commit()
        commit, = [call for call in self.remote.calls if call[0] == "commit"]
        self.assertEqual(commit[-2:], (4, 5))

    def test_relocation_stale_diagnostic_disables_retries_until_refreshed(self):
        self.remote.snapshot["relocation_revision"] = 2
        self.model.refresh()
        self.model.stage(CARGO_ID, *self.model.edit_position(CARGO_ID))
        self.remote.diagnostics = [{"params": {"reason": "ASSEMBLY_RELOCATION_STALE"}}]
        self.remote.snapshot["relocation_revision"] = 5
        self.model.commit()
        self.model.commit()
        commit, = [call for call in self.remote.calls if call[0] == "commit"]
        self.assertEqual(commit[-2:], (4, 2))
        self.assertFalse(self.model.editable)
        self.assertIn("Refresh before applying changes", self.model.status)
        self.assertTrue(self.model.draft)
        self.model.refresh()
        self.assertTrue(self.model.editable)
        self.assertFalse(self.model.draft)

    def test_malformed_relocation_revision_leaves_snapshot_stale(self):
        self.remote.snapshot["relocation_revision"] = None
        with self.assertRaisesRegex(ValueError, "relocation revision is invalid"):
            self.model.refresh()
        self.assertFalse(self.model.editable)

    def test_negative_rotation_uses_same_footprint_and_normalizes_edit_controls(self):
        definition = self.model.definitions[str(PRINTER_TYPE)]
        self.assertEqual(_assembly_fitting_footprint(definition, (0, 0, 0), (0, -90, 0)),
                         _assembly_fitting_footprint(definition, (0, 0, 0), (0, 270, 0)))
        self.remote.snapshot = snapshot(fitted=True)
        self.remote.snapshot["interior_placements"][FITTED_ID]["rotation"]["y"] = -90
        self.model.refresh()
        self.assertEqual(self.model.edit_position(FITTED_ID)[1], (0, 270, 0))

    def test_new_module_selects_a_legal_rotation_when_identity_does_not_fit(self):
        self.remote.snapshot["part_definitions"][str(PART_TYPE)]["cells"] = [
            point(0, y, z) for y in range(3) for z in range(3)
        ]
        self.model.refresh()
        self.assertEqual(self.model.edit_position(CARGO_ID), ((0, 0, 0), (0, 0, 90)))
        self.model.stage(CARGO_ID, *self.model.edit_position(CARGO_ID))
        self.assertEqual(self.model.draft[CARGO_ID]["rotation"], point(0, 0, 90))

    def test_presets_require_clean_matching_preview_and_discard_late_results(self):
        self.model.refresh_presets()
        self.model.selected_preset = "saved"
        self.model.apply_preset()
        self.assertFalse(any(call[0] == "apply" for call in self.remote.calls))
        self.remote.preview_hook = self.model.invalidate
        self.model.preview_preset()
        self.assertIsNone(self.model.preview)
        self.assertFalse(self.model.can_apply_preset)
        self.model.refresh()
        self.remote.preview_hook = None
        self.model.preview_preset()
        self.assertTrue(self.model.can_apply_preset)
        self.model.apply_preset()
        self.assertIn(("apply", ASSEMBLY_ID, "saved", "bound-token"), self.remote.calls)
        self.assertFalse(self.model.can_apply_preset)
        self.model.preset_action("save", "  Spare  ")
        self.model.preset_action("rename", "My fitting")
        self.model.preset_action("delete")
        self.assertIn(("save", ASSEMBLY_ID, "Spare"), self.remote.calls)
        self.assertIn(("rename", ASSEMBLY_ID, "new", "My fitting"), self.remote.calls)
        self.assertIn(("delete", ASSEMBLY_ID, "new"), self.remote.calls)

    def test_attachment_draft_uses_typed_engine_and_never_places_thruster_interior(self):
        engine_id, thruster_id = CARGO_ID + 2, CARGO_ID + 3
        self.remote.snapshot.update(relocation_revision=3)
        mobility_layout(self.remote.snapshot)
        self.model.cargo_provider = lambda: (SHIP_ID, 5, (item(engine_id, ENGINE_TYPE), item(thruster_id, THRUSTER_TYPE)))
        self.model.refresh()
        self.model.stage(thruster_id, (0, 0, 0), (0, 0, 0))
        self.assertFalse(self.model.draft)
        self.model.stage_thruster(engine_id, 0, thruster_id)
        self.assertFalse(self.model.draft)
        self.model.stage(engine_id, (0, 0, 0), (0, 0, 0))
        self.assertEqual(tuple(self.model.booster_slots(engine_id)), tuple(range(6)))
        self.model.stage_thruster(engine_id, 6, thruster_id)
        self.assertNotIn(thruster_id, self.model.draft)
        self.model.stage_thruster(engine_id, 3, thruster_id)
        self.model.commit()
        commit = next(call for call in self.remote.calls if call[0] == "commit")
        self.assertEqual(commit[3:], (4, 3))
        self.assertEqual([change["op"] for change in commit[2]], ["add", "attach"])
        self.assertEqual(commit[2][1], {"op": "attach", "interiorItemID": engine_id, "hardpointIndex": 3,
                                       "attachedItemID": thruster_id, "typeID": THRUSTER_TYPE})

    def test_installed_thruster_detaches_before_engine_removal_and_relocation_clears_draft(self):
        engine_id, thruster_id = FITTED_ID + 2, FITTED_ID + 3
        self.remote.snapshot.update(relocation_revision=3, hardpoints=[
            {"interior_item_id": engine_id, "hardpoint_index": 3, "attached_item_id": thruster_id},
        ], modules={engine_id: {"type_id": ENGINE_TYPE}, thruster_id: {"type_id": THRUSTER_TYPE}})
        mobility_layout(self.remote.snapshot)
        self.model.refresh()
        self.assertEqual(self.model.booster_slots(engine_id)[3], thruster_id)
        self.model.remove(engine_id)
        self.assertFalse(self.model.draft)
        self.model.detach_thruster(engine_id, 3)
        self.model.remove(engine_id)
        self.model.commit()
        commit = next(call for call in self.remote.calls if call[0] == "commit")
        self.assertEqual(commit[2], [{"op": "detach", "attachedItemID": thruster_id}, {"op": "remove", "itemID": engine_id}])
        self.model.detach_thruster(engine_id, 3)
        self.model.observe_relocation("unanchored", 4)
        self.assertFalse(self.model.draft)


class Button(Widget):
    def Enable(self):
        self.enabled = True

    def Disable(self):
        self.enabled = False

    def SetLabel(self, value):
        self.label = value


class FittingScrollContainer(ScrollContainer):
    def ScrollToRevealChildVertical(self, child):
        self.revealed_child = child


class CargoCombo(Widget):
    def GetValue(self):
        return self.select


class AssemblyWindow(Widget):
    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self.sr = SimpleNamespace(main=Widget(parent=self))
        self.headerParent = Widget(parent=self)
        self.main_container = None

    def _layout(self):
        self.main_container = Widget(parent=self.sr.main)

    def OnSessionChanged(self, remote, session, change):
        return "stock"


class SmartAssemblyFittingWindowTests(unittest.TestCase):
    def setUp(self):
        self.remote = Remote(snapshot(online=True, fitted=True))
        self.registrations = set()
        self.recipe_service = SimpleNamespace(
            _facilities={FITTED_ID: "old ship facility"}, _selection_states_by_facility={},
            discontinue=lambda: self.destinations.append(("service discontinue",)),
        )
        self.cargo_requests = []
        self.component_inventory_calls = []
        self.ship_cargo_items = [item(CARGO_ID), item(CARGO_ID + 1, owner_id=OWNER_ID + 1)]
        self.recipes = []
        self.range_checks = []
        self.withdrawal_errors = []
        self.destinations = []
        self.positions = {ASSEMBLY_ID: 4900, SHIP_ID: 0, CARGO_ID: 7400, CARGO_ID + 1: 7401,
                          CARGO_ID + 2: 7300, CARGO_ID + 3: 7300, CARGO_ID + 4: 7300}
        self.session = SimpleNamespace(shipid=SHIP_ID, charid=OWNER_ID, solarsystemid=30000001)
        self.header_cr_data = None

        def candidate(item_id, group_id, category_id, owner_id=OWNER_ID):
            return SimpleNamespace(itemID=item_id, ballID=item_id, groupID=group_id, categoryID=category_id,
                                   ownerID=owner_id, typeID=item_id, name="Cargo")

        self.cloud = [candidate(CARGO_ID, 12, 2), candidate(CARGO_ID + 1, 12, 2),
                      candidate(CARGO_ID + 2, 15, 22), candidate(CARGO_ID + 3, 13, 22),
                      candidate(CARGO_ID + 4, 15, 22, OWNER_ID + 1)]
        ballpark = SimpleNamespace(componentRegistry={}, GetCrDataByFilter=lambda: {c.itemID: c for c in self.cloud})

        def get_inventory(ship_id):
            self.cargo_requests.append(ship_id)
            return SimpleNamespace(List=lambda flag: self.ship_cargo_items)

        def recipe_controller(**kwargs):
            facility_id = kwargs["facility_id"]
            controller = SimpleNamespace(
                _service=self.recipe_service,
                _selection_state=self.recipe_service._selection_states_by_facility.setdefault(
                    facility_id, SimpleNamespace(recipe_id=None)),
                _items_in_transfer_range=lambda: ["cargo row"],
                start=lambda inv: self.destinations.append(("start", inv.itemID, inv.locationFlag)),
                withdraw=lambda inv: self.destinations.append(("withdraw", inv.itemID, inv.locationFlag)),
            )
            self.recipes.append((kwargs, self.recipe_service._facilities[facility_id], controller))
            return controller

        def validate_transfer_range(anchor_id, container_id, max_distance):
            self.range_checks.append((anchor_id, container_id, max_distance))
            if abs(self.positions[anchor_id] - self.positions[container_id]) > max_distance:
                raise ValueError("Cargo outside transfer range")

        services = {"digitalChemistry": self.recipe_service, "michelle": SimpleNamespace(GetBallpark=lambda: ballpark,
                    GetCrData=lambda _item_id: self.header_cr_data),
                    "invCache": SimpleNamespace(GetInventoryFromId=get_inventory)}
        manager = SimpleNamespace(RemoteSvc=lambda name: self.remote, GetService=services.__getitem__,
            RegisterNotify=self.registrations.add, UnregisterNotify=self.registrations.remove)

        class ItemFloatingCargo:
            locationFlag = None

            def __init__(self, itemID):
                self.itemID = itemID

        inventory_calls = self.component_inventory_calls

        class SpaceComponentInventory:
            locationFlag = 5

            def __init__(self, itemID):
                self.itemID = itemID

            def GetInvID(self):
                return type(self).__name__, self.itemID

            def _GetInvCacheContainer(self):
                def get_items(**kwargs):
                    inventory_calls.append(("List", self.itemID, kwargs))
                    return []

                def get_capacity(flag):
                    inventory_calls.append(("GetCapacity", self.itemID, flag))
                    return SimpleNamespace(capacity=30000)

                return SimpleNamespace(List=get_items, GetCapacity=get_capacity)

            def _GetItems(self):
                broker = self._GetInvCacheContainer()
                return broker.List(flag=self.locationFlag) if self.locationFlag else broker.List()

            def GetItems(self):
                return self._GetItems()

            def GetCapacity(self):
                return self._GetInvCacheContainer().GetCapacity(self.locationFlag)

        class SpaceComponentGrid:
            def __init__(self, itemID):
                self.invController = self.__invControllerClass__(itemID=itemID)

        self.page = type("NativePanel", (AssemblyWindow,), {})
        self.namespace = {
            "AssemblyDockablePanel": self.page, "Container": Widget, "EveLabelMediumBold": Widget,
            "Align": SimpleNamespace(**{key: key for key in
                "TOALL TOPRIGHT TOTOP TOBOTTOM TOLEFT TORIGHT CENTERLEFT CENTERTOP".split()}),
            "evetypes": SimpleNamespace(GetName=lambda _id: "Emergency Printer"),
            "inv_const": SimpleNamespace(flagCargo=5, flagNone=0, flagSmartStorageUnit=66, categoryDeployable=22, playerDeployedContainers={12},
                                         groupAssemblyStorage=15), "session": self.session, "sm": manager,
            "RecipePageController": recipe_controller, "DigitalChemistryRecipePage": Widget,
        }
        self.enterContext(patch.dict(sys.modules, {
            "carbonui.control.button": SimpleNamespace(Button=Button),
            "carbonui.control.combo": SimpleNamespace(Combo=CargoCombo),
            "carbonui.control.scrollContainer": SimpleNamespace(ScrollContainer=FittingScrollContainer),
            "carbonui.control.singlelineedits.singleLineEditText": SimpleNamespace(SingleLineEditText=SingleLineEditText),
            "carbonui.primitives.fill": SimpleNamespace(Fill=Widget),
            "frontier.digitalchemistry.client.facility": SimpleNamespace(
                resolve_client_facility=lambda assembly_id, item_id, type_id: SimpleNamespace(
                    _creation_id=assembly_id, facility_id=item_id, type_id=type_id,
                    validate_transfer_range=lambda container_id: validate_transfer_range(assembly_id, container_id, 2500)),
            ),
            "frontier.digitalchemistry.client.utility": SimpleNamespace(
                prompt_error_message=lambda *args: self.withdrawal_errors.append(args),
            ),
            "frontier.digitalchemistry.common.errors": SimpleNamespace(ErrorHeaders=SimpleNamespace(COMPLETE="complete")),
            "eve.client.script.environment": SimpleNamespace(invControllers=SimpleNamespace(
                ShipCargo=lambda itemID: SimpleNamespace(itemID=itemID, locationFlag=5),
                SpaceComponentInventory=SpaceComponentInventory,
                ItemFloatingCargo=ItemFloatingCargo,
            )),
            "eve.client.script.ui.shared.inventory": SimpleNamespace(
                invContainers=SimpleNamespace(SpaceComponentInventory=SpaceComponentGrid)),
            "frontier.inventory.client.available": SimpleNamespace(
                _ball_cr_datas=lambda bp, cr_datas: bp.GetCrDataByFilter().values() if cr_datas is None else cr_datas,
            ),
            "spacecomponents.common.componentConst": SimpleNamespace(CARGO_BAY="cargo"),
            "spacecomponents.common.data": SimpleNamespace(get_space_component_for_type=lambda type_id, component:
                SimpleNamespace(hidden=False) if type_id == CARGO_ID + 3 and component == "cargo" else None),
            "spacecomponents.common.helper": SimpleNamespace(IsActiveComponent=lambda *_args: True),
        }))
        self.enterContext(patch("smart_assembly_fitting_3712181_adapter._assembly_fitting_log.exception"))
        _evejs_install_3712181_smart_assembly_fitting(self.namespace)
        _evejs_install_3712181_smart_assembly_fitting(self.namespace)
        controller = SimpleNamespace(item_id=ASSEMBLY_ID, type_id=ASSEMBLY_TYPE, is_owner=True)
        self.window = self.page(controller)
        self.window._layout()

    def open(self):
        self.window._evejs_assembly_fitting_button.func()
        return self.window._evejs_assembly_fitting_panel

    def test_owner_panel_retains_native_controls_and_invalidates_on_target_change(self):
        self.remote.presets_hook = lambda: (_ for _ in ()).throw(RuntimeError("preset service unavailable"))
        panel = self.open()
        self.assertEqual(panel._model.assembly_id, ASSEMBLY_ID)
        self.assertEqual(panel._model.status, "Presets unavailable. Fitting can still be edited.")
        self.assertEqual(list(panel._model.cargo), [CARGO_ID])
        self.assertEqual(self.cargo_requests, [SHIP_ID])
        self.assertFalse(self.window.main_container.display)
        panel.OnSmartAssemblyFittingChanged(ASSEMBLY_ID + 1, {})
        self.assertFalse(panel._model.stale)
        panel.OnSmartAssemblyFittingChanged(ASSEMBLY_ID, {})
        self.assertTrue(panel._model.stale)
        self.assertEqual(self.window.OnSessionChanged(False, self.session, {"shipid": (SHIP_ID, 14)}), "stock")
        self.assertTrue(panel.destroyed)
        self.assertTrue(self.window.main_container.display)
        self.assertFalse(self.registrations)
        self.window.controller.is_owner = False
        self.window._layout()
        self.assertIsNone(self.window._evejs_assembly_fitting_button)

    def test_optional_resource_preview_shows_fitted_and_current_values(self):
        panel = self.open()
        self.assertFalse(panel._resources.display)
        fitted = {"status": "available", "mode": "fitted", "power_output_mw": 15, "power_load_mw": 1.25,
                  "cpu_output_tf": 20, "cpu_load_tf": 5}
        self.remote.snapshot["resource_preview"] = {**fitted, "live": {**fitted, "power_output_mw": 0,
            "power_load_mw": 0, "cpu_output_tf": 0, "cpu_load_tf": 0}}
        panel._run(panel._refresh)
        self.assertTrue(panel._resources.display)
        self.assertIn("Fitted load / output<br>Power Grid 1.25 / 15 MW<br>CPU 5 / 20 tf", panel._resources.text)
        self.assertIn("Current load / output<br>Power Grid 0 / 0 MW<br>CPU 0 / 0 tf", panel._resources.text)

        self.remote.snapshot["resource_preview"] = {**fitted, "live": {**fitted, "power_load_mw": float("nan")}}
        panel._run(panel._refresh)
        self.assertIn("Fitted load / output", panel._resources.text)
        self.assertIn("Current<br>Power Grid and CPU unavailable.", panel._resources.text)
        panel._choose_item(FITTED_ID)
        self.assertTrue(panel._recipe_button.enabled)

        panel.OnSmartAssemblyFittingChanged(ASSEMBLY_ID, {})
        self.assertFalse(panel._resources.display)

    def test_optional_network_allocation_shows_draw_and_keeps_local_preview_usable(self):
        panel = self.open()
        preview = {"status": "available", "power_output_mw": 0, "power_load_mw": 1,
                   "cpu_output_tf": 0, "cpu_load_tf": 5}
        self.remote.snapshot["resource_preview"] = {**preview, "network": {
            "status": "available", "node_id": 9988400001104, "power_draw_mw": 1,
            "cpu_draw_tf": 5, "powered_modules": 1, "suspended_modules": 1,
        }}
        panel._run(panel._refresh)
        self.assertIn("Network Node 9988400001104 draw<br>Power Grid 1 MW<br>CPU 5 tf", panel._resources.text)
        self.assertIn("1 module awaiting power", panel._resources.text)

        for network, detail in (({"status": "offline", "node_id": 9988400001104}, "Offline."),
                                ({"status": "unlinked"}, "Link required."),
                                ({"status": "available", "power_draw_mw": float("nan")}, "Resources unavailable.")):
            self.remote.snapshot["resource_preview"]["network"] = network
            panel._run(panel._refresh)
            self.assertIn(detail, panel._resources.text)
            self.assertIn("Fitted load / output", panel._resources.text)

    def test_module_power_failure_displays_the_server_notice(self):
        panel = self.open()
        panel._choose_item(FITTED_ID)
        failure = RuntimeError("CustomNotify")
        failure.msg = "CustomNotify"
        failure.dict = {"notify": "This module needs 5 tf of CPU from the linked Network Node."}

        def reject_power(*args):
            raise failure

        with patch.object(self.remote, "activate_ability", side_effect=reject_power):
            panel._run(panel._toggle_power)
        self.assertEqual(panel._status.text, failure.dict["notify"])
        self.assertTrue(panel._model.snapshot["module_online"][FITTED_ID])

    def test_fitted_recipe_page_binds_and_releases_only_its_explicit_facility(self):
        panel = self.open()
        panel._choose_item(FITTED_ID)
        self.assertTrue(panel._recipe_button.enabled)
        panel._recipe_button.func()
        args, facility, _ = self.recipes[0]
        self.assertEqual(args, {"creation_id": ASSEMBLY_ID, "facility_id": FITTED_ID, "facility_type_id": PRINTER_TYPE})
        self.assertEqual((facility._creation_id, facility.facility_id, facility.type_id), (ASSEMBLY_ID, FITTED_ID, PRINTER_TYPE))
        self.assertEqual(self.session.shipid, SHIP_ID)
        self.assertFalse(panel._content.display)
        panel._close_recipes()
        self.assertNotIn(FITTED_ID, self.recipe_service._facilities)
        self.assertTrue(panel._content.display)
        self.window.Close()
        self.assertFalse(self.registrations)

    def test_engine_shows_attachment_slots_without_showing_exterior_modules_as_interior(self):
        engine_id, thruster_id, installed_id = FITTED_ID + 2, CARGO_ID + 3, FITTED_ID + 4
        self.ship_cargo_items.append(item(thruster_id, THRUSTER_TYPE))
        self.remote.snapshot = mobility_layout(snapshot())
        self.remote.snapshot.update(modules={
            engine_id: {"type_id": ENGINE_TYPE, "abilities": ["online", "offline"]},
            installed_id: {"type_id": THRUSTER_TYPE, "abilities": []},
        }, hardpoints=[{"interior_item_id": engine_id, "hardpoint_index": 5, "attached_item_id": installed_id}])
        panel = self.open()
        panel._choose_item(engine_id)
        self.assertTrue(panel._booster_panel.display)
        self.assertEqual(len(panel._booster_rows.children), 6)
        self.assertEqual(panel._booster_source.GetValue(), thruster_id)
        panel._booster_rows.children[0].Find("Stage attachment").func()
        self.assertEqual(panel._model.pending_thruster(engine_id, 0), thruster_id)
        panel._booster_rows.children[-1].Find("Stage detachment").func()
        self.assertEqual(panel._model.draft[installed_id], {"op": "detach", "attachedItemID": installed_id})
        panel._choose_item(installed_id)
        self.assertFalse(panel._queue.enabled)
        self.assertFalse(panel._remove.enabled)
        self.assertFalse(panel._power.display)
        self.assertIn("exterior booster slot", panel._grid_layer.text)

    def test_relocation_closes_old_recipe_bindings_and_reopens_fresh_after_assembly_online(self):
        self.remote.snapshot["relocation_revision"] = 10
        signal = SimpleNamespace(connect=lambda callback: setattr(self, "power_changed", callback),
                                 disconnect=lambda callback: setattr(self, "power_changed", None))
        self.window.controller.on_state_changed = signal
        panel = self.open()
        panel._choose_item(FITTED_ID)
        released = []
        with patch("smart_assembly_fitting_3712181_adapter._assembly_fitting_bind_recipe_cargo",
                   side_effect=lambda *_: lambda: released.append(True)):
            panel._recipe_button.func()
            old_overlay = panel._recipe_host
            _, _, old_controller = self.recipes[0]
            old_controller._selection_state.recipe_id = 90210
            old_service_action = old_controller._service.discontinue
            stock = self.window.main_container
            panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID + 1, "unanchored", 11)
            panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "unanchored", 10)
            self.assertIs(panel._recipe_host, old_overlay)
            panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "unanchoring", 11)
            self.assertTrue(old_overlay.destroyed)
            self.assertFalse(stock.display)
            self.assertEqual(released, [True])
            self.assertNotIn(FITTED_ID, self.recipe_service._facilities)
            self.assertNotIn(FITTED_ID, self.recipe_service._selection_states_by_facility)
            old_controller.start(SimpleNamespace(itemID=SHIP_ID, locationFlag=5))
            old_service_action()
            self.assertFalse(self.destinations)
            panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "unanchored", 12)
            panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "anchoring", 13)
            self.remote.snapshot.update(relocation_revision=14, assembly_status=1)
            panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "anchored", 14)
            self.assertIsNone(panel._recipe_host)
            self.assertTrue(panel._model.editable)
            self.remote.snapshot["assembly_status"] = 2
            self.power_changed()
            self.assertIsNotNone(panel._recipe_host)
            self.assertIs(panel._window.main_container, stock)
            self.assertEqual(len(self.recipes), 2)
            _, _, current_controller = self.recipes[-1]
            self.assertIsNone(current_controller._selection_state.recipe_id)
            self.assertIsNone(panel._recipe_to_restore)
            old_controller.withdraw(SimpleNamespace(itemID=SHIP_ID, locationFlag=5))
            current_controller.start(SimpleNamespace(itemID=SHIP_ID, locationFlag=5))
            self.assertEqual(self.destinations, [("start", SHIP_ID, 5)])
            panel.Close()
            self.assertEqual(released, [True, True])
            self.assertIsNone(self.power_changed)
            self.assertTrue(stock.display)

    def test_relocation_rejects_late_snapshots_and_does_not_restore_a_removed_recipe_module(self):
        self.remote.snapshot["relocation_revision"] = 1
        panel = self.open()
        panel._choose_item(FITTED_ID)
        panel._recipe_button.func()

        def relocate_while_snapshot_in_flight():
            self.remote.get_hook = None
            panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "unanchored", 2)
            self.remote.snapshot = snapshot(online=True, fitted=False)
            self.remote.snapshot["relocation_revision"] = 3
            panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "anchored", 3)

        self.remote.get_hook = relocate_while_snapshot_in_flight
        panel._run(panel._refresh)
        self.assertEqual(self.remote.calls.count(("get", ASSEMBLY_ID)), 3)
        self.assertEqual(panel._model.snapshot["relocation_revision"], 3)
        self.assertFalse(panel._model.stale)
        self.assertIsNone(panel._recipe_host)
        self.assertIsNone(panel._recipe_to_restore)
        self.assertEqual(len(self.recipes), 1)
        panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "anchored", 3)
        panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "unanchored", 2)
        panel.OnSmartAssemblyFittingChanged(ASSEMBLY_ID, {"relocation_revision": 1})
        self.assertFalse(panel._model.stale)
        self.remote.snapshot["relocation_revision"] = 1
        panel._run(panel._refresh)
        self.assertTrue(panel._model.stale)
        self.assertEqual(panel._model.snapshot["relocation_revision"], 3)

    def test_relocation_during_stock_recipe_construction_leaves_no_overlay_or_facility(self):
        self.remote.snapshot["relocation_revision"] = 4
        panel = self.open()
        original = self.namespace["RecipePageController"]
        closed = []

        def controller(**kwargs):
            result = original(**kwargs)
            result.close = lambda: closed.append(True)
            panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "unanchored", 5)
            return result

        self.namespace["RecipePageController"] = controller
        panel._choose_item(FITTED_ID)
        panel._recipe_button.func()
        self.assertEqual(closed, [True])
        self.assertIsNone(panel._recipe_host)
        self.assertIsNone(panel._recipe_to_restore)
        self.assertTrue(panel._content.display)
        self.assertNotIn(FITTED_ID, self.recipe_service._facilities)
        self.assertNotIn(FITTED_ID, self.recipe_service._selection_states_by_facility)

    def test_authoritative_snapshot_resyncs_fitting_when_relocation_notices_were_missed(self):
        self.remote.snapshot["relocation_revision"] = 14
        panel = self.open()
        panel._choose_item(FITTED_ID)
        panel._recipe_button.func()
        old_overlay = panel._recipe_host
        self.recipes[0][-1]._selection_state.recipe_id = 90210
        panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "invalid", 15)
        self.assertIs(panel._recipe_host, old_overlay)
        self.remote.snapshot["relocation_revision"] = 16
        panel._run(panel._refresh)
        self.assertTrue(old_overlay.destroyed)
        self.assertEqual(panel._model.relocation_revision, 16)
        self.assertIsNot(panel._recipe_host, old_overlay)
        self.assertIsNone(self.recipes[-1][-1]._selection_state.recipe_id)
        panel.Close()
        self.remote.snapshot.update(relocation_revision=20, assembly_status=1)
        reopened = self.open()
        self.assertTrue(reopened._model.editable)
        self.assertEqual(reopened._model.relocation_revision, 20)
        self.assertIsNone(reopened._recipe_host)

    def test_relocation_clears_draft_and_refreshes_a_compatible_preset_preview(self):
        self.remote.snapshot = snapshot(fitted=True)
        self.remote.snapshot["relocation_revision"] = 5
        panel = self.open()
        model = panel._model
        panel._choose_preset(model.presets[0])
        panel._preview.func()
        self.assertTrue(model.can_apply_preset)
        panel._pending_delete = "saved"
        panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "unanchored", 6)
        self.assertFalse(model.presets)
        self.assertIsNone(panel._pending_delete)
        self.assertIsNone(model.selected_preset)
        self.assertIsNone(model.preview)
        panel._apply_preset.func()
        self.assertFalse(any(call[0] == "apply" for call in self.remote.calls))
        self.remote.snapshot["relocation_revision"] = 7
        self.remote.preview_result["data"]["previewToken"] = "new-token"
        panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "anchored", 7)
        self.assertEqual(model.preview["data"]["previewToken"], "new-token")
        self.assertEqual(self.remote.calls.count(("preview", ASSEMBLY_ID, "saved")), 2)
        panel._choose_item(CARGO_ID)
        panel._queue.func()
        self.assertTrue(model.draft)
        self.remote.commit_hook = lambda: panel.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "unanchoring", 8)
        panel._apply.func()
        self.assertFalse(model.draft)
        self.assertTrue(model.stale)
        self.assertIn("after the assembly is anchored", model.status)
        self.assertEqual(self.remote.calls[-1][-1], 7)

    def test_selected_printer_controller_uses_assembly_and_module_revision(self):
        self.remote.snapshot = snapshot(fitted=True)
        self.remote.hardpoint = {
            "host_id": ASSEMBLY_ID, "module_item_id": FITTED_ID, "slot_id": "controller", "revision": 0,
            "installed": None, "can_install": True, "can_edit": True, "blocker": None,
            "eligible_items": [{"item_id": CARGO_ID + 10, "quantity": 2}],
        }
        panel = self.open()
        self.assertFalse(panel._controller_panel.display)
        panel._choose_item(FITTED_ID)
        self.assertTrue(panel._controller_panel.display)
        self.assertTrue(panel._controller_mount.enabled)
        self.assertFalse(panel._controller_remove.enabled)
        panel._controller_mount.func()
        self.assertIn(("edit hardpoint", ASSEMBLY_ID, FITTED_ID, "controller", "install", 0, CARGO_ID + 10), self.remote.calls)
        self.assertEqual(panel._controller_mount.label, "Replace")
        self.assertIn("Raises host EM", panel._controller_status.text)

        self.remote.hardpoint_error = "CHEMISTRY_HARDPOINT_REVISION_CHANGED"
        panel._controller_mount.func()
        self.assertIn(("edit hardpoint", ASSEMBLY_ID, FITTED_ID, "controller", "replace", 1, CARGO_ID + 10), self.remote.calls)
        self.assertIn("controller changed", panel._model.status)
        self.remote.hardpoint_error = None
        panel._controller_remove.func()
        self.assertIn(("edit hardpoint", ASSEMBLY_ID, FITTED_ID, "controller", "remove", 1, None), self.remote.calls)
        self.assertFalse(panel._controller_remove.enabled)
        panel._choose_item(CARGO_ID)
        self.assertFalse(panel._controller_panel.display)

    def test_failed_controller_snapshot_leaves_the_recipe_action_available(self):
        panel = self.open()
        with patch.object(self.remote, "get_chemistry_hardpoint", side_effect=AttributeError):
            panel._choose_item(FITTED_ID)
        self.assertFalse(panel._controller_panel.display)
        self.assertTrue(panel._recipe_button.enabled)
        panel._recipe_button.func()
        self.assertEqual(len(self.recipes), 1)

    def test_stock_headers_use_the_selected_assembly_id_and_type(self):
        for type_id in (87120, 87566, 88063, 88064, 88067, 90184, 77917, 88082, 88083, 91871, 88092):
            self.window.controller.type_id = type_id
            self.remote.snapshot["type_id"] = type_id
            self.window._layout()
            panel = self.open()
            self.assertEqual((panel._model.type_id, panel._model.assembly_id), (type_id, ASSEMBLY_ID))
            self.assertIsNotNone(panel._model.snapshot)
            self.assertFalse(self.window.main_container.display)
            if type_id in (77917, 88082, 88083, 91871, 88092):
                self.assertIsNone(panel._assembly_power)
        self.window.controller.type_id = 88068
        self.window._layout()
        self.assertTrue(self.window.main_container.display)
        self.assertIsNone(self.window._evejs_assembly_fitting_button)

    def test_header_and_open_require_ready_assembly_without_blocking_stock_window(self):
        self.header_cr_data = {"assembly_status": 5}
        reads = list(self.remote.capability_reads)
        self.window._layout()
        self.assertIsNone(self.window._evejs_assembly_fitting_button)
        self.assertTrue(self.window.main_container.display)
        self.assertEqual(self.remote.capability_reads, reads)
        self.header_cr_data = {"assembly_status": 1, "component_activate": (False, 100)}
        self.window._layout()
        self.assertIsNone(self.window._evejs_assembly_fitting_button)
        self.assertEqual(self.remote.capability_reads, reads)

        self.header_cr_data["component_activate"] = (True, None)
        self.window._layout()
        control = self.window._evejs_assembly_fitting_button
        self.assertIsNotNone(control)
        self.remote.can_fit = False
        control.func()
        self.assertTrue(control.destroyed)
        self.assertIsNone(getattr(self.window, "_evejs_assembly_fitting_panel", None))
        self.assertTrue(self.window.main_container.display)
        self.assertFalse(any(kind == "get" for kind, *_ in self.remote.calls))

        self.remote.can_fit = True
        self.remote.capability_error = RuntimeError("unavailable remote capability")
        self.window._layout()
        self.assertIsNone(self.window._evejs_assembly_fitting_button)
        self.assertTrue(self.window.main_container.display)
        self.remote.capability_error = None
        result = {"itemID": ASSEMBLY_ID, "canFit": True, "canRelocate": False,
                  "relocationPhase": None, "relocationRevision": None}
        with patch.object(self.remote, "get_assembly_action_capabilities", return_value=result):
            self.window._layout()
            self.assertIsNotNone(self.open()._model.snapshot)

    def test_wave_four_passive_fitting_keeps_the_selected_stock_operations(self):
        groups = {
            88086: ("Link gate", "Jump"), 84955: ("Link gate", "Jump"),
            95627: ("Choose destination", "Launch"), 95677: ("Choose destination", "Launch"),
            92279: ("Load ammunition", "Turret settings"), 92401: ("Load ammunition", "Turret settings"),
            92404: ("Load ammunition", "Turret settings"),
        }
        for type_id, operations in groups.items():
            for online in (False, True):
                with self.subTest(type_id=type_id, online=online):
                    state = snapshot(online=online, fitted=True)
                    state["type_id"] = type_id
                    state["modules"][FITTED_ID] = {"type_id": BRACE_TYPE, "abilities": []}
                    state["module_definitions"] = {str(BRACE_TYPE): {
                        "occupancy": {"length": 5, "width": 1, "height": 1},
                    }}
                    self.remote.snapshot = state
                    self.window.controller.type_id = type_id
                    self.window._layout()
                    native = self.window.main_container
                    commands = [Widget(parent=native, label=action) for action in operations]

                    panel = self.open()
                    panel._choose_item(FITTED_ID)
                    self.assertTrue(any("Passive" in row.label for row in panel._items.children))
                    self.assertEqual(panel._model.editable, not online)
                    self.assertIsNone(panel._assembly_power)
                    self.assertFalse(panel._power.display)
                    self.assertFalse(panel._recipe_button.display)
                    before = list(self.remote.calls)
                    panel._power.func()
                    panel._recipe_button.func()
                    self.assertEqual(before, self.remote.calls)
                    self.assertIs(self.window.main_container, native)
                    self.assertEqual(native.children, commands)
                    self.assertFalse(native.display)
                    panel.Close()
                    self.assertTrue(native.display)
                    self.assertTrue(all(not command.destroyed for command in commands))

    def test_larger_wave_two_grid_scrolls_to_the_selected_row(self):
        self.remote.snapshot["part_definitions"][str(PART_TYPE)]["cells"] = [
            point(x, y, 0) for x in range(8) for y in range(7)
        ]
        panel = self.open()
        panel._choose_cell((7, 6, 0))
        self.assertEqual(len(panel._grid.children), 7)
        selected_row = panel._grid.revealed_child
        self.assertEqual(selected_row.children[0].text, "Y 6")
        self.assertEqual(selected_row.children[-1].label, "7 ●")

    def test_field_storage_context_composes_with_stock_menu(self):
        self.open_local_assembly_context(FIELD_STORAGE_TYPE)

    def test_refuge_context_composes_with_berthing_and_ship_fitting_menu(self):
        self.open_local_assembly_context(REFUGE_TYPE)

    def test_wave_five_context_admits_only_completed_owned_assemblies(self):
        self.session.solarsystemid = 30000001
        context_entry = self.namespace["_evejs_assembly_fitting_context_entry"]
        row = dict(itemID=ASSEMBLY_ID, categoryID=22, ownerID=OWNER_ID, component_activate=(True, None))
        for type_id in WAVE_FIVE_TYPES:
            for state in (1, 2):
                with self.subTest(type_id=type_id, state=state):
                    entry = context_entry(ASSEMBLY_ID, {**row, "typeID": type_id, "assembly_status": state})
                    self.assertEqual(entry[0], "Fit Modules")
                    self.assertEqual(entry[2], (ASSEMBLY_ID,))

        row.update(typeID=WAVE_FIVE_TYPES[0], assembly_status=1)
        for disallowed in ({"assembly_status": 0}, {"assembly_status": 4}, {"assembly_status": 5},
                           {"component_activate": (False, 10)}, {"categoryID": 6},
                           {"ownerID": OWNER_ID + 1}, {"typeID": 88097}):
            self.assertIsNone(context_entry(ASSEMBLY_ID, {**row, **disallowed}))
        self.remote.can_fit = False
        self.assertIsNone(context_entry(ASSEMBLY_ID, {**row, "assembly_status": None, "component_activate": None}))
        self.remote.can_fit = True
        self.assertIsNotNone(context_entry(ASSEMBLY_ID, {**row, "ownerID": None, "charID": OWNER_ID}))
        self.assertIsNone(context_entry(ASSEMBLY_ID + 1, row))
        self.session.solarsystemid = None
        self.assertIsNone(context_entry(ASSEMBLY_ID, row))

    def test_wave_five_context_keeps_stock_actions_and_changes_local_assembly_power(self):
        self.open_local_assembly_context(WAVE_FIVE_TYPES[0])

    def open_local_assembly_context(self, type_id):
        self.remote.snapshot["type_id"] = type_id
        if type_id in WAVE_FIVE_TYPES:
            self.remote.snapshot["modules"][FITTED_ID] = {"type_id": BRACE_TYPE, "abilities": []}
        self.session.solarsystemid = 30000001
        cr_data = SimpleNamespace(itemID=ASSEMBLY_ID, categoryID=22, ownerID=OWNER_ID, typeID=type_id,
                                   assembly_status=2, component_activate=(True, None))
        manager = self.namespace["sm"]
        manager.GetService("michelle").GetCrData = lambda _item_id: cr_data
        self.namespace["AssemblyController"] = lambda item_id, type_id, owner_id, _wallet: SimpleNamespace(
            item_id=item_id, type_id=type_id, owner_id=owner_id, state=None,
        )

        class Window(Widget):
            instance = None

            @classmethod
            def GetIfOpen(cls):
                return cls.instance

            @classmethod
            def Open(cls, **attributes):
                cls.instance = cls()
                cls.instance.ApplyAttributes(attributes)

            def ApplyAttributes(self, _attributes):
                pass

            def GetMainArea(self):
                return self

        if type_id == FIELD_STORAGE_TYPE:
            stock_actions = ["Open cargo"]
        elif type_id == REFUGE_TYPE:
            stock_actions = ["Berth ship", "Fit visiting ship"]
        else:
            stock_actions = ["Show Info", "Dismantle"]
        relocation_actions = [] if type_id in WAVE_FIVE_TYPES else ["Relocate Assembly"]

        class MenuSvc:
            def CelestialMenu(self, item_id, *_args):
                return [[action, None, (item_id,)] for action in stock_actions]

        with patch.dict(sys.modules, {
            "carbonui.control.window": SimpleNamespace(Window=Window),
            "frontier.smart_assemblies.client.window.window": SimpleNamespace(
                _evejs_assembly_fitting_context_entry=self.namespace["_evejs_assembly_fitting_context_entry"],
            ),
        }):
            _evejs_install_3712181_smart_assembly_relocation({
                "MenuSvc": MenuSvc, "sm": manager, "session": self.session,
            })
            menu = MenuSvc()
            options = menu.CelestialMenu(ASSEMBLY_ID)
            self.assertEqual([row[0] for row in options], stock_actions + relocation_actions + ["Fit Modules"])
            cr_data.ownerID = OWNER_ID + 1
            self.assertEqual([row[0] for row in menu.CelestialMenu(ASSEMBLY_ID)], stock_actions)
            options[-1][1](*options[-1][2])
            self.assertNotIn("_evejs_assembly_standalone_fitting_window", self.namespace)
            cr_data.ownerID = OWNER_ID
            options[-1][1](*options[-1][2])

        window = self.namespace["_evejs_assembly_standalone_fitting_window"].GetIfOpen()
        panel = window._evejs_assembly_fitting_panel
        self.assertEqual((panel._model.snapshot["item_id"], panel._model.snapshot["type_id"]), (ASSEMBLY_ID, type_id))
        self.assertTrue(self.window.main_container.display)
        self.assertEqual(panel._assembly_power.label, "Take assembly offline")
        if type_id in WAVE_FIVE_TYPES:
            panel._choose_item(FITTED_ID)
            self.assertFalse(panel._power.display)
            self.assertFalse(panel._recipe_button.display)
        panel._assembly_power.func()
        self.assertTrue(panel._model.editable)
        self.assertEqual(window.controller.state, 1)
        self.assertEqual(panel._assembly_power.label, "Bring assembly online")
        panel._assembly_power.func()
        self.assertEqual(self.remote.calls.count(("assembly power", ASSEMBLY_ID, False)), 1)
        self.assertEqual(self.remote.calls.count(("assembly power", ASSEMBLY_ID, True)), 1)
        window.OnSessionChanged(False, self.session, {"solarsystemid": (30000001, 30000002)})
        self.assertTrue(window.destroyed)
        self.assertNotIn(panel, self.registrations)

    def test_fitted_recipe_fallback_uses_assembly_range_for_ship_cargo_and_storage(self):
        panel = self.open()
        panel._choose_item(FITTED_ID)
        panel._recipe_button.func()
        _, facility, controller = self.recipes[0]
        can, storage = controller.get_nearby_inventories()
        self.assertEqual((can.itemID, can.locationFlag, storage.itemID, storage.locationFlag),
                         (CARGO_ID, None, CARGO_ID + 3, 5))
        controller.start(can)
        controller.withdraw(can)
        self.assertEqual(self.destinations, [("start", CARGO_ID, 0), ("withdraw", CARGO_ID, 0)])
        self.assertIsNone(can.locationFlag)
        self.assertIn((ASSEMBLY_ID, CARGO_ID, 2500), self.range_checks)
        self.assertIn((ASSEMBLY_ID, CARGO_ID + 1, 2500), self.range_checks)
        self.assertIn((ASSEMBLY_ID, SHIP_ID, 2500), self.range_checks)
        self.assertTrue(all(anchor_id == ASSEMBLY_ID for anchor_id, _, _ in self.range_checks))
        self.positions[SHIP_ID] = 2500
        self.assertEqual(controller.get_nearby_inventories()[0].itemID, SHIP_ID)
        self.assertEqual([c.itemID for c in controller._evejs_fitted_chemistry_storage_candidates(self.cloud)], [CARGO_ID + 2])
        self.assertEqual(controller._evejs_fitted_chemistry_storage_reader(CARGO_ID + 2), {"items": []})
        self.assertEqual(self.remote.calls[-1], ("storage", ASSEMBLY_ID, FITTED_ID, CARGO_ID + 2))
        self.assertEqual(facility._creation_id, ASSEMBLY_ID)

    def test_empty_onboard_cargo_still_excludes_every_external_location(self):
        self.remote.snapshot["onboard_cargo"] = {"location_id": ASSEMBLY_ID, "flag_id": 5,
            "capacity": 250, "allow_take": True, "allow_add": True}
        self.positions[SHIP_ID] = 2500
        panel = self.open()
        panel._choose_item(FITTED_ID)
        panel._recipe_button.func()
        _, _, controller = self.recipes[0]
        onboard, = controller.get_nearby_inventories()
        self.assertEqual((onboard.itemID, onboard.locationFlag, onboard.GetItems()), (ASSEMBLY_ID, 5, []))
        self.assertFalse(hasattr(controller, "_evejs_fitted_chemistry_storage_candidates"))
        self.assertFalse(hasattr(controller, "_evejs_fitted_chemistry_storage_reader"))
        self.assertIsNone(controller._jettison_instead(SimpleNamespace(msg="DestinationFull", dict={"free": 0})))
        self.assertEqual(self.withdrawal_errors, [("DestinationFull", "complete", {"free": 0})])

    def test_field_storage_fitted_recipes_use_its_real_flag_zero_hold(self):
        self.window.controller.type_id = FIELD_STORAGE_TYPE
        self.remote.snapshot["type_id"] = FIELD_STORAGE_TYPE
        self.remote.snapshot["onboard_cargo"] = {"location_id": ASSEMBLY_ID, "flag_id": 0,
            "capacity": 30000, "allow_take": True, "allow_add": True, "inventory_kind": "field_storage"}
        self.window._layout()
        panel = self.open()
        panel._choose_item(FITTED_ID)
        panel._recipe_button.func()
        _, _, controller = self.recipes[-1]
        onboard, = controller.get_nearby_inventories()
        self.assertEqual((onboard.itemID, onboard.locationFlag), (ASSEMBLY_ID, 0))
        self.assertFalse(hasattr(controller, "_evejs_fitted_chemistry_storage_candidates"))
        # The stock cargo panel and input variant picker round-trip this inventory ID.
        inventories = sys.modules["eve.client.script.environment"].invControllers
        name, location_id = onboard.GetInvID()
        selected = getattr(inventories, name)(itemID=location_id)
        inv_containers = sys.modules["eve.client.script.ui.shared.inventory"].invContainers
        grid = getattr(inv_containers, name)(itemID=location_id)
        self.assertEqual(grid.invController.locationFlag, 0)
        selected.GetItems()
        self.assertEqual(selected.GetCapacity().capacity, 30000)
        self.assertEqual(self.component_inventory_calls, [("List", ASSEMBLY_ID, {"flag": 0}),
                                                          ("GetCapacity", ASSEMBLY_ID, 0)])
        self.assertEqual(inventories.SpaceComponentInventory.locationFlag, 5)
        controller.start(selected)
        controller.withdraw(selected)
        self.assertEqual(self.destinations, [("start", ASSEMBLY_ID, 0), ("withdraw", ASSEMBLY_ID, 0)])

    def test_smart_storage_fitted_recipe_binds_and_releases_only_its_owner_partition(self):
        self.window.controller.type_id = MINI_STORAGE_TYPE
        self.remote.snapshot["type_id"] = MINI_STORAGE_TYPE
        self.remote.snapshot["onboard_cargo"] = {
            "location_id": ASSEMBLY_ID, "flag_id": 66, "capacity": 20000, "allow_take": True,
            "allow_add": True, "inventory_kind": "smart_storage",
        }
        michelle = self.namespace["sm"].GetService("michelle")
        michelle.GetCrData = lambda item_id: SimpleNamespace(name="Owner partition")
        bound = []
        received = []

        def bind_storage(controller, candidate, reader):
            bound.append((candidate.itemID, candidate.typeID, candidate.ownerID, candidate.name))
            received.append(reader(candidate.itemID))
            controller.get_nearby_inventories = lambda: [SimpleNamespace(itemID=candidate.itemID, locationFlag=66)]
            return lambda: bound.append("released")

        with patch.dict(sys.modules, {"frontier.digitalchemistry.client.ui.active_recipe_panel":
                                      SimpleNamespace(_evejs_bind_onboard_chemistry_storage=bind_storage)}):
            self.window._layout()
            panel = self.open()
            panel._choose_item(FITTED_ID)
            panel._recipe_button.func()
        self.assertEqual(bound, [(ASSEMBLY_ID, MINI_STORAGE_TYPE, OWNER_ID, "Owner partition")])
        self.assertEqual(received, [{"items": []}])
        self.assertEqual(self.remote.calls[-1], ("storage", ASSEMBLY_ID, FITTED_ID, ASSEMBLY_ID))
        _, _, controller = self.recipes[-1]
        onboard, = controller.get_nearby_inventories()
        controller.start(onboard)
        controller.withdraw(onboard)
        self.assertEqual(self.destinations, [("start", ASSEMBLY_ID, 66), ("withdraw", ASSEMBLY_ID, 66)])
        panel._close_recipes()
        self.assertEqual(bound[-1], "released")

    def test_relay_uses_visible_nearby_cargo_and_excludes_hidden_relay_holds(self):
        self.window.controller.type_id = RELAY_TYPE
        self.remote.snapshot["type_id"] = RELAY_TYPE
        self.remote.snapshot["onboard_cargo"] = None
        self.cloud[-2].typeID = FIELD_STORAGE_TYPE
        self.cloud[-1].typeID = RELAY_TYPE
        self.cloud[-1].ownerID = OWNER_ID
        self.positions[SHIP_ID] = 2500
        def get_component(type_id, _component):
            if type_id in (FIELD_STORAGE_TYPE, RELAY_TYPE):
                return SimpleNamespace(hidden=type_id == RELAY_TYPE)
            return None

        with patch.object(sys.modules["spacecomponents.common.data"], "get_space_component_for_type", get_component):
            self.window._layout()
            panel = self.open()
            panel._choose_item(FITTED_ID)
            panel._recipe_button.func()
            _, _, controller = self.recipes[-1]
            self.assertEqual([(inv.itemID, inv.locationFlag) for inv in controller.get_nearby_inventories()],
                             [(SHIP_ID, 5), (CARGO_ID, None), (CARGO_ID + 3, 0)])

    def test_blocked_preset_displays_missing_components_without_enabling_apply(self):
        self.remote.snapshot = snapshot()
        self.remote.preview_result = {
            "success": False, "diagnostics": [{"params": {"reason": "PRESET_COMPONENTS_MISSING"}}],
            "data": {"missing": [{"typeID": PRINTER_TYPE, "quantity": 1}], "moduleChanges": [
                {"typeID": PRINTER_TYPE, "action": "added", "after": {"position": point(-3, 0, 0)}},
            ]},
        }
        panel = self.open()
        panel._choose_preset(self.remote.presets[0])
        panel._preview.func()
        self.assertIn("Missing 1 × Emergency Printer", panel._preset_preview.text)
        self.assertIn("Added Emergency Printer at (-3, 0, 0)", panel._preset_preview.text)
        self.assertFalse(panel._apply_preset.enabled)

    def install_scene_fixture(self, load_scene=True):
        origin = (-4, -25, 18)
        part = self.remote.snapshot["part_definitions"][str(PART_TYPE)]
        part.update(cell_origin=origin, preview_model={"graphic_id": PART_TYPE, "mesh_sha256": "a" * 64})
        self.namespace["evetypes"].GetGraphicID = lambda _id: PART_TYPE
        calls = []
        class Scene:
            is_placing = False

            def __init__(self, parent, model, select_item, stage_placement, cancel):
                calls.append(("scene", model.assembly_id, model.preview_geometry[1]))
                if not load_scene:
                    raise ValueError("Could not load model")
                self.view = Widget(parent=parent)
                self.select_item = select_item
                self.stage_placement = stage_placement
                self.cancel = cancel

            def update(self, *_args):
                pass

            def close(self):
                self.view.Close()

        def start_tasklet(target, *args):
            target(*args)
            return SimpleNamespace(is_alive=lambda: False)

        self.enterContext(patch.dict(sys.modules, {
            "uthread2": SimpleNamespace(start_tasklet=start_tasklet),
        }))
        self.enterContext(patch("smart_assembly_fitting_3712181_adapter._SmartAssemblyCreationScene3712181",
                                Scene, create=True))
        return origin, calls

    def test_creation_scene_opens_first_and_stages_against_the_selected_assembly(self):
        self.remote.snapshot = snapshot(fitted=True)
        origin, calls = self.install_scene_fixture()
        panel = self.open()
        active = panel._creation_scene
        self.assertEqual(calls, [("scene", ASSEMBLY_ID, origin)])
        self.assertEqual(self.session.shipid, SHIP_ID)
        self.assertTrue(panel._scene_host.display)
        self.assertFalse(panel._grid_host.display)
        active.select_item(FITTED_ID)
        active.stage_placement(FITTED_ID, (0, 0, 0), (0, 0, 0))
        staged = deepcopy(panel._model.draft)
        self.assertEqual(staged[FITTED_ID]["op"], "move")
        panel._grid_button.func()
        self.assertTrue(panel._grid_host.display)
        active.stage_placement(FITTED_ID, (1, 0, 0), (0, 0, 0))
        self.assertEqual(panel._model.draft, staged)
        panel._grid_button.func()
        self.assertTrue(panel._scene_host.display)
        self.assertIs(panel._creation_scene, active)
        self.window.Close()
        self.assertTrue(active.view.destroyed)
        active.stage_placement(FITTED_ID, (1, 0, 0), (0, 0, 0))
        self.assertEqual(panel._model.draft, staged)

    def test_scene_failure_leaves_grid_presets_and_recipe_page_usable(self):
        self.install_scene_fixture(load_scene=False)
        panel = self.open()
        self.assertEqual(panel._scene_status.text, "3D fitting unavailable. Use the fitting grid.")
        self.assertTrue(panel._grid_host.display)
        panel._toggle_presets()
        self.assertTrue(panel._presets_panel.display)
        self.assertFalse(panel._modules_panel.display)
        self.assertEqual(len(panel._model.cells), 54)
        self.assertEqual(panel._model.presets, self.remote.presets)
        panel._toggle_presets()
        panel._choose_item(FITTED_ID)
        self.assertTrue(panel._recipe_button.enabled)
        panel._recipe_button.func()
        self.assertEqual(self.recipes[0][0]["creation_id"], ASSEMBLY_ID)
        panel._close_recipes()
        self.window.Close()
        self.assertFalse(self.registrations)

    def test_refresh_during_scene_load_retires_the_scene_and_keeps_the_draft(self):
        self.remote.snapshot = snapshot(fitted=True)
        _, calls = self.install_scene_fixture()
        pending = []
        cancelled = []

        def queue_tasklet(target, *args):
            pending.append((target, args))
            return SimpleNamespace(is_alive=lambda: True, kill=lambda: cancelled.append(True))

        with patch.object(sys.modules["uthread2"], "start_tasklet", queue_tasklet):
            panel = self.open()
            panel._choose_item(FITTED_ID)
            panel._model.stage(FITTED_ID, (0, 0, 0), (0, 0, 0))
            before = deepcopy(panel._model.draft)
            self.remote.snapshot["part_definitions"][str(PART_TYPE)]["cell_origin"] = (0, 0, 0)
            panel._run(panel._refresh)
            target, args = pending[0]
            target(*args)

        self.assertEqual(cancelled, [True])
        self.assertEqual(calls, [])
        self.assertIsNone(panel._creation_scene)
        self.assertEqual(panel._model.draft, before)
        self.assertTrue(panel._apply.enabled)


if __name__ == "__main__":
    unittest.main()
