from __future__ import annotations

import os
import time
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionViewItem

from eve_online_importer.gui import Backend, ImporterWindow, TypeModel, parse_type_ids


def _catalog() -> dict:
    return {
        "source": {"build": "3503375", "appName": "EVE", "runtime": "CPython 2.7 (64-bit)"},
        "target": {"build": "3502403", "appName": "FRONTIER", "runtime": "CPython 3.12 (64-bit)"},
        "types": [
            {"typeID": 2078, "name": "Zephyr", "groupID": 1022, "groupName": "Prototype Exploration Ship", "categoryID": 6, "published": True, "alreadyInFrontier": False},
            {"typeID": 672, "name": "Development Shuttle", "groupID": 31, "groupName": "Shuttle", "categoryID": 6, "published": False, "alreadyInFrontier": False},
            {"typeID": 90001, "name": "Prototype EVE Module", "groupID": 53, "groupName": "Energy Weapon", "categoryID": 7, "published": False, "alreadyInFrontier": False},
            {"typeID": 91107, "name": "Carom", "groupID": 25, "groupName": "Frigate", "categoryID": 6, "published": True, "alreadyInFrontier": True},
        ],
        "note": "Absent IDs are candidates; full compatibility is checked during staging.",
    }


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def browser(app):
    calls = []

    def scan_types(source, target, **kwargs):
        calls.append(("types", source, target, kwargs))
        return _catalog()

    def scan_resources(source, target, **kwargs):
        calls.append(("resources", source, target, kwargs))
        return {"source": _catalog()["source"], "target": _catalog()["target"], "resources": []}

    def plan(source, target, resources, **kwargs):
        calls.append(("plan", source, target, resources, kwargs))
        return {"entries": [], "blockers": [], "warnings": [], "summary": {"resources": 0}}

    def forbidden(*args, **kwargs):
        raise AssertionError("Browsing or planning must not stage/apply/rollback a bundle")

    backend = Backend(lambda: (Path("source-eo"), Path("target-frontier")), scan_resources, plan,
                      forbidden, forbidden, forbidden, forbidden, scan_types=scan_types)
    window = ImporterWindow(backend)
    window.show()
    app.processEvents()
    yield window, calls
    _wait_idle(window)
    window.close()
    app.processEvents()


def _wait_idle(window: ImporterWindow, timeout_ms: int = 5000) -> None:
    deadline = time.monotonic() + timeout_ms / 1000
    while window.busy and time.monotonic() < deadline:
        QTest.qWait(10)
    assert not window.busy, "The short test operation did not finish"


def _visible_ids(window: ImporterWindow) -> set[int]:
    return {int(window.type_proxy.index(row, 1).data()) for row in range(window.type_proxy.rowCount())}


def _model_index(window: ImporterWindow, type_id: int):
    row = next(number for number, entry in enumerate(window.type_model.rows) if entry["typeID"] == type_id)
    return window.type_model.index(row, 0)


def _set_status(window: ImporterWindow, status: str) -> None:
    index = window.type_status_filter.findData(status)
    assert index >= 0, f"Missing type status choice {status}"
    window.type_status_filter.setCurrentIndex(index)


def _load(window: ImporterWindow) -> None:
    assert window.type_scan_button.isEnabled()
    QTest.mouseClick(window.type_scan_button, Qt.LeftButton)
    _wait_idle(window)
    assert window.type_model.rowCount() == 4


def test_window_opens_on_item_browser_without_startup_extraction(browser):
    window, calls = browser
    assert calls == []
    assert window.browser_tabs.currentIndex() == 0
    assert "ship" in window.browser_tabs.tabText(0).casefold()
    assert "resource" in window.browser_tabs.tabText(1).casefold()
    assert window.type_model.rowCount() == 0
    assert window.type_status_filter.currentData() == "source-only"
    assert not window.plan_button.isEnabled()


