#!/usr/bin/env node
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { deriveCreationInterior } from "./derive-creation-interior.mjs";

const require = createRequire(import.meta.url);
const { planLegacyCreationBoxPlacements } = require("../../server/src/services/frontier/legacyCreationPlacement3712181.js");
const { validateCreationTemplateLayout } = require("../../server/src/services/frontier/creationLayoutValidation.js");

const BUILD = 3712181;
const REVISION = 1;
const TYPE_COMMAND_POD = 95323;
const TYPE_ENGINE_R10 = 95320;
const TYPE_ENGINE_R25 = 97359;
const TYPE_ENGINE_R50 = 97360;
const TYPE_FUEL_BAY = 95324;
const TYPE_RECEIVER = 95303;
const TYPE_CARGO = 95315;
const TYPE_GENERATOR = 95318;
const TYPE_CAPACITOR = 95325;
const TYPE_THRUSTER = 95326;
const TYPE_HULL_REPAIRER = 95316;
const TYPE_CRAWLER = 84213;
const TYPE_EMBARK = 77753;
const CRAWLER_MESH_SHA256 = "ba8dfac11029c70b7a2e38f40096e06de6de57754d7bc98564a1a48f995a8b38";
const SHA256 = /^[0-9a-f]{64}$/;

type GridPoint = [number, number, number];
type Locator = { position: GridPoint; rotation: [number, number, number, number] };
type Limits = Record<"high" | "medium" | "low" | "turret" | "launcher" | "engine", number>;
type LayoutMesh = Parameters<typeof deriveCreationInterior>[0] & {
  source: {
    graphicID: number;
    collisionID: string | null;
    name?: string;
    sofHull: string;
    sofSha256: string;
    renderMesh: { path: string; sha256: string; lod: number; vertexCount: number; triangleCount: number };
  };
  limits: Limits;
  maxVelocity: number;
  mass: number;
  weaponLocators: Record<string, Locator>;
  boosterLocators: Locator[];
  boosterLocatorSource?: string;
};
type Placement = { type_id: number; part_id: number; position: GridPoint; rotation: GridPoint };
type InteriorModule = Placement & { hardpoints: Array<Locator & { part_id: number; exterior_type_id?: number }> };
type SearchBounds = { min: GridPoint; max: GridPoint };
type DerivedMount = Locator & { triangle: number; kind: "weapon" | "booster" };
type Grid = ReturnType<typeof deriveCreationInterior>;

const GRID_ORIGINS: GridPoint[] = [[-1, -1, -1], [0, 0, 0], [-1, 0, -1], [0, -1, 0]];
// The larger frames have room well beyond a single fitting compartment.
// Keep the used interior local to the hull centre, with a wider search if
// the original layout does not provide space for the full stock fitting.
const SEARCH_BOUNDS: SearchBounds[] = [
  { min: [-12, -12, -7], max: [12, 12, 7] },
  { min: [-16, -24, -13], max: [16, 24, 13] },
];
const EXTRA_GRID_ORIGINS: GridPoint[] = [[-1, -1, 0], [-1, 0, 0], [0, -1, -1], [0, 0, -1]];
const SHIP_GRID_CACHE = new Map<string, Grid | null>();

class LayoutUnavailable extends Error {
  readonly reason: string;

  constructor(reason: string, message: string) {
    super(message);
    this.reason = reason;
  }
}

function sameLocator(left: Locator, right: Locator) {
  return Math.hypot(...left.position.map((value, axis) => value - right.position[axis])) <= 1e-3;
}

function chooseWeaponLocators(locators: Record<string, Locator>, count: number, allowMeshMounts: boolean) {
  const groups = new Map<string, string[]>();
  for (const name of Object.keys(locators).sort()) {
    const group = /^locator_turret_(\d+)/.exec(name)?.[1] ?? name;
    const names = groups.get(group) ?? [];
    names.push(name);
    groups.set(group, names);
  }
  const countByGroup = Math.max(0, ...[...groups.values()].map(names => names.length));
  const ordered: string[] = [];
  for (let index = 0; index < countByGroup; index += 1) {
    for (const names of groups.values()) if (names[index]) ordered.push(names[index]);
  }
  // Do not place two independent receivers at the same physical point even
  // when the original model exposes several firing transforms there.
  const distinct = ordered.filter((name, index) => !ordered.slice(0, index).some(previous =>
    sameLocator(locators[name], locators[previous])));
  if (!allowMeshMounts && distinct.length < count) throw new Error("Not enough distinct legacy weapon mount coordinates");
  return distinct.slice(0, count);
}

