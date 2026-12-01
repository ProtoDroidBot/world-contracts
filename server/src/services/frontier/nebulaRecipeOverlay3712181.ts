import { createHash } from "node:crypto";
import { readFileSync, realpathSync } from "node:fs";
import path from "node:path";
import { isDeepStrictEqual } from "node:util";

const SOURCE_BUILD = 2703993;
const DONOR_TARGET_BUILD = 3712181;
const STILLNESS_TARGET_BUILD = 3767371;
const OVERLAY_FILE = "nebula-recipe-overlay.json";
const PILOT_FORMAT = "evejs-nebula-3712181-recipe-overlay-v1";
const PRINTER_STAGE_FORMAT = "evejs-nebula-3712181-recipe-overlay-v2";
const REFINERY_STAGE_FORMAT = "evejs-nebula-3712181-recipe-overlay-v3";
const STILLNESS_REFINERY_STAGE_FORMAT = "evejs-nebula-3767371-recipe-overlay-v3";
export const NEBULA_PRINTER_STAGE_CATALYTIC_DUST = { recipeID: 10083899, facilityTypeID: 87120 } as const;

type RecipeSlot = { typeID: number; quantity: number };
type RecipeFacilities = { facilityTypeID: number; facilityTypeIDs?: never } |
  { facilityTypeID?: never; facilityTypeIDs: number[] };
type NebulaRecipe = {
  sourceBlueprintTypeID: number;
  recipeID: number;
  name: string;
  nameID: number;
  maxMultiplier: number;
  duration: number;
  sourceMaxProductionLimit: number;
  inputs: RecipeSlot[];
  outputs: RecipeSlot[];
  inputTraits?: { inputIndex: number; traitID: number }[];
  transforms?: { outputIndex: number; propertyID: number; op: "fixed"; fixedValue: number }[];
} & RecipeFacilities;

const { recipes: stageOneRecipes }: { recipes: NebulaRecipe[] } = require("./data/nebulaStage1Recipes3712181.json");
const [CLAY_PIGEON] = stageOneRecipes;
const printerStageRecipes = stageOneRecipes.map((recipe): NebulaRecipe => {
  if (recipe.recipeID !== NEBULA_PRINTER_STAGE_CATALYTIC_DUST.recipeID) return recipe;
  const { facilityTypeIDs, ...definition } = recipe;
  return { ...definition, facilityTypeID: NEBULA_PRINTER_STAGE_CATALYTIC_DUST.facilityTypeID };
});

const supportedProfiles = new Map<string, { version: number; recipes: NebulaRecipe[] }>([
  [PILOT_FORMAT, { version: 1, recipes: [CLAY_PIGEON] }],
  [PRINTER_STAGE_FORMAT, { version: 2, recipes: printerStageRecipes }],
  [REFINERY_STAGE_FORMAT, { version: 3, recipes: stageOneRecipes }],
]);

const PILOT_TYPES = [
  { typeID: CLAY_PIGEON.facilityTypeID, categoryID: 22 },
  { typeID: CLAY_PIGEON.sourceBlueprintTypeID, categoryID: 9 },
  { typeID: CLAY_PIGEON.inputs[0].typeID, categoryID: 4 },
  { typeID: CLAY_PIGEON.outputs[0].typeID, categoryID: 17 },
];

// The additional recipes use existing Stillness types. Verify the stock
// identities and distinguish neotype material slots from plain stacks.
const ADDITIONAL_STAGE_ONE_TYPES = [
  { typeID: 77818, categoryID: 17, name: "Unstable Fuel" },
  { typeID: 78423, categoryID: 4, name: "Water Ice", neotype: true },
  { typeID: 83891, categoryID: 4, name: "Gravionite", neotype: true },
  { typeID: 83892, categoryID: 4, name: "Luminalis", neotype: true },
  { typeID: 83893, categoryID: 4, name: "Eclipsite", neotype: true },
  { typeID: 83894, categoryID: 4, name: "Radiantium", neotype: true },
  { typeID: 83899, categoryID: 4, name: "Catalytic Dust", neotype: true },
  { typeID: 84210, categoryID: 4, name: "Carbon Weave", neotype: true },
  { typeID: 84805, categoryID: 4, name: "Light Metal Sheets" },
];
const HEAVY_PRINTER = { typeID: NEBULA_PRINTER_STAGE_CATALYTIC_DUST.facilityTypeID, categoryID: 22, name: "Heavy Printer" };
const REFINING_FACILITIES = [
  { typeID: 88063, categoryID: 22, name: "Refinery" },
  { typeID: 97518, categoryID: 7, name: "Refinery", neotype: true },
  { typeID: 88064, categoryID: 22, name: "Heavy Refinery" },
];

