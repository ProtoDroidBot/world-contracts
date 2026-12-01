#!/usr/bin/env python3
"""Install Smart Network Links on the stock Stillness tactical grid."""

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
MEMBER = "frontier/hud/tactical/grid/overlay.pyc"
MODULE = (
    "c3e436e646013ac1c4bd837d6ff6943e0c206e56d741058f854128396bbd6bee",
    Path(__file__).with_name("smart_network_links_3712181_adapter.py"),
    "_evejs_install_3712181_smart_network_links",
    b"EVEJS_3712181_SMART_NETWORK_LINKS_ORIGINAL_V1",
    b"EVEJS_3712181_SMART_NETWORK_LINKS_ADAPTER_V1",
)


PROFILES = {BUILD: MODULE, 3767371: ("9ea1261cba9a9e6eda356cca47dc90bc68c619fa33203291803be41f09d25ef5", *MODULE[1:])}


def inspect_archive(archive, build=BUILD):
    if build not in PROFILES:
        raise CreationTransformPatchError(f"Unsupported Stillness build: {build}")
    if sys.version_info[:2] != (3, 12):
        raise CreationTransformPatchError("Smart Network Links requires CPython 3.12")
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
        raise CreationTransformPatchError("Smart Network Links patch verification failed")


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