function chooseBoosterLocators(boosterLocators: Locator[], weapons: Locator[]) {
  return boosterLocators.map((_, index) => index)
    .sort((left, right) => Math.abs(boosterLocators[left].position[0]) -
      Math.abs(boosterLocators[right].position[0]) || left - right)
    .filter((index, rank, ordered) => !weapons.some(weapon => sameLocator(boosterLocators[index], weapon)) &&
      !ordered.slice(0, rank).some(previous => sameLocator(boosterLocators[index], boosterLocators[previous])))
    .slice(0, 6);
}

function cross([ax, ay, az]: GridPoint, [bx, by, bz]: GridPoint): GridPoint {
  return [ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx];
}

function subtract(left: GridPoint, right: GridPoint): GridPoint {
  return left.map((value, axis) => value - right[axis]) as GridPoint;
}

function modelBounds(mesh: LayoutMesh) {
  const min: GridPoint = [Infinity, Infinity, Infinity];
  const max: GridPoint = [-Infinity, -Infinity, -Infinity];
  for (const point of mesh.vertices) {
    for (let axis = 0; axis < 3; axis += 1) {
      min[axis] = Math.min(min[axis], point[axis]);
      max[axis] = Math.max(max[axis], point[axis]);
    }
  }
  return { min, max };
}

function deriveSurfaceMounts(mesh: LayoutMesh, kind: DerivedMount["kind"], count: number, occupied: Locator[]) {
  if (count === 0) return [];
  const { min, max } = modelBounds(mesh);
  const axis = kind === "weapon" ? 1 : 2;
  const direction: GridPoint = kind === "weapon" ? [0, 1, 0] : [0, 0, 1];
  const extent = max[axis] - min[axis];
  const candidates: Array<DerivedMount & { score: number }> = [];
  for (const [triangle, indices] of mesh.triangles.entries()) {
    const [a, b, c] = indices.map(index => mesh.vertices[index]);
    const position = a.map((value, i) => (value + b[i] + c[i]) / 3) as GridPoint;
    const normal = cross(subtract(b, a), subtract(c, a));
    const area = Math.hypot(...normal);
    if (area < 1e-6 || extent < 1e-6) continue;
    // Mounts prefer the upper or aft surface of the exact model. Use the
    // outward-facing winding relative to the sign of that mounting direction.
    const facing = Math.sign(normal[axis]);
    const outward = normal.map(value => facing * value / area) as GridPoint;
    const alignment = outward[axis];
    if (alignment < 0.3) continue;
    const rotation = [...cross(direction, outward), 1 + alignment];
    const norm = Math.hypot(...rotation);
    candidates.push({
      position: position.map(value => Math.round(value * 1e8) / 1e8) as GridPoint,
      rotation: rotation.map(value => value / norm) as Locator["rotation"],
      triangle, kind, score: (position[axis] - min[axis]) / extent + alignment / 2 + Math.log1p(area) / 12,
    });
  }
  candidates.sort((a, b) => b.score - a.score || a.triangle - b.triangle);
  const result: DerivedMount[] = [];
  const clearance = Math.min(2, Math.max(0.1, extent / 12));
  for (const { score: _, ...point } of candidates) {
    if ([...occupied, ...result].some(other => Math.hypot(...subtract(point.position, other.position)) < clearance)) continue;
    result.push(point);
    if (result.length === count) return result;
  }
  throw new LayoutUnavailable("INSUFFICIENT_EXACT_MODEL_MOUNT_SURFACE", `Could not make ${count} ${kind} mounts with surface clearance`);
}

function gridForMesh(mesh: LayoutMesh, origin: GridPoint, bounds: SearchBounds, allowMissing: boolean): Grid | null {
  const cacheKey = `${mesh.source.renderMesh.sha256}:${origin}:${bounds.min}:${bounds.max}`;
  if (allowMissing && SHIP_GRID_CACHE.has(cacheKey)) return SHIP_GRID_CACHE.get(cacheKey);
  let grid: Grid | null;
  try {
    grid = deriveCreationInterior(mesh, origin, bounds);
  } catch (error) {
    if (!allowMissing || error.message !== "Render mesh has no usable interior Creation cells") throw error;
    grid = null;
  }
  if (allowMissing) SHIP_GRID_CACHE.set(cacheKey, grid);
  return grid;
}

