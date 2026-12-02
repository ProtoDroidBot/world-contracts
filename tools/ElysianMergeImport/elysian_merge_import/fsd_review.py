from __future__ import annotations

import copy
import difflib
import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from elysian_fsd.client_merge import ImportedFsdReviewRecord, PreparedFsdReview
from elysian_fsd.models import FsdSchema
from elysian_fsd.schema import validate_value


class FsdReviewDialog(QDialog):
    """Value-only editor for FSD rows already accepted by Stage 2."""

    def __init__(self, review: PreparedFsdReview, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.review = review
        self._records = list(review.records)
        self._original = {
            (item.table_name.casefold(), item.stored_key): copy.deepcopy(
                item.original_value
            )
            for item in self._records
        }
        self._values = {
            (item.table_name.casefold(), item.stored_key): copy.deepcopy(
                item.current_value
            )
            for item in self._records
        }
        self._active_row: int | None = None
        self._editor_dirty = False
        self._changing_selection = False
        self.setWindowTitle("Inspect and edit imported FSD entries")
        self.resize(1320, 820)
        self.setMinimumSize(980, 640)
        self._build_ui()
        if self._records:
            self.table.selectRow(0)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        explanation = QLabel(
            "These are the exact imported rows decoded from the verified staged "
            "binaries. Record values may be edited; stored keys are fixed so ID "
            "migrations and cross-table references remain coherent."
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by table, source ID, stored ID, or state…")
        self.search.textChanged.connect(self._filter_rows)
        layout.addWidget(self.search)

        splitter = QSplitter()
        self.table = QTableWidget(len(self._records), 5)
        self.table.setHorizontalHeaderLabels(
            ("Table", "Source ID", "Stored ID", "Origin", "State")
        )
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        for column in range(5):
            header.setSectionResizeMode(
                column,
                QHeaderView.Stretch if column == 0 else QHeaderView.ResizeToContents,
            )
        for row, record in enumerate(self._records):
            values = (
                record.table_name,
                str(record.source_key),
                str(record.stored_key),
                "ID migrated" if record.migrated else "Source-only",
                "Edited" if record.edited else "Verified",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(row, column, item)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        splitter.addWidget(self.table)

        editor = QWidget()
        editor_layout = QVBoxLayout(editor)
        self.record_label = QLabel("Select an imported record")
        editor_layout.addWidget(self.record_label)
        self.tabs = QTabWidget()
        self.json_editor = QPlainTextEdit()
        self.json_editor.textChanged.connect(self._mark_dirty)
        self.diff_view = QPlainTextEdit()
        self.diff_view.setReadOnly(True)
        self.schema_view = QPlainTextEdit()
        self.schema_view.setReadOnly(True)
        self.tabs.addTab(self.json_editor, "Record JSON")
        self.tabs.addTab(self.diff_view, "Source → target")
        self.tabs.addTab(self.schema_view, "Target schema")
        editor_layout.addWidget(self.tabs, 1)
        record_actions = QHBoxLayout()
        self.apply_record = QPushButton("Apply record JSON")
        self.apply_record.clicked.connect(self._apply_current)
        record_actions.addWidget(self.apply_record)
        self.reset_record = QPushButton("Reset record")
        self.reset_record.clicked.connect(self._reset_current)
        record_actions.addWidget(self.reset_record)
        self.reset_all = QPushButton("Reset all")
        self.reset_all.clicked.connect(self._reset_everything)
        record_actions.addWidget(self.reset_all)
        record_actions.addStretch()
        editor_layout.addLayout(record_actions)
        splitter.addWidget(editor)
        splitter.setSizes((520, 780))
        layout.addWidget(splitter, 1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel
        )
        save = self.buttons.button(QDialogButtonBox.Save)
        save.setText("Validate and stage edits")
        save.setObjectName("Primary")
        self.buttons.accepted.connect(self._accept_edits)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def _mark_dirty(self) -> None:
        if self._active_row is not None and not self._changing_selection:
            self._editor_dirty = True

    def _record_key(self, row: int) -> tuple[str, object]:
        record = self._records[row]
        return record.table_name.casefold(), record.stored_key

    def _select_row(self, row: int) -> None:
        self._changing_selection = True
        try:
            self.table.selectRow(row)
        finally:
            self._changing_selection = False

    def _selection_changed(self) -> None:
        if self._changing_selection:
            return
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        next_row = rows[0].row()
        if (
            self._active_row is not None
            and next_row != self._active_row
            and self._editor_dirty
            and not self._store_current()
        ):
            self._select_row(self._active_row)
            return
        self._active_row = next_row
        self._load_current()

    def _load_current(self) -> None:
        if self._active_row is None:
            return
        record = self._records[self._active_row]
        key = self._record_key(self._active_row)
        current = self._values[key]
        self._changing_selection = True
        try:
            self.record_label.setText(
                f"{record.table_name}: source {record.source_key} → stored {record.stored_key}"
            )
            self.json_editor.setPlainText(
                json.dumps(current, indent=2, ensure_ascii=False, sort_keys=True)
            )
            self.schema_view.setPlainText(
                json.dumps(
                    self.review.schemas[record.table_name.casefold()],
                    indent=2,
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
            self._refresh_diff(record, current)
            self._editor_dirty = False
        finally:
            self._changing_selection = False

    @staticmethod
    def _diff_lines(key: int, value: object) -> list[str]:
        return json.dumps(
            {"_key": key, "value": value},
            indent=2,
            ensure_ascii=False,
            sort_keys=True,
        ).splitlines()

    def _refresh_diff(
        self, record: ImportedFsdReviewRecord, current: object
    ) -> None:
        source = (
            record.source_value
            if record.source_value is not None
            else record.original_value
        )
        source_to_target = "\n".join(
            difflib.unified_diff(
                self._diff_lines(record.source_key, source),
                self._diff_lines(record.stored_key, current),
                fromfile=f"source:{record.table_name}[{record.source_key}]",
                tofile=f"target:{record.table_name}[{record.stored_key}]",
                lineterm="",
            )
        )
        sections = [source_to_target or "No source → target differences."]
        if current != record.original_value:
            manual = "\n".join(
                difflib.unified_diff(
                    self._diff_lines(record.stored_key, record.original_value),
                    self._diff_lines(record.stored_key, current),
                    fromfile="verified-stage-2",
                    tofile="manual-edit",
                    lineterm="",
                )
            )
            sections.extend(("Manual changes after Stage 2:", manual))
        self.diff_view.setPlainText("\n\n".join(sections))

    def _store_current(self) -> bool:
        if self._active_row is None:
            return True
        record = self._records[self._active_row]
        try:
            value = json.loads(self.json_editor.toPlainText())
            schema = FsdSchema.from_dict(
                self.review.schemas[record.table_name.casefold()]
            )
            issues = validate_value(value, schema)
            if issues:
                raise ValueError("\n".join(issues[:20]))
        except Exception as exc:
            QMessageBox.warning(self, "Invalid imported record", str(exc))
            self.tabs.setCurrentWidget(self.json_editor)
            return False
        key = self._record_key(self._active_row)
        self._values[key] = copy.deepcopy(value)
        edited = value != self._original[key]
        self.table.item(self._active_row, 4).setText("Edited" if edited else "Verified")
        self._refresh_diff(record, value)
        self._editor_dirty = False
        return True

    def _apply_current(self) -> None:
        if self._store_current():
            self.tabs.setCurrentWidget(self.diff_view)

    def _reset_current(self) -> None:
        if self._active_row is None:
            return
        key = self._record_key(self._active_row)
        self._values[key] = copy.deepcopy(self._original[key])
        self.table.item(self._active_row, 4).setText("Verified")
        self._load_current()

    def _reset_everything(self) -> None:
        for row in range(len(self._records)):
            key = self._record_key(row)
            self._values[key] = copy.deepcopy(self._original[key])
            self.table.item(row, 4).setText("Verified")
        self._load_current()

    def _filter_rows(self, text: str) -> None:
        needle = text.strip().casefold()
        for row in range(self.table.rowCount()):
            haystack = " ".join(
                self.table.item(row, column).text()
                for column in range(self.table.columnCount())
            ).casefold()
            self.table.setRowHidden(row, bool(needle and needle not in haystack))

    def _accept_edits(self) -> None:
        if self._store_current():
            self.accept()

    def edits(self) -> dict[str, dict[object, object]]:
        result: dict[str, dict[object, object]] = {}
        for key, value in self._values.items():
            if value != self._original[key]:
                result.setdefault(key[0], {})[key[1]] = copy.deepcopy(value)
        return result
