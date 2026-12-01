#!/usr/bin/env python3
"""Install the Smart Assembly context actions for Stillness."""

import argparse
from pathlib import Path
import sys
from zipfile import BadZipFile, ZipFile

from patch_frontier_creation_transform import (
    CreationTransformPatchError,
    inspect_member,
    patched_member,
    rewrite_archive,
)


BUILD = 3712181
MEMBER = "eve/client/script/ui/services/menusvc.pyc"
MODULE = (
    "fcd90946e2e40bc318338665caeaa0e0a24ca149b783413a080910b100136e53",
    Path(__file__).with_name("smart_assembly_relocation_3712181_adapter.py"),
    "_evejs_install_3712181_smart_assembly_relocation",
    b"EVEJS_3712181_ASSEMBLY_RELOCATION_ORIGINAL_V1",
    b"EVEJS_3712181_ASSEMBLY_RELOCATION_ADAPTER_V1",
)


PROFILES = {BUILD: MODULE, 3767371: ("e1624d291e6093f0f60bb782fac7e71ae0d5093173daaf2db0a0510b9847911f", *MODULE[1:])}


def inspect_archive(archive, build=BUILD):
    if build not in PROFILES:
        raise CreationTransformPatchError(f"Unsupported Stillness build: {build}")
    if sys.version_info[:2] != (3, 12):
        raise CreationTransformPatchError("Smart Assembly relocation requires CPython 3.12")
    with ZipFile(archive) as source:
        entries = [entry for entry in source.infolist() if entry.filename == MEMBER]
        if len(entries) != 1:
            raise CreationTransformPatchError(f"Expected exactly one {MEMBER}")
        return inspect_member(source.read(entries[0]), PROFILES[build])


def patch_archive(archive, build=BUILD):
    state, original = inspect_archive(archive, build)
    if state in {"source", "outdated"}:
        rewrite_archive(archive, {MEMBER: patched_member(original, *PROFILES[build][1:])})
    if inspect_archive(archive, build)[0] != "patched":
        raise CreationTransformPatchError("Smart Assembly relocation patch verification failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=PROFILES, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        print(inspect_archive(args.archive, args.build)[0])
    else:
        patch_archive(args.archive, args.build)
        print("patched")


if __name__ == "__main__":
    try:
        main()
    except (CreationTransformPatchError, OSError, BadZipFile) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
