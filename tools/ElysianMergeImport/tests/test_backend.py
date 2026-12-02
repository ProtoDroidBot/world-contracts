from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from elysian_fsd.models import CompatibilityState
import elysian_merge_import.backend as backend_module
from elysian_merge_import.backend import (
    MergeBackend,
    analyze_profiles,
    describe_client_style,
    parse_fsd_id_migrations,
    parse_table_names,
)


def _table(
    name: str,
    logical_path: str,
    fingerprint: str,
    loader: str | None = "typesLoader.pyd",
):
    return SimpleNamespace(
        name=name,
        logical_path=logical_path,
        schema_fingerprint=fingerprint,
        loader_module=loader,
    )


def _profile(*tables, compatibility=CompatibilityState.SUPPORTED):
    values = {table.name.casefold(): table for table in tables}
    return SimpleNamespace(tables=values, compatibility=compatibility)


def test_analysis_exposes_exact_and_convertible_schema_loader_matches():
    root = _profile(
        _table("types", "res:/staticdata/types.fsdbinary", "aa"),
        _table("groups", "res:/staticdata/groups.fsdbinary", "bb"),
        _table("icons", "res:/staticdata/icons.fsdbinary", "cc"),
    )
    source = _profile(
        _table("types", "res:/staticdata/types.fsdbinary", "aa"),
        _table("groups", "res:/staticdata/groups.fsdbinary", "different"),
    )

    analysis = analyze_profiles(root, source)

    assert analysis.compatible_tables == ("groups", "types")
    assert analysis.can_prepare is True
    assert {row.name: row.state for row in analysis.tables} == {
        "groups": "convertible",
        "icons": "missing-source",
        "types": "compatible",
    }


def test_read_only_root_never_enables_prepare():
    table = _table("types", "res:/staticdata/types.fsdbinary", "aa")
    analysis = analyze_profiles(
        _profile(table, compatibility=CompatibilityState.READ_ONLY_BUILD),
        _profile(table),
    )

    assert analysis.compatible_tables == ("types",)
    assert analysis.can_prepare is False


def test_project_awakening_nebula_is_a_supported_legacy_source_style():
    profile = SimpleNamespace(
        tq_root=Path("D:/clients/phase3-base/Project Awakening/nebula"),
        app_name="EVE",
        branch="//eve-frontier/branches/sandbox/ALPHA_RELEASE",
    )

    assert describe_client_style(profile) == "Project Awakening / EO-style nebula"


def test_table_name_parser_deduplicates_case_insensitively():
    assert parse_table_names("types, groups TYPES  icons") == (
        "types",
        "groups",
        "icons",
    )
    assert parse_table_names("  ") is None
    assert parse_table_names(None) is None


def test_fsd_id_migration_parser_groups_namespaces_and_rejects_overlap():
    assert parse_fsd_id_migrations(
        "types:2078:900000, types:587:900001 localization:595745:990001"
    ) == {
        "types": {2078: 900000, 587: 900001},
        "localization": {595745: 990001},
    }
    with pytest.raises(ValueError, match="must be unique"):
        parse_fsd_id_migrations("types:2078:900000 types:587:900000")
    with pytest.raises(ValueError, match="TABLE:SOURCE:STORED"):
        parse_fsd_id_migrations("2078:900000")


@pytest.mark.parametrize(
    ("key", "bootstrap_tool"),
    (
        ("editor", "FSD"),
        ("serenity", "Serenity"),
        ("eve-online", "EveOnline"),
    ),
)
def test_tool_routes_keep_existing_applications_isolated(key, bootstrap_tool):
    launch = MergeBackend.tool(key)
    command = launch.command()

    assert launch.bootstrap_tool == bootstrap_tool
    assert command[0] == "powershell.exe"
    assert command[-2:] == ("-Tool", bootstrap_tool)


def test_tool_route_passes_selected_target_to_bootstrap():
    command = MergeBackend.tool("editor").command(Path("D:/clients/target"))

    assert command[-2:] == ("-Client", "D:\\clients\\target")


