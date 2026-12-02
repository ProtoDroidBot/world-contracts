from __future__ import annotations

import copy
import json
import sys
import tempfile
import traceback
import uuid
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QSortFilterProxyModel, Qt, QThread, Signal
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..compiler import FsdCompiler
from ..binary import describe_binary
from ..deployment import (
    apply_prepared_fsd_bundle,
    prepare_fsd_bundle,
    rollback_active_fsd_bundle,
)
from ..discovery import discover_build_profile
from ..documents import DocumentLoader
from ..encoder_verification import EncoderVerifier
from ..hashing import stable_value_hash
from ..localization import NameIdResolver
from ..models import (
    BuildProfile,
    CompiledResource,
    FsdDocument,
    FsdSchema,
    VerificationState,
)
from ..native_loader import NativeLoaderHost
from ..paths import RUNTIME_ROOT, default_client_root
from ..project import FsdProject, save_project
from ..reference_cleanup import (
    apply_linked_reference_cleanup,
    inspect_invalid_linked_references,
    supports_linked_reference_cleanup,
)
from ..schema import validate_value
from .style import STYLESHEET


SORT_ROLE = Qt.UserRole + 1


def _sort_key(value: Any) -> tuple[int, Any, Any]:
    """Return a total, display-friendly ordering without stringifying numbers."""
    if isinstance(value, bool):
        return (0, int(value), "")
    if isinstance(value, (int, float)):
        return (1, value, "")
    if isinstance(value, str):
        stripped = value.strip()
        if stripped and stripped.lstrip("+-").isdigit():
            return (1, int(stripped), stripped)
        return (2, value.casefold(), value)
    if value is None:
        return (4, "", "")
    text = _brief(value)
    return (3, text.casefold(), text)


class TypedSortFilterProxyModel(QSortFilterProxyModel):
    """Sort model values by their underlying type rather than display text."""

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:  # noqa: N802
        return _sort_key(left.data(SORT_ROLE)) < _sort_key(right.data(SORT_ROLE))


def _bind_confirmed_filter(
    editor: QLineEdit, proxy: QSortFilterProxyModel
) -> None:
    """Apply an expensive proxy filter only after the user presses Enter."""
    editor.returnPressed.connect(
        lambda: proxy.setFilterFixedString(editor.text())
    )


def _label(text: str, object_name: str = "") -> QLabel:
    widget = QLabel(text)
    if object_name:
        widget.setObjectName(object_name)
    return widget


def _card(status: str = "") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("Card")
    if status:
        frame.setProperty("status", status)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 16, 18, 16)
    return frame, layout


