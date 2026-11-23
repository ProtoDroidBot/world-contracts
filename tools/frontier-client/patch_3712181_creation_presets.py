#!/usr/bin/env python3
"""Install Creation Presets in the native build 3712181 management window."""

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
MEMBER = "frontier/creation/client/management/view.pyc"
SUPPORT_SOURCES = (
    Path(__file__).with_name("creation_preset_view_adapter.py"),
    Path(__file__).with_name("creation_preset_scene_3712181_adapter.py"),
)
MODULE = (
    "32fe460a4807809b4709fa4f66685052c2cf063f8fa29e8cbc8622bdcf68635e",
    Path(__file__).with_name("creation_preset_view_3712181_adapter.py"),
    "_evejs_install_3712181_creation_preset_view",
    b"EVEJS_3712181_CREATION_PRESETS_ORIGINAL_V1",
    b"EVEJS_3712181_CREATION_PRESETS_ADAPTER_V1",
)


def inspect_archive(archive):
    with ZipFile(archive) as source:
        entries = [entry for entry in source.infolist() if entry.filename == MEMBER]
        if len(entries) != 1:
            raise CreationTransformPatchError(f"Expected exactly one {MEMBER}")
        return inspect_member(source.read(entries[0]), MODULE, support_sources=SUPPORT_SOURCES)


def patch_archive(archive):
    state, original = inspect_archive(archive)
    if state in {"source", "outdated"}:
        prepared = patched_member(original, *MODULE[1:], support_sources=SUPPORT_SOURCES)
        rewrite_archive(archive, {MEMBER: prepared})
    if inspect_archive(archive)[0] != "patched":
        raise CreationTransformPatchError("Creation Presets patch verification failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=[BUILD], required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        raise CreationTransformPatchError("Python 3.12 exactly is required for client bytecode")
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
