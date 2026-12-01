import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path = require("node:path");
import { EXOTRONIC_PROCESSOR_3712181 } from "./exotronicProcessor3712181";
import { HEAVY_CREATION_MODULES_3712181 } from "./heavyCreationModules3712181";
import { NETWORK_NODE_TYPE_ID } from "./networkNodeEnergyConfig";
import { OPTIONAL_INPUT_UPGRADE_3712181 } from "./optionalInputUpgrade3712181";

const { validateCreationLayout } = require("./creationLayoutValidation");

const catalogText = readFileSync(path.join(__dirname, "data/smartAssemblyLayouts3712181.json"), "utf8")
  .replace(/\r\n/g, "\n");
const catalog = JSON.parse(catalogText);
// The original fitting contract and its preset fingerprint survive a model-only mapping.
const fingerprint = createHash("sha256").update(catalogText, "utf8").digest("hex");
const MINI_PRINTER_TYPE_ID = 87119;
const ROOT_PART_ID = 0;
export const STRUCTURAL_BRACE_TYPE_ID = 95759;
export const SMART_ASSEMBLY_MOBILITY_PILOT_TYPE_ID = 87566;
export const SMART_ASSEMBLY_MOBILITY_GENERATOR_TYPE_ID = 95318;
export const SMART_ASSEMBLY_MOBILITY_ENGINE_TYPE_ID = 95320;
export const SMART_ASSEMBLY_MOBILITY_FUEL_BAY_TYPE_ID = 95324;
export const SMART_ASSEMBLY_MOBILITY_THRUSTER_TYPE_ID = 95326;
export const SMART_ASSEMBLY_MOBILITY_BOOSTER_LOCATOR_SET = "boosters";
const MOBILITY_BOOSTER_COUNT = 6;

