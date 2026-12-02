from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QAbstractListModel,
    QAbstractTableModel,
    QModelIndex,
    QSize,
    QSortFilterProxyModel,
    Qt,
)
from PySide6.QtGui import QAction, QColor, QIcon, QImage, QKeySequence, QPalette, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableView,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from elysian_fsd.ui.style import STYLESHEET
from elysian_fsd.item_verification import load_item_encoder_proof

from ..catalog import CatalogIcon, CatalogItem, ClientCatalog
from ..compiler import ItemForgeCompiler, ItemForgeIntent
from ..deployment import (
    active_own_bundle,
    apply_prepared_bundle,
    pop_own_active_bundle,
    prepare_item_bundle,
    rollback_active_bundle,
)
from ..icons import forge_icon, preview_icon
from ..models import CustomItem, ItemPack
from ..paths import PROJECTS_ROOT, RUNTIME_ROOT, default_client_root, default_server_root
from ..project import load_item_pack, save_item_pack


def _label(text: str, object_name: str = "") -> QLabel:
    label = QLabel(text)
    if object_name:
        label.setObjectName(object_name)
    return label


def _page_header(layout: QVBoxLayout, title: str, subtitle: str) -> None:
    layout.addWidget(_label(title, "PageTitle"))
    detail = _label(subtitle, "PageSubtitle")
    detail.setWordWrap(True)
    layout.addWidget(detail)
    layout.addSpacing(10)


