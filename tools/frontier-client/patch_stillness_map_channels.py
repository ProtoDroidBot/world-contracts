#!/usr/bin/env python3
"""Install the optional assembly channels in the verified Stillness map modules."""

import argparse
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import BadZipFile, ZipFile

from patch_frontier_creation_transform import (
    CreationTransformPatchError,
    inspect_member,
    patched_member,
    rewrite_archive,
)


GALAXY_MEMBER = "eve/client/script/ui/shared/mapView/mapView.pyc"
SYSTEM_MEMBER = "frontier/hud/system_view/layer.pyc"
SOURCE_HASHES = {
    3712181: {
        GALAXY_MEMBER: "106d745089a5244039bca1a41e0c02aeb3a80301f19bf9e3997ebc3ce2299809",
        SYSTEM_MEMBER: "9519ec627cc2fa7883d456b96efb7e7864deb8a1ca0bb41590b06d9627000df0",
    },
    3767371: {
        GALAXY_MEMBER: "37a2531b4ca80aaf2f5cefc456106d03f30cec05ef42370fa6bd1f88b7973252",
        SYSTEM_MEMBER: "c5da0176ac294f298d8e9cb151cf6128e1f504d9157caf61cc43308a415e49f8",
    },
}
PREVIOUS_SYSTEM_HASHES = {
    3712181: "b8f1f3315ee900da89bbe84e3cabfcd693efe76c4809046c800b64f1cd0f3cd3",
    3767371: "759d1c1e9c1c6571de172662c4fa58e799620b9e99831d7e816a77d61b148e5f",
}
ADAPTERS = {
    GALAXY_MEMBER: (
        Path(__file__).with_name("galaxy_map_channels_adapter.py"),
        "_evejs_install_galaxy_map_channels",
        b"EVEJS_STILLNESS_GALAXY_MAP_CHANNELS_ORIGINAL_V1",
        b"EVEJS_STILLNESS_GALAXY_MAP_CHANNELS_ADAPTER_V1",
    ),
    SYSTEM_MEMBER: (
        Path(__file__).with_name("solar_system_map_channels_adapter.py"),
        "_evejs_install_solar_system_map_channels",
        b"EVEJS_STILLNESS_SYSTEM_MAP_CHANNELS_ORIGINAL_V1",
        b"EVEJS_STILLNESS_SYSTEM_MAP_CHANNELS_ADAPTER_V1",
    ),
}


def inspect_archive(archive, build):
    if build not in SOURCE_HASHES:
        raise CreationTransformPatchError(f"Unsupported map channels build: {build}")
    if sys.version_info[:2] != (3, 12):
        raise CreationTransformPatchError("Stillness map channels require CPython 3.12")
    members = {}
    with ZipFile(archive) as source:
        names = source.namelist()
        for name, adapter in ADAPTERS.items():
            if names.count(name) != 1:
                raise CreationTransformPatchError(f"Expected exactly one {name}")
            members[name] = inspect_member(
                source.read(name), (SOURCE_HASHES[build][name], *adapter), optional=name == SYSTEM_MEMBER,
                previous_hashes=(PREVIOUS_SYSTEM_HASHES[build],) if name == SYSTEM_MEMBER else (),
            )
    states = {state for state, _ in members.values()}
    return (states.pop() if len(states) == 1 else "outdated"), members


def patch_archive(archive, build):
    _, members = inspect_archive(archive, build)
    replacements = {
        name: patched_member(original, *ADAPTERS[name], optional=name == SYSTEM_MEMBER)
        for name, (state, original) in members.items() if state != "patched"
    }
    if replacements:
        rewrite_archive(archive, replacements)
    if inspect_archive(archive, build)[0] != "patched":
        raise CreationTransformPatchError("Stillness map channel patch verification failed")


def expected_member_hashes(source_archive, build):
    state, members = inspect_archive(source_archive, build)
    if state != "source":
        raise CreationTransformPatchError("Expected retail Stillness map channel members")
    return {
        name: sha256(patched_member(original, *ADAPTERS[name], optional=name == SYSTEM_MEMBER)).hexdigest()
        for name, (_, original) in members.items()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=SOURCE_HASHES, required=True)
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
