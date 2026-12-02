from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .audit import SerenityAuditor
from .models import ImportAudit
from .reporting import write_audit
from .selection import apply_selection


def _add_selection_argument(parser: argparse.ArgumentParser) -> None:
    """Every stage of a build takes the same selection, or the gate fires.

    `prepare-bundle` cross-checks the four compiled reports against its own
    audit, so a selection given to some commands and not others is caught --
    but it is caught as a failed build after a long compile. Sharing one flag
    across all six keeps the GUI honest by construction.
    """

    parser.add_argument(
        "--selection",
        type=Path,
        help=(
            "A selection file naming the Serenity type IDs to import. "
            "Omit it to import everything the audit finds."
        ),
    )
    parser.add_argument(
        "--target-hull-liveries",
        action="store_true",
        help=(
            "Also import the Serenity SKINs for hulls the target already has. "
            "All or nothing, and off by default. A selection file carries "
            "this itself, so the two cannot be combined."
        ),
    )


def _audit_for(args: argparse.Namespace) -> ImportAudit:
    """Run the audit and narrow it to whatever scope the arguments asked for.

    Applied here, immediately after the audit and before anything reads it,
    because the narrowed audit IS the scope: `build_data_migration_plan` and
    every compiler take theirs from it.
    """

    from dataclasses import replace

    from .selection import SelectionError, TypeSelection

    # Both refusals are about arguments alone, so they happen before the audit
    # rather than after several seconds of one.
    type_ids = getattr(args, "type_ids", None)
    liveries = bool(getattr(args, "target_hull_liveries", False))
    if type_ids and args.selection:
        raise SystemExit(
            "Use either --type-id or --selection, not both: they would each "
            "define the scope of the same run."
        )
    # The selection file carries the switch, so a flag beside it is a second
    # place deciding the same thing -- and one the five stages would not all
    # be given. Refused rather than resolved in favour of either.
    if liveries and args.selection:
        raise SystemExit(
            "Use either --target-hull-liveries or --selection, not both: a "
            "selection file records the switch itself."
        )
    audit = SerenityAuditor(args.source, args.target).run()
    try:
        if type_ids:
            return TypeSelection.of(
                audit, type_ids, target_hull_liveries=liveries
            ).restrict(audit)
        if args.selection is None:
            return replace(audit, target_hull_liveries=True) if liveries else audit
        return apply_selection(audit, args.selection)
    except SelectionError as exc:
        raise SystemExit(str(exc)) from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="elysian-serenity-importer",
        description="Audit and import Serenity-only ships into Elysian Eve.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    audit = sub.add_parser("audit", help="Audit a Serenity repository")
    audit.add_argument("source", type=Path)
    audit.add_argument("--target", type=Path, default=Path.cwd())
    audit.add_argument("--output", type=Path)
    compile_sof = sub.add_parser(
        "compile-sof",
        help="Compile Serenity ship definitions into the target native SOF aggregate",
    )
    compile_sof.add_argument("source", type=Path)
    compile_sof.add_argument("--target", type=Path, default=Path.cwd())
    compile_sof.add_argument(
        "--destination",
        type=Path,
        default=Path("tools/SerenityImporter/runtime/compiled-sof"),
    )
    compile_sof.add_argument(
        "--type-id",
        type=int,
        action="append",
        dest="type_ids",
        help=(
            "Compile only these Serenity type IDs. A convenience form of "
            "--selection for a one-off run; the two cannot be combined."
        ),
    )
    plan_data = sub.add_parser(
        "plan-data",
        help="Resolve the complete cross-build FSD dependency closure",
    )
    plan_data.add_argument("source", type=Path)
    plan_data.add_argument("--target", type=Path, default=Path.cwd())
    plan_data.add_argument(
        "--output",
        type=Path,
        default=Path(
            "tools/SerenityImporter/runtime/data-migration-plan.json"
        ),
    )
    compile_fsd = sub.add_parser(
        "compile-fsd",
        help="Compile and native-verify the complete Serenity FSD migration",
    )
    compile_fsd.add_argument("source", type=Path)
    compile_fsd.add_argument("--target", type=Path, default=Path.cwd())
    compile_fsd.add_argument(
        "--destination",
        type=Path,
        default=Path(
            "tools/SerenityImporter/runtime/compiled-fsd"
        ),
    )
    compile_auxiliary = sub.add_parser(
        "compile-auxiliary",
        help="Compile and verify Info Bubbles and all localization languages",
    )
    compile_auxiliary.add_argument("source", type=Path)
    compile_auxiliary.add_argument(
        "--target", type=Path, default=Path.cwd()
    )
    compile_auxiliary.add_argument(
        "--destination",
        type=Path,
        default=Path(
            "tools/SerenityImporter/runtime/compiled-auxiliary"
        ),
    )
    compile_server = sub.add_parser(
        "compile-server",
        help=(
            "Compile and parity-verify Serenity server authority and "
            "market data"
        ),
    )
    compile_server.add_argument("source", type=Path)
    compile_server.add_argument(
        "--target", type=Path, default=Path.cwd()
    )
    compile_server.add_argument(
        "--destination",
        type=Path,
        default=Path(
            "tools/SerenityImporter/runtime/compiled-server"
        ),
    )
    prepare_bundle = sub.add_parser(
        "prepare-bundle",
        help=(
            "Package all verified Serenity client, server, SOF, asset, "
            "and market outputs"
        ),
    )
    prepare_bundle.add_argument("source", type=Path)
    prepare_bundle.add_argument(
        "--target", type=Path, default=Path.cwd()
    )
    prepare_bundle.add_argument(
        "--destination",
        type=Path,
        required=True,
    )
    prepare_bundle.add_argument(
        "--runtime-root",
        type=Path,
    )
    for selectable in (
        compile_sof,
        plan_data,
        compile_fsd,
        compile_auxiliary,
        compile_server,
        prepare_bundle,
        audit,
    ):
        _add_selection_argument(selectable)
    apply_bundle = sub.add_parser(
        "apply-bundle",
        help="Transactionally apply a prepared Serenity bundle",
    )
    apply_bundle.add_argument("bundle", type=Path)
    rollback = sub.add_parser(
        "rollback",
        help=(
            "Remove the active Serenity layer and restore its parent "
            "installation exactly"
        ),
    )
    rollback.add_argument(
        "--target", type=Path, default=Path.cwd()
    )
    rollback.add_argument(
        "--owner",
        type=Path,
        help=(
            "The EveJS folder holding the ownership record, when the layer "
            "was applied from a different folder that writes to the same EVE "
            "client. Refused unless that record names the client this target "
            "is configured to use. The whole layer comes off, including the "
            "owning folder's server files and market rows."
        ),
    )
    apply_patches = sub.add_parser(
        "apply-server-patches",
        help=(
            "Install only the Serenity server patches the target is missing, "
            "as their own removable layer. Run over an existing patch layer, "
            "this replaces it with one carrying the missing patches too."
        ),
    )
    apply_patches.add_argument(
        "--target", type=Path, default=Path.cwd()
    )
    apply_patches.add_argument(
        "--runtime-root",
        type=Path,
        help="Where to stage the patched files. Defaults to the tool runtime.",
    )
    apply_patches.add_argument(
        "--dry-run",
        action="store_true",
        help="Report which patches are missing without installing anything.",
    )
    rollback_patches = sub.add_parser(
        "rollback-server-patches",
        help=(
            "Remove the server-patch-only layer and restore its parent "
            "installation exactly"
        ),
    )
    rollback_patches.add_argument(
        "--target", type=Path, default=Path.cwd()
    )
    verify_install = sub.add_parser(
        "verify-install",
        help="Verify every installed Serenity artifact and market row",
    )
    verify_install.add_argument(
        "--target", type=Path, default=Path.cwd()
    )
    verify_native = sub.add_parser(
        "verify-native-install",
        help=(
            "Build every installed Serenity ship and wreck DNA through "
            "the target client's native Blue/Trinity runtime"
        ),
    )
    verify_native.add_argument(
        "--target", type=Path, default=Path.cwd()
    )
    verify_native.add_argument(
        "--compiled-sof-report",
        type=Path,
        default=Path(
            "tools/SerenityImporter/runtime/"
            "compiled-sof-with-wrecks/compiled-sof-report.json"
        ),
    )
    verify_native.add_argument(
        "--output",
        type=Path,
        default=Path(
            "tools/SerenityImporter/runtime/"
            "installed-native-model-matrix.json"
        ),
    )
    probe = sub.add_parser(
        "probe-sof", help="Inspect the target's native SOF aggregate"
    )
    probe.add_argument("--target", type=Path, default=Path.cwd())
    probe.add_argument(
        "--source",
        type=Path,
        help="Probe the discovered Serenity client instead of the target client",
    )
    probe.add_argument(
        "--include-names",
        action="store_true",
        help="Include every native SOF collection member name",
    )
    probe.add_argument(
        "--save",
        type=Path,
        help="No-op save and reload through the selected native runtime",
    )
    probe.add_argument(
        "--output",
        type=Path,
        default=Path("tools/SerenityImporter/runtime/native-sof-probe.json"),
    )
    sub.add_parser("gui", help="Open the graphical importer")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.command == "gui":
        from .ui.app import run

        return run()
    if args.command == "probe-sof":
        from .native import NativeSofRunner

        runner = (
            NativeSofRunner.for_serenity_source(args.source, args.target)
            if args.source
            else NativeSofRunner(args.target)
        )
        result = runner.inspect(
            args.output,
            include_names=args.include_names,
            save_path=args.save,
        )
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    if args.command == "compile-sof":
        from elysian_fsd.discovery import discover_build_profile
        from elysian_fsd.resource_index import ResourceIndex

        from .data import (
            build_data_migration_plan,
            localization_message_ids,
        )
        from .sof import (
            compile_sof_plan,
            create_resource_payload_plan,
            create_sof_merge_plan,
        )

        audit_result = _audit_for(args)
        source_index = ResourceIndex.load(
            Path(audit_result.source.client_root)
        )
        data_plan = build_data_migration_plan(
            audit_result,
            discover_build_profile(
                Path(audit_result.target.client_root)
            ),
            localization_message_ids(source_index),
        )
        # The plan is already at the selected scope, so its module and
        # dependent IDs are too. `--type-id` used to drop them wholesale here,
        # because there was no way to narrow them; now they follow the
        # selection and a partial run stages exactly the art its types need.
        dependents = [
            *data_plan.module_type_ids,
            *data_plan.dependent_type_ids,
        ]
        plan = create_sof_merge_plan(
            audit_result,
            source_index,
            audit_result.modelled,
            dependents,
        )
        resource_plan = create_resource_payload_plan(
            audit_result,
            source_index,
            dependents,
        )
        args.destination.mkdir(parents=True, exist_ok=True)
        (
            args.destination / "resource-payload-plan.json"
        ).write_text(
            json.dumps(
                resource_plan.to_dict(),
                indent=2,
                sort_keys=True,
            )
            + "\n",
            "utf-8",
        )
        result = compile_sof_plan(
            plan, args.target, args.destination
        )
        result["resourcePayloadPlan"] = resource_plan.to_dict()
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    if args.command == "plan-data":
        from elysian_fsd.discovery import discover_build_profile
        from elysian_fsd.resource_index import ResourceIndex

        from .data import (
            build_data_migration_plan,
            localization_message_ids,
        )

        audit_result = _audit_for(args)
        source_index = ResourceIndex.load(
            Path(audit_result.source.client_root)
        )
        plan = build_data_migration_plan(
            audit_result,
            discover_build_profile(
                Path(audit_result.target.client_root)
            ),
            localization_message_ids(source_index),
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(
                plan.to_dict(), indent=2, ensure_ascii=False
            )
            + "\n",
            "utf-8",
        )
        print(json.dumps(plan.to_dict(), indent=2, ensure_ascii=False))
        return 0
    if args.command == "compile-fsd":
        from elysian_fsd.discovery import discover_build_profile
        from elysian_fsd.resource_index import ResourceIndex

        from .data import (
            build_data_migration_plan,
            localization_message_ids,
        )
        from .fsd_compile import compile_fsd_migration

        audit_result = _audit_for(args)
        profile = discover_build_profile(
            Path(audit_result.target.client_root)
        )
        plan = build_data_migration_plan(
            audit_result,
            profile,
            localization_message_ids(
                ResourceIndex.load(
                    Path(audit_result.source.client_root)
                )
            ),
        )
        result = compile_fsd_migration(
            plan, audit_result, profile, args.destination
        )
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    if args.command == "compile-auxiliary":
        from elysian_fsd.discovery import discover_build_profile
        from elysian_fsd.resource_index import ResourceIndex

        from .auxiliary import compile_auxiliary_resources
        from .data import (
            build_data_migration_plan,
            localization_message_ids,
        )

        audit_result = _audit_for(args)
        plan = build_data_migration_plan(
            audit_result,
            discover_build_profile(
                Path(audit_result.target.client_root)
            ),
            localization_message_ids(
                ResourceIndex.load(
                    Path(audit_result.source.client_root)
                )
            ),
        )
        result = compile_auxiliary_resources(
            plan, audit_result, args.destination
        )
        print(
            json.dumps(
                result.report, indent=2, ensure_ascii=False
            )
        )
        return 0
    if args.command == "compile-server":
        from elysian_fsd.discovery import discover_build_profile
        from elysian_fsd.resource_index import ResourceIndex

        from .data import (
            build_data_migration_plan,
            localization_message_ids,
        )
        from .server import (
            compile_server_documents,
            write_server_compile,
        )

        audit_result = _audit_for(args)
        plan = build_data_migration_plan(
            audit_result,
            discover_build_profile(
                Path(audit_result.target.client_root)
            ),
            localization_message_ids(
                ResourceIndex.load(
                    Path(audit_result.source.client_root)
                )
            ),
        )
        result = compile_server_documents(
            plan, audit_result, args.target
        )
        report = write_server_compile(
            result, args.destination
        )
        print(
            json.dumps(
                report, indent=2, ensure_ascii=False
            )
        )
        return 0
    if args.command == "prepare-bundle":
        from .deployment import prepare_serenity_bundle

        bundle = prepare_serenity_bundle(
            args.source,
            args.target,
            args.destination,
            runtime_root=args.runtime_root,
            selection=args.selection,
            target_hull_liveries=args.target_hull_liveries,
        )
        print(
            json.dumps(
                bundle.build_report,
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0
    if args.command == "apply-bundle":
        from .deployment import (
            apply_prepared_bundle,
            load_prepared_bundle,
        )

        bundle = load_prepared_bundle(args.bundle)
        state = apply_prepared_bundle(bundle)
        # Repeated at apply time, not just at build time: the two are separate
        # commands and the operator applying a bundle may never have seen the
        # build report that first said the fitting rule was skipped.
        fitting = bundle.build_report.get("fittingRuntime", {})
        print(
            json.dumps(
                {
                    "applied": True,
                    "statePath": str(state),
                    "fittingRuntimeInstalled": bool(
                        fitting.get("installed", True)
                    ),
                    "warnings": list(fitting.get("warnings", [])),
                    "tablesNotCarried": bundle.build_report.get(
                        "tablesNotCarried", {}
                    ),
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0
    if args.command == "rollback":
        from .deployment import rollback_active_bundle

        print(
            json.dumps(
                rollback_active_bundle(args.target, args.owner),
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0
    if args.command == "apply-server-patches":
        from .server_patches import (
            apply_server_patches,
            plan_server_patches,
        )

        if args.dry_run:
            plan = plan_server_patches(args.target)
            print(
                json.dumps(
                    {"applied": False, "dryRun": True, **plan.to_dict()},
                    indent=2,
                    ensure_ascii=False,
                )
            )
            return 0
        report = apply_server_patches(
            args.target, runtime_root=args.runtime_root
        )
        print(json.dumps(report, indent=2, ensure_ascii=False))
        # A run that installed nothing because nothing was missing is a
        # success. A run that installed nothing because no rule could be built
        # for this server is not, and its reason is in `warnings`.
        return 0 if report["applied"] or not report["warnings"] else 1
    if args.command == "rollback-server-patches":
        from .server_patches import rollback_server_patches

        report = rollback_server_patches(args.target)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0 if report["passed"] else 1
    if args.command == "verify-install":
        from .deployment import verify_active_installation

        report = verify_active_installation(args.target)
        print(
            json.dumps(
                report, indent=2, ensure_ascii=False
            )
        )
        return 0 if report["passed"] else 1
    if args.command == "verify-native-install":
        from .verification import verify_installed_native_models

        report = verify_installed_native_models(
            args.target,
            args.compiled_sof_report,
            args.output,
        )
        print(
            json.dumps(
                {
                    "passed": report["passed"],
                    "modelCount": report["modelCount"],
                    "shipModelCount": report["shipModelCount"],
                    "stationWreckModelCount": report[
                        "stationWreckModelCount"
                    ],
                    "output": str(args.output.resolve()),
                },
                indent=2,
            )
        )
        return 0 if report["passed"] else 1
    audit = _audit_for(args)
    if args.output:
        write_audit(audit, args.output)
    print(json.dumps(audit.to_dict(), indent=2, ensure_ascii=False))
    return 0 if not audit.errors else 1
