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


ASSEMBLY_ID = 8001
ASSEMBLY_TYPE = 87119
PRINTER_TYPE = 95302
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


class Remote:
    def __init__(self, fitting):
        self.snapshot = fitting
        self.calls = []
        self.diagnostics = []
        self.preview_hook = None
        self.preview_result = {"success": True, "data": {"previewToken": "bound-token"}}
        self.presets_hook = None
        self.presets = [{"presetID": "saved", "name": "Emergency fitting"}]

    def get_creation(self, assembly_id):
        self.calls.append(("get", assembly_id))
        return deepcopy(self.snapshot)

    def commit_management_draft(self, assembly_id, changes, revision):
        self.calls.append(("commit", assembly_id, deepcopy(changes), revision))
        if not self.diagnostics:
            self.snapshot["revision"] += 1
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

    def get_assembly_fitted_chemistry_storage_inventory(self, assembly_id, module_id, storage_id):
        self.calls.append(("storage", assembly_id, module_id, storage_id))
        return {"items": []}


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

    def test_negative_rotation_uses_same_footprint_and_normalizes_edit_controls(self):
        definition = self.model.definitions[str(PRINTER_TYPE)]
        self.assertEqual(_assembly_fitting_footprint(definition, (0, 0, 0), (0, -90, 0)),
                         _assembly_fitting_footprint(definition, (0, 0, 0), (0, 270, 0)))
        self.remote.snapshot = snapshot(fitted=True)
        self.remote.snapshot["interior_placements"][FITTED_ID]["rotation"]["y"] = -90
        self.model.refresh()
        self.assertEqual(self.model.edit_position(FITTED_ID)[1], (0, 270, 0))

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


class Button(Widget):
    def Enable(self):
        self.enabled = True

    def Disable(self):
        self.enabled = False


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
        self.recipe_service = SimpleNamespace(_facilities={FITTED_ID: "old ship facility"})
        self.cargo_requests = []
        self.recipes = []
        self.range_checks = []
        self.withdrawal_errors = []
        self.destinations = []
        self.positions = {ASSEMBLY_ID: 4900, SHIP_ID: 0, CARGO_ID: 7400, CARGO_ID + 1: 7401,
                          CARGO_ID + 2: 7300, CARGO_ID + 3: 7300, CARGO_ID + 4: 7300}
        self.session = SimpleNamespace(shipid=SHIP_ID, charid=OWNER_ID)

        def candidate(item_id, group_id, category_id, owner_id=OWNER_ID):
            return SimpleNamespace(itemID=item_id, ballID=item_id, groupID=group_id, categoryID=category_id,
                                   ownerID=owner_id, typeID=item_id, name="Cargo")

        self.cloud = [candidate(CARGO_ID, 12, 2), candidate(CARGO_ID + 1, 12, 2),
                      candidate(CARGO_ID + 2, 15, 22), candidate(CARGO_ID + 3, 13, 22),
                      candidate(CARGO_ID + 4, 15, 22, OWNER_ID + 1)]
        ballpark = SimpleNamespace(componentRegistry={}, GetCrDataByFilter=lambda: {c.itemID: c for c in self.cloud})

        def get_inventory(ship_id):
            self.cargo_requests.append(ship_id)
            return SimpleNamespace(List=lambda flag: [item(CARGO_ID), item(CARGO_ID + 1, owner_id=OWNER_ID + 1)])

        def recipe_controller(**kwargs):
            facility_id = kwargs["facility_id"]
            controller = SimpleNamespace(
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

        services = {"digitalChemistry": self.recipe_service, "michelle": SimpleNamespace(GetBallpark=lambda: ballpark),
                    "invCache": SimpleNamespace(GetInventoryFromId=get_inventory)}
        manager = SimpleNamespace(RemoteSvc=lambda name: self.remote, GetService=services.__getitem__,
            RegisterNotify=self.registrations.add, UnregisterNotify=self.registrations.remove)

        class ItemFloatingCargo:
            locationFlag = None

            def __init__(self, itemID):
                self.itemID = itemID

        self.page = type("NativePanel", (AssemblyWindow,), {})
        self.namespace = {
            "AssemblyDockablePanel": self.page, "Container": Widget, "EveLabelMediumBold": Widget,
            "Align": SimpleNamespace(**{key: key for key in "TOALL TOPRIGHT TOTOP TOLEFT TORIGHT CENTERLEFT".split()}),
            "evetypes": SimpleNamespace(GetName=lambda _id: "Emergency Printer"),
            "inv_const": SimpleNamespace(flagCargo=5, flagNone=0, categoryDeployable=22, playerDeployedContainers={12},
                                         groupAssemblyStorage=15), "session": self.session, "sm": manager,
            "RecipePageController": recipe_controller, "DigitalChemistryRecipePage": Widget,
        }
        self.enterContext(patch.dict(sys.modules, {
            "carbonui.control.button": SimpleNamespace(Button=Button),
            "carbonui.control.scrollContainer": SimpleNamespace(ScrollContainer=ScrollContainer),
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
                SpaceComponentInventory=lambda itemID: SimpleNamespace(itemID=itemID, locationFlag=5, GetItems=lambda: []),
                ItemFloatingCargo=ItemFloatingCargo,
            )),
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


if __name__ == "__main__":
    unittest.main()
