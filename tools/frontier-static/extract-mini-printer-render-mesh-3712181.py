"""Export model-space triangles from the indexed Stillness Mini Printer LOD0."""

import argparse
import csv
import ctypes
import hashlib
import io
import json
import math
from pathlib import Path
import struct
import sys


MESH_RESOURCE = "res:/dx9/model/deployables/printer_s_01v01/dep_printer_s_01v01.cmf"
MESH_SHA256 = "76d1688372dcb74e93944a19c800371a694313fe9a91edf7f298e90e28fde156"
RESOURCE_INDEX_SHA256 = "f67c0390847c1136a4ffa153d388d763985d4c2a1fffceb33aa0e6f11f3842b8"
DECODER_SHA256 = "fbfe65d6de3bbe0898b1da7648a3be7663397cad4b72e2efa9d856852e42b43c"
DECOMPRESS = "?Decompress@cmf@@YAXPEAXAEBUSection@v1@1@PEBX@Z"
SECTION = struct.Struct("<IIIHBB")


def read_pinned(path, sha256):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(f"Unexpected SHA-256 for the indexed 3712181 input {path}")
    return data


def decode_section(mesh, decompress, header_offset, stride, codec, prefix, decoded_size):
    header = mesh[header_offset:header_offset + SECTION.size]
    offset, size, output_size, actual_stride, stream_type, actual_codec = SECTION.unpack(header)
    payload = mesh[offset:offset + size]
    if ((actual_stride, stream_type, actual_codec, output_size) != (stride, 1, codec, decoded_size)
            or len(payload) != size or not payload.startswith(prefix)):
        raise ValueError("Unexpected Mini Printer CMF stream")
    output = ctypes.create_string_buffer(output_size)
    decompress(output, ctypes.create_string_buffer(header), ctypes.create_string_buffer(payload))
    return output.raw


def extract_mesh(installation):
    channel = installation / "stillness"
    resource_index = read_pinned(channel / "resfileindex.txt", RESOURCE_INDEX_SHA256)
    rows = csv.reader(io.StringIO(resource_index.decode("utf-8-sig")))
    matches = [row for row in rows if row and row[0] == MESH_RESOURCE]
    if len(matches) != 1:
        raise ValueError("Expected one Mini Printer mesh in the 3712181 resource index")
    _, cache_path, md5, size, _ = matches[0]
    mesh = read_pinned(installation / "ResFiles" / cache_path, MESH_SHA256)
    if len(mesh) != int(size) or hashlib.md5(mesh).hexdigest() != md5:
        raise ValueError("Mini Printer mesh differs from the resource index")

    decoder_path = (channel / "bin64/CarbonMesh.dll").resolve()
    read_pinned(decoder_path, DECODER_SHA256)
    decoder = ctypes.CDLL(str(decoder_path))
    decompress = getattr(decoder, DECOMPRESS)
    decompress.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
    decompress.restype = None

    # The first two sections contain the LOD0 buffers. Position is the first float3.
    vertices = decode_section(mesh, decompress, 48, 56, 1, b"\xa0", 2_936_024)
    indices = decode_section(mesh, decompress, 64, 4, 2, b"\xe1", 371_844)
    points = [struct.unpack_from("<3f", vertices, offset) for offset in range(0, len(vertices), 56)]
    triangles = list(struct.iter_unpack("<3I", indices))
    if (not all(math.isfinite(value) for point in points for value in point)
            or any(max(face) >= len(points) for face in triangles)):
        raise ValueError("Invalid decoded Mini Printer geometry")
    return {
        "path": MESH_RESOURCE,
        "sha256": MESH_SHA256,
        "vertices": points,
        "triangles": triangles,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installation", type=Path, help="Installed EVE Frontier root with stillness and ResFiles")
    args = parser.parse_args()
    if sys.platform != "win32" or ctypes.sizeof(ctypes.c_void_p) != 8:
        parser.error("A 64-bit Windows Python is required for the installed mesh decoder")
    json.dump(extract_mesh(args.installation), sys.stdout, separators=(",", ":"))
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
