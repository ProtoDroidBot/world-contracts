"""Exercise owner menu, relocation RPCs, and the stock hologram lifecycle."""

from copy import deepcopy
import math
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from test_3712181_creation_presets import SingleLineEditText, Widget

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import smart_assembly_relocation_3712181_adapter as adapter  # noqa: E402


ASSEMBLY_ID = 9001
OWNER_ID = 9002
REFUGE = 87160
FIELD_STORAGE = 87566
STORAGE_UNIT = 77917
FUEL_STACK = 78001
FUEL_TYPE = 83518


class Remote:
    def __init__(self):
        self.calls = []
        self.relocation_reads = []
        self.relocation_read_error = None
        self.capability_reads = []
        self.capability_error = None
        self.can_relocate = True
        self.can_fit = True
        self.failure = None
        self.power_candidate = {"success": False}
        self.link_candidate = {"success": False}
        self.preview_revision_delta = 0
        self.read_hook = None
        self.state = {
            "itemID": ASSEMBLY_ID, "phase": "anchored", "revision": 0,
            "position": {"x": 1_000_000, "y": 3_000_000, "z": 8_000_000},
            "rotation": [90, -20, 10],
        }

    def get_assembly_relocation_protocol(self):
        return {"version": 1, "position_frame": "world"}

    def get_assembly_action_capabilities(self, item_id):
        self.capability_reads.append(item_id)
        if self.capability_error is not None:
            raise self.capability_error
        return {"itemID": item_id, "canRelocate": self.can_relocate, "canFit": self.can_fit,
                "relocationPhase": self.state["phase"], "relocationRevision": self.state["revision"]}

    def GetAssemblyPowerDelinkCandidate(self, item_id):
        self.calls.append(("read_power_candidate", item_id))
        if isinstance(self.power_candidate, Exception):
            raise self.power_candidate
        return self.power_candidate

    def GetAssemblyPowerLinkCandidate(self, item_id):
        self.calls.append(("read_link_candidate", item_id))
        if isinstance(self.link_candidate, Exception):
            raise self.link_candidate
        return self.link_candidate

    def get_assembly_relocation(self, item_id):
        self.relocation_reads.append(item_id)
        if self.relocation_read_error is not None:
            raise self.relocation_read_error
        result = deepcopy(self.state)
        if self.read_hook is not None:
            self.read_hook()
        return result

    def unanchor_assembly(self, item_id, revision):
        self.calls.append(("unanchor", item_id, revision))
        self.state.update(phase="unanchored", revision=revision + 1)
        return deepcopy(self.state)

    def preview_assembly_move(self, item_id, position):
        self.calls.append(("preview", item_id, position))
        state = deepcopy(self.state)
        state["position"] = {axis: round(value) for axis, value in zip("xyz", position)}
        state["revision"] += self.preview_revision_delta
        return state

    def move_assembly(self, item_id, revision, position):
        self.calls.append(("move", item_id, revision, position))
        if self.failure:
            raise RuntimeError(self.failure)
        self.state.update(position=dict(zip("xyz", position)), revision=revision + 1)
        return deepcopy(self.state)

    def anchor_assembly(self, item_id, revision):
        self.calls.append(("anchor", item_id, revision))
        self.state.update(phase="anchored", revision=revision + 1)
        return deepcopy(self.state)

    def drive_assembly(self, item_id, revision, direction, throttle):
        self.calls.append(("drive", item_id, revision, direction, throttle))
        if self.failure:
            raise self.failure
        self.state["revision"] += 1
        self.state["mobility"].update(throttle=throttle, speed=6.5)
        return deepcopy(self.state)

    def stop_assembly(self, item_id, revision):
        self.calls.append(("stop", item_id, revision))
        self.state["revision"] += 1
        self.state["mobility"]["throttle"] = 0
        return deepcopy(self.state)

    def load_assembly_fuel(self, item_id, revision, stack_id, quantity):
        self.calls.append(("fuel", item_id, revision, stack_id, quantity))
        self.state["revision"] += 1
        self.state["mobility"]["fuelQuantity"] += quantity
        self.state["mobility"]["fuelSources"][0]["quantity"] -= quantity
        return deepcopy(self.state)


