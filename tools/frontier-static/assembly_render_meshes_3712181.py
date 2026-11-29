"""Read pinned model-space triangles for Stillness 3712181 Smart Assemblies."""

import argparse
import csv
import ctypes
from dataclasses import dataclass
import hashlib
import io
import json
import math
from pathlib import Path
import struct
import sys


BUILD = 3712181
RESOURCE_INDEX_SHA256 = "f67c0390847c1136a4ffa153d388d763985d4c2a1fffceb33aa0e6f11f3842b8"
DECODER_SHA256 = "fbfe65d6de3bbe0898b1da7648a3be7663397cad4b72e2efa9d856852e42b43c"
DECOMPRESS = "?Decompress@cmf@@YAXPEAXAEBUSection@v1@1@PEBX@Z"
SECTION = struct.Struct("<IIIHBB")


@dataclass(frozen=True)
class MeshSource:
    graphic_id: int
    folder: str
    hull: str
    faction: str
    mesh_sha256: str
    hull_sha256: str
    vertex_stride: int
    vertex_count: int
    triangle_count: int
    collision_id: str | None = None
    mesh_resource: str | None = None

    @property
    def mesh_path(self):
        return self.mesh_resource or f"res:/dx9/model/deployables/{self.folder}/{self.hull}.cmf"

    @property
    def hull_path(self):
        return f"res:/dx9/model/spaceobjectfactory/hulls/{self.hull}.black"


# Field Storage and Mini Storage reference the same stock model.
SMALL_WAREHOUSE = MeshSource(
    27959, "smart_warehouse_s_01", "dep_smart_warehouse_s_01", "deployable_generic_01",
    "967c55dc087d9493f9cf900d83364da4931f6633c69de59de9b33d1fd45c8f8d",
    "ece2d9cafc997208a53c86f11de2cd5af62f7b71bfd49919b6933b31457a6452",
    36, 38384, 19968,
)


def read_pinned(path, sha256):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(f"Unexpected SHA-256 for the indexed 3712181 input {path}")
    return data


def load_index(channel, sources):
    expected = {path for source in sources.values() for path in (source.mesh_path, source.hull_path)}
    index_data = read_pinned(channel / "resfileindex.txt", RESOURCE_INDEX_SHA256)
    selected = {}
    for row in csv.reader(io.StringIO(index_data.decode("utf-8-sig"))):
        if row and row[0] in expected:
            if len(row) != 5 or row[0] in selected:
                raise ValueError(f"Invalid resource index row for {row[0]}")
            selected[row[0]] = row[1:4]
    if set(selected) != expected:
        raise ValueError("Expected all requested render and SOF hull resources in the 3712181 index")
    return selected


def read_resource(root, index, resource, sha256):
    cache_path, md5, size = index[resource]
    data = read_pinned(root / "ResFiles" / cache_path, sha256)
    if len(data) != int(size) or hashlib.md5(data).hexdigest() != md5:
        raise ValueError(f"Resource differs from the pinned index: {resource}")
    return data


def decode_section(mesh, decompress, header_offset, stride, codec, prefix, expected_size):
    header = mesh[header_offset:header_offset + SECTION.size]
    offset, size, output_size, actual_stride, stream_type, actual_codec = SECTION.unpack(header)
    payload = mesh[offset:offset + size]
    if ((actual_stride, stream_type, actual_codec, output_size) != (stride, 1, codec, expected_size)
            or len(payload) != size or not payload.startswith(prefix)):
        raise ValueError("Unexpected CMF stream")
    output = ctypes.create_string_buffer(output_size)
    decompress(output, ctypes.create_string_buffer(header), ctypes.create_string_buffer(payload))
    return output.raw


def extract_mesh(root, index, decompress, source):
    hull = read_resource(root, index, source.hull_path, source.hull_sha256)
    mesh = read_resource(root, index, source.mesh_path, source.mesh_sha256)
    if source.mesh_path.encode("ascii") not in hull or not mesh.startswith(b"cmff\x01\x00\x00\x00"):
        raise ValueError(f"Unexpected render asset chain for {source.hull}")

    # The audited CMF inputs store LOD0 in the first vertex/index stream pair.
    # The material payload sizes and vertex strides differ from the Mini Printer.
    vertices = decode_section(
        mesh, decompress, 48, source.vertex_stride, 1, b"\xa0", source.vertex_stride * source.vertex_count,
    )
    indices = decode_section(mesh, decompress, 64, 4, 2, b"\xe1", 12 * source.triangle_count)
    points = [struct.unpack_from("<3f", vertices, offset) for offset in range(0, len(vertices), source.vertex_stride)]
    triangles = list(struct.iter_unpack("<3I", indices))
    if (not all(math.isfinite(value) for point in points for value in point)
            or any(max(face) >= len(points) for face in triangles)):
        raise ValueError(f"Invalid decoded geometry for {source.hull}")

    return {
        "graphic_id": source.graphic_id,
        "resource_path": source.mesh_path,
        "mesh_sha256": source.mesh_sha256,
        "source": {
            "collision_id": source.collision_id or source.hull,
            "sof_hull": source.hull,
            "sof_race": "generic",
            "sof_faction": source.faction,
            "sof_resource_path": source.hull_path,
            "sof_sha256": source.hull_sha256,
            "lod": 0,
            "vertex_count": source.vertex_count,
            "triangle_count": source.triangle_count,
        },
        "vertices": points,
        "triangles": triangles,
    }


def write_meshes(description, sources):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("installation", type=Path, help="Installed EVE Frontier root with stillness and ResFiles")
    args = parser.parse_args()
    if sys.platform != "win32" or ctypes.sizeof(ctypes.c_void_p) != 8:
        parser.error("A 64-bit Windows Python is required for the installed mesh decoder")

    channel = args.installation / "stillness"
    index = load_index(channel, sources)
    decoder_path = (channel / "bin64/CarbonMesh.dll").resolve()
    read_pinned(decoder_path, DECODER_SHA256)
    decoder = ctypes.CDLL(str(decoder_path))
    decompress = getattr(decoder, DECOMPRESS)
    decompress.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
    decompress.restype = None
    decoded = {}
    meshes = {}
    for type_id, source in sources.items():
        if source not in decoded:
            decoded[source] = extract_mesh(args.installation, index, decompress, source)
        meshes[type_id] = decoded[source]
    json.dump({
        "build": BUILD,
        "resource_index_sha256": RESOURCE_INDEX_SHA256,
        "decoder_sha256": DECODER_SHA256,
        "meshes": meshes,
    }, sys.stdout, separators=(",", ":"))
    sys.stdout.write("\n")
