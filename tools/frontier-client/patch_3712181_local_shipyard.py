#!/usr/bin/env python3
"""Install the Smart Assembly building and shipyard UI for verified Stillness builds."""

import argparse
import hashlib
import importlib.util
import marshal
from pathlib import Path
import sys
import types
import zipfile

from patch_frontier_features import rewrite_archive
from prepare_3767371_rasp_berth_catalog import (
    DEPLOYMENT_MEMBER,
    DEPLOYMENT_MEMBER_SHA256,
    patched_deployment_member,
)


BUILD = 3712181
TARGET_BUILD = 3767371
ADAPTER = Path(__file__).with_name("local_shipyard_3712181_adapter.py")
CONSTRUCTION_ADAPTER = Path(__file__).with_name("assembly_construction_3712181_adapter.py")
CONSTRUCTION_ROLES = frozenset(("rendering", "details"))
MEMBERS = {
    "frontier/base_building/client/build/browse_mode/view_mode.pyc": (
        "build", "29ab05b56914d9e704f7b40c0b55c074221b457d241964b5fa2825581b310e15",
    ),
    "frontier/industry/common/data_loader.pyc": (
        "industry", "b1f4f4975069a02265f6715fe8095d17a77ed37c6a7b0305b95fb500efec5fbf",
    ),
    "eve/client/script/environment/spaceObject/spaceObject.pyc": (
        "rendering", "06dcda7a52ff9237ea924550fb43063c74987c74c4ec596721d121792c3e3b48",
    ),
    "frontier/base_building/client/construction_site/controllers.pyc": (
        "details", "a4818fd6d6f98a02c0b0c75368cb52207fb4c455cf183d1bdda74cd9f27af830",
    ),
}
SOURCE_HASHES = {
    BUILD: {name: digest for name, (_, digest) in MEMBERS.items()},
    TARGET_BUILD: {
        DEPLOYMENT_MEMBER: DEPLOYMENT_MEMBER_SHA256,
        "frontier/industry/common/data_loader.pyc": (
            "d526def424af964f6c2d5772030d975c66c2f1ca6f94e97201864d914a248649"
        ),
        "eve/client/script/environment/spaceObject/spaceObject.pyc": (
            "d685a4b4759d034eef7b8ca05c35b0917dcfacdd97c53fda2c7426f4d22374b1"
        ),
        "frontier/base_building/client/construction_site/controllers.pyc": (
            "3c85beef8ccd466ca6dc52ebe8425385062eb14a1bc71ca98ff24e30cfac88aa"
        ),
    },
}
PREVIOUS_SHA256 = {
    "build": frozenset((
        "2a23b7baec778c53c1bc69e2640b03e2f3035b8cb6fd77b5f9a5d26f50979333",
        "c5320d7448c20b84ca6b9d5a9c63038582f6177cdc59cdb6815083719f737652",
        "8b7a99994016b36cae8f603cf30510d65a4b13f103606c6913d645f566300262",
        "0acf9e4d8eea4d968f534681d8609dca31c52ec3fc10b131e46ac0abff4e9499",
        "846b9b934ea651884ee974cf7dd31c9593bea3ae35c613e3df7a416dde921a3c",
    )),
    "industry": frozenset((
        "9595b4301f884f913a615de03dba20ba8e16d1600e9aedfd629c077f4df3dcae",
        "de23f38c718b09cf811ac2b86d3b772aa4adfa7ba780ac863383a5c5632bb517",
        "28eb06bfc010d175375ccea2b2267a798f7d6b4d3aee5a5465fd207b27c01dc3",
        "e6d6afc5013735af0c64e357a960f9b7dbfda933477f3c5b1d04e7f2f0851e08",
        "0de009d49aa9b032df4986657b170f1ddf5498eaf9a3e585b0ce47df159473e8",
    )),
}
SOURCE_SENTINEL = b"EVEJS_3712181_LOCAL_SHIPYARD_ORIGINAL"
ADAPTER_SENTINEL = b"EVEJS_3712181_LOCAL_SHIPYARD_ADAPTER"