class Edit(SingleLineEditText):
    def SetValue(self, value):
        super().SetValue(value)
        if hasattr(self, "OnChange"):
            self.OnChange(value)


class Combo(Widget):
    def GetValue(self):
        return self.select


class SceneObjects(list):
    def fremove(self, value):
        self.remove(value)


class RelocationTests(unittest.TestCase):
    def setUp(self):
        self.session = SimpleNamespace(charid=OWNER_ID, solarsystemid=30000001, shipid=8500)
        self.remote = Remote()
        self.data = SimpleNamespace(typeID=REFUGE, ownerID=OWNER_ID, assembly_status=2, component_activate=(True, None))
        self.scene = SimpleNamespace(objects=SceneObjects())
        self.ballpark = SimpleNamespace(GetBallPosition=lambda _item_id: (20, -10, 100))
        self.manager = SimpleNamespace(
            RemoteSvc=lambda _name: self.remote,
            GetService=lambda name: self.services[name],
            RegisterNotify=lambda window: self.notifications.add(window),
            UnregisterNotify=lambda window: self.notifications.remove(window),
        )
        self.services = {
            "michelle": SimpleNamespace(GetCrData=lambda _item_id: self.data, GetBallpark=lambda: self.ballpark),
            "sceneManager": SimpleNamespace(GetRegisteredScene=lambda _name: self.scene),
        }
        self.notifications = set()
        self.messages = []
        self.browsers = []
        self.wallet_queue = object()
        self.wallet_extension = object()
        self.wallet = SimpleNamespace(create_wallet_provider_extension=lambda queue: self.review_wallet_queue(queue))
        self.services["smartAssemblySvc"] = SimpleNamespace(
            get_network_node_monitor_url=lambda item_id: f"https://localhost:443/client/networknode/monitor/?tenant=dev&itemId={item_id}",
            sui_wallet=self.wallet,
        )

        fixture = self
        self.stock_interact = False

        class CelestialChecker:
            def __init__(self, item):
                self.item = item

            def OfferOpenSmartAssembly(self):
                return fixture.stock_interact

        class MenuSvc:
            def CelestialMenu(self, item_id, _map_item, cr_data, *_args):
                entries = [["Dismantle", item_id]]
                if type(item_id) is int:
                    if cr_data is None:
                        cr_data = SimpleNamespace(**vars(fixture.data), itemID=item_id)
                    if CelestialChecker(cr_data).OfferOpenSmartAssembly():
                        entries.append(["UI/SmartDeployable/Interact", item_id])
                return entries

        manager = self.manager

        class Window(Widget):
            _instance = None

            @classmethod
            def GetIfOpen(cls):
                if cls._instance is not None and not cls._instance.destroyed:
                    return cls._instance
                return None

            @classmethod
            def Open(cls, **attributes):
                if cls.GetIfOpen() is None:
                    cls._instance = cls()
                    cls._instance.ApplyAttributes(attributes)
                    manager.RegisterNotify(cls._instance)
                return cls._instance

            def ApplyAttributes(self, _attributes):
                return None

            def GetMainArea(self):
                return self

            def Close(self):
                manager.UnregisterNotify(self)
                return super().Close()

        self.namespace = {"MenuSvc": MenuSvc, "CelestialChecker": CelestialChecker,
                          "sm": self.manager, "session": self.session,
                          "eve": SimpleNamespace(Message=lambda _, data: self.messages.append(data["notify"]))}
        self.enterContext(patch.dict(sys.modules, {
            "carbonui": SimpleNamespace(Align=SimpleNamespace(TOALL=1)),
            "carbonui.control.window": SimpleNamespace(Window=Window),
            "carbonui.control.singlelineedits.singleLineEditText": SimpleNamespace(SingleLineEditText=Edit),
            "carbonui.primitives.browser": SimpleNamespace(Browser=lambda **settings: self.browsers.append(settings)),
            "frontier.web3.client.approval.context": SimpleNamespace(
                ApprovalPromptContext=lambda **settings: SimpleNamespace(content=settings["parent"], queue=self.wallet_queue)
            ),
            "eveui": SimpleNamespace(Container=Widget, Button=Widget, EveLabelMedium=Widget, Combo=Combo,
                                     Align=SimpleNamespace(to_all=1, to_top=2, to_left=3)),
            "geo2": SimpleNamespace(Vector=lambda *args: args),
            "mathext": SimpleNamespace(quat_from_yaw_pitch_roll=lambda *args: args),
            "trinity": SimpleNamespace(Tr2TranslationAdapter=SimpleNamespace, Tr2RotationAdapter=SimpleNamespace),
            "frontier.smart_assemblies.client.bases.ghost": SimpleNamespace(
                build_ghost_model=lambda type_id: SimpleNamespace(type_id=type_id),
            ),
        }))
        adapter._evejs_install_3712181_smart_assembly_relocation(self.namespace)
        self.menu = MenuSvc()

    def interactive_menu(self):
        self.stock_interact = True
        self.data.assembly_status = 1
        self.enterContext(patch.dict(sys.modules, {
            "frontier.smart_assemblies.client.window.window": SimpleNamespace(
                _evejs_assembly_fitting_context_entry=lambda item_id, _, **_kwargs: ["Fit Modules", item_id],
            ),
        }))
        return self.namespace["_evejs_assembly_relocation_menu_state"]

    def review_wallet_queue(self, queue):
        self.assertIs(queue, self.wallet_queue)
        return self.wallet_extension

    def power_entry(self, action="delink"):
        self.data.typeID = STORAGE_UNIT
        self.data.assembly_status = 1
        self.remote.can_relocate = False
        self.remote.can_fit = False
        self.namespace["_evejs_assembly_relocation_menu_state"].DoBallsRemove([], True)
        approved = {"success": True, "data": {"assemblyID": ASSEMBLY_ID}}
        self.remote.power_candidate = approved if action == "delink" else {"success": False}
        self.remote.link_candidate = approved if action == "link" else {"success": False}
        entries = self.menu.CelestialMenu(ASSEMBLY_ID)
        label = "Delink from Network" if action == "delink" else "Link to Network"
        self.assertEqual([entry[0] for entry in entries], ["Dismantle", label])
        return entries[-1]

    def test_power_delink_opens_stock_wallet_browser_with_exact_read_only_rechecks(self):
        entry = self.power_entry()
        entry[1](*entry[2])
        self.assertEqual(self.remote.calls, [("read_power_candidate", ASSEMBLY_ID),
                                             ("read_link_candidate", ASSEMBLY_ID),
                                             ("read_power_candidate", ASSEMBLY_ID)])
        self.assertEqual(len(self.browsers), 1)
        browser = self.browsers[0]
        url = urlsplit(browser["url"])
        self.assertEqual(url.path, "/client/networknode/monitor/")
        self.assertEqual(parse_qs(url.query), {"tenant": ["dev"], "itemId": [str(ASSEMBLY_ID)], "bindingAction": ["delink"]})
        self.assertEqual(browser["extensions"], [self.wallet_extension])
        window = self.namespace["_evejs_power_binding_window"].GetIfOpen()
        self.assertEqual(window.caption, "Delink from Network")
        window.OnSessionChanged(False, self.session, {"charid": (OWNER_ID, 43)})
        self.assertTrue(window.destroyed)

    def test_power_delink_hides_when_the_session_row_or_authoritative_scope_is_invalid(self):
        self.power_entry()
        self.remote.calls.clear()
        self.data.assembly_status = 2
        self.assertEqual(self.menu.CelestialMenu(ASSEMBLY_ID), [["Dismantle", ASSEMBLY_ID]])
        self.data.assembly_status = 1
        self.data.ownerID = 1
        self.assertEqual(self.menu.CelestialMenu(ASSEMBLY_ID), [["Dismantle", ASSEMBLY_ID]])
        self.assertEqual(self.remote.calls, [])
        self.data.ownerID = OWNER_ID
        for response in ({"success": False}, {"success": True, "data": {"assemblyID": 34}},
                         {"success": True, "data": {"assemblyID": str(ASSEMBLY_ID)}}):
            self.remote.power_candidate = response
            self.assertEqual(self.menu.CelestialMenu(ASSEMBLY_ID), [["Dismantle", ASSEMBLY_ID]])

    def test_changed_power_eligibility_before_click_prevents_opening_any_browser(self):
        entry = self.power_entry()
        self.remote.power_candidate = {"success": False}
        entry[1](*entry[2])
        self.assertEqual(self.browsers, [])
        self.assertIn("no longer available", self.messages[-1])

    def test_power_link_only_opens_after_its_own_eligibility_recheck(self):
        entry = self.power_entry("link")
        self.remote.calls.clear()
        entry[1](*entry[2])
        self.assertEqual(self.remote.calls, [("read_link_candidate", ASSEMBLY_ID)])
        self.assertEqual(len(self.browsers), 1)
        browser = self.browsers[0]
        self.assertEqual(browser["url"], f"https://localhost:443/client/networknode/monitor/?itemId={ASSEMBLY_ID}&bindingAction=link&tenant=dev")
        self.assertEqual(browser["extensions"], [self.wallet_extension])
        self.assertEqual(self.namespace["_evejs_power_binding_window"].GetIfOpen().caption, "Link to Network")

    def test_stale_link_candidate_does_not_open_the_wallet_browser(self):
        entry = self.power_entry("link")
        self.remote.link_candidate = {"success": True, "data": {"assemblyID": ASSEMBLY_ID + 1}}
        entry[1](*entry[2])
        self.assertEqual(self.browsers, [])
        self.assertIn("Link to Network is no longer available", self.messages[-1])

    def test_power_binding_window_reuses_the_same_assembly_and_action(self):
        delink = self.power_entry()
        delink[1](*delink[2])
        window_type = self.namespace["_evejs_power_binding_window"]
        old = window_type.GetIfOpen()
        delink[1](*delink[2])
        self.assertEqual(len(self.browsers), 1)
        self.assertIs(window_type.GetIfOpen(), old)
        link = self.power_entry("link")
        link[1](*link[2])
        self.assertTrue(old.destroyed)
        self.assertEqual(len(self.browsers), 2)
        self.assertEqual(window_type.GetIfOpen().caption, "Link to Network")

    def test_failed_optional_power_probe_preserves_other_context_actions(self):
        self.data.assembly_status = 1
        self.remote.power_candidate = RuntimeError("Power RPC unavailable")
        with self.assertLogs(adapter._relocation_log, "DEBUG"):
            entries = self.menu.CelestialMenu(ASSEMBLY_ID)
        self.assertEqual([entry[0] for entry in entries], ["Dismantle", "Relocate Assembly"])
        self.remote.link_candidate = {"success": True, "data": {"assemblyID": ASSEMBLY_ID}}
        with self.assertLogs(adapter._relocation_log, "DEBUG"):
            entries = self.menu.CelestialMenu(ASSEMBLY_ID)
        self.assertEqual([entry[0] for entry in entries], ["Dismantle", "Relocate Assembly", "Link to Network"])

    def test_power_delink_rejects_an_unreviewed_browser_target_and_reports_the_error(self):
        entry = self.power_entry()
        self.services["smartAssemblySvc"].get_network_node_monitor_url = lambda _: "https://localhost/other/?tenant=dev&itemId=9001"
        with self.assertLogs(adapter._relocation_log, "ERROR"):
            entry[1](*entry[2])
        self.assertEqual(self.browsers, [])
        self.assertEqual(self.messages[-1], "Could not open Delink from Network.")

    def open(self):
        entry = self.menu.CelestialMenu(ASSEMBLY_ID)[-1]
        self.assertEqual(entry[0], "Relocate Assembly")
        entry[1](*entry[2])
        return self.namespace["_evejs_assembly_relocation_window"].GetIfOpen()

    def test_fuel_and_propulsion_controls_follow_authoritative_phase_and_revision(self):
        self.data.typeID = FIELD_STORAGE
        self.remote.state["mobility"] = {"ready": False, "fuelQuantity": 2, "fuelCapacity": 10,
                                         "throttle": 0, "speed": 0,
                                         "fuelSources": [{"itemID": FUEL_STACK, "typeID": FUEL_TYPE, "quantity": 11}]}
        window = self.open()
        self.assertTrue(window._fuel_controls.display)
        self.assertFalse(window._heading_controls.display)
        self.assertEqual(window._fuel_selection.GetValue(), FUEL_STACK)
        for invalid in ("2.5", "9", "0"):
            window._fuel_quantity.SetValue(invalid)
            window._load_fuel.func()
        self.assertFalse(self.remote.calls)
        window._fuel_quantity.SetValue("3")
        window._load_fuel.func()
        self.assertEqual(self.remote.calls[-1], ("fuel", ASSEMBLY_ID, 0, FUEL_STACK, 3))
        self.assertIn("5 / 10", window._mobility.text)
        self.remote.state["mobility"].update(ready=True, fuelSources=[])
        window._unanchor.func()
        self.assertFalse(window._fuel_controls.display)
        self.assertTrue(window._heading_controls.display)
        self.assertTrue(window._drive.enabled)
        window._drive.func()
        self.assertEqual(self.remote.calls[-1], ("unanchor", ASSEMBLY_ID, 1))
        window._heading[0].SetValue("3.0")
        window._heading[1].SetValue("-4")
        window._throttle.SetValue("101")
        window._drive.func()
        self.assertIn("100%", window._status.text)
        window._throttle.SetValue("50")
        denied = RuntimeError("CustomNotify")
        denied.dict = {"notify": "Propulsion is temporarily unavailable."}
        self.remote.failure = denied
        window._drive.func()
        self.assertEqual(window._status.text, "Propulsion is temporarily unavailable.")
        self.assertTrue(window._stop.enabled)
        self.remote.failure = None
        window._drive.func()
        self.assertEqual(self.remote.calls[-1], ("drive", ASSEMBLY_ID, 2, [3.0, -4.0, 0.0], 0.5))
        self.assertIn("Speed 6.5 m/s", window._mobility.text)
        self.remote.state["mobility"].update(ready=False, fuelQuantity=0)
        window._refresh.func()
        self.assertFalse(window._drive.enabled)
        self.assertTrue(window._stop.enabled)
        window._stop.func()
        self.assertEqual(self.remote.calls[-1], ("stop", ASSEMBLY_ID, 3))
        self.assertIn("settle", window._status.text)

    def test_released_preview_offsets_use_current_drifted_position_and_keep_absolute_destination(self):
        self.remote.state.update(phase="unanchored", revision=4, speed=0)
        window = self.open()
        self.remote.state["position"]["x"] += 42
        window._offsets[0].SetValue("8")
        window._preview.func()
        self.assertEqual(self.remote.calls[-1], ("preview", ASSEMBLY_ID, (1_000_050, 3_000_000, 8_000_000)))
        self.remote.state["position"]["x"] += 1
        window._move.func()
        self.assertEqual(self.remote.calls[-1], ("move", ASSEMBLY_ID, 4, (1_000_050, 3_000_000, 8_000_000)))

    def test_newer_owner_notice_discards_delayed_preview_origin_and_reloads_current_pose(self):
        self.remote.state.update(phase="unanchored", revision=4)
        window = self.open()
        window._offsets[0].SetValue("8")

        def anchor_during_read():
            self.remote.read_hook = None
            self.remote.state.update(phase="anchored", revision=5)
            window.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "anchored", 5)

        self.remote.read_hook = anchor_during_read
        window._preview.func()
        self.assertFalse(self.remote.calls)
        self.assertEqual(window._model.state["revision"], 5)
        self.assertFalse(window._move.enabled)
        window.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "unanchored", 4)
        self.assertEqual(window._model.state["phase"], "anchored")

    def test_optional_propulsion_snapshot_failure_keeps_manual_relocation_available(self):
        self.remote.state["mobility"] = {"ready": "invalid", "fuelSources": None}
        window = self.open()
        self.assertFalse(window._heading_controls.display)
        self.assertFalse(window._fuel_controls.display)
        window._unanchor.func()
        self.assertTrue(window._preview.enabled)
        self.assertFalse(window._heading_controls.display)

    def test_menu_only_offers_to_owner_of_one_supported_structure_in_space(self):
        for type_id in (REFUGE, FIELD_STORAGE):
            self.data.typeID = type_id
            self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)],
                             ["Dismantle", "Relocate Assembly"])
        adapter._evejs_install_3712181_smart_assembly_relocation(self.namespace)
        self.assertEqual(len(self.menu.CelestialMenu(ASSEMBLY_ID)), 2)
        self.assertEqual(len(self.menu.CelestialMenu([ASSEMBLY_ID])), 1)
        self.data.ownerID = 1
        self.assertEqual(self.menu.CelestialMenu(ASSEMBLY_ID), [["Dismantle", ASSEMBLY_ID]])
        self.data.ownerID = OWNER_ID
        self.data.typeID = 88092
        self.remote.can_relocate = False
        self.remote.can_fit = False
        self.namespace["_evejs_assembly_relocation_menu_state"].DoBallsRemove([], True)
        self.assertEqual(len(self.menu.CelestialMenu(ASSEMBLY_ID)), 1)
        self.data.typeID = REFUGE
        self.session.solarsystemid = None
        self.assertEqual(len(self.menu.CelestialMenu(ASSEMBLY_ID)), 1)
        self.assertEqual(self.remote.calls, [])

    def test_stock_menu_remains_available_after_an_optional_target_lookup_fails(self):
        self.services["michelle"].GetCrData = lambda _item_id: 1 / 0
        with self.assertLogs(adapter._relocation_log, "ERROR"):
            self.assertEqual(self.menu.CelestialMenu(ASSEMBLY_ID), [["Dismantle", ASSEMBLY_ID]])

    def test_construction_and_activation_hide_both_actions_until_the_next_authorized_menu(self):
        self.interactive_menu()
        self.data.typeID = FIELD_STORAGE
        for status, activation in ((5, None), (0, None), (1, (False, 100)), (2, False)):
            with self.subTest(status=status, activation=activation):
                self.data.assembly_status, self.data.component_activate = status, activation
                labels = [row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)]
                self.assertEqual(labels, ["Dismantle", "UI/SmartDeployable/Interact"])
        self.assertEqual(self.remote.capability_reads, [])

        del self.data.ownerID
        self.data.assembly_status, self.data.component_activate = 1, (1, None)
        self.remote.can_relocate = self.remote.can_fit = False
        self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)],
                         ["Dismantle", "UI/SmartDeployable/Interact"])
        self.remote.can_relocate = self.remote.can_fit = True
        self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)],
                         ["Dismantle", "UI/SmartDeployable/Interact", "Relocate Assembly", "Fit Modules"])

    def test_fitting_capability_remains_available_without_relocation_state(self):
        state = self.interactive_menu()
        result = {"itemID": ASSEMBLY_ID, "canFit": True, "canRelocate": False,
                  "relocationPhase": None, "relocationRevision": None}
        with patch.object(self.remote, "get_assembly_action_capabilities", return_value=result):
            self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)],
                             ["Dismantle", "UI/SmartDeployable/Interact", "Fit Modules"])
            state.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "unanchoring", 1)
            self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)], ["Dismantle"])

    def test_relocation_open_rechecks_the_selected_assembly_after_menu_offer(self):
        entry = self.menu.CelestialMenu(ASSEMBLY_ID)[-1]
        self.assertEqual(entry[0], "Relocate Assembly")
        self.remote.can_relocate = False
        entry[1](*entry[2])
        self.assertNotIn("_evejs_assembly_relocation_window", self.namespace)
        self.assertEqual(self.remote.capability_reads, [ASSEMBLY_ID, ASSEMBLY_ID])

    def test_owner_notification_gates_interact_and_fitting_until_current_anchor(self):
        state = self.interactive_menu()
        anchored = ["Dismantle", "UI/SmartDeployable/Interact", "Relocate Assembly", "Fit Modules"]
        recovering = ["Dismantle", "Relocate Assembly"]
        self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)], anchored)
        self.assertIn(state, self.notifications)
        state.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID + 1, "unanchored", 1)
        self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)], anchored)
        for revision, phase in enumerate(("unanchoring", "unanchored", "anchoring"), 1):
            self.remote.state.update(phase=phase, revision=revision)
            state.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, phase, revision)
            self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)], recovering)
        state.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "anchored", 2)
        state.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "anchored", 3)
        self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)], recovering)
        self.remote.state.update(phase="anchored", revision=4)
        state.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "anchored", 4)
        self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)], anchored)
        self.assertEqual(self.remote.capability_reads, [ASSEMBLY_ID] * 5)

    def test_reconnect_recovers_a_released_assembly_from_the_saved_snapshot(self):
        state = self.interactive_menu()
        self.remote.state.update(phase="unanchored", revision=3)
        self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)], ["Dismantle", "Relocate Assembly"])
        self.remote.state.update(phase="anchored", revision=4)
        state.DoBallsRemove([], True)
        self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)],
                         ["Dismantle", "UI/SmartDeployable/Interact", "Relocate Assembly", "Fit Modules"])
        self.assertEqual(self.remote.capability_reads, [ASSEMBLY_ID, ASSEMBLY_ID])

    def test_notification_before_a_late_snapshot_takes_precedence(self):
        state = self.interactive_menu()
        read = self.remote.get_assembly_action_capabilities

        def late_snapshot(item_id):
            state.OnSmartAssemblyRelocationChanged(item_id, "unanchoring", 1)
            return read(item_id)

        with patch.object(self.remote, "get_assembly_action_capabilities", side_effect=late_snapshot):
            self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)], ["Dismantle"])
        self.remote.state.update(phase="unanchoring", revision=1)
        self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)], ["Dismantle", "Relocate Assembly"])

    def test_missing_notifications_recover_through_bounded_authoritative_refresh(self):
        state = self.interactive_menu()
        anchored = ["Dismantle", "UI/SmartDeployable/Interact", "Relocate Assembly", "Fit Modules"]
        recovering = ["Dismantle", "Relocate Assembly"]
        with patch.object(adapter.time, "monotonic", return_value=100) as clock:
            self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)], anchored)
            self.remote.state.update(phase="unanchored", revision=1)
            clock.return_value = 104
            self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)], anchored)
            clock.return_value = 106
            self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)], recovering)
            state.OnSmartAssemblyRelocationChanged(ASSEMBLY_ID, "anchoring", 2)
            self.remote.state.update(phase="anchored", revision=3)
            clock.return_value = 112
            self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)], anchored)
        self.assertEqual(self.remote.capability_reads, [ASSEMBLY_ID] * 3)

    def test_missing_owner_state_preserves_stock_interact_when_relocation_is_unavailable(self):
        self.interactive_menu()
        self.data.typeID = 88098
        self.remote.can_relocate = False
        self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)],
                         ["Dismantle", "UI/SmartDeployable/Interact", "Fit Modules"])
        self.namespace["_evejs_assembly_relocation_menu_state"].DoBallsRemove([], True)
        self.remote.capability_error = RuntimeError("Assembly action capability is unavailable")
        with self.assertLogs(adapter._relocation_log, "DEBUG"):
            self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)],
                             ["Dismantle", "UI/SmartDeployable/Interact"])
        self.data.ownerID = 1
        self.remote.capability_reads.clear()
        self.assertIn("UI/SmartDeployable/Interact", [row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)])
        self.assertEqual(self.remote.capability_reads, [])

    def test_unanchor_render_move_and_anchor_through_the_menu_window(self):
        window = self.open()
        self.assertTrue(window._unanchor.enabled)
        self.assertFalse(window._move.enabled)
        window._unanchor.func()
        self.assertEqual(self.remote.calls[-1], ("unanchor", ASSEMBLY_ID, 0))
        window._offsets[0].SetValue("100.2")
        window._offsets[1].SetValue("-50")
        window._preview.func()
        self.assertTrue(window._move.enabled)
        self.assertEqual(self.remote.calls[-1], ("preview", ASSEMBLY_ID, (1_000_100.2, 2_999_950, 8_000_000)))
        self.assertEqual(len(self.scene.objects), 1)
        ghost = self.scene.objects[0]
        self.assertFalse(ghost.isPickable)
        self.assertEqual(ghost.translationCurve.value, (120, -60, 100))
        self.assertEqual(ghost.modelRotationCurve.value, tuple(map(math.radians, [90, -20, 10])))
        window._offsets[1].SetValue("-60")
        self.assertEqual(self.scene.objects, [])
        self.assertFalse(window._move.enabled)
        window._preview.func()
        window._move.func()
        self.assertEqual(self.remote.calls[-1], ("move", ASSEMBLY_ID, 1, (1_000_100, 2_999_940, 8_000_000)))
        self.assertEqual(self.scene.objects, [])
        window._anchor.func()
        self.assertEqual(self.remote.calls[-1], ("anchor", ASSEMBLY_ID, 2))
        self.assertEqual(window._phase.text, "Anchored")

    def test_invalid_preview_and_stale_revision_never_send_a_move(self):
        window = self.open()
        window._unanchor.func()
        window._offsets[0].SetValue("nan")
        window._preview.func()
        self.assertIn("finite", window._status.text)
        self.assertEqual(self.remote.calls[-1][0], "unanchor")
        window._offsets[0].SetValue("80")
        self.remote.preview_revision_delta = 1
        window._preview.func()
        self.assertIn("Refresh", window._status.text)
        self.assertFalse(window._move.enabled)
        self.assertEqual(self.scene.objects, [])

    def test_rpc_denial_is_visible_and_scene_change_cleans_up_preview(self):
        window = self.open()
        window._unanchor.func()
        window._offsets[0].SetValue("100")
        window._preview.func()
        self.remote.failure = "The destination is occupied."
        window._move.func()
        self.assertEqual(window._status.text, self.remote.failure)
        self.assertEqual(window._phase.text, "Unanchored")
        self.assertFalse(window._move.enabled)
        self.assertEqual(self.scene.objects, [])
        window._preview.func()
        self.assertEqual(len(self.scene.objects), 1)
        window.OnSessionChanged(False, None, {"solarsystemid": (1, 2)})
        self.assertTrue(window.destroyed)
        self.assertEqual(self.scene.objects, [])
        self.assertEqual(self.notifications, {self.namespace["_evejs_assembly_relocation_menu_state"]})

    def test_validation_is_usable_when_rendering_fails(self):
        window = self.open()
        window._unanchor.func()
        window._offsets[0].SetValue("100")
        with patch.object(adapter, "_prepare_relocation_ghost", side_effect=RuntimeError("no model")):
            with self.assertLogs(adapter._relocation_log, "ERROR"):
                window._preview.func()
        self.assertTrue(window._move.enabled)
        self.assertIn("visual preview is unavailable", window._status.text)
        window._move.func()
        self.assertEqual(self.remote.calls[-1][0], "move")


if __name__ == "__main__":
    unittest.main()