function packStockModules(typeID: number, mesh: LayoutMesh, engineTypeID: number, receiverCount: number, getModule, unpublished: boolean) {
  const partReference = { "0": { type_id: typeID, position: [0, 0, 0], rotation: [0, 0, 0, 1] } };
  const stock = [engineTypeID, TYPE_COMMAND_POD, TYPE_FUEL_BAY,
    ...Array(receiverCount).fill(TYPE_RECEIVER), TYPE_CARGO, TYPE_GENERATOR, TYPE_CAPACITOR];
  const legacyRows = [...stock, ...(mesh.limits.medium > 0 ? [TYPE_HULL_REPAIRER] : [])].map((moduleTypeID, index) => ({
    itemID: index + 1,
    typeID: moduleTypeID,
    flagID: 0,
  }));
  const emptyTemplate = { parts: partReference, interior_modules: [] };
  const origins = unpublished ? [...GRID_ORIGINS, ...EXTRA_GRID_ORIGINS] : GRID_ORIGINS;
  const ranges = [...SEARCH_BOUNDS];
  if (unpublished) {
    const { min, max } = modelBounds(mesh);
    const centre = [0, 2, 1].map(axis => Math.floor((min[axis] + max[axis]) / 4));
    ranges.push({
      min: centre.map(value => value - 24) as GridPoint,
      max: centre.map(value => value + 24) as GridPoint,
    });
  }
  let bestCellCount = 0;
  let withoutRepair = null;
  for (const bounds of ranges) {
    for (const origin of origins) {
      const grid = gridForMesh(mesh, origin, bounds, unpublished);
      if (!grid) continue;
      bestCellCount = Math.max(bestCellCount, grid.cells.length);
      const { placements, blockers } = planLegacyCreationBoxPlacements(
        emptyTemplate, { [typeID]: grid }, legacyRows, getModule,
      );
      if (!blockers.length) {
        const repairer = placements[stock.length];
        const repairerPlacement: Omit<Placement, "type_id"> | null = repairer ? {
          part_id: repairer.part_id, position: repairer.position, rotation: repairer.rotation,
        } : null;
        const interiorModules: InteriorModule[] = placements.slice(0, stock.length)
          .map(({ type_id, part_id, position, rotation }) => ({ type_id, part_id, position, rotation, hardpoints: [] }));
        return { partReference, grid, interiorModules, repairerPlacement };
      }
      if (unpublished && !withoutRepair && legacyRows.length > stock.length) {
        const partial = planLegacyCreationBoxPlacements(
          emptyTemplate, { [typeID]: grid }, legacyRows.slice(0, stock.length), getModule,
        );
        if (!partial.blockers.length) {
          const interiorModules: InteriorModule[] = partial.placements
            .map(({ type_id, part_id, position, rotation }) => ({ type_id, part_id, position, rotation, hardpoints: [] }));
          withoutRepair = { partReference, grid, interiorModules, repairerPlacement: null };
        }
      }
    }
  }
  if (withoutRepair) return withoutRepair;
  throw new LayoutUnavailable("INSUFFICIENT_EXACT_MODEL_INTERIOR", `Ship ${typeID} has ${bestCellCount} candidate cells in the largest usable grid, without a legal complete stock placement`);
}

function compactCrawlerFrame(mesh: LayoutMesh) {
  if (mesh.source.renderMesh.sha256 !== CRAWLER_MESH_SHA256) throw new Error("The compact Crawler frame requires its exact retail LOD0 model");
  const grid = deriveCreationInterior(mesh, [-1, -0.75, -1]);
  const partReference = { "0": { type_id: TYPE_CRAWLER, position: [0, 0, 0], rotation: [0, 0, 0, 1] } };
  // The compact native frame retains direct flight control and the legacy
  // Embark slot. The hull's authored cargo, fuel tank, and generator remain
  // intrinsic to this ship because their full-size modules cannot fit here.
  const interiorModules: InteriorModule[] = [
    { type_id: TYPE_ENGINE_R10, part_id: 0, position: [-2, -3, 0], rotation: [0, 0, 0], hardpoints: [] },
    { type_id: TYPE_COMMAND_POD, part_id: 0, position: [-1, 0, -1], rotation: [90, 0, 90], hardpoints: [] },
    { type_id: TYPE_RECEIVER, part_id: 0, position: [1, 0, 0], rotation: [90, 0, 90], hardpoints: [] },
    { type_id: TYPE_CAPACITOR, part_id: 0, position: [-1, -3, -1], rotation: [0, 90, 0], hardpoints: [] },
  ];
  return { partReference, grid, interiorModules, repairerPlacement: null };
}

