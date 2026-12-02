"""A partial import narrows one object, and everything else follows it."""

from __future__ import annotations

import json

import pytest

from serenity_importer.models import (
    ImportAudit,
    ModelledTypeAudit,
    ModuleAudit,
    SourceProfile,
    TargetProfile,
)
from serenity_importer.selection import (
    SelectionError,
    TypeSelection,
    apply_selection,
    selection_summary,
)


def _profile(build: int, kind: str):
    values = dict(
        repository_root="/repo",
        client_root="/client",
        export_root="/export",
        public_export_root="/public",
        version="0.12.7",
        build=build,
        region="serenity",
        index_sha256="0" * 64,
    )
    if kind == "source":
        return SourceProfile(resfiles_root="/resfiles", **values)
    return TargetProfile(**values)


def _type(type_id: int, category_id: int, name: str, blocked: bool = False):
    return ModelledTypeAudit(
        source_type_id=type_id,
        category_id=category_id,
        name=name,
        group_id=1,
        group_name="Frigate",
        market_group_id=None,
        graphic_id=type_id + 1000,
        sof_hull_name="hull",
        sof_faction_name="faction",
        sof_race_name="race",
        sof_material_set_id=None,
        published=True,
        source_only_bytes=1024,
        blockers=["missing icon"] if blocked else [],
    )


def _module(
    type_id: int,
    fits: list[int],
    restriction: str = "type",
    origins: list[str] | None = None,
    name: str | None = None,
):
    return ModuleAudit(
        source_type_id=type_id,
        name=name or f"module-{type_id}",
        group_id=2,
        group_name="Siege Module",
        market_group_id=None,
        icon_id=99,
        graphic_id=None,
        fits_type_ids=fits,
        restriction=restriction,
        origins=origins or ["hull-restricted"],
    )


@pytest.fixture
def audit() -> ImportAudit:
    return ImportAudit(
        format="elysian-serenity-audit",
        version=1,
        source=_profile(3416949, "source"),
        target=_profile(3396210, "target"),
        modelled=[
            _type(100, 6, "Hull A"),
            _type(101, 6, "Hull B"),
            _type(200, 18, "Drone"),
            _type(300, 65, "Structure", blocked=True),
        ],
        unpublished_ship_ids=[900],
        shared_ship_changes=[901],
        modules=[
            _module(500, [100]),
            _module(501, [101]),
            _module(502, [100, 101], restriction="group"),
        ],
    )


def test_restriction_keeps_only_named_types(audit: ImportAudit) -> None:
    narrowed = audit.restrict_to([100, 200])
    assert [entry.source_type_id for entry in narrowed.modelled] == [100, 200]


def test_restriction_does_not_mutate_the_original(audit: ImportAudit) -> None:
    audit.restrict_to([100])
    assert len(audit.modelled) == 4
    assert len(audit.modules) == 3


def test_derived_views_follow_the_restriction(audit: ImportAudit) -> None:
    """`ships` and `compatible_count` are what the compilers actually read."""

    narrowed = audit.restrict_to([100, 200])
    assert [ship.source_type_id for ship in narrowed.ships] == [100]
    assert narrowed.compatible_count == 2


def test_a_module_follows_the_hull_it_fits(audit: ImportAudit) -> None:
    narrowed = audit.restrict_to([100])
    assert [module.source_type_id for module in narrowed.modules] == [500, 502]


def test_a_module_goes_when_every_hull_it_fits_goes(
    audit: ImportAudit,
) -> None:
    """Including the group-restricted one, which fits the target's own ships.

    Nothing but a Serenity hull put it in the plan, so nothing keeps it there
    once that hull is out of scope.
    """

    narrowed = audit.restrict_to([200])
    assert narrowed.modules == []


def test_a_blocked_type_can_be_left_out(audit: ImportAudit) -> None:
    narrowed = audit.restrict_to([100, 200])
    assert narrowed.compatible_count == len(narrowed.modelled)


def test_an_unknown_type_is_refused(audit: ImportAudit) -> None:
    with pytest.raises(ValueError, match="777"):
        audit.restrict_to([100, 777])


