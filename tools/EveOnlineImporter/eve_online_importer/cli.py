from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .core import discover_defaults, plan_import, scan_resources
from .deployment import apply_bundle, prepare_bundle, rollback_bundle, verify_bundle


def parse_stored_ids(values: list[str]) -> dict[int, int]:
    from .data import normalize_type_id_map

    result = {}
    for value in values:
        parts = value.replace("=", ":").split(":")
        if len(parts) != 2 or any(not part.isascii() or not part.isdecimal() for part in parts):
            raise ValueError(f"Invalid stored ID mapping {value!r}; use SOURCE:STORED")
        source, stored = map(int, parts)
        if source in result:
            raise ValueError(f"Source type ID {source} has more than one stored ID mapping")
        result[source] = stored
    return normalize_type_id_map(result)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Import EVE Online resources and selected item/ship data into EVE Frontier.")
    commands = parser.add_subparsers(dest="command", required=True)
    source, target = discover_defaults()
    for name in ("scan", "types", "plan", "prepare"):
        command = commands.add_parser(name)
        command.add_argument("--source", type=Path, default=source, help="EVE Online build, shared cache, or channel directory")
        command.add_argument("--target", type=Path, default=target, help="Frontier build, shared cache, or channel directory")
        command.add_argument("--output", type=Path, help="Write the JSON report to this file")
        if name in {"scan", "types"}:
            command.add_argument("--query", default="", help="Substring filter for indexed resources")
            if name == "scan":
                command.add_argument("--status", choices=("source-only", "identical", "conflict"))
            else:
                command.add_argument("--category-id", type=int, help="Source category ID, for example 6 for ships")
        else:
            command.add_argument("--resource", action="append", default=[], help="Logical res:/ path, quoted glob, or indexed source file; repeatable")
            command.add_argument("--type-id", type=int, action="append", default=[], help="Source item/ship type ID; repeatable")
            command.add_argument("--stored-id", action="append", default=[], metavar="SOURCE:STORED",
                                 help="Store a selected source type under a fresh ID and rewrite its links; repeatable")
            command.add_argument("--conflict-policy", choices=("keep-target", "replace", "error"), default="keep-target")
            command.add_argument("--keep-gr2", action="store_true", help="Skip CMF conversion and keep imported GR2 references")
            if name == "prepare":
                command.add_argument("--destination", required=True, type=Path, help="New/empty bundle directory outside both clients")
                command.add_argument("--server-data", type=Path, help="Explicit active Frontier gameStore/data authority (otherwise discovered by target build)")
    for name in ("apply", "verify", "rollback"):
        command = commands.add_parser(name)
        command.add_argument("bundle", type=Path)
        command.add_argument("--output", type=Path)
        if name == "verify":
            command.add_argument("--installed", action="store_true")
    commands.add_parser("gui")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "gui":
            from .gui import main as gui_main
            return gui_main()
        if args.command == "types":
            from .catalog import scan_types
            result = scan_types(args.source, args.target, args.query, args.category_id)
        elif args.command == "scan":
            result = scan_resources(args.source, args.target, args.query)
            if args.status:
                result["resources"] = [row for row in result["resources"] if row["status"] == args.status]
        elif args.command == "plan":
            mappings = parse_stored_ids(args.stored_id)
            options = {"type_id_map": mappings} if mappings else {}
            result = plan_import(args.source, args.target, args.resource, args.conflict_policy,
                                 args.type_id, **options)
            result = {**result, "geometryConversion": {
                "enabled": not args.keep_gr2,
                "status": ("CMF conversion disabled; GR2 references will be retained." if args.keep_gr2
                           else "GR2 meshes will be converted to CMF and imported references updated during staging."),
            }}
        elif args.command == "prepare":
            mappings = parse_stored_ids(args.stored_id)
            options = {"type_id_map": mappings} if mappings else {}
            result = prepare_bundle(args.source, args.target, args.resource, args.destination,
                                    args.conflict_policy, args.type_id, args.server_data,
                                    convert_geometry=not args.keep_gr2, **options)
        elif args.command == "apply":
            result = apply_bundle(args.bundle)
        elif args.command == "rollback":
            result = rollback_bundle(args.bundle)
        else:
            result = verify_bundle(args.bundle, args.installed)
        serialized = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(serialized, "utf-8")
            print(f"Report: {args.output.resolve()}")
        else:
            print(serialized)
        return 2 if result.get("blockers") or result.get("passed") is False else 0
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print(f"Import blocked: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