class CatalogModel(QAbstractTableModel):
    columns = ("", "Item", "Type ID", "Group", "Category")

    def __init__(self, catalog: ClientCatalog) -> None:
        super().__init__()
        self.catalog = catalog
        self.items = catalog.items
        self.icons: dict[int, QPixmap | None] = {}

    def rowCount(self, _parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return len(self.items)

    def columnCount(self, _parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return len(self.columns)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):  # noqa: N802
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.columns[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        item = self.items[index.row()]
        if role == Qt.UserRole:
            return item.type_id
        if role == Qt.DecorationRole and index.column() == 0:
            if item.type_id not in self.icons:
                payload = self.catalog.icon_payload(item.type_id)
                pixmap = QPixmap()
                self.icons[item.type_id] = pixmap if payload and pixmap.loadFromData(payload) else None
            pixmap = self.icons[item.type_id]
            return pixmap.scaled(36, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation) if pixmap else None
        if role == Qt.ToolTipRole and item.server_only:
            return (
                f"{item.name} was recovered from the server authority data.\n"
                "It is not in this client's cached FSD export, so its icon and "
                "any client-only fields are unavailable here. Its attributes "
                "and effects come from the server and clone correctly."
            )
        if role == Qt.DisplayRole:
            return (
                "",
                f"{item.name} (imported)" if item.server_only else item.name,
                str(item.type_id),
                f"{item.group_name} ({item.group_id})",
                str(item.category_id),
            )[index.column()]
        return None


class IconInventoryModel(QAbstractListModel):
    SearchRole = Qt.UserRole + 1

    def __init__(self, catalog: ClientCatalog) -> None:
        super().__init__()
        self.catalog = catalog
        self.items = catalog.icon_items
        self.pixmaps: dict[int, QPixmap | None] = {}

    def rowCount(self, _parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return len(self.items)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        item = self.items[index.row()]
        if role == Qt.UserRole:
            return item.icon_id
        if role == self.SearchRole:
            return item.search_text
        if role == Qt.DisplayRole:
            label = item.label
            if len(label) > 22:
                label = label[:21] + "…"
            return f"{item.icon_id}\n{label}"
        if role == Qt.ToolTipRole:
            used = "\n".join(item.used_by) if item.used_by else "No published type uses it"
            status = "available" if item.available else "resource missing"
            return (
                f"Icon {item.icon_id} ({status})\n{item.logical_path}"
                f"\n\nUsed by:\n{used}"
            )
        if role == Qt.DecorationRole:
            if item.icon_id not in self.pixmaps:
                payload = self.catalog.icon_payload_by_id(item.icon_id)
                pixmap = QPixmap()
                self.pixmaps[item.icon_id] = (
                    pixmap if payload and pixmap.loadFromData(payload) else None
                )
            pixmap = self.pixmaps[item.icon_id]
            return (
                pixmap.scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                if pixmap
                else QIcon.fromTheme("image-missing")
            )
        if role == Qt.ForegroundRole and not item.available:
            return QColor("#78849c")
        return None


class DogmaModel(QAbstractTableModel):
    columns = ("Attribute", "ID", "Inherited", "Custom value")

    def __init__(self, catalog: ClientCatalog) -> None:
        super().__init__()
        self.catalog = catalog
        self.item: CustomItem | None = None
        self.attributes: list[tuple[int, float]] = []

    def set_item(self, item: CustomItem | None) -> None:
        self.beginResetModel()
        self.item = item
        self.attributes = (
            sorted(self.catalog.attributes_for(item.source_type_id).items()) if item else []
        )
        self.endResetModel()

    def rowCount(self, _parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return len(self.attributes)

    def columnCount(self, _parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return len(self.columns)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):  # noqa: N802
        return self.columns[section] if role == Qt.DisplayRole and orientation == Qt.Horizontal else None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or not self.item:
            return None
        attribute_id, inherited = self.attributes[index.row()]
        if role in (Qt.DisplayRole, Qt.EditRole):
            custom = self.item.dogma_overrides.get(attribute_id)
            return (
                self.catalog.attribute_label(attribute_id),
                attribute_id,
                inherited,
                "" if custom is None else custom,
            )[index.column()]
        if role == Qt.ForegroundRole and index.column() == 3 and attribute_id in self.item.dogma_overrides:
            return QColor("#69deb4")
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlags:
        flags = super().flags(index)
        return flags | Qt.ItemIsEditable if index.column() == 3 else flags

    def setData(self, index: QModelIndex, value: Any, role: int = Qt.EditRole) -> bool:  # noqa: N802
        if role != Qt.EditRole or not self.item or index.column() != 3:
            return False
        attribute_id = self.attributes[index.row()][0]
        try:
            text = str(value).strip()
            if not text:
                self.item.dogma_overrides.pop(attribute_id, None)
            else:
                self.item.dogma_overrides[attribute_id] = float(text)
            self.dataChanged.emit(index, index)
            return True
        except ValueError:
            return False


class ItemForgeWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Elysian Item Forge")
        self.resize(1540, 940)
        self.setMinimumSize(1120, 720)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.catalog = ClientCatalog.load(default_client_root(), default_server_root())
        finally:
            QApplication.restoreOverrideCursor()
        self.compiler = ItemForgeCompiler(self.catalog)
        self.pack = ItemPack.create(
            "My custom items", self.catalog.profile.build
        )
        self.current: CustomItem | None = None
        self.last_intent: ItemForgeIntent | None = None
        self.icon_payload: bytes | None = None
        self.project_path: Path | None = None
        self._build_ui()
        self._build_actions()
        self._refresh_project_library()
        self._update_gate()

    def _build_ui(self) -> None:
        shell = QWidget()
        shell_layout = QHBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        self.setCentralWidget(shell)
        nav = QWidget()
        nav.setObjectName("NavRail")
        nav.setFixedWidth(250)
        nav_layout = QVBoxLayout(nav)
        nav_layout.setContentsMargins(18, 23, 18, 18)
        nav_layout.addWidget(_label("ELYSIAN\nITEM FORGE", "Brand"))
        nav_layout.addWidget(_label("Clone the thing. Keep the mechanics.", "Tagline"))
        nav_layout.addSpacing(24)
        self.stack = QStackedWidget()
        self.catalog_page = self._catalog_page()
        self.design_page = self._design_page()
        self.icon_page = self._icon_page()
        self.validate_page = self._validate_page()
        for page in (self.catalog_page, self.design_page, self.icon_page, self.validate_page):
            self.stack.addWidget(page)
        self.nav_buttons: list[QPushButton] = []
        for index, title in enumerate(
            ("01  Item catalog", "02  Design clone", "03  Icon studio", "04  Validate & build")
        ):
            button = QPushButton(title)
            button.setObjectName("NavButton")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, i=index: self._show_page(i))
            nav_layout.addWidget(button)
            self.nav_buttons.append(button)
        nav_layout.addStretch()
        self.gate_badge = _label("", "Warning")
        self.gate_badge.setWordWrap(True)
        nav_layout.addWidget(self.gate_badge)
        self.item_list = QListWidget()
        self.item_list.setMaximumHeight(170)
        self.item_list.currentRowChanged.connect(self._select_pack_item)
        nav_layout.addWidget(self.item_list)
        nav_layout.addWidget(_label("PROJECT LIBRARY", "GuidanceTitle"))
        self.project_library = QListWidget()
        self.project_library.setMaximumHeight(150)
        self.project_library.setToolTip(
            f"Portable item packs found in {PROJECTS_ROOT}"
        )
        self.project_library.itemDoubleClicked.connect(
            lambda _item: self._open_library_project()
        )
        nav_layout.addWidget(self.project_library)
        open_pack = QPushButton("Open selected item pack")
        open_pack.clicked.connect(self._open_library_project)
        nav_layout.addWidget(open_pack)
        new_pack = QPushButton("New item pack")
        new_pack.clicked.connect(self._new_pack)
        nav_layout.addWidget(new_pack)
        shell_layout.addWidget(nav)
        shell_layout.addWidget(self.stack, 1)
        self._show_page(0)
        self.statusBar().showMessage(
            f"Loaded {len(self.catalog.items):,} published types from build {self.catalog.profile.build}"
        )

    def _catalog_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 24, 28, 24)
        _page_header(
            layout,
            "Choose a source item",
            "Icons are resolved through iconIDs and the resource index. Double-click any published type to create a custom clone.",
        )
        search = QLineEdit()
        search.setPlaceholderText("Search by item name, type ID, group, or category…")
        layout.addWidget(search)
        self.catalog_model = CatalogModel(self.catalog)
        self.catalog_proxy = QSortFilterProxyModel()
        self.catalog_proxy.setSourceModel(self.catalog_model)
        self.catalog_proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.catalog_proxy.setFilterKeyColumn(-1)
        self.catalog_view = QTableView()
        self.catalog_view.setModel(self.catalog_proxy)
        self.catalog_view.setAlternatingRowColors(True)
        self.catalog_view.setSelectionBehavior(QTableView.SelectRows)
        self.catalog_view.setIconSize(QPixmap(40, 40).size())
        self.catalog_view.verticalHeader().setDefaultSectionSize(46)
        self.catalog_view.setColumnWidth(0, 52)
        self.catalog_view.setColumnWidth(1, 330)
        self.catalog_view.setColumnWidth(2, 90)
        self.catalog_view.setColumnWidth(3, 260)
        self.catalog_view.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.catalog_view, 1)
        clone = QPushButton("Clone selected item")
        clone.setObjectName("Primary")
        clone.clicked.connect(self._clone_selected)
        layout.addWidget(clone)
        search.textChanged.connect(self.catalog_proxy.setFilterFixedString)
        self.catalog_view.doubleClicked.connect(lambda _index: self._clone_selected())
        return page

    def _design_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 24, 28, 24)
        _page_header(
            layout,
            "Design clone",
            "Names, market placement, human-scale controls, and inherited dogma remain schema-compatible with the source.",
        )
        split = QSplitter()
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        self.name_edit = QLineEdit()
        self.description_edit = QTextEdit()
        self.description_edit.setMaximumHeight(125)
        self.market_group = QSpinBox()
        self.market_group.setRange(0, 999_999)
        self.required_skill_type = QSpinBox()
        self.required_skill_type.setRange(0, 999_999)
        self.required_skill_type.setSpecialValueText("Inherit source skills")
        self.required_skill_level = QSpinBox()
        self.required_skill_level.setRange(0, 5)
        self.required_skill_level.setSpecialValueText("Inherit")
        self.published = QCheckBox("Published in the inherited market group")
        self.ids_label = _label("No item selected", "Muted")
        form.addRow("Custom name", self.name_edit)
        form.addRow("Description", self.description_edit)
        form.addRow("Market group ID", self.market_group)
        form.addRow("Required skill type ID", self.required_skill_type)
        form.addRow("Required skill level", self.required_skill_level)
        form.addRow("", self.published)
        form.addRow("Allocated IDs", self.ids_label)
        form.addRow(_label("Guided fitting controls", "GuidanceTitle"))
        self.guided: dict[int, QDoubleSpinBox] = {}
        for attribute_id, title, suffix, maximum in (
            (6, "Activation capacitor", " GJ", 1_000_000),
            (54, "Optimal range", " m", 1_000_000_000),
            (73, "Cycle duration", " ms", 1_000_000_000),
            (105, "Scramble strength", "", 1_000),
        ):
            value = QDoubleSpinBox()
            value.setRange(-maximum, maximum)
            value.setDecimals(3)
            value.setSuffix(suffix)
            value.valueChanged.connect(
                lambda number, attr=attribute_id: self._guided_changed(attr, number)
            )
            self.guided[attribute_id] = value
            form.addRow(title, value)
        apply_fields = QPushButton("Apply item fields")
        apply_fields.setObjectName("Primary")
        apply_fields.clicked.connect(self._apply_fields)
        form.addRow(apply_fields)
        split.addWidget(form_widget)

        expert = QTabWidget()
        self.dogma_model = DogmaModel(self.catalog)
        self.dogma_view = QTableView()
        self.dogma_view.setModel(self.dogma_model)
        self.dogma_view.setAlternatingRowColors(True)
        self.dogma_view.horizontalHeader().setStretchLastSection(True)
        expert.addTab(self.dogma_view, "Expert dogma")
        self.effects_view = QPlainTextEdit()
        self.effects_view.setReadOnly(True)
        expert.addTab(self.effects_view, "Inherited effects (read-only)")
        self.compare_view = QPlainTextEdit()
        self.compare_view.setReadOnly(True)
        expert.addTab(self.compare_view, "Base vs custom")
        split.addWidget(expert)
        split.setSizes([490, 790])
        layout.addWidget(split, 1)
        return page

    def _icon_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(30, 26, 30, 26)
        _page_header(
            layout,
            "Icon studio",
            "Copy the native source icon or import PNG/WebP, then tint, frame, badge, preview, and export a validated 64×64 RGBA PNG.",
        )
        inventory_card = QFrame()
        inventory_card.setObjectName("Card")
        inventory_layout = QVBoxLayout(inventory_card)
        inventory_bar = QHBoxLayout()
        self.icon_search = QLineEdit()
        self.icon_search.setPlaceholderText(
            "Search icon ID, resource path, or an item that uses it…"
        )
        self.use_native_icon = QPushButton("Use selected client icon")
        self.use_native_icon.setObjectName("Primary")
        self.use_native_icon.clicked.connect(self._use_selected_native_icon)
        inventory_bar.addWidget(self.icon_search, 1)
        inventory_bar.addWidget(self.use_native_icon)
        inventory_layout.addLayout(inventory_bar)
        self.icon_inventory_model = IconInventoryModel(self.catalog)
        self.icon_inventory_proxy = QSortFilterProxyModel()
        self.icon_inventory_proxy.setSourceModel(self.icon_inventory_model)
        self.icon_inventory_proxy.setFilterRole(IconInventoryModel.SearchRole)
        self.icon_inventory_proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.icon_inventory = QListView()
        self.icon_inventory.setModel(self.icon_inventory_proxy)
        self.icon_inventory.setViewMode(QListView.IconMode)
        self.icon_inventory.setResizeMode(QListView.Adjust)
        self.icon_inventory.setMovement(QListView.Static)
        self.icon_inventory.setIconSize(QSize(64, 64))
        self.icon_inventory.setGridSize(QSize(118, 112))
        self.icon_inventory.setSpacing(4)
        self.icon_inventory.setUniformItemSizes(True)
        self.icon_inventory.setWordWrap(True)
        self.icon_inventory.doubleClicked.connect(
            lambda _index: self._use_selected_native_icon()
        )
        self.icon_search.textChanged.connect(
            self.icon_inventory_proxy.setFilterFixedString
        )
        inventory_layout.addWidget(self.icon_inventory, 1)
        self.icon_inventory_status = _label(
            f"{len(self.catalog.icon_items):,} icon definitions from build "
            f"{self.catalog.profile.build}",
            "Muted",
        )
        inventory_layout.addWidget(self.icon_inventory_status)
        layout.addWidget(inventory_card, 3)

        split = QHBoxLayout()
        controls_widget = QWidget()
        controls = QFormLayout(controls_widget)
        choose = QPushButton("Import PNG / WebP…")
        choose.clicked.connect(self._import_icon)
        self.tint_color = QLineEdit("#7187ff")
        tint_pick = QPushButton("Pick tint")
        tint_pick.clicked.connect(lambda: self._pick_color(self.tint_color))
        tint_row = QHBoxLayout()
        tint_row.addWidget(self.tint_color)
        tint_row.addWidget(tint_pick)
        self.tint_strength = QDoubleSpinBox()
        self.tint_strength.setRange(0, 1)
        self.tint_strength.setSingleStep(0.05)
        self.tint_strength.setValue(0)
        self.frame_color = QLineEdit("")
        self.frame_color.setPlaceholderText("Optional, e.g. #f6c95d")
        self.badge_color = QLineEdit("")
        self.badge_color.setPlaceholderText("Optional, e.g. #65dfb3")
        refresh = QPushButton("Render icon")
        refresh.setObjectName("Primary")
        refresh.clicked.connect(self._render_icon)
        export = QPushButton("Export validated PNG…")
        export.clicked.connect(self._export_icon)
        controls.addRow(choose)
        controls.addRow("Tint", tint_row)
        controls.addRow("Tint strength", self.tint_strength)
        controls.addRow("Frame color", self.frame_color)
        controls.addRow("Badge color", self.badge_color)
        controls.addRow(refresh)
        controls.addRow(export)
        split.addWidget(controls_widget)
        preview_frame = QFrame()
        preview_frame.setObjectName("Card")
        previews = QVBoxLayout(preview_frame)
        previews.addWidget(_label("64 px", "MetricLabel"))
        self.preview_64 = QLabel()
        self.preview_64.setFixedSize(128, 128)
        self.preview_64.setAlignment(Qt.AlignCenter)
        previews.addWidget(self.preview_64)
        previews.addWidget(_label("32 px", "MetricLabel"))
        self.preview_32 = QLabel()
        self.preview_32.setFixedSize(64, 64)
        self.preview_32.setAlignment(Qt.AlignCenter)
        previews.addWidget(self.preview_32)
        previews.addStretch()
        split.addWidget(preview_frame)
        split.addStretch()
        layout.addLayout(split, 2)
        return page

    def _validate_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(30, 26, 30, 26)
        _page_header(
            layout,
            "Validate and build",
            ("Build a verified Frontier client resource pack. Creating usable game items also requires matching server definitions."
             if self.catalog.profile.is_frontier else
             "Build verified client FSD, localization, icons, server data, dependencies, and rollback records."),
        )
        buttons = QHBoxLayout()
        validate = QPushButton("Validate pack")
        validate.clicked.connect(self._validate)
        preview = QPushButton("Export auditable preview…")
        preview.clicked.connect(self._export_preview)
        market = QPushButton("Build EveJS market database...")
        market.clicked.connect(self._build_market_database)
        market.setVisible(not self.catalog.profile.is_frontier)
        self.deploy = QPushButton("Compile & deploy")
        self.deploy.setObjectName("Primary")
        self.deploy.setEnabled(False)
        self.deploy.clicked.connect(self._deploy)
        rollback = QPushButton("Rollback active Item Forge bundle")
        rollback.setObjectName("Danger")
        rollback.clicked.connect(self._rollback)
        buttons.addWidget(validate)
        buttons.addWidget(preview)
        buttons.addWidget(market)
        buttons.addWidget(self.deploy)
        buttons.addWidget(rollback)
        buttons.addStretch()
        layout.addLayout(buttons)
        self.validation_view = QPlainTextEdit()
        self.validation_view.setReadOnly(True)
        layout.addWidget(self.validation_view, 1)
        return page

    def _build_actions(self) -> None:
        save = QAction("Save item pack", self)
        save.setShortcut(QKeySequence.Save)
        save.triggered.connect(self._save)
        self.addAction(save)
        open_action = QAction("Open item pack", self)
        open_action.setShortcut(QKeySequence.Open)
        open_action.triggered.connect(self._open)
        self.addAction(open_action)

    def _show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for number, button in enumerate(self.nav_buttons):
            button.setChecked(number == index)
        if index == 3:
            self._validate()

    def _selected_catalog_item(self) -> CatalogItem | None:
        rows = self.catalog_view.selectionModel().selectedRows()
        if not rows:
            return None
        source = self.catalog_proxy.mapToSource(rows[0])
        return self.catalog_model.items[source.row()]

    def _clone_selected(self) -> None:
        source = self._selected_catalog_item()
        if not source:
            QMessageBox.information(self, "Choose an item", "Select an item from the catalog first.")
            return
        item = CustomItem.create(source.type_id, source.name)
        item.market_group_id = source.market_group_id
        item.native_icon_id = source.icon_id
        self.pack.items.append(item)
        self.compiler.allocate(self.pack)
        self._refresh_item_list()
        self.item_list.setCurrentRow(len(self.pack.items) - 1)
        self._show_page(1)
        self.statusBar().showMessage(
            f"Cloned {source.name} as type {item.target_type_id}", 5000
        )

    def _refresh_item_list(self) -> None:
        selected_id = self.current.item_id if self.current else None
        self.item_list.clear()
        for item in self.pack.items:
            self.item_list.addItem(f"{item.name}\n{item.target_type_id or 'unallocated'}")
        if selected_id:
            for index, item in enumerate(self.pack.items):
                if item.item_id == selected_id:
                    self.item_list.setCurrentRow(index)

    def _select_pack_item(self, row: int) -> None:
        self.current = self.pack.items[row] if 0 <= row < len(self.pack.items) else None
        self.dogma_model.set_item(self.current)
        if not self.current:
            return
        source = self.catalog.by_type_id.get(self.current.source_type_id)
        if source is None:
            # A pack can outlive the client export it was authored against.
            # Bail before touching the editors rather than half-populating them
            # from a source that is no longer resolvable.
            self.statusBar().showMessage(
                f"{self.current.name}: source type "
                f"{self.current.source_type_id} is not in this client's data. "
                "Re-export the client tables or reopen the pack against the "
                "build it was authored on.",
                10000,
            )
            return
        self.name_edit.setText(self.current.name)
        self.description_edit.setPlainText(self.current.description)
        self.market_group.setValue(self.current.market_group_id or 0)
        required_skills = sorted(self.current.required_skills.items())
        self.required_skill_type.setValue(
            required_skills[0][0] if required_skills else 0
        )
        self.required_skill_level.setValue(
            required_skills[0][1] if required_skills else 0
        )
        self.published.setChecked(self.current.published)
        self.ids_label.setText(
            f"type {self.current.target_type_id} · icon {self.current.effective_icon_id} · "
            f"messages {self.current.name_message_id}/{self.current.description_message_id}"
        )
        attributes = self.catalog.attributes_for(self.current.source_type_id)
        for attribute_id, control in self.guided.items():
            control.blockSignals(True)
            control.setValue(self.current.dogma_overrides.get(attribute_id, attributes.get(attribute_id, 0)))
            control.blockSignals(False)
        effects = self.catalog.effects_for(self.current.source_type_id)
        self.effects_view.setPlainText(
            "\n".join(f"Effect {value}" for value in effects)
            + "\n\nV1 preserves these effects exactly. New effects require runtime behavior and are not authored here."
        )
        self._update_compare()
        source_payload = (
            Path(self.current.icon_master).read_bytes()
            if self.current.icon_master and Path(self.current.icon_master).is_file()
            else (
                self.catalog.icon_payload_by_id(self.current.native_icon_id)
                if self.current.native_icon_id is not None
                else self.catalog.icon_payload(source.type_id)
            )
        )
        if source_payload:
            self.icon_payload = forge_icon(source_payload)
            self._show_icon()

    def _guided_changed(self, attribute_id: int, value: float) -> None:
        if self.current:
            self.current.dogma_overrides[attribute_id] = value
            self.dogma_model.set_item(self.current)
            self._update_compare()

    def _apply_fields(self) -> None:
        if not self.current:
            return
        self.current.name = self.name_edit.text().strip()
        self.current.description = self.description_edit.toPlainText()
        self.current.market_group_id = self.market_group.value() or None
        skill_type_id = self.required_skill_type.value()
        skill_level = self.required_skill_level.value()
        self.current.required_skills = (
            {skill_type_id: skill_level}
            if skill_type_id > 0 and skill_level > 0
            else {}
        )
        self.current.published = self.published.isChecked()
        self._refresh_item_list()
        self._update_compare()
        self.statusBar().showMessage("Item fields updated", 4000)

    def _update_compare(self) -> None:
        if not self.current:
            return
        source = self.catalog.by_type_id.get(self.current.source_type_id)
        if source is None:
            return
        value = {
            "base": {
                "typeID": source.type_id,
                "name": source.name,
                "iconID": source.icon_id,
                "marketGroupID": source.market_group_id,
                "effects": self.catalog.effects_for(source.type_id),
            },
            "custom": {
                "typeID": self.current.target_type_id,
                "name": self.current.name,
                "iconID": self.current.effective_icon_id,
                "marketGroupID": self.current.market_group_id,
                "dogmaOverrides": self.current.dogma_overrides,
                "requiredSkills": self.current.required_skills,
                "effects": self.catalog.effects_for(source.type_id),
            },
        }
        self.compare_view.setPlainText(json.dumps(value, indent=2, ensure_ascii=False))

    def _import_icon(self) -> None:
        if not self.current:
            QMessageBox.information(self, "Choose an item", "Create or select a custom item first.")
            return
        filename, _ = QFileDialog.getOpenFileName(self, "Import icon", "", "Images (*.png *.webp)")
        if filename:
            self.current.native_icon_id = None
            self.current.target_icon_id = None
            self.current.icon_master = filename
            self.compiler.allocate(self.pack)
            self._render_icon()

    def _use_selected_native_icon(self) -> None:
        if not self.current:
            QMessageBox.information(
                self, "Choose an item", "Create or select a custom item first."
            )
            return
        rows = self.icon_inventory.selectionModel().selectedIndexes()
        if not rows:
            QMessageBox.information(
                self, "Choose an icon", "Select an icon from the inventory first."
            )
            return
        source_index = self.icon_inventory_proxy.mapToSource(rows[0])
        icon = self.icon_inventory_model.items[source_index.row()]
        if not icon.available:
            QMessageBox.warning(
                self,
                "Icon resource unavailable",
                f"The icon definition exists, but its resource is absent:\n{icon.logical_path}",
            )
            return
        self.current.native_icon_id = icon.icon_id
        self.current.icon_master = None
        payload = self.catalog.icon_payload_by_id(icon.icon_id)
        if payload:
            self.icon_payload = forge_icon(payload)
            self._show_icon()
        self.icon_inventory_status.setText(
            f"Selected icon {icon.icon_id} · {icon.logical_path}"
        )
        self.ids_label.setText(
            f"type {self.current.target_type_id} · icon {self.current.effective_icon_id} · "
            f"messages {self.current.name_message_id}/{self.current.description_message_id}"
        )
        self._update_compare()
        self.statusBar().showMessage(
            f"Using existing client icon {icon.icon_id}", 5000
        )

    def _pick_color(self, target: QLineEdit) -> None:
        color = QColorDialog.getColor(QColor(target.text() or "#ffffff"), self)
        if color.isValid():
            target.setText(color.name())

    def _render_icon(self) -> None:
        if not self.current:
            return
        source = (
            Path(self.current.icon_master).read_bytes()
            if self.current.icon_master and Path(self.current.icon_master).is_file()
            else (
                self.catalog.icon_payload_by_id(self.current.native_icon_id)
                if self.current.native_icon_id is not None
                else self.catalog.icon_payload(self.current.source_type_id)
            )
        )
        if not source:
            return
        try:
            self.icon_payload = forge_icon(
                source,
                tint=self.tint_color.text().strip() or None,
                tint_strength=self.tint_strength.value(),
                frame_color=self.frame_color.text().strip() or None,
                badge_color=self.badge_color.text().strip() or None,
            )
            self._show_icon()
            output = RUNTIME_ROOT / "staging" / f"{self.current.item_id}.png"
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(self.icon_payload)
            self.current.native_icon_id = None
            self.current.target_icon_id = None
            self.current.icon_master = str(output)
            self.compiler.allocate(self.pack)
            self.ids_label.setText(
                f"type {self.current.target_type_id} · icon {self.current.effective_icon_id} · "
                f"messages {self.current.name_message_id}/{self.current.description_message_id}"
            )
        except Exception as exc:
            QMessageBox.warning(self, "Icon render failed", str(exc))

    def _show_icon(self) -> None:
        if not self.icon_payload:
            return
        pixmap64 = QPixmap()
        pixmap64.loadFromData(self.icon_payload)
        self.preview_64.setPixmap(pixmap64.scaled(128, 128, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        small = QPixmap()
        small.loadFromData(preview_icon(self.icon_payload, 32))
        self.preview_32.setPixmap(small.scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _export_icon(self) -> None:
        if not self.icon_payload:
            return
        filename, _ = QFileDialog.getSaveFileName(self, "Export icon", "custom-icon.png", "PNG (*.png)")
        if filename:
            Path(filename).write_bytes(self.icon_payload)

    def _validate(self) -> None:
        try:
            self._apply_fields()
            self.last_intent = self.compiler.build_intent(self.pack, scan_dependencies=True)
            report = self.compiler.validate(self.pack, self.last_intent)
            lines = [
                f"ITEM PACK: {self.pack.name}",
                f"BUILD: {self.catalog.profile.build}",
                f"ITEMS: {len(self.pack.items)}",
                "ITEM ENCODER: " + ("Frontier schema encoders" if self.catalog.profile.is_frontier else
                                    ("Native proof available" if load_item_encoder_proof(self.catalog.profile) else "Proof required")),
                f"GENERAL FSD WORKBENCH: {self.catalog.profile.writable_count}/{len(self.catalog.profile.tables)} tables",
                "",
            ]
            if report.issues:
                for issue in report.issues:
                    prefix = "BLOCK" if issue.blocking else "WARN "
                    lines.append(f"[{prefix}] {issue.code}: {issue.message}")
            else:
                lines.append("[PASS] " + ("Frontier client bundle is ready to compile." if self.catalog.profile.is_frontier else
                                          "Client/server bundle is complete and packageable."))
            if self.last_intent.parity:
                lines.extend(("", "PARITY INTENT", json.dumps(self.last_intent.parity, indent=2)))
            self.validation_view.setPlainText("\n".join(lines))
            self.deploy.setEnabled(report.packageable)
            self._update_gate()
        except Exception as exc:
            self.validation_view.setPlainText(f"[BLOCK] Could not construct item intent: {exc}")
            self.deploy.setEnabled(False)

    def _export_preview(self) -> None:
        if not self.pack.items:
            return
        directory = QFileDialog.getExistingDirectory(self, "Choose preview output folder")
        if directory:
            output = Path(directory) / f"{self.pack.name.replace(' ', '-')}-preview"
            self.compiler.write_preview(self.pack, output)
            self.statusBar().showMessage(f"Wrote non-deployable audit preview to {output}", 6000)

    def _deploy(self) -> None:
        try:
            server_root = default_server_root()
            replacing = active_own_bundle(server_root, self.pack.project_id)
            if replacing:
                question = (
                    f"This pack is already deployed to this target as build "
                    f"{replacing.get('build', 'unknown')}.\n\n"
                    "Roll that build back and deploy this one in its place?\n\n"
                    "The target returns to its pre-bundle state first, so if the "
                    "new build fails to compile you are left with no bundle "
                    "applied rather than the old one."
                )
            else:
                question = (
                    "Create a clean baseline and atomically apply this "
                    + ("Frontier client bundle?\n\nThis adds client data; the game server "
                       "must independently define and grant the custom item."
                       if self.catalog.profile.is_frontier else "client/server/market bundle?")
                )
            if QMessageBox.question(self, "Apply item bundle", question) != QMessageBox.Yes:
                return
            if replacing:
                # Before the compile, never after: prepare_item_bundle
                # transplants into the target's current files, so a bundle built
                # while the old one was applied would carry the old build's
                # records inside the new payload.
                pop_own_active_bundle(server_root, self.pack.project_id)
                self.statusBar().showMessage(
                    "Previous build rolled back; compiling the replacement.", 6000
                )
            output = RUNTIME_ROOT / "staging" / f"bundle-{uuid.uuid4().hex}"
            bundle = prepare_item_bundle(self.pack, self.catalog, output)
            state_path = apply_prepared_bundle(bundle)
            QMessageBox.information(
                self,
                "Bundle applied",
                f"The bundle was applied and recorded at:\n{state_path}\n\n"
                + ("Restart the EVE Frontier client."
                   if self.catalog.profile.is_frontier else
                   "Restart EveJS and the market service before launching the client."),
            )
        except Exception as exc:
            QMessageBox.critical(self, "Deployment blocked", str(exc))

    def _build_market_database(self) -> None:
        batch = (
            default_server_root().parent
            / "tools"
            / "market-seederv2"
            / "BuildMarketSeedV2.bat"
        )
        if not batch.is_file():
            QMessageBox.warning(
                self,
                "Market builder unavailable",
                f"EveJS's market database builder was not found:\n{batch}",
            )
            return
        if QMessageBox.question(
            self,
            "Build market database",
            "Open EveJS's Market Seeder V2 builder now?\n\n"
            "Let it finish, then return here and click Validate pack again.",
        ) != QMessageBox.Yes:
            return
        try:
            os.startfile(str(batch))
            self.statusBar().showMessage(
                "Market builder opened; validate the pack after it completes.",
                8000,
            )
        except OSError as exc:
            QMessageBox.critical(
                self, "Could not open market builder", str(exc)
            )

    def _rollback(self) -> None:
        if QMessageBox.question(
            self,
            "Rollback Item Forge",
            ("Restore this client's original resource files?" if self.catalog.profile.is_frontier else
             "Restore the exact pre-bundle client/server baseline for this target?"),
        ) != QMessageBox.Yes:
            return
        try:
            rollback_active_bundle(default_server_root())
            QMessageBox.information(
                self,
                "Rollback complete",
                "Original hashes were restored and bundle-owned unreferenced payloads were removed.",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Rollback failed", str(exc))

    def _update_gate(self) -> None:
        if self.catalog.profile.is_frontier:
            issues = self.compiler.fsd_compiler.release_gate_issues(["types", "typedogma"])
            self.gate_badge.setText(
                "Frontier client bundle\n"
                + ("Schema proofs available" if not issues else "Native schema proofs required")
                + f"\n\nGeneral FSD\n{self.catalog.profile.writable_count} / {len(self.catalog.profile.tables)}"
            )
            return
        verified = load_item_encoder_proof(self.catalog.profile) is not None
        self.gate_badge.setText(
            "Item compiler gate\n"
            + ("8 / 8 verified\nPackaging unlocked" if verified else "Proof required\nValidate to run")
            + f"\n\nGeneral FSD\n{self.catalog.profile.writable_count} / {len(self.catalog.profile.tables)}"
        )

    def _new_pack(self) -> None:
        if self.pack.items and QMessageBox.question(
            self, "New pack", "Discard the currently open in-memory pack?"
        ) != QMessageBox.Yes:
            return
        self.pack = ItemPack.create(
            "My custom items", self.catalog.profile.build
        )
        self.current = None
        self.project_path = None
        self._refresh_item_list()
        self._refresh_project_library()
        self._show_page(0)

    def _save(self) -> None:
        self._apply_fields()
        filename = str(self.project_path or "")
        if not filename:
            filename, _ = QFileDialog.getSaveFileName(
                self,
                "Save item pack",
                str(PROJECTS_ROOT / f"{self.pack.name}.elysianitempack"),
                "Elysian item packs (*.elysianitempack)",
            )
        if not filename:
            return
        icons = {
            item.item_id: Path(item.icon_master)
            for item in self.pack.items
            if item.icon_master and Path(item.icon_master).is_file()
        }
        self.project_path = save_item_pack(self.pack, Path(filename), icons)
        self._refresh_project_library()
        self.statusBar().showMessage(f"Saved {self.project_path}", 5000)

    def _open(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Open item pack", str(PROJECTS_ROOT), "Elysian item packs (*.elysianitempack)"
        )
        if not filename:
            return
        self._load_project_path(Path(filename))

    def _refresh_project_library(self) -> None:
        if not hasattr(self, "project_library"):
            return
        self.project_library.clear()
        PROJECTS_ROOT.mkdir(parents=True, exist_ok=True)
        selected_row = -1
        current_path = (
            self.project_path.resolve()
            if self.project_path and self.project_path.exists()
            else None
        )
        for row, path in enumerate(
            sorted(
                PROJECTS_ROOT.glob("*.elysianitempack"),
                key=lambda value: value.name.casefold(),
            )
        ):
            try:
                project = load_item_pack(path)
                label = f"{project.name}\n{len(project.items)} item(s) · {path.name}"
                tooltip = (
                    f"{path}\nBuild {project.build} · "
                    f"project {project.project_id}"
                )
            except Exception as exc:
                label = f"{path.name}\nUnreadable item pack"
                tooltip = f"{path}\n{exc}"
            entry = QListWidgetItem(label)
            entry.setData(Qt.UserRole, str(path))
            entry.setToolTip(tooltip)
            self.project_library.addItem(entry)
            if current_path and path.resolve() == current_path:
                selected_row = row
        if selected_row >= 0:
            self.project_library.setCurrentRow(selected_row)

    def _open_library_project(self) -> None:
        entry = self.project_library.currentItem()
        if entry is None:
            QMessageBox.information(
                self,
                "Choose an item pack",
                "Select a pack from the Project Library first.",
            )
            return
        self._load_project_path(Path(str(entry.data(Qt.UserRole))))

    def _load_project_path(self, path: Path) -> None:
        path = Path(path)
        if not path.is_file():
            QMessageBox.warning(
                self,
                "Item pack missing",
                f"The selected item pack no longer exists:\n{path}",
            )
            self._refresh_project_library()
            return
        extract = RUNTIME_ROOT / "staging" / path.stem
        self.pack = load_item_pack(path, extract)
        self.project_path = path
        self.current = None
        self._refresh_item_list()
        self._refresh_project_library()
        if self.pack.items:
            self.item_list.setCurrentRow(0)
        self._show_page(1)
        self.statusBar().showMessage(
            f"Opened {self.pack.name} ({len(self.pack.items)} items)", 5000
        )


def run() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Elysian Item Forge")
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
    window = ItemForgeWindow()
    window.show()
    return app.exec()
