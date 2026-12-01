#!/usr/bin/env python3
"""Install the SSU inventory picker into the verified Stillness recipe UI."""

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
SOURCE_3767371_SHA256 = {
    "frontier/digitalchemistry/client/controller.pyc":
        "d624ee6ff5d4a4f257e4edc2664e9ceb4387b46f263187f3fd7ebd5f2e9dec9b",
    "frontier/digitalchemistry/client/ui/active_recipe_panel.pyc":
        "b422ed358109f112bc8a274b3079759f27af71a90f10d28a98e0888163667883",
}
PREVIOUS_SHA256 = {
    "controller": {
        "748511d208a7fa9dfdeef5aaf6f13eb92fc3625a9dec7679b28b6845cb779f6b",
        "525fb4fa35e8ceb5ed428273d035376612b01363423dd2243889061bcce3a325",
        "57ce6965de0e10aab77b4d0aa1fb27801dfb3c81c51ff7e70fed3ca329ec3426",
        "785ffda2c84b52398cb4c5f12c660d0727c8826cb97f5ec200c35c735dc10d20",
        "782c81d6dc84b1bd75fba53cfbd621841a0c9cfb01f6592b21165e39cc0a7961",
        "2211cf1b2640c4844be062bcfa00ca259aad24f71f6e7f149a562868043192a8",
        "0a2c234d7fca85ae492bb5490ef9ae250bacdcb2cfc30ce8123433f28f2a47bd",
        "5b4475cf827316bed6cf55b7849f47d0cbd4ea7cf1d34ca55939a51f743b2f2f",
        "b7de61edf4a5399c26150953787b698d74f11b83d21f75a6a0af59ec35d77b49",
    },
    "panel": {
        "947654edae53e4b2f1c283f816885958a9ca1bfd6676ed79b2b10dee61134441",
        "1927c6aac67a5fc54926ea2f0f4955beb8d26091aa6c558ab172e540bd4cfbf4",
        "dc6a4b7251345b58369f7e82349629149a97e0533602cafe332b0dd7acdfbb62",
        "5894f883ac34915a6c5cb761229dcde91da40ebef452fbabcae6cb2efaa42d25",
        "94640f50a89265386d7bdedcc87c9f4c08bd36421e013d58528427ee22cf2438",
        "b4638fea705835682f1418e5145355729ac862c708af4c4cb4ade6ab71211956",
        "52c1c0cdaff6b8b27e6df188edf7a22c2aed83fd530e9358750e0ed276919cf3",
        "638ca54dc8806be0a1a5d700aa17da6140ea20c512e55a845685ce7e7d7fc3a8",
        "3acd3cc8bc8f36d43a10d40c172b7525dbc1259b3e91e56afd34ba6bd1150db4",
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
    raise ValueError("Digital Chemistry storage module differs from the exact Stillness source and patch")


def _inspect_archive(archive, build):
    if build not in (BUILD, 3767371) or sys.version_info[:2] != (3, 12):
        raise ValueError("Digital Chemistry storage requires Python 3.12 for builds 3712181 and 3767371")
    members = {}
    with zipfile.ZipFile(archive) as source:
        for name, (member, expected) in MEMBERS.items():
            if build == 3767371:
                expected = SOURCE_3767371_SHA256[name]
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
    parser.add_argument("--build", type=int, choices=[BUILD, 3767371], required=True)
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
