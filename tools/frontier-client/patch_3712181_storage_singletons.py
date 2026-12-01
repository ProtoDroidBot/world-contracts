#!/usr/bin/env python3
"""Install the exact Stillness Smart Storage singleton inventory and wire support."""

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
ADAPTER = Path(__file__).with_name("storage_singletons_adapter.py")
MEMBERS = {
    "eveProto/generated/eve_public/assembly/container_pb2.pyc": (
        "attributes", "379550a0b5f093e5f45da9d48bd8a7e3809d0fee6e9cf0720c3ba0ceca38d565",
    ),
    "eveProto/generated/eve_public/assembly/storageunit/api/requests_pb2.pyc": (
        "withdraw", "d8cd9941534affc85b5bd32fb53d23c48f3e39acf635fc29fd0bcdc07964f592",
    ),
    "frontier/smart_assemblies/client/proto_messenger.pyc": (
        "messenger", "74d9b61ec383b8736ab50db1fa877cb84efb36f2305b31cf3ccc89b6b0b52a6d",
    ),
    "frontier/smart_assemblies/client/storage/smart_storage_inventory.pyc": (
        "inventory", "13d12793f39f8b8fae788639bfd65ad05a29d7929af028382fc3e59dd2d03b9f",
    ),
}
SOURCE_3767371_SHA256 = {
    "eveProto/generated/eve_public/assembly/container_pb2.pyc":
        "cfec800161ef3a0d54bda379eb5accbfa337e63427d32b78b1673ac2ddc8c23e",
    "eveProto/generated/eve_public/assembly/storageunit/api/requests_pb2.pyc":
        "435229dd82f6b92f23f12c9834e50c646d0fcf216e4a79c7ad2a529b61e66aaf",
    "frontier/smart_assemblies/client/proto_messenger.pyc":
        "cb12eeb12aad7ff64cf7c6e39e8e5cc16e2d35c31d4d2ab8c1a315f0e9022195",
    "frontier/smart_assemblies/client/storage/smart_storage_inventory.pyc":
        "19bedf529027db871ee5a5cf4ff2f1fe73185449949dae2b10e53edf862a20d7",
}
PREVIOUS_SHA256 = {
    "messenger": "ab65841a56f9b3aeb825402c4be4b6b5c2e1002e734b0257fc5c5813fd61428b",
    "inventory": "a3b815813824e902713f7a7af8914dd75cad710a95fad94d956ef5e1d728c11f",
}
ORIGINAL = b"EVEJS_3712181_STORAGE_SINGLETON_ORIGINAL_V1"
RUNTIME = b"EVEJS_3712181_STORAGE_SINGLETON_ADAPTER_V1"
DESCRIPTOR_CHANGES = {
    "attributes": (
        "eve_public/assembly/container.proto", ("ItemAttributes",),
        (("singleton", 4, 8, None), ("variant_id", 5, 4, None)),
    ),
    "withdraw": (
        "eve_public/assembly/storageunit/api/requests.proto", ("PrepareWithdrawItemsRequest", "Stack"),
        (("item", 3, 11, ".eve_public.inventory.genericitem.Identifier"),),
    ),
}


def read_varint(data, position):
    value = 0
    for shift in range(0, 70, 7):
        octet = data[position]
        position += 1
        value |= (octet & 127) << shift
        if octet < 128:
            return value, position
    raise ValueError("Invalid protobuf descriptor varint")


def varint(value):
    encoded = bytearray()
    while value > 127:
        encoded.append((value & 127) | 128)
        value >>= 7
    encoded.append(value)
    return bytes(encoded)


def descriptor_fields(data):
    position = 0
    while position < len(data):
        start = position
        tag, position = read_varint(data, position)
        wire_type = tag & 7
        if wire_type == 0:
            value, position = read_varint(data, position)
        elif wire_type == 2:
            size, position = read_varint(data, position)
            value = data[position:position + size]
            position += size
        else:
            raise ValueError("Unexpected protobuf descriptor wire type")
        yield tag >> 3, value, start, position


def text_field(number, data):
    return varint(number << 3 | 2) + varint(len(data)) + data


def integer_field(number, value):
    return varint(number << 3) + varint(value)


def field_descriptor(name, number, wire_type, message_name):
    encoded = (text_field(1, name.encode()) + integer_field(3, number)
               + integer_field(4, 1) + integer_field(5, wire_type))
    if message_name is not None:
        encoded += text_field(6, message_name.encode())
    return text_field(2, encoded)