def test_unknown_tool_route_is_rejected():
    with pytest.raises(ValueError, match="Unknown Elysian workflow"):
        MergeBackend.tool("not-a-tool")


@pytest.mark.parametrize("enabled", [True, False])
def test_prepare_always_merges_localization_and_can_disable_geometry(
    tmp_path, monkeypatch, enabled
):
    root = SimpleNamespace(tq_root=tmp_path / "root")
    source = SimpleNamespace(tq_root=tmp_path / "source")
    profiles = iter((root, source))
    captured = {}
    expected = object()

    monkeypatch.setattr(
        backend_module, "discover_build_profile", lambda _path: next(profiles)
    )

    def prepare(*args, **kwargs):
        captured.update(kwargs)
        return expected

    monkeypatch.setattr(backend_module, "prepare_client_merge", prepare)
    backend = MergeBackend(server_root=tmp_path / "server")
    backend.staging_root = tmp_path / "staging"

    actual = backend.prepare(
        tmp_path / "root",
        tmp_path / "source",
        (),
        convert_geometry=enabled,
        migrate_conflicting_ids=True,
        compare_matching_values=True,
    )

    assert actual is expected
    assert captured["resource_transform"] is (
        backend_module.transform_merge_resources
        if enabled
        else backend_module.merge_localization_resources
    )
    assert captured["localization_transform"] is True
    assert captured["defer_resource_operations"] is True
    assert captured["migrate_conflicting_ids"] is True
    assert captured["compare_matching_values"] is True


def test_prepare_forwards_fsd_and_localization_id_migrations(
    tmp_path, monkeypatch
):
    root = SimpleNamespace(tq_root=tmp_path / "root")
    source = SimpleNamespace(tq_root=tmp_path / "source")
    profiles = iter((root, source))
    captured = {}
    events = []
    expected = object()

    monkeypatch.setattr(
        backend_module, "discover_build_profile", lambda _path: next(profiles)
    )
    monkeypatch.setattr(
        backend_module.ResourceIndex,
        "load",
        lambda path: SimpleNamespace(root=path),
    )
    def prepare_localization(target, donor, mapping):
        events.append("localization")
        return SimpleNamespace(
            target=target,
            donor=donor,
            mapping=mapping,
            can_merge=True,
            error="",
            message_id_map=mapping,
        )

    monkeypatch.setattr(
        backend_module, "prepare_localization_merge", prepare_localization
    )

    def prepare(*args, **kwargs):
        events.append("fsd")
        captured.update(kwargs)
        return expected

    monkeypatch.setattr(backend_module, "prepare_client_merge", prepare)
    backend = MergeBackend(server_root=tmp_path / "server")
    backend.staging_root = tmp_path / "staging"

    actual = backend.prepare(
        tmp_path / "root",
        tmp_path / "source",
        ("types",),
        convert_geometry=False,
        id_migrations={
            "types": {2078: 900000},
            "localization": {595745: 990001},
        },
    )

    assert actual is expected
    assert events == ["localization", "fsd"]
    assert captured["id_migrations"] == {
        "types": {2078: 900000},
        "localization": {595745: 990001},
    }
    transformed = captured["resource_transform"]
    assert transformed is not backend_module.merge_localization_resources


def test_apply_finalizes_deferred_resources_before_transaction(tmp_path, monkeypatch):
    backend = MergeBackend(server_root=tmp_path / "server")
    prepared = SimpleNamespace(bundle=None)
    bundle = object()
    calls = []

    def finalize(value, **kwargs):
        calls.append(("finalize", value, kwargs))
        value.bundle = bundle

    def apply(value, **kwargs):
        calls.append(("apply", value, kwargs))
        return tmp_path / "state.json"

    monkeypatch.setattr(
        backend_module, "finalize_deferred_resource_operations", finalize
    )
    monkeypatch.setattr(backend_module, "apply_prepared_fsd_bundle", apply)

    result = backend.apply(prepared)

    assert result == tmp_path / "state.json"
    assert [call[0] for call in calls] == ["finalize", "apply"]
    assert calls[1][1] is bundle