def test_selection_round_trips_through_a_file(
    audit: ImportAudit, tmp_path
) -> None:
    path = TypeSelection.of(audit, [100, 200]).write(tmp_path / "sel.json")
    reloaded = TypeSelection.read(path)
    assert reloaded.type_ids == frozenset({100, 200})
    assert reloaded.source_build == 3416949
    assert reloaded.target_build == 3396210


def test_selection_refuses_a_different_build_pair(
    audit: ImportAudit, tmp_path
) -> None:
    """The IDs only mean anything against the pair they were chosen from."""

    path = TypeSelection.of(audit, [100]).write(tmp_path / "sel.json")
    payload = json.loads(path.read_text("utf-8"))
    payload["sourceBuild"] = 1234
    path.write_text(json.dumps(payload), "utf-8")
    with pytest.raises(SelectionError, match="source build 1234"):
        apply_selection(audit, path)


def test_selection_refuses_a_stale_type_id(
    audit: ImportAudit, tmp_path
) -> None:
    path = TypeSelection.of(audit, [100]).write(tmp_path / "sel.json")
    payload = json.loads(path.read_text("utf-8"))
    payload["typeIDs"] = [100, 777]
    path.write_text(json.dumps(payload), "utf-8")
    with pytest.raises(SelectionError, match="777"):
        apply_selection(audit, path)


def test_an_empty_selection_is_refused(audit: ImportAudit, tmp_path) -> None:
    """It would build a bundle that installs nothing and owns the target."""

    path = tmp_path / "sel.json"
    path.write_text(
        json.dumps(
            {
                "format": "serenity-importer/selection",
                "version": 1,
                "sourceBuild": 3416949,
                "targetBuild": 3396210,
                "typeIDs": [],
            }
        ),
        "utf-8",
    )
    with pytest.raises(SelectionError, match="empty"):
        apply_selection(audit, path)


def test_a_foreign_file_is_refused(audit: ImportAudit, tmp_path) -> None:
    path = tmp_path / "sel.json"
    path.write_text(json.dumps({"format": "something-else"}), "utf-8")
    with pytest.raises(SelectionError, match="Not a Serenity selection file"):
        apply_selection(audit, path)


def test_no_selection_leaves_the_audit_alone(audit: ImportAudit) -> None:
    assert apply_selection(audit, None) is audit


def test_summary_records_the_scope_for_the_bundle(audit: ImportAudit) -> None:
    summary = selection_summary(audit.restrict_to([100, 200]))
    assert summary["typeIDs"] == [100, 200]
    assert summary["typeCount"] == 2
    assert summary["typeCountByCategory"] == {"6": 1, "18": 1}
    assert summary["moduleTypeIDs"] == [500, 502]


# --------------------------------------------------------------------------
# The claim the whole feature rests on: narrowing the audit narrows the plan,
# and nothing downstream has to be told about the selection separately. This
# runs the real `build_data_migration_plan` over real export tables rather
# than asserting against the audit object again.
# --------------------------------------------------------------------------

HULL_A, MODULE_A, SKILL_A = 100, 500, 3424
HULL_B, MODULE_B, SKILL_B = 101, 501, 3425
HULL_GROUP, MODULE_GROUP, SKILL_GROUP = 900, 515, 257


def _write_table(root, name: str, rows: dict[int, dict]) -> None:
    with (root / f"{name}.jsonl").open("w", encoding="utf-8") as stream:
        for key, value in rows.items():
            stream.write(json.dumps({"_key": key, **value}) + "\n")


