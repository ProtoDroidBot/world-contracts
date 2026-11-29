#!/usr/bin/env node
import { readFileSync } from "node:fs";
import { deriveCreationInterior } from "./derive-creation-interior.mjs";

type Point = [number, number, number];
type Mesh = { vertices: Point[]; triangles: [number, number, number][] };

const BUILD = 3712181;
const TYPE_ID = 87566;
const GRAPHIC_ID = 27959;
const PART_ID = 0;
const MESH_SHA256 = "967c55dc087d9493f9cf900d83364da4931f6633c69de59de9b33d1fd45c8f8d";
const HULL_SHA256 = "ece2d9cafc997208a53c86f11de2cd5af62f7b71bfd49919b6933b31457a6452";
const INDEX_SHA256 = "f67c0390847c1136a4ffa153d388d763985d4c2a1fffceb33aa0e6f11f3842b8";
const DECODER_SHA256 = "fbfe65d6de3bbe0898b1da7648a3be7663397cad4b72e2efa9d856852e42b43c";

function aftSurfaceAt(mesh: Mesh, x: number, y: number) {
  let depth = Infinity;
  let normalZ = 0;
  for (const [a, b, c] of mesh.triangles) {
    const [p, q, r] = [mesh.vertices[a], mesh.vertices[b], mesh.vertices[c]];
    const u = q.map((value, index) => value - p[index]);
    const v = r.map((value, index) => value - p[index]);
    const area = u[0] * v[1] - u[1] * v[0];
    if (Math.abs(area) < 1e-7) continue;
    const s = ((x - p[0]) * v[1] - (y - p[1]) * v[0]) / area;
    const t = (u[0] * (y - p[1]) - u[1] * (x - p[0])) / area;
    if (s < 0 || t < 0 || s + t > 1) continue;
    const intersection = p[2] + s * u[2] + t * v[2];
    if (intersection >= depth) continue;
    depth = intersection;
    normalZ = Math.abs(area) / Math.hypot(
      u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], area,
    );
  }
  if (!Number.isFinite(depth) || normalZ < 0.99) {
    throw new Error("Expected a flat aft hull surface at the authored booster position");
  }
  return Math.round(depth * 1e6) / 1e6;
}

const [meshPath] = process.argv.slice(2);
if (!meshPath) throw new Error("Usage: node tools/frontier-static/derive-field-storage-mobility-layout.mjs <wave2-meshes.json>");

const source = JSON.parse(readFileSync(meshPath, "utf8"));
const mesh = source.meshes?.[TYPE_ID];
if (source.build !== BUILD || source.resource_index_sha256 !== INDEX_SHA256 ||
    source.decoder_sha256 !== DECODER_SHA256 || mesh?.graphic_id !== GRAPHIC_ID ||
    mesh.mesh_sha256 !== MESH_SHA256 || mesh.source?.sof_sha256 !== HULL_SHA256 ||
    mesh.vertices?.length !== 38384 || mesh.triangles?.length !== 19968) {
  throw new Error("Expected the indexed 3712181 Field Storage mesh from the Wave 2 extractor");
}

const waveTwoData = new URL("../../server/src/services/frontier/data/wave2AssemblyMeshes3712181.json", import.meta.url);
const released = JSON.parse(readFileSync(waveTwoData, "utf8")).layouts[TYPE_ID];
const { cell_origin, cells } = deriveCreationInterior(mesh, released.cell_origin);
const key = ({ x, y, z }) => [x, y, z].join(",");
const verifiedCells = new Set(cells.map(key));
if (!released.cells.every(cell => verifiedCells.has(key(cell)))) {
  throw new Error("The mobility mapping must preserve every published Field Storage cell");
}

// Model axes are X, up, fore. These points are measured on the exterior
// negative-fore face, with the stock aft-facing Creation booster orientation.
const boosters = [-22, -4].flatMap(y => [-4, 0, 4].map(x => ({
  position: [x, y, aftSurfaceAt(mesh, x, y)],
  rotation: [-Math.SQRT1_2, 0, 0, Math.SQRT1_2],
})));

console.log(JSON.stringify({
  build: BUILD,
  assembly_type_id: TYPE_ID,
  graphic_id: GRAPHIC_ID,
  part_id: PART_ID,
  cell_origin,
  cells,
  hardpoints: { boosters },
  source: { mesh_sha256: MESH_SHA256, sof_sha256: HULL_SHA256 },
  example: {
    95318: { position: [0, -1, -4], rotation: [0, 0, 0] },
    95320: { position: [1, -3, 5], rotation: [0, 90, 0] },
    95324: { position: [1, 0, 4], rotation: [0, 0, 0] },
  },
}, null, 2));
