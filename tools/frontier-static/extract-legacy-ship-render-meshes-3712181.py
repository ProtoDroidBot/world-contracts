"""Export exact indexed 3712181 legacy ship meshes and fitting locators."""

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


BUILD = 3712181
REFLEX = 87847
INDEX_SHA256 = "f67c0390847c1136a4ffa153d388d763985d4c2a1fffceb33aa0e6f11f3842b8"
DECODER_SHA256 = "fbfe65d6de3bbe0898b1da7648a3be7663397cad4b72e2efa9d856852e42b43c"
DECOMPRESS = "?Decompress@cmf@@YAXPEAXAEBUSection@v1@1@PEBX@Z"
SECTION = struct.Struct("<IIIHBB")
TABLE_HASHES = {
    "types": "b3c5199105787f4257335093d556f1f624fbcbccabe96d1a7a526a3360e2b84f",
    "groups": "4ff8fa61853e7e422a43f73fc9069f2d9c7ad82e49f093af63e3b89e751c5d0a",
    "graphics": "b14d1eff47106835c811d9582ce87b7f07ec5a667f719fff22fea9fe1aded1e4",
    "creationTemplates": "d086037347142a405e1337ef6645a426fa7335bad8ea9ec4e8f99c574883d798",
    "creationModules": "3a520f25969e767d9cda0b75930d986e193f7d5a12e9860e0bf21c8978618beb",
    "creationHardpointTypes": "4cc5a8187e970053f1b2edce7d3708fef6617ce3183370874cfa4166d3d6ab47",
    "typeDogma": "d9e63f2ee508fe80e888f19e824521516999dba5c76efa82ac31b49fef4409a9",
}
LEGACY_LIMIT_ATTRIBUTES = {"high": 14, "medium": 13, "low": 12, "turret": 102, "launcher": 101, "engine": 5652}


def read_pinned(path, sha256):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(f"Unexpected SHA-256 for exact 3712181 input {path}")
    return data


def read_catalog(root):
    return {
        key: {row["_key"]: row for row in map(json.loads, read_pinned(root / f"{key}.jsonl", sha256).splitlines())}
        for key, sha256 in TABLE_HASHES.items()
    }


def read_index(channel):
    data = read_pinned(channel / "resfileindex.txt", INDEX_SHA256)
    index = {}
    for resource, cache_path, md5, size, _ in csv.reader(io.StringIO(data.decode("utf-8-sig"))):
        name = resource.lower()
        entry = (cache_path, md5, int(size))
        if name in index and index[name] != entry:
            raise ValueError(f"Ambiguous indexed resource {resource}")
        index[name] = entry
    return index


def read_resource(root, index, resource):
    cache_path, md5, size = index[resource.lower()]
    if Path(cache_path).is_absolute() or ".." in Path(cache_path).parts:
        raise ValueError(f"Unsafe cache path for {resource}")
    data = (root / "ResFiles" / cache_path).read_bytes()
    if len(data) != size or hashlib.md5(data).hexdigest() != md5:
        raise ValueError(f"Resource differs from the pinned index: {resource}")
    return data


def unit_vector(vector):
    length = math.sqrt(sum(component * component for component in vector))
    return [component / length for component in vector]


def rotation_from_matrix(matrix):
    # SOF locator matrices store scaled basis rows. The standard quaternion
    # conversion takes columns, so transpose the unit row vectors first.
    rows = [unit_vector(matrix[start:start + 3]) for start in (0, 4, 8)]
    m = list(zip(*rows))
    trace = sum(m[i][i] for i in range(3))
    if trace > 0:
        scale = 2 * math.sqrt(trace + 1)
        return [(m[2][1] - m[1][2]) / scale, (m[0][2] - m[2][0]) / scale,
                (m[1][0] - m[0][1]) / scale, scale / 4]
    i = max(range(3), key=lambda axis: m[axis][axis])
    j, k = (i + 1) % 3, (i + 2) % 3
    scale = 2 * math.sqrt(1 + m[i][i] - m[j][j] - m[k][k])
    rotation = [0.0] * 4
    rotation[i] = scale / 4
    rotation[j] = (m[j][i] + m[i][j]) / scale
    rotation[k] = (m[k][i] + m[i][k]) / scale
    rotation[3] = (m[k][j] - m[j][k]) / scale
    return rotation


