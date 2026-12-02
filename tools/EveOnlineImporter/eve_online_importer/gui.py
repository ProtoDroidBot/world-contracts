"""Resource import UI. Startup does not read or extract the client's code archive."""

from __future__ import annotations

import json
import re
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QSplitter, QTableView, QTabWidget, QVBoxLayout, QWidget,
)

from elysian_fsd.ui.style import STYLESHEET as SUITE_STYLESHEET
from .type_browser import TypeFilter, TypeModel

STYLESHEET = SUITE_STYLESHEET + """
QPushButton#Primary:disabled {
    color: #626f88; background: #121a29; border-color: #242e42;
}
"""


def parse_type_ids(value: str) -> list[int]:
    """Accept pasted IDs separated by commas or whitespace, preserving order."""
    result: list[int] = []
    seen: set[int] = set()
    for token in re.split(r"[,\s]+", value.strip()):
        if not token:
            continue
        if not token.isascii() or not token.isdecimal() or not 0 < int(token) <= 0xFFFFFFFF:
            raise ValueError(f"Invalid type ID {token!r}; enter positive integer IDs separated by commas or spaces.")
        key = int(token)
        if key not in seen:
            seen.add(key)
            result.append(key)
    return result


def parse_stored_id_map(value: str) -> dict[int, int]:
    """Accept SOURCE:STORED pairs separated by commas or whitespace."""
    from .data import normalize_type_id_map

    result = {}
    for token in re.split(r"[,\s]+", value.strip()):
        if not token:
            continue
        parts = token.replace("=", ":").split(":")
        if len(parts) != 2 or any(not part.isascii() or not part.isdecimal() for part in parts):
            raise ValueError(f"Invalid stored ID mapping {token!r}; use SOURCE:STORED.")
        source, stored = map(int, parts)
        if source in result:
            raise ValueError(f"Source type ID {source} has more than one stored ID mapping.")
        result[source] = stored
    try:
        return normalize_type_id_map(result)
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc


def _json(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False, default=str)


@dataclass(frozen=True)
class Backend:
    discover_defaults: Callable[..., Any]
    scan_resources: Callable[..., Any]
    plan_import: Callable[..., Any]
    prepare_bundle: Callable[..., Any]
    apply_bundle: Callable[..., Any]
    rollback_bundle: Callable[..., Any]
    verify_bundle: Callable[..., Any]
    scan_types: Callable[..., Any] | None = None

    @classmethod
    def load(cls) -> "Backend":
        from .core import discover_defaults, plan_import, scan_resources
        from .deployment import apply_bundle, prepare_bundle, rollback_bundle, verify_bundle
        from .catalog import scan_types

        return cls(discover_defaults, scan_resources, plan_import, prepare_bundle,
                   apply_bundle, rollback_bundle, verify_bundle, scan_types)


class ResourceModel(QAbstractTableModel):
    selection_changed = Signal()
    headers = ("Import", "Resource", "Status", "Kind", "Size", "Source cache")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.rows: list[dict[str, Any]] = []
        self.selected: set[str] = set()

    def replace(self, rows: list[dict[str, Any]]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.selected.clear()
        self.endResetModel()
        self.selection_changed.emit()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole) -> Any:
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.headers[section]
        return None

    @staticmethod
    def selectable(row: dict[str, Any]) -> bool:
        return not row.get("blockedReason") and row.get("present", True)

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.NoItemFlags
        result = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() == 0 and self.selectable(self.rows[index.row()]):
            result |= Qt.ItemIsUserCheckable
        return result

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == Qt.CheckStateRole and index.column() == 0:
            return Qt.Checked if row["path"] in self.selected else Qt.Unchecked
        if role == Qt.ToolTipRole:
            return row.get("blockedReason") or ("Source file is absent from the local cache." if not row.get("present", True) else row["path"])
        if role == Qt.UserRole:
            return row
        if role == Qt.DisplayRole:
            size = int(row.get("size") or 0)
            return ("", row["path"], row.get("status", ""), row.get("extension", ""),
                    f"{size:,} B", "Available" if row.get("present", True) else "Missing")[index.column()]
        return None

    def setData(self, index: QModelIndex, value: Any, role: int = Qt.EditRole) -> bool:
        if not index.isValid() or index.column() != 0 or role != Qt.CheckStateRole:
            return False
        row = self.rows[index.row()]
        if not self.selectable(row):
            return False
        if value == Qt.Checked or value == Qt.Checked.value:
            self.selected.add(row["path"])
        else:
            self.selected.discard(row["path"])
        self.dataChanged.emit(index, index, [Qt.CheckStateRole])
        self.selection_changed.emit()
        return True

    def select_paths(self, paths: list[str], checked: bool = True) -> None:
        allowed = {row["path"] for row in self.rows if self.selectable(row)}
        if checked:
            self.selected.update(allowed.intersection(paths))
        else:
            self.selected.difference_update(paths)
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0), [Qt.CheckStateRole])
        self.selection_changed.emit()