// 3712181 Creation module occupancy and the matching item graphics.
const printer = {
  graphic_id: 35855, online_effect_id: 16,
  occupancy: { length: 6, width: 4, height: 3 }, placement: { must_be_in_root: ROOT_PART_ID },
};
const refinery = {
  graphic_id: 35857, online_effect_id: 16,
  occupancy: { length: 5, width: 2, height: 4 }, placement: { must_be_in_root: ROOT_PART_ID },
};
const powerGenerator = {
  graphic_id: 35854, online_effect_id: 16, capability: "power_generation",
  occupancy: { length: 2, width: 2, height: 3 }, placement: { must_be_in_root: ROOT_PART_ID },
};
const emergencyPrinter = catalog.layouts[MINI_PRINTER_TYPE_ID].modules[95302];
const emergencyProcessor = {
  graphic_id: 35853, online_effect_id: 16,
  occupancy: { length: 3, width: 3, height: 3 }, placement: { must_be_in_root: ROOT_PART_ID },
};
const WAVE_TWO_HOSTS = [
  { typeID: 88067, graphicID: 28049, moduleTypeID: 97517, module: printer },
  { typeID: 87120, graphicID: 28048, moduleTypeID: 97517, module: printer },
  { typeID: 88063, graphicID: 28052, moduleTypeID: 97518, module: refinery },
  { typeID: 88064, graphicID: 28051, moduleTypeID: 97518, module: refinery },
  { typeID: SMART_ASSEMBLY_MOBILITY_PILOT_TYPE_ID, graphicID: 27959, moduleTypeID: 95302, module: emergencyPrinter },
  { typeID: 90184, graphicID: 28941, moduleTypeID: 95302, module: emergencyPrinter },
];
const WAVE_THREE_HOSTS = [
  { typeID: 88082, graphicID: 27959 },
  { typeID: 88083, graphicID: 28063 },
  { typeID: 77917, graphicID: 26307 },
  { typeID: 87160, graphicID: 28046 },
  { typeID: 91871, graphicID: 29353 },
  { typeID: NETWORK_NODE_TYPE_ID, graphicID: 28034 },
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

const WAVE_SIX_HOSTS = [
  { typeID: 87161, graphicID: 28053, moduleTypeID: 95486, module: emergencyProcessor },
  { typeID: 87162, graphicID: 28050, moduleTypeID: 95302, module: emergencyPrinter },
  ...[
    { typeID: 88068, graphicID: 28033 },
    { typeID: 88069, graphicID: 28056 },
    { typeID: 88070, graphicID: 28055 },
    { typeID: 88071, graphicID: 28054 },
    { typeID: 88093, graphicID: 28045 },
    { typeID: 88094, graphicID: 28044 },
    { typeID: 91978, graphicID: 29354 },
  ].map(host => ({ ...host, moduleTypeID: STRUCTURAL_BRACE_TYPE_ID, module: structuralBrace })),
];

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

function addFieldStorageMobilityLayout(layout) {
  const overlay = readMeshMapping("fieldStorageMobility3712181.json");
  const typeID = SMART_ASSEMBLY_MOBILITY_PILOT_TYPE_ID;
  const graphicID = layout.template.parts[ROOT_PART_ID].type_id;
  const part = layout.parts[graphicID];
  const mapped = meshPart(overlay, typeID, graphicID);
  const boosters = overlay?.hardpoints?.[SMART_ASSEMBLY_MOBILITY_BOOSTER_LOCATOR_SET];
  if (!mapped || overlay.source?.mesh_sha256 !== part.preview_model?.mesh_sha256 ||
      mapped.cell_origin.some((value, axis) => value !== part.cell_origin[axis]) ||
      !Array.isArray(boosters) || boosters.length !== MOBILITY_BOOSTER_COUNT ||
      !boosters.every(locator => Array.isArray(locator?.position) && locator.position.length === 3 &&
        locator.position.every(Number.isFinite) && Array.isArray(locator.rotation) &&
        locator.rotation.length === 4 && locator.rotation.every(Number.isFinite) &&
        Math.abs(Math.hypot(...locator.rotation) - 1) < 1e-6) ||
      new Set(boosters.map(locator => locator.position.join(","))).size !== boosters.length) return layout;
  const cells = new Set(mapped.cells.map(cellKey));
  if (!part.cells.every(cell => cells.has(cellKey(cell)))) return layout;

  const mobilityModules = {
    [SMART_ASSEMBLY_MOBILITY_GENERATOR_TYPE_ID]: powerGenerator,
    [SMART_ASSEMBLY_MOBILITY_ENGINE_TYPE_ID]: {
      graphic_id: 35856, online_effect_id: 16, capability: "propulsion",
      occupancy: { length: 5, width: 3, height: 2 },
      placement: { must_be_in_root: ROOT_PART_ID, hardpoints: Array(MOBILITY_BOOSTER_COUNT).fill("booster") },
    },
    [SMART_ASSEMBLY_MOBILITY_FUEL_BAY_TYPE_ID]: {
      graphic_id: 35844, capability: "fuel_storage",
      occupancy: { length: 2, width: 5, height: 2 }, placement: { must_be_in_root: ROOT_PART_ID },
    },
    [SMART_ASSEMBLY_MOBILITY_THRUSTER_TYPE_ID]: {
      graphic_id: 35709,
      occupancy: { length: 1, width: 1, height: 1 }, placement: { compatible_hardpoints: ["booster"] },
    },
  };
  const restrictions = layout.template.restrictions;
  // The original part and every legal cell stay compatible with existing presets.
  return {
    ...layout,
    mobility: true,
    template: {
      ...layout.template,
      restrictions: {
        ...restrictions,
        by_type: {
          ...restrictions.by_type,
          [SMART_ASSEMBLY_MOBILITY_GENERATOR_TYPE_ID]: { max: 1 },
          [SMART_ASSEMBLY_MOBILITY_ENGINE_TYPE_ID]: { max: 1 },
          [SMART_ASSEMBLY_MOBILITY_FUEL_BAY_TYPE_ID]: { max: 1 },
          [SMART_ASSEMBLY_MOBILITY_THRUSTER_TYPE_ID]: { max: MOBILITY_BOOSTER_COUNT },
        },
      },
    },
    parts: { ...layout.parts, [graphicID]: { ...part, cells: mapped.cells, hardpoints: { boosters } } },
    modules: { ...layout.modules, ...mobilityModules },
    hardpointTypes: { booster: { locator_set: SMART_ASSEMBLY_MOBILITY_BOOSTER_LOCATOR_SET } },
  };
}

const miniPrinterLayout = { ...loadMiniPrinterMeshLayout(), fingerprint };
const publishedLayouts = new Map([
  ...loadMappedLayouts("wave2AssemblyMeshes3712181.json", WAVE_TWO_HOSTS),
  ...loadMappedLayouts("wave3AssemblyMeshes3712181.json", WAVE_THREE_HOSTS),
  ...loadMappedLayouts("wave4AssemblyMeshes3712181.json", WAVE_FOUR_HOSTS),
  ...loadMappedLayouts("wave5AssemblyMeshes3712181.json", WAVE_FIVE_HOSTS),
]);
const unpublishedLayouts = loadMappedLayouts("wave6AssemblyMeshes3712181.json", WAVE_SIX_HOSTS);
const fieldStorageLayout = publishedLayouts.get(SMART_ASSEMBLY_MOBILITY_PILOT_TYPE_ID);
if (fieldStorageLayout) {
  publishedLayouts.set(SMART_ASSEMBLY_MOBILITY_PILOT_TYPE_ID, addFieldStorageMobilityLayout(fieldStorageLayout));
}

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
  if ((build !== catalog.build && build !== 3767371) || compatibilityProfile !== catalog.compatibilityProfile ||
      !Number.isSafeInteger(assemblyTypeID)) {
    return null;
  }
  const layout = assemblyTypeID === MINI_PRINTER_TYPE_ID ? miniPrinterLayout :
    publishedLayouts.get(assemblyTypeID) ?? unpublishedLayouts.get(assemblyTypeID);
  if (!layout) return null;
  const fitting = structuredClone(layout);
  if (assemblyTypeID === NETWORK_NODE_TYPE_ID) {
    // The mapped Wave 3 cells and released fingerprint stay valid for existing presets.
    // Recognize installed providers even when new pilot installations are disabled.
    const { typeID, graphicID, occupancy } = EXOTRONIC_PROCESSOR_3712181;
    fitting.modules[SMART_ASSEMBLY_MOBILITY_GENERATOR_TYPE_ID] = structuredClone(powerGenerator);
    fitting.modules[typeID] = {
      graphic_id: graphicID, occupancy: { ...occupancy }, placement: { must_be_in_root: ROOT_PART_ID },
    };
    for (const providerTypeID of [SMART_ASSEMBLY_MOBILITY_GENERATOR_TYPE_ID, typeID]) {
      fitting.template.restrictions.by_type[providerTypeID] = { max: 1 };
    }
  }
  if (!unpublishedLayouts.has(assemblyTypeID) &&
      [95302, 97517, 97518].some(typeID => Object.hasOwn(fitting.modules, typeID))) {
    const { typeID, graphicID, occupancy } = OPTIONAL_INPUT_UPGRADE_3712181;
    fitting.modules[typeID] = {
      graphic_id: graphicID, online_effect_id: 16, occupancy, placement: { must_be_in_root: ROOT_PART_ID },
    };
  }
  return {
    ...fitting,
    version: catalog.version,
    build,
  };
}

export function isSmartNetworkNodePilotProvider(assemblyTypeID: number, moduleTypeID: number) {
  return assemblyTypeID === NETWORK_NODE_TYPE_ID &&
    (moduleTypeID === SMART_ASSEMBLY_MOBILITY_GENERATOR_TYPE_ID || moduleTypeID === EXOTRONIC_PROCESSOR_3712181.typeID);
}

export function getPlayerSmartAssemblyLayout(assemblyTypeID: number) {
  // The published fitting roster stays independent of the deployment catalog.
  if (assemblyTypeID !== MINI_PRINTER_TYPE_ID && !publishedLayouts.has(assemblyTypeID)) return null;
  return getAuthoredSmartAssemblyLayout(assemblyTypeID);
}

export function supportsSmartAssemblyMobilityFitting(assemblyTypeID: number) {
  return assemblyTypeID === SMART_ASSEMBLY_MOBILITY_PILOT_TYPE_ID &&
    getPlayerSmartAssemblyLayout(assemblyTypeID)?.mobility === true;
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
    getHardpointType: (type: string) => layout?.hardpointTypes?.[type] ?? null,
  });
}
