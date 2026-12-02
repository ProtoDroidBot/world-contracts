from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtWidgets import QApplication

from eve_online_importer.gui import (Backend, ImporterWindow, ResourceFilter, ResourceModel,
                                     parse_stored_id_map, parse_type_ids)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def backend():
    def empty(*args, **kwargs):
        return {}

    return Backend(lambda: (Path("source"), Path("target")), empty, empty, empty, empty, empty, empty)


@pytest.fixture
def window(app, backend):
    window = ImporterWindow(backend)
    yield window
    window.close()


def records():
    return [
        {"path": "res:/ship/a.red", "status": "source-only", "extension": ".red", "size": 90, "present": True, "blockedReason": None},
        {"path": "res:/ship/a.dds", "status": "conflict", "extension": ".dds", "size": 12, "present": True, "blockedReason": None},
        {"path": "res:/code.ccp", "status": "source-only", "extension": ".ccp", "size": 20, "present": True, "blockedReason": "Client code excluded."},
        {"path": "res:/missing.dds", "status": "source-only", "extension": ".dds", "size": 22, "present": False, "blockedReason": None},
    ]


def scan():
    return {"source": {"build": "3503375", "appName": "EVE", "runtime": "Python 2.7 / 64-bit"},
            "target": {"build": "3502403", "appName": "FRONTIER", "runtime": "Python 3.12 / 64-bit"},
            "resources": records()}


def test_type_ids_accept_pasted_lists_and_deduplicate():
    assert parse_type_ids("587, 588\n587\t599") == [587, 588, 599]
    assert parse_type_ids("  ") == []


def test_stored_id_mappings_accept_pairs_and_reject_overlap():
    assert parse_stored_id_map("2078:900000, 587=900001") == {2078: 900000, 587: 900001}
    with pytest.raises(ValueError, match="unique"):
        parse_stored_id_map("2078:900000 587:900000")
    with pytest.raises(ValueError, match="different"):
        parse_stored_id_map("2078:2078")


@pytest.mark.parametrize("text", ["-1", "0", "1.1", "ship", "587;588", "4294967296", "٥٨٧"])
def test_invalid_type_ids_are_rejected(text):
    with pytest.raises(ValueError, match="Invalid type ID"):
        parse_type_ids(text)


def test_select_visible_excludes_code_and_missing_source_files(app):
    model = ResourceModel()
    model.replace(records())
    model.select_paths([row["path"] for row in records()])
    assert model.selected == {"res:/ship/a.red", "res:/ship/a.dds"}
    assert not model.setData(model.index(2, 0), Qt.Checked, Qt.CheckStateRole)
    assert not model.setData(model.index(3, 0), Qt.Checked, Qt.CheckStateRole)
    assert model.data(model.index(3, 5)) == "Missing"
    assert "absent" in model.data(model.index(3, 0), Qt.ToolTipRole)


def test_filters_combine_path_status_and_kind_without_changing_selection(app):
    model = ResourceModel()
    model.replace(records())
    model.select_paths(["res:/ship/a.red"])
    proxy = ResourceFilter()
    proxy.setSourceModel(model)
    proxy.query, proxy.status, proxy.kind = "ship", "conflict", ".dds"
    proxy.refresh()
    assert proxy.rowCount() == 1
    assert proxy.index(0, 1).data() == "res:/ship/a.dds"
    assert model.selected == {"res:/ship/a.red"}


def test_startup_only_discovers_defaults_without_scanning_or_extracting(app):
    def prohibited(*args, **kwargs):
        raise AssertionError("Startup must not call import, native runtime or extraction operations")

    backend = Backend(lambda: (Path("source"), Path("target")), *([prohibited] * 6))
    window = ImporterWindow(backend)
    assert window.scan is None
    assert window.source_path.text() == "source"
    assert not window.plan_button.isEnabled()
    window.close()


def test_client_metadata_and_selection_gate_plan(window):
    window._scan_ready(scan())
    assert "Python 2.7" in window.client_details.text()
    assert "Python Python" not in window.client_details.text()
    assert not window.plan_button.isEnabled()
    window.model.select_paths(["res:/ship/a.red"])
    assert window.plan_button.isEnabled()
    assert not window.stage_button.isEnabled()
    assert "Python CPython" not in window._client_label("Source", {"runtime": "CPython 2.7 (64-bit)"})