export function nebulaRecipeFacilityTypeIDs(recipe: NebulaRecipe): readonly number[] {
  return recipe.facilityTypeIDs ?? [recipe.facilityTypeID];
}

function verifyCatalyticDustDefaults(invalid: (detail: string) => never): void {
  const catalog = require("./data/chemistry3767371.json");
  const { defaultProperties, matchingTraits, quantityKind } = require("./digitalChemistry3712181Plan");
  const recipe = stageOneRecipes.find(row => row.recipeID === NEBULA_PRINTER_STAGE_CATALYTIC_DUST.recipeID);
  for (const { inputIndex, traitID } of recipe.inputTraits) {
    const { typeID } = recipe.inputs[inputIndex];
    if (quantityKind(catalog, typeID) !== "discrete" ||
        !matchingTraits(catalog, typeID, defaultProperties(catalog, typeID)).includes(traitID)) {
      invalid(`target ore ${typeID} lacks the reviewed Catalytic Dust trait`);
    }
  }
  const { typeID } = recipe.outputs[0];
  const defaults = Object.fromEntries(recipe.transforms.map(({ propertyID, fixedValue }) => [propertyID, fixedValue]));
  const ranges = catalog.propertyRanges[typeID];
  if (quantityKind(catalog, typeID) !== "discrete" ||
      !isDeepStrictEqual(defaults, defaultProperties(catalog, typeID)) ||
      Object.keys(defaults).length !== Object.keys(ranges ?? {}).length ||
      Object.entries(defaults).some(([id, value]) => !ranges[id] || value < ranges[id].min || value > ranges[id].max)) {
    invalid("target Catalytic Dust properties differ from the reviewed recipe");
  }
}

