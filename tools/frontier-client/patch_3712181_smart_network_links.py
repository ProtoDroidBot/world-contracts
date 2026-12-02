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
PREVIOUS_WRAPPER_HASHES = {
    BUILD: (
        "8a29718d6dcf2de8332f5d53d705cbb4b5c5d5a7356de218b5a871637170d450",
        "55b3fa43fee1440759b3226823b40c603cb32b0021f433375348e4baec6f27cc",
        "40f762b5895543a0ba5376d4d8762f3a42579f353cce3b2d9ae3f168ef856179",
    ),
    3767371: (
        "49aa5401b15a3d2b2fc770108f08a67e736d600f4e639276d194f29c3f676b3a",
        "c460c0f05d9a6f59ad71ca7b2efd307af8463d0604c0b1f70ac4e018c7d3fbed",
        "db6f160729082d96a8afa81adac81f7e4770c631f292c2d98d651c60e1fb5e5c",
    ),
}


def inspect_archive(archive, build=BUILD):
    if build not in PROFILES:
        raise CreationTransformPatchError(f"Unsupported Stillness build: {build}")
    if sys.version_info[:2] != (3, 12):
        raise CreationTransformPatchError("Smart Network Links requires CPython 3.12")
    with ZipFile(archive) as source:
        entries = [entry for entry in source.infolist() if entry.filename == MEMBER]
        if len(entries) != 1:
            raise CreationTransformPatchError(f"Expected exactly one {MEMBER}")
        return inspect_member(
            source.read(entries[0]), PROFILES[build], previous_hashes=PREVIOUS_WRAPPER_HASHES[build],
        )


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
