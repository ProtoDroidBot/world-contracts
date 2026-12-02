"""Regression coverage for refreshing open Schema panels on a power change."""

import logging
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from patch_3767371_schema_status import _evejs_install_chemistry_schema_status, _evejs_install_schema_status


class SchemaStatusTests(unittest.TestCase):
    def setUp(self):
        class IndustryFacilityPage:
            def _on_online_state_changed(self):
                self.update_root()

        _evejs_install_schema_status({"IndustryFacilityPage": IndustryFacilityPage})
        self.page = IndustryFacilityPage()
        self.page.update_root = Mock()
        self.panel = SimpleNamespace(display=True, destroyed=False, focus_cards=Mock(return_value=[]))
        self.page._selection_panel = self.panel

    def make_card(self, *, hovered=True, side_effect=None):
        card = SimpleNamespace(hovered=hovered, _update_cta_button=Mock(side_effect=side_effect))
        self.panel.focus_cards.return_value.append(card)
        return card

    def test_hovered_schema_card_reflects_both_power_transitions(self):
        online = False
        button = SimpleNamespace(enabled=False, hint="Facility offline")

        def update_button():
            button.enabled = online
            button.hint = None if online else "Facility offline"

        card = self.make_card(side_effect=update_button)
        for online in (True, False):
            with self.subTest(online=online):
                self.page._on_online_state_changed()
                self.assertEqual(button.enabled, online)
                self.assertEqual(button.hint, None if online else "Facility offline")

        self.assertEqual(card._update_cta_button.call_args_list, [call(), call()])
        self.assertEqual(self.page.update_root.call_args_list, [call(), call()])

    def test_skips_unhovered_cards(self):
        card = self.make_card(hovered=False)

        self.page._on_online_state_changed()

        card._update_cta_button.assert_not_called()
        self.page.update_root.assert_called_once_with()

    def test_skips_hidden_destroyed_or_unopened_panel(self):
        for display, destroyed in ((False, False), (True, True)):
            with self.subTest(display=display, destroyed=destroyed):
                self.panel.display = display
                self.panel.destroyed = destroyed
                self.page._on_online_state_changed()

        self.page._selection_panel = None
        self.page._on_online_state_changed()

        self.panel.focus_cards.assert_not_called()
        self.assertEqual(self.page.update_root.call_count, 3)

    def test_failed_card_does_not_interrupt_other_refreshes(self):
        failed = self.make_card(side_effect=RuntimeError("card no longer available"))
        remaining = self.make_card()

        with self.assertLogs(level="WARNING"):
            self.page._on_online_state_changed()

        self.page.update_root.assert_called_once_with()
        failed._update_cta_button.assert_called_once_with()
        remaining._update_cta_button.assert_called_once_with()


class ChemistrySchemaStatusTests(unittest.TestCase):
    def setUp(self):
        class RecipePage:
            def _on_assembly_state_changed(self):
                self.update_root()

        self.tasks = []
        self.online = False
        self.recipes = [{"recipe_id": 101}]
        self.controller = SimpleNamespace(recipes=[], empty_state_text="Facility offline")
        self.controller.load = Mock(side_effect=self.load_recipes)
        self.create_panel = Mock(side_effect=self.make_panel)
        _evejs_install_chemistry_schema_status({
            "RecipePage": RecipePage,
            "RecipeSelectionPanel": self.create_panel,
            "Align": SimpleNamespace(CENTER_STRETCH_VERTICAL="center"),
            "_SELECTION_COLUMN_WIDTH": 480,
            "_SELECTION_COLUMN_PAD_BOTTOM": 14,
            "logger": logging.getLogger(__name__),
            "uthread2": SimpleNamespace(start_tasklet=lambda callback, *args: self.tasks.append((callback, args))),
        })
        self.page = RecipePage()
        self.page.destroyed = False
        self.page._controller = self.controller
        self.page._assembly_controller = SimpleNamespace(is_online=lambda: self.online)
        self.page._main = object()
        self.page._view_production = Mock()
        self.page.update_root = Mock()
        self.page._selection_panel = self.make_panel()

    def load_recipes(self):
        self.controller.recipes = list(self.recipes) if self.online else []
        self.controller.empty_state_text = "" if self.online else "Facility offline"

    def make_panel(self, display=True, **_kwargs):
        panel = SimpleNamespace(display=display, destroyed=False, _selected_tab_id=None,
                                _search_filter=SimpleNamespace(text="", SetValue=Mock()),
                                _group_tabs=SimpleNamespace(GetTabByID=Mock(), SelectByID=Mock()), Close=Mock())

        def redraw():
            panel.recipes = list(self.controller.recipes)
            panel.empty_state_text = self.controller.empty_state_text

        panel._construct_content = Mock(side_effect=redraw)
        redraw()
        return panel

    def drain(self):
        while self.tasks:
            callback, args = self.tasks.pop(0)
            callback(*args)

    def test_offline_schema_loads_and_clears_recipes_as_power_changes(self):
        original_panel = self.page._selection_panel
        self.assertEqual(original_panel.empty_state_text, "Facility offline")
        self.online = True
        self.page._on_assembly_state_changed()
        self.page.update_root.assert_called_once_with()
        self.controller.load.assert_not_called()
        self.drain()

        online_panel = self.page._selection_panel
        self.assertEqual(online_panel.recipes, self.recipes)
        self.assertEqual(online_panel.empty_state_text, "")
        original_panel.Close.assert_called_once_with()
        self.create_panel.assert_called_once_with(parent=self.page._main, align="center", width=480, padBottom=14,
                                                  controller=self.controller, on_view_production=self.page._view_production,
                                                  display=True)

        self.online = False
        self.page._on_assembly_state_changed()
        self.drain()

        self.assertIs(self.page._selection_panel, online_panel)
        self.assertEqual(online_panel.recipes, [])
        self.assertEqual(online_panel.empty_state_text, "Facility offline")
        online_panel._construct_content.assert_called_once_with()
        self.assertEqual(self.controller.load.call_count, 2)
        self.assertEqual(self.page.update_root.call_count, 2)

        self.online = True
        self.page._on_assembly_state_changed()
        self.drain()
        self.assertIs(self.page._selection_panel, online_panel)
        self.assertEqual(online_panel.recipes, self.recipes)
        self.create_panel.assert_called_once()

    def test_rebuilt_catalog_preserves_filter_category_and_hidden_panel(self):
        original_panel = self.page._selection_panel
        original_panel.display = False
        original_panel._search_filter.text = "alloy"
        original_panel._selected_tab_id = "materials"
        self.online = True

        self.page._on_assembly_state_changed()
        self.drain()

        panel = self.page._selection_panel
        self.assertFalse(panel.display)
        panel._search_filter.SetValue.assert_called_once()
        self.assertEqual(panel._search_filter.SetValue.call_args.args[0], "alloy")
        panel._group_tabs.SelectByID.assert_called_once_with("materials")

    def test_queued_power_changes_use_latest_state_and_skip_closed_page(self):
        for self.online in (True, False, True):
            self.page._on_assembly_state_changed()
        self.assertEqual(len(self.tasks), 1)
        self.drain()
        self.controller.load.assert_called_once_with()
        self.assertEqual(self.page._selection_panel.recipes, self.recipes)

        self.online = False
        self.page._on_assembly_state_changed()
        self.page.destroyed = True
        self.drain()

        self.controller.load.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
