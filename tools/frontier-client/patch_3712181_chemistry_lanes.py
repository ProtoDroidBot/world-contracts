#!/usr/bin/env python3
"""Install the Digital Chemistry lane selector into the verified Stillness archive."""

import argparse
import hashlib
import importlib.util
import inspect
import marshal
from pathlib import Path
import sys
import types
import zipfile

from patch_frontier_features import rewrite_archive
from patch_3767371_schema_status import _evejs_install_chemistry_schema_status


BUILD = 3712181
ADAPTER = Path(__file__).with_name("chemistry_lanes_adapter.py")
MEMBERS = {
    "frontier/digitalchemistry/client/facility.pyc": (
        "facility", "b1f669d7119620f92978aadfb727cef54fc769e399d3fa0a8e3b20c1a3e00944",
    ),
    "frontier/digitalchemistry/client/ui/page.pyc": (
        "page", "6b2c49ac4a64d1d4f51c76b0d64a78da9b240519ae09dbd410f8c26bab3be873",
    ),
}
SOURCE_3767371_SHA256 = {
    "frontier/digitalchemistry/client/facility.pyc":
        "46c443d90bfae5c554eda5bb08633f7effdc3ceabea498c7f612f10938be3f84",
    "frontier/digitalchemistry/client/ui/page.pyc":
        "a69242d694e30dcf1766b86cd3535141de2f25cd8f43efe93f5278a09a40bd33",
}
SOURCE_SENTINEL = b"EVEJS_3712181_CHEMISTRY_LANES_ORIGINAL_V1"
ADAPTER_SENTINEL = b"EVEJS_3712181_CHEMISTRY_LANES_ADAPTER_V1"


def patched_member(source, member, *, refresh_schema=False):
    original = marshal.loads(source[16:])
    adapter_source = ADAPTER.read_text(encoding="utf-8")
    schema_install = ""
    if refresh_schema:
        adapter_source += "\n\nimport uthread2\n\n" + inspect.getsource(_evejs_install_chemistry_schema_status)
        schema_install = "_evejs_install_chemistry_schema_status(globals())\n"
    adapter = compile(adapter_source, "evejs/chemistry_lanes_adapter.py",
                      "exec", dont_inherit=True)
    wrapper = compile(
        "import marshal as _evejs_chemistry_marshal\n"
        "exec(_evejs_chemistry_marshal.loads(b'EVEJS_3712181_CHEMISTRY_LANES_ORIGINAL_V1'[16:]))\n"
        "exec(_evejs_chemistry_marshal.loads(b'EVEJS_3712181_CHEMISTRY_LANES_ADAPTER_V1'))\n"
        f"_evejs_install_chemistry_lanes(globals(), {member!r})\n"
        f"{schema_install}"
        "del _evejs_chemistry_marshal\n",
        original.co_filename, "exec", dont_inherit=True,
    )
    replacements = {SOURCE_SENTINEL: source, ADAPTER_SENTINEL: marshal.dumps(adapter)}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return source[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def _inspect_member(data, member, expected, refresh_schema):
    if len(data) < 16 or data[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Unexpected Digital Chemistry bytecode header")
    if hashlib.sha256(data).hexdigest() == expected:
        return "source", data
    wrapper = marshal.loads(data[16:])
    if isinstance(wrapper, types.CodeType):
        originals = [value for value in wrapper.co_consts if isinstance(value, bytes)
                     and hashlib.sha256(value).hexdigest() == expected]
        if len(originals) == 1:
            original = originals[0]
            if patched_member(original, member, refresh_schema=refresh_schema) == data:
                return "patched", original
            if refresh_schema and patched_member(original, member) == data:
                return "outdated", original
    raise ValueError("Digital Chemistry module differs from the exact Stillness source and patch")


def _inspect_archive(archive, build):
    if build not in (BUILD, 3767371) or sys.version_info[:2] != (3, 12):
        raise ValueError("Digital Chemistry lanes require Python 3.12 for builds 3712181 and 3767371")
    members = {}
    with zipfile.ZipFile(archive) as source:
        for name, (member, expected) in MEMBERS.items():
            if build == 3767371:
                expected = SOURCE_3767371_SHA256[name]
            entries = [entry for entry in source.infolist() if entry.filename == name]
            if len(entries) != 1:
                raise ValueError(f"Expected exactly one {name}")
            members[name] = _inspect_member(
                source.read(entries[0]), member, expected, refresh_schema=build == 3767371 and member == "page",
            )
    states = {state for state, _ in members.values()}
    if states == {"patched", "outdated"}:
        return "outdated", members
    if len(states) != 1:
        raise ValueError("Digital Chemistry lane adapter is only partially installed")
    return states.pop(), members


def inspect_archive(archive, build=BUILD):
    return _inspect_archive(archive, build)[0]


def patch_archive(archive, build=BUILD):
    state, originals = _inspect_archive(archive, build)
    if state in {"source", "outdated"}:
        replacements = {}
        for name, (member_state, source) in originals.items():
            if member_state != "patched":
                member, _ = MEMBERS[name]
                replacements[name] = patched_member(
                    source, member, refresh_schema=build == 3767371 and member == "page",
                )
        rewrite_archive(archive, replacements)
    if inspect_archive(archive, build) != "patched":
        raise ValueError("Digital Chemistry lane patch verification failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=[BUILD, 3767371], required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        print(inspect_archive(args.archive, args.build))
    else:
        patch_archive(args.archive, args.build)
        print("patched")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, EOFError, TypeError, zipfile.BadZipFile) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