def test_type_scan_shows_published_and_unpublished_eve_only_types(browser):
    window, calls = browser
    _load(window)
    assert len(calls) == 1
    assert calls[0][:3] == ("types", Path("source-eo"), Path("target-frontier"))
    assert calls[0][3].get("query", "") == ""
    assert _visible_ids(window) == {2078, 672, 90001}
    assert window.scan is None
    assert "2.7" in window.client_details.text()
    assert "3.12" in window.client_details.text()
    assert "3 visible" in window.type_count_label.text()
    assert "3 not in Frontier" in window.type_count_label.text()
    assert "4 source types" in window.type_count_label.text()


def test_existing_frontier_ids_are_visible_on_request_but_not_checkable(browser):
    window, _calls = browser
    _load(window)
    _set_status(window, "all")
    assert _visible_ids(window) == {2078, 672, 90001, 91107}
    index = _model_index(window, 91107)
    assert not (window.type_model.flags(index) & Qt.ItemIsUserCheckable)
    assert not window.type_model.setData(index, Qt.Checked, Qt.CheckStateRole)
    assert 91107 not in window.type_model.selected
    _set_status(window, "existing")
    assert _visible_ids(window) == {91107}


@pytest.mark.parametrize("query,expected", [("zEpHyR", {2078}), ("672", {672}), ("Energy Weapon", {90001}), ("Prototype Exploration", {2078})])
def test_search_matches_names_ids_and_groups(browser, query, expected):
    window, _calls = browser
    _load(window)
    window.type_search.setText(query)
    assert _visible_ids(window) == expected


def test_category_filter_and_search_compose_without_hiding_unpublished_ships(browser):
    window, _calls = browser
    _load(window)
    category_index = window.type_category_filter.findData(6)
    assert category_index >= 0
    window.type_category_filter.setCurrentIndex(category_index)
    assert _visible_ids(window) == {2078, 672}
    window.type_search.setText("Shuttle")
    assert _visible_ids(window) == {672}


def test_filter_changes_preserve_checked_type_and_manual_id(browser):
    window, _calls = browser
    _load(window)
    window.type_ids.setText("12345")
    assert window.type_model.setData(_model_index(window, 2078), Qt.Checked, Qt.CheckStateRole)
    assert set(parse_type_ids(window.type_ids.text())) == {12345, 2078}
    window.type_search.setText("Development")
    assert _visible_ids(window) == {672}
    assert 2078 in window.type_model.selected
    assert set(parse_type_ids(window.type_ids.text())) == {12345, 2078}
    window.type_search.clear()
    assert window.type_model.setData(_model_index(window, 2078), Qt.Unchecked, Qt.CheckStateRole)
    assert parse_type_ids(window.type_ids.text()) == [12345]


def test_real_click_load_check_and_plan_type_without_resource_scan(browser):
    window, calls = browser
    _load(window)
    window.type_search.setText("Zephyr")
    index = window.type_proxy.index(0, 0)
    assert index.isValid()
    # Exercise Qt's actual checkbox event handling, rather than invoking the
    # model or a private selection callback directly.
    option = QStyleOptionViewItem()
    option.initFrom(window.type_table)
    option.rect = window.type_table.visualRect(index)
    option.features |= QStyleOptionViewItem.HasCheckIndicator
    check = window.type_table.style().subElementRect(QStyle.SE_ItemViewItemCheckIndicator, option, window.type_table)
    QTest.mouseClick(window.type_table.viewport(), Qt.LeftButton, pos=check.center())
    assert 2078 in window.type_model.selected
    assert parse_type_ids(window.type_ids.text()) == [2078]
    assert window.plan_button.isEnabled()
    QTest.mouseClick(window.plan_button, Qt.LeftButton)
    _wait_idle(window)
    assert calls[-1] == ("plan", Path("source-eo"), Path("target-frontier"), [],
                         {"conflict_policy": "keep-target", "type_ids": [2078]})
    assert not any(call[0] == "resources" for call in calls)
    assert window.stage_button.isEnabled()


def test_manual_type_ids_still_work_after_type_only_scan(browser):
    window, calls = browser
    _load(window)
    window.type_ids.setText("2078, 672 2078")
    assert window.plan_button.isEnabled()
    QTest.mouseClick(window.plan_button, Qt.LeftButton)
    _wait_idle(window)
    assert set(calls[-1][-1]["type_ids"]) == {2078, 672}
    assert len(calls[-1][-1]["type_ids"]) == 2