function deriveShip(typeID: number, mesh: LayoutMesh, getModule, hardpointTypes, unpublished: boolean) {
  if (mesh.source.renderMesh.lod !== 0 || !mesh.source.renderMesh.path.toLowerCase().endsWith(".cmf") ||
      !SHA256.test(mesh.source.renderMesh.sha256) || !SHA256.test(mesh.source.sofSha256) ||
      mesh.vertices.length !== mesh.source.renderMesh.vertexCount ||
      mesh.triangles.length !== mesh.source.renderMesh.triangleCount) {
    throw new Error(`Expected an exact LOD0 render asset for legacy hull ${typeID}`);
  }
  // Torque and fuel response increase through the R10, R25 and R50 engine
  // bands. Use the original hull mass to pick the larger stock engine for
  // industrial and combat frames, independent of their weapon fit.
  const engineTypeID = mesh.mass >= 100_000_000 ? TYPE_ENGINE_R50 :
    mesh.mass >= 30_000_000 ? TYPE_ENGINE_R25 : TYPE_ENGINE_R10;
  const compact = unpublished && typeID === TYPE_CRAWLER;
  const receiverCount = compact ? 1 : unpublished ? Math.min(mesh.limits.high, mesh.limits.turret + mesh.limits.launcher) : mesh.limits.high;
  const { partReference, grid, interiorModules, repairerPlacement } = compact
    ? compactCrawlerFrame(mesh)
    : packStockModules(typeID, mesh, engineTypeID, receiverCount, getModule, unpublished);
  const weaponNames = chooseWeaponLocators(mesh.weaponLocators, receiverCount, unpublished);
  const weapons = weaponNames.map(name => mesh.weaponLocators[name]);
  const boosterIndices = chooseBoosterLocators(mesh.boosterLocators, weapons);
  if (!unpublished && boosterIndices.length !== 6) throw new Error(`Insufficient thruster locators for legacy hull ${typeID}`);
  const boosters = boosterIndices.map(index => mesh.boosterLocators[index]);
  const derivedWeapons = deriveSurfaceMounts(mesh, "weapon", receiverCount - weapons.length, [...weapons, ...boosters]);
  weapons.push(...derivedWeapons.map(({ position, rotation }) => ({ position, rotation })));
  const derivedBoosters = deriveSurfaceMounts(mesh, "booster", 6 - boosters.length, [...weapons, ...boosters]);
  boosters.push(...derivedBoosters.map(({ position, rotation }) => ({ position, rotation })));
  // The stock native engine and thrusters contribute 60 m/s for each fitted
  // thruster. Fill up to the original hull's speed within the six stock mounts.
  const fittedBoosters = Math.min(boosters.length, Math.max(1, Math.round(mesh.maxVelocity / 60)));
  let weaponIndex = 0;
  for (const module of interiorModules) {
    if (module.type_id === engineTypeID) {
      module.hardpoints = boosters.map((point, index) => ({
        part_id: 0, ...point, ...(index < fittedBoosters ? { exterior_type_id: TYPE_THRUSTER } : {}),
      }));
    } else if (module.type_id === TYPE_RECEIVER) {
      module.hardpoints = [{ part_id: 0, ...weapons[weaponIndex++] }];
    }
  }
  const template = {
    _key: typeID,
    parts: partReference,
    restrictions: {
      by_capability: compact ? { propulsion: { min: 1, max: 1 } } :
        { inventory: { min: 1 }, propulsion: { min: 1, max: 1 } },
      by_type: {
        [TYPE_RECEIVER]: { max: receiverCount },
        [TYPE_GENERATOR]: compact ? { max: 1 } : { min: 1, max: 1 },
        [TYPE_COMMAND_POD]: { min: 1, max: 1 },
        ...(compact ? {} : { [TYPE_FUEL_BAY]: { min: 1 } }),
        [TYPE_CAPACITOR]: { min: 1 },
      },
    },
    interior_modules: interiorModules,
  };
  const parts = { [typeID]: { _key: typeID, variant: "root", ...grid, hardpoints: { boosters, weapons } } };
  const embarkReserve = { type_id: TYPE_EMBARK, part_id: 0, position: [-2, -5, 0], rotation: [0, 90, 0], hardpoints: [] };
  const validationModules = compact ? [...interiorModules, embarkReserve] :
    repairerPlacement ? [...interiorModules, { ...repairerPlacement, type_id: TYPE_HULL_REPAIRER, hardpoints: [] }] : interiorModules;
  const diagnostics = validateCreationTemplateLayout({
    ...template,
    interior_modules: validationModules,
  }, {
    clientBuild: BUILD, compatibilityProfile: "frontier",
    getModule: (moduleTypeID: number) => compact && moduleTypeID === TYPE_EMBARK
      ? getModule(TYPE_CAPACITOR) : getModule(moduleTypeID),
    getPart: (partTypeID: number) => parts[partTypeID] ?? null,
    getHardpointType: (key: string) => hardpointTypes[key] ?? null,
  });
  if (diagnostics.length) throw new Error(`Invalid native layout for ${typeID}: ${JSON.stringify(diagnostics)}`);
  return {
    source: {
      ...mesh.source,
      cellStatus: "mesh-derived",
      weaponLocators: weaponNames,
      boosterLocatorIndices: boosterIndices,
      legacyMass: mesh.mass,
      legacyMaxVelocity: mesh.maxVelocity,
      ...(compact ? {
        stockVariant: "compact-intrinsic-holds-and-power",
        nativeReceiverLimit: receiverCount,
        embarkReserve: { position: embarkReserve.position, rotation: embarkReserve.rotation },
      } : {}),
      ...(unpublished ? {
        boosterLocatorSource: mesh.boosterLocatorSource,
        renderDerivedMounts: [...derivedWeapons, ...derivedBoosters].map(({ kind, triangle }) => ({ kind, triangle })),
      } : {}),
      renderMesh: { ...mesh.source.renderMesh, cellSizeMetres: 2, cellCount: grid.cells.length },
    },
    template,
    parts,
    legacyLayout: { limits: mesh.limits, repairerPlacement },
  };
}

