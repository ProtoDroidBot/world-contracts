#!/usr/bin/env python3
"""Inspect exact3693609 Destiny metadata/defaults and independently decode sender fixtures.

Only constructs an isolated native Ballpark to read its field registry and
constructor defaults. Does not initialize Blue engine services, apply global
settings, start a park, open a client, or invoke a live process. Structural
decoding here is distinct from an actual native ReadFullStateFromStream test.
"""
import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import struct
import sys

NATIVE_SHA256 = "5367befd73c9bcaddb7c2471fee2a3e87d8d87d58a5ac95df70c84fc0b87f780"
ARCHIVE_SHA256 = "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512"
KNOBS = ["maxBankAngle", "bankAgility", "relevelAgility", "manualStopTimescale", "bankGain", "strafeOnsetTimescale",
         "bankTurnTimescale", "bankReleaseTimescale", "bankLandingTimescale", "brakeForwardScale", "brakeLateralScale", "brakeOnsetTimescale"]
OFFSETS = [0xe8, 0xf0, 0xf8, 0x100, 0x118, 0x110, 0x120, 0x130, 0x108, 0x148, 0x150, 0x158]
TYPES = {"int64": "q", "uint8": "B", "int8": "b", "uint32": "I", "int32": "i", "float32": "f", "float64": "d", "vector3d64": "ddd"}
TRAILERS = {0: [("followRange", "f"), ("targetPoint", "ddd")], 1: [("followID", "q"), ("followRange", "f")], 2: [],
            3: [("targetPoint", "ddd"), ("effectStamp", "q"), ("totalDistance", "d"), ("minimumRange", "d"), ("ownerID", "q")],
            4: [("followID", "q"), ("followRange", "f")], 10: [], 11: []}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def pe_layout(data):
    pe = struct.unpack_from("<I", data, 0x3c)[0]
    require(data[pe:pe + 4] == b"PE\0\0", "Native input is not a PE image")
    count, optional_size = struct.unpack_from("<H", data, pe + 6)[0], struct.unpack_from("<H", data, pe + 20)[0]
    optional = pe + 24
    require(struct.unpack_from("<H", data, optional)[0] == 0x20b, "Native image must be PE32+")
    image_base = struct.unpack_from("<Q", data, optional + 24)[0]
    sections = []
    for index in range(count):
        header = optional + optional_size + index * 40
        virtual_size, rva, size, offset = struct.unpack_from("<IIII", data, header + 8)
        sections.append((rva, max(size, virtual_size), offset))
    def file_offset(rva):
        for start, size, offset in sections:
            if start <= rva < start + size:
                return offset + rva - start
        raise ValueError("RVA outside native image")
    def relative(file_offset):
        for start, size, offset in sections:
            if offset <= file_offset < offset + size:
                return start + file_offset - offset
        raise ValueError("File offset outside native image")
    return image_base, file_offset, relative


def native_evidence(client_root):
    require(sys.version_info[:2] == (3, 12), "Exact native inspection requires CPython3.12")
    binary, archive = client_root / "bin64/_destiny.pyd", client_root / "code.ccp"
    require(sha(binary) == NATIVE_SHA256 and sha(archive) == ARCHIVE_SHA256, "Exact original3693609 inputs required")
    data = binary.read_bytes()
    image_base, file_offset, relative = pe_layout(data)
    sys.dont_write_bytecode = True
    with os.add_dll_directory(str(binary.parent)):
        sys.path.insert(0, str(binary.parent))
        try:
            destiny = importlib.import_module("_destiny")
            require(Path(destiny.__file__).resolve() == binary.resolve(), "A different native module was imported")
            park = destiny.Ballpark()
            fields = list(park.GetReplicatedBallFields())
            knobs = []
            for index, name in enumerate(KNOBS):
                instance_offset, padding, minimum, maximum = struct.unpack_from("<IIdd", data, file_offset(0x15d6570 + index * 24))
                require(padding == 0 and instance_offset == OFFSETS[index], "Native header parameter table differs")
                name_offset = data.find(name.encode() + b"\0")
                pointer = data.find(struct.pack("<Q", image_base + relative(name_offset)))
                require(pointer >= 0 and struct.unpack_from("<Q", data, pointer + 16)[0] == instance_offset,
                        "Native named attribute does not match frame parameter offset")
                knobs.append({"name": name, "frameOffset": 45 + index * 8, "instanceOffset": instance_offset,
                              "default": getattr(park, name), "minimum": minimum, "maximum": maximum})
            result = {"nativeSHA256": NATIVE_SHA256, "archiveSHA256": ARCHIVE_SHA256,
                      "frameReader": {"rva": "0x31fd30", "endRva": "0x3202d4",
                                      "sha256": hashlib.sha256(data[file_offset(0x31fd30):file_offset(0x3202d4)]).hexdigest(),
                                      "headerBytesIncludingPacketType": 141, "parameterTableRva": "0x15d6570"},
                      "header": {"physics": [{"name": name, "frameOffset": offset, "default": getattr(park, name)} for name, offset in
                                             [("collisionRestitution", 17), ("collisionFriction", 25), ("sidewaysTimescaleMultiplier", 33)]],
                                 "autoBankEnabled": {"frameOffset": 41, "wireType": "int32", "default": park.autoBankEnabled}, "parameters": knobs},
                      "ballFields": fields,
                      "modeTrailers": {str(mode): {"bytes": sum(struct.calcsize("<" + fmt) for _, fmt in rows), "fields": rows} for mode, rows in TRAILERS.items()},
                      "modeReader": {"rva": "0x3223c0", "jumpTableRva": "0x32328c", "gotoRva": "0x322829", "warpRva": "0x32297b", "followAndOrbitRva": "0x3226e4"}}
        finally:
            sys.path.pop(0)
    require(sha(binary) == NATIVE_SHA256 and sha(archive) == ARCHIVE_SHA256, "Original inputs changed")
    return result


