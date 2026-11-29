#!/usr/bin/env node
import fs from "node:fs";
import { pathToFileURL } from "node:url";
import path from "node:path";

const CELL_SIZE_METRES = 2;
const EPSILON = 1e-6;
const AXES = [0, 1, 2];

type Point = [number, number, number];
type RenderMesh = { vertices: Point[]; triangles: [number, number, number][] };
type GridBounds = { min: Point; max: Point };
type Crossing = [depth: number, direction: number];
type Rays = Map<string, Crossing[]>;

function modelToGrid([x, y, z]: Point, origin: number[]): Point {
  // The Creation editor stores the lattice as X, forward, up.
  return [x, z, y].map((value, axis) => (value - origin[axis]) / CELL_SIZE_METRES) as Point;
}

function subtract(left: Point, right: Point): Point {
  return left.map((value, axis) => value - right[axis]) as Point;
}

function cross([ax, ay, az]: Point, [bx, by, bz]: Point): Point {
  return [ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx];
}

function dot(left: number[], right: number[]) {
  return left.reduce((value, component, axis) => value + component * right[axis], 0);
}

function cubeCrossesSurface(triangle: Point[], axes: Point[], cell: Point) {
  const centre = cell.map((value) => value + 0.5);
  return axes.every((axis) => {
    const projection = triangle.map((point) => dot(point, axis));
    const midpoint = dot(centre, axis);
    const radius = (0.5 - EPSILON) * axis.reduce((sum, value) => sum + Math.abs(value), 0);
    return Math.min(...projection) <= midpoint + radius && Math.max(...projection) >= midpoint - radius;
  });
}

function markSurfaceCells(triangle: Point[], min: number[], max: number[], surfaceCells: Set<string>, gridBounds?: GridBounds) {
  const low = min.map((value, axis) => Math.max(Math.floor(value), gridBounds?.min[axis] ?? -Infinity));
  const high = max.map((value, axis) => Math.min(Math.floor(value), gridBounds?.max[axis] ?? Infinity));
  if (low.some((value, axis) => value > high[axis])) return;
  const unitAxes: Point[] = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  const edges = triangle.map((point, index) => subtract(triangle[(index + 1) % 3], point));
  const axes = [
    ...unitAxes,
    cross(edges[0], edges[1]),
    ...edges.flatMap((edge) => unitAxes.map((axis) => cross(edge, axis))),
  ].filter((axis) => dot(axis, axis) > EPSILON ** 2);
  for (let x = low[0]; x <= high[0]; x += 1) {
    for (let y = low[1]; y <= high[1]; y += 1) {
      for (let z = low[2]; z <= high[2]; z += 1) {
        const cell: Point = [x, y, z];
        const key = cell.join(",");
        if (!surfaceCells.has(key) && cubeCrossesSurface(triangle, axes, cell)) {
          surfaceCells.add(key);
        }
      }
    }
  }
}

function recordCrossings(triangle: Point[], min: number[], max: number[], rays: Rays, axis: number, gridBounds?: GridBounds) {
  const u = (axis + 1) % 3;
  const v = (axis + 2) % 3;
  const [a, b, c] = triangle;
  const edgeB = subtract(b, a);
  const edgeC = subtract(c, a);
  const area = edgeB[u] * edgeC[v] - edgeC[u] * edgeB[v];
  if (Math.abs(area) < EPSILON) return;

  // Offset the rays slightly to avoid hits on shared triangle edges.
  const offsetU = 0.5 + 3 * EPSILON;
  const offsetV = 0.5 + 7 * EPSILON;
  const startU = Math.max(Math.ceil(min[u] - offsetU), gridBounds?.min[u] ?? -Infinity);
  const endU = Math.min(Math.floor(max[u] - offsetU), gridBounds?.max[u] ?? Infinity);
  const startV = Math.max(Math.ceil(min[v] - offsetV), gridBounds?.min[v] ?? -Infinity);
  const endV = Math.min(Math.floor(max[v] - offsetV), gridBounds?.max[v] ?? Infinity);
  for (let i = startU; i <= endU; i += 1) {
    for (let j = startV; j <= endV; j += 1) {
      const du = i + offsetU - a[u];
      const dv = j + offsetV - a[v];
      const s = (du * edgeC[v] - dv * edgeC[u]) / area;
      const t = (edgeB[u] * dv - edgeB[v] * du) / area;
      if (s < 0 || t < 0 || s + t > 1) continue;
      const key = `${i},${j}`;
      if (!rays.has(key)) rays.set(key, []);
      rays.get(key).push([a[axis] + s * edgeB[axis] + t * edgeC[axis], Math.sign(area)]);
    }
  }
}

function mergeCrossings(crossings: Crossing[]) {
  const merged: Crossing[] = [];
  for (const [depth, direction] of crossings.sort(([left], [right]) => left - right)) {
    const previous = merged.at(-1);
    if (previous && Math.abs(depth - previous[0]) < EPSILON) {
      previous[1] += direction;
    } else {
      merged.push([depth, direction]);
    }
  }
  return merged.map(([depth, direction]) => [depth, Math.sign(direction)]);
}

