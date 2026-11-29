#!/usr/bin/env python3
"""Install the intact Smart Assembly relocation menu for Stillness 3712181."""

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


def inspect_archive(archive):
    if sys.version_info[:2] != (3, 12):
        raise CreationTransformPatchError("Smart Assembly relocation requires CPython 3.12")
    with ZipFile(archive) as source:
        entries = [entry for entry in source.infolist() if entry.filename == MEMBER]
        if len(entries) != 1:
            raise CreationTransformPatchError(f"Expected exactly one {MEMBER}")
        return inspect_member(source.read(entries[0]), MODULE)


def patch_archive(archive):
    state, original = inspect_archive(archive)
    if state in {"source", "outdated"}:
        rewrite_archive(archive, {MEMBER: patched_member(original, *MODULE[1:])})
    if inspect_archive(archive)[0] != "patched":
        raise CreationTransformPatchError("Smart Assembly relocation patch verification failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=[BUILD], required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        print(inspect_archive(args.archive)[0])
    else:
        patch_archive(args.archive)
        print("patched")


if __name__ == "__main__":
    try:
        main()
    except (CreationTransformPatchError, OSError, BadZipFile) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
