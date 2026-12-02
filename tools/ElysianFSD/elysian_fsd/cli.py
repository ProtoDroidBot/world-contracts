from __future__ import annotations

import argparse
import dataclasses
import json
import tempfile
import sys
from pathlib import Path

from .discovery import discover_build_profile
from .native_loader import NativeLoaderHost
from .paths import default_client_root, ensure_local_directories
from .documents import DocumentLoader
from .comparison import compare_table_exports
from .exports import discover_export_root
from .schema_registry import save_profile_manifest
from .native_export import export_client_tables, export_is_current
from .client_runtime import detect_client_runtime, resolve_client_python
from .evejs import save_suite_config
from .paths import REPO_ROOT


def _merge_client_command(args: argparse.Namespace) -> int:
    from .client_merge import prepare_client_merge
    from .deployment import apply_prepared_fsd_bundle

    root = discover_build_profile(Path(args.client))
    source = discover_build_profile(Path(args.source))
    staging_parent = Path(args.staging).resolve() if args.staging else None
    if staging_parent:
        staging_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="elysian-client-fsd-merge-",
        dir=staging_parent,
    ) as temporary:
        prepared = prepare_client_merge(
            root,
            source,
            Path(temporary) / "bundle",
            table_names=args.table,
            root_python=Path(args.root_python) if args.root_python else None,
            source_python=Path(args.source_python) if args.source_python else None,
            server_root=Path(args.server_root) if args.server_root else None,
            compare_matching_values=args.compare_matching_values,
            progress=(
                None
                if args.json
                else lambda message: print(f"[client-merge] {message}", file=sys.stderr)
            ),
        )
        output = prepared.report.to_dict()
        output["applied"] = False
        if args.apply:
            if prepared.bundle is None:
                output["message"] = "No source-only records or cached assets were found"
            else:
                state = apply_prepared_fsd_bundle(
                    prepared.bundle,
                    server_root=Path(args.server_root) if args.server_root else None,
                )
                output["applied"] = True
                output["installationState"] = str(state)
        if args.report:
            report_path = Path(args.report).resolve()
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(json.dumps(output, indent=2) + "\n", "utf-8")
        if args.json:
            print(json.dumps(output, indent=2))
        else:
            summary = output["summary"]
            action = "Applied" if output["applied"] else "Validated"
            print(
                f"{action} {summary['insertedRows']} source-only rows across "
                f"{summary['mergedTables']} FSD tables and "
                f"{summary['importedAssets']} cached assets."
            )
            if not args.apply and prepared.bundle is not None:
                print("No client files were changed. Re-run with --apply to install the merge.")
    return 0


def _rollback_client_merge_command(args: argparse.Namespace) -> int:
    from .deployment import rollback_active_fsd_bundle
    from .ownership import installation_dir, target_key

    server_root = Path(args.server_root or (REPO_ROOT / "server"))
    state = installation_dir(target_key(server_root)) / "active-installation.json"
    if not state.is_file():
        raise FileNotFoundError("No active client FSD merge is installed")
    current = json.loads(state.read_text("utf-8"))
    if not str(current.get("projectId", "")).startswith("client-merge-"):
        raise RuntimeError(
            "The active Elysian layer is not a client FSD merge; "
            "roll it back from the tool that owns it"
        )
    rollback_active_fsd_bundle(server_root=server_root)
    print("Rolled back the active client FSD merge to its exact baseline.")
    return 0


def _profile_command(args: argparse.Namespace) -> int:
    profile = discover_build_profile(Path(args.client))
    print(json.dumps(profile.to_dict(), indent=2))
    return 0 if profile.compatibility.value == "supported" else 2


def _verify_command(args: argparse.Namespace) -> int:
    profile = discover_build_profile(Path(args.client))
    host = NativeLoaderHost(profile, python_executable=_native_python(args))
    names = [args.table] if args.table else sorted(profile.tables)
    reports = []
    for index, name in enumerate(names, 1):
        report = host.verify_table(name)
        reports.append(report.to_dict())
        if not args.json:
            state = "PASS" if report.success else "FAIL"
            print(f"[{index:03}/{len(names):03}] {state:4} {report.table_name}: "
                  f"{report.row_count if report.row_count is not None else '-'} rows")
    if args.json:
        print(json.dumps(reports, indent=2))
    return 0 if reports and all(report["success"] for report in reports) else 3


