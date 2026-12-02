from __future__ import annotations

import html
import json
import os
import sys
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QSize, Qt
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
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
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from elysian_fsd.ownership import active_owner, target_key
from elysian_fsd.evejs import (
    configured_serenity_root,
    load_suite_config,
    repository_root,
    save_suite_config,
)

from ..audit import SEED_CATEGORIES, SerenityAuditor
from ..i18n import UI_LANGUAGES, Translator
from ..fitting_runtime import (
    SERVER_PATCH_PROJECT_ID,
    fitting_runtime_status,
)
from ..models import ImportAudit, ModelledTypeAudit, ModuleAudit
from ..reporting import write_audit
from ..selection import TypeSelection
from .icons import IconSource


# The order categories are offered in, and what each one is called on screen.
# `SEED_CATEGORIES` is the authority for WHICH categories exist; this only
# names and orders them, so a category added there shows up here unnamed
# rather than silently missing. The strings are English source text and go
# through the translator at render time, so a new category reads in English
# under a non-English UI rather than not appearing.
CATEGORY_LABELS: dict[int, tuple[str, str]] = {
    6: ("Ships", "the only category EveJS reads hull tables for"),
    18: ("Drones", ""),
    87: ("Fighters", "each also needs its abilities in two stores"),
    65: ("Structures", ""),
    22: ("Deployables", "mobile tractor units"),
}

TYPE_ROLE = Qt.UserRole
KIND_ROLE = Qt.UserRole + 1

# Top-level sections whose check state cascades to their rows and whose
# tri-state is derived back from them. A category of modelled types, and the
# seeded modules -- everything the selection file is allowed to name.
CHECKABLE_SECTION_KINDS = frozenset(
    {"category", "modules-selectable", "charges-selectable"}
)


REPO_ROOT = repository_root(Path(__file__).resolve())
DEFAULT_SOURCE = configured_serenity_root(REPO_ROOT)
RUNTIME_ROOT = Path(__file__).resolve().parents[2] / "runtime"


def _size(value: int) -> str:
    amount = float(value)
    for suffix in ("B", "KB", "MB", "GB"):
        if amount < 1024.0 or suffix == "GB":
            return f"{amount:,.1f} {suffix}"
        amount /= 1024.0
    return f"{value:,} B"


# The detail panel's palette. Kept beside the builders that use it rather than
# in the window stylesheet: Qt's rich text engine reads inline attributes on
# the fragment it is given and not the widget's own sheet.
DETAIL_TEXT = "#d8e8ef"
DETAIL_MUTED = "#8cbfd9"
DETAIL_HEADING = "#bfe9f7"
DETAIL_RULE = "#284554"
DETAIL_GOOD = "#74e39a"
DETAIL_WARN = "#ffc46b"
DETAIL_BAD = "#ff7777"

# How many IDs a record row spells out before it stops counting. A graphics
# closure can name hundreds, and the number is the useful part past a dozen.
DETAIL_ID_LIMIT = 14


def _plain(value: str) -> str:
    return html.escape(str(value), quote=False)


def _prose(value: str) -> str:
    """Client blurb text as safe markup.

    The descriptions carry `<b>` and `<i>` and nothing else, so everything is
    escaped and those two are handed back. A tag the client adds later renders
    as its own text rather than as markup this panel did not intend.
    """

    text = html.escape(value, quote=False)
    for tag in ("b", "i"):
        text = text.replace(f"&lt;{tag}&gt;", f"<{tag}>")
        text = text.replace(f"&lt;/{tag}&gt;", f"</{tag}>")
    return text.replace("\r\n", "\n").replace("\n", "<br>")


def _document(body: str) -> str:
    return (
        f'<body style="color: {DETAIL_TEXT}; font-family: \'Segoe UI\', '
        f'sans-serif; font-size: 13px;">{body}</body>'
    )


def _header(
    icon: str,
    name: str,
    subtitle: str,
    status: tuple[str, str],
    description: str,
) -> str:
    label, colour = status
    blurb = (
        f'<p style="color: {DETAIL_MUTED};">{_prose(description)}</p>'
        if description
        else ""
    )
    return (
        '<table width="100%" cellspacing="0" cellpadding="0"><tr>'
        f'{icon}<td valign="middle">'
        f'<div style="font-size: 20px; font-weight: 700; color: #eaf7ff;">'
        f"{_plain(name)}</div>"
        f'<div style="color: {DETAIL_MUTED};">{_plain(subtitle)}</div>'
        f'<div style="color: {colour}; font-weight: 700;">{_plain(label)}'
        "</div></td></tr></table>"
        f'<hr style="color: {DETAIL_RULE};">{blurb}'
    )


def _note(text: str) -> str:
    return (
        f'<p style="color: {DETAIL_MUTED}; font-style: italic;">'
        f"{_plain(text)}</p>"
    )


def _section(title: str, rows: str, colour: str = DETAIL_HEADING) -> str:
    return (
        f'<p style="color: {colour}; font-weight: 700; margin-bottom: 2px;">'
        f"{_plain(title)}</p>"
        f'<table width="100%" cellspacing="0" cellpadding="4">{rows}</table>'
    )


def _facts(rows: list[tuple[str, str]]) -> str:
    cells = "".join(
        f'<tr><td width="42%" style="color: {DETAIL_MUTED};">{_plain(label)}'
        f"</td><td>{_plain(value)}</td></tr>"
        for label, value in rows
    )
    return f'<table width="100%" cellspacing="0" cellpadding="4">{cells}</table>'


def _records(title: str, records: dict[str, list[int]]) -> str:
    if not records:
        return ""
    rows = ""
    for table, values in records.items():
        shown = ", ".join(map(str, values[:DETAIL_ID_LIMIT]))
        if len(values) > DETAIL_ID_LIMIT:
            shown += f" … +{len(values) - DETAIL_ID_LIMIT:,} more"
        rows += (
            f'<tr><td width="42%" valign="top">{_plain(table)}'
            f'<span style="color: {DETAIL_MUTED};"> · {len(values):,}</span>'
            f'</td><td style="color: {DETAIL_MUTED};">{_plain(shown)}</td></tr>'
        )
    return _section(title, rows)


class SerenityImporterWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.audit: ImportAudit | None = None
        self.icons: IconSource | None = None
        self.type_items: dict[int, QTreeWidgetItem] = {}
        # Modules that follow a hull, and modules chosen in their own right.
        # Kept apart because only the second contributes to the selection.
        self.module_items: dict[int, QTreeWidgetItem] = {}
        self.selectable_module_items: dict[int, QTreeWidgetItem] = {}
        self.server_patch_items: dict[str, QTreeWidgetItem] = {}
        # The one switch that is not a type ID: the Serenity liveries for
        # hulls the target already flies. Held as the section header itself,
        # because "all or nothing" is exactly a section with no checkable rows
        # under it -- and reading the state off the row the operator clicked
        # means there is no second copy of it to fall out of step.
        self.target_hull_skin_item: QTreeWidgetItem | None = None
        # Which operation the one patch button currently offers. Set from the
        # ownership record on every refresh, so the click handler never has to
        # re-derive it from the label.
        self._patch_action = "apply"
        self._report_bundle_warnings = True
        # Guards the check-propagation handler against its own writes: setting
        # a child's state to match its category re-enters `itemChanged`.
        self._syncing = False
        self.process: QProcess | None = None
        self.command_queue: list[list[str]] = []
        # The English source label of the running operation. Kept in English
        # because it is also what gets re-translated on a language change:
        # storing the rendered text would freeze a running build's label in
        # whatever language it started in.
        self.command_label = ""
        # What the progress line currently says, as an English source string
        # and its arguments, for the same reason.
        self._progress_state: tuple[str, dict[str, object]] = ("Ready.", {})
        self.bundle_path = self._latest_bundle()
        self._translator = Translator(self._saved_language())
        self.setWindowTitle("Elysian Serenity Importer")
        self.resize(1500, 980)
        self._build()
        self._refresh_installation_status()

    def _tr(self, text: str, **values: object) -> str:
        """Translate an English source string. Named around Qt's own `tr`."""

        return self._translator(text, **values)

    @staticmethod
    def _saved_language() -> str:
        """The language last chosen, from the shared suite config.

        A bad or absent value is not an error: `Translator` falls back to
        English, which is what an unconfigured install should show anyway.
        """

        try:
            return str(load_suite_config(REPO_ROOT).get("uiLanguage") or "en")
        except Exception:
            return "en"

    def _choose_language(self, index: int) -> None:
        code = self.language_box.itemData(index)
        if not code or code == self._translator.code:
            return
        self._translator = Translator(str(code))
        try:
            save_suite_config(REPO_ROOT, {"uiLanguage": self._translator.code})
        except Exception:
            # A config that cannot be written is a lost preference, not a
            # reason to refuse the language the user just picked.
            pass
        self._retranslate()

    def _build(self) -> None:
        root = QWidget()
        layout = QVBoxLayout(root)
        title_row = QHBoxLayout()
        title = QLabel("SERENITY IMPORTER")
        title.setStyleSheet("font-size: 28px; font-weight: 800;")
        title_row.addWidget(title)
        title_row.addStretch()
        self.language_label = QLabel()
        title_row.addWidget(self.language_label)
        # Populated once with each language written in itself, so the list is
        # legible no matter which language the window is currently speaking.
        self.language_box = QComboBox()
        for language in UI_LANGUAGES:
            self.language_box.addItem(language.label, language.code)
        self.language_box.setCurrentIndex(
            max(self.language_box.findData(self._translator.code), 0)
        )
        self.language_box.currentIndexChanged.connect(self._choose_language)
        title_row.addWidget(self.language_box)
        self.subtitle = QLabel()
        self.subtitle.setStyleSheet("color: #8cbfd9; font-size: 14px;")
        layout.addLayout(title_row)
        layout.addWidget(self.subtitle)

        source_row = QHBoxLayout()
        self.source_label = QLabel()
        source_row.addWidget(self.source_label)
        self.source = QLineEdit(str(DEFAULT_SOURCE or ""))
        source_row.addWidget(self.source, 1)
        self.browse_button = QPushButton()
        self.browse_button.clicked.connect(self._browse)
        source_row.addWidget(self.browse_button)
        self.audit_button = QPushButton()
        self.audit_button.clicked.connect(self._audit)
        source_row.addWidget(self.audit_button)
        layout.addLayout(source_row)

        self.summary = QLabel()
        # Wrapped because the headline can grow a second paragraph when the
        # audit found nothing to import and has to say why.
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet(
            "background: #13212b; border: 1px solid #284554; "
            "padding: 10px; font-weight: 600;"
        )
        layout.addWidget(self.summary)
        self.installation_status = QLabel()
        self.installation_status.setStyleSheet(
            "background: #151b26; border: 1px solid #3b4761; "
            "padding: 10px; color: #d9cfff; font-weight: 600;"
        )
        layout.addWidget(self.installation_status)

        toolbar = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        self.filter.setMaximumWidth(320)
        toolbar.addWidget(self.filter)
        # Keyed by their English source text, which is what `_retranslate`
        # feeds back through the translator.
        self.toolbar_buttons: dict[str, QPushButton] = {}
        for label, handler in (
            ("Select all", self._select_all),
            ("Select none", self._select_none),
            ("Invert", self._invert_selection),
        ):
            button = QPushButton()
            button.clicked.connect(handler)
            toolbar.addWidget(button)
            self.toolbar_buttons[label] = button
        toolbar.addStretch()
        self.selection_label = QLabel()
        self.selection_label.setStyleSheet(
            "color: #bfe9f7; font-weight: 700;"
        )
        toolbar.addWidget(self.selection_label)
        layout.addLayout(toolbar)

        split = QSplitter()
        self.tree = QTreeWidget()
        self.tree.setColumnCount(5)
        self.tree.setIconSize(QSize(40, 40))
        self.tree.setUniformRowHeights(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.header().setSectionResizeMode(
            0, QHeaderView.Stretch
        )
        for column in range(1, 5):
            self.tree.header().setSectionResizeMode(
                column, QHeaderView.ResizeToContents
            )
        self.tree.currentItemChanged.connect(self._show_selected)
        self.tree.itemChanged.connect(self._item_checked)
        split.addWidget(self.tree)
        self.details = QTextEdit()
        self.details.setReadOnly(True)
        self.details.setMinimumWidth(430)
        split.addWidget(self.details)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        layout.addWidget(split, 1)

        footer = QHBoxLayout()
        self.export_button = QPushButton()
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self._export)
        footer.addWidget(self.export_button)
        footer.addStretch()
        self.build_button = QPushButton()
        self.build_button.clicked.connect(self._build_pack)
        footer.addWidget(self.build_button)
        # Between building and installing, because that is where it sits in
        # practice: the patches are what a pack could not carry, and this is
        # the way to put them in without one.
        self.patch_button = QPushButton()
        self.patch_button.clicked.connect(self._toggle_server_patches)
        footer.addWidget(self.patch_button)
        self.apply_button = QPushButton()
        self.apply_button.clicked.connect(self._apply_pack)
        footer.addWidget(self.apply_button)
        self.verify_button = QPushButton()
        self.verify_button.clicked.connect(self._verify_pack)
        footer.addWidget(self.verify_button)
        self.remove_button = QPushButton()
        self.remove_button.clicked.connect(self._remove_pack)
        footer.addWidget(self.remove_button)
        # Beside Remove because it is the same act on a record kept somewhere
        # else, and separate from it because the two differ in what they can
        # promise: this one reaches into another EveJS folder, and says so.
        self.foreign_button = QPushButton()
        self.foreign_button.clicked.connect(self._remove_foreign_pack)
        footer.addWidget(self.foreign_button)
        layout.addLayout(footer)

        progress_row = QHBoxLayout()
        self.progress_label = QLabel()
        progress_row.addWidget(self.progress_label)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        progress_row.addWidget(self.progress, 1)
        layout.addLayout(progress_row)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(2500)
        self.console.setMaximumHeight(190)
        layout.addWidget(self.console)
        self.setCentralWidget(root)
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background: #0b1218; color: #d8e8ef; }
            QLineEdit, QTextEdit, QPlainTextEdit, QTreeWidget {
                background: #101c24; border: 1px solid #284554;
                selection-background-color: #176d8f;
            }
            /* The row has to be at least as tall as the icon it carries, or
               the 40px render is squeezed into the height of a line of text.
               setUniformRowHeights is on, so this floor applies to every row
               including the category headers that carry no icon. */
            QTreeWidget::item { padding: 4px 2px; min-height: 44px; }
            QTreeWidget::item:selected { background: #14384a; }
            /* Styling the indicator at all replaces the native check mark, so
               checked is a filled box rather than a tick. Against this
               background that reads better than the platform glyph did. */
            QTreeWidget::indicator {
                width: 18px; height: 18px; margin-right: 8px;
                border: 1px solid #4d7d94; border-radius: 3px;
                background: #0d1a22;
            }
            QTreeWidget::indicator:hover { border: 1px solid #6fd2f2; }
            QTreeWidget::indicator:checked {
                background: #35c0e8; border: 1px solid #9ae6ff;
            }
            QTreeWidget::indicator:indeterminate {
                background: #176d8f; border: 1px solid #6fd2f2;
            }
            QTreeWidget::indicator:disabled {
                background: #162026; border: 1px solid #2b3a42;
            }
            QPushButton {
                background: #176d8f; border: 1px solid #329bc2;
                padding: 7px 12px; font-weight: 600;
            }
            QPushButton:disabled { background: #202a30; color: #6f7d84; }
            QComboBox {
                background: #101c24; border: 1px solid #284554;
                padding: 5px 10px; min-width: 110px;
            }
            QComboBox QAbstractItemView {
                background: #101c24; border: 1px solid #284554;
                selection-background-color: #176d8f;
            }
            QHeaderView::section {
                background: #162732; color: #bfe9f7; padding: 6px;
                border: 0; border-right: 1px solid #284554;
            }
            """
        )
        self._retranslate()

    def _retranslate(self) -> None:
        """Re-render every string the window owns, in the current language.

        Called once at the end of `_build` and again on every language change,
        which is why `_build` sets no text of its own: one place renders each
        string, so a language switch cannot leave a widget behind in the
        language it was created in.

        Nothing here rebuilds the tree. The rows are updated in place because
        a rebuild would discard the check states, and a language choice must
        never change what a build carries.
        """

        self.subtitle.setText(
            self._tr(
                "Native cross-build FSD + SOF migration. Import the ships, "
                "not the regressions."
            )
        )
        self.language_label.setText(self._tr("Language"))
        self.source_label.setText(self._tr("Serenity client or EveJS folder"))
        self.source.setPlaceholderText(
            self._tr(
                "Choose the Serenity EVE/tq folder, EVE folder, or its "
                "EveJS folder"
            )
        )
        self.browse_button.setText(self._tr("Browse"))
        self.audit_button.setText(self._tr("Audit Serenity ships"))
        self.filter.setPlaceholderText(
            self._tr("Filter by name, group or type ID…")
        )
        for label, button in self.toolbar_buttons.items():
            button.setText(self._tr(label))
        self.tree.setHeaderLabels(
            [
                self._tr(column)
                for column in (
                    "Type",
                    "Group",
                    "Type ID",
                    "New assets",
                    "Status",
                )
            ]
        )
        self.export_button.setText(self._tr("Export audit JSON"))
        self.build_button.setText(self._tr("Build verified Serenity pack"))
        self.build_button.setToolTip(
            self._tr(
                "Compile FSD, localization, Info Bubbles, native SOF, server "
                "authority, market data, assets, and the removable bundle."
            )
        )
        self.apply_button.setText(self._tr("Install prepared pack"))
        self.verify_button.setText(self._tr("Verify installed pack"))
        self.remove_button.setText(self._tr("Remove Serenity only"))
        self.foreign_button.setText(
            self._tr("Remove a layer from another folder…")
        )
        self.foreign_button.setToolTip(
            self._tr(
                "Two EveJS folders can be pointed at one EVE client. A layer "
                "applied from the other folder is written into that shared "
                "client, and its record stays behind in the folder that "
                "applied it, so this one cannot see it. Point this at that "
                "folder to remove the layer whole."
            )
        )
        self.console.setPlaceholderText(
            self._tr(
                "Compiler, native verification, deployment, and rollback "
                "output."
            )
        )
        self.progress_label.setText(self._render_progress())
        self._refresh_summary()
        self._retranslate_tree()
        # Covers the installation status line, the patch button and the patch
        # rows, all of which are rendered from live state rather than stored.
        self._refresh_installation_status()
        self._update_selection_summary()
        self._show_selected(self.tree.currentItem())

    def _retranslate_tree(self) -> None:
        """Re-label the rows in place, keeping every check state.

        The module rows' status column is left alone: it says which hulls a
        module follows, and `_update_selection_summary` is the one place that
        decides that. It runs straight after this.
        """

        if self.audit is None:
            return
        self._syncing = True
        try:
            for index in range(self.tree.topLevelItemCount()):
                parent = self.tree.topLevelItem(index)
                self._retranslate_section(parent)
            for entry in self.audit.modelled:
                item = self.type_items.get(entry.source_type_id)
                if item is None:
                    continue
                item.setText(0, self._display(entry, "name"))
                item.setText(1, self._display(entry, "groupName"))
                item.setText(
                    4,
                    self._tr("Ready")
                    if entry.compatible
                    else self._tr("BLOCKED"),
                )
            for module in self.audit.modules:
                item = self.module_items.get(
                    module.source_type_id
                ) or self.selectable_module_items.get(module.source_type_id)
                if item is None:
                    continue
                item.setText(0, self._display(module, "name"))
                item.setText(1, self._display(module, "groupName"))
        finally:
            self._syncing = False

    def _retranslate_section(self, parent: QTreeWidgetItem) -> None:
        kind = parent.data(0, KIND_ROLE)
        if kind == "category":
            parent.setText(0, self._category_heading(parent.data(0, TYPE_ROLE)))
        elif kind == "modules-selectable":
            parent.setText(
                0,
                self._tr(
                    "Modules  —  category 7, faction modules and precursor "
                    "rigs, chosen in their own right"
                ),
            )
        elif kind == "charges-selectable":
            parent.setText(
                0,
                self._tr(
                    "Charges  —  category 8, Serenity ammunition; no model, "
                    "so each brings only its icon"
                ),
            )
        elif kind == "modules":
            parent.setText(
                0,
                self._tr(
                    "Hull-restricted modules  —  not selectable, each one "
                    "follows the hull it fits"
                ),
            )
        elif kind == "skins":
            parent.setText(
                0,
                self._tr(
                    "SKINs  —  not selectable, each one follows the hull it "
                    "dresses"
                ),
            )
            self._retranslate_skin_hulls(parent, localize_names=True)
        elif kind == "target-hull-skins":
            skins, hulls, structures = parent.data(0, TYPE_ROLE)
            parent.setText(
                0,
                self._tr(
                    "Serenity SKINs for hulls you already have  —  all or "
                    "nothing, off by default"
                ),
            )
            parent.setText(
                1,
                self._tr(
                    "{skins} SKINs across {hulls} hulls, {structures} of them "
                    "structure liveries with no known way to wear them",
                    skins=skins,
                    hulls=hulls,
                    structures=structures,
                ),
            )
            # The hull names here are the TARGET's own en-us text, not this
            # import's, so there is nothing to re-resolve -- only the counted
            # label and the per-row status are the window's own words.
            self._retranslate_skin_hulls(parent, localize_names=False)
        elif kind == "shared":
            parent.setText(0, self._tr("Generated data changes"))
            parent.setText(
                1, self._tr("Follows selected types; not selectable")
            )
            for index in range(parent.childCount()):
                child = parent.child(index)
                child.setText(0, self._tr("Turret dogma data overlay"))
                child.setText(
                    1,
                    self._tr(
                        "Serenity powergrid on turrets the target already has"
                    ),
                )
        elif kind == "server-patches":
            parent.setText(0, self._tr("Server code patches"))
            parent.setText(
                1,
                self._tr(
                    "Carried by an import, or applied on their own from the "
                    "button"
                ),
            )

    def _retranslate_skin_hulls(
        self, parent: QTreeWidgetItem, *, localize_names: bool
    ) -> None:
        """Relabel a skin section's rows in place, keeping their state.

        Rebuilt rows would drop the expansion state, and a language is a view.
        The skin names themselves are the client's internal names, which are
        not localized in any build, so they stay put; the status column is not
        blanked but re-derived, because a structure livery and an unresolved
        faction are two different notes on the same column.
        """

        for index in range(parent.childCount()):
            hull_item = parent.child(index)
            if localize_names:
                type_id = hull_item.data(0, TYPE_ROLE)
                entry = next(
                    (
                        value
                        for value in (self.audit.modelled if self.audit else [])
                        if value.source_type_id == type_id
                    ),
                    None,
                )
                if entry is not None:
                    hull_item.setText(0, self._display(entry, "name"))
            hull_item.setText(1, self._skin_count_label(hull_item.childCount()))
            for child_index in range(hull_item.childCount()):
                child = hull_item.child(child_index)
                if not child.text(1):
                    continue
                child.setText(
                    1,
                    self._tr("default livery")
                    if child.toolTip(0)
                    else self._tr("structure livery, cannot be worn"),
                )

    def _category_heading(self, category_id: int) -> str:
        label, note = CATEGORY_LABELS.get(
            category_id,
            (SEED_CATEGORIES.get(category_id, str(category_id)), ""),
        )
        heading = (
            f"{self._tr(label)}  —  "
            f"{self._tr('category {category}', category=category_id)}"
        )
        return heading + (f", {self._tr(note)}" if note else "")

    def _display(
        self, entry: ModelledTypeAudit | ModuleAudit, field: str
    ) -> str:
        """A type's name, group or blurb in the language the window speaks.

        The audit's English is both the default and the fallback, per field:
        a Serenity type whose Chinese name exists but whose Chinese blurb does
        not shows the Chinese name beside the English text rather than an
        empty panel. Russian resolves to English here by design -- the
        Serenity client ships no Russian FSD localization, so there is nothing
        truthful to show but the English the client itself carries.
        """

        english = {
            "name": entry.name,
            "groupName": entry.group_name,
            "description": entry.description,
        }[field]
        language = self._translator.name_language
        if language is None:
            return english
        return entry.localized.get(language, {}).get(field) or english

    def _set_progress(self, template: str, **values: object) -> None:
        """Say what the window is doing, and remember how it was said.

        The English source string is kept rather than the rendered text, so a
        language switch mid-build re-says the current state instead of leaving
        the previous language's sentence sitting under the progress bar.
        """

        self._progress_state = (template, values)
        self.progress_label.setText(self._render_progress())

    def _render_progress(self) -> str:
        template, values = self._progress_state
        rendered = dict(values)
        # `label` is always another of our own source strings -- the name of
        # the running operation -- so it is translated rather than pasted in.
        if "label" in rendered:
            rendered["label"] = self._tr(str(rendered["label"]))
        return self._tr(template, **rendered)

    def _optional(self, value: object) -> str:
        return self._tr("none") if value is None else _plain(value)

    def _messages(
        self, title: str, values: list[str], colour: str
    ) -> str:
        """A warning or blocker list, under an already-translated title.

        The messages themselves stay in the language the auditor wrote them
        in. They name tables, IDs and hook sites, and a translated blocker
        would be a different string from the one an exported audit or a build
        log carries.
        """

        if not values:
            return ""
        rows = "".join(
            f'<tr><td style="color: {colour};">• {_plain(value)}</td></tr>'
            for value in values
        )
        return _section(
            self._tr("{title} ({count})", title=title, count=len(values)),
            rows,
            colour,
        )

    @staticmethod
    def _latest_bundle() -> Path | None:
        root = RUNTIME_ROOT / "bundles"
        if not root.is_dir():
            return None
        candidates = sorted(
            (
                path
                for path in root.iterdir()
                if (path / "prepared-bundle.json").is_file()
            ),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        return candidates[0] if candidates else None

    def _refresh_installation_status(self) -> None:
        # Read once and hand around: the patch rows and the patch button are
        # two views of the same files, and they must never disagree.
        statuses = fitting_runtime_status(REPO_ROOT / "server")
        self._refresh_server_patch_statuses(statuses)
        owner = active_owner(target_key(REPO_ROOT / "server"))
        application = owner.get("application") if owner else None
        project = owner.get("projectId") if owner else None
        # Both layers carry this application name; only the project tells them
        # apart, and every button below is about one of them and not the other.
        patch_layer = (
            application == "Elysian Serenity Importer"
            and project == SERVER_PATCH_PROJECT_ID
        )
        import_layer = (
            application == "Elysian Serenity Importer" and not patch_layer
        )
        if import_layer or patch_layer:
            parent = (owner.get("parentInstallation") or {}).get(
                "application"
            ) or self._tr("none")
            bundle = str(owner.get("bundleId", ""))[:12]
            if import_layer:
                template = (
                    "INSTALLED · Serenity native ship layer is active · "
                    "parent preserved: {parent} · bundle {bundle}"
                )
            else:
                template = (
                    "PATCHED · Serenity server fitting rules are installed "
                    "on their own, with no ships · "
                    "parent preserved: {parent} · bundle {bundle}"
                )
            self.installation_status.setText(
                self._tr(template, parent=parent, bundle=bundle)
            )
        elif owner:
            self.installation_status.setText(
                self._tr(
                    "TARGET OWNER · {application} · Serenity will layer on "
                    "top of it.",
                    application=application or self._tr("unknown"),
                )
            )
        else:
            self.installation_status.setText(
                self._tr(
                    "TARGET UNOWNED · Serenity can be installed as a root "
                    "layer."
                )
            )
        busy = self.process is not None or bool(self.command_queue)
        self.audit_button.setEnabled(not busy)
        # A blocked type can no longer stop a build, because it can no longer
        # be selected: the gate moved from "the audit found nothing blocked"
        # to "nothing blocked is in scope". Deselecting the blocker is now a
        # real answer, where before one refused type refused the whole import.
        self.build_button.setEnabled(
            not busy
            and not import_layer
            and self.audit is not None
            and bool(self._selected_type_ids())
        )
        self.apply_button.setEnabled(
            not busy
            and not import_layer
            and self.bundle_path is not None
            # A patch-only layer is a different project, so a full import may
            # sit on top of it and unwind in the usual order.
            and (
                owner is None
                or patch_layer
                or application == "Elysian Item Forge"
            )
        )
        self.verify_button.setEnabled(not busy and import_layer)
        self.remove_button.setEnabled(not busy and import_layer)
        # Off exactly when Remove is on. A layer this folder owns is removed
        # with the button that owns it, and offering both would be offering a
        # choice about which record is authoritative, which there is not.
        self.foreign_button.setEnabled(not busy and not import_layer)
        self._refresh_patch_button(statuses, busy=busy, patch_layer=patch_layer)

    @staticmethod
    def _missing_server_patches(
        statuses: list[dict[str, str]]
    ) -> list[dict[str, str]]:
        """Patches this tool could install and the target does not have.

        "Incomplete" is left out on purpose: the adapter refuses a mixed hook
        state rather than guessing at it, so offering to apply one would be
        offering a button that always fails.
        """

        return [
            patch
            for patch in statuses
            if patch["status"] == "Not applied yet"
        ]

    def _refresh_patch_button(
        self,
        statuses: list[dict[str, str]],
        *,
        busy: bool,
        patch_layer: bool,
    ) -> None:
        """One button, two operations, decided by what the target holds.

        Three states rather than two, because a tool update can add a patch to
        a layer somebody already applied. While that layer is the active owner
        and nothing is missing, removing it is the only thing this button can
        honestly offer. When something *is* missing, applying it replaces the
        layer in place — one action, not a remove the operator has to know to
        do first, followed by an apply.
        """

        missing = self._missing_server_patches(statuses)
        if patch_layer and not missing:
            self._patch_action = "remove"
            self.patch_button.setText(self._tr("Remove server patches"))
            self.patch_button.setToolTip(
                self._tr(
                    "Restore the server source exactly as it was before "
                    "these patches were applied."
                )
            )
            self.patch_button.setEnabled(not busy)
            return
        self._patch_action = "apply"
        if patch_layer:
            self.patch_button.setText(self._tr("Update server patches"))
            self.patch_button.setToolTip(
                self._tr(
                    "Replace the installed layer with one that also carries "
                    "{patches}. The current layer is removed first, so the "
                    "server source is restored and re-patched from a single "
                    "baseline.",
                    patches=", ".join(patch["name"] for patch in missing),
                )
            )
            self.patch_button.setEnabled(not busy)
            return
        self.patch_button.setText(self._tr("Apply missing server patches"))
        if missing:
            # The patch names stay as the adapter reports them. They name hook
            # sites in EveJS source, so translating them would make the button
            # disagree with the file it edits.
            tooltip = self._tr(
                "Install {patches} as their own removable layer, without "
                "importing any ships.",
                patches=", ".join(patch["name"] for patch in missing),
            )
        else:
            tooltip = self._tr(
                "Every fitting rule this tool installs is already in the "
                "target, or its hook site is in a state the adapter refuses "
                "to guess at."
            )
        self.patch_button.setToolTip(tooltip)
        self.patch_button.setEnabled(not busy and bool(missing))

    def _browse(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self,
            self._tr("Choose Serenity client or EveJS folder"),
            self.source.text() or str(Path.home()),
        )
        if selected:
            self.source.setText(selected)
            save_suite_config(
                REPO_ROOT, {"serenityClientPath": str(Path(selected).resolve())}
            )

    def _audit(self) -> None:
        if not self.source.text().strip():
            QMessageBox.information(
                self,
                self._tr("Choose Serenity client"),
                self._tr(
                    "Choose the Serenity EVE/tq folder, EVE folder, or its "
                    "EveJS folder first."
                ),
            )
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.audit = SerenityAuditor(
                Path(self.source.text()), REPO_ROOT
            ).run()
        except Exception as exc:
            QMessageBox.critical(
                self, self._tr("Serenity audit failed"), str(exc)
            )
            return
        finally:
            QApplication.restoreOverrideCursor()
        report = self.audit
        try:
            self.icons = IconSource(
                Path(report.source.client_root),
                Path(report.source.export_root),
            )
        except Exception:
            # Art is a convenience. A source client this window cannot read
            # icons out of still audits, still selects and still builds.
            self.icons = None
        self._refresh_summary()
        self._populate_tree(report)
        self.export_button.setEnabled(True)
        self._update_selection_summary()
        self._refresh_installation_status()

    def _refresh_summary(self) -> None:
        """The headline, rendered from the audit rather than remembered.

        Recomputed rather than stored because a language change has to be able
        to re-say it, and the audit is the only thing that knows the numbers.
        """

        report = self.audit
        if report is None:
            self.summary.setText(self._tr("No source audit has been run."))
            return
        # An empty seed is not a possible result against a clean target: every
        # one of these categories has Serenity-exclusive published content, and
        # the audit only drops a type because the target already has its ID.
        # So nothing to import means the target already contains it all, and
        # the one way that happens without this folder knowing is a client
        # shared with another EveJS folder that imported into it. Said here
        # rather than left as an empty tree, which reads like a broken tool.
        note = (
            ""
            if report.modelled
            else "\n"
            + self._tr(
                "Nothing to import: the target already contains every "
                "modelled type this source offers. If you did not import "
                "them here, the EVE client may carry a layer applied from "
                "another EveJS folder — its record stays in that folder, so "
                "this one reads the target as unowned. "
                "\"Remove a layer from another folder…\" takes it off."
            )
        )
        # Its own sentence rather than another placeholder in the line below,
        # so the existing translations keep working, and absent entirely when
        # a bundle carries no skins -- which most do not. A skin is not
        # selectable, so this reports rather than offers.
        skins_note = ""
        # The imported-hull ground only: this sentence is about the hulls the
        # line above just counted. The liveries for the target's own hulls are
        # a switch rather than a consequence, so they are described by their
        # own section header instead of being folded in here.
        followers = [
            skin for skin in report.skins if "imported-hull" in skin.origins
        ]
        if followers:
            skins_note = "\n" + self._tr(
                "{skins} SKINs for {hulls} of these hulls, with "
                "{licences} licences.",
                skins=len(followers),
                hulls=len(
                    {hull for skin in followers for hull in skin.ship_type_ids}
                ),
                licences=len(
                    {
                        licence
                        for skin in followers
                        for licence in skin.license_type_ids
                    }
                ),
            )
            unresolved = [
                skin for skin in followers if not skin.sof_faction_resolved
            ]
            if unresolved:
                skins_note += " " + self._tr(
                    "{count} will render in the hull's default livery: the "
                    "target has no SOF faction for them.",
                    count=len(unresolved),
                )
        self.summary.setText(
            self._tr(
                "Source {source_version}/{source_build} ({region}) → target "
                "{target_version}/{target_build}: {modelled} published "
                "Serenity-only types, {compatible} dependency-compatible, "
                "{module_ready} of {module_total} hull-restricted modules, "
                "{size} of source-only asset references.",
                source_version=report.source.version,
                source_build=report.source.build,
                region=report.source.region,
                target_version=report.target.version,
                target_build=report.target.build,
                modelled=len(report.modelled),
                compatible=report.compatible_count,
                module_ready=len(report.compatible_modules),
                module_total=len(report.modules),
                size=_size(
                    sum(entry.source_only_bytes for entry in report.modelled)
                ),
            )
            + skins_note
            + note
        )

    def _populate_tree(self, report: ImportAudit) -> None:
        """One category section per seed category, then what follows them.

        Categories come from `SEED_CATEGORIES` rather than from the audit's
        contents, so a category that happens to be empty against one source
        build still appears -- an empty "Fighters" section says the import
        found none, where a missing one says nothing at all.
        """

        self._syncing = True
        self.tree.clear()
        self.type_items.clear()
        self.module_items.clear()
        self.selectable_module_items.clear()
        self.server_patch_items.clear()
        self.target_hull_skin_item = None
        by_category: dict[int, list[ModelledTypeAudit]] = {}
        for entry in report.modelled:
            by_category.setdefault(entry.category_id, []).append(entry)

        ordered = list(CATEGORY_LABELS) + [
            category
            for category in SEED_CATEGORIES
            if category not in CATEGORY_LABELS
        ]
        for category_id in ordered:
            # Sorted on the English name whatever the window is speaking, so
            # the order a user learned does not shuffle under a language
            # change. The rows are relabelled in place, not re-sorted.
            entries = sorted(
                by_category.get(category_id, []),
                key=lambda entry: entry.name.lstrip("'\"★ ").casefold(),
            )
            parent = QTreeWidgetItem(self.tree)
            # The note goes in column 0 with the label, not in Group. Group is
            # sized to its contents for every row in the tree, so a sentence
            # parked there squeezes the type names down to an ellipsis.
            parent.setText(0, self._category_heading(category_id))
            parent.setData(0, KIND_ROLE, "category")
            parent.setData(0, TYPE_ROLE, category_id)
            parent.setFlags(
                (parent.flags() | Qt.ItemIsUserCheckable)
                & ~Qt.ItemIsSelectable
            )
            parent.setForeground(0, QColor("#bfe9f7"))
            parent.setForeground(1, QColor("#8cbfd9"))
            for entry in entries:
                self._add_type_item(parent, entry)
            parent.setCheckState(0, Qt.Checked if entries else Qt.Unchecked)
            parent.setExpanded(category_id == 6)

        self._add_module_section(report)
        self._add_skin_section(report)
        self._add_target_hull_skin_section(report)
        self._add_derived_section()
        self._add_server_patch_section()
        self._syncing = False
        for category in range(self.tree.topLevelItemCount()):
            self._resync_category(self.tree.topLevelItem(category))

    def _add_type_item(
        self, parent: QTreeWidgetItem, entry: ModelledTypeAudit
    ) -> None:
        item = QTreeWidgetItem(parent)
        item.setText(0, self._display(entry, "name"))
        item.setText(1, self._display(entry, "groupName"))
        item.setText(2, str(entry.source_type_id))
        item.setText(3, _size(entry.source_only_bytes))
        item.setText(
            4, self._tr("Ready") if entry.compatible else self._tr("BLOCKED")
        )
        item.setForeground(
            4, QColor("#74e39a" if entry.compatible else "#ff7777")
        )
        item.setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)
        item.setTextAlignment(3, Qt.AlignRight | Qt.AlignVCenter)
        item.setData(0, KIND_ROLE, "type")
        item.setData(0, TYPE_ROLE, entry.source_type_id)
        if self.icons is not None:
            path = self.icons.for_graphic(entry.graphic_id)
            if path is not None:
                item.setIcon(0, QIcon(str(path)))
        if entry.compatible:
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(0, Qt.Checked)
        else:
            # A blocked type is not a choice to be made carefully; it is a
            # type this import cannot install. Leaving it checkable would let
            # a selection be assembled that no build can honour.
            item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)
            item.setToolTip(0, "\n".join(entry.blockers))
            item.setForeground(0, QColor("#8b989f"))
        self.type_items[entry.source_type_id] = item

    def _add_module_section(self, report: ImportAudit) -> None:
        """The modules, in two sections, because they are two different things.

        A **seeded** module -- faction, or a precursor rig -- is a root, so it
        is checkable and drops nothing else when it goes. A purely
        **hull-restricted** one is not a choice: it was reached from the hull
        it fits, so it follows that hull, and this section only makes that
        visible before the build rather than after it.

        A module with both origins is offered in the first section. It can be
        chosen on its own AND arrives with its hull, and `restrict_to` keeps it
        on either ground, so listing it as a consequence would understate it.
        """

        for kind, wanted in (
            ("charges-selectable", {"charge"}),
            ("modules-selectable", {"faction", "precursor-rig"}),
        ):
            selectable = sorted(
                (
                    module
                    for module in report.modules
                    if module.selectable and wanted & set(module.origins)
                ),
                key=lambda value: value.name.lstrip("'\"★ ").casefold(),
            )
            if not selectable:
                continue
            parent = QTreeWidgetItem(self.tree)
            parent.setData(0, KIND_ROLE, kind)
            self._retranslate_section(parent)
            parent.setFlags(
                (parent.flags() | Qt.ItemIsUserCheckable)
                & ~Qt.ItemIsSelectable
            )
            parent.setForeground(0, QColor("#bfe9f7"))
            parent.setForeground(1, QColor("#8cbfd9"))
            for module in selectable:
                self._add_module_item(parent, module, checkable=True)
            parent.setCheckState(0, Qt.Checked)
            parent.setExpanded(False)

        followers = sorted(
            (module for module in report.modules if not module.selectable),
            key=lambda value: value.name.lstrip("'\"★ ").casefold(),
        )
        if not followers:
            return
        parent = QTreeWidgetItem(self.tree)
        parent.setData(0, KIND_ROLE, "modules")
        self._retranslate_section(parent)
        parent.setFlags(parent.flags() & ~Qt.ItemIsSelectable)
        parent.setForeground(0, QColor("#bfe9f7"))
        parent.setForeground(1, QColor("#8cbfd9"))
        for module in followers:
            self._add_module_item(parent, module, checkable=False)
        parent.setExpanded(True)

    def _add_skin_section(self, report: ImportAudit) -> None:
        """The liveries, grouped under the hull each one dresses.

        Listed for the same reason hull-restricted modules are: a skin is a
        consequence of a selection rather than part of one, and the point of
        showing it is to make that visible before the build rather than after.
        Unlike a module, a skin has no selectable counterpart at all -- no
        rule seeds one -- so there is a single section and nothing in it is
        checkable.

        Grouped by hull rather than listed flat because that is the question
        being asked of it: not "which 38 skins", but "does the Dziewanna get
        its paint". Only 10 of the 32 Serenity hulls have any.
        """

        by_hull: dict[int, list] = {}
        for skin in report.skins:
            if "imported-hull" not in skin.origins:
                continue
            for hull in skin.ship_type_ids:
                by_hull.setdefault(hull, []).append(skin)
        if not by_hull:
            return

        names = {entry.source_type_id: entry for entry in report.modelled}
        parent = QTreeWidgetItem(self.tree)
        parent.setData(0, KIND_ROLE, "skins")
        self._retranslate_section(parent)
        parent.setFlags(parent.flags() & ~Qt.ItemIsSelectable)
        parent.setForeground(0, QColor("#bfe9f7"))
        parent.setForeground(1, QColor("#8cbfd9"))
        self._fill_skin_hulls(
            parent,
            by_hull,
            {
                hull_id: self._display(entry, "name")
                for hull_id, entry in names.items()
            },
        )
        parent.setExpanded(False)

    def _add_target_hull_skin_section(self, report: ImportAudit) -> None:
        """The Serenity liveries for hulls the target already flies.

        A separate section from the one above because it answers a different
        question. That one says what follows the hulls you picked; this one is
        the one choice in the tree that is not a type -- 150 skins on build
        3416949, none of them for a Serenity hull, all of them for an Orca or
        a Machariel or a Tatara the target has been flying all along.

        **All or nothing**, so the section header carries the check box and
        nothing under it is checkable. Per-skin selection would need
        `restrict_to` to narrow a set it currently only filters, and a second
        place that decides scope is the thing this codebase most deliberately
        does not have.

        Off by default. Everything else in the tree starts checked because a
        full import is the ordinary case; this starts clear because a build
        that carries none of these is the build every earlier version made.
        """

        by_hull: dict[int, list] = {}
        hull_names: dict[int, str] = {}
        structure_skins = 0
        for skin in report.skins:
            if "target-hull" not in skin.origins:
                continue
            structure_skins += skin.is_structure_skin
            for hull in skin.target_hull_type_ids:
                by_hull.setdefault(hull, []).append(skin)
                name = skin.target_hull_names.get(hull)
                if name:
                    hull_names[hull] = name
        if not by_hull:
            return

        parent = QTreeWidgetItem(self.tree)
        parent.setData(0, KIND_ROLE, "target-hull-skins")
        # Stashed so the header line can be rebuilt in any language without
        # re-walking the audit.
        parent.setData(
            0,
            TYPE_ROLE,
            (
                sum(1 for skin in report.skins if "target-hull" in skin.origins),
                len(by_hull),
                structure_skins,
            ),
        )
        parent.setFlags(
            (parent.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsSelectable
        )
        parent.setForeground(0, QColor("#bfe9f7"))
        parent.setForeground(1, QColor("#8cbfd9"))
        self._retranslate_section(parent)
        self._fill_skin_hulls(parent, by_hull, hull_names)
        parent.setCheckState(0, Qt.Unchecked)
        parent.setExpanded(False)
        self.target_hull_skin_item = parent

    def _fill_skin_hulls(
        self,
        parent: QTreeWidgetItem,
        by_hull: dict[int, list],
        hull_names: dict[int, str],
    ) -> None:
        """One hull row per hull, with its liveries under it.

        Shared by both skin sections: the grouping, the counted label and the
        per-row default-livery warning are the same question either way, and
        only the hull's name comes from a different table.
        """

        for hull_id, skins in sorted(
            by_hull.items(),
            key=lambda item: hull_names.get(item[0], "").casefold()
            or f"~{item[0]}",
        ):
            hull_item = QTreeWidgetItem(parent)
            hull_item.setData(0, KIND_ROLE, "skin-hull")
            hull_item.setData(0, TYPE_ROLE, hull_id)
            hull_item.setText(0, hull_names.get(hull_id) or str(hull_id))
            hull_item.setText(1, self._skin_count_label(len(skins)))
            hull_item.setText(2, str(hull_id))
            hull_item.setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)
            hull_item.setFlags(hull_item.flags() & ~Qt.ItemIsUserCheckable)
            for skin in sorted(
                skins, key=lambda value: value.internal_name.casefold()
            ):
                item = QTreeWidgetItem(hull_item)
                item.setText(0, skin.internal_name)
                item.setData(0, KIND_ROLE, "skin")
                item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)
                item.setForeground(0, QColor("#8b989f"))
                if skin.is_structure_skin:
                    # Said on the row rather than only in the release note.
                    # These install exactly like a ship livery and nothing in
                    # EveJS is known to apply one, and an operator finding
                    # that out afterwards is the failure this avoids.
                    item.setText(1, self._tr("structure livery, cannot be worn"))
                    item.setForeground(1, QColor("#f2c66d"))
                if not skin.sof_faction_resolved:
                    # The only other thing worth saying per row. Everything
                    # else about a skin is either uniform or invisible.
                    item.setText(1, self._tr("default livery"))
                    item.setToolTip(0, "\n".join(skin.warnings))
            hull_item.setExpanded(False)

    def _skin_count_label(self, count: int) -> str:
        return self._tr("{count} SKINs", count=count)

    def _add_module_item(
        self,
        parent: QTreeWidgetItem,
        module: ModuleAudit,
        *,
        checkable: bool,
    ) -> None:
        item = QTreeWidgetItem(parent)
        item.setText(0, self._display(module, "name"))
        item.setText(1, self._display(module, "groupName"))
        item.setText(2, str(module.source_type_id))
        item.setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)
        item.setData(0, KIND_ROLE, "module")
        item.setData(0, TYPE_ROLE, module.source_type_id)
        if self.icons is not None:
            path = self.icons.for_icon_id(module.icon_id)
            if path is not None:
                item.setIcon(0, QIcon(str(path)))
        if checkable and module.compatible:
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(0, Qt.Checked)
            self.selectable_module_items[module.source_type_id] = item
        else:
            # Cleared, not merely left unset: a QTreeWidgetItem is checkable by
            # default, and "no check state was assigned" is a weaker promise
            # than "this cannot be checked". A blocked module is refused the
            # check for the same reason a blocked hull is -- a selection no
            # build could honour is not a selection.
            item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)
            if module.blockers:
                item.setToolTip(0, "\n".join(module.blockers))
                item.setForeground(0, QColor("#8b989f"))
            self.module_items[module.source_type_id] = item

    def _add_derived_section(self) -> None:
        """The generated data operation that follows the type selection.

        The turret dogma overlay looks like a thing you could opt out of, and
        is not: `build_data_migration_plan` derives it from the effect closure
        of whatever is selected, so it is a consequence of the selection in
        exactly the way a hull-restricted module is. Turning it off would not
        import fewer things, it would import the same things inert.
        """

        parent = QTreeWidgetItem(self.tree)
        parent.setData(0, KIND_ROLE, "shared")
        parent.setFlags(
            parent.flags()
            & ~Qt.ItemIsSelectable
            & ~Qt.ItemIsUserCheckable
        )
        parent.setForeground(0, QColor("#bfe9f7"))
        parent.setForeground(1, QColor("#8cbfd9"))
        item = QTreeWidgetItem(parent)
        item.setFlags(
            item.flags()
            & ~Qt.ItemIsSelectable
            & ~Qt.ItemIsUserCheckable
        )
        item.setData(0, KIND_ROLE, "shared-entry")
        item.setForeground(0, QColor("#8cbfd9"))
        # After the child exists: this labels the section and its one row
        # together, and is the same call a language change makes.
        self._retranslate_section(parent)
        parent.setExpanded(True)

    def _add_server_patch_section(self) -> None:
        parent = QTreeWidgetItem(self.tree)
        parent.setData(0, KIND_ROLE, "server-patches")
        self._retranslate_section(parent)
        parent.setFlags(
            parent.flags()
            & ~Qt.ItemIsSelectable
            & ~Qt.ItemIsUserCheckable
        )
        parent.setForeground(0, QColor("#bfe9f7"))
        parent.setForeground(1, QColor("#8cbfd9"))
        for patch in fitting_runtime_status(REPO_ROOT / "server"):
            item = QTreeWidgetItem(parent)
            item.setText(0, patch["name"])
            item.setText(1, patch["file"])
            item.setData(0, KIND_ROLE, "server-patch")
            item.setData(0, TYPE_ROLE, patch["key"])
            item.setFlags(
                item.flags()
                & ~Qt.ItemIsSelectable
                & ~Qt.ItemIsUserCheckable
            )
            self.server_patch_items[patch["key"]] = item
        self._refresh_server_patch_statuses()
        parent.setExpanded(True)

    def _refresh_server_patch_statuses(
        self, statuses: list[dict[str, str]] | None = None
    ) -> None:
        if not self.server_patch_items:
            return
        if statuses is None:
            statuses = fitting_runtime_status(REPO_ROOT / "server")
        for patch in statuses:
            item = self.server_patch_items.get(patch["key"])
            if item is None:
                continue
            # Displayed translated, branched on in English: the status is a
            # value the adapter reports, not a string this window authors.
            status = patch["status"]
            item.setText(4, self._tr(status))
            if status == "Applied":
                colour = "#74e39a"
            elif status.startswith("Not needed"):
                colour = "#8cbfd9"
            elif status == "Not applied yet":
                colour = "#f2c66d"
            else:
                colour = "#ff7777"
            item.setForeground(4, QColor(colour))

    def _selected_type_ids(self) -> set[int]:
        """Every root the build should carry: modelled types and seeded modules.

        Both are roots, so both belong in the selection file. A hull-restricted
        module is deliberately absent -- `restrict_to` derives it from the hull,
        and naming it here would let the two disagree.
        """

        return {
            type_id
            for items in (self.type_items, self.selectable_module_items)
            for type_id, item in items.items()
            if item.checkState(0) == Qt.Checked
        }

    def _target_hull_liveries(self) -> bool:
        """Whether to take the Serenity liveries for the target's own hulls.

        Read straight off the section header, which is the check box. It is
        deliberately not part of `_selected_type_ids`: these are not Serenity
        types, and a target hull ID in the selection file's `typeIDs` would be
        refused by `restrict_to` as a type the audit never found.
        """

        item = self.target_hull_skin_item
        return item is not None and item.checkState(0) == Qt.Checked

    def _item_checked(self, item: QTreeWidgetItem, column: int) -> None:
        if self._syncing or column != 0:
            return
        self._syncing = True
        try:
            if item.data(0, KIND_ROLE) in CHECKABLE_SECTION_KINDS:
                state = item.checkState(0)
                if state != Qt.PartiallyChecked:
                    for index in range(item.childCount()):
                        child = item.child(index)
                        if child.flags() & Qt.ItemIsUserCheckable:
                            child.setCheckState(0, state)
            elif item.parent() is not None:
                self._resync_category(item.parent())
        finally:
            self._syncing = False
        self._update_selection_summary()

    def _resync_category(self, parent: QTreeWidgetItem | None) -> None:
        """Set a section's tri-state from its children, without recursing."""

        if (
            parent is None
            or parent.data(0, KIND_ROLE) not in CHECKABLE_SECTION_KINDS
        ):
            return
        was_syncing = self._syncing
        self._syncing = True
        try:
            checkable = [
                parent.child(index)
                for index in range(parent.childCount())
                if parent.child(index).flags() & Qt.ItemIsUserCheckable
            ]
            checked = sum(
                child.checkState(0) == Qt.Checked for child in checkable
            )
            if not checkable or checked == 0:
                parent.setCheckState(0, Qt.Unchecked)
            elif checked == len(checkable):
                parent.setCheckState(0, Qt.Checked)
            else:
                parent.setCheckState(0, Qt.PartiallyChecked)
        finally:
            self._syncing = was_syncing

    def _checkable_items(self) -> Iterator[QTreeWidgetItem]:
        """Every row the toolbar buttons act on.

        The same two dictionaries `_selected_type_ids` reads, so "select all"
        and "what will be built" can never mean different sets.
        """

        for items in (self.type_items, self.selectable_module_items):
            for item in items.values():
                if item.flags() & Qt.ItemIsUserCheckable:
                    yield item

    def _set_all(self, checked: bool) -> None:
        self._syncing = True
        try:
            for item in self._checkable_items():
                item.setCheckState(
                    0, Qt.Checked if checked else Qt.Unchecked
                )
        finally:
            self._syncing = False
        self._resync_all()

    def _select_all(self) -> None:
        self._set_all(True)

    def _select_none(self) -> None:
        self._set_all(False)

    def _invert_selection(self) -> None:
        self._syncing = True
        try:
            for item in self._checkable_items():
                item.setCheckState(
                    0,
                    Qt.Unchecked
                    if item.checkState(0) == Qt.Checked
                    else Qt.Checked,
                )
        finally:
            self._syncing = False
        self._resync_all()

    def _resync_all(self) -> None:
        for index in range(self.tree.topLevelItemCount()):
            self._resync_category(self.tree.topLevelItem(index))
        self._update_selection_summary()

    def _apply_filter(self, text: str) -> None:
        """Hide rows that do not match, and empty categories with them.

        Filtering only hides. A row scrolled out of view by a filter keeps its
        check state, so a filter can never quietly change what a build carries.
        """

        needle = text.strip().casefold()
        for index in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(index)
            visible_children = 0
            for child_index in range(parent.childCount()):
                child = parent.child(child_index)
                matched = not needle or any(
                    needle in child.text(column).casefold()
                    for column in (0, 1, 2)
                )
                child.setHidden(not matched)
                visible_children += matched
            parent.setHidden(bool(needle) and not visible_children)
            if needle and visible_children:
                parent.setExpanded(True)

    def _update_selection_summary(self) -> None:
        if self.audit is None:
            self.selection_label.setText("")
            return
        selected = self._selected_type_ids()
        chosen = [
            entry
            for entry in self.audit.modelled
            if entry.source_type_id in selected
        ]
        modules = [
            module
            for module in self.audit.modules
            if module.source_type_id in selected
            or any(hull in selected for hull in module.fits_type_ids)
        ]
        liveries = [
            skin
            for skin in self.audit.skins
            if "target-hull" in skin.origins
        ]
        self.selection_label.setText(
            self._tr(
                "{selected} of {total} types · {modules} of {module_total} "
                "modules · {size}",
                selected=len(chosen),
                total=len(self.audit.modelled),
                modules=len(modules),
                module_total=len(self.audit.modules),
                size=_size(
                    sum(entry.source_only_bytes for entry in chosen)
                ),
            )
            + (
                " · "
                + self._tr(
                    "{count} SKINs for your own hulls",
                    count=len(liveries),
                )
                if liveries and self._target_hull_liveries()
                else ""
            )
        )
        for items in (self.module_items, self.selectable_module_items):
            for type_id, item in items.items():
                module = next(
                    module
                    for module in self.audit.modules
                    if module.source_type_id == type_id
                )
                self._mark_module(item, module, selected)
        self._refresh_installation_status()

    def _mark_module(
        self, item: QTreeWidgetItem, module: ModuleAudit, selected: set[int]
    ) -> None:
        """Say why this module is in or out, on whichever ground applies.

        A seeded module answers for itself. A hull-restricted one answers for
        its hull. One that is both is in as soon as either is, so the check box
        is reported first and the hull only when the box is clear -- otherwise
        unchecking a module that still arrives with its hull would read as
        having removed it.
        """

        live = [hull for hull in module.fits_type_ids if hull in selected]
        if module.selectable and module.source_type_id in selected:
            status, good = self._tr("Selected"), True
        elif live:
            status, good = (
                self._tr("Follows {hulls}", hulls=", ".join(map(str, live))),
                True,
            )
        elif module.selectable:
            status, good = self._tr("Not selected"), False
        else:
            status, good = self._tr("Dropped — its hull is not selected"), False
        item.setText(4, status)
        item.setForeground(4, QColor("#74e39a" if good else "#8b989f"))
        item.setForeground(0, QColor("#d8e8ef" if good else "#8b989f"))

    def _show_selected(self, current: QTreeWidgetItem | None = None) -> None:
        if not self.audit or current is None:
            return
        kind = current.data(0, KIND_ROLE)
        type_id = current.data(0, TYPE_ROLE)
        if kind == "type":
            entry = next(
                value
                for value in self.audit.modelled
                if value.source_type_id == type_id
            )
            self.details.setHtml(self._describe(entry))
        elif kind == "module":
            module = next(
                value
                for value in self.audit.modules
                if value.source_type_id == type_id
            )
            self.details.setHtml(self._describe_module(module))

    def _detail_icon(self, path: Path | None) -> str:
        if path is None:
            return ""
        return (
            f'<td width="88" valign="top">'
            f'<img src="{path.as_uri()}" width="72" height="72"></td>'
        )

    def _describe_module(self, module: ModuleAudit) -> str:
        icon = self._detail_icon(
            self.icons.for_icon_id(module.icon_id)
            if self.icons is not None
            else None
        )
        if not module.compatible:
            status = (self._tr("Blocked"), DETAIL_BAD)
        elif module.selectable:
            status = (self._tr("Ready to import"), DETAIL_GOOD)
        else:
            status = (self._tr("Follows its hull"), DETAIL_GOOD)
        facts = [
            (
                self._tr("Group"),
                f"{self._display(module, 'groupName')} ({module.group_id})",
            ),
            (self._tr("Market group"), self._optional(module.market_group_id)),
            (self._tr("Icon ID"), self._optional(module.icon_id)),
            (self._tr("Graphic ID"), self._optional(module.graphic_id)),
            (
                self._tr("Icon resource"),
                module.icon_resource or self._tr("already in the target"),
            ),
        ]
        if module.restriction:
            facts.append(
                (
                    self._tr("Restriction"),
                    self._tr(
                        "by ship {restriction} — fits {hulls}",
                        restriction=module.restriction,
                        hulls=", ".join(map(str, module.fits_type_ids))
                        or self._tr("nothing"),
                    ),
                )
            )
        sections = [
            _note(
                self._tr(
                    "Selectable in its own right. It reached the plan by "
                    "rule rather than through a hull, so ticking and "
                    "unticking it is what carries and drops it."
                )
                if module.selectable
                else self._tr(
                    "Not selectable. It reached the plan by following its "
                    "fitting restriction back to a hull this import "
                    "installs, so it is carried when that hull is and "
                    "dropped when it is not."
                )
            ),
            _facts(facts),
            _records(
                self._tr("FSD records to import"), module.import_records
            ),
            _records(
                self._tr("Missing in the target"),
                module.missing_target_references,
            ),
            self._messages(
                self._tr("Warnings"), module.warnings, DETAIL_WARN
            ),
            self._messages(
                self._tr("Blockers"), module.blockers, DETAIL_BAD
            ),
        ]
        return _document(
            _header(
                icon,
                self._display(module, "name"),
                self._tr(
                    "Serenity type {type_id}",
                    type_id=module.source_type_id,
                ),
                status,
                self._display(module, "description"),
            )
            + "".join(sections)
        )

    def _describe(self, ship: ModelledTypeAudit) -> str:
        # 128 for the panel, where the 64 a list row wants is a blur. Most
        # graphics carry both, and `for_graphic` already answers None for the
        # ones that do not.
        art: Path | None = None
        if self.icons is not None:
            art = self.icons.for_graphic(
                ship.graphic_id, size=128
            ) or self.icons.for_graphic(ship.graphic_id)
        icon = self._detail_icon(art)
        status = (
            (self._tr("Ready to import"), DETAIL_GOOD)
            if ship.compatible
            else (self._tr("Blocked — cannot be imported"), DETAIL_BAD)
        )
        category, _note_text = CATEGORY_LABELS.get(
            ship.category_id,
            (SEED_CATEGORIES.get(ship.category_id, "Category"), ""),
        )
        facts = [
            (
                self._tr("Group"),
                f"{self._display(ship, 'groupName')} ({ship.group_id})",
            ),
            (
                self._tr("Category"),
                f"{self._tr(category)} ({ship.category_id})",
            ),
            (self._tr("Market group"), self._optional(ship.market_group_id)),
            (self._tr("Graphic ID"), str(ship.graphic_id)),
            (self._tr("SOF DNA"), ship.dna),
            (
                self._tr("Material set"),
                self._optional(ship.sof_material_set_id),
            ),
            (
                self._tr("New client assets"),
                self._tr(
                    "{count} files ({size})",
                    count=f"{len(ship.source_only_resources):,}",
                    size=_size(ship.source_only_bytes),
                ),
            ),
            (
                self._tr("Paths the target already has, newer"),
                self._tr(
                    "{count} retained",
                    count=f"{len(ship.current_resource_conflicts):,}",
                ),
            ),
        ]
        if ship.missing_source_resources:
            facts.append(
                (
                    self._tr("Referenced but absent from the source"),
                    self._tr(
                        "{count} paths",
                        count=f"{len(ship.missing_source_resources):,}",
                    ),
                )
            )
        sections = [
            _facts(facts),
            _records(
                self._tr("FSD records to import"), ship.import_records
            ),
            _records(
                self._tr("Membership records"), ship.membership_records
            ),
            _records(
                self._tr("Missing in the target"),
                ship.missing_target_references,
            ),
            self._messages(self._tr("Warnings"), ship.warnings, DETAIL_WARN),
            self._messages(self._tr("Blockers"), ship.blockers, DETAIL_BAD),
        ]
        return _document(
            _header(
                icon,
                self._display(ship, "name"),
                self._tr(
                    "Serenity type {type_id}", type_id=ship.source_type_id
                ),
                status,
                self._display(ship, "description"),
            )
            + "".join(sections)
        )

    def _export(self) -> None:
        if not self.audit:
            return
        RUNTIME_ROOT.mkdir(parents=True, exist_ok=True)
        default = RUNTIME_ROOT / (
            f"serenity-{self.audit.source.build}-to-"
            f"{self.audit.target.build}-audit.json"
        )
        filename, _ = QFileDialog.getSaveFileName(
            self, self._tr("Export audit"), str(default), "JSON (*.json)"
        )
        if filename:
            path = write_audit(self.audit, Path(filename))
            self.statusBar().showMessage(
                self._tr("Wrote {path}", path=path), 5000
            )

    def _run_commands(
        self,
        label: str,
        commands: list[list[str]],
        *,
        report_bundle_warnings: bool = True,
    ) -> None:
        if self.process is not None:
            return
        # The patch commands build no bundle, so the last one's report has
        # nothing to say about them; re-raising its warnings here would put a
        # stale dialog in front of a run that never read it.
        self._report_bundle_warnings = report_bundle_warnings
        self.command_label = label
        self.command_queue = list(commands)
        self._set_progress(label)
        self.progress.setRange(0, 0)
        # The console banner stays English. It sits among the compilers' own
        # output, which is English, and gets pasted into bug reports.
        self.console.appendPlainText(f"\n=== {label} ===")
        self._refresh_installation_status()
        self._run_next_command()

    def _run_next_command(self) -> None:
        if not self.command_queue:
            self.process = None
            self.progress.setRange(0, 1)
            self.progress.setValue(1)
            self._set_progress("{label} complete.", label=self.command_label)
            self.bundle_path = self._latest_bundle()
            self._refresh_installation_status()
            self.statusBar().showMessage(self.progress_label.text(), 8000)
            self._warn_about_fitting_runtime()
            return
        arguments = self.command_queue.pop(0)
        process = QProcess(self)
        self.process = process
        process.setWorkingDirectory(str(REPO_ROOT))
        environment = QProcessEnvironment.systemEnvironment()
        python_paths = [
            str(REPO_ROOT / "tools" / "ElysianFSD"),
            str(REPO_ROOT / "tools" / "ElysianItemForge"),
            str(REPO_ROOT / "tools" / "SerenityImporter"),
        ]
        existing = environment.value("PYTHONPATH")
        if existing:
            python_paths.append(existing)
        environment.insert("PYTHONPATH", os.pathsep.join(python_paths))
        process.setProcessEnvironment(environment)
        process.setProcessChannelMode(QProcess.MergedChannels)
        process.readyReadStandardOutput.connect(self._read_process_output)
        process.finished.connect(self._process_finished)
        self.console.appendPlainText(f"> python {' '.join(arguments)}")
        process.start(sys.executable, arguments)

    def _warn_about_fitting_runtime(self) -> None:
        """Say out loud when a bundle omits a Serenity fitting rule.

        The build report goes to the console as JSON, which is where a skip
        would otherwise sit unread. A missing rule only becomes visible when a
        turret refuses to fit or the Stellian stays at five drones.
        """
        bundle = self.bundle_path
        if bundle is None or not self._report_bundle_warnings:
            return
        report_path = bundle / "prepared-bundle-report.json"
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        # A table the bundle could not carry goes to the console beside the
        # fitting rule, for the same reason: it is a real gap in a pack that
        # otherwise reports success.
        divergent = [
            str(name)
            for name in (report.get("tablesNotCarried") or {}).get(
                "schemaDivergent"
            )
            or []
        ]
        if divergent:
            self.console.appendPlainText(
                "\nTables this pack does not carry, because the two builds "
                "encode them differently:\n"
                + "\n".join(f"  - {name}" for name in divergent)
            )
        fitting = report.get("fittingRuntime") or {}
        warnings = [str(line) for line in fitting.get("warnings") or []]
        if not warnings:
            return
        self.console.appendPlainText(
            "\n!!! Serenity fitting rule warning:\n"
            + "\n".join(f"  - {line}" for line in warnings)
        )
        QMessageBox.warning(
            self,
            self._tr("Serenity fitting rule warning"),
            # The warnings themselves are the build report's own words and
            # stay in it; only the reassurance underneath is translated.
            "\n\n".join(warnings)
            + "\n\n"
            + self._tr(
                "Everything else in this pack is unaffected and rolls back "
                "normally."
            ),
        )

    def _read_process_output(self) -> None:
        if self.process is None:
            return
        output = bytes(self.process.readAllStandardOutput()).decode(
            "utf-8", "replace"
        )
        if output:
            self.console.appendPlainText(output.rstrip())

    def _process_finished(
        self, exit_code: int, _exit_status: QProcess.ExitStatus
    ) -> None:
        self._read_process_output()
        if exit_code != 0:
            label = self.command_label
            self.command_queue.clear()
            self.process = None
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
            self._set_progress("{label} failed.", label=label)
            self._refresh_installation_status()
            QMessageBox.critical(
                self,
                self._tr("{label} failed", label=self._tr(label)),
                self._tr(
                    "The operation stopped safely. See the output panel for "
                    "the exact compiler or deployment error."
                ),
            )
            return
        self.process = None
        self._run_next_command()

    def _build_pack(self) -> None:
        if self.audit is None:
            return
        selected = self._selected_type_ids()
        if not selected:
            QMessageBox.information(
                self,
                self._tr("Nothing selected"),
                self._tr(
                    "Select at least one type. A build with none selected "
                    "would still take ownership of the target and would have "
                    "to be rolled back to remove."
                ),
            )
            return
        source = str(Path(self.source.text()).resolve())
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        bundle = (
            RUNTIME_ROOT
            / "bundles"
            / (
                f"serenity-{self.audit.source.build}"
                f"-to-{self.audit.target.build}"
                f"-native-{stamp}"
            )
        )
        self.bundle_path = bundle
        # Written once and pointed at by all five commands. Each re-runs the
        # audit in its own process, and `prepare-bundle` cross-checks the four
        # compiled reports against its own -- so the scope has to come from
        # one place or the build fails its own acceptance gate.
        selection_path = TypeSelection.of(
            self.audit,
            selected,
            target_hull_liveries=self._target_hull_liveries(),
        ).write(RUNTIME_ROOT / "selection.json")
        # Counted against everything selectable, not against the modelled
        # types alone: a seeded module is a root the selection file names in
        # its own right, so leaving it out of the denominator would report a
        # full import as a partial one.
        selectable = len(self.audit.modelled) + sum(
            module.selectable for module in self.audit.modules
        )
        self.console.appendPlainText(
            f"\nSelection: {len(selected)} of {selectable} "
            f"types → {selection_path}"
        )
        common = [
            source,
            "--target",
            str(REPO_ROOT),
            "--selection",
            str(selection_path),
        ]
        self._run_commands(
            "Build verified Serenity pack",
            [
                [
                    "-m",
                    "serenity_importer",
                    "compile-sof",
                    *common,
                    "--destination",
                    str(RUNTIME_ROOT / "compiled-sof-with-wrecks"),
                ],
                [
                    "-m",
                    "serenity_importer",
                    "compile-fsd",
                    *common,
                    "--destination",
                    str(RUNTIME_ROOT / "compiled-fsd"),
                ],
                [
                    "-m",
                    "serenity_importer",
                    "compile-auxiliary",
                    *common,
                    "--destination",
                    str(RUNTIME_ROOT / "compiled-auxiliary"),
                ],
                [
                    "-m",
                    "serenity_importer",
                    "compile-server",
                    *common,
                    "--destination",
                    str(RUNTIME_ROOT / "compiled-server"),
                ],
                [
                    "-m",
                    "serenity_importer",
                    "prepare-bundle",
                    *common,
                    "--destination",
                    str(bundle),
                ],
            ],
        )

    def _apply_pack(self) -> None:
        bundle = self.bundle_path
        if bundle is None or not (
            bundle / "prepared-bundle.json"
        ).is_file():
            selected = QFileDialog.getExistingDirectory(
                self,
                self._tr("Choose a prepared Serenity bundle"),
                str(RUNTIME_ROOT / "bundles"),
            )
            if not selected:
                return
            bundle = Path(selected)
            self.bundle_path = bundle
        self._run_commands(
            "Install Serenity pack",
            [
                [
                    "-m",
                    "serenity_importer",
                    "apply-bundle",
                    str(bundle),
                ]
            ],
        )

    def _verify_pack(self) -> None:
        self._run_commands(
            "Verify installed Serenity pack",
            [
                [
                    "-m",
                    "serenity_importer",
                    "verify-install",
                    "--target",
                    str(REPO_ROOT),
                ],
                [
                    "-m",
                    "serenity_importer",
                    "verify-native-install",
                    "--target",
                    str(REPO_ROOT),
                ],
            ],
        )

    def _toggle_server_patches(self) -> None:
        """Install the missing fitting rules, or take the layer back off.

        The rules are half of what makes a Colossus turret fit and a Stellian
        carry six drones; the other half is the imported data. A tree can want
        this half alone -- a fork that already carries one rule, or a pack
        built while a hook site had moved -- so it installs as its own layer,
        with its own baseline and its own place in the ownership stack.
        """

        if self._patch_action == "remove":
            answer = QMessageBox.question(
                self,
                self._tr("Remove server patches"),
                self._tr(
                    "Restore the EveJS server source exactly as it was "
                    "before the Serenity fitting rules were applied?"
                ),
            )
            if answer != QMessageBox.Yes:
                return
            self._run_commands(
                "Remove Serenity server patches",
                [
                    [
                        "-m",
                        "serenity_importer",
                        "rollback-server-patches",
                        "--target",
                        str(REPO_ROOT),
                    ]
                ],
                report_bundle_warnings=False,
            )
            return
        missing = self._missing_server_patches(
            fitting_runtime_status(REPO_ROOT / "server")
        )
        if not missing:
            return
        answer = QMessageBox.question(
            self,
            self._tr("Apply missing server patches"),
            self._tr(
                "Install these EveJS server patches as their own removable "
                "layer, with no ships and no market rows?"
            )
            + "\n\n"
            # Patch names and file paths are the adapter's, and name real
            # files in the EveJS tree, so they are listed verbatim.
            + "\n".join(
                f"  • {patch['name']} — {patch['file']}"
                for patch in missing
            )
            + "\n\n"
            + self._tr(
                "Close EveJS first. The layer records the exact bytes it "
                "replaced and can be removed from this same button."
            ),
        )
        if answer != QMessageBox.Yes:
            return
        self._run_commands(
            "Apply Serenity server patches",
            [
                [
                    "-m",
                    "serenity_importer",
                    "apply-server-patches",
                    "--target",
                    str(REPO_ROOT),
                ]
            ],
            report_bundle_warnings=False,
        )

    def _remove_pack(self) -> None:
        answer = QMessageBox.question(
            self,
            self._tr("Remove Serenity ship layer"),
            self._tr(
                "Remove all Serenity ships, assets, market rows, and server "
                "records, then restore the exact parent Item Forge state?"
            ),
        )
        if answer != QMessageBox.Yes:
            return
        self._run_commands(
            "Remove Serenity pack",
            [
                [
                    "-m",
                    "serenity_importer",
                    "rollback",
                    "--target",
                    str(REPO_ROOT),
                ]
            ],
        )

    def _remove_foreign_pack(self) -> None:
        """Remove a layer whose record lives in another EveJS folder.

        The record is read here only to say what is about to happen. Every
        refusal that matters is `rollback --owner`'s own, including the one
        that checks the layer was applied to the client this folder uses, so a
        folder chosen by mistake is refused by the same code whether it was
        chosen here or typed on the command line.
        """

        chosen = QFileDialog.getExistingDirectory(
            self,
            self._tr("Choose the EveJS folder that applied the layer"),
            str(REPO_ROOT.parent),
        )
        if not chosen:
            return
        owner_root = Path(chosen).resolve()
        if owner_root == REPO_ROOT:
            QMessageBox.information(
                self,
                self._tr("That is this EveJS folder"),
                self._tr(
                    "This folder's own layers are removed with the other "
                    "buttons. Choose the folder the layer was applied from."
                ),
            )
            return
        state = active_owner(
            target_key(owner_root / "server"), owner_root
        )
        application = (state or {}).get("application")
        if state is None or application != "Elysian Serenity Importer":
            QMessageBox.information(
                self,
                self._tr("No Serenity layer there"),
                self._tr(
                    "{folder} has no active Serenity import recorded in it. "
                    "What it holds instead: {owner}.",
                    folder=str(owner_root),
                    owner=application or self._tr("no Elysian layer at all"),
                ),
            )
            return
        if state.get("projectId") == SERVER_PATCH_PROJECT_ID:
            QMessageBox.information(
                self,
                self._tr("That layer is server patches only"),
                self._tr(
                    "{folder} holds the Serenity server-patch layer, which "
                    "writes nothing into the shared EVE client. Remove it "
                    "from its own folder.",
                    folder=str(owner_root),
                ),
            )
            return
        answer = QMessageBox.question(
            self,
            self._tr("Remove another folder's Serenity layer"),
            self._tr(
                "{folder} applied a Serenity layer on {created} that installed "
                "{count} types into the EVE client this folder also uses.\n\n"
                "Removing it restores that folder's server files and market "
                "rows as well as the shared client — the layer comes off "
                "whole or not at all. Close EveJS and the client in both "
                "folders first.",
                folder=str(owner_root),
                created=str(state.get("createdAt", "an unknown date")),
                count=len(state.get("allocatedIds") or {}),
            ),
        )
        if answer != QMessageBox.Yes:
            return
        self._run_commands(
            "Remove Serenity pack",
            [
                [
                    "-m",
                    "serenity_importer",
                    "rollback",
                    "--target",
                    str(REPO_ROOT),
                    "--owner",
                    str(owner_root),
                ]
            ],
        )


def run() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    window = SerenityImporterWindow()
    window.show()
    return app.exec()
