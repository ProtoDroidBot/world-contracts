#!/usr/bin/env python3
"""Install the Smart Assembly fitting editor in the exact 3712181 assembly window."""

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
MEMBER = "frontier/smart_assemblies/client/window/window.pyc"
MODULE = (
    "005f1e77135a55e8597b2dec0098b38b9fc0a63761d1e70dc6c270002680613b",
    Path(__file__).with_name("smart_assembly_fitting_3712181_adapter.py"),
    "_evejs_install_3712181_smart_assembly_fitting",
    b"EVEJS_3712181_ASSEMBLY_FITTING_ORIGINAL_V1",
    b"EVEJS_3712181_ASSEMBLY_FITTING_ADAPTER_V1",
)
SUPPORT = (Path(__file__).with_name("smart_assembly_creation_scene_3712181_adapter.py"),)


def inspect_archive(archive):
    if sys.version_info[:2] != (3, 12):
        raise CreationTransformPatchError("Smart Assembly fitting requires CPython 3.12")
    with ZipFile(archive) as source:
        entries = [entry for entry in source.infolist() if entry.filename == MEMBER]
        if len(entries) != 1:
            raise CreationTransformPatchError(f"Expected exactly one {MEMBER}")
        try:
            return inspect_member(source.read(entries[0]), MODULE, support_sources=SUPPORT)
        except CreationTransformPatchError as error:
            raise CreationTransformPatchError("Assembly window differs from the supported 3712181 source or patch") from error


def patch_archive(archive):
    state, original = inspect_archive(archive)
    if state in {"source", "outdated"}:
        rewrite_archive(archive, {MEMBER: patched_member(original, *MODULE[1:], support_sources=SUPPORT)})
    if inspect_archive(archive)[0] != "patched":
        raise CreationTransformPatchError("Smart Assembly fitting patch verification failed")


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
