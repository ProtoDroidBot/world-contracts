import { createHash } from "node:crypto";
import { readFileSync, realpathSync } from "node:fs";
import path from "node:path";
import { isDeepStrictEqual } from "node:util";

const SOURCE_BUILD = 2703993;
const TARGET_BUILD = 3712181;
const OVERLAY_FILE = "nebula-recipe-overlay.json";
const PILOT_FORMAT = "evejs-nebula-3712181-recipe-overlay-v1";
const STAGE_ONE_FORMAT = "evejs-nebula-3712181-recipe-overlay-v2";

type RecipeSlot = { typeID: number; quantity: number };
type NebulaRecipe = {
  sourceBlueprintTypeID: number;
  recipeID: number;
  name: string;
  nameID: number;
  facilityTypeID: number;
  maxMultiplier: number;
  duration: number;
  sourceMaxProductionLimit: number;
  inputs: RecipeSlot[];
  outputs: RecipeSlot[];
  inputTraits?: { inputIndex: number; traitID: number }[];
  transforms?: { outputIndex: number; propertyID: number; op: "fixed"; fixedValue: number }[];
};

const { recipes: stageOneRecipes }: { recipes: NebulaRecipe[] } = require("./data/nebulaStage1Recipes3712181.json");
const [CLAY_PIGEON] = stageOneRecipes;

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
  { typeID: 87120, categoryID: 22, name: "Heavy Printer" },
];

function invalid(detail: string): never {
  throw new Error(`Invalid Nebula 3712181 recipe overlay (${detail})`);
}

function verifyHash(bytes: Buffer, expected: unknown, label: string): void {
  if (typeof expected !== "string" || createHash("sha256").update(bytes).digest("hex") !== expected) {
    invalid(label);
  }
}

export function loadNebulaRecipeOverlay(
  reservedRecipeIDs: ReadonlySet<number>,
  neotypeIDs: ReadonlySet<number>,
  facilities: Readonly<Record<number, unknown>>,
): NebulaRecipe[] {
  const overlayPath = process.env.EVEJS_NEBULA_3712181_RECIPE_OVERLAY;
  if (!overlayPath) return [];
  const directory = process.env.EVEJS_GAMESTORE_DATA_DIR;
  if (!directory) invalid("an explicit candidate game store is required");
  const candidateData = realpathSync(directory);
  const candidateRoot = path.dirname(candidateData);
  const candidateOverlay = path.join(candidateRoot, OVERLAY_FILE);
  if (path.basename(candidateData) !== "data" || realpathSync(overlayPath) !== candidateOverlay) {
    invalid("overlay must belong to the configured candidate game store");
  }

  const config = require("../../config");
  if (config.clientCompatibilityProfile !== "frontier" || Number(config.clientBuild) !== TARGET_BUILD) {
    invalid("requires the Frontier 3712181 profile");
  }
  const overlay = JSON.parse(readFileSync(candidateOverlay, "utf8"));
  const stageOne = overlay?.format === STAGE_ONE_FORMAT;
  const recipes = stageOne ? stageOneRecipes : [CLAY_PIGEON];
  if (overlay?.format !== (stageOne ? STAGE_ONE_FORMAT : PILOT_FORMAT) ||
      overlay.sourceBuild !== SOURCE_BUILD || overlay.targetBuild !== TARGET_BUILD ||
      !isDeepStrictEqual(overlay.recipes, recipes)) invalid(stageOne ? "recipe is outside reviewed Stage 1" : "recipe is outside the reviewed pilot");
  for (const { recipeID, facilityTypeID } of recipes) {
    if (reservedRecipeIDs.has(recipeID) || !Object.hasOwn(facilities, facilityTypeID)) {
      invalid(`recipe ${recipeID} or facility ${facilityTypeID} conflicts with the target catalog`);
    }
  }

  const manifestBytes = readFileSync(path.join(candidateRoot, "manifest.json"));
  verifyHash(manifestBytes, overlay.storeManifestSHA256, "game store manifest fingerprint");
  const manifest = JSON.parse(manifestBytes.toString("utf8"));
  if (manifest?.build !== TARGET_BUILD || manifest.profile !== "frontier" ||
      manifest.nebulaContent?.candidate !== true || manifest.nebulaContent.sourceBuild !== SOURCE_BUILD ||
      manifest.nebulaContent.targetBuild !== TARGET_BUILD || typeof manifest.outputDataDir !== "string" ||
      realpathSync(manifest.outputDataDir) !== candidateData) invalid("game store candidate identity");
  if (stageOne && manifest.nebulaContent.recipeOverlayVersion !== 2) invalid("requires the Stage 1 candidate store");

  const itemTypeBytes = readFileSync(path.join(candidateData, "itemTypes", "data.json"));
  verifyHash(itemTypeBytes, overlay.itemTypesSHA256, "item type fingerprint");
  const items = JSON.parse(itemTypeBytes.toString("utf8"));
  if (items?.source?.buildNumber !== TARGET_BUILD || !Array.isArray(items.types)) invalid("candidate item types");
  const requiredTypes: { typeID: number; categoryID: number; name?: string; neotype?: boolean }[] = stageOne
    ? [...PILOT_TYPES, ...ADDITIONAL_STAGE_ONE_TYPES] : PILOT_TYPES;
  for (const { typeID, categoryID, name, neotype = false } of requiredTypes) {
    const matches = items.types.filter(item => item.typeID === typeID);
    if (matches.length !== 1 || matches[0].categoryID !== categoryID || (name && matches[0].name !== name) ||
        neotypeIDs.has(typeID) !== neotype) {
      invalid(`missing or incompatible type ${typeID}`);
    }
  }
  return recipes;
}
