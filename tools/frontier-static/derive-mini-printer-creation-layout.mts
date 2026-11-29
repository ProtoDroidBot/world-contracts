#!/usr/bin/env node
import { readFileSync } from "node:fs";
import { deriveCreationInterior } from "./derive-creation-interior.mjs";

const MESH_PATH = "res:/dx9/model/deployables/printer_s_01v01/dep_printer_s_01v01.cmf";
const MESH_SHA256 = "76d1688372dcb74e93944a19c800371a694313fe9a91edf7f298e90e28fde156";
const CELL_ORIGIN = [0, 18, 8];
const GRID_BAY = {
  min: [-3, 0, 0],
  max: [2, 2, 2],
};
const BUFFER_CELLS = 1;

const [meshPath] = process.argv.slice(2);
if (!meshPath) {
  throw new Error("Usage: node tools/frontier-static/derive-mini-printer-creation-layout.mjs <mesh.json|->");
}
const mesh = JSON.parse(readFileSync(meshPath === "-" ? 0 : meshPath, "utf8"));
if (mesh.path !== MESH_PATH || mesh.sha256 !== MESH_SHA256 ||
    mesh.vertices?.length !== 52_429 || mesh.triangles?.length !== 30_987) {
  throw new Error("Expected the extracted 3712181 Mini Printer LOD0 mesh");
}

const { cell_origin, cells } = deriveCreationInterior(mesh, CELL_ORIGIN);
const inside = new Set(cells.map(({ x, y, z }) => [x, y, z].join(",")));
const [minX, minY, minZ] = GRID_BAY.min;
const [maxX, maxY, maxZ] = GRID_BAY.max;
for (let z = minZ - BUFFER_CELLS; z <= maxZ + BUFFER_CELLS; z += 1) {
  for (let y = minY - BUFFER_CELLS; y <= maxY + BUFFER_CELLS; y += 1) {
    for (let x = minX - BUFFER_CELLS; x <= maxX + BUFFER_CELLS; x += 1) {
      if (!inside.has([x, y, z].join(","))) {
        throw new Error("The Mini Printer fitting bay or its clearance intersects the mesh");
      }
    }
  }
}

// Keep the released grid coordinates and order for fitting and preset compatibility.
const fittingCells = cells
  .filter(({ x, y, z }) => x >= minX && x <= maxX && y >= minY && y <= maxY && z >= minZ && z <= maxZ)
  .sort((a, b) => a.y - b.y || a.x - b.x || a.z - b.z);

console.log(JSON.stringify({
  build: 3712181,
  assembly_type_id: 87119,
  part_id: 0,
  graphic_id: 28050,
  cell_origin,
  cells: fittingCells,
  preview_model: {
    graphic_id: 28050,
    resource_path: MESH_PATH,
    mesh_sha256: MESH_SHA256,
  },
}, null, 2));