def patched_member(source, member, build=BUILD):
    original = marshal.loads(source[16:])
    construction_member = member in CONSTRUCTION_ROLES
    adapter_source = CONSTRUCTION_ADAPTER if construction_member else ADAPTER
    installer = "_evejs_install_assembly_construction" if construction_member else "_evejs_install_local_shipyard"
    install = f"{installer}(globals(), {member!r})\n"
    if build == TARGET_BUILD and member == "build":
        # Keep the native building-pack refresh used by the target Berth stage.
        install = (
            "_evejs_stock_claimed_packs = BrowseViewMode._update_claimed_packs\n"
            "try:\n"
            f"    {install}"
            "finally:\n"
            "    BrowseViewMode._update_claimed_packs = _evejs_stock_claimed_packs\n"
            "del _evejs_stock_claimed_packs\n"
        )
    adapter = compile(adapter_source.read_text(encoding="utf-8"), f"evejs/{adapter_source.name}",
                      "exec", dont_inherit=True)
    wrapper = compile(
        "import marshal as _evejs_shipyard_marshal\n"
        "exec(_evejs_shipyard_marshal.loads(b'EVEJS_3712181_LOCAL_SHIPYARD_ORIGINAL'[16:]))\n"
        "exec(_evejs_shipyard_marshal.loads(b'EVEJS_3712181_LOCAL_SHIPYARD_ADAPTER'))\n"
        f"{install}"
        "del _evejs_shipyard_marshal\n",
        original.co_filename, "exec", dont_inherit=True,
    )
    replacements = {SOURCE_SENTINEL: source, ADAPTER_SENTINEL: marshal.dumps(adapter)}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return source[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def _inspect_member(data, member, expected, build=BUILD):
    if len(data) < 16 or data[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Unexpected local shipyard module header")
    digest = hashlib.sha256(data).hexdigest()
    if digest == expected:
        return "source", data
    wrapper = marshal.loads(data[16:])
    if isinstance(wrapper, types.CodeType):
        originals = [value for value in wrapper.co_consts if isinstance(value, bytes)
                     and hashlib.sha256(value).hexdigest() == expected]
        if len(originals) == 1:
            original = originals[0]
            if build == BUILD and digest in PREVIOUS_SHA256.get(member, ()):
                return "outdated", original
            if build == TARGET_BUILD and member == "build" and patched_deployment_member(original) == data:
                return "outdated", original
            if patched_member(original, member, build) == data:
                return "patched", original
    raise ValueError(f"Local shipyard module differs from the exact {build} source and patch")


def _inspect_archive(archive, build):
    if build not in SOURCE_HASHES or sys.version_info[:2] != (3, 12):
        raise ValueError("Local shipyards require an exact Stillness build and Python 3.12")
    members = {}
    with zipfile.ZipFile(archive) as source:
        for name, (member, _) in MEMBERS.items():
            entries = [entry for entry in source.infolist() if entry.filename == name]
            if len(entries) != 1:
                raise ValueError(f"Expected exactly one {name} entry")
            members[name] = _inspect_member(source.read(entries[0]), member, SOURCE_HASHES[build][name], build)
    menu_states = {state for name, (state, _) in members.items() if MEMBERS[name][0] not in CONSTRUCTION_ROLES}
    site_states = {state for name, (state, _) in members.items() if MEMBERS[name][0] in CONSTRUCTION_ROLES}
    if menu_states == site_states and len(menu_states) == 1:
        return menu_states.pop(), members
    if menu_states == {"outdated"} and site_states in ({"source"}, {"patched"}):
        return "outdated", members
    if build == TARGET_BUILD and menu_states == {"source", "outdated"} and site_states == {"source"}:
        return "outdated", members
    raise ValueError("Smart Assembly building and shipyard support is only partially installed")


def inspect_archive(archive, build=BUILD):
    return _inspect_archive(archive, build)[0]


def expected_member_hashes(archive, build=BUILD):
    _, originals = _inspect_archive(archive, build)
    return {name: hashlib.sha256(patched_member(source, MEMBERS[name][0], build)).hexdigest()
            for name, (_, source) in originals.items()}


def patch_archive(archive, build=BUILD):
    state, originals = _inspect_archive(archive, build)
    if state in {"source", "outdated"}:
        rewrite_archive(archive, {
            name: patched_member(source, MEMBERS[name][0], build)
            for name, (_, source) in originals.items()
        })
    if inspect_archive(archive, build) != "patched":
        raise ValueError("Local shipyard patch verification failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=SOURCE_HASHES, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not args.check:
        patch_archive(args.archive, args.build)
    print(inspect_archive(args.archive, args.build))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, EOFError, TypeError, zipfile.BadZipFile) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
