#!/usr/bin/env python3
"""Prepare an optional 3693609 XMPP-port archive candidate, never activate it.

The retail module has no port setting or advertised-port consumer. Change only
the reviewed constructor's one integer constant. The default remains 5222.
The staging owner must separately refresh/verify its manifest and ownership
receipts before using a candidate. This tool never edits its input archive.
"""
from __future__ import annotations

import argparse
import copy
import dis
import hashlib
import importlib.util
import json
import marshal
import os
from pathlib import Path
import sys
import struct
import tempfile
import types
import warnings
import zipfile

BUILD = 3693609
MEMBER = "xmpp/xmppConnection.pyc"
MEMBER_SHA256 = "43f906a815b896c54421f2908a9a6167f49a3ca31ccc70cacbfe3913b1f61562"
SOURCE_PORT = 5222
QUALNAME = "XmppConnection.__init__"
PORT_MARSHAL_OFFSET = 2278


def digest(data):
    return hashlib.sha256(data).hexdigest()


def walk(code):
    yield code
    for value in code.co_consts:
        if isinstance(value, types.CodeType):
            yield from walk(value)


def prepare_member(member, port, build=BUILD):
    if sys.version_info[:2] != (3, 12):
        raise ValueError("CPython 3.12 is required")
    if type(build) is not int or build != BUILD:
        raise ValueError("Only exact build 3693609 is supported")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("XMPP port must be an integer in 1..65535")
    if digest(member) != MEMBER_SHA256 or member[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Expected the exact unmodified 3693609 XMPP member")
    root = marshal.loads(member[16:])
    if not isinstance(root, types.CodeType):
        raise ValueError("Expected a module code object")
    matches = [code for code in walk(root) if code.co_qualname == QUALNAME]
    if len(matches) != 1:
        raise ValueError("Ambiguous XMPP constructor")
    constructor = matches[0]
    instructions = list(dis.get_instructions(constructor))
    stores = [i for i, item in enumerate(instructions)
              if item.opname == "STORE_ATTR" and item.argval == "port"]
    if len(stores) != 1 or stores[0] < 2:
        raise ValueError("Expected one constructor port assignment")
    load, receiver, store = instructions[stores[0] - 2:stores[0] + 1]
    if ((load.opname, load.argval, load.offset) != ("LOAD_CONST", SOURCE_PORT, 116)
            or (receiver.opname, receiver.argval) != ("LOAD_FAST", "self")
            or store.offset != 120
            or sum(item.opname == "LOAD_CONST" and item.arg == load.arg
                   for item in instructions) != 1):
        raise ValueError("Exact XMPP port constant assignment differs")
    if port == SOURCE_PORT:
        return member
    encoding = b"i" + struct.pack("<i", SOURCE_PORT)
    if member.count(encoding) != 1 or member[PORT_MARSHAL_OFFSET:PORT_MARSHAL_OFFSET + 5] != encoding:
        raise ValueError("Exact XMPP marshal integer span differs")
    # Preserve even marshal reference flags: only this int32 payload changes.
    return member[:PORT_MARSHAL_OFFSET + 1] + struct.pack("<i", port) + member[PORT_MARSHAL_OFFSET + 5:]


def no_redirects(path):
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise ValueError("Redirected archive path: " + str(part))


def read_member(archive):
    with zipfile.ZipFile(archive) as source:
        selected = [item for item in source.infolist() if item.filename == MEMBER]
        if len(selected) != 1:
            raise ValueError("Expected exactly one selected XMPP archive member")
        return source.read(selected[0])


def prepare_archive(source, output, port, build=BUILD, *, canonical_member=None, expected_member=None,
                    _staged_candidate=False):
    source, output = Path(os.path.abspath(source)), Path(os.path.abspath(output))
    no_redirects(source)
    no_redirects(output)
    if not source.is_file() or output.exists() or source == output:
        raise ValueError("A source file and a new, separate candidate path are required")
    repository = Path(__file__).resolve().parents[2]
    for protected in (repository / "clientbuilds", repository / "_local/frontier-client-stage"):
        if not _staged_candidate and output.is_relative_to(protected.resolve()):
            raise ValueError("Candidate output cannot be a retail or live-stage path")
    before = digest(source.read_bytes())
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".xmpp-port-candidate-", dir=output.parent)
    os.close(fd)
    temporary = Path(temporary)
    try:
        with zipfile.ZipFile(source) as archive:
            selected = [item for item in archive.infolist() if item.filename == MEMBER]
            if len(selected) != 1:
                raise ValueError("Expected exactly one selected XMPP archive member")
            member = archive.read(selected[0])
            if expected_member is not None and member != expected_member:
                raise ValueError("Current staged XMPP member differs from its verified receipt")
            replacement = prepare_member(canonical_member if canonical_member is not None else member, port, build)
            with warnings.catch_warnings(), zipfile.ZipFile(temporary, "w") as candidate:
                warnings.filterwarnings("ignore", message="Duplicate name:", category=UserWarning)
                candidate.comment = archive.comment
                for item in archive.infolist():
                    candidate.writestr(copy.copy(item), replacement if item is selected[0]
                                      else archive.read(item))
        if digest(source.read_bytes()) != before:
            raise ValueError("Input archive changed during candidate preparation")
        # link is an atomic, no-replace publication on Windows and POSIX.
        os.link(temporary, output)
        return {"format": "evejs-frontier-xmpp-port-candidate-v1", "build": build,
                "sourceArchiveSha256": before, "sourceUnchanged": True,
                "member": MEMBER, "sourceMemberSha256": digest(member),
                "candidateMemberSha256": digest(replacement),
                "sourcePort": SOURCE_PORT, "candidatePort": port,
                "candidateArchiveSha256": digest(output.read_bytes()),
                "activated": False,
                "pending": "Refresh and verify stage manifest/ownership receipts before use"}
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--build", type=int, default=BUILD)
    parser.add_argument("--port", type=int, default=SOURCE_PORT)
    args = parser.parse_args()
    print(json.dumps(prepare_archive(args.archive, args.out, args.port, args.build), sort_keys=True))


if __name__ == "__main__":
    main()
