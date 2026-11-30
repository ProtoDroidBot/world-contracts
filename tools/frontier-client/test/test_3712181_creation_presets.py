#!/usr/bin/env python3
"""Exercise the target preset overlay against the native 3D view contract."""

import logging
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ADAPTER_ROOT = Path(__file__).resolve().parents[1]


class Widget:
    def __init__(self, parent=None, **kwargs):
        self.parent = parent
        self.children = []
        self.destroyed = False
        self.display = True
        self.enabled = True
        self._name = kwargs.pop("name", type(self).__name__)
        self.__dict__.update(kwargs)
        if parent is not None:
            parent.children.append(self)

    def Find(self, label):
        for child in self.children:
            if getattr(child, "label", None) == label:
                return child
            nested = child.Find(label)
            if nested is not None:
                return nested
        return None

    def Flush(self):
        self.children.clear()

    def Close(self):
        self.destroyed = True
        for child in self.children:
            child.Close()

    def IsUnder(self, ancestor):
        current = self.parent
        while current is not None:
            if current is ancestor:
                return True
            current = current.parent
        return False

    @property
    def name(self):
        return self._name

    def __repr__(self):
        return "{}({!r})".format(type(self).__name__, self.name.encode("utf8"))


class SingleLineEditText(Widget):
    def __init__(self, parent=None, **kwargs):
        super().__init__(parent, **kwargs)
        self.value = ""
        self.history_ids = []

    def GetValue(self, registerHistory=True):
        if registerHistory:
            history_id = ""
            widget = self
            while widget is not None:
                history_id = "/" + widget.name + history_id
                widget = widget.parent
            self.history_ids.append(history_id)
        return self.value

    def SetValue(self, value):
        self.value = value


class ScrollContainer(Widget):
    pass


class Signal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def disconnect(self, callback):
        self.callbacks.remove(callback)

    def emit(self, *args):
        for callback in tuple(self.callbacks):
            callback(*args)


class PreviewHighlights:
    def __init__(self, view, colors):
        self.view = view
        self.colors = colors
        self.changes = None
        self.fail_render = False

    def render(self, changes):
        self.changes = changes
        if self.fail_render:
            raise RuntimeError("scene unavailable")

    def clear(self):
        self.changes = None

    def close(self):
        self.clear()
        self.view = None


class Remote:
    def __init__(self):
        self.calls = []
        self.fail_list = False
        self.deny_apply = False
        self.block_preview = False
        self.module_changes = None
        self.rows = [{"presetID": "p1", "name": "Explorer", "creationTypeID": 701}]

    def list_presets(self):
        self.calls.append(("list",))
        if self.fail_list:
            raise RuntimeError("temporarily offline")
        return self.rows

    def preview_preset(self, ship_id, preset_id):
        self.calls.append(("preview", ship_id, preset_id))
        data = {} if self.block_preview else {"previewToken": "test-token"}
        if self.module_changes is not None:
            data["moduleChanges"] = self.module_changes
        return {"success": not self.block_preview, "data": data}

    def apply_preset(self, ship_id, preset_id, token):
        self.calls.append(("apply", ship_id, preset_id, token))
        if self.deny_apply:
            return {"success": False, "diagnostics": [{"params": {"reason": "stale_preview"}}]}
        return {"success": True}

    def save_preset(self, ship_id, name, description):
        self.calls.append(("save", ship_id, name, description))
        self.rows.append({"presetID": "p2", "name": name, "description": description})
        return {"success": True, "data": {"presetID": "p2"}}

    def rename_preset(self, preset_id, name, description):
        self.calls.append(("rename", preset_id, name, description))
        for preset in self.rows:
            if preset["presetID"] == preset_id:
                preset.update(name=name, description=description)
        return {"success": True}

    def delete_preset(self, preset_id):
        self.calls.append(("delete", preset_id))
        self.rows[:] = [preset for preset in self.rows if preset["presetID"] != preset_id]
        return {"success": True}


