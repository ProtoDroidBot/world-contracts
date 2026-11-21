#!/usr/bin/env python3
"""Prepare an opt-in exact3693609 local strafe-input disable candidate.

Only the first operation after RESUME in the reviewed request handler becomes
RETURN_CONST None. The original body, flags, caches and all other methods stay
present for exact restoration. This tool never edits its input archive.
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
import tempfile
import types
import warnings
import zipfile

from prepare_frontier_xmpp_port_3693609 import no_redirects

BUILD = 3693609
MEMBER = "frontier/navigation/client/integration.pyc"
MEMBER_SHA256 = "6dde4923e7fc207fc1d472767463befaf0eb86d3ac1d580a6c4acf41fa3440ee"
QUALNAME = "ShipNavigationIntegration._handle_strafe_request"
CODE_SHA256 = "6546cd007aa12c2ee1482cbec1e9f2dee3ed9e4d2d628d6e6c76106ab53bb386"
CODE_OFFSET = 32858
GUARD_OFFSET = CODE_OFFSET + 2


def digest(data):
    return hashlib.sha256(data).hexdigest()


def walk(code):
    yield code
    for value in code.co_consts:
        if isinstance(value, types.CodeType):
            yield from walk(value)


def prepare_member(member, disabled=True, build=BUILD):
    if sys.version_info[:2] != (3, 12) or type(build) is not int or build != BUILD:
        raise ValueError("Exact build3693609 and CPython3.12 are required")
    if type(disabled) is not bool:
        raise ValueError("Strafe input disabled selection must be a bool")
    if digest(member) != MEMBER_SHA256 or member[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Expected the exact unmodified3693609 navigation integration member")
    root = marshal.loads(member[16:])
    matches = [code for code in walk(root) if code.co_qualname == QUALNAME]
    if len(matches) != 1:
        raise ValueError("Ambiguous strafe request handler")
    code = matches[0]
    instructions = list(dis.get_instructions(code))
    if (digest(code.co_code) != CODE_SHA256 or code.co_consts != (None,)
            or code.co_argcount != 2 or code.co_flags != 16777219
            or [(item.offset, item.opname, item.argval) for item in instructions[:2]] !=
               [(0, "RESUME", 0), (2, "LOAD_GLOBAL", "raise_if_throttled")]
            or member.count(code.co_code) != 1 or member[CODE_OFFSET:CODE_OFFSET + len(code.co_code)] != code.co_code):
        raise ValueError("Exact strafe handler code/entry span differs")
    if not disabled:
        return member
    guard = bytes((dis.opmap["RETURN_CONST"], 0))
    return member[:GUARD_OFFSET] + guard + member[GUARD_OFFSET + 2:]


def read_member(archive):
    with zipfile.ZipFile(archive) as source:
        selected = [item for item in source.infolist() if item.filename == MEMBER]
        if len(selected) != 1:
            raise ValueError("Expected exactly one navigation integration archive member")
        return source.read(selected[0])


def prepare_archive(source, output, disabled=True, build=BUILD, *, canonical_member=None,
                    expected_member=None, _staged_candidate=False):
    source, output = Path(os.path.abspath(source)), Path(os.path.abspath(output))
    no_redirects(source); no_redirects(output)
    if not source.is_file() or output.exists() or source == output:
        raise ValueError("A source file and a new separate candidate path are required")
    repository = Path(__file__).resolve().parents[2]
    for protected in (repository / "clientbuilds", repository / "_local/frontier-client-stage"):
        if not _staged_candidate and output.is_relative_to(protected.resolve()):
            raise ValueError("Candidate cannot be published inside retail or a live stage")
    before = digest(source.read_bytes())
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".strafe-input-candidate-", dir=output.parent)
    os.close(fd)
    temporary = Path(temporary)
    try:
        with zipfile.ZipFile(source) as archive:
            selected = [item for item in archive.infolist() if item.filename == MEMBER]
            if len(selected) != 1:
                raise ValueError("Expected exactly one navigation integration archive member")
            current = archive.read(selected[0])
            if expected_member is not None and current != expected_member:
                raise ValueError("Current navigation integration differs from its receipt")
            replacement = prepare_member(canonical_member if canonical_member is not None else current,
                                         disabled, build)
            with warnings.catch_warnings(), zipfile.ZipFile(temporary, "w") as candidate:
                warnings.filterwarnings("ignore", message="Duplicate name:", category=UserWarning)
                candidate.comment = archive.comment
                for item in archive.infolist():
                    candidate.writestr(copy.copy(item), replacement if item is selected[0] else archive.read(item))
        if digest(source.read_bytes()) != before:
            raise ValueError("Input archive changed during candidate preparation")
        os.link(temporary, output)  # Atomic no-overwrite publication.
        return {"format": "evejs-frontier-strafe-input-candidate-v1", "build": build,
                "sourceArchiveSha256": before, "sourceUnchanged": True, "member": MEMBER,
                "sourceMemberSha256": digest(current), "candidateMemberSha256": digest(replacement),
                "disabled": disabled, "candidateArchiveSha256": digest(output.read_bytes()),
                "activated": False}
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--disabled", action=argparse.BooleanOptionalAction, default=True)
    args = parser.parse_args()
    print(json.dumps(prepare_archive(args.archive, args.out, args.disabled), sort_keys=True))


if __name__ == "__main__":
    main()