def test_rollback_forwards_detailed_progress(tmp_path, monkeypatch):
    backend = MergeBackend(server_root=tmp_path / "server")
    progress = object()
    captured = {}

    monkeypatch.setattr(
        backend,
        "active_merge",
        lambda: {
            "application": backend_module.APPLICATION_NAME,
            "projectId": "client-merge-test",
        },
    )

    def rollback(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(backend_module, "rollback_active_fsd_bundle", rollback)

    backend.rollback(progress_detail=progress)

    assert captured == {
        "server_root": backend.server_root,
        "progress_detail": progress,
    }


def test_prepare_legacy_code_runs_conversion_during_stage(tmp_path, monkeypatch):
    root = SimpleNamespace(tq_root=tmp_path / "root")
    source = SimpleNamespace(tq_root=tmp_path / "source")
    profiles = iter((root, source))
    captured = {}
    expected = object()
    staged_code = tmp_path / "converted-code.ccp"
    staged_code.write_bytes(b"converted archive")

    monkeypatch.setattr(
        backend_module, "discover_build_profile", lambda _path: next(profiles)
    )

    def prepare(*args, **kwargs):
        captured.update(kwargs)
        return expected

    def base_transform(*_args, **_kwargs):
        return SimpleNamespace(
            assets={},
            report={"enabled": False},
            index_files={},
            localization_merge={},
        )

    code_report = {"convertedModules": 1}
    monkeypatch.setattr(backend_module, "prepare_client_merge", prepare)
    monkeypatch.setattr(backend_module, "merge_localization_resources", base_transform)
    monkeypatch.setattr(
        backend_module,
        "prepare_code_archive_conversion",
        lambda *_args, **_kwargs: SimpleNamespace(
            target_path=root.tq_root / "code.ccp",
            staged_path=staged_code,
            report=lambda: code_report,
        ),
    )
    backend = MergeBackend(server_root=tmp_path / "server")
    backend.staging_root = tmp_path / "staging"

    actual = backend.prepare(
        tmp_path / "root",
        tmp_path / "source",
        (),
        convert_geometry=False,
        code_modules="legacy/**",
    )

    assert actual is expected
    assert captured["defer_resource_operations"] is False
    assert captured["include_resource_assets"] is False
    assert captured["localization_transform"] is False
    transformed = captured["resource_transform"](
        object(), object(), tmp_path / "transform", {}, None, None
    )
    assert transformed.index_files[root.tq_root / "code.ccp"] == b"converted archive"
    assert transformed.report["codeArchiveConversion"] == code_report


def test_fsd_review_loading_is_delegated_to_the_verified_merge_engine(
    tmp_path, monkeypatch
):
    backend = MergeBackend(server_root=tmp_path / "server")
    prepared = object()
    expected = object()
    captured = {}

    def load(value, **kwargs):
        captured["prepared"] = value
        captured.update(kwargs)
        return expected

    monkeypatch.setattr(backend_module, "load_prepared_fsd_review", load)
    progress = object()
    detail = object()

    actual = backend.load_fsd_review(
        prepared,
        progress=progress,
        progress_detail=detail,
    )

    assert actual is expected
    assert captured == {
        "prepared": prepared,
        "progress": progress,
        "progress_detail": detail,
    }


def test_fsd_review_edits_are_delegated_to_bundle_rebuild(tmp_path, monkeypatch):
    backend = MergeBackend(server_root=tmp_path / "server")
    prepared = object()
    edits = {"types": {900000: {"name": "Revised"}}}
    expected = object()
    captured = {}

    def revise(value, values, **kwargs):
        captured["prepared"] = value
        captured["edits"] = values
        captured.update(kwargs)
        return expected

    monkeypatch.setattr(backend_module, "revise_prepared_fsd_rows", revise)

    actual = backend.revise_fsd_review(prepared, edits)

    assert actual is expected
    assert captured == {
        "prepared": prepared,
        "edits": edits,
        "progress": None,
        "progress_detail": None,
    }