class CreationPresets3712181Tests(unittest.TestCase):
    def setUp(self):
        self.session = SimpleNamespace(shipid=50)
        self.remote = Remote()
        self.active_modules = {}
        self.modules = SimpleNamespace(
            has_pending_changes=False, committing=False, placing=False, on_changed=Signal(),
        )
        self.scene = SimpleNamespace(
            holds_module=False, on_armed_changed=Signal(), on_held_exterior_changed=Signal(),
        )
        self.session_notifiers = set()
        self.creation_changed = Signal()
        self.focus = None
        self.background_calls = []
        self.logger = logging.getLogger(__name__)
        self.log_exception = self.enterContext(patch.object(self.logger, "exception"))

        class ManagementView(Widget):
            def __init__(view):
                super().__init__()
                view._part_scene = Widget(parent=view)
                view._panel_layer = Widget(parent=view)
                view._panels_by_tab_id = {"install": Widget(parent=view._panel_layer)}
                view.controller = SimpleNamespace(
                    scene_controller=self.scene, modules_controller=self.modules,
                    selected_tab_id="install",
                )

            def _handle_global_key_events(view, target, event_id, args):
                self.background_calls.append((target, event_id, args))
                return True

        service = SimpleNamespace(
            _remote=self.remote,
            get_active_creation=lambda: SimpleNamespace(item_id=self.session.shipid, type_id=701,
                                                       modules=self.active_modules),
            on_active_creation_changed=self.creation_changed,
        )
        self.open_industry_view = Mock()
        manager = SimpleNamespace(
            GetService={"creation": service, "industry": SimpleNamespace(open_industry_view=self.open_industry_view)}.get,
            RegisterForNotifyEvent=lambda listener, event: self.session_notifiers.add((listener, event)),
            UnregisterForNotifyEvent=lambda listener, event: self.session_notifiers.remove((listener, event)),
        )
        alignments = "TOPRIGHT TOTOP CENTERLEFT TORIGHT TOLEFT TOALL".split()
        self.namespace = {
            "ManagementView": ManagementView,
            "Align": SimpleNamespace(**{key: key for key in alignments}),
            "Container": Widget,
            "ContainerAutoSize": Widget,
            "Fill": Widget,
            "graviton": SimpleNamespace(Text=Widget),
            "UI_NORMAL": 0,
            "_PANEL_CHROME": (),
            "logger": self.logger,
            "sm": manager,
            "session": self.session,
            "uicore": SimpleNamespace(registry=SimpleNamespace(
                GetFocus=lambda: self.focus,
                SetFocus=lambda value: setattr(self, "focus", value),
            )),
            "_evejs_make_3712181_creation_preset_highlights": PreviewHighlights,
        }
        carbon_controls = {
            "carbonui.control.button": SimpleNamespace(Button=Widget),
            "carbonui.control.scrollContainer": SimpleNamespace(ScrollContainer=ScrollContainer),
            "carbonui.control.singlelineedits.singleLineEditText": SimpleNamespace(SingleLineEditText=SingleLineEditText),
            "evetypes": SimpleNamespace(GetName={
                801: "Fuel Tank",
                802: "Railgun",
                803: "Armor Brick",
                804: "Weapon Receiver",
            }.__getitem__),
        }
        with patch.dict(sys.modules, carbon_controls):
            for source in ("creation_preset_view_adapter.py", "creation_preset_view_3712181_adapter.py"):
                path = ADAPTER_ROOT / source
                exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), self.namespace)
            install = self.namespace["_evejs_install_3712181_creation_preset_view"]
            install(self.namespace)
            install(self.namespace)
        self.view = ManagementView()

    def open_presets(self):
        self.view.Find("Presets").func()
        return self.view._evejs_3712181_preset_panel

    def test_industry_recovery_opens_only_for_a_fitted_emergency_module_on_active_ship(self):
        recovery = self.view.Find("Industry recovery")
        self.assertFalse(recovery.display)
        self.active_modules[201] = SimpleNamespace(type_id=97517, item_id=201)
        self.creation_changed.emit()
        self.assertFalse(recovery.display)
        for type_id in (95302, 95486):
            self.active_modules[202] = SimpleNamespace(type_id=type_id, item_id=202)
            self.creation_changed.emit()
            self.assertTrue(recovery.display)
            recovery.func()
            self.open_industry_view.assert_called_with(50, 202)
        self.assertEqual(self.open_industry_view.call_count, 2)
        del self.active_modules[202]
        recovery.func()
        self.assertFalse(recovery.display)
        self.assertEqual(self.open_industry_view.call_count, 2)

    def test_hardpoint_panel_binds_the_selected_printer_and_revision(self):
        first_module, second_module = 720, 721
        self.active_modules.update({
            item_id: SimpleNamespace(type_id=95302, item_id=item_id)
            for item_id in (first_module, second_module)
        })
        second = {"host_id": 50, "module_item_id": second_module, "slot_id": "controller",
                  "revision": 4, "can_edit": True, "can_install": True, "installed": None,
                  "eligible_items": [{"item_id": 900, "quantity": 2}]}

        def get_hardpoint(ship_id, module_id):
            # A failed optional row must leave the other printer and presets usable.
            if module_id == first_module:
                raise ValueError("missing hardpoint")
            return {"success": True, "data": second}

        def edit_hardpoint(*args):
            self.remote.calls.append(args)
            if args[3] == "install":
                second.update(revision=5, installed={"name": "Cycle Controller I", "active": True,
                                                    "duration_factor_bps": 9000})
                return {"success": True, "data": second}
            if args[3] == "replace":
                return {"success": False, "error": "CHEMISTRY_HARDPOINT_REVISION_CHANGED"}
            second.update(revision=6, installed=None)
            return {"success": True, "data": second}

        self.remote.get_chemistry_hardpoint = get_hardpoint
        self.remote.edit_chemistry_hardpoint = edit_hardpoint
        self.creation_changed.emit()
        button = self.view.Find("Hardpoints")
        self.assertTrue(button.display)
        button.func()
        panel = self.view._evejs_3712181_hardpoint_panel
        self.assertIsNone(panel.Find("Emergency Printer #720"))
        panel.Find("Install controller #900 (2 in cargo)").func()
        self.assertEqual(self.remote.calls[-1], (50, 721, "controller", "install", 4, 900))
        self.assertIn("90% run time", panel._details.text)
        panel.Find("Replace controller #900 (2 in cargo)").func()
        self.assertIn("Refresh and try again", panel._status.text)
        panel.Find("Remove controller").func()
        self.assertEqual(self.remote.calls[-1], (50, 721, "controller", "remove", 5, None))
        self.assertIn("empty", panel._details.text)
        self.open_presets()
        self.assertFalse(panel.display)

    def test_hardpoint_button_stays_hidden_with_flag_off(self):
        self.active_modules[720] = SimpleNamespace(type_id=95302, item_id=720)
        self.remote.get_chemistry_hardpoint = lambda *_: {"success": False, "error": "CHEMISTRY_HARDPOINT_DISABLED"}
        self.creation_changed.emit()
        self.assertFalse(self.view.Find("Hardpoints").display)
        self.assertTrue(self.open_presets().display)

    def test_overclocker_is_named_and_installs_on_a_compatible_refinery(self):
        module_id = 730
        self.active_modules[module_id] = SimpleNamespace(type_id=97518, item_id=module_id)
        snapshot = {"host_id": 50, "module_item_id": module_id, "slot_id": "controller",
                    "revision": 0, "can_edit": True, "can_install": True, "installed": None,
                    "eligible_items": [{"item_id": 901, "type_id": 190000006, "name": "Overclocker", "quantity": 1}]}
        self.remote.get_chemistry_hardpoint = lambda *_: {"success": True, "data": snapshot}

        def install(*args):
            self.remote.calls.append(args)
            snapshot.update(installed={"type_id": 190000006, "name": "Overclocker", "active": True,
                                       "duration_factor_bps": 2500, "power_grid_mw": 5}, eligible_items=[])
            return {"success": True, "data": snapshot}

        self.remote.edit_chemistry_hardpoint = install
        self.creation_changed.emit()
        self.view.Find("Hardpoints").func()
        panel = self.view._evejs_3712181_hardpoint_panel
        self.assertIsNotNone(panel.Find("Refinery #730"))
        panel.Find("Install Overclocker #901 (1 in cargo)").func()
        self.assertEqual(self.remote.calls[-1], (50, module_id, "controller", "install", 0, 901))
        self.assertIn("Overclocker · 25% run time", panel._details.text)
        self.assertIn("+5 MW · Builds thermal signature", panel._details.text)

    def test_3d_view_keeps_native_tabs_and_consumes_its_own_editor_focus(self):
        self.assertEqual(self.remote.calls, [])
        panel = self.open_presets()
        self.assertIsInstance(panel, self.namespace["_PANEL_CHROME"])
        self.assertIsInstance(self.view.Find("Presets"), self.namespace["_PANEL_CHROME"])
        self.assertEqual(set(self.view._panels_by_tab_id), {"install"})
        self.assertTrue(self.view._part_scene.display)
        self.assertEqual(self.view.controller.selected_tab_id, "install")
        self.focus = panel._name_edit
        self.assertTrue(self.view._handle_global_key_events(self.focus, "down", ("V",)))
        self.assertEqual(self.background_calls, [])
        panel.Find("Close").func()
        self.assertFalse(panel.display)
        self.assertIs(self.focus, self.view)
        self.view._handle_global_key_events(None, "down", ("V",))
        self.assertEqual(len(self.background_calls), 1)

    def test_save_rename_and_confirmed_delete_use_existing_rpc(self):
        panel = self.open_presets()
        self.assertIn("PresetPanel", repr(panel))
        panel._name_edit.SetValue("Miner")
        panel._description_edit.SetValue("Ore hold")
        panel.Find("Save").func()
        self.assertIn(("save", 50, "Miner", "Ore hold"), self.remote.calls)
        self.assertEqual(panel._presenter.selected_id, "p2")
        panel._name_edit.SetValue("Hauler")
        panel.Find("Rename").func()
        self.assertIn(("rename", "p2", "Hauler", "Ore hold"), self.remote.calls)
        self.assertEqual(panel._name_edit.history_ids, [])
        self.assertEqual(panel._description_edit.history_ids, [])
        panel.Find("Delete").func()
        self.assertNotIn(("delete", "p2"), self.remote.calls)
        panel.Find("Delete").func()
        self.assertIn(("delete", "p2"), self.remote.calls)

    def test_preview_is_required_and_draft_or_denial_invalidates_token(self):
        panel = self.open_presets()
        panel.Find("Explorer").func()
        self.assertFalse(panel.Find("Apply").enabled)
        panel.Find("Preview").func()
        self.assertTrue(panel.Find("Apply").enabled)
        self.modules.has_pending_changes = True
        panel.Find("Apply").func()
        self.assertNotIn(("apply", 50, "p1", "test-token"), self.remote.calls)
        self.assertFalse(panel.Find("Apply").enabled)
        self.assertIn("fitting draft", panel._status.text)

        self.modules.has_pending_changes = False
        self.remote.deny_apply = True
        panel.Find("Preview").func()
        panel.Find("Apply").func()
        self.assertIn(("apply", 50, "p1", "test-token"), self.remote.calls)
        self.assertIn("Stale Preview", panel._status.text)
        self.assertFalse(panel.Find("Apply").enabled)

    def test_cpu_shortfall_blocks_preset_and_keeps_other_actions_available(self):
        panel = self.open_presets()
        panel.Find("Explorer").func()
        self.remote.preview_preset = Mock(return_value={
            "success": False,
            "diagnostics": [{"params": {"reason": "CREATION_CPU_BUDGET_EXCEEDED", "cpuShortfall": 6}}],
            "data": {"capacities": {"cpu": {
                "before": {"cpuLoad": 38, "cpuOutput": 52},
                "after": {"cpuLoad": 38, "cpuOutput": 32},
            }}},
        })
        panel.Find("Preview").func()
        self.assertIn("6 tf more CPU", panel._status.text)
        self.assertIn("38 / 52 tf → 38 / 32 tf", panel._preview_details.text)
        self.assertFalse(panel.Find("Apply").enabled)

        self.remote.preview_preset.return_value = {"success": True, "data": {"previewToken": "test-token"}}
        panel.Find("Preview").func()
        self.assertTrue(panel.Find("Apply").enabled)

    def test_failed_refresh_can_retry_and_ship_change_clears_apply(self):
        self.remote.fail_list = True
        panel = self.open_presets()
        self.assertEqual(panel._status.text, "Refresh failed. Try again.")
        self.log_exception.assert_called_once()
        self.remote.fail_list = False
        panel.Find("Refresh").func()
        panel.Find("Explorer").func()
        panel.Find("Preview").func()
        self.session.shipid = 51
        panel.Find("Apply").func()
        self.assertNotIn(("apply", 50, "p1", "test-token"), self.remote.calls)
        self.assertIn("Active ship changed", panel._status.text)
        panel.Find("Refresh").func()
        panel.Find("Explorer").func()
        panel.Find("Preview").func()
        panel.Find("Apply").func()
        self.assertIn(("apply", 51, "p1", "test-token"), self.remote.calls)

    def test_preview_yielding_into_a_new_draft_leaves_apply_disabled(self):
        panel = self.open_presets()
        panel.Find("Explorer").func()
        preview = self.remote.preview_preset

        def draft_started_during_preview(*args):
            result = preview(*args)
            self.scene.holds_module = True
            return result

        self.remote.preview_preset = draft_started_during_preview
        panel.Find("Preview").func()
        self.assertIn("fitting draft", panel._status.text)
        self.assertFalse(panel.Find("Apply").enabled)

    def test_preview_lists_each_module_change_in_its_own_colored_scroll_row(self):
        panel = self.open_presets()
        panel.Find("Explorer").func()
        self.remote.block_preview = True
        self.remote.module_changes = [
            {"action": "added", "typeID": 801, "after": {"partID": 2, "position": {"x": x, "y": 0, "z": 3}}}
            for x in range(18)
        ] + [
            {"action": "removed", "typeID": 802, "before": {"providerTypeID": 804, "hardpointIndex": 0}},
            {
                "action": "modified", "typeID": 803, "fields": ["part", "position", "rotation"],
                "before": {"partID": 2, "position": {"x": 3, "y": 0, "z": 0}, "rotation": {"x": 0, "y": 0, "z": 0, "w": 1}},
                "after": {"partID": 4, "position": {"x": 1, "y": 0, "z": 7}, "rotation": {"x": 0, "y": 1, "z": 0, "w": 0}},
            },
            {
                "action": "modified", "typeID": 803, "fields": ["rotation"],
                "before": {"rotation": {"x": 0, "y": 0, "z": 0, "w": 1}},
                "after": {"rotation": {"x": 0, "y": 1, "z": 0, "w": 0}},
            },
        ]
        panel.Find("Preview").func()
        self.assertIsInstance(panel._change_rows.parent, ScrollContainer)
        self.assertIsNot(panel._change_rows.parent, panel._list)
        header, *rows = panel._change_rows.children
        self.assertEqual(header.text, "Module changes")
        self.assertEqual(len(rows), 21)
        self.assertEqual(rows[0].children[0].text, "Added  /  Fuel Tank")
        self.assertEqual(rows[0].children[0].color, (0.46, 0.90, 0.54, 1.0))
        self.assertEqual(rows[17].children[1].text, "Section #2  /  Position (17, 0, 3)")
        self.assertEqual(rows[18].children[0].text, "Removed  /  Railgun")
        self.assertEqual(rows[18].children[0].color, (1.0, 0.47, 0.47, 1.0))
        self.assertIn("Weapon Receiver / Hardpoint 1", rows[18].children[1].text)
        self.assertEqual(rows[19].children[0].text, "Modified position  /  Armor Brick")
        self.assertEqual(rows[19].children[0].color, (1.0, 0.82, 0.29, 1.0))
        self.assertIn("Section  #2 → #4", rows[19].children[1].text)
        self.assertIn("Position  (3, 0, 0) → (1, 0, 7)", rows[19].children[1].text)
        self.assertIn("Rotation  (0, 0, 0, 1) → (0, 1, 0, 0)", rows[19].children[1].text)
        self.assertEqual(rows[20].children[0].text, "Modified  /  Armor Brick")
        self.assertEqual(rows[20].children[0].color, (1.0, 0.82, 0.29, 1.0))
        self.assertFalse(panel.Find("Apply").enabled)

    def test_preview_change_rows_isolate_invalid_details_and_clear_on_selection(self):
        panel = self.open_presets()
        panel.Find("Explorer").func()
        self.remote.module_changes = [
            {"action": "added", "typeID": 999, "after": {"hardpointIndex": "bad"}},
            {"action": "added", "typeID": 801},
        ]
        panel.Find("Preview").func()
        _, first, second = panel._change_rows.children
        self.assertEqual(first.children[0].text, "Added  /  Type 999")
        self.assertEqual(second.children[0].text, "Added  /  Fuel Tank")
        self.log_exception.assert_called_once()
        self.assertTrue(panel.Find("Apply").enabled)

        self.remote.module_changes = []
        panel.Find("Preview").func()
        self.assertEqual([row.text for row in panel._change_rows.children], ["No module changes"])
        panel.Find("Explorer").func()
        self.assertFalse(panel._change_rows.children)

    def test_ship_highlights_use_the_list_colors_and_clear_on_select_apply_and_close(self):
        panel = self.open_presets()
        panel.Find("Explorer").func()
        self.remote.module_changes = [
            {"action": "added", "typeID": 801},
            {"action": "removed", "typeID": 802},
            {"action": "modified", "typeID": 803},
        ]
        panel.Find("Preview").func()
        highlights = panel._preview_highlights
        self.assertIs(highlights.view, self.view)
        self.assertIs(highlights.changes, self.remote.module_changes)
        for row, change in zip(panel._change_rows.children[1:], self.remote.module_changes):
            self.assertEqual(row.children[0].color, highlights.colors[change["action"]])

        panel.Find("Explorer").func()
        self.assertIsNone(highlights.changes)
        panel.Find("Preview").func()
        apply = self.remote.apply_preset

        def apply_without_highlights(*args):
            self.assertIsNone(highlights.changes)
            return apply(*args)

        self.remote.apply_preset = apply_without_highlights
        panel.Find("Apply").func()
        self.assertIn(("apply", 50, "p1", "test-token"), self.remote.calls)

        panel.Find("Preview").func()
        panel.Find("Close").func()
        self.assertIsNone(highlights.changes)
        self.open_presets().Find("Preview").func()
        self.assertIs(highlights.changes, self.remote.module_changes)
        self.view.Close()
        self.assertIsNone(highlights.changes)
        self.assertIsNone(highlights.view)
        self.assertIsNone(panel._preview_highlights)
        self.assertFalse(self.creation_changed.callbacks)
        self.assertFalse(self.modules.on_changed.callbacks)
        self.assertFalse(self.scene.on_armed_changed.callbacks)
        self.assertFalse(self.session_notifiers)

    def test_closing_fitting_detaches_a_renderer_that_never_previewed(self):
        panel = self.open_presets()
        highlights = panel._preview_highlights
        self.assertIsNone(highlights.changes)
        self.view.Close()
        self.assertIsNone(highlights.view)
        self.assertIsNone(panel._preview_highlights)

    def test_draft_creation_and_session_events_invalidate_ship_highlights(self):
        panel = self.open_presets()
        panel.Find("Explorer").func()
        self.remote.module_changes = [{"action": "added", "typeID": 801}]
        highlights = panel._preview_highlights
        panel.Find("Preview").func()
        self.scene.holds_module = True
        self.scene.on_armed_changed.emit(None)
        self.assertIsNone(highlights.changes)
        self.assertFalse(panel.Find("Apply").enabled)

        self.scene.holds_module = False
        panel.Find("Preview").func()
        self.creation_changed.emit(50)
        self.assertIsNone(highlights.changes)
        self.assertFalse(panel.Find("Apply").enabled)

        panel.Find("Preview").func()
        notify_target, name = next(iter(self.session_notifiers))
        getattr(notify_target, name)(False, self.session, {"locationid": (1, 2)})
        self.assertIsNone(highlights.changes)
        self.assertFalse(panel.Find("Apply").enabled)

    def test_session_change_during_preview_discards_the_late_result(self):
        panel = self.open_presets()
        panel.Find("Explorer").func()
        self.remote.module_changes = [{"action": "removed", "typeID": 801}]
        preview = self.remote.preview_preset

        def change_location_during_preview(*args):
            result = preview(*args)
            panel.OnSessionChanged(False, self.session, {"locationid": (1, 2)})
            return result

        self.remote.preview_preset = change_location_during_preview
        panel.Find("Preview").func()
        self.assertFalse(panel.Find("Apply").enabled)
        self.assertIsNone(panel._preview_highlights.changes)

    def test_highlight_failure_leaves_the_preview_list_and_actions_usable(self):
        panel = self.open_presets()
        panel.Find("Explorer").func()
        self.remote.module_changes = [{"action": "added", "typeID": 801}]
        panel._preview_highlights.fail_render = True
        panel.Find("Preview").func()
        self.assertIsNone(panel._preview_highlights.changes)
        self.assertEqual(panel._change_rows.children[1].children[0].text, "Added  /  Fuel Tank")
        self.assertTrue(panel.Find("Apply").enabled)
        self.log_exception.assert_called_once()


if __name__ == "__main__":
    unittest.main()