def test_type_only_plan_and_invalid_input_actions(window):
    window._scan_ready(scan())
    window.type_ids.setText("587, 588")
    assert window.plan_button.isEnabled()
    window.type_ids.setText("ship")
    assert not window.plan_button.isEnabled()


def test_changed_selection_invalidates_reviewed_plan(window):
    window._scan_ready(scan())
    window.model.select_paths(["res:/ship/a.red"])
    window._plan_ready({"entries": [], "blockers": []}, [])
    assert window.stage_button.isEnabled()
    window.model.select_paths(["res:/ship/a.dds"])
    assert window.plan is None
    assert not window.stage_button.isEnabled()


def test_blocked_plan_cannot_stage_and_type_request_is_visible(window):
    window._scan_ready(scan())
    window._plan_ready({"entries": [], "blockers": ["Missing dependency"]}, [587])
    assert not window.stage_button.isEnabled()
    assert "587" in window.review.toPlainText()
    assert "Missing dependency" in window.review.toPlainText()


def test_path_change_invalidates_index_and_plan_without_losing_existing_bundle(window):
    window._scan_ready(scan())
    window._plan_ready({"entries": [], "blockers": []}, [])
    window._bundle_ready(Path("staged"), {"bundle": "staged"})
    window.target_path.setText("another-target")
    assert window.scan is None
    assert window.model.rowCount(QModelIndex()) == 0
    assert window.plan is None
    assert window.bundle == Path("staged")
    assert window.rollback_button.isEnabled()


@pytest.mark.parametrize("convert_geometry", [True, False])
def test_stage_passes_current_policy_and_reviewed_type_ids(window, monkeypatch, tmp_path, convert_geometry):
    calls = []
    backend = window.backend
    window.backend = Backend(backend.discover_defaults, backend.scan_resources, backend.plan_import,
                             lambda *args, **kwargs: calls.append((args, kwargs)) or {"status": "staged"},
                             backend.apply_bundle, backend.rollback_bundle, backend.verify_bundle)
    window._scan_ready(scan())
    window.model.select_paths(["res:/ship/a.red"])
    window.conflict_policy.setCurrentIndex(1)
    window.convert_geometry.setChecked(convert_geometry)
    window._plan_ready({"entries": [], "blockers": []}, [587, 588])
    monkeypatch.setattr("eve_online_importer.gui.QFileDialog.getExistingDirectory", lambda *args: str(tmp_path))
    monkeypatch.setattr(window, "_run", lambda title, action, done: done(action()))
    window._stage()
    assert calls == [((Path("source"), Path("target"), ["res:/ship/a.red"], tmp_path),
                      {"conflict_policy": "replace", "type_ids": [587, 588],
                       "convert_geometry": convert_geometry})]
    assert window.bundle == tmp_path


def test_plan_includes_type_ids_without_selected_files(window, monkeypatch):
    calls = []
    backend = window.backend
    window.backend = Backend(backend.discover_defaults, backend.scan_resources,
                             lambda *args, **kwargs: calls.append((args, kwargs)) or {"blockers": []},
                             backend.prepare_bundle, backend.apply_bundle, backend.rollback_bundle, backend.verify_bundle)
    window._scan_ready(scan())
    window.type_ids.setText("587,588")
    monkeypatch.setattr(window, "_run", lambda title, action, done: done(action()))
    window._plan()
    assert calls == [((Path("source"), Path("target"), []), {"conflict_policy": "keep-target",
                      "type_ids": [587, 588]})]
    assert window.stage_button.isEnabled()


def test_plan_and_stage_pass_stored_id_mapping(window, monkeypatch, tmp_path):
    plan_calls, stage_calls = [], []
    backend = window.backend
    window.backend = Backend(backend.discover_defaults, backend.scan_resources,
        lambda *args, **kwargs: plan_calls.append((args, kwargs)) or {"blockers": []},
        lambda *args, **kwargs: stage_calls.append((args, kwargs)) or {"status": "staged"},
        backend.apply_bundle, backend.rollback_bundle, backend.verify_bundle)
    window._scan_ready(scan())
    window.type_ids.setText("587")
    window.type_id_map.setText("587:900000")
    monkeypatch.setattr(window, "_run", lambda title, action, done: done(action()))
    window._plan()
    assert plan_calls[0][1]["type_id_map"] == {587: 900000}
    assert window.plan_type_id_map == {587: 900000}
    monkeypatch.setattr("eve_online_importer.gui.QFileDialog.getExistingDirectory", lambda *args: str(tmp_path))
    window._stage()
    assert stage_calls[0][1]["type_id_map"] == {587: 900000}


