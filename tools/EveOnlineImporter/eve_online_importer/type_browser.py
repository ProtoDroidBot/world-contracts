"""Selectable source types, independently of their resource file names."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal


class TypeModel(QAbstractTableModel):
    selection_changed = Signal()
    headers = ("Import", "Type ID", "Name", "Group", "Category", "Frontier", "Published")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[dict[str, Any]] = []
        self.selected: set[int] = set()
        self.selectable_ids: set[int] = set()
        self.search_text: list[str] = []

    @staticmethod
    def selectable(row: dict) -> bool:
        return not row.get("alreadyInFrontier", False)

    def replace(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.selected.clear()
        self.selectable_ids = {int(row["typeID"]) for row in rows if self.selectable(row)}
        self.search_text = [" ".join(str(row.get(field) or "") for field in
                            ("typeID", "name", "groupID", "groupName", "categoryID", "categoryName")).casefold()
                            for row in rows]
        self.endResetModel()
        self.selection_changed.emit()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.headers[section]

    def flags(self, index):
        if not index.isValid():
            return Qt.NoItemFlags
        flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() == 0 and self.selectable(self.rows[index.row()]):
            flags |= Qt.ItemIsUserCheckable
        return flags

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == Qt.UserRole:
            return row
        if role == Qt.CheckStateRole and index.column() == 0:
            return Qt.Checked if int(row["typeID"]) in self.selected else Qt.Unchecked
        if role == Qt.ToolTipRole:
            if row.get("alreadyInFrontier"):
                return "This type ID already exists in Frontier. Existing type IDs are not overwritten."
            return "Select this EVE Online type for import. Native compatibility and linked resources are checked during staging."
        if role == Qt.DisplayRole:
            return ("", int(row["typeID"]), row.get("name", ""), row.get("groupName") or row.get("groupID", ""),
                    row.get("categoryName") or row.get("categoryID", ""),
                    "Already present" if row.get("alreadyInFrontier") else "Not in Frontier",
                    "Yes" if row.get("published") else "No")[index.column()]

    def setData(self, index, value, role=Qt.EditRole):
        if not index.isValid() or index.column() != 0 or role != Qt.CheckStateRole:
            return False
        row = self.rows[index.row()]
        if not self.selectable(row):
            return False
        key = int(row["typeID"])
        if value in (Qt.Checked, Qt.Checked.value):
            self.selected.add(key)
        else:
            self.selected.discard(key)
        self.dataChanged.emit(index, index, [Qt.CheckStateRole])
        self.selection_changed.emit()
        return True

    def set_selection(self, ids) -> None:
        selected = self.selectable_ids.intersection(map(int, ids))
        if selected == self.selected:
            return
        self.selected = selected
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0), [Qt.CheckStateRole])
        self.selection_changed.emit()

    def select_ids(self, ids, checked=True) -> None:
        ids = set(map(int, ids))
        self.set_selection(self.selected | ids if checked else self.selected - ids)


class TypeFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.query = ""
        self.status = "source-only"
        self.category_id: int | None = None
        self.published: bool | None = None

    def filterAcceptsRow(self, row, parent):
        source = self.sourceModel()
        record = source.rows[row]
        existing = bool(record.get("alreadyInFrontier"))
        return (self.query in source.search_text[row]
                and (self.status not in {"source-only", "existing"}
                     or (self.status == "existing") == existing)
                and (self.category_id is None or self.category_id == record.get("categoryID"))
                and (self.published is None or self.published == bool(record.get("published"))))

    def refresh(self):
        self.invalidate()