def extend_descriptor(data, group, path, new_fields):
    name, *children = path
    matches = [(value, start, end) for number, value, start, end in descriptor_fields(data)
               if number == group and isinstance(value, bytes)
               and next(descriptor_fields(value))[:2] == (1, name.encode())]
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one protobuf message named {name}")
    message, start, end = matches[0]
    if children:
        message = extend_descriptor(message, 3, children, new_fields)
    else:
        existing = [dict((number, data) for number, data, _, _ in descriptor_fields(value))
                    for number, value, _, _ in descriptor_fields(message) if number == 2]
        for field in new_fields:
            name, number = field[:2]
            if any(entry[1] == name.encode() or entry[3] == number for entry in existing):
                raise ValueError(f"Protobuf field {name} already exists")
            message += field_descriptor(*field)
    return data[:start] + text_field(group, message) + data[end:]


def patch_descriptor(code, member):
    filename, path, fields = DESCRIPTOR_CHANGES[member]
    serialized_marker = text_field(1, filename.encode())
    descriptor_indices = [index for index, value in enumerate(code.co_consts)
                          if isinstance(value, bytes) and value.startswith(serialized_marker)]
    if len(descriptor_indices) != 1:
        raise ValueError(f"Could not locate exactly one descriptor in {member}")
    index = descriptor_indices[0]
    constants = list(code.co_consts)
    constants[index] = extend_descriptor(constants[index], 4, path, fields)
    return code.replace(co_consts=tuple(constants))


def patched_member(source, member):
    original = marshal.loads(source[16:])
    if member in DESCRIPTOR_CHANGES:
        descriptor = patch_descriptor(original, member)
        runtime_code = marshal.dumps(descriptor)
        commands = ""
    else:
        adapter = compile(ADAPTER.read_text(encoding="utf-8"), "evejs/storage_singletons_adapter.py",
                          "exec", dont_inherit=True)
        runtime_code = marshal.dumps(adapter)
        commands = (
            "exec(_evejs_storage_marshal.loads(b'EVEJS_3712181_STORAGE_SINGLETON_ORIGINAL_V1'[16:]))\n"
            f"_evejs_install_storage_singletons(globals(), {member!r})\n"
        )
    wrapper = compile(
        "import marshal as _evejs_storage_marshal\n"
        # Keep the audited source recoverable for verification and upgrades.
        "_evejs_storage_source = b'EVEJS_3712181_STORAGE_SINGLETON_ORIGINAL_V1'\n"
        "exec(_evejs_storage_marshal.loads(b'EVEJS_3712181_STORAGE_SINGLETON_ADAPTER_V1'))\n"
        + commands + "del _evejs_storage_marshal, _evejs_storage_source\n",
        original.co_filename, "exec", dont_inherit=True,
    )
    replacements = {ORIGINAL: source, RUNTIME: runtime_code}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return source[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def inspect_member(data, member, expected):
    if len(data) < 16 or data[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Unexpected Smart Storage singleton bytecode header")
    digest = hashlib.sha256(data).hexdigest()
    if digest == expected:
        return "source", data
    wrapper = marshal.loads(data[16:])
    if isinstance(wrapper, types.CodeType):
        for value in wrapper.co_consts:
            if isinstance(value, bytes) and hashlib.sha256(value).hexdigest() == expected:
                if digest == PREVIOUS_SHA256.get(member):
                    return "outdated", value
                if patched_member(value, member) == data:
                    return "patched", value
    raise ValueError("Smart Storage singleton bytecode differs from the audited source and patch")


def _inspect_archive(archive, build):
    if build not in (BUILD, 3767371) or sys.version_info[:2] != (3, 12):
        raise ValueError("Smart Storage singleton support requires Python 3.12 for builds 3712181 and 3767371")
    with zipfile.ZipFile(archive) as source:
        states = {}
        for name, (member, expected) in MEMBERS.items():
            if build == 3767371:
                expected = SOURCE_3767371_SHA256[name]
            entries = [entry for entry in source.infolist() if entry.filename == name]
            if len(entries) != 1:
                raise ValueError(f"Expected exactly one {name} entry")
            states[name] = inspect_member(source.read(entries[0]), member, expected)
    distinct_states = {state for state, _ in states.values()}
    if distinct_states == {"outdated", "patched"}:
        return "outdated", states
    if len(distinct_states) != 1:
        raise ValueError("Smart Storage singleton adapter is only partially installed")
    return distinct_states.pop(), states


def inspect_archive(archive, build=BUILD):
    return _inspect_archive(archive, build)[0]


def patch_archive(archive, build=BUILD):
    state, members = _inspect_archive(archive, build)
    if state in {"source", "outdated"}:
        rewrite_archive(archive, {
            name: patched_member(source, MEMBERS[name][0])
            for name, (member_state, source) in members.items() if member_state != "patched"
        })
    if inspect_archive(archive, build) != "patched":
        raise ValueError("Smart Storage singleton patch verification failed")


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
    except (OSError, ValueError, EOFError, IndexError, TypeError, zipfile.BadZipFile) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