def test_unselected_stored_id_mapping_disables_plan(window):
    window._scan_ready(scan())
    window.type_ids.setText("587")
    window.type_id_map.setText("588:900000")
    assert not window.plan_button.isEnabled()


def test_failed_bundle_verification_never_enables_apply(window):
    window._bundle_ready(Path("staged"), {"verification": {"passed": False, "failures": ["Changed staged file"]}})
    assert not window.apply_button.isEnabled()
    assert "failed" in window.statusBar().currentMessage()
    assert window.verify_button.isEnabled()


def test_apply_or_rollback_invalidates_stale_resource_status(window):
    window._scan_ready(scan())
    window._bundle_ready(Path("staged"), {"artifacts": []})
    window._mutation_ready({"state": "applied", "passed": True})
    assert window.scan is None
    assert window.model.rowCount() == 0
    assert not window.plan_button.isEnabled()
    assert window.rollback_button.isEnabled()


def test_bundle_review_surfaces_server_scope_and_conversion_notes(window):
    manifest = {"target": {"clientRoot": "client/stillness"}, "serverRoot": "runtime/gameStore/data",
                "warnings": ["Capacitor rate is 0.6667 energy/sec; source curve is approximated."],
                "artifacts": [{"scope": "client"}, {"scope": "server"},
                              {"scope": "server-runtime", "targetRelative": "server/src/space/runtime.js"}]}
    window._bundle_ready(Path("bundle"), manifest)
    review = window.review.toPlainText()
    assert "Server data: runtime/gameStore/data" in review
    assert "Server documents: 1" in review
    assert "Server runtime adapter: server/src/space/runtime.js" in review
    assert review.index("0.6667 energy/sec") < review.index("Full manifest")


def test_geometry_conversion_defaults_on_and_changing_it_invalidates_plan(window):
    assert window.convert_geometry.isChecked()
    assert "conflict policy" in window.convert_geometry.toolTip()
    window._scan_ready(scan())
    window.model.select_paths(["res:/ship/a.red"])
    window._plan_ready({"entries": [], "blockers": []}, [])
    assert window.plan["geometryConversion"]["enabled"] is True
    assert "during staging" in window.review.toPlainText()
    window.convert_geometry.setChecked(False)
    assert window.plan is None
    assert not window.stage_button.isEnabled()
    window._plan_ready({"entries": [], "blockers": []}, [])
    assert window.plan["geometryConversion"]["enabled"] is False
    assert "GR2 references will be retained" in window.review.toPlainText()


def test_geometry_option_is_disabled_during_work_without_changing_staged_bundle(window):
    manifest = {"geometryConversion": {"enabled": True, "conversions": [{"source": "one.gr2"}]}}
    window._bundle_ready(Path("bundle"), manifest)
    window.busy = True
    window._update_actions()
    assert not window.convert_geometry.isEnabled()
    window.busy = False
    window._update_actions()
    window.convert_geometry.setChecked(False)
    assert window.bundle_manifest is manifest
    assert "GR2 to CMF conversion: enabled\nMesh resources processed: 1" in window.review.toPlainText()


@pytest.mark.parametrize("enabled,count", [(True, 2), (False, 0)])
def test_bundle_summary_reports_actual_geometry_mode_and_conversion_count(window, enabled, count):
    manifest = {"geometryConversion": {"enabled": enabled,
                "conversions": [{"source": f"mesh-{key}.gr2"} for key in range(count)]}}
    window._bundle_ready(Path("bundle"), manifest)
    summary = window.review.toPlainText().split("Full manifest")[0]
    assert f"GR2 to CMF conversion: {'enabled' if enabled else 'disabled'}" in summary
    assert f"Mesh resources processed: {count}" in summary


def test_old_bundle_without_geometry_metadata_does_not_claim_conversion(window):
    window._bundle_ready(Path("older-bundle"), {"artifacts": []})
    assert "GR2 to CMF conversion" not in window.review.toPlainText()