def _native_python(args: argparse.Namespace) -> Path | None:
    return Path(args.native_python) if args.native_python else None


def _runtime_command(args: argparse.Namespace) -> int:
    profile = discover_build_profile(Path(args.client))
    runtime = detect_client_runtime(profile.bin_root)
    executable = resolve_client_python(profile.bin_root, _native_python(args))
    if args.save:
        save_suite_config(REPO_ROOT, {
            "clientPath": str(profile.tq_root), "nativePython": str(executable),
        })
    value = {
        "client": str(profile.tq_root), "build": profile.build,
        "version": list(runtime.version), "bits": runtime.bits,
        "dll": str(runtime.dll_path), "executable": str(executable),
    }
    print(json.dumps(value, indent=2) if args.json else
          f"{runtime.label}: {executable}\nClient: {profile.tq_root}")
    return 0


def _prove_command(args: argparse.Namespace) -> int:
    from .compiler import FsdCompiler
    from .encoder_verification import EncoderVerifier

    profile = discover_build_profile(Path(args.client))
    verifier = EncoderVerifier(profile, FsdCompiler(profile), native_host=
                               NativeLoaderHost(profile, python_executable=_native_python(args)))
    names = [args.table] if args.table else sorted(profile.tables)
    reports = []
    for index, name in enumerate(names, 1):
        report = verifier.verify(name)
        reports.append(dataclasses.asdict(report))
        if not args.json:
            print(f"[{index:03}/{len(names):03}] {'PASS' if report.success else 'FAIL'} "
                  f"{name}: {'; '.join(report.errors) or 'native mutation parity verified'}", flush=True)
    if args.json:
        print(json.dumps(reports, indent=2))
    return 0 if reports and all(report["success"] for report in reports) else 5


def _schemas_command(args: argparse.Namespace) -> int:
    profile = discover_build_profile(Path(args.client))
    save_profile_manifest(profile)
    loader = DocumentLoader(profile)
    names = [args.table] if args.table else sorted(profile.tables)
    failures = 0
    for index, name in enumerate(names, 1):
        try:
            document = loader.load(name)
            print(
                f"[{index:03}/{len(names):03}] PASS {document.table_name}: "
                f"{len(document.schema.fields)} root fields"
            )
        except Exception as exc:
            failures += 1
            print(f"[{index:03}/{len(names):03}] FAIL {name}: {exc}", file=sys.stderr)
    return 0 if not failures else 4


def _extract_command(args: argparse.Namespace) -> int:
    profile = discover_build_profile(Path(args.client))
    if (
        args.if_needed
        and args.table is None
        and not args.destination
        and export_is_current(profile)
    ):
        root = discover_export_root(profile.build)
        print(f"Native JSONL export is current: {root}")
        return 0
    names = [args.table] if args.table else None

    def progress(index: int, total: int, name: str) -> None:
        print(f"[{index:03}/{total:03}] EXTRACT {name}", flush=True)

    root = export_client_tables(
        profile,
        names,
        destination=Path(args.destination) if args.destination else None,
        python_executable=_native_python(args),
        progress=progress,
    )
    print(f"Native JSONL export ready: {root}")
    return 0


