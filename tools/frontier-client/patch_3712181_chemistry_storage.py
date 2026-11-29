#!/usr/bin/env python3
"""Install the SSU inventory picker into the verified 3712181 recipe UI."""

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
ADAPTER = Path(__file__).with_name("chemistry_storage_adapter.py")
MEMBERS = {
    "frontier/digitalchemistry/client/controller.pyc": (
        "controller", "82cf18368ee120f9cad999ab4e41fbddaf5fc04ae41461b619a1abce45c20a2c",
    ),
    "frontier/digitalchemistry/client/ui/active_recipe_panel.pyc": (
        "panel", "803c92b1dd406696a6c0c8f62e20a1a373938f3eaa3ff23b3239882e557a4558",
    ),
}
PREVIOUS_SHA256 = {
    "controller": {
        "748511d208a7fa9dfdeef5aaf6f13eb92fc3625a9dec7679b28b6845cb779f6b",
        "525fb4fa35e8ceb5ed428273d035376612b01363423dd2243889061bcce3a325",
        "57ce6965de0e10aab77b4d0aa1fb27801dfb3c81c51ff7e70fed3ca329ec3426",
        "785ffda2c84b52398cb4c5f12c660d0727c8826cb97f5ec200c35c735dc10d20",
    },
    "panel": {
        "947654edae53e4b2f1c283f816885958a9ca1bfd6676ed79b2b10dee61134441",
        "1927c6aac67a5fc54926ea2f0f4955beb8d26091aa6c558ab172e540bd4cfbf4",
        "dc6a4b7251345b58369f7e82349629149a97e0533602cafe332b0dd7acdfbb62",
        "5894f883ac34915a6c5cb761229dcde91da40ebef452fbabcae6cb2efaa42d25",
    },
}
SOURCE_SENTINEL = b"EVEJS_3712181_CHEMISTRY_STORAGE_ORIGINAL_V1"
ADAPTER_SENTINEL = b"EVEJS_3712181_CHEMISTRY_STORAGE_ADAPTER_V1"


def patched_member(source, member):
    original = marshal.loads(source[16:])
    adapter = compile(ADAPTER.read_text(encoding="utf-8"), "evejs/chemistry_storage_adapter.py",
                      "exec", dont_inherit=True)
    wrapper = compile(
        "import marshal as _evejs_chemistry_storage_marshal\n"
        "exec(_evejs_chemistry_storage_marshal.loads(b'EVEJS_3712181_CHEMISTRY_STORAGE_ORIGINAL_V1'[16:]))\n"
        "exec(_evejs_chemistry_storage_marshal.loads(b'EVEJS_3712181_CHEMISTRY_STORAGE_ADAPTER_V1'))\n"
        f"_evejs_install_chemistry_storage(globals(), {member!r})\n"
        "del _evejs_chemistry_storage_marshal\n",
        original.co_filename, "exec", dont_inherit=True,
    )
    replacements = {SOURCE_SENTINEL: source, ADAPTER_SENTINEL: marshal.dumps(adapter)}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return source[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def _inspect_member(data, member, expected):
    if len(data) < 16 or data[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Unexpected Digital Chemistry storage module header")
    digest = hashlib.sha256(data).hexdigest()
    if digest == expected:
        return "source", data
    wrapper = marshal.loads(data[16:])
    if isinstance(wrapper, types.CodeType):
        originals = [value for value in wrapper.co_consts if isinstance(value, bytes)
                     and hashlib.sha256(value).hexdigest() == expected]
        if len(originals) == 1:
            if digest in PREVIOUS_SHA256[member]:
                return "outdated", originals[0]
            if patched_member(originals[0], member) == data:
                return "patched", originals[0]
    raise ValueError("Digital Chemistry storage module differs from the exact 3712181 source and patch")


def _inspect_archive(archive, build):
    if build != BUILD or sys.version_info[:2] != (3, 12):
        raise ValueError("Digital Chemistry storage requires build 3712181 and Python 3.12")
    members = {}
    with zipfile.ZipFile(archive) as source:
        for name, (member, expected) in MEMBERS.items():
            entries = [entry for entry in source.infolist() if entry.filename == name]
            if len(entries) != 1:
                raise ValueError(f"Expected exactly one {name} entry")
            members[name] = _inspect_member(source.read(entries[0]), member, expected)
    states = {state for state, _ in members.values()}
    if len(states) != 1:
        raise ValueError("Digital Chemistry storage adapter is only partially installed")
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
        raise ValueError("Digital Chemistry storage adapter verification failed")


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