@pytest.fixture
def planned(tmp_path):
    """Two hulls, each with a module and a required skill of its own."""

    from types import SimpleNamespace

    source_root = tmp_path / "source"
    target_root = tmp_path / "target"
    source_root.mkdir()
    target_root.mkdir()
    _write_table(
        source_root,
        "types",
        {
            HULL_A: {"groupID": HULL_GROUP, "published": True},
            HULL_B: {"groupID": HULL_GROUP, "published": True},
            MODULE_A: {"groupID": MODULE_GROUP, "published": True},
            MODULE_B: {"groupID": MODULE_GROUP, "published": True},
            SKILL_A: {"groupID": SKILL_GROUP, "published": True},
            SKILL_B: {"groupID": SKILL_GROUP, "published": True},
        },
    )
    _write_table(
        source_root,
        "groups",
        {
            HULL_GROUP: {"categoryID": 6},
            MODULE_GROUP: {"categoryID": 7},
            SKILL_GROUP: {"categoryID": 16},
        },
    )
    _write_table(
        source_root,
        "typedogma",
        {
            key: {"dogmaAttributes": [], "dogmaEffects": []}
            for key in (HULL_A, HULL_B, MODULE_A, MODULE_B)
        },
    )
    _write_table(
        source_root,
        "requiredskillsfortypes",
        {MODULE_A: {str(SKILL_A): 1}, MODULE_B: {str(SKILL_B): 1}},
    )
    for name in ("types", "groups", "typedogma"):
        _write_table(target_root, name, {})

    def _modelled(type_id: int, name: str):
        entry = _type(type_id, 6, name)
        return entry

    full = ImportAudit(
        format="elysian-serenity-audit",
        version=1,
        source=_profile(3416949, "source"),
        target=_profile(3396210, "target"),
        modelled=[_modelled(HULL_A, "Hull A"), _modelled(HULL_B, "Hull B")],
        unpublished_ship_ids=[],
        shared_ship_changes=[],
        modules=[_module(MODULE_A, [HULL_A]), _module(MODULE_B, [HULL_B])],
    )
    full.source.export_root = str(source_root)
    full.target.export_root = str(target_root)
    # No client tree here. `build_data_migration_plan` reads one only to
    # compare table schemas between the two builds, and declines to compare
    # when an audit has none -- which is the supported synthetic case.
    full.source.client_root = ""
    full.target.client_root = ""
    profile = SimpleNamespace(
        tables={
            name: SimpleNamespace(name=name)
            for name in (
                "types",
                "typedogma",
                "dogmaattributes",
                "dogmaeffects",
                "groups",
                "requiredskillsfortypes",
            )
        }
    )
    return full, profile


def _plan_for(audit, profile):
    from serenity_importer.data import build_data_migration_plan

    return build_data_migration_plan(audit, profile)


def test_the_unrestricted_plan_carries_both_hulls(planned) -> None:
    plan = _plan_for(*planned)
    assert plan.ship_type_ids == [HULL_A, HULL_B]
    assert plan.module_type_ids == [MODULE_A, MODULE_B]


def test_restricting_the_audit_narrows_the_compiled_plan(planned) -> None:
    """No stage is told about the selection; they all read the same audit."""

    full, profile = planned
    plan = _plan_for(full.restrict_to([HULL_A]), profile)
    assert plan.ship_type_ids == [HULL_A]
    assert plan.module_type_ids == [MODULE_A]
    assert HULL_B not in plan.all_type_ids
    assert MODULE_B not in plan.all_type_ids


def test_every_build_command_accepts_the_same_selection_flag() -> None:
    """The gate in `prepare-bundle` only holds if all five can be told.

    Miss one and the build still fails -- `acceptance_gate_failures` compares
    the four compiled reports against the bundle's own audit -- but it fails
    after a full compile, which is an expensive way to learn about a typo.
    """

    from serenity_importer.cli import _parser

    parser = _parser()
    for command in (
        "compile-sof",
        "plan-data",
        "compile-fsd",
        "compile-auxiliary",
        "compile-server",
        "audit",
    ):
        args = parser.parse_args(
            [command, "src", "--selection", "sel.json"]
        )
        assert args.selection.name == "sel.json"
    bundle = parser.parse_args(
        [
            "prepare-bundle",
            "src",
            "--destination",
            "out",
            "--selection",
            "sel.json",
        ]
    )
    assert bundle.selection.name == "sel.json"


def test_a_dependent_of_a_dropped_root_is_dropped_with_it(planned) -> None:
    """The closure recomputes; nothing refcounts shared dependents by hand."""

    full, profile = planned
    plan = _plan_for(full.restrict_to([HULL_A]), profile)
    assert SKILL_A in plan.dependent_type_ids
    assert SKILL_B not in plan.dependent_type_ids
    assert SKILL_B not in {int(value) for value in plan.records["types"]}