def _diff_command(args: argparse.Namespace) -> int:
    if args.to_build is None:
        args.to_build = discover_build_profile(Path(args.client)).build
    older = discover_export_root(args.from_build)
    newer = discover_export_root(args.to_build)
    if not older or not newer:
        raise FileNotFoundError("One or both ClientSDE build exports are unavailable")
    result = compare_table_exports(older, newer, args.table, detail_limit=args.limit)
    print(
        json.dumps(
            {
                "table": result.table_name,
                "fromBuild": args.from_build,
                "toBuild": args.to_build,
                "inserted": result.inserted,
                "updated": result.updated,
                "deleted": result.deleted,
                "unchanged": result.unchanged,
                "differences": [
                    {
                        "key": item.key,
                        "operation": item.operation,
                        "beforeHash": item.before_hash,
                        "afterHash": item.after_hash,
                    }
                    for item in result.differences
                ],
            },
            indent=2,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="elysian-fsd",
        description="Inspect and verify EVE cFSD resources without bypassing native loaders.",
    )
    parser.add_argument(
        "--client",
        default=str(default_client_root()),
        help="client, shared cache, or stillness/tq/utopia/nebula/nova folder",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    profile = subparsers.add_parser("profile", help="discover the client build and all FSD tables")
    profile.set_defaults(handler=_profile_command)
    verify = subparsers.add_parser("verify", help="load resources through their generated loaders")
    verify.add_argument("table", nargs="?", help="one table; omit to verify every table")
    verify.add_argument("--native-python", "--python27", dest="native_python", help="interpreter matching the client's Python ABI (--python27 is a legacy alias)")
    verify.add_argument("--json", action="store_true", help="write machine-readable reports")
    verify.set_defaults(handler=_verify_command)
    runtime = subparsers.add_parser("runtime", help="detect the client's Python ABI and validate its worker interpreter")
    runtime.add_argument("--native-python", "--python27", dest="native_python")
    runtime.add_argument("--json", action="store_true")
    runtime.add_argument("--save", action="store_true", help="remember the validated client and native interpreter")
    runtime.set_defaults(handler=_runtime_command)
    prove = subparsers.add_parser("prove", help="verify no-op, insert, edit and delete compilation against native loaders")
    prove.add_argument("table", nargs="?")
    prove.add_argument("--native-python", "--python27", dest="native_python")
    prove.add_argument("--json", action="store_true")
    prove.set_defaults(handler=_prove_command)
    schemas = subparsers.add_parser(
        "schemas", help="generate the build-specific inferred schema registry"
    )
    schemas.add_argument("table", nargs="?", help="one table; omit to profile every table")
    schemas.set_defaults(handler=_schemas_command)
    extract = subparsers.add_parser(
        "extract",
        help="export FSD rows locally through this client's generated loaders",
    )
    extract.add_argument("table", nargs="?", help="one table; omit to export every table")
    extract.add_argument("--native-python", "--python27", dest="native_python", help="interpreter matching the client's Python ABI")
    extract.add_argument("--destination", help="override the local JSONL cache directory")
    extract.add_argument(
        "--if-needed",
        action="store_true",
        help="return immediately when the complete local cache matches the client",
    )
    extract.set_defaults(handler=_extract_command)
    diff = subparsers.add_parser("diff", help="semantic table diff between JSONL build exports")
    diff.add_argument("table")
    diff.add_argument("--from-build", type=int, required=True)
    diff.add_argument("--to-build", type=int, help="destination build (default: selected client)")
    diff.add_argument("--limit", type=int, default=100)
    diff.set_defaults(handler=_diff_command)
    merge = subparsers.add_parser(
        "merge-client",
        help=(
            "union compatible FSD records and source-only cached assets from "
            "one EVE/Frontier client into the root client"
        ),
    )
    merge.add_argument("source", help="source client, shared cache, or channel folder")
    merge.add_argument(
        "--table",
        action="append",
        help="merge one table (repeatable; default: every compatible table)",
    )
    merge.add_argument("--root-python", help="native interpreter matching the root client")
    merge.add_argument("--source-python", help="native interpreter matching the source client")
    merge.add_argument(
        "--apply",
        action="store_true",
        help="transactionally install the verified merge (default is validation only)",
    )
    merge.add_argument("--report", help="write the JSON merge report to this path")
    merge.add_argument("--json", action="store_true", help="print the JSON merge report")
    merge.add_argument(
        "--compare-matching-values",
        action="store_true",
        help=(
            "compare decoded values for matching IDs and converted-row samples "
            "(default: native structure and key verification only)"
        ),
    )
    merge.add_argument("--staging", help="temporary-work parent directory")
    merge.add_argument("--server-root", help=argparse.SUPPRESS)
    merge.set_defaults(handler=_merge_client_command)
    rollback_merge = subparsers.add_parser(
        "rollback-client-merge",
        help="restore the exact baseline captured by the active client FSD merge",
    )
    rollback_merge.add_argument("--server-root", help=argparse.SUPPRESS)
    rollback_merge.set_defaults(handler=_rollback_client_merge_command)
    return parser


def main(argv: list[str] | None = None) -> int:
    ensure_local_directories()
    args = build_parser().parse_args(argv)
    try:
        return int(args.handler(args))
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(f"Elysian: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
