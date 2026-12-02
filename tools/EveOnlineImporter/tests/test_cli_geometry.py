from __future__ import annotations

import json
from pathlib import Path

import pytest

from eve_online_importer import cli


@pytest.fixture(autouse=True)
def defaults(monkeypatch):
    monkeypatch.setattr(cli, "discover_defaults", lambda: (Path("source"), Path("target")))


@pytest.mark.parametrize("keep_gr2", [False, True])
def test_prepare_passes_geometry_choice_as_keyword_preserving_existing_arguments(monkeypatch, capsys, tmp_path, keep_gr2):
    calls = []

    def prepare(*args, **kwargs):
        calls.append((args, kwargs))
        return {"geometryConversion": {"enabled": kwargs["convert_geometry"], "conversions": []}}

    monkeypatch.setattr(cli, "prepare_bundle", prepare)
    arguments = ["prepare", "--type-id", "606", "--resource", "res:/mesh.gr2",
                 "--conflict-policy", "replace", "--destination", str(tmp_path),
                 "--server-data", str(tmp_path / "authority")]
    if keep_gr2:
        arguments.append("--keep-gr2")
    assert cli.main(arguments) == 0
    assert calls == [((Path("source"), Path("target"), ["res:/mesh.gr2"], tmp_path,
                       "replace", [606], tmp_path / "authority"), {"convert_geometry": not keep_gr2})]
    assert json.loads(capsys.readouterr().out)["geometryConversion"]["enabled"] is not keep_gr2


@pytest.mark.parametrize("keep_gr2", [False, True])
def test_plan_reports_requested_geometry_mode_without_preparing_or_converting(monkeypatch, capsys, keep_gr2):
    calls = []

    def plan(*args):
        calls.append(args)
        return {"entries": [], "blockers": []}

    def prohibited(*args, **kwargs):
        raise AssertionError("Planning must not stage files or run conversion")

    monkeypatch.setattr(cli, "plan_import", plan)
    monkeypatch.setattr(cli, "prepare_bundle", prohibited)
    arguments = ["plan", "--type-id", "606"] + (["--keep-gr2"] if keep_gr2 else [])
    assert cli.main(arguments) == 0
    assert calls == [(Path("source"), Path("target"), [], "keep-target", [606])]
    report = json.loads(capsys.readouterr().out)
    assert report["geometryConversion"]["enabled"] is not keep_gr2
    assert "conversions" not in report["geometryConversion"]
    assert ("GR2 references will be retained" if keep_gr2 else "during staging") in report["geometryConversion"]["status"]


def test_stored_id_option_reaches_plan_and_prepare(monkeypatch, capsys, tmp_path):
    calls = []
    monkeypatch.setattr(cli, "plan_import",
        lambda *args, **kwargs: calls.append(("plan", args, kwargs)) or {"blockers": []})
    monkeypatch.setattr(cli, "prepare_bundle",
        lambda *args, **kwargs: calls.append(("prepare", args, kwargs)) or {"blockers": []})
    mapping = ["--type-id", "2078", "--stored-id", "2078:900000"]
    assert cli.main(["plan", *mapping]) == 0
    assert calls[-1][2]["type_id_map"] == {2078: 900000}
    assert cli.main(["prepare", *mapping, "--destination", str(tmp_path)]) == 0
    assert calls[-1][2]["type_id_map"] == {2078: 900000}
    capsys.readouterr()


def test_stored_id_option_rejects_ambiguous_or_identity_mappings(capsys):
    assert cli.main(["plan", "--type-id", "10", "--stored-id", "10:1000",
                     "--type-id", "20", "--stored-id", "20:1000"]) == 2
    assert "unique" in capsys.readouterr().err
    assert cli.main(["plan", "--type-id", "10", "--stored-id", "10:10"]) == 2
    assert "different" in capsys.readouterr().err
