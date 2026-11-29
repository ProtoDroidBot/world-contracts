import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path = require("node:path");
import { HEAVY_CREATION_MODULES_3712181 } from "./heavyCreationModules3712181";

const { validateCreationLayout } = require("./creationLayoutValidation");

const catalogText = readFileSync(path.join(__dirname, "data/smartAssemblyLayouts3712181.json"), "utf8")
  .replace(/\r\n/g, "\n");
const catalog = JSON.parse(catalogText);
// The original fitting contract and its preset fingerprint survive a model-only mapping.
const fingerprint = createHash("sha256").update(catalogText, "utf8").digest("hex");
const MINI_PRINTER_TYPE_ID = 87119;
const ROOT_PART_ID = 0;
export const STRUCTURAL_BRACE_TYPE_ID = 95759;

// 3712181 Creation module occupancy and the matching item graphics.
const printer = {
  graphic_id: 35855, online_effect_id: 16,
  occupancy: { length: 6, width: 4, height: 3 }, placement: { must_be_in_root: ROOT_PART_ID },
};
const refinery = {
  graphic_id: 35857, online_effect_id: 16,
  occupancy: { length: 5, width: 2, height: 4 }, placement: { must_be_in_root: ROOT_PART_ID },
};
const emergencyPrinter = catalog.layouts[MINI_PRINTER_TYPE_ID].modules[95302];
const WAVE_TWO_HOSTS = [
  { typeID: 88067, graphicID: 28049, moduleTypeID: 97517, module: printer },
  { typeID: 87120, graphicID: 28048, moduleTypeID: 97517, module: printer },
  { typeID: 88063, graphicID: 28052, moduleTypeID: 97518, module: refinery },
  { typeID: 88064, graphicID: 28051, moduleTypeID: 97518, module: refinery },
  { typeID: 87566, graphicID: 27959, moduleTypeID: 95302, module: emergencyPrinter },
  { typeID: 90184, graphicID: 28941, moduleTypeID: 95302, module: emergencyPrinter },
];
const WAVE_THREE_HOSTS = [
  { typeID: 88082, graphicID: 27959 },
  { typeID: 88083, graphicID: 28063 },
  { typeID: 77917, graphicID: 26307 },
  { typeID: 87160, graphicID: 28046 },
  { typeID: 91871, graphicID: 29353 },
  { typeID: 88092, graphicID: 28034 },
].map(host => ({ ...host, moduleTypeID: 95302, module: emergencyPrinter }));
const structuralBrace = {
  graphic_id: 35860,
  occupancy: { length: 5, width: 1, height: 1 }, placement: { must_be_in_root: ROOT_PART_ID },
};
const WAVE_FOUR_HOSTS = [
  { typeID: 88086, graphicID: 28064 },
  { typeID: 84955, graphicID: 26510 },
  { typeID: 95627, graphicID: 28064 },
  { typeID: 95677, graphicID: 26510 },
  { typeID: 92279, graphicID: 28243 },
  { typeID: 92401, graphicID: 28244 },
  { typeID: 92404, graphicID: 28245 },
].map(host => ({ ...host, moduleTypeID: STRUCTURAL_BRACE_TYPE_ID, module: structuralBrace }));
const WAVE_FIVE_HOSTS = [
  { typeID: 88098, graphicID: 28058 },
  { typeID: 88099, graphicID: 28059 },
  { typeID: 88100, graphicID: 28060 },
  { typeID: 88101, graphicID: 28061 },
  { typeID: 89775, graphicID: 28394 },
  { typeID: 89776, graphicID: 28395 },
  { typeID: 89777, graphicID: 28396 },
  { typeID: 89778, graphicID: 28397 },
  { typeID: 89780, graphicID: 28399 },
  { typeID: 89779, graphicID: 28398 },
].map(host => ({ ...host, moduleTypeID: STRUCTURAL_BRACE_TYPE_ID, module: structuralBrace }));

const LOCAL_FITTING_POWER_TYPES = new Set([87160, 87566, ...WAVE_FIVE_HOSTS.map(host => host.typeID)]);

export function supportsLocalSmartAssemblyFittingPower(typeID: number) {
  return LOCAL_FITTING_POWER_TYPES.has(typeID);
}

type MappedAssemblyHost = {
  typeID: number;
  graphicID: number;
  moduleTypeID: number;
  module: typeof structuralBrace & { online_effect_id?: number };
};
function readMeshMapping(file: string) {
  try {
    const mapping = JSON.parse(readFileSync(path.join(__dirname, "data", file), "utf8"));
    return mapping?.build === catalog.build ? mapping : null;
  } catch {
    // Mesh data is optional for the stock assembly and its services.
    return null;
  }
}

function cellKey({ x, y, z }) {
  return `${x},${y},${z}`;
}

function meshPart(mapping, typeID: number, graphicID: number) {
  const { cell_origin: origin, cells, preview_model: model } = mapping || {};
  if (mapping?.assembly_type_id !== typeID || mapping.part_id !== ROOT_PART_ID ||
      mapping.graphic_id !== graphicID ||
      !Array.isArray(origin) || origin.length !== 3 || !origin.every(Number.isSafeInteger) ||
      !Array.isArray(cells) || cells.length === 0 ||
      !cells.every(cell => [cell?.x, cell?.y, cell?.z].every(Number.isSafeInteger)) ||
      new Set(cells.map(cellKey)).size !== cells.length) return null;
  const preview = model?.graphic_id === graphicID &&
    typeof model.resource_path === "string" && model.resource_path.startsWith("res:/") &&
    typeof model.mesh_sha256 === "string" && /^[a-f0-9]{64}$/.test(model.mesh_sha256);
  return { variant: "root", cells, cell_origin: origin, ...(preview ? { preview_model: model } : {}) };
}

