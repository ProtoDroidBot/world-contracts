"""Export model-space triangles from Reflex's indexed Stillness LOD0 mesh."""

import argparse
import ctypes
import hashlib
import json
import math
from pathlib import Path
import struct
import sys


MESH_RESOURCE = "res:/dx9/model/ship/dataist/shortbow/data_shortbow_01/data_shortbow_01.cmf"
MESH_CACHE_PATH = "2a/2a791e67c869002e_593130347fe20a2a85e1c3fb7b244822"
MESH_SHA256 = "c3468bf3bc8dc8fb26ad51dbafd18f8d785cef2e836539b27596cb70c389fe6d"
DECOMPRESS = "?Decompress@cmf@@YAXPEAXAEBUSection@v1@1@PEBX@Z"


def decode_section(mesh, decompress, header_offset, stride, compression, prefix):
    header = mesh[header_offset:header_offset + 16]
    offset, size, decoded_size, actual_stride, stream_type, codec = struct.unpack("<IIIHBB", header)
    payload = mesh[offset:offset + size]
    if (actual_stride, stream_type, codec) != (stride, 1, compression) or (
        len(payload) != size or not payload.startswith(prefix) or decoded_size % stride
    ):
        raise ValueError("Unexpected Reflex CMF stream")
    output = ctypes.create_string_buffer(decoded_size)
    decompress(output, ctypes.create_string_buffer(header), ctypes.create_string_buffer(payload))
    return output.raw


def extract_mesh(installation):
    mesh = (installation / "ResFiles" / MESH_CACHE_PATH).read_bytes()
    if hashlib.sha256(mesh).hexdigest() != MESH_SHA256:
        raise ValueError("Expected the indexed 3712181 Reflex render mesh")

    # The first pair of compressed sections contains the LOD0 vertex and
    # triangle index buffers. Position is the first float3 of each vertex.
    library = ctypes.CDLL(str((installation / "stillness/bin64/CarbonMesh.dll").resolve()))
    decompress = getattr(library, DECOMPRESS)
    decompress.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
    decompress.restype = None
    vertices = decode_section(mesh, decompress, 48, 48, 1, b"\xa0")
    indices = decode_section(mesh, decompress, 64, 4, 2, b"\xe1")
    points = [struct.unpack_from("<3f", vertices, offset) for offset in range(0, len(vertices), 48)]
    triangles = list(struct.iter_unpack("<3I", indices))
    if len(points) != 21_957 or len(triangles) != 17_571 or (
        not all(math.isfinite(coordinate) for point in points for coordinate in point)
        or max(max(face) for face in triangles) >= len(points)
    ):
        raise ValueError("Unexpected decoded Reflex geometry")
    return {"path": MESH_RESOURCE, "sha256": MESH_SHA256, "vertices": points, "triangles": triangles}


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