class TableProfileModel(QAbstractTableModel):
    columns = ("Table", "Rows", "Loader", "Schema", "Verification", "Writable")

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[Any] = []

    def set_profile(self, profile: BuildProfile | None) -> None:
        self.beginResetModel()
        self.rows = (
            sorted(profile.tables.values(), key=lambda item: item.name.casefold())
            if profile
            else []
        )
        self.endResetModel()

    def rowCount(self, _parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return len(self.rows)

    def columnCount(self, _parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return len(self.columns)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):  # noqa: N802
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.columns[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        table = self.rows[index.row()]
        raw_values = (
            table.name,
            table.row_count,
            table.loader_module,
            table.schema_fingerprint,
            table.verification_state.value,
            table.writable,
        )
        if role == Qt.DisplayRole:
            values = (
                table.name,
                "—" if table.row_count is None else f"{table.row_count:,}",
                table.loader_module or "Missing",
                table.schema_fingerprint[:12] + "…",
                table.verification_state.value.replace("-", " ").title(),
                "Yes" if table.writable else "No",
            )
            return values[index.column()]
        if role == SORT_ROLE:
            return raw_values[index.column()]
        if role == Qt.ForegroundRole:
            if index.column() == 4:
                if table.verification_state == VerificationState.LOAD_FAILED:
                    return QColor("#ff8fa9")
                if table.verification_state != VerificationState.UNCHECKED:
                    return QColor("#69deb4")
            if index.column() == 5:
                return QColor("#69deb4" if table.writable else "#f2c568")
        if role == Qt.UserRole:
            return table.name
        return None


class RecordModel(QAbstractTableModel):
    def __init__(self, name_resolver: NameIdResolver | None = None) -> None:
        super().__init__()
        self.document: FsdDocument | None = None
        self.name_resolver = name_resolver
        self.keys: list[Any] = []
        self.fields: list[str] = []
        self.columns: list[tuple[str, str, bool]] = []

    def set_name_resolver(self, resolver: NameIdResolver | None) -> None:
        self.beginResetModel()
        self.name_resolver = resolver
        self._rebuild_columns()
        self.endResetModel()

    def _rebuild_columns(self) -> None:
        self.columns = []
        for field in self.fields:
            self.columns.append((field, field, False))
            if self.name_resolver and _is_name_id_field(field):
                self.columns.append(
                    (
                        f"{field} ({self.name_resolver.language})",
                        field,
                        True,
                    )
                )

    def set_document(self, document: FsdDocument | None) -> None:
        self.beginResetModel()
        self.document = document
        records = document.records if document else {}
        if document and document.schema.metadata.get("singletonObjectRoot"):
            self.keys = [None]
            self.fields = list(records) if isinstance(records, dict) else ["Value"]
        elif isinstance(records, dict):
            self.keys = list(records)
            field_names: set[str] = set()
            for key in self.keys[:1000]:
                value = records[key]
                if isinstance(value, dict):
                    field_names.update(value)
            preferred = [
                "typeID",
                "name",
                "nameID",
                "typeNameID",
                "displayNameID",
                "description",
                "groupID",
                "iconID",
            ]
            self.fields = [name for name in preferred if name in field_names]
            self.fields.extend(
                sorted(
                    name
                    for name in field_names - set(self.fields)
                    if _is_name_id_field(name)
                )
            )
            self.fields.extend(sorted(field_names - set(self.fields))[:8])
        else:
            self.keys = list(range(len(records))) if isinstance(records, list) else []
            self.fields = ["Value"]
        self._rebuild_columns()
        self.endResetModel()

    def rowCount(self, _parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return len(self.keys)

    def columnCount(self, _parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 1 + len(self.columns)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):  # noqa: N802
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return "Key" if section == 0 else self.columns[section - 1][0]
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or not self.document:
            return None
        key = self.keys[index.row()]
        if role == Qt.UserRole:
            return key
        if index.column() == 0:
            value = "root" if key is None else key
            resolved = None
        else:
            _header, field, show_resolved = self.columns[index.column() - 1]
            record = (
                self.document.records
                if key is None
                else self.document.records[key]
            )
            if self.fields == ["Value"]:
                value = record
            elif isinstance(record, dict):
                value = record.get(field)
            else:
                value = record
            resolved = (
                self.name_resolver.resolve(value)
                if self.name_resolver and _is_name_id_field(field)
                else None
            )
            if show_resolved:
                value = resolved
        if role == SORT_ROLE:
            return value
        if role == Qt.DisplayRole:
            return _brief(value)
        if role == Qt.ToolTipRole and resolved:
            return resolved
        return None


def _brief(value: Any, limit: int = 100) -> str:
    if value is None:
        return "—"
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    else:
        text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _is_name_id_field(field: str) -> bool:
    normalized = field.replace("_", "").replace("-", "").casefold()
    return normalized.endswith("nameid")


class VerifyWorker(QObject):
    progress = Signal(int, int, object)
    complete = Signal()

    def __init__(self, profile: BuildProfile, names: list[str]) -> None:
        super().__init__()
        self.profile = profile
        self.names = names

    def run(self) -> None:
        compiler = FsdCompiler(self.profile)
        verifier = EncoderVerifier(self.profile, compiler)
        for index, name in enumerate(self.names, 1):
            report = verifier.verify(name)
            self.progress.emit(index, len(self.names), report)
        self.complete.emit()


class CompileWorker(QObject):
    succeeded = Signal(object, object)
    failed = Signal(str)

    def __init__(
        self,
        profile: BuildProfile,
        document: FsdDocument,
        *,
        verify: bool,
        compiled: CompiledResource | None = None,
    ) -> None:
        super().__init__()
        self.profile = profile
        self.document = document
        self.verify = verify
        self.compiled = compiled

    def run(self) -> None:
        try:
            compiled = self.compiled or FsdCompiler(self.profile).compile(
                self.document
            )
            report = None
            if self.verify:
                with tempfile.TemporaryDirectory(
                    prefix="elysian-fsd-preview-"
                ) as temporary:
                    path = (
                        Path(temporary)
                        / f"{compiled.table_name}.fsdbinary"
                    )
                    path.write_bytes(compiled.payload)
                    report = NativeLoaderHost(self.profile).verify_table(
                        compiled.table_name,
                        resource_path=path,
                        persist=False,
                    )
                if not report.success:
                    raise RuntimeError(
                        report.error or "Native loader rejected the result"
                    )
            self.succeeded.emit(compiled, report)
        except Exception as exc:
            self.failed.emit(str(exc))


class WorkbenchWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.profile: BuildProfile | None = None
        self.document: FsdDocument | None = None
        self.current_key: Any = None
        self.current_is_root = False
        self.thread: QThread | None = None
        self.worker: VerifyWorker | None = None
        self.compile_thread: QThread | None = None
        self.compile_worker: CompileWorker | None = None
        self.compiled_cache: CompiledResource | None = None
        self.compiled_cache_verified = False
        self.compile_action: tuple[str, Path | None] | None = None
        self.compile_control_states: dict[QWidget, bool] = {}
        self.setWindowTitle("Elysian FSD Workbench")
        self.resize(1540, 940)
        self.setMinimumSize(1120, 720)
        self._build_ui()
        self._actions()
        self._connect_client(default_client_root())

    def _build_ui(self) -> None:
        shell = QWidget()
        shell_layout = QHBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        self.setCentralWidget(shell)

        nav = QWidget()
        nav.setObjectName("NavRail")
        nav.setFixedWidth(248)
        nav_layout = QVBoxLayout(nav)
        nav_layout.setContentsMargins(18, 23, 18, 18)
        nav_layout.addWidget(_label("ELYSIAN\nFSD WORKBENCH", "Brand"))
        nav_layout.addWidget(_label("Inspect deeply. Patch only when proven.", "Tagline"))
        nav_layout.addSpacing(24)
        self.stack = QStackedWidget()
        self.dashboard = self._dashboard_page()
        self.browser = self._browser_page()
        self.verify_page = self._verification_page()
        for page in (self.dashboard, self.browser, self.verify_page):
            self.stack.addWidget(page)
        self.nav_buttons: list[QPushButton] = []
        for index, title in enumerate(("01  Build overview", "02  Table editor", "03  Verification")):
            button = QPushButton(title)
            button.setObjectName("NavButton")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, i=index: self._show_page(i))
            nav_layout.addWidget(button)
            self.nav_buttons.append(button)
        nav_layout.addStretch()
        self.build_badge = _label("No target connected", "Muted")
        self.build_badge.setWordWrap(True)
        nav_layout.addWidget(self.build_badge)
        self.choose_client_button = QPushButton("Choose client…")
        self.choose_client_button.clicked.connect(self._choose_client)
        nav_layout.addWidget(self.choose_client_button)
        shell_layout.addWidget(nav)
        shell_layout.addWidget(self.stack, 1)
        self._show_page(0)
        self.compile_progress = QProgressBar()
        self.compile_progress.setFixedWidth(170)
        self.compile_progress.setTextVisible(False)
        self.compile_progress.hide()
        self.statusBar().addPermanentWidget(self.compile_progress)
        self.statusBar().showMessage("Ready")

    def _page_header(self, title: str, subtitle: str, parent_layout: QVBoxLayout) -> None:
        parent_layout.addWidget(_label(title, "PageTitle"))
        sub = _label(subtitle, "PageSubtitle")
        sub.setWordWrap(True)
        parent_layout.addWidget(sub)
        parent_layout.addSpacing(10)

    def _dashboard_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(30, 26, 30, 26)
        self._page_header(
            "Build connection",
            "The Workbench fingerprints the live client and refuses writes until every native loader proves the compiler.",
            layout,
        )
        metrics = QHBoxLayout()
        self.metric_build = self._metric_card("—", "Client build")
        self.metric_tables = self._metric_card("—", "FSD tables")
        self.metric_native = self._metric_card("—", "Native readable")
        self.metric_writable = self._metric_card("—", "Mutation verified")
        for card in (self.metric_build, self.metric_tables, self.metric_native, self.metric_writable):
            metrics.addWidget(card[0])
        layout.addLayout(metrics)
        layout.addSpacing(12)
        card, card_layout = _card("warn")
        self.gate_title = _label("Release gate not evaluated", "Warning")
        self.gate_title.setFont(QFont(self.gate_title.font().family(), 12, QFont.Bold))
        self.gate_detail = _label("", "Muted")
        self.gate_detail.setWordWrap(True)
        card_layout.addWidget(self.gate_title)
        card_layout.addWidget(self.gate_detail)
        layout.addWidget(card)
        self.diagnostics = QPlainTextEdit()
        self.diagnostics.setReadOnly(True)
        self.diagnostics.setPlaceholderText("Connection diagnostics appear here.")
        layout.addWidget(self.diagnostics, 1)
        return page

    def _metric_card(self, value: str, label: str) -> tuple[QFrame, QLabel]:
        frame, layout = _card()
        value_label = _label(value, "Metric")
        layout.addWidget(value_label)
        layout.addWidget(_label(label, "MetricLabel"))
        return frame, value_label

    def _browser_page(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(25, 22, 25, 24)
        self._page_header(
            "FSD table editor",
            "Open the real build-profiled data, edit schema-compatible values, compile native .fsdbinary resources, and deploy transactionally.",
            outer,
        )
        toolbar = QHBoxLayout()
        self.table_search = QLineEdit()
        self.table_search.setPlaceholderText("Search client tables (press Enter)…")
        toolbar.addWidget(self.table_search, 1)
        self.open_table_button = QPushButton("Open table")
        self.open_table_button.setObjectName("Primary")
        toolbar.addWidget(self.open_table_button)
        outer.addLayout(toolbar)
        split = QSplitter()
        self.table_model = TableProfileModel()
        self.table_proxy = TypedSortFilterProxyModel()
        self.table_proxy.setSourceModel(self.table_model)
        self.table_proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.table_proxy.setFilterKeyColumn(0)
        self.table_view = QTableView()
        self.table_view.setModel(self.table_proxy)
        self.table_view.setAlternatingRowColors(True)
        self.table_view.setSelectionBehavior(QTableView.SelectRows)
        self.table_view.setSortingEnabled(True)
        self.table_view.horizontalHeader().setStretchLastSection(True)
        split.addWidget(self.table_view)

        records_widget = QWidget()
        records_layout = QVBoxLayout(records_widget)
        record_bar = QHBoxLayout()
        self.record_search = QLineEdit()
        self.record_search.setPlaceholderText("Filter records (press Enter)…")
        record_bar.addWidget(self.record_search, 1)
        self.edit_buttons: dict[str, QPushButton] = {}
        for title, callback in (
            ("Clone", self._clone_record),
            ("Delete", self._delete_record),
            ("Remove invalid refs", self._remove_invalid_references),
            ("Apply JSON", self._apply_json),
            ("Compile & verify", self._compile_preview),
            ("Export .fsdbinary", self._export_binary),
            ("Install", self._install_current),
            ("Rollback", self._rollback_current),
        ):
            button = QPushButton(title)
            if title in {"Apply JSON", "Compile & verify"}:
                button.setObjectName("Primary")
            button.clicked.connect(callback)
            record_bar.addWidget(button)
            self.edit_buttons[title] = button
        self.edit_buttons["Remove invalid refs"].setEnabled(False)
        records_layout.addLayout(record_bar)
        record_split = QSplitter(Qt.Vertical)
        self.record_model = RecordModel()
        self.record_proxy = TypedSortFilterProxyModel()
        self.record_proxy.setSourceModel(self.record_model)
        self.record_proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.record_proxy.setFilterKeyColumn(-1)
        self.record_view = QTableView()
        self.record_view.setModel(self.record_proxy)
        self.record_view.setAlternatingRowColors(True)
        self.record_view.setSelectionBehavior(QTableView.SelectRows)
        self.record_view.setSortingEnabled(True)
        self.record_view.horizontalHeader().setStretchLastSection(True)
        record_split.addWidget(self.record_view)
        self.editor_tabs = QTabWidget()
        self.json_editor = QPlainTextEdit()
        self.schema_view = QPlainTextEdit()
        self.schema_view.setReadOnly(True)
        self.diff_view = QPlainTextEdit()
        self.diff_view.setReadOnly(True)
        self.binary_view = QPlainTextEdit()
        self.binary_view.setReadOnly(True)
        self.editor_tabs.addTab(self.json_editor, "Record JSON")
        self.editor_tabs.addTab(self.schema_view, "Schema")
        self.editor_tabs.addTab(self.diff_view, "Change set")
        self.editor_tabs.addTab(self.binary_view, "Binary header")
        record_split.addWidget(self.editor_tabs)
        record_split.setSizes([400, 360])
        records_layout.addWidget(record_split, 1)
        split.addWidget(records_widget)
        split.setSizes([570, 800])
        outer.addWidget(split, 1)
        _bind_confirmed_filter(self.table_search, self.table_proxy)
        _bind_confirmed_filter(self.record_search, self.record_proxy)
        self.open_table_button.clicked.connect(self._open_selected_table)
        self.table_view.doubleClicked.connect(lambda _index: self._open_selected_table())
        self.record_view.selectionModel().selectionChanged.connect(lambda *_args: self._record_selected())
        return page

    def _verification_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(30, 26, 30, 26)
        self._page_header(
            "Native compiler verification",
            "For every table: deterministic no-op rewrite plus generated schema-compatible mutations loaded through its real generated loader.",
            layout,
        )
        controls = QHBoxLayout()
        self.verify_one = QPushButton("Prove selected encoder")
        self.verify_all = QPushButton("Prove all client encoders")
        self.verify_all.setObjectName("Primary")
        controls.addWidget(self.verify_one)
        controls.addWidget(self.verify_all)
        controls.addStretch()
        layout.addLayout(controls)
        self.verify_progress = QProgressBar()
        self.verify_progress.setRange(0, 1)
        self.verify_progress.setValue(0)
        layout.addWidget(self.verify_progress)
        self.verify_log = QPlainTextEdit()
        self.verify_log.setReadOnly(True)
        layout.addWidget(self.verify_log, 1)
        self.verify_one.clicked.connect(self._verify_selected)
        self.verify_all.clicked.connect(self._verify_everything)
        return page

    def _actions(self) -> None:
        save = QAction("Save project", self)
        save.setShortcut(QKeySequence.Save)
        save.triggered.connect(self._save_project)
        self.addAction(save)

    def _show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for number, button in enumerate(self.nav_buttons):
            button.setChecked(index == number)

    def _choose_client(self) -> None:
        if self.compile_thread:
            return
        directory = QFileDialog.getExistingDirectory(self, "Choose EVE / Frontier client or channel folder")
        if directory:
            self._connect_client(Path(directory))

    def _connect_client(self, path: Path) -> None:
        self._invalidate_compiled_cache()
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            self.profile = discover_build_profile(path)
            try:
                name_resolver = NameIdResolver.from_profile(self.profile)
            except Exception as exc:
                name_resolver = None
                self.profile.diagnostics.append(
                    f"English name-ID localization unavailable: {exc}"
                )
            self.record_model.set_name_resolver(name_resolver)
            self.table_model.set_profile(self.profile)
            self.build_badge.setText(
                f"Build {self.profile.build}\n{len(self.profile.tables)} FSD resources\n{self.profile.client_root}"
            )
            self.statusBar().showMessage(f"Connected to build {self.profile.build}", 5000)
            self._refresh_profile()
        except Exception as exc:
            self.profile = None
            self.record_model.set_name_resolver(None)
            self.table_model.set_profile(None)
            self.build_badge.setText("Target connection failed")
            self.diagnostics.setPlainText(f"{exc}\n\n{traceback.format_exc()}")
            QMessageBox.critical(self, "Could not connect", str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def _refresh_profile(self) -> None:
        if not self.profile:
            return
        compiler = FsdCompiler(self.profile)
        self.metric_build[1].setText(str(self.profile.build))
        self.metric_tables[1].setText(str(len(self.profile.tables)))
        self.metric_native[1].setText(str(self.profile.native_readable_count))
        self.metric_writable[1].setText(str(self.profile.writable_count))
        issues = compiler.release_gate_issues()
        table_count = len(self.profile.tables)
        self.verify_progress.setMaximum(table_count)
        self.table_search.setPlaceholderText(
            f"Search {table_count} tables (press Enter)…"
        )
        if self.profile.release_gate_passed:
            self.gate_title.setText(f"{table_count} / {table_count} — release gate passed")
            self.gate_title.setObjectName("Good")
            self.gate_detail.setText("All tables can be deterministically rewritten and mutation-tested through native loaders.")
        else:
            self.gate_title.setText(f"{self.profile.writable_count} / {table_count} tables verified for writes")
            self.gate_title.setObjectName("Warning")
            self.gate_detail.setText(
                "Unproven tables remain read-only. "
                f"{len(issues)} compiler/verification obligations remain."
            )
        lines = [
            f"Client root: {self.profile.client_root}",
            f"Resource index: {self.profile.resource_index_path}",
            f"Build: {self.profile.build} ({self.profile.version}, {self.profile.codename})",
            f"Compatibility: {self.profile.compatibility.value}",
            "",
            *self.profile.diagnostics,
        ]
        self.diagnostics.setPlainText("\n".join(lines))
        self.table_model.layoutChanged.emit()

    def _selected_table_name(self) -> str | None:
        rows = self.table_view.selectionModel().selectedRows()
        if not rows:
            return None
        source = self.table_proxy.mapToSource(rows[0])
        return self.table_model.rows[source.row()].name

    def _open_selected_table(self) -> None:
        if self.compile_thread:
            return
        name = self._selected_table_name()
        if not self.profile or not name:
            return
        self.edit_buttons["Remove invalid refs"].setEnabled(False)
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            self.document = DocumentLoader(self.profile).load(name)
            self._invalidate_compiled_cache()
            self.current_key = None
            self.current_is_root = False
            self.record_model.set_document(self.document)
            self.schema_view.setPlainText(json.dumps(self.document.schema.to_dict(), indent=2, ensure_ascii=False))
            table = self.profile.table(name)
            payload = table.resource_path.read_bytes()[:96]
            binary_description = describe_binary(table.resource_path.read_bytes())
            self.binary_view.setPlainText(
                f"Physical file: {table.resource_path}\n"
                f"Logical path: {table.logical_path}\n"
                f"Schema fingerprint [00:16]: {table.schema_fingerprint}\n"
                f"Data hash [16:24]: {table.data_hash}\n"
                f"Parsed structure:\n{json.dumps(binary_description, indent=2)}\n"
                f"Header bytes:\n{payload.hex(' ', 16)}"
            )
            self.diff_view.setPlainText(json.dumps(self.document.change_set.to_dict(), indent=2))
            self.edit_buttons["Remove invalid refs"].setEnabled(
                supports_linked_reference_cleanup(name)
            )
            self.statusBar().showMessage(f"Opened {name}: {self.record_model.rowCount():,} records", 5000)
        except Exception as exc:
            QMessageBox.critical(self, "Could not open table", str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def _record_selected(self) -> None:
        if not self.document:
            return
        rows = self.record_view.selectionModel().selectedRows()
        if not rows:
            return
        source = self.record_proxy.mapToSource(rows[0])
        self.current_key = self.record_model.keys[source.row()]
        self.current_is_root = (
            self.current_key is None
            and bool(
                self.document.schema.metadata.get("singletonObjectRoot")
            )
        )
        value = (
            self.document.records
            if self.current_is_root
            else self.document.records[self.current_key]
        )
        self.json_editor.setPlainText(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True))
        self.edit_buttons["Clone"].setEnabled(not self.current_is_root)
        self.edit_buttons["Delete"].setEnabled(not self.current_is_root)

    def _apply_json(self) -> None:
        if not self.document or (
            self.current_key is None and not self.current_is_root
        ):
            return
        try:
            value = json.loads(self.json_editor.toPlainText())
            issues = validate_value(value, self.document.schema)
            if issues:
                raise ValueError("\n".join(issues[:20]))
            if self.current_is_root:
                self.document.update_root_value((), value)
            else:
                self.document.update_value(self.current_key, (), value)
            self._invalidate_compiled_cache()
            self.record_model.set_document(self.document)
            self._refresh_diff()
            self.statusBar().showMessage(
                "Schema-compatible JSON applied to the portable change set",
                4000,
            )
        except Exception as exc:
            QMessageBox.warning(self, "Invalid record", str(exc))

    def _clone_record(self) -> None:
        if (
            not self.document
            or self.current_key is None
            or self.current_is_root
        ):
            return
        key, accepted = QInputDialog.getText(self, "Clone record", "New key:")
        if not accepted or not key:
            return
        try:
            typed_key: Any = int(key) if isinstance(self.current_key, int) else key
            self.document.clone_record(self.current_key, typed_key)
            self._invalidate_compiled_cache()
            self.record_model.set_document(self.document)
            self._refresh_diff()
        except Exception as exc:
            QMessageBox.warning(self, "Clone failed", str(exc))

    def _delete_record(self) -> None:
        if (
            not self.document
            or self.current_key is None
            or self.current_is_root
        ):
            return
        if QMessageBox.question(self, "Delete record", f"Delete {self.current_key} from this change set?") != QMessageBox.Yes:
            return
        try:
            self.document.delete_record(self.current_key)
            self._invalidate_compiled_cache()
            self.current_key = None
            self.current_is_root = False
            self.json_editor.clear()
            self.record_model.set_document(self.document)
            self._refresh_diff()
        except Exception as exc:
            QMessageBox.warning(self, "Delete failed", str(exc))

    def _remove_invalid_references(self) -> None:
        if not self.profile or not self.document:
            return
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            report = inspect_invalid_linked_references(
                self.document, DocumentLoader(self.profile)
            )
        except Exception as exc:
            QMessageBox.warning(self, "Reference scan failed", str(exc))
            return
        finally:
            QApplication.restoreOverrideCursor()

        if not report.invalid_references:
            QMessageBox.information(
                self,
                "Linked references are valid",
                f"Checked {report.checked_references:,} linked references; "
                "none point to missing records.",
            )
            return

        detail = "\n".join(
            f"{path}: {count:,}"
            for path, count in sorted(report.counts_by_path().items())
        )
        answer = QMessageBox.question(
            self,
            "Remove invalid linked references",
            f"Remove {report.invalid_references:,} invalid linked references "
            f"from {report.affected_records:,} records?\n\n{detail}\n\n"
            "This adds the removals to the current change set. The client is "
            "not changed until you compile, verify, and install it.",
        )
        if answer != QMessageBox.Yes:
            return
        try:
            removed = apply_linked_reference_cleanup(self.document, report)
            self._invalidate_compiled_cache()
            self.record_model.set_document(self.document)
            self.current_key = None
            self.current_is_root = False
            self.json_editor.clear()
            self._refresh_diff()
            self.statusBar().showMessage(
                f"Removed {removed:,} invalid linked references from "
                f"{report.affected_records:,} records",
                7000,
            )
        except Exception as exc:
            QMessageBox.warning(self, "Reference removal failed", str(exc))

    def _refresh_diff(self) -> None:
        if self.document:
            self.diff_view.setPlainText(json.dumps(self.document.change_set.to_dict(), indent=2, ensure_ascii=False))

    def _invalidate_compiled_cache(self) -> None:
        self.compiled_cache = None
        self.compiled_cache_verified = False

    def _cached_compilation(self) -> CompiledResource | None:
        if not self.document or not self.compiled_cache:
            return None
        change_hash = stable_value_hash(self.document.change_set.to_dict())
        if self.compiled_cache.change_set_hash != change_hash:
            self._invalidate_compiled_cache()
            return None
        return self.compiled_cache

    def _require_compilable_document(self) -> None:
        if not self.profile or not self.document:
            raise RuntimeError("Open a table first")
        if not self.document.dirty:
            raise RuntimeError("Apply an edit or clone/delete a record first")

    def _set_compile_busy(self, busy: bool) -> None:
        controls: list[QWidget] = [
            self.open_table_button,
            self.table_view,
            self.choose_client_button,
            *self.edit_buttons.values(),
        ]
        if busy:
            self.compile_control_states = {
                control: control.isEnabled() for control in controls
            }
            for control in controls:
                control.setEnabled(False)
            self.edit_buttons["Compile & verify"].setText("Compiling…")
            self.compile_progress.setRange(0, 0)
            self.compile_progress.show()
        else:
            self.edit_buttons["Compile & verify"].setText(
                "Compile & verify"
            )
            for control, enabled in self.compile_control_states.items():
                control.setEnabled(enabled)
            self.compile_control_states = {}
            self.compile_progress.hide()
            self.compile_progress.setRange(0, 1)

    def _start_compile(
        self,
        action: str,
        *,
        target: Path | None = None,
        verify: bool = False,
        compiled: CompiledResource | None = None,
    ) -> None:
        if self.compile_thread:
            return
        try:
            self._require_compilable_document()
        except Exception as exc:
            QMessageBox.warning(self, "Compilation blocked", str(exc))
            return
        assert self.profile is not None and self.document is not None
        self.compile_action = (action, target)
        self._set_compile_busy(True)
        self.statusBar().showMessage(
            f"Compiling {self.document.table_name} in the background…"
        )
        self.compile_thread = QThread(self)
        self.compile_worker = CompileWorker(
            self.profile,
            self.document,
            verify=verify,
            compiled=compiled,
        )
        self.compile_worker.moveToThread(self.compile_thread)
        self.compile_thread.started.connect(self.compile_worker.run)
        self.compile_worker.succeeded.connect(self._compile_succeeded)
        self.compile_worker.failed.connect(self._compile_failed)
        self.compile_worker.succeeded.connect(self.compile_thread.quit)
        self.compile_worker.failed.connect(self.compile_thread.quit)
        self.compile_worker.succeeded.connect(
            self.compile_worker.deleteLater
        )
        self.compile_worker.failed.connect(self.compile_worker.deleteLater)
        self.compile_thread.finished.connect(self._compile_thread_finished)
        self.compile_thread.finished.connect(self.compile_thread.deleteLater)
        self.compile_thread.start()

    def _compile_succeeded(self, compiled: Any, report: Any) -> None:
        self.compiled_cache = compiled
        self.compiled_cache_verified = bool(
            report and report.success
        ) or self.compiled_cache_verified
        action, target = self.compile_action or ("preview", None)
        try:
            if action == "preview":
                QMessageBox.information(
                    self,
                    "Native compilation passed",
                    f"{compiled.table_name}.fsdbinary\n"
                    f"{len(compiled.payload):,} bytes\n"
                    f"SHA-256 {compiled.sha256}\n\n"
                    f"Reloaded through {report.loader_module}.",
                )
            elif action == "export":
                if target is None:
                    raise RuntimeError("No export destination was selected")
                target.write_bytes(compiled.payload)
                self.statusBar().showMessage(f"Exported {target}", 5000)
            elif action == "install":
                self._perform_install(compiled)
        except Exception as exc:
            QMessageBox.warning(self, f"{action.title()} blocked", str(exc))

    def _compile_failed(self, error: str) -> None:
        action = self.compile_action[0] if self.compile_action else "compile"
        QMessageBox.warning(self, f"{action.title()} blocked", error)

    def _compile_thread_finished(self) -> None:
        action = self.compile_action[0] if self.compile_action else "compile"
        self._set_compile_busy(False)
        self.compile_thread = None
        self.compile_worker = None
        self.compile_action = None
        if action != "export" or not self.statusBar().currentMessage().startswith(
            "Exported "
        ):
            self.statusBar().showMessage(
                f"{action.title()} finished", 5000
            )

    def _compile_preview(self) -> None:
        cached = self._cached_compilation()
        self._start_compile(
            "preview",
            verify=True,
            compiled=cached,
        )

    def _export_binary(self) -> None:
        try:
            self._require_compilable_document()
            assert self.document is not None
            filename, _ = QFileDialog.getSaveFileName(
                self,
                "Export compiled cFSD",
                f"{self.document.table_name}.fsdbinary",
                "cFSD binary (*.fsdbinary)",
            )
            if not filename:
                return
            target = Path(filename)
            if target.suffix.casefold() != ".fsdbinary":
                target = target.with_suffix(".fsdbinary")
            compiled = self._cached_compilation()
            if compiled is not None:
                target.write_bytes(compiled.payload)
                self.statusBar().showMessage(f"Exported {target}", 5000)
            else:
                self._start_compile("export", target=target)
        except Exception as exc:
            QMessageBox.warning(self, "Export blocked", str(exc))

    def _current_project(self) -> FsdProject:
        if not self.profile or not self.document or not self.document.dirty:
            raise RuntimeError("There are no current FSD changes")
        return FsdProject(
            project_id=str(uuid.uuid4()),
            name=f"{self.document.table_name} patch",
            build=self.profile.build,
            profile_id=self.profile.profile_id,
            change_sets={
                self.document.table_name: copy.deepcopy(
                    self.document.change_set
                )
            },
        )

    def _install_current(self) -> None:
        if QMessageBox.question(
            self,
            "Install FSD project",
            "Apply this project to the connected client? The client and server "
            "must be closed. A hashed baseline and exact rollback will be kept.",
        ) != QMessageBox.Yes:
            return
        compiled = self._cached_compilation()
        if compiled is None:
            self._start_compile("install")
            return
        self._perform_install(compiled)

    def _perform_install(self, compiled: CompiledResource) -> None:
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            project = self._current_project()
            destination = (
                RUNTIME_ROOT / "staging" / f"fsd-{uuid.uuid4().hex}"
            )
            destination.parent.mkdir(parents=True, exist_ok=True)
            bundle = prepare_fsd_bundle(
                self.profile,
                project,
                destination,
                precompiled_resources={compiled.table_name: compiled},
            )
            state = apply_prepared_fsd_bundle(bundle)
            QMessageBox.information(
                self,
                "FSD project installed",
                f"Installed transactionally.\n\nState: {state}\n"
                f"Bundle: {bundle.manifest_path}",
            )
            self._invalidate_compiled_cache()
        except Exception as exc:
            QMessageBox.warning(self, "Install blocked", str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def _rollback_current(self) -> None:
        if QMessageBox.question(
            self,
            "Rollback active bundle",
            "Restore the exact pre-install client state?",
        ) != QMessageBox.Yes:
            return
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            rollback_active_fsd_bundle()
            self._connect_client(self.profile.tq_root)
            QMessageBox.information(
                self, "Rollback complete", "Original hashes were restored."
            )
        except Exception as exc:
            QMessageBox.warning(self, "Rollback blocked", str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def _verify_selected(self) -> None:
        name = self._selected_table_name()
        if name:
            self._start_verification([name])
        else:
            QMessageBox.information(self, "Select a table", "Select a table on the Table editor page first.")

    def _verify_everything(self) -> None:
        if self.profile:
            self._start_verification(sorted(self.profile.tables))

    def _start_verification(self, names: list[str]) -> None:
        if not self.profile or self.thread:
            return
        self.verify_log.appendPlainText(f"\nStarting native verification for {len(names)} table(s)…")
        self.verify_progress.setRange(0, len(names))
        self.verify_progress.setValue(0)
        self.verify_one.setEnabled(False)
        self.verify_all.setEnabled(False)
        self.thread = QThread(self)
        self.worker = VerifyWorker(self.profile, names)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._verification_progress)
        self.worker.complete.connect(self.thread.quit)
        self.worker.complete.connect(self._verification_complete)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.start()
        self._show_page(2)

    def _verification_progress(self, index: int, total: int, report: Any) -> None:
        self.verify_progress.setValue(index)
        state = "PASS" if report.success else "FAIL"
        detail = (
            "deterministic + no-op + mutation parity"
            if report.success
            else "; ".join(report.errors) or "unknown failure"
        )
        self.verify_log.appendPlainText(f"[{index:03}/{total:03}] {state:4}  {report.table_name:<34} {detail}")
        self.statusBar().showMessage(f"Proving cFSD encoder {index}/{total}: {report.table_name}")
        self._refresh_profile()

    def _verification_complete(self) -> None:
        self.verify_log.appendPlainText(
            "Compiler matrix complete. Only fingerprint-bound passing tables are writable."
        )
        self.verify_one.setEnabled(True)
        self.verify_all.setEnabled(True)
        self.thread = None
        self.worker = None
        self._refresh_profile()
        self.statusBar().showMessage("Compiler verification complete", 5000)

    def _save_project(self) -> None:
        if not self.profile or not self.document or not self.document.dirty:
            QMessageBox.information(self, "Nothing to save", "Open and edit a table before saving a project.")
            return
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Save FSD project",
            f"{self.document.table_name}.elysianfsdproj",
            "Elysian FSD projects (*.elysianfsdproj)",
        )
        if not filename:
            return
        project = FsdProject(
            project_id=str(uuid.uuid4()),
            name=Path(filename).stem,
            build=self.profile.build,
            profile_id=self.profile.profile_id,
            change_sets={self.document.table_name: self.document.change_set},
        )
        save_project(project, Path(filename))
        self.statusBar().showMessage(f"Saved {filename}", 5000)


def run() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Elysian FSD Workbench")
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
    window = WorkbenchWindow()
    window.show()
    return app.exec()
