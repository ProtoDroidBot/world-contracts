#!/usr/bin/env python3
"""Install optional production controls into a verified Stillness client."""

import argparse
import hashlib
import importlib.util
import marshal
from pathlib import Path
import sys
import types
import zipfile

from patch_frontier_features import rewrite_archive


BUILD = 3712181
TARGET_BUILD = 3767371
ADAPTER = Path(__file__).with_name("optional_production_3712181_adapter.py")
MEMBERS = {
    "frontier/digitalchemistry/client/ui/recipe_selection.pyc": (
        "chemistry", "e4641ec6e8b1b85f5635acc86c65c905c14dd508ee53f3b952f578308c4bff01",
    ),
    "frontier/industry/client/ui/active_blueprint_panel.pyc": (
        "industry", "99899b22a94a92d26f2f793f57fd7fdc709cfa9cc8eb553968bfd7be21a12713",
    ),
}
SOURCE_HASHES = {
    BUILD: {name: digest for name, (_, digest) in MEMBERS.items()},
    TARGET_BUILD: {
        "frontier/digitalchemistry/client/ui/recipe_selection.pyc": (
            "8144832e7f2167eed012fd168ff1a2b69fd52197c9fe1d23dbf8063b0c9e61f9"
        ),
        "frontier/industry/client/ui/active_blueprint_panel.pyc": (
            "f050e45665df5758ba2e8303d8ba5e482fc89ce9d2b6bcefef746f1c0cd6d5f0"
        ),
    },
}
PREVIOUS_SHA256 = {
    "chemistry": "9b3837825e5eccfff5172610b0164c3e68b8bb619ed9c7691a4ddccae755b6d0",
    "industry": "7d8b64bf4b07e1019e6db899161574e9ed36b4f2f9522024b9a9a82c61e66206",
}
PRE_HARDPOINT_SHA256 = {
    "chemistry": "ae1008ef8aaaeec0aae0553f67a946024337f8a9d78fb0ba3797a87e7446060c",
    "industry": "f43d35132640d84b4be22048f80a91883b2ba8fcef884df3a1fed930f526cb79",
}
PRE_EMERGENCY_CUTOVER_SHA256 = {
    "chemistry": "091c89dc865d345bee3a28e89fbf2519108fcb83148fe86f16cb9c387fdd4147",
    "industry": "546b808ab33154d5ed2f563590af24ad2da2b80e59442afab37b503ee423fab9",
}
PRE_OPTIONAL_SLOTS_SHA256 = {
    "chemistry": "2d7bed08dc6824d4eadb2f4dbb448a845585a38fb94c616e24a86bbc68e4cfc1",
    "industry": "1fda06e6ce7a1a089fc2d88a264edbdef0522144b355265eae2045a7bb9fc245",
}
PRE_OVERCLOCKER_SHA256 = {
    "chemistry": "9981e6556d87dd70894370f93703fce12dc1e2f1be70376fcc706570c5dc29ed",
    "industry": "8b42b8ce9c817bffb1705d345d6c9a0a5b474689cae6d39db29fc77b921779fd",
}
SOURCE_SENTINEL = b"EVEJS_3712181_OPTIONAL_PRODUCTION_ORIGINAL"
ADAPTER_SENTINEL = b"EVEJS_3712181_OPTIONAL_PRODUCTION_ADAPTER"


def patched_member(source, member):
    original = marshal.loads(source[16:])
    adapter = compile(ADAPTER.read_text(encoding="utf-8"), "evejs/optional_production_3712181_adapter.py",
                      "exec", dont_inherit=True)
    wrapper = compile(
        "import marshal as _evejs_optional_marshal\n"
        "exec(_evejs_optional_marshal.loads(b'EVEJS_3712181_OPTIONAL_PRODUCTION_ORIGINAL'[16:]))\n"
        "exec(_evejs_optional_marshal.loads(b'EVEJS_3712181_OPTIONAL_PRODUCTION_ADAPTER'))\n"
        f"_evejs_install_optional_production(globals(), {member!r})\n"
        "del _evejs_optional_marshal\n",
        original.co_filename, "exec", dont_inherit=True,
    )
    replacements = {SOURCE_SENTINEL: source, ADAPTER_SENTINEL: marshal.dumps(adapter)}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return source[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def _inspect_member(data, member, expected, build=BUILD):
    if len(data) < 16 or data[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Unexpected optional production module header")
    digest = hashlib.sha256(data).hexdigest()
    if digest == expected:
        return "source", data
    wrapper = marshal.loads(data[16:])
    if isinstance(wrapper, types.CodeType):
        originals = [value for value in wrapper.co_consts if isinstance(value, bytes)
                     and hashlib.sha256(value).hexdigest() == expected]
        if len(originals) == 1:
            if build == BUILD and digest in (
                PREVIOUS_SHA256[member], PRE_HARDPOINT_SHA256[member], PRE_EMERGENCY_CUTOVER_SHA256[member],
                PRE_OPTIONAL_SLOTS_SHA256[member], PRE_OVERCLOCKER_SHA256[member],
            ):
                return "outdated", originals[0]
            if patched_member(originals[0], member) == data:
                return "patched", originals[0]
    raise ValueError(f"Optional production module differs from the exact {build} source and patch")


def _inspect_archive(archive, build):
    if build not in SOURCE_HASHES or sys.version_info[:2] != (3, 12):
        raise ValueError("Optional production requires an exact Stillness build and Python 3.12")
    members = {}
    with zipfile.ZipFile(archive) as source:
        for name, (member, _) in MEMBERS.items():
            entries = [entry for entry in source.infolist() if entry.filename == name]
            if len(entries) != 1:
                raise ValueError(f"Expected exactly one {name} entry")
            members[name] = _inspect_member(source.read(entries[0]), member, SOURCE_HASHES[build][name], build)
    states = {state for state, _ in members.values()}
    if len(states) != 1:
        raise ValueError("Optional production is only partially installed")
    return states.pop(), members


def inspect_archive(archive, build=BUILD):
    return _inspect_archive(archive, build)[0]


def expected_member_hashes(archive, build=BUILD):
    _, originals = _inspect_archive(archive, build)
    return {name: hashlib.sha256(patched_member(source, MEMBERS[name][0])).hexdigest()
            for name, (_, source) in originals.items()}


def patch_archive(archive, build=BUILD):
    state, originals = _inspect_archive(archive, build)
    if state in {"source", "outdated"}:
        rewrite_archive(archive, {
            name: patched_member(source, MEMBERS[name][0])
            for name, (_, source) in originals.items()
        })
    if inspect_archive(archive, build) != "patched":
        raise ValueError("Optional production patch verification failed")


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
