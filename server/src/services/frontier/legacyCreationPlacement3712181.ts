const { moduleCells369, rotate369Cells } = require("./creationLayoutValidation");

type GridPoint = [number, number, number];

type InteriorPlacement = Readonly<{
  type_id: number;
  part_id: number;
  position: GridPoint;
  rotation: GridPoint;
}>;

type LegacyFittedItem = Readonly<{ itemID: number; typeID: number; flagID: number }>;

type GridTemplate = Readonly<{
  parts: Readonly<Record<string, Readonly<{ type_id: number }>>>;
  interior_modules: readonly InteriorPlacement[];
}>;

type BoxPlacement = InteriorPlacement & { itemID: number; hardpoints: [] };

type PlacementBlocker = { code: string; itemID?: number; typeID?: number; flagID?: number };

type GridPart = { partID: number; cells: GridPoint[]; freeCells: Set<string> };

type ModuleCell = Readonly<{ x: number; y: number; z: number }>;

// Each rotation represents one of the six ways a cuboid's dimensions can
// align to the hull axes. Scanning every anchor also covers reversed axes.
const BOX_ROTATIONS: GridPoint[] = [
  [0, 0, 0],
  [0, 0, 90],
  [0, 90, 0],
  [90, 0, 0],
  [0, 90, 90],
  [90, 0, 90],
];

function cellKey([x, y, z]: GridPoint) {
  return `${x}:${y}:${z}`;
}

function rotatedCells(cells: ModuleCell[], [x, y, z]: GridPoint): GridPoint[] {
  return rotate369Cells(cells, { x, y, z });
}

function footprintKeys([x, y, z]: GridPoint, offsets: GridPoint[]) {
  return offsets.map(([dx, dy, dz]) => cellKey([x + dx, y + dy, z + dz]));
}

function getGridPart(partID: number, definition: unknown): GridPart {
  const catalogCells = (definition as { cells?: ModuleCell[] })?.cells;
  const cells = (Array.isArray(catalogCells) ? catalogCells : [])
    .map(({ x, y, z }): GridPoint => [x, y, z])
    .filter((cell) => cell.every(Number.isSafeInteger))
    .sort(([ax, ay, az], [bx, by, bz]) => ax - bx || ay - by || az - bz);
  return { partID, cells, freeCells: new Set(cells.map(cellKey)) };
}

function* findBoxPlacements(parts: GridPart[], cells: ModuleCell[]) {
  const footprints = BOX_ROTATIONS.map((rotation) => ({ rotation, offsets: rotatedCells(cells, rotation) }));
  for (const part of parts) {
    for (const position of part.cells) {
      if (!part.freeCells.has(cellKey(position))) continue;
      for (const { rotation, offsets } of footprints) {
        const keys = footprintKeys(position, offsets);
        if (keys.every((key) => part.freeCells.has(key))) {
          yield { part, position, rotation, keys };
          break;
        }
      }
    }
  }
}

function readGridParts(
  template: GridTemplate,
  parts: Readonly<Record<number, unknown>>,
  getModule: (typeID: number) => unknown,
) {
  const gridParts = Object.entries(template.parts)
    .map(([partID, part]) => getGridPart(Number(partID), parts[part.type_id]))
    .sort((left, right) => left.partID - right.partID);
  const partsByID = new Map(gridParts.map((part) => [part.partID, part]));
  for (const { type_id, part_id, position, rotation } of template.interior_modules) {
    const part = partsByID.get(part_id);
    const cells: ModuleCell[] | null = moduleCells369(getModule(type_id));
    const offsets = cells && rotatedCells(cells, rotation);
    if (!part || !offsets || !footprintKeys(position, offsets).every((key) => part.freeCells.delete(key))) {
      return { gridParts: null, blocker: { code: "LEGACY_BOX_STOCK_LAYOUT_INVALID", typeID: type_id } };
    }
  }
  return { gridParts, blocker: null };
}

/** Returns one compatible free grid position per hull part. Native layout validation handles module limits. */
export function listCreationInteriorPlacementOptions(
  template: GridTemplate,
  parts: Readonly<Record<number, unknown>>,
  typeID: number,
  getModule: (typeID: number) => unknown,
): InteriorPlacement[] {
  const cells: ModuleCell[] | null = moduleCells369(getModule(typeID));
  const { gridParts } = readGridParts(template, parts, getModule);
  if (!cells || !gridParts) return [];
  return gridParts.flatMap(part => {
    const candidate = findBoxPlacements([part], cells).next().value;
    return candidate ? [{ type_id: typeID, part_id: part.partID,
      position: candidate.position, rotation: [...candidate.rotation] as GridPoint }] : [];
  });
}

export function planLegacyCreationBoxPlacements(
  template: GridTemplate,
  parts: Readonly<Record<number, unknown>>,
  legacyItems: readonly LegacyFittedItem[],
  getModule: (typeID: number) => unknown,
): { placements: BoxPlacement[]; blockers: PlacementBlocker[] } {
  if (!legacyItems.length) return { placements: [], blockers: [] };
  const { gridParts, blocker } = readGridParts(template, parts, getModule);
  if (!gridParts) return { placements: [], blockers: [blocker] };

  const placements: BoxPlacement[] = [];
  const sortedItems = [...legacyItems].sort((left, right) => left.flagID - right.flagID || left.itemID - right.itemID);
  for (const { itemID, typeID, flagID } of sortedItems) {
    const cells: ModuleCell[] | null = moduleCells369(getModule(typeID));
    if (!cells) return { placements: [], blockers: [{ code: "LEGACY_BOX_DEFINITION_MISSING", itemID, typeID, flagID }] };
    const placement = findBoxPlacements(gridParts, cells).next().value;
    if (!placement) {
      return { placements: [], blockers: [{ code: "LEGACY_BOX_PLACEMENT_UNAVAILABLE", itemID, typeID, flagID }] };
    }
    const { part, position, rotation, keys } = placement;
    for (const key of keys) part.freeCells.delete(key);
    placements.push({ itemID, type_id: typeID, part_id: part.partID, position, rotation: [...rotation], hardpoints: [] });
  }
  return { placements, blockers: [] };
}