def locator(position, rotation):
    return {"position": [round(value, 9) + 0.0 for value in position],
            "rotation": [round(value, 9) + 0.0 for value in unit_vector(rotation)]}


def locate_sof_rows(data, tag, object_kind):
    starts = []
    cursor = 0
    while (offset := data.find(tag, cursor)) != -1:
        cursor = offset + len(tag)
        if cursor + 14 > len(data):
            continue
        count = struct.unpack_from("<I", data, cursor)[0]
        if 1 <= count <= 100 and struct.unpack_from("<H", data, cursor + 12)[0] == object_kind:
            starts.append((cursor + 4, count))
    if len(starts) != 1:
        raise ValueError(f"Expected one authored SOF locator array with tag {tag.hex()}")

    offset, count = starts[0]
    rows = []
    for _ in range(count):
        _, size, kind = struct.unpack_from("<IIH", data, offset)
        end = offset + size + 8
        if kind != object_kind or size < 2 or end > len(data):
            raise ValueError("Invalid authored SOF locator row")
        rows.append(data[offset + 10:end])
        offset = end
    return rows


def read_sof_hull(hull, optional_mounts=False):
    if not hull.startswith(b"\x1e\xf1\xac\xb1\x01\x00\x00\x00"):
        raise ValueError("Unexpected SOF hull asset header")
    end = 12 + struct.unpack_from("<I", hull, 8)[0]
    strings = hull[14:end].decode("utf-8").rstrip("\0").split("\0")
    if strings[0] != "EveSOFDataHull":
        raise ValueError("Expected EveSOFDataHull model metadata")
    ids = {name: index for index, name in enumerate(strings)}
    mesh_path = strings[ids["geometryResFilePath"] + 1]
    data = hull[end:]

    weapons = {}
    rows = []
    if not optional_mounts or "locatorTurrets" in ids:
        rows = locate_sof_rows(data, struct.pack("<H", ids["locatorTurrets"]), ids["EveSOFDataHullLocator"])
    for row in rows:
        name_field, name_index, transform_field, *matrix = struct.unpack("<3H16f", row)
        name = strings[name_index]
        if name_field != ids["name"] or transform_field != ids["transform"] or name in weapons:
            raise ValueError("Invalid or duplicate SOF turret locator")
        weapons[name] = locator(matrix[12:15], rotation_from_matrix(matrix))

    boosters = []
    booster_source = "thrusters"
    if not optional_mounts or "thrusters" in ids:
        tag = struct.pack("<HH", ids["thrusters"], ids["locators"])
        booster_rows = locate_sof_rows(data, tag, ids["EveSOFDataTransform"])
    else:
        booster_rows = []
    for row in booster_rows:
        position_field, *position = struct.unpack_from("<H3f", row)
        if position_field != ids["position"]:
            raise ValueError("Invalid SOF thruster position")
        rotation = [0, 0, 0, 1]
        if len(row) > 14:
            rotation_field, *rotation = struct.unpack("<H4f", row[14:])
            if rotation_field != ids["rotation"]:
                raise ValueError("Invalid SOF thruster rotation")
        boosters.append(locator(position, rotation))

    if optional_mounts and len(boosters) < 6 and "EveSOFDataHullBoosterItem" in ids:
        booster_source = "booster.items"
        tag = struct.pack("<H", ids["items"])
        for row in locate_sof_rows(data, tag, ids["EveSOFDataHullBoosterItem"]):
            transform_field, *matrix = struct.unpack_from("<H16f", row)
            if transform_field != ids["transform"]:
                raise ValueError("Invalid SOF booster transform")
            boosters.append(locator(matrix[12:15], rotation_from_matrix(matrix)))
    return mesh_path, weapons, boosters, booster_source


def decode_section(mesh, decompress, header_offset, codec, prefix):
    header = mesh[header_offset:header_offset + SECTION.size]
    offset, size, output_size, stride, stream_type, actual_codec = SECTION.unpack(header)
    payload = mesh[offset:offset + size]
    valid_stride = stride in (24, 32, 36, 44, 48, 56) if codec == 1 else stride == 4
    if (not valid_stride or (stream_type, actual_codec) != (1, codec) or len(payload) != size
            or not payload.startswith(prefix) or output_size <= 0 or output_size % stride):
        raise ValueError("Unexpected legacy ship CMF stream")
    output = ctypes.create_string_buffer(output_size)
    decompress(output, ctypes.create_string_buffer(header), ctypes.create_string_buffer(payload))
    return output.raw, stride


