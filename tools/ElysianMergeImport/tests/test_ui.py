from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton

from elysian_fsd.client_merge import (
    ImportedFsdReviewRecord,
    PreparedFsdReview,
    ResourceAssetMergeReport,
    TableMergeReport,
)
from elysian_fsd.models import CompatibilityState
from elysian_fsd.schema import infer_table_schema
from elysian_merge_import.backend import MergeAnalysis
from elysian_merge_import.localization import LocalizationMergeAnalysis
from elysian_merge_import.code_archive import CodeArchiveAnalysis
from elysian_merge_import.config import MergeImportConfig
from elysian_merge_import.ui import MergeImportWindow
from elysian_merge_import.fsd_review import FsdReviewDialog


class FakeBackend:
    def default_target(self) -> Path:
        return Path("D:/clients/target")

    def active_merge(self):
        return None


def test_compatible_analysis_enables_staging_but_not_apply():
    app = QApplication.instance() or QApplication([])
    window = MergeImportWindow(FakeBackend())
    table = SimpleNamespace(
        name="types",
        logical_path="res:/staticdata/types.fsdbinary",
        schema_fingerprint="aa",
        loader_module="typesLoader.pyd",
    )
    root = SimpleNamespace(
        build=3502403,
        compatibility=CompatibilityState.SUPPORTED,
        tables={"types": table},
    )
    source = SimpleNamespace(
        build=3503375,
        compatibility=CompatibilityState.READ_ONLY_BUILD,
        tables={"types": table},
    )
    analysis = MergeAnalysis(
        root,
        source,
        (
            TableMergeReport(
                "types",
                table.logical_path,
                table.schema_fingerprint,
                "compatible",
            ),
        ),
    )

    window._analysis_ready(analysis)

    assert window._selected_tables() == ("types",)
    assert window.stage_button.isEnabled() is True
    assert window.apply_button.isEnabled() is False

    window.source_python.setText("D:/python27/python.exe")

    assert window.analysis is analysis
    assert window.stage_button.isEnabled() is True
    window.deleteLater()
    app.processEvents()


def test_specialized_tools_and_advanced_options_are_in_the_menu_bar():
    app = QApplication.instance() or QApplication([])
    window = MergeImportWindow(FakeBackend())

    tools_menu = next(
        action.menu()
        for action in window.menuBar().actions()
        if action.text().replace("&", "") == "Tools"
    )
    assert [action.text() for action in tools_menu.actions()] == [
        "Open FSD Workbench",
        "Open Serenity Importer",
        "Open EVE Online Importer",
    ]
    assert set(window.tool_actions) == {"editor", "serenity", "eve-online"}
    assert not {
        "Open FSD Workbench",
        "Open Serenity Importer",
        "Open EVE Online Importer",
    } & {button.text() for button in window.findChildren(QPushButton)}
    launched = []
    window._launch_tool = launched.append
    for action in tools_menu.actions():
        action.trigger()
    assert launched == ["editor", "serenity", "eve-online"]

    options_menu = next(
        action.menu()
        for action in window.menuBar().actions()
        if action.text().replace("&", "") == "Options"
    )
    assert options_menu.actions() == [window.advanced_options_action]
    assert window.advanced_options_dialog.isHidden() is True
    window.advanced_options_action.trigger()
    app.processEvents()
    assert window.advanced_options_dialog.isVisible() is True
    assert window.target_python.window() is window.advanced_options_dialog
    assert window.convert_geometry.window() is window.advanced_options_dialog

    window.advanced_options_dialog.close()
    window.deleteLater()
    app.processEvents()