export function loadNebulaRecipeOverlay(
  reservedRecipeIDs: ReadonlySet<number>,
  neotypeIDs: ReadonlySet<number>,
  facilities: Readonly<Record<number, unknown>>,
  targetBuild = DONOR_TARGET_BUILD,
): NebulaRecipe[] {
  const target3767371 = targetBuild === STILLNESS_TARGET_BUILD;
  const overlayPath = target3767371 ? process.env.EVEJS_NEBULA_3767371_RECIPE_OVERLAY :
    process.env.EVEJS_NEBULA_3712181_RECIPE_OVERLAY;
  if (!overlayPath) return [];
  function invalid(detail: string): never {
    throw new Error(`Invalid Nebula ${targetBuild} recipe overlay (${detail})`);
  }
  function verifyHash(bytes: Buffer, expected: unknown, label: string): void {
    if (typeof expected !== "string" || createHash("sha256").update(bytes).digest("hex") !== expected) invalid(label);
  }
  const directory = process.env.EVEJS_GAMESTORE_DATA_DIR;
  if (!directory) invalid("an explicit candidate game store is required");
  const candidateData = realpathSync(directory);
  const candidateRoot = path.dirname(candidateData);
  const candidateOverlay = path.join(candidateRoot, OVERLAY_FILE);
  if (path.basename(candidateData) !== "data" || realpathSync(overlayPath) !== candidateOverlay) {
    invalid("overlay must belong to the configured candidate game store");
  }

  const config = require("../../config");
  if (config.clientCompatibilityProfile !== "frontier" || Number(config.clientBuild) !== targetBuild) {
    invalid(`requires the Frontier ${targetBuild} profile`);
  }
  const overlay = JSON.parse(readFileSync(candidateOverlay, "utf8"));
  const profile = target3767371
    ? (overlay?.format === STILLNESS_REFINERY_STAGE_FORMAT ? { version: 3, recipes: stageOneRecipes } : undefined)
    : supportedProfiles.get(overlay?.format);
  if (!profile || overlay.sourceBuild !== SOURCE_BUILD || overlay.targetBuild !== targetBuild ||
      !isDeepStrictEqual(overlay.recipes, profile.recipes)) {
    invalid(target3767371 || profile?.version > 1 ? "recipe is outside reviewed Stage 1" : "recipe is outside the reviewed pilot");
  }
  for (const recipe of profile.recipes) {
    const facilityIDs = nebulaRecipeFacilityTypeIDs(recipe);
    const missing = facilityIDs.find(facilityTypeID => !Object.hasOwn(facilities, facilityTypeID));
    if (reservedRecipeIDs.has(recipe.recipeID) || missing !== undefined) {
      invalid(`recipe ${recipe.recipeID} or facility ${missing ?? facilityIDs[0]} conflicts with the target catalog`);
    }
  }

  const manifestBytes = readFileSync(path.join(candidateRoot, "manifest.json"));
  verifyHash(manifestBytes, overlay.storeManifestSHA256, "game store manifest fingerprint");
  const manifest = JSON.parse(manifestBytes.toString("utf8"));
  const content = manifest?.nebulaContent;
  if (manifest?.build !== targetBuild || manifest.profile !== "frontier" ||
      content?.candidate !== true || content.sourceBuild !== SOURCE_BUILD ||
      content.targetBuild !== targetBuild || typeof manifest.outputDataDir !== "string" ||
      realpathSync(manifest.outputDataDir) !== candidateData) invalid("game store candidate identity");
  if (profile.version > 1 && content.recipeOverlayVersion !== profile.version) {
    invalid("requires the matching Stage 1 candidate store version");
  }
  if (target3767371) {
    const recipeIDs = profile.recipes.map(recipe => recipe.recipeID);
    if (!Array.isArray(content.recipeIDsAdded) || content.recipeIDsAdded.length !== recipeIDs.length ||
        !recipeIDs.every(id => content.recipeIDsAdded.includes(id)) ||
        !isDeepStrictEqual(content.itemTypesAdded, [CLAY_PIGEON.sourceBlueprintTypeID]) ||
        !isDeepStrictEqual(content.assetPayloadsAdded, []) ||
        content.voxelMining !== undefined ||
        manifest.dataFiles?.["itemTypes/data.json"]?.sha256 !== overlay.itemTypesSHA256) {
      invalid("unexpected Stage 1 store receipt");
    }
    verifyHash(readFileSync(path.join(candidateRoot, "nebula-item-evidence.json")), content.itemEvidence?.sha256,
      "item evidence fingerprint");
    verifyCatalyticDustDefaults(invalid);
  }

  const itemTypeBytes = readFileSync(path.join(candidateData, "itemTypes", "data.json"));
  verifyHash(itemTypeBytes, overlay.itemTypesSHA256, "item type fingerprint");
  const items = JSON.parse(itemTypeBytes.toString("utf8"));
  if (items?.source?.buildNumber !== targetBuild || !Array.isArray(items.types)) invalid("candidate item types");
  const requiredTypes: { typeID: number; categoryID: number; name?: string; neotype?: boolean }[] = [...PILOT_TYPES];
  if (profile.version > 1) requiredTypes.push(...ADDITIONAL_STAGE_ONE_TYPES);
  if (profile.version === 2) requiredTypes.push(HEAVY_PRINTER);
  if (profile.version === 3) requiredTypes.push(...REFINING_FACILITIES);
  for (const { typeID, categoryID, name, neotype = false } of requiredTypes) {
    const matches = items.types.filter(item => item.typeID === typeID);
    if (matches.length !== 1 || matches[0].categoryID !== categoryID || (name && matches[0].name !== name) ||
        neotypeIDs.has(typeID) !== neotype) {
      invalid(`missing or incompatible type ${typeID}`);
    }
  }
  return profile.recipes;
}
