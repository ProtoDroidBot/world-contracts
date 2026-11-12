#!/usr/bin/env python3
"""Read exact369 bytecode to attest the first post-park ballpark bind.

This uses marshal/dis only. No packaged client code is executed.
"""
import argparse
import dis
import hashlib
import json
import marshal
from pathlib import Path
import sys
import types
import zipfile

ARCHIVE_SHA = "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512"
MEMBERS = {
    "eve/client/script/remote/michelle.pyc": "84cc12fac0a1ad15b68b2f15600c512f7ed051f7cd28a7831e1182ffbd9062df",
    "eve/common/script/net/eveMoniker.pyc": "3119cc4326a1421f7264b02759fc8eabfa51f65228d0614d480d3cf68837cc29",
    "carbon/common/script/net/moniker.pyc": "02356ebcf532a743081ed453f6b5c10b32d71a18244172dd81571a6e30d8fd6d",
}
METHOD_LINES = {
    "Michelle._initialize": (223, 230), "Michelle.AddBallpark": (299, 326),
    "Park.__init__": (1042, 1071), "Park.InitializeRemoteBallpark": (2659, 2672),
    "Michelle._ApplyDestinyUpdate": (612, 652), "Park.SetState": (1318, 1412),
    "GetBallPark": (165, 168), "Moniker.Bind": (153, 217),
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def walk(code):
    yield code
    for value in code.co_consts:
        if isinstance(value, types.CodeType):
            yield from walk(value)


def inspect(archive):
    if sys.version_info[:2] != (3, 12):
        raise ValueError("Exact bytecode inspection requires CPython3.12")
    before = digest(archive.read_bytes())
    if before != ARCHIVE_SHA:
        raise ValueError("Exact original3693609 archive required")
    result = {"format": "evejs-3693609-ballpark-bootstrap-source-evidence-v1",
              "sourceArchiveSHA256": before, "members": {}, "methods": {}}
    with zipfile.ZipFile(archive) as source:
        for name, expected in MEMBERS.items():
            matches = [entry for entry in source.infolist() if entry.filename == name]
            if len(matches) != 1:
                raise ValueError("Ambiguous bytecode member: " + name)
            raw = source.read(matches[0])
            if digest(raw) != expected:
                raise ValueError("Bytecode member changed: " + name)
            result["members"][name] = {"sha256": expected, "bytes": len(raw)}
            root = marshal.loads(raw[16:])
            for code in walk(root):
                if code.co_qualname == "Moniker":
                    declaration = list(dis.get_instructions(code))
                    slot = next(index for index, entry in enumerate(declaration)
                                if entry.opname == "STORE_NAME" and entry.argval == "Bind")
                    defaults, function, make = declaration[slot - 3:slot]
                    if (defaults.opname != "LOAD_CONST" or defaults.argval != (None, None)
                            or function.opname != "LOAD_CONST" or function.argval.co_qualname != "Moniker.Bind"
                            or make.opname != "MAKE_FUNCTION" or make.arg != 1):
                        raise ValueError("Moniker.Bind declaration/defaults changed")
                    result["bindDeclaration"] = {"sourceLine": defaults.starts_line,
                        "arguments": list(function.argval.co_varnames[:function.argval.co_argcount]),
                        "defaults": list(defaults.argval), "makeFunctionFlags": make.arg}
                if code.co_qualname not in METHOD_LINES:
                    continue
                line = code.co_firstlineno
                instructions = []
                for entry in dis.get_instructions(code):
                    line = entry.starts_line if entry.starts_line is not None else line
                    if entry.opname in {"LOAD_ATTR", "STORE_ATTR", "LOAD_METHOD", "LOAD_CONST", "CALL", "RETURN_CONST", "POP_JUMP_IF_NONE"}:
                        value = entry.argval
                        if isinstance(value, types.CodeType):
                            value = {"code": value.co_qualname}
                        instructions.append({"offset": entry.offset, "sourceLine": line,
                                             "opcode": entry.opname, "argument": value})
                result["methods"][code.co_qualname] = {"member": name,
                    "sourceLines": list(METHOD_LINES[code.co_qualname]),
                    "codeSHA256": digest(code.co_code), "selectedInstructions": instructions}
    if (set(result["methods"]) != set(METHOD_LINES) or "bindDeclaration" not in result
            or digest(archive.read_bytes()) != before):
        raise ValueError("Source method inventory or archive changed")
    result["conclusion"] = {
        "nativeFirstPostParkBind": {"service": "beyonce", "method": "MachoBindObject",
                                    "arguments": ["current scalar solarSystemID", None]},
        "bindSignature": "Moniker.Bind(self, sess=None, call=None)",
        "order": ["AddBallpark calls _initialize; _initialize synchronously calls GetFormations",
                  "AddBallpark assigns __bp from destiny.Ballpark before constructing Park wrapper",
                  "Park constructor starts InitializeRemoteBallpark tasklet",
                  "InitializeRemoteBallpark constructs system-scoped moniker and calls Bind with no arguments",
                  "Moniker.Bind calls MachoBindObject(bindParams, call); call is None",
                  "AddBallpark later sets bpReady=True; SetState waits bpReady before applying state"],
        "qualifications": ["A scalar-system bind with no inline call proves this native path occurs after __bp creation",
                           "It does not prove bpReady=True; native SetState contains the readiness wait",
                           "Generic MachoBindObject with an inline call is not the audited milestone",
                           "Sending state from GetFormations can precede __bp creation and be silently discarded by _ApplyDestinyUpdate"],
    }
    result["scope"] = {"packagedClientCodeExecuted": False, "nativeEngineExecuted": False,
                       "retailMutated": False, "liveProcessesChanged": False}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.report.exists() and args.report.stat().st_nlink != 1:
        raise ValueError("Refusing to write a multiply-linked report")
    report, archive = args.report.resolve(), args.archive.resolve()
    if report == archive or report.is_relative_to(archive.parent):
        raise ValueError("Report overlaps immutable source")
    result = inspect(archive)
    if report.exists() and json.loads(report.read_text())["format"] != result["format"]:
        raise ValueError("Refusing to replace unrelated report")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"report": str(report), "methods": len(result["methods"]), "sourceUnchanged": True}))


if __name__ == "__main__":
    main()