class ResourceFilter(QSortFilterProxyModel):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.query = ""
        self.status = ""
        self.kind = ""

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:
        record = self.sourceModel().rows[row]
        return (self.query in record["path"].casefold()
                and (not self.status or self.status == record.get("status"))
                and (not self.kind or self.kind == record.get("extension")))

    def refresh(self) -> None:
        # invalidate() remains supported by the full supported Qt 6.8+ range.
        self.invalidate()


class Operation(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, callback: Callable[[], Any], parent: QWidget) -> None:
        super().__init__(parent)
        self.callback = callback

    def run(self) -> None:
        try:
            self.succeeded.emit(self.callback())
        except Exception:
            self.failed.emit(traceback.format_exc())


class ImporterWindow(QMainWindow):
    def __init__(self, backend: Backend | None = None) -> None:
        super().__init__()
        self.backend = backend or Backend.load()
        self.scan: dict[str, Any] | None = None
        self.type_scan: dict[str, Any] | None = None
        self._syncing_type_selection = False
        self._catalog_selection_before_load: set[int] = set()
        self.plan: dict[str, Any] | None = None
        self.plan_types: list[int] = []
        self.plan_type_id_map: dict[int, int] = {}
        self.bundle: Path | None = None
        self.bundle_manifest: dict[str, Any] = {}
        self.bundle_verified = False
        self.worker: Operation | None = None
        self.busy = False
        self.setWindowTitle("EVE Online Importer")
        self.resize(1320, 920)
        self._build_ui()
        try:
            source, target = self.backend.discover_defaults()
            self.source_path.setText(str(source or ""))
            self.target_path.setText(str(target or ""))
        except Exception as exc:
            self.log.appendPlainText(f"Choose the source and target client folders. {exc}")
        self._update_actions()

    def _build_ui(self) -> None:
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 20, 24, 18)
        title = QLabel("EVE Online Importer")
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        subtitle = QLabel("Select resources or item and ship types, review the plan, then stage an import bundle.")
        subtitle.setObjectName("PageSubtitle")
        layout.addWidget(subtitle)
        self.input_controls: list[QWidget] = []
        self.source_path = self._path_row(layout, "EVE Online source")
        self.target_path = self._path_row(layout, "Target client")
        self.source_path.textChanged.connect(self._paths_changed)
        self.target_path.textChanged.connect(self._paths_changed)
        scan_row = QHBoxLayout()
        self.type_scan_button = QPushButton("Load items / ships")
        self.type_scan_button.setObjectName("Primary")
        self.type_scan_button.clicked.connect(self._scan_types)
        scan_row.addWidget(self.type_scan_button)
        self.scan_button = QPushButton("Scan resource indexes")
        self.scan_button.clicked.connect(self._scan)
        scan_row.addWidget(self.scan_button)
        self.client_details = QLabel("Load the EVE Online item catalog, or scan resource files.")
        self.client_details.setWordWrap(True)
        self.client_details.setObjectName("Muted")
        scan_row.addWidget(self.client_details, 1)
        layout.addLayout(scan_row)

        type_row = QHBoxLayout()
        type_row.addWidget(QLabel("Item / ship type IDs"))
        self.type_ids = QLineEdit()
        self.type_ids.setMaxLength(2_000_000)
        self.type_ids.setPlaceholderText("Check items below, or enter type IDs such as 2078")
        self.type_ids.textChanged.connect(self._manual_types_changed)
        self.input_controls.append(self.type_ids)
        type_row.addWidget(self.type_ids, 1)
        layout.addLayout(type_row)
        hint = QLabel("Type IDs stage client static data, linked assets, and local Frontier server definitions. Compatibility is checked while staging.")
        hint.setObjectName("Muted")
        layout.addWidget(hint)

        stored_row = QHBoxLayout()
        stored_row.addWidget(QLabel("Stored ID remaps"))
        self.type_id_map = QLineEdit()
        self.type_id_map.setPlaceholderText("Optional SOURCE:STORED pairs, such as 2078:900000")
        self.type_id_map.setToolTip(
            "Each stored ID must be unused by both clients. All imported FSD and server references are rewritten and verified."
        )
        self.type_id_map.textChanged.connect(self._invalidate_plan)
        self.input_controls.append(self.type_id_map)
        stored_row.addWidget(self.type_id_map, 1)
        layout.addLayout(stored_row)

        self.browser_tabs = QTabWidget()
        self.browser_tabs.addTab(self._build_type_browser(), "Items / ships")
        resource_page = QWidget()
        resource_layout = QVBoxLayout(resource_page)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search indexed resource paths…")
        self.search.textChanged.connect(self._filter_changed)
        filters.addWidget(self.search, 1)
        self.status_filter = QComboBox()
        self.status_filter.addItem("All statuses", "")
        self.status_filter.currentIndexChanged.connect(self._filter_changed)
        filters.addWidget(self.status_filter)
        self.kind_filter = QComboBox()
        self.kind_filter.addItem("All file types", "")
        self.kind_filter.currentIndexChanged.connect(self._filter_changed)
        filters.addWidget(self.kind_filter)
        self.select_visible = QPushButton("Select visible")
        self.select_visible.clicked.connect(self._select_visible)
        filters.addWidget(self.select_visible)
        self.clear_selection = QPushButton("Clear selection")
        self.clear_selection.clicked.connect(lambda: self.model.select_paths(list(self.model.selected), False))
        filters.addWidget(self.clear_selection)
        resource_layout.addLayout(filters)

        splitter = QSplitter(Qt.Vertical)
        self.model = ResourceModel(self)
        self.model.selection_changed.connect(self._invalidate_plan)
        self.proxy = ResourceFilter(self)
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 68)
        self.table.setColumnWidth(2, 135)
        self.table.setColumnWidth(3, 90)
        self.table.setColumnWidth(4, 115)
        self.table.setColumnWidth(5, 120)
        self.table.selectionModel().currentRowChanged.connect(self._show_resource)
        resource_layout.addWidget(self.table)
        self.browser_tabs.addTab(resource_page, "Resource files")
        splitter.addWidget(self.browser_tabs)
        self.tabs = QTabWidget()
        self.review = QPlainTextEdit()
        self.review.setReadOnly(True)
        self.review.setPlaceholderText("The plan lists every requested change before a bundle is staged.")
        self.tabs.addTab(self.review, "Plan / bundle")
        self.resource_details = QPlainTextEdit()
        self.resource_details.setReadOnly(True)
        self.tabs.addTab(self.resource_details, "Resource details")
        self.type_details = QPlainTextEdit()
        self.type_details.setReadOnly(True)
        self.tabs.addTab(self.type_details, "Type details")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.document().setMaximumBlockCount(2000)
        self.tabs.addTab(self.log, "Activity")
        splitter.addWidget(self.tabs)
        splitter.setSizes([360, 220])
        layout.addWidget(splitter, 1)

        geometry_row = QHBoxLayout()
        self.convert_geometry = QCheckBox("Convert GR2 meshes to CMF")
        self.convert_geometry.setChecked(True)
        self.convert_geometry.setToolTip(
            "Run the local GR2-to-CMF converter during staging, update imported mesh references, "
            "and retain original GR2 files. Existing CMF files follow the selected conflict policy."
        )
        self.convert_geometry.toggled.connect(self._invalidate_plan)
        self.input_controls.append(self.convert_geometry)
        geometry_row.addWidget(self.convert_geometry)
        geometry_help = QLabel("Convert during staging; update imported references and keep original GR2 files.")
        geometry_help.setObjectName("Muted")
        geometry_help.setWordWrap(True)
        geometry_row.addWidget(geometry_help, 1)
        layout.addLayout(geometry_row)

        controls = QHBoxLayout()
        self.selection_label = QLabel("0 resources selected")
        controls.addWidget(self.selection_label, 1)
        controls.addWidget(QLabel("Conflicting resources"))
        self.conflict_policy = QComboBox()
        self.conflict_policy.addItem("Keep target files", "keep-target")
        self.conflict_policy.addItem("Use source files", "replace")
        self.conflict_policy.addItem("Stop on conflicts", "error")
        self.conflict_policy.currentIndexChanged.connect(self._invalidate_plan)
        self.input_controls.append(self.conflict_policy)
        controls.addWidget(self.conflict_policy)
        self.plan_button = QPushButton("1  Build plan")
        self.plan_button.clicked.connect(self._plan)
        controls.addWidget(self.plan_button)
        self.stage_button = QPushButton("2  Stage bundle…")
        self.stage_button.clicked.connect(self._stage)
        self.stage_button.setObjectName("Primary")
        controls.addWidget(self.stage_button)
        layout.addLayout(controls)

        bundle_row = QHBoxLayout()
        self.bundle_label = QLabel("No staged bundle selected")
        self.bundle_label.setWordWrap(True)
        self.bundle_label.setObjectName("Muted")
        bundle_row.addWidget(self.bundle_label, 1)
        self.open_button = QPushButton("Open bundle…")
        self.open_button.clicked.connect(self._open_bundle)
        bundle_row.addWidget(self.open_button)
        self.verify_button = QPushButton("Verify staged")
        self.verify_button.clicked.connect(self._verify)
        bundle_row.addWidget(self.verify_button)
        self.apply_button = QPushButton("3  Apply bundle")
        self.apply_button.clicked.connect(self._apply)
        bundle_row.addWidget(self.apply_button)
        self.rollback_button = QPushButton("Rollback")
        self.rollback_button.clicked.connect(self._rollback)
        bundle_row.addWidget(self.rollback_button)
        layout.addLayout(bundle_row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.setCentralWidget(body)
        self.statusBar().showMessage("Ready")

    def _build_type_browser(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        filters = QHBoxLayout()
        self.type_search = QLineEdit()
        self.type_search.setPlaceholderText("Search names, type IDs, or groups…")
        self.type_search.textChanged.connect(self._type_filter_changed)
        filters.addWidget(self.type_search, 1)
        self.type_status_filter = QComboBox()
        self.type_status_filter.addItem("Not in Frontier", "source-only")
        self.type_status_filter.addItem("All source types", "all")
        self.type_status_filter.addItem("Already in Frontier", "existing")
        self.type_status_filter.currentIndexChanged.connect(self._type_filter_changed)
        filters.addWidget(self.type_status_filter)
        self.type_category_filter = QComboBox()
        self.type_category_filter.addItem("All categories", None)
        self.type_category_filter.currentIndexChanged.connect(self._type_filter_changed)
        filters.addWidget(self.type_category_filter)
        self.type_published_filter = QComboBox()
        self.type_published_filter.addItem("Published + unpublished", None)
        self.type_published_filter.addItem("Published", True)
        self.type_published_filter.addItem("Unpublished", False)
        self.type_published_filter.currentIndexChanged.connect(self._type_filter_changed)
        filters.addWidget(self.type_published_filter)
        layout.addLayout(filters)
        self.type_model = TypeModel(self)
        self.type_model.selection_changed.connect(self._type_selection_changed)
        self.type_proxy = TypeFilter(self)
        self.type_proxy.setSourceModel(self.type_model)
        self.type_table = QTableView()
        self.type_table.setModel(self.type_proxy)
        self.type_table.setSelectionBehavior(QTableView.SelectRows)
        self.type_table.setAlternatingRowColors(True)
        self.type_table.setWordWrap(False)
        self.type_table.setSortingEnabled(True)
        self.type_table.verticalHeader().setVisible(False)
        self.type_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        for column, width in enumerate((65, 90, 250, 205, 150, 135, 90)):
            self.type_table.setColumnWidth(column, width)
        self.type_table.sortByColumn(2, Qt.AscendingOrder)
        self.type_table.selectionModel().currentRowChanged.connect(self._show_type)
        layout.addWidget(self.type_table, 1)
        bottom = QHBoxLayout()
        self.type_count_label = QLabel("Click Load items / ships to list EVE Online types.")
        bottom.addWidget(self.type_count_label, 1)
        self.type_select_visible = QPushButton("Select visible types")
        self.type_select_visible.clicked.connect(self._select_visible_types)
        bottom.addWidget(self.type_select_visible)
        self.type_clear_selection = QPushButton("Clear type selection")
        self.type_clear_selection.clicked.connect(lambda: self.type_ids.clear())
        bottom.addWidget(self.type_clear_selection)
        layout.addLayout(bottom)
        return page

    def _path_row(self, layout: QVBoxLayout, caption: str) -> QLineEdit:
        row = QHBoxLayout()
        label = QLabel(caption)
        label.setMinimumWidth(135)
        row.addWidget(label)
        entry = QLineEdit()
        row.addWidget(entry, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(lambda: self._browse(entry, caption))
        row.addWidget(browse)
        self.input_controls.extend([entry, browse])
        layout.addLayout(row)
        return entry

    def _browse(self, entry: QLineEdit, caption: str) -> None:
        value = QFileDialog.getExistingDirectory(self, caption, entry.text())
        if value:
            entry.setText(value)

    def _paths_changed(self) -> None:
        self.scan = None
        self.type_scan = None
        self._catalog_selection_before_load.clear()
        self._syncing_type_selection = True
        try:
            self.type_model.replace([])
            self.type_ids.clear()
            self.type_id_map.clear()
        finally:
            self._syncing_type_selection = False
        self.model.replace([])
        self.client_details.setText("Client folders changed. Load items / ships or scan resource indexes to continue.")
        self._invalidate_plan()

    def _manual_types_changed(self) -> None:
        if self._syncing_type_selection:
            return
        try:
            ids = parse_type_ids(self.type_ids.text())
        except ValueError:
            self._invalidate_plan()
            return
        self._syncing_type_selection = True
        try:
            self.type_model.set_selection(ids)
        finally:
            self._syncing_type_selection = False
        self._invalidate_plan()

    def _type_selection_changed(self) -> None:
        if self._syncing_type_selection:
            return
        try:
            manual = parse_type_ids(self.type_ids.text())
        except ValueError:
            self._invalidate_plan()
            return
        ids = [key for key in manual if key not in self.type_model.selectable_ids]
        ids.extend(sorted(self.type_model.selected))
        self._syncing_type_selection = True
        try:
            self.type_ids.setText(", ".join(map(str, ids)))
        finally:
            self._syncing_type_selection = False
        self._invalidate_plan()

    def _invalidate_plan(self) -> None:
        if self.plan is not None:
            self.statusBar().showMessage("Import selection changed. Build a new plan before staging.")
        self.plan = None
        self.plan_types = []
        self.plan_type_id_map = {}
        self._update_actions()

    def _update_actions(self) -> None:
        selected = len(self.model.selected)
        self.selection_label.setText(f"{selected:,} resources selected · {self.proxy.rowCount():,} visible")
        enabled = not self.busy
        for control in self.input_controls:
            control.setEnabled(enabled)
        self.table.setEnabled(enabled)
        self.type_table.setEnabled(enabled and self.type_scan is not None)
        self.select_visible.setEnabled(enabled and self.scan is not None)
        self.clear_selection.setEnabled(enabled and bool(selected))
        self.scan_button.setEnabled(enabled and bool(self.source_path.text().strip()) and bool(self.target_path.text().strip()))
        self.type_scan_button.setEnabled(self.scan_button.isEnabled())
        try:
            types = parse_type_ids(self.type_ids.text())
            mappings = parse_stored_id_map(self.type_id_map.text())
            valid = set(mappings) <= set(types)
        except ValueError:
            types, mappings, valid = [], {}, False
        self.selection_label.setText(f"{len(types):,} types · {selected:,} resources selected")
        if self.type_scan is not None:
            self.type_count_label.setText(f"{self.type_proxy.rowCount():,} visible · {len(self.type_model.selectable_ids):,} not in Frontier · {len(self.type_model.rows):,} source types")
        else:
            self.type_count_label.setText("Click Load items / ships to list EVE Online types.")
        self.type_select_visible.setEnabled(enabled and self.type_scan is not None and self.type_proxy.rowCount() > 0)
        self.type_clear_selection.setEnabled(enabled and bool(types or self.type_model.selected))
        stale_types = self.type_scan is None and bool(self._catalog_selection_before_load.intersection(types))
        self.plan_button.setEnabled(enabled and (self.scan is not None or self.type_scan is not None)
                                    and valid and not stale_types and bool(selected or types))
        self.stage_button.setEnabled(enabled and self.plan is not None and not self.plan.get("blockers"))
        self.open_button.setEnabled(enabled)
        for button in (self.apply_button, self.rollback_button, self.verify_button):
            button.setEnabled(enabled and self.bundle is not None)
        self.apply_button.setEnabled(enabled and self.bundle is not None and self.bundle_verified)
        self.progress.setVisible(self.busy)

    def _run(self, title: str, action: Callable[[], Any], done: Callable[[Any], None]) -> None:
        if self.busy:
            return
        self.busy = True
        self._update_actions()
        self.statusBar().showMessage(title)
        self.log.appendPlainText(title)
        worker = Operation(action, self)
        self.worker = worker
        worker.succeeded.connect(done)
        worker.failed.connect(self._failed)
        worker.finished.connect(self._finished)
        worker.start()

    def _finished(self) -> None:
        self.busy = False
        if self.worker is not None:
            self.worker.deleteLater()
        self.worker = None
        self._update_actions()

    def _failed(self, detail: str) -> None:
        self.log.appendPlainText(detail)
        self.tabs.setCurrentWidget(self.log)
        self.statusBar().showMessage("Operation failed; see Activity for details.")
        QMessageBox.warning(self, "Import operation failed", detail.strip().splitlines()[-1])

    def _inputs(self) -> tuple[Path, Path, list[str], str]:
        return (Path(self.source_path.text().strip()), Path(self.target_path.text().strip()),
                sorted(self.model.selected), self.conflict_policy.currentData())

    def _scan(self) -> None:
        source, target, _, _ = self._inputs()
        self.scan = None
        self.model.replace([])
        self._run("Scanning resource indexes…", lambda: self.backend.scan_resources(source, target), self._scan_ready)

    def _scan_types(self) -> None:
        source, target, _, _ = self._inputs()
        self._catalog_selection_before_load.update(self.type_model.selected)
        self.type_scan = None
        self._syncing_type_selection = True
        try:
            self.type_model.replace([])
        finally:
            self._syncing_type_selection = False
        self._invalidate_plan()
        self.browser_tabs.setCurrentIndex(0)
        def load():
            if self.backend.scan_types is None:
                raise RuntimeError("The item catalog reader is unavailable. Restart the importer.")
            return self.backend.scan_types(source, target)
        self._run("Loading EVE Online item and ship types…", load, self._types_ready)

    def _types_ready(self, result: dict[str, Any]) -> None:
        self.type_scan = result
        previous = self._catalog_selection_before_load | self.type_model.selected
        self._catalog_selection_before_load.clear()
        self._syncing_type_selection = True
        try:
            self.type_model.replace(result.get("types", []))
            try:
                ids = parse_type_ids(self.type_ids.text())
            except ValueError:
                pass
            else:
                removed = previous - self.type_model.selectable_ids
                self.type_ids.setText(", ".join(str(key) for key in ids if key not in removed))
        finally:
            self._syncing_type_selection = False
        self._manual_types_changed()
        current = self.type_category_filter.currentData()
        categories = {row["categoryID"]: row.get("categoryName") for row in self.type_model.rows if row.get("categoryID") is not None}
        self.type_category_filter.blockSignals(True)
        self.type_category_filter.clear()
        self.type_category_filter.addItem("All categories", None)
        for key in sorted(categories):
            self.type_category_filter.addItem(f"{categories[key]} ({key})" if categories[key] else f"Category {key}", key)
        self.type_category_filter.setCurrentIndex(max(0, self.type_category_filter.findData(current)))
        self.type_category_filter.blockSignals(False)
        self._type_filter_changed()
        self.client_details.setText(self._client_label("Source", result.get("source", {})) + "\n" + self._client_label("Target", result.get("target", {})))
        self.log.appendPlainText(_json({key: value for key, value in result.items() if key != "types"}))
        self.browser_tabs.setCurrentIndex(0)
        self.statusBar().showMessage(f"Loaded {len(self.type_model.rows):,} source types; {len(self.type_model.selectable_ids):,} are not in Frontier. Compatibility is checked during staging.")
        self._update_actions()

    def _scan_ready(self, result: dict[str, Any]) -> None:
        self.scan = result
        self.model.replace(result.get("resources", []))
        for combo, field, label in ((self.status_filter, "status", "All statuses"), (self.kind_filter, "extension", "All file types")):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(label, "")
            for value in sorted({str(row.get(field) or "") for row in self.model.rows} - {""}):
                combo.addItem(value, value)
            combo.blockSignals(False)
        self._filter_changed()
        self.client_details.setText(self._client_label("Source", result.get("source", {})) + "\n" + self._client_label("Target", result.get("target", {})))
        self.log.appendPlainText(_json({key: value for key, value in result.items() if key != "resources"}))
        self.statusBar().showMessage(f"Scanned {len(self.model.rows):,} resources.")
        self.browser_tabs.setCurrentIndex(1)
        self._update_actions()

    def _type_filter_changed(self) -> None:
        self.type_proxy.query = self.type_search.text().strip().casefold()
        self.type_proxy.status = self.type_status_filter.currentData()
        self.type_proxy.category_id = self.type_category_filter.currentData()
        self.type_proxy.published = self.type_published_filter.currentData()
        self.type_proxy.refresh()
        self._update_actions()

    def _select_visible_types(self) -> None:
        self.type_model.select_ids([self.type_proxy.index(row, 0).data(Qt.UserRole)["typeID"] for row in range(self.type_proxy.rowCount())])

    def _show_type(self, current: QModelIndex, previous: QModelIndex) -> None:
        if current.isValid():
            self.type_details.setPlainText(_json(current.data(Qt.UserRole)))

    @staticmethod
    def _client_label(label: str, client: dict[str, Any]) -> str:
        build = client.get("build", client.get("buildNumber", "unknown"))
        product = client.get("appName", client.get("app_name", client.get("product", "client")))
        runtime = client.get("runtime", client.get("pythonVersion", client.get("python", "unknown")))
        if isinstance(runtime, dict):
            version = runtime.get("version", runtime.get("pythonVersion", "unknown"))
            runtime = ".".join(map(str, version)) if isinstance(version, (tuple, list)) else str(version)
        elif isinstance(runtime, (tuple, list)):
            runtime = ".".join(map(str, runtime))
        runtime_label = str(runtime) if str(runtime).casefold().startswith(("python", "cpython")) else f"Python {runtime}"
        return f"{label}: {product} · build {build} · {runtime_label}"

    def _filter_changed(self) -> None:
        self.proxy.query = self.search.text().strip().casefold()
        self.proxy.status = self.status_filter.currentData() or ""
        self.proxy.kind = self.kind_filter.currentData() or ""
        self.proxy.refresh()
        self._update_actions()

    def _select_visible(self) -> None:
        self.model.select_paths([self.proxy.index(row, 0).data(Qt.UserRole)["path"] for row in range(self.proxy.rowCount())])

    def _show_resource(self, current: QModelIndex, previous: QModelIndex) -> None:
        if current.isValid():
            self.resource_details.setPlainText(_json(current.data(Qt.UserRole)))

    def _plan(self) -> None:
        source, target, resources, policy = self._inputs()
        try:
            types = parse_type_ids(self.type_ids.text())
            mappings = parse_stored_id_map(self.type_id_map.text())
            if not set(mappings) <= set(types):
                raise ValueError("Every stored ID mapping must name a selected source type ID.")
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid type IDs", str(exc))
            return
        options = {"conflict_policy": policy, "type_ids": types}
        if mappings:
            options["type_id_map"] = mappings
        self._run("Building import plan…", lambda: self.backend.plan_import(
            source, target, resources, **options),
            lambda result: self._plan_ready(result, types, mappings))

    def _plan_ready(self, result: dict[str, Any], types: list[int],
                    type_id_map: dict[int, int] | None = None) -> None:
        self.plan = {**result, "geometryConversion": {
            "enabled": self.convert_geometry.isChecked(),
            "status": ("GR2 meshes will be converted to CMF and imported references updated during staging."
                       if self.convert_geometry.isChecked() else "CMF conversion disabled; GR2 references will be retained."),
        }}
        self.plan_types = types
        self.plan_type_id_map = dict(type_id_map or {})
        review = dict(self.plan)
        if types:
            review["typeConversion"] = {"typeIDs": types,
                "storedIDs": {str(key): value for key, value in self.plan_type_id_map.items()},
                "status": "Requested; native compatibility and linked resources will be checked during staging."}
        self.review.setPlainText(_json(review))
        self.tabs.setCurrentWidget(self.review)
        self.statusBar().showMessage("Plan contains blockers; resolve them before staging." if result.get("blockers") else "Plan ready. Review the changes, then stage a bundle.")
        self._update_actions()

    def _stage(self) -> None:
        if self.plan is None or self.plan.get("blockers"):
            return
        bundle_root = Path(__file__).resolve().parents[1] / "bundles"
        bundle_root.mkdir(parents=True, exist_ok=True)
        selected = QFileDialog.getExistingDirectory(self, "Choose an empty folder for the staged bundle", str(bundle_root))
        if not selected:
            return
        destination = Path(selected)
        source, target, resources, policy = self._inputs()
        types = list(self.plan_types)
        mappings = dict(self.plan_type_id_map)
        convert_geometry = self.plan["geometryConversion"]["enabled"]
        options = {"conflict_policy": policy, "type_ids": types,
                   "convert_geometry": convert_geometry}
        if mappings:
            options["type_id_map"] = mappings
        self._run("Staging resources and requested type conversions…",
                  lambda: self.backend.prepare_bundle(source, target, resources, destination, **options),
                  lambda result: self._bundle_ready(destination, result))

    def _bundle_ready(self, path: Path, result: dict[str, Any]) -> None:
        self.bundle = path
        self.bundle_manifest = result
        self.bundle_verified = result.get("verification", result).get("passed", True)
        self.bundle_label.setText(f"Bundle: {path}")
        notes = result.get("warnings", [])
        summary = self._bundle_summary(result)
        if notes:
            summary += "\n\nConversion notes\n" + "\n".join(f"• {note}" for note in notes)
        self.review.setPlainText(summary + "\n\nFull manifest\n" + _json(result))
        self.tabs.setCurrentWidget(self.review)
        self.statusBar().showMessage("Bundle ready. Review the staged changes before applying." if self.bundle_verified else "Bundle verification failed. See the reported failures.")
        self._update_actions()

    @staticmethod
    def _bundle_summary(manifest: dict[str, Any]) -> str:
        artifacts = manifest.get("artifacts", [])
        client = sum(row.get("scope", "client") == "client" for row in artifacts)
        server = sum(row.get("scope") == "server" for row in artifacts)
        runtime = [row.get("targetRelative", "") for row in artifacts if row.get("scope") == "server-runtime"]
        lines = [f"Client: {manifest.get('target', {}).get('clientRoot', 'recorded in manifest')}", f"Client files: {client:,}"]
        if manifest.get("serverRoot"):
            lines.extend([f"Server data: {manifest['serverRoot']}", f"Server documents: {server:,}"])
        if runtime:
            lines.append("Server runtime adapter: " + ", ".join(runtime))
        geometry = manifest.get("geometryConversion")
        if isinstance(geometry, dict):
            mode = "enabled" if geometry.get("enabled") else "disabled"
            lines.extend([f"GR2 to CMF conversion: {mode}",
                          f"Mesh resources processed: {len(geometry.get('conversions', [])):,}"])
        return "\n".join(lines)

    def _inspect_bundle(self, path: Path) -> dict[str, Any]:
        report = self.backend.verify_bundle(path)
        manifest = json.loads((path / "manifest.json").read_text("utf-8"))
        return {**manifest, "verification": report, "bundlePath": str(path)}

    def _open_bundle(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "Open an import bundle")
        if selected:
            path = Path(selected)
            self._run("Verifying import bundle…", lambda: self._inspect_bundle(path),
                      lambda result: self._bundle_ready(path, result))

    def _verify(self) -> None:
        if self.bundle:
            path = self.bundle
            self._run("Verifying import bundle…", lambda: self.backend.verify_bundle(path), self._operation_ready)

    def _apply(self) -> None:
        if self.bundle is None:
            return
        path = self.bundle
        count = len(self.bundle_manifest.get("artifacts", []))
        summary = self._bundle_summary(self.bundle_manifest)
        answer = QMessageBox.question(self, "Apply staged import", f"Apply {count:,} staged files?\n\n{summary}\n\nBundle: {path}\n\nClose the target client and local server first. Existing files will be backed up for rollback.", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            self._run("Applying staged bundle…", lambda: self.backend.apply_bundle(path), self._mutation_ready)

    def _rollback(self) -> None:
        if self.bundle is None:
            return
        path = self.bundle
        answer = QMessageBox.question(self, "Rollback import", f"Restore the client and server files backed up when this bundle was applied?\n\n{path}\n\nClose the target client and local server first.", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            self._run("Rolling back import…", lambda: self.backend.rollback_bundle(path), self._mutation_ready)

    def _mutation_ready(self, result: dict[str, Any]) -> None:
        self._paths_changed()
        self.client_details.setText("The target client files changed. Scan the indexes again before preparing another import.")
        self._operation_ready(result)

    def _operation_ready(self, result: dict[str, Any]) -> None:
        if "passed" in result:
            self.bundle_verified = bool(result["passed"])
        self.review.setPlainText(_json(result))
        self.log.appendPlainText(_json(result))
        self.tabs.setCurrentWidget(self.review)
        self.statusBar().showMessage("Verification failed. See the result for details." if result.get("passed") is False else "Operation completed. See the result for details.")
        self._update_actions()

    def closeEvent(self, event: Any) -> None:
        if self.busy:
            event.ignore()
            self.statusBar().showMessage("Wait for the active file operation to finish before closing.")
        else:
            super().closeEvent(event)


def main(argv: list[str] | None = None) -> int:
    app = QApplication.instance() or QApplication(argv or sys.argv)
    app.setApplicationName("EVE Online Importer")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    window = ImporterWindow()
    window.show()
    return app.exec()
