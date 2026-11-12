"""Decode server denial pickles using only the reviewed target exception classes.

No archive module is imported: the two class bodies are extracted from the
digest-pinned archive and built with deterministic stand-ins for client globals.
The unpickler accepts only that exact class, preventing arbitrary pickle imports.
"""
import builtins
import hashlib
import io
import json
import marshal
from pathlib import Path
import pickle
import sys
import types
import zipfile

ARCHIVE_SHA256 = "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512"
MODULE = "carbon.common.script.net.GPSExceptions"


def main():
    archive = Path(sys.argv[1])
    if hashlib.sha256(archive.read_bytes()).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("Unexpected client archive")
    with zipfile.ZipFile(archive) as source:
        matches = [member for member in source.infolist() if member.filename == MODULE.replace(".", "/") + ".pyc"]
        if len(matches) != 1:
            raise ValueError("Ambiguous target exception module")
        code = marshal.loads(source.read(matches[0])[16:])
    globals_ = {
        "__name__": MODULE,
        "__builtins__": builtins,
        "blue": types.SimpleNamespace(os=types.SimpleNamespace(GetWallclockTimeNow=lambda: 123)),
        "eveMachoVersion": types.SimpleNamespace(machoVersion=489),
        "boot": types.SimpleNamespace(version=20.04, build=3693609, codename="cycle-7", region="ccp", role="client"),
        "sm": types.SimpleNamespace(services={}),
    }
    for name, base in (("GPSException", Exception), ("GPSTransportClosed", None)):
        bodies = [value for value in code.co_consts if isinstance(value, types.CodeType) and value.co_name == name]
        if len(bodies) != 1:
            raise ValueError("Missing reviewed target class")
        globals_[name] = builtins.__build_class__(types.FunctionType(bodies[0], globals_), name, base or globals_["GPSException"])
    target_class = globals_["GPSTransportClosed"]

    class RestrictedTargetUnpickler(pickle.Unpickler):
        def find_class(self, module, name):
            if (module, name) != (MODULE, "GPSTransportClosed"):
                raise ValueError("Unsupported pickle global: " + module + "." + name)
            return target_class

    values = []
    for encoded in json.loads(sys.stdin.read()):
        decoded = RestrictedTargetUnpickler(io.BytesIO(bytes.fromhex(encoded))).load()
        assert type(decoded) is target_class
        values.append({"module": type(decoded).__module__, "reason": decoded.reason,
                       "reasonCode": decoded.reasonCode, "reasonArgs": decoded.reasonArgs,
                       "build": decoded.build, "machoVersion": decoded.machoVersion})
    print(json.dumps(values))


if __name__ == "__main__":
    main()