function loadMiniPrinterMeshLayout() {
  const layout = catalog.layouts[MINI_PRINTER_TYPE_ID];
  const graphicID = layout.template.parts[ROOT_PART_ID].type_id;
  const part = layout.parts[graphicID];
  const mapping = readMeshMapping("miniPrinterMesh3712181.json");
  const mappedPart = meshPart(mapping, MINI_PRINTER_TYPE_ID, graphicID);
  if (!mappedPart || mappedPart.cells.length !== part.cells.length) return layout;
  const mappedCells = new Set(mappedPart.cells.map(cellKey));
  if (!part.cells.every(cell => mappedCells.has(cellKey(cell)))) return layout;

  // All previously valid placements retain their logical cells and transforms.
  return {
    ...layout,
    status: "mapped",
    parts: { ...layout.parts, [graphicID]: { ...part, ...mappedPart } },
  };
}

function loadMappedLayouts(file: string, hosts: readonly MappedAssemblyHost[]) {
  const mappings = readMeshMapping(file)?.layouts;
  const layouts = new Map<number, any>();
  if (!mappings) return layouts;
  for (const { typeID, graphicID, moduleTypeID, module } of hosts) {
    const part = meshPart(mappings[typeID], typeID, graphicID);
    if (!part) continue;
    const restrictions: {
      by_type: Record<number, { max: number }>;
      by_capability?: Record<string, { max: number }>;
    } = { by_type: { [moduleTypeID]: { max: 1 } } };
    const template = {
      typeID,
      parts: { [ROOT_PART_ID]: { type_id: graphicID, position: [0, 0, 0], rotation: [0, 0, 0, 1] } },
      interior_modules: [],
      restrictions,
    };
    const modules: Record<number, MappedAssemblyHost["module"] & { capability?: string }> = { [moduleTypeID]: module };
    const compatibility = { template, modules, cells: part.cells.map(cellKey).sort() };
    const fingerprint = createHash("sha256").update(JSON.stringify(compatibility), "utf8").digest("hex");
    // A Heavy variant adds another choice for the existing bay. Keep the
    // released fingerprint so existing standard-module presets can reopen.
    const heavy = HEAVY_CREATION_MODULES_3712181.find(row =>
      row.assemblyTypeID === typeID && row.sourceTypeID === moduleTypeID);
    if (heavy) {
      restrictions.by_type[heavy.typeID] = { max: 1 };
      restrictions.by_capability = { industry: { max: 1 } };
      modules[moduleTypeID] = { ...module, capability: "industry" };
      modules[heavy.typeID] = { ...module, capability: "industry", graphic_id: heavy.graphicID,
        occupancy: heavy.occupancy };
    }
    layouts.set(typeID, {
      status: "mapped",
      template,
      parts: { [graphicID]: part },
      modules,
      fingerprint,
    });
  }
  return layouts;
}

const miniPrinterLayout = { ...loadMiniPrinterMeshLayout(), fingerprint };
const mappedLayouts = new Map([
  ...loadMappedLayouts("wave2AssemblyMeshes3712181.json", WAVE_TWO_HOSTS),
  ...loadMappedLayouts("wave3AssemblyMeshes3712181.json", WAVE_THREE_HOSTS),
  ...loadMappedLayouts("wave4AssemblyMeshes3712181.json", WAVE_FOUR_HOSTS),
  ...loadMappedLayouts("wave5AssemblyMeshes3712181.json", WAVE_FIVE_HOSTS),
]);

type LayoutProfile = {
  clientBuild?: number;
  compatibilityProfile?: string;
};

type AssemblyLayoutState = {
  templateTypeID: number;
  modules?: unknown[];
  interiorPlacements?: unknown[];
  hardpoints?: unknown[];
};

export function getAuthoredSmartAssemblyLayout(assemblyTypeID: number, profile: LayoutProfile = {}) {
  const config = require("../../config");
  const build = Number(profile.clientBuild ?? config.clientBuild);
  const compatibilityProfile = profile.compatibilityProfile ?? config.clientCompatibilityProfile;
  if (build !== catalog.build || compatibilityProfile !== catalog.compatibilityProfile ||
      !Number.isSafeInteger(assemblyTypeID)) {
    return null;
  }
  const layout = assemblyTypeID === MINI_PRINTER_TYPE_ID ? miniPrinterLayout : mappedLayouts.get(assemblyTypeID);
  if (!layout) return null;
  return {
    ...structuredClone(layout),
    version: catalog.version,
    build,
  };
}

export function validateAuthoredSmartAssemblyLayout(state: AssemblyLayoutState, profile: LayoutProfile = {}) {
  const layout = getAuthoredSmartAssemblyLayout(state?.templateTypeID, profile);
  return validateCreationLayout(state, layout?.template, {
    clientBuild: catalog.build,
    compatibilityProfile: catalog.compatibilityProfile,
    // Keep ship templates, modules and locators outside the assembly allowlist.
    getTemplate: () => null,
    getPart: (graphicID: number) => layout?.parts[graphicID] ?? null,
    getModule: (typeID: number) => layout?.modules[typeID] ?? null,
    getHardpointType: () => null,
  });
}