def read_render_mesh(mesh_path, root, index, decompress):
    mesh = read_resource(root, index, mesh_path)
    if not mesh_path.lower().endswith(".cmf") or not mesh.startswith(b"cmff\x01\x00\x00\x00"):
        raise ValueError(f"Unexpected ship render asset chain for {mesh_path}")
    vertices, stride = decode_section(mesh, decompress, 48, 1, b"\xa0")
    indices, _ = decode_section(mesh, decompress, 64, 2, b"\xe1")
    points = [struct.unpack_from("<3f", vertices, offset) for offset in range(0, len(vertices), stride)]
    triangles = list(struct.iter_unpack("<3I", indices))
    if (not all(math.isfinite(value) for point in points for value in point)
            or not triangles or any(max(face) >= len(points) for face in triangles)):
        raise ValueError(f"Invalid decoded ship geometry for {mesh_path}")
    return points, triangles, {
        "path": mesh_path,
        "sha256": hashlib.sha256(mesh).hexdigest(),
        "lod": 0,
        "vertexCount": len(points),
        "triangleCount": len(triangles),
    }


def extract_ship(root, index, decompress, ship, graphic, dogma):
    hull_path = f'res:/dx9/model/spaceobjectfactory/hulls/{graphic["sofHullName"]}.black'
    hull = read_resource(root, index, hull_path)
    mesh_path, weapon_locators, booster_locators, _ = read_sof_hull(hull)
    points, triangles, render_mesh = read_render_mesh(mesh_path, root, index, decompress)
    attributes = {attribute["attributeID"]: attribute["value"] for attribute in dogma["dogmaAttributes"]}
    limits = {name: int(attributes.get(attribute_id, 0)) for name, attribute_id in LEGACY_LIMIT_ATTRIBUTES.items()}
    if limits["high"] > len(weapon_locators) or limits["engine"] != 1 or len(booster_locators) < 6:
        raise ValueError(f"The original model cannot supply all stock mounts for ship {ship['_key']}")
    return {
        "source": {
            "graphicID": graphic["_key"],
            "collisionID": graphic["collisionID"],
            "sofHull": hull_path,
            "sofSha256": hashlib.sha256(hull).hexdigest(),
            "renderMesh": render_mesh,
        },
        "limits": limits,
        "maxVelocity": attributes[37],
        "mass": attributes[4],
        "weaponLocators": weapon_locators,
        "boosterLocators": booster_locators,
        "vertices": points,
        "triangles": triangles,
    }


