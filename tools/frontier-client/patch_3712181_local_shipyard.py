#!/usr/bin/env python3
"""Install the Smart Assembly Build Menu and local shipyard UI for 3712181."""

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
ADAPTER = Path(__file__).with_name("local_shipyard_3712181_adapter.py")
MEMBERS = {
    "frontier/base_building/client/build/browse_mode/view_mode.pyc": (
        "build", "29ab05b56914d9e704f7b40c0b55c074221b457d241964b5fa2825581b310e15",
    ),
    "frontier/industry/common/data_loader.pyc": (
        "industry", "b1f4f4975069a02265f6715fe8095d17a77ed37c6a7b0305b95fb500efec5fbf",
    ),
}
PREVIOUS_SHA256 = {
    "build": frozenset((
        "2a23b7baec778c53c1bc69e2640b03e2f3035b8cb6fd77b5f9a5d26f50979333",
        "c5320d7448c20b84ca6b9d5a9c63038582f6177cdc59cdb6815083719f737652",
        "8b7a99994016b36cae8f603cf30510d65a4b13f103606c6913d645f566300262",
    )),
    "industry": frozenset((
        "9595b4301f884f913a615de03dba20ba8e16d1600e9aedfd629c077f4df3dcae",
        "de23f38c718b09cf811ac2b86d3b772aa4adfa7ba780ac863383a5c5632bb517",
        "28eb06bfc010d175375ccea2b2267a798f7d6b4d3aee5a5465fd207b27c01dc3",
    )),
}
SOURCE_SENTINEL = b"EVEJS_3712181_LOCAL_SHIPYARD_ORIGINAL"
ADAPTER_SENTINEL = b"EVEJS_3712181_LOCAL_SHIPYARD_ADAPTER"


def patched_member(source, member):
    original = marshal.loads(source[16:])
    adapter = compile(ADAPTER.read_text(encoding="utf-8"), "evejs/local_shipyard_3712181_adapter.py",
                      "exec", dont_inherit=True)
    wrapper = compile(
        "import marshal as _evejs_shipyard_marshal\n"
        "exec(_evejs_shipyard_marshal.loads(b'EVEJS_3712181_LOCAL_SHIPYARD_ORIGINAL'[16:]))\n"
        "exec(_evejs_shipyard_marshal.loads(b'EVEJS_3712181_LOCAL_SHIPYARD_ADAPTER'))\n"
        f"_evejs_install_local_shipyard(globals(), {member!r})\n"
        "del _evejs_shipyard_marshal\n",
        original.co_filename, "exec", dont_inherit=True,
    )
    replacements = {SOURCE_SENTINEL: source, ADAPTER_SENTINEL: marshal.dumps(adapter)}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return source[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def _inspect_member(data, member, expected):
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
            if digest in PREVIOUS_SHA256[member]:
                return "outdated", original
            if patched_member(original, member) == data:
                return "patched", original
    raise ValueError("Local shipyard module differs from the exact 3712181 source and patch")


def _inspect_archive(archive, build):
    if build != BUILD or sys.version_info[:2] != (3, 12):
        raise ValueError("Local shipyards require build 3712181 and Python 3.12")
    members = {}
    with zipfile.ZipFile(archive) as source:
        for name, (member, expected) in MEMBERS.items():
            entries = [entry for entry in source.infolist() if entry.filename == name]
            if len(entries) != 1:
                raise ValueError(f"Expected exactly one {name} entry")
            members[name] = _inspect_member(source.read(entries[0]), member, expected)
    states = {state for state, _ in members.values()}
    if len(states) != 1:
        raise ValueError("Local shipyard support is only partially installed")
    return states.pop(), members


def inspect_archive(archive, build=BUILD):
    return _inspect_archive(archive, build)[0]


def patch_archive(archive, build=BUILD):
    state, originals = _inspect_archive(archive, build)
    if state in {"source", "outdated"}:
        rewrite_archive(archive, {
            name: patched_member(source, MEMBERS[name][0])
            for name, (_, source) in originals.items()
        })
    if inspect_archive(archive, build) != "patched":
        raise ValueError("Local shipyard patch verification failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=[BUILD], required=True)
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