def decode_packet(payload, evidence):
    require(len(payload) >= 141, "Target141-byte frame header is missing")
    cursor = 0
    def take(fmt):
        nonlocal cursor
        size = struct.calcsize("<" + fmt)
        require(cursor + size <= len(payload), "Truncated sender stream")
        values = struct.unpack_from("<" + fmt, payload, cursor)
        cursor += size
        return values[0] if len(values) == 1 else list(values)
    header = {"packetType": take("B"), "stamp": take("I"), "simFileTime": take("q"), "tickIntervalMs": take("I"), "physics": [take("d") for _ in range(3)], "autoBankEnabled": take("i"), "parameters": [take("d") for _ in KNOBS]}
    require(header["packetType"] in (0, 1), "Unsupported diagnostic packet type")
    require(header["physics"] == [row["default"] for row in evidence["header"]["physics"]], "Sender physics differ from native defaults")
    require(header["autoBankEnabled"] == evidence["header"]["autoBankEnabled"]["default"], "Sender auto-bank default differs")
    require(header["parameters"] == [row["default"] for row in evidence["header"]["parameters"]], "Sender tuning order/defaults differ")
    balls = []
    while cursor < len(payload):
        start, values = cursor, {}
        for field in evidence["ballFields"]:
            block = field["block"]
            free = bool(values.get("flags", 0) & 1)
            enabled = block in ("always", "dynamicalOrientation") or (block == "nonRigid" and values["mMode"] != 11) or (block in ("free", "freeAndDynamicalOrientation", "freeAndIndividualWarpFactors") and free) or (block == "withConvexMesh" and values.get("mConvexCollisionID", 0) != 0)
            if enabled:
                values[field["name"]] = take(TYPES[field["wireType"]])
        require(not values["flags"] & 0xe0, "This minimal fixture verifier does not accept mini-shape sections")
        mode = values["mMode"]
        require(mode in TRAILERS, "Unsupported diagnostic ball mode")
        trailer = {name: take(fmt) for name, fmt in TRAILERS[mode]}
        balls.append({"offset": start, "bytes": cursor - start, "fields": values, "modeTrailer": trailer})
    return {"bytes": len(payload), "header": header, "balls": balls}


def inspect(client_root, fixture):
    evidence = native_evidence(client_root)
    tests = json.loads(fixture.read_text(encoding="utf-8"))
    require(tests["format"] == "evejs-3693609-destiny-server-fixture-v1" and tests["profile"] == "3693609-native-destiny-v1", "Wrong diagnostic fixture identity")
    decoded = {name: decode_packet(bytes.fromhex(tests[name]), evidence) for name in ("setStateHex", "addBallsHex")}
    for result in decoded.values():
        require(len(result["balls"]) == len(tests["entities"]), "Sender ball inventory differs")
        for ball, entity in zip(result["balls"], tests["entities"]):
            require(ball["fields"]["mId"] == entity["itemID"], "Sender ball identity differs")
            require(ball["fields"]["mNewPos"] == [entity["position"][key] for key in ("x", "y", "z")], "Sender coordinates changed")
    return {"format": "evejs-3693609-native-destiny-evidence-v1", "source": evidence,
            "fixtureSHA256": sha(fixture), "structuralFixtureChecks": decoded,
            "scope": {"exactNativeRegistryRead": True, "exactNativeConstructorDefaultsRead": True,
                      "independentFixtureDecoder": True, "nativeReadFullStateInvoked": False,
                      "nativeClientLaunch": False, "liveClientMutation": False,
                      "remainingAcceptance": "Real3693609 client must consume SetState/AddBalls successfully; standalone Blue stream services are not initialized"}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-root", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    client, fixture, report = args.client_root.resolve(), args.fixture.resolve(), args.report.resolve()
    require(not report.is_relative_to(client.parent) and report != fixture, "Report overlaps immutable inputs")
    for item in (args.report, *args.report.parents, args.client_root, *args.client_root.parents, args.fixture, *args.fixture.parents):
        if item.exists():
            require(not item.is_symlink() and not (hasattr(item, "is_junction") and item.is_junction()), "Redirected oracle path")
    require(not report.exists() or report.stat().st_nlink == 1, "Hardlinked report destination")
    result = inspect(client, fixture)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"report": str(report), "frameBytes": 141, "ballBytes": [row["bytes"] for row in result["structuralFixtureChecks"]["setStateHex"]["balls"]], "nativeReadFullStateInvoked": False}))


if __name__ == "__main__":
    main()