def test_config_restores_options_and_tables_for_the_same_merge(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    config_path = tmp_path / "merge-import-config.json"
    config = MergeImportConfig(config_path)
    config.update_options(
        {
            "targetClient": "D:/clients/target",
            "sourceClient": "D:/clients/source",
            "targetPython": "D:/python312/python.exe",
            "sourcePython": "D:/python27/python.exe",
            "legacyCodeModules": "legacy/**",
            "migrateConflictingIds": True,
            "specificIdMappings": "groups:10:900000",
            "convertGeometry": False,
            "compareMatchingValues": True,
        }
    )
    config.set_selected_tables(
        "D:/clients/target", "D:/clients/source", ["groups"]
    )
    config.save()

    window = MergeImportWindow(FakeBackend(), config_path=config_path)
    tables = {
        name: SimpleNamespace(
            name=name,
            logical_path=f"res:/staticdata/{name}.fsdbinary",
            schema_fingerprint=name,
            loader_module=f"{name}Loader.pyd",
        )
        for name in ("groups", "types")
    }
    profile = SimpleNamespace(
        build=3502403,
        compatibility=CompatibilityState.SUPPORTED,
        tables=tables,
    )
    window._analysis_ready(
        MergeAnalysis(
            profile,
            profile,
            tuple(
                TableMergeReport(
                    name,
                    table.logical_path,
                    table.schema_fingerprint,
                    "compatible",
                )
                for name, table in tables.items()
            ),
        )
    )

    assert window.target_path.text() == "D:/clients/target"
    assert window.source_path.text() == "D:/clients/source"
    assert window.target_python.text() == "D:/python312/python.exe"
    assert window.source_python.text() == "D:/python27/python.exe"
    assert window.code_modules.text() == "legacy/**"
    assert window.migrate_conflicting_ids.isChecked() is True
    assert window.id_migrations.text() == "groups:10:900000"
    assert window.id_migrations.isEnabled() is True
    assert window.convert_geometry.isChecked() is False
    assert window.compare_matching_values.isChecked() is True
    assert window._selected_tables() == ("groups",)

    window._select_compatible(True)
    window.close()
    app.processEvents()

    restored = MergeImportConfig(config_path)
    assert restored.selected_tables(
        "D:/clients/target", "D:/clients/source"
    ) == ("groups", "types")
    window.deleteLater()
    app.processEvents()


def test_fsd_id_migration_field_requires_valid_selected_namespace():
    app = QApplication.instance() or QApplication([])
    window = MergeImportWindow(FakeBackend())
    table = SimpleNamespace(
        name="types",
        logical_path="res:/staticdata/types.fsdbinary",
        schema_fingerprint="aa",
        loader_module="typesLoader.pyd",
    )
    profile = SimpleNamespace(
        build=3502403,
        compatibility=CompatibilityState.SUPPORTED,
        tables={"types": table},
    )
    window._analysis_ready(
        MergeAnalysis(
            profile,
            profile,
            (
                TableMergeReport(
                    "types", table.logical_path, table.schema_fingerprint, "compatible"
                ),
            ),
        )
    )

    assert window.migrate_conflicting_ids.isChecked() is False
    assert window.id_migrations.isEnabled() is False
    window.migrate_conflicting_ids.setChecked(True)
    assert window.id_migrations.isEnabled() is True
    assert window.stage_button.isEnabled() is True
    window.id_migrations.setText("types:10:900000")
    assert window.stage_button.isEnabled() is True
    window.id_migrations.setText("groups:10:900000")
    assert window.stage_button.isEnabled() is False
    window.id_migrations.setText("types:10")
    assert window.stage_button.isEnabled() is False
    window.id_migrations.setText("localization:20:990000")
    assert window.stage_button.isEnabled() is True
    window.deleteLater()
    app.processEvents()


def test_asset_only_analysis_enables_staging_without_table_selection():
    app = QApplication.instance() or QApplication([])
    window = MergeImportWindow(FakeBackend())
    profile = SimpleNamespace(
        build=3502403,
        compatibility=CompatibilityState.SUPPORTED,
        tables={},
    )
    analysis = MergeAnalysis(
        profile,
        SimpleNamespace(
            build=3503375,
            compatibility=CompatibilityState.READ_ONLY_BUILD,
            tables={},
        ),
        (),
        ResourceAssetMergeReport(
            importable_assets=2,
            convertible_geometry_assets=1,
            matching_filename_assets=4,
            duplicate_filename_assets=5,
            duplicate_content_assets=3,
        ),
    )

    window._analysis_ready(analysis)

    assert window._selected_tables() == ()
    assert window.stage_button.isEnabled() is True
    assert "2 cached source-only asset(s)" in window.summary.text()
    assert "4 source asset(s)" in window.summary.text()
    assert "res:/ filename already exists" in window.summary.text()
    assert "5 source asset(s)" in window.summary.text()
    assert "earlier selected source asset" in window.summary.text()
    assert "3 asset entries" in window.summary.text()
    assert "1 imported GR2 mesh(es) will be converted to CMF" in window.summary.text()
    assert window.convert_geometry.isChecked() is True
    assert window.compare_matching_values.isChecked() is False
    window.deleteLater()
    app.processEvents()


def test_localization_only_analysis_enables_staging():
    app = QApplication.instance() or QApplication([])
    window = MergeImportWindow(FakeBackend())
    profile = SimpleNamespace(
        build=3502403,
        compatibility=CompatibilityState.SUPPORTED,
        tables={},
    )
    analysis = MergeAnalysis(
        profile,
        SimpleNamespace(
            build=2703993,
            compatibility=CompatibilityState.READ_ONLY_BUILD,
            tables={},
        ),
        (),
        localization=LocalizationMergeAnalysis(
            "mergeable",
            source_message_ids=100,
            added_entries=12,
            languages=9,
        ),
    )

    window._analysis_ready(analysis)

    assert window.stage_button.isEnabled() is True
    assert "12 donor localization entries" in window.summary.text()
    assert "preserving existing target messages" in window.summary.text()
    window.deleteLater()
    app.processEvents()


def test_legacy_code_only_requires_an_explicit_module_glob():
    app = QApplication.instance() or QApplication([])
    window = MergeImportWindow(FakeBackend())
    profile = SimpleNamespace(
        build=3502403,
        compatibility=CompatibilityState.SUPPORTED,
        tables={},
    )
    analysis = MergeAnalysis(
        profile,
        SimpleNamespace(
            build=3503375,
            compatibility=CompatibilityState.READ_ONLY_BUILD,
            tables={},
        ),
        (),
        code_archive=CodeArchiveAnalysis(
            state="convertible",
            source_runtime="CPython 2.7 (64-bit)",
            target_runtime="CPython 3.12 (64-bit)",
            source_only_modules=42,
            colliding_modules=9,
        ),
    )

    window._analysis_ready(analysis)

    assert window.stage_button.isEnabled() is False
    assert "42 donor-only Python 2 module(s)" in window.summary.text()
    assert "9 target module name(s)" in window.summary.text()
    window.code_modules.setText("legacy/**")
    assert window.stage_button.isEnabled() is True
    window.deleteLater()
    app.processEvents()


def test_phase_progress_updates_visible_process_indicator():
    app = QApplication.instance() or QApplication([])
    window = MergeImportWindow(FakeBackend())

    window._phase_progress("Copying resource cache", 25, 100)

    assert window.process_label.text() == "Copying resource cache"
    assert window.process_bar.minimum() == 0
    assert window.process_bar.maximum() == 100
    assert window.process_bar.value() == 25
    assert window.process_bar.text() == "25%  (25 / 100)"
    assert window.process_bar.isHidden() is False
    window.deleteLater()
    app.processEvents()


def test_rollback_progress_names_the_current_target():
    app = QApplication.instance() or QApplication([])
    window = MergeImportWindow(FakeBackend())

    window._phase_progress(
        "Rolling back client-resource:res:/staticdata/types.fsdbinary",
        3,
        12,
    )

    assert window.process_label.text() == (
        "Rolling back client-resource:res:/staticdata/types.fsdbinary"
    )
    assert window.process_bar.text() == "25%  (3 / 12)"
    window.deleteLater()
    app.processEvents()


def test_imported_fsd_review_is_value_only_and_tracks_manual_edits():
    app = QApplication.instance() or QApplication([])
    schema = infer_table_schema([{"name": "Imported"}], "types")
    review = PreparedFsdReview(
        (
            ImportedFsdReviewRecord(
                "types",
                "res:/staticdata/types.fsdbinary",
                10,
                900000,
            True,
            {"name": "Imported"},
            {"name": "Imported"},
            source_value={"name": "Donor"},
        ),
        ),
        {"types": schema.to_dict()},
    )
    dialog = FsdReviewDialog(review)
    app.processEvents()

    assert dialog.table.item(0, 1).text() == "10"
    assert dialog.table.item(0, 2).text() == "900000"
    assert dialog.table.item(0, 3).text() == "ID migrated"
    assert dialog.tabs.tabText(1) == "Source → target"
    automatic_diff = dialog.diff_view.toPlainText()
    assert "--- source:types[10]" in automatic_diff
    assert "+++ target:types[900000]" in automatic_diff
    assert '-  "_key": 10' in automatic_diff
    assert '+  "_key": 900000' in automatic_diff
    assert '-    "name": "Donor"' in automatic_diff
    assert '+    "name": "Imported"' in automatic_diff
    assert "Manual changes after Stage 2" not in automatic_diff
    dialog.json_editor.setPlainText('{"name": "Manually revised"}')
    dialog._apply_current()

    assert dialog.edits() == {"types": {900000: {"name": "Manually revised"}}}
    assert dialog.table.item(0, 4).text() == "Edited"
    assert "Manual changes after Stage 2:" in dialog.diff_view.toPlainText()
    dialog._reset_everything()
    assert dialog.edits() == {}
    dialog.deleteLater()
    app.processEvents()


def test_imported_fsd_button_only_enables_for_reviewable_prepared_rows():
    app = QApplication.instance() or QApplication([])
    window = MergeImportWindow(FakeBackend())
    assert window.inspect_fsd_button.isEnabled() is False

    window.prepared = SimpleNamespace(reviewable_fsd_rows=2, can_apply=True)
    window._update_actions()
    assert window.inspect_fsd_button.isEnabled() is True

    window.prepared = SimpleNamespace(reviewable_fsd_rows=0, can_apply=True)
    window._update_actions()
    assert window.inspect_fsd_button.isEnabled() is False
    window.deleteLater()
    app.processEvents()