function voteForInterior(rays: Rays, axis: number, votes: Map<string, number>, gridBounds?: GridBounds) {
  for (const [key, intersections] of rays) {
    const [u, v] = key.split(",").map(Number);
    const crossings = mergeCrossings(intersections);
    const total = crossings.reduce((sum, [, direction]) => sum + direction, 0);
    let winding = 0;
    for (let i = 0; i + 1 < crossings.length; i += 1) {
      const [start, direction] = crossings[i];
      winding += direction;
      // Open detail surfaces occur in render meshes. Require opposite signed
      // crossings on both sides of a voxel before giving this axis a vote.
      if (winding * (total - winding) >= 0) continue;
      const end = crossings[i + 1][0];
      const low = Math.max(Math.ceil(start - 0.5), gridBounds?.min[axis] ?? -Infinity);
      const high = gridBounds?.max[axis] ?? Infinity;
      for (let n = low; n <= high && n + 0.5 < end; n += 1) {
        const cell: Point = [0, 0, 0];
        cell[axis] = n;
        cell[(axis + 1) % 3] = u;
        cell[(axis + 2) % 3] = v;
        const cellKey = cell.join(",");
        votes.set(cellKey, (votes.get(cellKey) ?? 0) + 1);
      }
    }
  }
}

export function deriveCreationInterior(
  { vertices, triangles }: RenderMesh,
  cellOrigin = [-1, -1, -1],
  gridBounds?: GridBounds,
) {
  if (!Array.isArray(cellOrigin) || cellOrigin.length !== 3 || !cellOrigin.every(Number.isFinite)) {
    throw new Error("Creation cell origin requires three finite coordinates");
  }
  if (gridBounds && (gridBounds.min.length !== 3 || gridBounds.max.length !== 3 ||
      AXES.some(axis => !Number.isSafeInteger(gridBounds.min[axis]) ||
        !Number.isSafeInteger(gridBounds.max[axis]) || gridBounds.min[axis] > gridBounds.max[axis]))) {
    throw new Error("Creation grid bounds require inclusive integer minimum and maximum coordinates");
  }
  const points = vertices.map((vertex) => {
    if (vertex.length !== 3 || !vertex.every(Number.isFinite)) throw new Error("Invalid render vertex");
    return modelToGrid(vertex, cellOrigin);
  });
  const bounds = AXES.map(() => ({ min: Infinity, max: -Infinity }));
  for (const point of points) {
    for (const axis of AXES) {
      bounds[axis].min = Math.min(bounds[axis].min, point[axis]);
      bounds[axis].max = Math.max(bounds[axis].max, point[axis]);
    }
  }
  const rays = AXES.map(() => new Map<string, Crossing[]>());
  const surfaceCells = new Set<string>();
  for (const indices of triangles) {
    const triangle = indices.map((index) => points[index]);
    if (triangle.length !== 3 || triangle.some((point) => !point)) throw new Error("Invalid render triangle");
    const min = AXES.map((axis) => Math.min(...triangle.map((point) => point[axis])));
    const max = AXES.map((axis) => Math.max(...triangle.map((point) => point[axis])));
    markSurfaceCells(triangle, min, max, surfaceCells, gridBounds);
    // Keep intersections outside the sampled depth so bounded rays use the full mesh.
    for (const axis of AXES) recordCrossings(triangle, min, max, rays[axis], axis, gridBounds);
  }

  const votes = new Map<string, number>();
  for (const axis of AXES) voteForInterior(rays[axis], axis, votes, gridBounds);
  const cells = [...votes]
    .filter(([key, count]) => count >= 2 && !surfaceCells.has(key))
    .map(([key]) => key.split(",").map(Number))
    .filter((cell) => cell.every((lower, axis) => lower >= bounds[axis].min && lower + 1 <= bounds[axis].max))
    .sort(([x, y, z], [otherX, otherY, otherZ]) => z - otherZ || y - otherY || x - otherX)
    .map(([x, y, z]) => ({ x, y, z }));
  if (cells.length === 0) throw new Error("Render mesh has no usable interior Creation cells");
  return { cell_origin: [...cellOrigin], cells };
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const [meshPath, ...origin] = process.argv.slice(2);
  if (!meshPath || (origin.length !== 0 && origin.length !== 3)) {
    throw new Error("Usage: node tools/frontier-static/derive-creation-interior.mts <mesh.json|-> [originX originForward originUp]");
  }
  const mesh = JSON.parse(fs.readFileSync(meshPath === "-" ? 0 : meshPath, "utf8"));
  const grid = deriveCreationInterior(mesh, origin.length ? origin.map(Number) : undefined);
  console.log(JSON.stringify(grid));
}