def extract_unpublished(root, index, decompress, roster, catalog):
    assets = {}
    meshes = {}
    excluded = {}
    for type_id, ship in sorted(roster.items()):
        name = ship["name"]["en"]
        graphic_id = ship.get("graphicID")
        receipt = {"name": name, "graphicID": graphic_id}
        dogma = catalog["typeDogma"].get(type_id)
        graphic = catalog["graphics"].get(graphic_id)
        if ship["groupID"] == 29:
            excluded[type_id] = {**receipt, "reason": "SPECIAL_CAPSULE_LIFECYCLE"}
            continue
        if not graphic or not graphic.get("sofHullName"):
            excluded[type_id] = {**receipt, "reason": "NO_AUTHORED_SOF_HULL",
                                 "details": (graphic or {}).get("graphicFile")}
            continue
        if not dogma:
            excluded[type_id] = {**receipt, "reason": "MISSING_LEGACY_DOGMA"}
            continue
        attributes = {row["attributeID"]: row["value"] for row in dogma["dogmaAttributes"]}
        mass = attributes.get(4, ship.get("mass", 0))
        if not math.isfinite(mass) or mass <= 0:
            excluded[type_id] = {**receipt, "reason": "NONPOSITIVE_AUTHORED_MASS",
                                 "details": {"typeMass": ship.get("mass"), "dogmaMass": attributes.get(4)}}
            continue
        max_velocity = attributes.get(37, 0)
        if not math.isfinite(max_velocity) or max_velocity <= 0:
            excluded[type_id] = {**receipt, "reason": "NONPOSITIVE_AUTHORED_SPEED"}
            continue

        hull_name = graphic["sofHullName"]
        if hull_name not in assets:
            hull_path = f"res:/dx9/model/spaceobjectfactory/hulls/{hull_name}.black"
            try:
                hull = read_resource(root, index, hull_path)
                mesh_path, weapons, boosters, booster_source = read_sof_hull(hull, optional_mounts=True)
                vertices, triangles, render_mesh = read_render_mesh(mesh_path, root, index, decompress)
            except (KeyError, FileNotFoundError) as error:
                excluded[type_id] = {**receipt, "reason": "NO_INDEXED_RENDER_MESH", "details": str(error)}
                continue
            assets[hull_name] = {
                "sofHull": hull_path,
                "sofSha256": hashlib.sha256(hull).hexdigest(),
                "renderMesh": render_mesh,
                "weaponLocators": weapons,
                "boosterLocators": boosters,
                "boosterLocatorSource": booster_source,
                "vertices": vertices,
                "triangles": triangles,
            }
            print(f"{hull_name}: {len(vertices)} vertices, {len(triangles)} triangles", file=sys.stderr)
        meshes[type_id] = {
            "source": {**receipt, "collisionID": graphic.get("collisionID")},
            "asset": hull_name,
            "limits": {**{name: int(attributes.get(attribute_id, 0)) for name, attribute_id in LEGACY_LIMIT_ATTRIBUTES.items()},
                       "rig": int(attributes.get(1137, 0))},
            "maxVelocity": max_velocity,
            "mass": mass,
        }
    return {"meshes": meshes, "assets": assets, "excluded": excluded}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installation", type=Path, help="Installed EVE Frontier root with stillness and ResFiles")
    parser.add_argument("catalog", type=Path, help="Exact exported 3712181 catalog directory")
    parser.add_argument("--unpublished", action="store_true", help="Audit and export the unpublished legacy ship roster")
    args = parser.parse_args()
    if sys.platform != "win32" or ctypes.sizeof(ctypes.c_void_p) != 8:
        parser.error("A 64-bit Windows Python is required for the installed mesh decoder")
    channel = args.installation / "stillness"
    index = read_index(channel)
    catalog = read_catalog(args.catalog)
    roster = {
        type_id: ship for type_id, ship in catalog["types"].items()
        if bool(ship["published"]) != args.unpublished and catalog["groups"][ship["groupID"]]["categoryID"] == 6
        and type_id not in catalog["creationTemplates"] and type_id != REFLEX
    }
    if len(roster) != (63 if args.unpublished else 13):
        raise ValueError("Unexpected 3712181 legacy hull roster")

    decoder_path = (channel / "bin64/CarbonMesh.dll").resolve()
    read_pinned(decoder_path, DECODER_SHA256)
    library = ctypes.CDLL(str(decoder_path))
    decompress = getattr(library, DECOMPRESS)
    decompress.argtypes = (ctypes.c_void_p,) * 3
    decompress.restype = None
    if args.unpublished:
        json.dump({"build": BUILD, "creationModules": catalog["creationModules"],
                   "hardpointTypes": catalog["creationHardpointTypes"],
                   **extract_unpublished(args.installation, index, decompress, roster, catalog)},
                  sys.stdout, separators=(",", ":"))
        sys.stdout.write("\n")
        return
    sys.stdout.write(f'{{"build":{BUILD},"creationModules":')
    json.dump(catalog["creationModules"], sys.stdout, separators=(",", ":"))
    sys.stdout.write(',"hardpointTypes":')
    json.dump(catalog["creationHardpointTypes"], sys.stdout, separators=(",", ":"))
    sys.stdout.write(',"meshes":{')
    for index_in_roster, (type_id, ship) in enumerate(sorted(roster.items())):
        model = extract_ship(args.installation, index, decompress, ship,
                             catalog["graphics"][ship["graphicID"]], catalog["typeDogma"][type_id])
        sys.stdout.write(("," if index_in_roster else "") + f'"{type_id}":')
        json.dump(model, sys.stdout, separators=(",", ":"))
        print(f"{type_id}: {len(model['vertices'])} vertices, {len(model['triangles'])} triangles", file=sys.stderr)
    sys.stdout.write("}}\n")


if __name__ == "__main__":
    main()
