import { readFileSync } from "node:fs";
import { deriveCreationInterior } from "./derive-creation-interior.mjs";

type CellVector = [number, number, number];
export type AssemblyBay = {
  graphicID: number;
  origin: CellVector;
  size: CellVector;
  clearance: number;
  moduleTypeID: number;
  moduleSize: CellVector;
  rotateZ: 0 | 90;
};

const BUILD = 3712181;
const SHA256 = /^[0-9a-f]{64}$/;
const INPUT_INDEX = "f67c0390847c1136a4ffa153d388d763985d4c2a1fffceb33aa0e6f11f3842b8";
const INPUT_DECODER = "fbfe65d6de3bbe0898b1da7648a3be7663397cad4b72e2efa9d856852e42b43c";

export function writeAssemblyLayouts(bays: Record<number, AssemblyBay>, scriptName: string) {
  const [meshPath] = process.argv.slice(2);
  if (!meshPath) {
    throw new Error(`Usage: node tools/frontier-static/${scriptName} <meshes.json|->`);
  }

  const meshSet = JSON.parse(readFileSync(meshPath === "-" ? 0 : meshPath, "utf8"));
  if (meshSet.build !== BUILD || meshSet.resource_index_sha256 !== INPUT_INDEX ||
      meshSet.decoder_sha256 !== INPUT_DECODER ||
      !meshSet.meshes || Object.keys(meshSet.meshes).length !== Object.keys(bays).length) {
    throw new Error("Expected extracted 3712181 assembly meshes and pinned sources");
  }

  const layouts = Object.fromEntries(Object.entries(bays).map(([typeID, bay]) => {
    const mesh = meshSet.meshes[typeID];
    if (!mesh || mesh.graphic_id !== bay.graphicID || !mesh.resource_path?.endsWith(".cmf") ||
        !SHA256.test(mesh.mesh_sha256) || !SHA256.test(mesh.source?.sof_sha256) || mesh.source.lod !== 0 ||
        mesh.vertices?.length !== mesh.source.vertex_count || mesh.triangles?.length !== mesh.source.triangle_count) {
      throw new Error("Expected the exact LOD0 mesh for assembly " + typeID);
    }
    const min: CellVector = [-bay.clearance, -bay.clearance, -bay.clearance];
    const max = bay.size.map(size => size + bay.clearance - 1) as CellVector;
    const { cell_origin, cells } = deriveCreationInterior(mesh, bay.origin, { min, max });
    const expected = bay.size.reduce((count, size) => count * (size + 2 * bay.clearance), 1);
    if (cells.length !== expected) {
      throw new Error("Fitting bay or its required clearance intersects the mesh for assembly " + typeID);
    }
    const fittingCells = cells.filter(({ x, y, z }) =>
      x >= 0 && x < bay.size[0] && y >= 0 && y < bay.size[1] && z >= 0 && z < bay.size[2]);
    const [length, width, height] = bay.moduleSize;
    const fitSize = bay.rotateZ === 90 ? [width, length, height] : bay.moduleSize;
    const position: CellVector = [bay.rotateZ === 90 ? width - 1 : 0, 0, 0];
    const movePosition: CellVector = [position[0] + 1, 0, 0];
    if (fitSize.some((size, axis) => size + Number(axis === 0) > bay.size[axis])) {
      throw new Error("Expected room to fit and move the initial module for assembly " + typeID);
    }

    return [typeID, {
      assembly_type_id: Number(typeID),
      part_id: 0,
      graphic_id: bay.graphicID,
      cell_origin,
      cells: fittingCells,
      preview_model: {
        graphic_id: bay.graphicID,
        resource_path: mesh.resource_path,
        mesh_sha256: mesh.mesh_sha256,
      },
      source: mesh.source,
      bay: { size: bay.size, clearance_cells: bay.clearance },
      initial_fit: {
        module_type_id: bay.moduleTypeID,
        position,
        rotation: [0, 0, bay.rotateZ],
        move_position: movePosition,
      },
    }];
  }));

  console.log(JSON.stringify({
    build: BUILD,
    resource_index_sha256: meshSet.resource_index_sha256,
    decoder_sha256: meshSet.decoder_sha256,
    layouts,
  }, null, 2));
}
