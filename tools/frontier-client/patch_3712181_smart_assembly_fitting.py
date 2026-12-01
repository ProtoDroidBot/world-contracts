#!/usr/bin/env python3
"""Install the Smart Assembly fitting editor in a verified assembly window."""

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
BUILD_MODULES = {
    BUILD: MODULE,
    # 3767371 retains the same Python payload under a different bytecode header.
    3767371: ("dfecf2681cc8653c16a763ac7df681ce32677d3d3331208125e4c7817c741795", *MODULE[1:]),
}


def inspect_archive(archive, build=BUILD):
    if sys.version_info[:2] != (3, 12):
        raise CreationTransformPatchError("Smart Assembly fitting requires CPython 3.12")
    with ZipFile(archive) as source:
        entries = [entry for entry in source.infolist() if entry.filename == MEMBER]
        if len(entries) != 1:
            raise CreationTransformPatchError(f"Expected exactly one {MEMBER}")
        try:
            return inspect_member(source.read(entries[0]), BUILD_MODULES[build], support_sources=SUPPORT)
        except CreationTransformPatchError as error:
            raise CreationTransformPatchError(f"Assembly window differs from the supported {build} source or patch") from error


def patch_archive(archive, build=BUILD):
    state, original = inspect_archive(archive, build)
    if state in {"source", "outdated"}:
        replacement = patched_member(original, *BUILD_MODULES[build][1:], support_sources=SUPPORT)
        rewrite_archive(archive, {MEMBER: replacement})
    if inspect_archive(archive, build)[0] != "patched":
        raise CreationTransformPatchError("Smart Assembly fitting patch verification failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=BUILD_MODULES, required=True)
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