const [meshPath, outputPath] = process.argv.slice(2);
if (!meshPath) throw new Error("Usage: node tools/frontier-static/derive-legacy-ship-creation-layouts.mjs <meshes.json|-> [catalog.json]");
const meshSet = JSON.parse(readFileSync(meshPath === "-" ? 0 : meshPath, "utf8"));
const unpublished = Boolean(meshSet.assets && meshSet.excluded);
if (meshSet.build !== BUILD || (unpublished
  ? Object.keys(meshSet.meshes ?? {}).length + Object.keys(meshSet.excluded).length !== 63
  : Object.keys(meshSet.meshes ?? {}).length !== 13) || !meshSet.creationModules || !meshSet.hardpointTypes) {
  throw new Error("Unexpected 3712181 legacy ship mesh roster or fitting definitions");
}
const getModule = (typeID: number) => meshSet.creationModules[typeID] ?? null;
const excluded = { ...meshSet.excluded };
const ships = {};
for (const [key, row] of Object.entries<LayoutMesh & { asset?: string }>(meshSet.meshes)) {
  const asset = unpublished ? meshSet.assets[row.asset] : null;
  const mesh: LayoutMesh = unpublished ? {
    ...asset, ...row, source: {
      ...row.source, sofHull: asset.sofHull, sofSha256: asset.sofSha256, renderMesh: asset.renderMesh,
    },
  } : row;
  try {
    const entry = deriveShip(Number(key), mesh, getModule, meshSet.hardpointTypes, unpublished);
    ships[key] = entry;
    process.stderr.write(`${key}: ${entry.source.renderMesh.cellCount} cells, ${entry.template.interior_modules.length} stock interior modules\n`);
  } catch (error) {
    if (!unpublished || !(error instanceof LayoutUnavailable)) throw error;
    excluded[key] = { name: mesh.source.name, graphicID: mesh.source.graphicID, reason: error.reason,
      details: error.message, renderMesh: mesh.source.renderMesh };
    process.stderr.write(`${key}: ${error.reason}: ${error.message}\n`);
  }
}
// Keep one cell and one vector per line without expanding every coordinate
// into its own line. This preserves stable generated diffs for each hull.
const json = JSON.stringify({ build: BUILD, revision: REVISION, ships, ...(unpublished ? { excluded } : {}) }, null, 2)
  .replace(/\{\s*"x": (-?\d+),\s*"y": (-?\d+),\s*"z": (-?\d+)\s*\}/g, '{"x": $1, "y": $2, "z": $3}')
  .replace(/\[([\s\d.,e+-]+)\]/g, (_, values) => `[${values.trim().split(/,\s*/g).join(", ")}]`);
if (outputPath) writeFileSync(outputPath, `${json}\n`, "utf8");
else process.stdout.write(`${json}\n`);
