from __future__ import annotations

import html
import sys
import traceback
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QProcess, QProcessEnvironment, QThread, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from elysian_fsd.client_merge import PreparedClientMerge, TableMergeReport
from elysian_fsd.models import CompatibilityState
from elysian_fsd.paths import REPO_ROOT
from elysian_fsd.ui.style import STYLESHEET

from .backend import MergeAnalysis, MergeBackend, parse_fsd_id_migrations
from .config import MergeImportConfig
from .fsd_review import FsdReviewDialog


class Operation(QThread):
    succeeded = Signal(object)
    failed = Signal(str)
    progress = Signal(str)
    phase_progress = Signal(str, int, int)

    def __init__(
        self,
        callback: Callable[
            [Callable[[str], None], Callable[[str, int, int], None]],
            Any,
        ],
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self.callback = callback

    def run(self) -> None:
        try:
            self.succeeded.emit(
                self.callback(self.progress.emit, self.phase_progress.emit)
            )
        except Exception:
            self.failed.emit(traceback.format_exc())


def _label(text: str, object_name: str | None = None) -> QLabel:
    value = QLabel(text)
    if object_name:
        value.setObjectName(object_name)
    value.setWordWrap(True)
    return value


class MergeImportWindow(QMainWindow):
    def __init__(
        self,
        backend: MergeBackend | None = None,
        *,
        config_path: Path | None = None,
    ) -> None:
        super().__init__()
        self.backend = backend or MergeBackend()
        self.config = MergeImportConfig(config_path)
        self.analysis: MergeAnalysis | None = None
        self.prepared: PreparedClientMerge | None = None
        self.worker: Operation | None = None
        self._syncing_table = False
        self._loading_config = True
        self._active_selection_merge: tuple[str, str] | None = None
        self._applied = False
        self.setWindowTitle("Elysian Merge & Import")
        self.resize(1420, 920)
        self.setMinimumSize(1080, 720)
        self._build_ui()
        self._restore_config()
        self._loading_config = False
        if not self.target_path.text().strip():
            try:
                self.target_path.setText(str(self.backend.default_target()))
            except Exception as exc:
                self._log(f"Choose a target client. Default discovery failed: {exc}")
        if self.config.load_error:
            self._log(
                f"Ignored invalid merge-import config {self.config.path}: "
                f"{self.config.load_error}"
            )
        self._refresh_owner()
        self._update_actions()

    def _build_ui(self) -> None:
        self._build_advanced_options()
        self._build_menu_bar()

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(26, 22, 26, 20)
        layout.setSpacing(10)

        layout.addWidget(_label("ELYSIAN MERGE & IMPORT", "PageTitle"))
        layout.addWidget(
            _label(
                "Merge or convert client FSD and source-only cached assets into the "
                "selected target, translate selected Python 2 donor modules for a "
                "Python 3 target, or open a specialized importer from the Tools menu. "
                "Planning and verification never modify the target. Additional merge "
                "settings are available under Options.",
                "PageSubtitle",
            )
        )

        target_frame = QFrame()
        target_frame.setObjectName("Card")
        target_layout = QVBoxLayout(target_frame)
        target_layout.addWidget(
            _label("Generic FSD + resource-cache merge", "MetricLabel")
        )
        self.target_path = self._directory_row(target_layout, "Target / root client")
        self.source_path = self._directory_row(target_layout, "Source client")
        self.target_path.textChanged.connect(self._client_paths_changed)
        self.source_path.textChanged.connect(self._client_paths_changed)
        layout.addWidget(target_frame)

        action_row = QHBoxLayout()
        self.analyze_button = QPushButton("1  Analyze clients")
        self.analyze_button.clicked.connect(self._analyze)
        action_row.addWidget(self.analyze_button)
        self.select_all_button = QPushButton("Select importable")
        self.select_all_button.clicked.connect(lambda: self._select_compatible(True))
        action_row.addWidget(self.select_all_button)
        self.clear_button = QPushButton("Clear selection")
        self.clear_button.clicked.connect(lambda: self._select_compatible(False))
        action_row.addWidget(self.clear_button)
        action_row.addStretch()
        self.stage_button = QPushButton("2  Stage + native verify")
        self.stage_button.clicked.connect(self._prepare)
        self.stage_button.setObjectName("Primary")
        action_row.addWidget(self.stage_button)
        self.apply_button = QPushButton("3  Apply verified merge")
        self.apply_button.clicked.connect(self._apply)
        self.apply_button.setObjectName("Primary")
        action_row.addWidget(self.apply_button)
        layout.addLayout(action_row)

        progress_row = QHBoxLayout()
        self.process_label = _label("Ready", "Muted")
        self.process_label.setMinimumWidth(250)
        progress_row.addWidget(self.process_label)
        self.process_bar = QProgressBar()
        self.process_bar.setAccessibleName("Merge import progress")
        self.process_bar.setRange(0, 1)
        self.process_bar.setValue(0)
        self.process_bar.setFormat("Ready")
        self.process_bar.hide()
        progress_row.addWidget(self.process_bar, 1)
        layout.addLayout(progress_row)

        splitter = QSplitter(Qt.Vertical)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            (
                "Use",
                "Table",
                "State",
                "Imported / source-only",
                "Collisions skipped",
                "Reason",
            )
        )
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 55)
        self.table.itemChanged.connect(self._selection_changed)
        splitter.addWidget(self.table)

        self.activity = QPlainTextEdit()
        self.activity.setReadOnly(True)
        self.activity.setPlaceholderText(
            "Analysis, native-loader verification, and deployment details appear here."
        )
        self.activity.document().setMaximumBlockCount(3000)
        splitter.addWidget(self.activity)
        splitter.setSizes([460, 180])
        layout.addWidget(splitter, 1)

        footer = QHBoxLayout()
        self.summary = _label("Choose a source client, then analyze compatibility.", "Muted")
        footer.addWidget(self.summary, 1)
        self.inspect_fsd_button = QPushButton("Inspect / edit imported FSD…")
        self.inspect_fsd_button.setToolTip(
            "Advanced optional review of imported rows in the verified staged merge"
        )
        self.inspect_fsd_button.clicked.connect(self._inspect_fsd)
        footer.addWidget(self.inspect_fsd_button)
        self.report_button = QPushButton("Open staged report")
        self.report_button.clicked.connect(self._open_report)
        footer.addWidget(self.report_button)
        self.rollback_button = QPushButton("Roll back active merge")
        self.rollback_button.clicked.connect(self._rollback)
        self.rollback_button.setObjectName("Danger")
        footer.addWidget(self.rollback_button)
        layout.addLayout(footer)

        self.owner_status = _label("", "Muted")
        layout.addWidget(self.owner_status)
        self.setCentralWidget(body)
        self.statusBar().showMessage("Ready")

    def _build_menu_bar(self) -> None:
        tools_menu = self.menuBar().addMenu("&Tools")
        tool_actions = (
            (
                "Open FSD Workbench",
                "Inspect or author records in the selected target.",
                "editor",
            ),
            (
                "Open Serenity Importer",
                "Import Serenity-only content into the selected target.",
                "serenity",
            ),
            (
                "Open EVE Online Importer",
                "Import selected EVE Online content into the selected target.",
                "eve-online",
            ),
        )
        self.tool_actions: dict[str, QAction] = {}
        for text, status_tip, key in tool_actions:
            action = QAction(text, self)
            action.setObjectName(f"open-{key}-action")
            action.setStatusTip(status_tip)
            action.triggered.connect(
                lambda _checked=False, tool_key=key: self._launch_tool(tool_key)
            )
            tools_menu.addAction(action)
            self.tool_actions[key] = action

        options_menu = self.menuBar().addMenu("&Options")
        self.advanced_options_action = QAction("Advanced merge options…", self)
        self.advanced_options_action.setObjectName("advanced-merge-options-action")
        self.advanced_options_action.setStatusTip(
            "Configure native runtimes, ID handling, and optional conversions."
        )
        self.advanced_options_action.triggered.connect(self._show_advanced_options)
        options_menu.addAction(self.advanced_options_action)

    def _build_advanced_options(self) -> None:
        dialog = QDialog(self)
        dialog.setObjectName("AdvancedMergeOptions")
        dialog.setWindowTitle("Advanced Merge Options")
        dialog.resize(900, 500)
        dialog.setMinimumWidth(720)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(_label("ADVANCED MERGE OPTIONS", "PageTitle"))
        layout.addWidget(
            _label(
                "These settings are optional. Changes invalidate any staged merge plan "
                "but do not modify either client.",
                "PageSubtitle",
            )
        )

        options_frame = QFrame()
        options_frame.setObjectName("Card")
        options_layout = QVBoxLayout(options_frame)
        options_layout.setSpacing(10)
        self.target_python = self._file_row(
            options_layout,
            "Target native Python",
            "Python executable (*.exe);;All files (*)",
        )
        self.source_python = self._file_row(
            options_layout,
            "Source native Python",
            "Python executable (*.exe);;All files (*)",
        )

        code_row = QHBoxLayout()
        code_label = QLabel("Legacy code modules")
        code_label.setMinimumWidth(205)
        code_row.addWidget(code_label)
        self.code_modules = QLineEdit()
        self.code_modules.setPlaceholderText(
            "Donor-only globs, e.g. abyss/** or eve/client/script/legacy/*.pyc"
        )
        self.code_modules.setToolTip(
            "Selected Python 2 .pyj modules are decompiled, translated, and compiled "
            "with the target Python 3 interpreter. Existing target modules are never replaced."
        )
        code_row.addWidget(self.code_modules, 1)
        options_layout.addLayout(code_row)

        migration_option_row = QHBoxLayout()
        migration_option_label = QLabel("Conflicting FSD IDs")
        migration_option_label.setMinimumWidth(205)
        migration_option_row.addWidget(migration_option_label)
        self.migrate_conflicting_ids = QCheckBox(
            "Migrate donor rows whose IDs conflict with target rows"
        )
        self.migrate_conflicting_ids.setChecked(False)
        self.migrate_conflicting_ids.setToolTip(
            "When enabled, allocate unused IDs for conflicting donor FSD rows, "
            "rewrite their references, and verify the migrated records through "
            "the target native loader. When disabled, conflicting donor rows are skipped."
        )
        migration_option_row.addWidget(self.migrate_conflicting_ids, 1)
        options_layout.addLayout(migration_option_row)

        migration_row = QHBoxLayout()
        migration_label = QLabel("Specific ID mappings")
        migration_label.setMinimumWidth(205)
        migration_row.addWidget(migration_label)
        self.id_migrations = QLineEdit()
        self.id_migrations.setPlaceholderText(
            "Overrides: TABLE:SOURCE:STORED, e.g. types:2078:900000"
        )
        self.id_migrations.setEnabled(False)
        self.id_migrations.setToolTip(
            "Optional explicit stored IDs used instead of automatic allocation. "
            "The localization namespace is also supported. Stored IDs must be unused "
            "in both clients."
        )
        migration_row.addWidget(self.id_migrations, 1)
        options_layout.addLayout(migration_row)

        geometry_row = QHBoxLayout()
        geometry_label = QLabel("Geometry conversion")
        geometry_label.setMinimumWidth(205)
        geometry_row.addWidget(geometry_label)
        self.convert_geometry = QCheckBox("Convert imported GR2 meshes to CMF")
        self.convert_geometry.setChecked(True)
        self.convert_geometry.setToolTip(
            "Run the verified EVE Online GR2-to-CMF converter during Stage 3 apply, "
            "rewrite imported BLACK/RED references, retain the source GR2, and "
            "validate the result with Frontier's native runtime."
        )
        geometry_row.addWidget(self.convert_geometry, 1)
        options_layout.addLayout(geometry_row)

        comparison_row = QHBoxLayout()
        comparison_label = QLabel("Matching-ID comparison")
        comparison_label.setMinimumWidth(205)
        comparison_row.addWidget(comparison_label)
        self.compare_matching_values = QCheckBox(
            "Compare decoded values for IDs present in both clients"
        )
        self.compare_matching_values.setChecked(False)
        self.compare_matching_values.setToolTip(
            "Optionally compare decoded values for matching IDs and for sampled "
            "rows after destination-layout conversion. Unless conflicting-ID migration "
            "is enabled, matching donor IDs are skipped whether their values are equal "
            "or different. The target row always keeps its original ID. "
            "Native loading, row counts, inserted-key presence, layout proofs, and ID "
            "migration checks remain mandatory."
        )
        comparison_row.addWidget(self.compare_matching_values, 1)
        options_layout.addLayout(comparison_row)
        layout.addWidget(options_frame, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.hide)
        layout.addWidget(buttons)

        self.target_python.textChanged.connect(self._runtime_changed)
        self.source_python.textChanged.connect(self._runtime_changed)
        self.code_modules.textChanged.connect(self._runtime_changed)
        self.migrate_conflicting_ids.toggled.connect(self._migration_changed)
        self.id_migrations.textChanged.connect(self._runtime_changed)
        self.convert_geometry.toggled.connect(self._geometry_changed)
        self.compare_matching_values.toggled.connect(self._runtime_changed)
        self.advanced_options_dialog = dialog

    def _show_advanced_options(self) -> None:
        self.advanced_options_dialog.show()
        self.advanced_options_dialog.raise_()
        self.advanced_options_dialog.activateWindow()

    def _directory_row(self, parent: QVBoxLayout, title: str) -> QLineEdit:
        row = QHBoxLayout()
        label = QLabel(title)
        label.setMinimumWidth(205)
        row.addWidget(label)
        field = QLineEdit()
        field.setPlaceholderText("Select a client folder containing resfileindex.txt")
        row.addWidget(field, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(lambda _checked=False, target=field: self._choose_directory(target))
        row.addWidget(browse)
        parent.addLayout(row)
        return field

    def _file_row(self, parent: QVBoxLayout, title: str, file_filter: str) -> QLineEdit:
        row = QHBoxLayout()
        label = QLabel(title)
        label.setMinimumWidth(205)
        row.addWidget(label)
        field = QLineEdit()
        field.setPlaceholderText("Auto-detect from the client ABI")
        row.addWidget(field, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(
            lambda _checked=False, target=field, selected_filter=file_filter: self._choose_file(
                target, selected_filter
            )
        )
        row.addWidget(browse)
        parent.addLayout(row)
        return field

    def _choose_directory(self, target: QLineEdit) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, "Choose client", target.text() or str(REPO_ROOT.parent)
        )
        if selected:
            target.setText(selected)

    def _choose_file(self, target: QLineEdit, file_filter: str) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self, "Choose native Python", target.text(), file_filter
        )
        if selected:
            target.setText(selected)

    def _paths(self) -> tuple[Path, Path]:
        root = self.target_path.text().strip()
        source = self.source_path.text().strip()
        if not root or not source:
            raise ValueError("Choose both target and source client folders")
        return Path(root), Path(source)

    def _restore_config(self) -> None:
        options = self.config.options
        self.target_path.setText(str(options["targetClient"]))
        self.source_path.setText(str(options["sourceClient"]))
        self.target_python.setText(str(options["targetPython"]))
        self.source_python.setText(str(options["sourcePython"]))
        self.code_modules.setText(str(options["legacyCodeModules"]))
        self.migrate_conflicting_ids.setChecked(
            bool(options["migrateConflictingIds"])
        )
        self.id_migrations.setText(str(options["specificIdMappings"]))
        self.id_migrations.setEnabled(self.migrate_conflicting_ids.isChecked())
        self.convert_geometry.setChecked(bool(options["convertGeometry"]))
        self.compare_matching_values.setChecked(
            bool(options["compareMatchingValues"])
        )

    def _remember_table_selection(self) -> None:
        if self._active_selection_merge is None:
            return
        target, source = self._active_selection_merge
        self.config.set_selected_tables(target, source, self._selected_tables())

    def _save_config(self) -> None:
        self._remember_table_selection()
        self.config.update_options(
            {
                "targetClient": self.target_path.text().strip(),
                "sourceClient": self.source_path.text().strip(),
                "targetPython": self.target_python.text().strip(),
                "sourcePython": self.source_python.text().strip(),
                "legacyCodeModules": self.code_modules.text().strip(),
                "migrateConflictingIds": self.migrate_conflicting_ids.isChecked(),
                "specificIdMappings": self.id_migrations.text().strip(),
                "convertGeometry": self.convert_geometry.isChecked(),
                "compareMatchingValues": self.compare_matching_values.isChecked(),
            }
        )
        try:
            self.config.save()
        except OSError as exc:
            self._log(f"Could not save merge-import config {self.config.path}: {exc}")

    @staticmethod
    def _optional_path(field: QLineEdit) -> Path | None:
        value = field.text().strip()
        return Path(value) if value else None

    def _client_paths_changed(self) -> None:
        if not self._loading_config:
            self._remember_table_selection()
        self._active_selection_merge = None
        self.analysis = None
        self.prepared = None
        self._applied = False
        self.source_python.setPlaceholderText("Auto-detect from the client ABI")
        self._syncing_table = True
        self.table.setRowCount(0)
        self._syncing_table = False
        self.summary.setText("Inputs changed. Analyze the clients again.")
        self._update_actions()

    def _runtime_changed(self) -> None:
        if self._loading_config:
            return
        self.prepared = None
        self._applied = False
        if self.analysis is not None:
            self.summary.setText(
                "Merge options changed. Stage and verify a new merge plan."
            )
        self._update_actions()

    def _geometry_changed(self) -> None:
        if self._loading_config:
            return
        self.prepared = None
        self._applied = False
        if self.analysis is not None:
            mode = "enabled" if self.convert_geometry.isChecked() else "disabled"
            self.summary.setText(
                f"GR2-to-CMF conversion {mode}. Stage and verify a new merge plan."
            )
        self._update_actions()

    def _migration_changed(self, enabled: bool) -> None:
        self.id_migrations.setEnabled(enabled)
        if self._loading_config:
            return
        self.prepared = None
        self._applied = False
        if self.analysis is not None:
            mode = "enabled" if enabled else "disabled"
            self.summary.setText(
                f"Conflicting-ID migration {mode}. Stage and verify a new merge plan."
            )
        self._update_actions()

    def _selection_changed(self, item: QTableWidgetItem) -> None:
        if self._syncing_table or item.column() != 0:
            return
        self._remember_table_selection()
        self.prepared = None
        self._applied = False
        self.summary.setText("Selection changed. Stage and verify a new merge plan.")
        self._update_actions()

    def _selected_tables(self) -> tuple[str, ...]:
        result: list[str] = []
        for row in range(self.table.rowCount()):
            use = self.table.item(row, 0)
            name = self.table.item(row, 1)
            if use and name and use.checkState() == Qt.Checked:
                result.append(name.text())
        return tuple(result)

    def _select_compatible(self, checked: bool) -> None:
        self._syncing_table = True
        try:
            for row in range(self.table.rowCount()):
                use = self.table.item(row, 0)
                if use and use.flags() & Qt.ItemIsUserCheckable:
                    use.setCheckState(Qt.Checked if checked else Qt.Unchecked)
        finally:
            self._syncing_table = False
        self._remember_table_selection()
        self.prepared = None
        self._applied = False
        self._update_actions()

    def _analyze(self) -> None:
        try:
            root, source = self._paths()
        except Exception as exc:
            QMessageBox.warning(self, "Clients required", str(exc))
            return
        self._save_config()
        self._start_operation(
            lambda _progress, _detail: self.backend.analyze(root, source),
            self._analysis_ready,
            "Analyzing client schemas…",
        )

    def _analysis_ready(self, analysis: MergeAnalysis) -> None:
        self.analysis = analysis
        self.prepared = None
        target = self.target_path.text().strip()
        source = self.source_path.text().strip()
        self._active_selection_merge = (target, source)
        selected_tables = self.config.selected_tables(target, source)
        self._display_reports(
            analysis.tables,
            select_compatible=True,
            selected_tables=selected_tables,
        )
        if analysis.source_style.startswith("Project Awakening"):
            self.source_python.setPlaceholderText(
                "Auto-detect the legacy source ABI (Python 2.7 for the example build)"
            )
        else:
            self.source_python.setPlaceholderText("Auto-detect from the client ABI")
        supported = analysis.root.compatibility == CompatibilityState.SUPPORTED
        summary = (
            f"Target build {analysis.root.build} · source "
            f"{analysis.source_style} build {analysis.source.build} · "
            f"{len(analysis.compatible_tables)} importable table(s) · "
            f"{analysis.resource_assets.importable_assets:,} cached source-only asset(s)."
        )
        if analysis.resource_assets.conflicting_assets:
            summary += (
                f" {analysis.resource_assets.conflicting_assets:,} asset path collision(s) "
                "will keep the target version."
            )
        if analysis.resource_assets.matching_filename_assets:
            summary += (
                f" {analysis.resource_assets.matching_filename_assets:,} source asset(s) "
                "will be skipped because their res:/ filename already exists in "
                "the target."
            )
        if analysis.resource_assets.duplicate_filename_assets:
            summary += (
                f" {analysis.resource_assets.duplicate_filename_assets:,} source asset(s) "
                "will be skipped because an earlier selected source asset has the "
                "same res:/ filename."
            )
        if analysis.resource_assets.duplicate_content_assets:
            summary += (
                f" {analysis.resource_assets.duplicate_content_assets:,} asset entries "
                "will be skipped because their resource/content filename hash "
                "already exists."
            )
        if analysis.localization.can_merge:
            summary += (
                f" {analysis.localization.added_entries:,} donor localization "
                f"entr{'y' if analysis.localization.added_entries == 1 else 'ies'} "
                f"will be merged across {analysis.localization.languages:,} "
                "target language(s), preserving existing target messages."
            )
        if analysis.code_archive.can_convert:
            summary += (
                f" The donor code.ccp has {analysis.code_archive.source_only_modules:,} "
                "donor-only Python 2 module(s) eligible for explicit glob selection; "
                f"{analysis.code_archive.colliding_modules:,} target module name(s) "
                "will remain target-wins."
            )
        elif analysis.code_archive.state not in {"not-analyzed", "unavailable"}:
            summary += f" Legacy code conversion: {analysis.code_archive.reason}."
        geometry_assets = analysis.resource_assets.convertible_geometry_assets
        if geometry_assets:
            summary += (
                f" {geometry_assets:,} imported GR2 mesh(es) will be converted to "
                "CMF and their imported object references rewritten during Stage 3 apply."
            )
        if not supported:
            summary += " The target build is read-only in the installed FSD profile."
        self.summary.setText(summary)
        self._log(summary)
        self._update_actions()

    def _prepare(self) -> None:
        try:
            root, source = self._paths()
            selected = self._selected_tables()
            migrate_conflicts = self.migrate_conflicting_ids.isChecked()
            migrations = (
                parse_fsd_id_migrations(self.id_migrations.text())
                if migrate_conflicts
                else {}
            )
            selected_folded = {name.casefold() for name in selected}
            unselected = sorted(set(migrations) - {"localization"} - selected_folded)
            if unselected:
                raise ValueError(
                    "Every FSD ID migration must name a selected table: "
                    + ", ".join(unselected)
                )
            asset_count = (
                self.analysis.resource_assets.importable_assets
                if self.analysis is not None
                else 0
            )
            localization_count = (
                self.analysis.localization.added_entries
                if self.analysis is not None
                else 0
            )
            code_modules = self.code_modules.text().strip()
            if (
                not selected
                and not asset_count
                and not localization_count
                and not code_modules
                and not migrations
            ):
                raise ValueError(
                    "Select at least one importable FSD table or choose clients "
                    "with cached source-only assets or donor-only localization, "
                    "or enter one or more donor-only legacy code module globs"
                )
        except Exception as exc:
            QMessageBox.warning(self, "Nothing selected", str(exc))
            return
        root_python = self._optional_path(self.target_python)
        source_python = self._optional_path(self.source_python)
        self._save_config()
        self._start_operation(
            lambda progress, detail: self.backend.prepare(
                root,
                source,
                selected,
                root_python=root_python,
                source_python=source_python,
                progress=progress,
                progress_detail=detail,
                convert_geometry=self.convert_geometry.isChecked(),
                migrate_conflicting_ids=migrate_conflicts,
                compare_matching_values=self.compare_matching_values.isChecked(),
                code_modules=code_modules,
                id_migrations=migrations,
            ),
            self._prepare_ready,
            "Verifying selected tables, assets, and legacy code modules…",
        )

    def _prepare_ready(self, prepared: PreparedClientMerge) -> None:
        self.prepared = prepared
        self._applied = False
        self._display_reports(tuple(prepared.report.tables), select_compatible=False)
        report = prepared.report
        migrated_rows = sum(item.migrated_rows for item in report.tables)
        migrated_messages = int(
            report.localization_merge.get("migratedEntries", 0)
        )
        code_report = report.geometry_conversion.get("codeArchiveConversion", {})
        converted_code = int(code_report.get("convertedModules", 0))
        if not prepared.can_apply:
            message = (
                "Verification completed, but the source has no records or cached assets "
                "absent from the target. Nothing can be applied."
            )
        else:
            message = (
                f"Verified {report.inserted_rows:,} source-only row(s) across "
                f"{report.merged_tables:,} table(s) and "
                f"migrated {migrated_rows:,} FSD row ID(s) plus "
                f"{migrated_messages:,} localization message ID(s), "
                f"planned {report.resource_assets.importable_assets:,} source-only "
                f"cached asset(s), and compiled {converted_code:,} donor-only "
                "Python module(s). Resource-cache copying, GR2-to-CMF conversion, "
                "BLACK/RED processing, and target-wins donor localization merging "
                "will run in Stage 3 when still deferred. Review the report or "
                "optionally inspect and edit imported FSD rows, then apply."
            )
        self.summary.setText(message)
        self._log(message)
        self._log(f"Report: {prepared.report_path}")
        self._update_actions()

    def _apply(self) -> None:
        if self.prepared is None or not self.prepared.can_apply:
            return
        answer = QMessageBox.question(
            self,
            "Apply verified client merge?",
            "This updates the selected target client's content-addressed FSD and "
            "resource-cache assets plus its indexes. Stage 3 will copy the planned "
            "cache assets, convert GR2 geometry to verified CMF, and process imported "
            "BLACK/RED references before committing the transaction. Donor-only "
            "localization message IDs will be compiled into the target language pickles; "
            "selected donor-only Python 2 modules already compiled and verified for the "
            "target Python 3 ABI will be appended without replacing target modules; "
            "existing target messages remain unchanged. Other existing logical asset "
            "paths keep their target version except the native SOF aggregate when required "
            "for imported definitions. "
            f"{int(self.prepared.report.manual_fsd_edits.get('editedRows', 0)):,} "
            "imported FSD row(s) contain verified manual edits. The exact baseline is "
            "retained for rollback. Close "
            "the game client before continuing.",
        )
        if answer != QMessageBox.Yes:
            return
        prepared = self.prepared
        self._start_operation(
            lambda progress, detail: self.backend.apply(
                prepared,
                progress=progress,
                progress_detail=detail,
            ),
            self._apply_ready,
            "Applying the verified merge transaction…",
        )

    def _apply_ready(self, state_path: Path) -> None:
        self._applied = True
        message = f"Merge applied. Installation state: {state_path}"
        self.summary.setText(message)
        self._log(message)
        self._refresh_owner()
        self._update_actions()

    def _rollback(self) -> None:
        answer = QMessageBox.question(
            self,
            "Roll back active client merge?",
            "Restore the exact baseline captured before the active generic merge? "
            "Rollback stops if any installed target has drifted.",
        )
        if answer != QMessageBox.Yes:
            return
        self._start_operation(
            lambda _progress, detail: self.backend.rollback(progress_detail=detail),
            lambda _result: self._rollback_ready(),
            "Rolling back the active generic merge…",
        )

    def _rollback_ready(self) -> None:
        self.prepared = None
        self._applied = False
        self.summary.setText("The active generic FSD merge was rolled back exactly.")
        self._log("Rollback complete.")
        self._refresh_owner()
        self._update_actions()

    def _display_reports(
        self,
        reports: tuple[TableMergeReport, ...],
        *,
        select_compatible: bool,
        selected_tables: tuple[str, ...] | None = None,
    ) -> None:
        selected_names = (
            {name.casefold() for name in selected_tables}
            if selected_tables is not None
            else None
        )
        self._syncing_table = True
        try:
            self.table.setRowCount(len(reports))
            for row, report in enumerate(reports):
                use = QTableWidgetItem()
                selectable = report.state in {
                    "compatible",
                    "convertible",
                    "merged",
                    "unchanged",
                }
                flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
                if selectable:
                    flags |= Qt.ItemIsUserCheckable
                use.setFlags(flags)
                use.setCheckState(
                    Qt.Checked
                    if selectable
                    and (
                        report.name.casefold() in selected_names
                        if selected_names is not None
                        else select_compatible or report.state == "merged"
                    )
                    else Qt.Unchecked
                )
                values = (
                    use,
                    QTableWidgetItem(report.name),
                    QTableWidgetItem(report.state),
                    QTableWidgetItem(
                        "—"
                        if report.root_rows is None
                        else (
                            f"{report.inserted_rows:,} / "
                            f"{report.source_only_rows:,}"
                        )
                    ),
                    QTableWidgetItem(
                        "—" if report.source_rows is None else f"{report.conflicting_rows:,}"
                    ),
                    QTableWidgetItem(report.reason),
                )
                for column, item in enumerate(values):
                    if column:
                        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                    self.table.setItem(row, column, item)
            self.table.resizeRowsToContents()
        finally:
            self._syncing_table = False

    def _launch_tool(self, key: str) -> None:
        launch = self.backend.tool(key)
        environment = QProcessEnvironment.systemEnvironment()
        target = self.target_path.text().strip()
        if target:
            environment.insert("EVEJS_CLIENT_PATH", target)
        process = QProcess(self)
        process.setProcessEnvironment(environment)
        command = launch.command(Path(target) if target else None)
        process.setProgram(command[0])
        process.setArguments(list(command[1:]))
        process.setWorkingDirectory(str(REPO_ROOT))
        started, process_id = process.startDetached()
        if not started:
            QMessageBox.critical(
                self,
                "Could not launch tool",
                f"{launch.label} could not be started from the shared Elysian environment.",
            )
            return
        self._log(f"Opened {launch.label} (process {process_id}) for {target or 'the configured target'}.")

    def _open_report(self) -> None:
        if self.prepared is None:
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.prepared.report_path)))

    def _inspect_fsd(self) -> None:
        if self.prepared is None or not self.prepared.reviewable_fsd_rows:
            return
        prepared = self.prepared
        self._start_operation(
            lambda progress, detail: self.backend.load_fsd_review(
                prepared,
                progress=progress,
                progress_detail=detail,
            ),
            lambda review: self._fsd_review_ready(prepared, review),
            "Loading exact imported rows from the verified staged FSD…",
        )

    def _fsd_review_ready(self, prepared: PreparedClientMerge, review: Any) -> None:
        if self.prepared is not prepared:
            return
        dialog = FsdReviewDialog(review, self)
        if dialog.exec() != QDialog.Accepted:
            return
        edits = dialog.edits()

        def save_review() -> None:
            if self.prepared is not prepared:
                return
            self._start_operation(
                lambda progress, detail: self.backend.revise_fsd_review(
                    prepared,
                    edits,
                    progress=progress,
                    progress_detail=detail,
                ),
                self._fsd_review_saved,
                "Recompiling and native-verifying manual FSD edits…",
            )

        # The review loader's success signal clears the active worker after this
        # callback returns. Queue the save so it starts against an idle window.
        QTimer.singleShot(0, save_review)

    def _fsd_review_saved(self, prepared: PreparedClientMerge) -> None:
        self.prepared = prepared
        edited = int(prepared.report.manual_fsd_edits.get("editedRows", 0))
        message = (
            f"Staged merge now contains {edited:,} manually edited imported FSD "
            "row(s); every affected table recompiled and passed its target native loader."
        )
        self.summary.setText(message)
        self._log(message)
        self._log(f"Updated report: {prepared.report_path}")
        self._update_actions()

    def _start_operation(
        self,
        callback: Callable[
            [Callable[[str], None], Callable[[str, int, int], None]],
            Any,
        ],
        on_success: Callable[[Any], None],
        label: str,
    ) -> None:
        if self.worker is not None:
            return
        self.statusBar().showMessage(label)
        self.process_label.setText(label)
        self.process_bar.setRange(0, 0)
        self.process_bar.setFormat(label)
        self.process_bar.show()
        self._log(label)
        worker = Operation(callback, self)
        self.worker = worker
        worker.progress.connect(self._log)
        worker.phase_progress.connect(self._phase_progress)
        worker.succeeded.connect(on_success)
        worker.succeeded.connect(lambda _result: self._operation_finished())
        worker.failed.connect(self._operation_failed)
        worker.finished.connect(worker.deleteLater)
        self._update_actions()
        worker.start()

    def _phase_progress(self, phase: str, current: int, total: int) -> None:
        self.process_label.setText(phase)
        self.process_bar.show()
        if total > 0:
            self.process_bar.setRange(0, total)
            self.process_bar.setValue(max(0, min(current, total)))
            self.process_bar.setFormat("%p%  (%v / %m)")
        else:
            self.process_bar.setRange(0, 0)
            self.process_bar.setFormat(phase)

    def _operation_finished(self) -> None:
        self.worker = None
        self.process_label.setText("Complete")
        self.process_bar.setRange(0, 1)
        self.process_bar.setValue(1)
        self.process_bar.setFormat("Complete")
        self.statusBar().showMessage("Ready", 5000)
        self._refresh_owner()
        self._update_actions()

    def _operation_failed(self, details: str) -> None:
        self.worker = None
        self.process_label.setText("Failed")
        self.process_bar.setRange(0, 1)
        self.process_bar.setValue(0)
        self.process_bar.setFormat("Failed")
        self._log(details)
        self.statusBar().showMessage("Operation failed. See Activity for details.")
        QMessageBox.critical(
            self,
            "Operation failed",
            "The operation did not change the target, or its transaction was rolled back. "
            "See Activity for the full diagnostic.",
        )
        self._refresh_owner()
        self._update_actions()

    def _refresh_owner(self) -> None:
        owner = self.backend.active_merge()
        if owner:
            self.owner_status.setText(
                "Active generic merge: "
                f"{html.escape(str(owner.get('projectId', 'unknown project')))}. "
                "Roll it back here before replacing the same layer."
            )
        else:
            self.owner_status.setText("No generic FSD merge currently owns the target.")

    def _update_actions(self) -> None:
        busy = self.worker is not None
        selected = bool(self._selected_tables())
        migration_enabled = self.migrate_conflicting_ids.isChecked()
        migration_text = migration_enabled and bool(self.id_migrations.text().strip())
        valid_migrations = False
        if migration_enabled:
            try:
                migrations = parse_fsd_id_migrations(self.id_migrations.text())
                selected_names = {
                    name.casefold() for name in self._selected_tables()
                }
                valid_migrations = bool(migrations) and not (
                    set(migrations) - {"localization"} - selected_names
                )
            except ValueError:
                pass
        target_writable = bool(
            self.analysis is not None
            and self.analysis.root.compatibility == CompatibilityState.SUPPORTED
        )
        self.analyze_button.setEnabled(not busy)
        self.select_all_button.setEnabled(not busy and self.analysis is not None)
        self.clear_button.setEnabled(not busy and self.analysis is not None)
        self.stage_button.setEnabled(
            not busy
            and self.analysis is not None
            and (not migration_text or valid_migrations)
            and (self.analysis.can_prepare or (target_writable and valid_migrations))
            and (
                selected
                or bool(self.analysis.resource_assets.importable_assets)
                or self.analysis.localization.can_merge
                or (
                    self.analysis.code_archive.can_convert
                    and bool(self.code_modules.text().strip())
                )
                or valid_migrations
            )
        )
        self.apply_button.setEnabled(
            not busy
            and not self._applied
            and self.prepared is not None
            and self.prepared.can_apply
        )
        self.inspect_fsd_button.setEnabled(
            not busy
            and not self._applied
            and self.prepared is not None
            and bool(getattr(self.prepared, "reviewable_fsd_rows", 0))
        )
        self.report_button.setEnabled(not busy and self.prepared is not None)
        self.rollback_button.setEnabled(not busy and self.backend.active_merge() is not None)

    def _log(self, message: str) -> None:
        self.activity.appendPlainText(str(message))

    def closeEvent(self, event: Any) -> None:
        if self.worker is not None:
            event.ignore()
            self.statusBar().showMessage("Wait for the active operation to finish before closing.")
            return
        self._save_config()
        super().closeEvent(event)


def run() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Elysian Merge & Import")
    app.setOrganizationName("Elysian")
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor("#090e1a"))
    palette.setColor(QPalette.WindowText, QColor("#e8eefc"))
    palette.setColor(QPalette.Base, QColor("#0c1423"))
    palette.setColor(QPalette.Text, QColor("#e8eefc"))
    palette.setColor(QPalette.ButtonText, QColor("#e8eefc"))
    palette.setColor(QPalette.Highlight, QColor("#5267c5"))
    palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    app.setPalette(palette)
    app.setStyleSheet(STYLESHEET)
    window = MergeImportWindow()
    window.show()
    return app.exec()