@pytest.mark.parametrize("field", ["source_path", "target_path"])
def test_path_change_clears_both_catalogs_and_previous_type_intent(browser, field):
    window, _calls = browser
    _load(window)
    window._scan_ready({"source": _catalog()["source"], "target": _catalog()["target"],
                        "resources": [{"path": "res:/a.png", "present": True, "status": "source-only"}]})
    window.type_ids.setText("12345")
    window.type_model.setData(_model_index(window, 2078), Qt.Checked, Qt.CheckStateRole)
    window._plan_ready({"entries": [], "blockers": []}, [2078])
    getattr(window, field).setText("different-client")
    assert window.type_model.rowCount() == 0
    assert window.model.rowCount() == 0
    assert window.type_model.selected == set()
    assert window.type_ids.text() == ""
    assert window.scan is None
    assert window.plan is None
    assert not window.plan_button.isEnabled()
    assert not window.stage_button.isEnabled()


def test_type_model_checkbox_values_are_integer_ids(app):
    model = TypeModel()
    model.replace(_catalog()["types"])
    assert model.columnCount() == 7
    assert model.setData(model.index(0, 0), Qt.Checked, Qt.CheckStateRole)
    assert model.selected == {2078}
    assert model.data(model.index(0, 0), Qt.CheckStateRole) == Qt.Checked
    assert model.setData(model.index(0, 0), Qt.Unchecked, Qt.CheckStateRole)
    assert model.selected == set()


@pytest.mark.parametrize("change", ["existing", "missing"])
def test_rescan_drops_previously_checked_ids_that_are_no_longer_candidates(browser, change):
    window, _calls = browser
    _load(window)
    window.type_ids.setText("12345")
    window.type_model.setData(_model_index(window, 2078), Qt.Checked, Qt.CheckStateRole)
    refreshed = _catalog()
    if change == "existing":
        refreshed["types"][0]["alreadyInFrontier"] = True
    else:
        refreshed["types"] = refreshed["types"][1:]
    window._types_ready(refreshed)
    assert 2078 not in window.type_model.selected
    assert parse_type_ids(window.type_ids.text()) == [12345]


def test_failed_rescan_does_not_leave_previous_catalog_interactive(browser, monkeypatch):
    window, _calls = browser
    _load(window)
    window.type_model.setData(_model_index(window, 2078), Qt.Checked, Qt.CheckStateRole)
    def fail(*args, **kwargs):
        raise RuntimeError("Source native type table could not be read")
    window.backend = replace(window.backend, scan_types=fail)
    monkeypatch.setattr("eve_online_importer.gui.QMessageBox.warning", lambda *args: 0)
    QTest.mouseClick(window.type_scan_button, Qt.LeftButton)
    _wait_idle(window)
    assert window.type_scan is None
    assert window.type_model.rowCount() == 0 or not window.type_table.isEnabled()
    assert not window.plan_button.isEnabled()
    assert "Source native type table could not be read" in window.log.toPlainText()


def test_bulk_visible_selection_keeps_all_ids_beyond_default_qt_text_limit(browser):
    window, calls = browser
    result = _catalog()
    ids = set(range(100000, 124000))
    result["types"] = [{"typeID": key, "name": f"EVE-only type {key}", "groupID": 31,
                        "groupName": "Shuttle", "categoryID": 6, "published": bool(key % 2),
                        "alreadyInFrontier": False} for key in sorted(ids)]
    result["types"].append(_catalog()["types"][-1])
    window._types_ready(result)
    window.type_ids.setText("99999999")
    QTest.mouseClick(window.type_select_visible, Qt.LeftButton)
    assert window.type_model.selected == ids
    assert len(window.type_ids.text()) > 32767
    parsed = parse_type_ids(window.type_ids.text())
    assert len(parsed) == 24001
    assert set(parsed) == ids | {99999999}
    assert 91107 not in parsed
    QTest.mouseClick(window.plan_button, Qt.LeftButton)
    _wait_idle(window, timeout_ms=10000)
    planned = calls[-1][-1]["type_ids"]
    assert len(planned) == 24001
    assert set(planned) == ids | {99999999}
