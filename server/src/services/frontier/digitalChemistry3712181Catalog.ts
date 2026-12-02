import { getLocalShipyardBlueprintIDs, getLocalShipyardRecipeDefinition,
  LOCAL_SHIPYARD_FACILITY_TYPE_IDS, LOCAL_SHIPYARD_RECIPE_LABELS } from "./localShipyard3712181";
import { HEAVY_CREATION_MODULES_3712181 } from "./heavyCreationModules3712181";
import { loadNebulaRecipeOverlay, NEBULA_PRINTER_STAGE_CATALYTIC_DUST,
  nebulaRecipeFacilityTypeIDs } from "./nebulaRecipeOverlay3712181";

const retailCatalog = require("./data/chemistry3712181.json");
const historicalIndustry = require("./industryStaticData.json");

// These local recipes retain the historical blueprint IDs. The retail export
// is also used as the reference for client-authored Chemistry recipe parity.
const convertedBlueprints: Record<string, Record<string, { name: string; nameID: number }>> =
  require("./data/legacyChemistryBlueprints3712181.json");
const fieldModuleTypes: Record<string, number> = require("./data/fieldChemistryEquivalentFacilities3712181.json");
const fittedLegacyFacilityTypes: Record<string, number> = {
  ...require("./data/fittedChemistryLegacyFacilities3712181.json"),
  ...Object.fromEntries(HEAVY_CREATION_MODULES_3712181.map(({ typeID, assemblyTypeID }) => [typeID, assemblyTypeID])),
};
const FIELD_REFINERY_TYPE_ID = 87161;
const FIELD_PRINTER_TYPE_ID = 87162;

type BlueprintSlot = { typeID: number; quantity: number };
type BlueprintSource = { runTime: number; primaryTypeID: number; inputs: BlueprintSlot[]; outputs: BlueprintSlot[] };
type BlueprintLimits = { maxInputRuns: number; maxOutputRuns: number };
type RecipeLabel = { name: string; nameID: number | null };
type LocalManufacturingRecipe = {
  recipeID: number;
  name: string;
  duration: number;
  maxMultiplier: number;
  inputs: BlueprintSlot[];
  outputs: [BlueprintSlot];
};
const processorRecipe: LocalManufacturingRecipe & { facilityTypeID: number } =
  require("./data/exotronicProcessorRecipe3712181.json");
const optionalInputUpgradeRecipe: LocalManufacturingRecipe & { facilityTypeIDs: number[] } =
  require("./data/optionalInputUpgradeRecipe3712181.json");
const legacyShipyardRecipes3767371: Array<LocalManufacturingRecipe & { facilityTypeIDs: number[] }> =
  require("./data/legacyShipyardRecipes3767371.json");

function recipeSlots(items: BlueprintSlot[]) {
  return items.map(({ typeID, quantity }, index) => ({ index, typeID, quantity }));
}

function fixedOutputTransforms(catalog, outputs: ReturnType<typeof recipeSlots>) {
  return outputs.flatMap(({ index, typeID }) =>
    Object.keys(catalog.propertyRanges[typeID] || {}).map(key => {
      const fixedValue = catalog.defaultProperties[typeID]?.[key];
      if (!Number.isFinite(fixedValue)) {
        throw new Error(`Missing default Chemistry property ${key} for type ${typeID}`);
      }
      return { outputIndex: index, propertyID: Number(key), op: "fixed", fixedValue };
    }),
  );
}

function legacyRecipeType(recipeID: number, source: BlueprintSource) {
  // These shared recipes keep the category already used by the Field catalog.
  if (Object.hasOwn(convertedBlueprints[FIELD_REFINERY_TYPE_ID], recipeID)) return "reprocessing";
  if (Object.hasOwn(convertedBlueprints[FIELD_PRINTER_TYPE_ID], recipeID)) return "manufacturing";
  const primary = source.primaryTypeID;
  return source.inputs.some(slot => slot.typeID === primary) && !source.outputs.some(slot => slot.typeID === primary)
    ? "reprocessing" : "manufacturing";
}

export function composeLocalChemistryCatalog(baseCatalog) {
  const recipes = [...baseCatalog.recipes];
  const retailRecipeIDs = new Set(recipes.map(recipe => recipe.recipe_id));
  const facilities = Object.fromEntries(Object.entries<Record<number, number>>(baseCatalog.facilities)
    .map(([typeID, assignments]) => [typeID, { ...assignments }]));
  for (const { typeID } of HEAVY_CREATION_MODULES_3712181) facilities[typeID] = {};
  const localSources = new Map<number, BlueprintSource>();
  const neotypeIDs = new Set<number>(baseCatalog.types.filter(type => type.quantityKind != null).map(type => type.typeID));
  const plainConvertedInputs = new Set<number>();

  function addAssignment(facilityTypeID: number, recipeID: number, label: RecipeLabel,
    source: BlueprintSource, limits: BlueprintLimits) {
    const previous = localSources.get(recipeID);
    if (!source || !limits || !label || retailRecipeIDs.has(recipeID) || (previous && previous !== source)) {
      throw new Error(`Invalid converted Chemistry blueprint ${recipeID} for facility ${facilityTypeID}`);
    }

    // A recipe ID has one definition. Each eligible facility sets its own cap.
    if (!previous) {
      const outputs = recipeSlots(source.outputs);
      recipes.push({
        recipe_id: recipeID,
        ...label,
        recipeType: legacyRecipeType(recipeID, source),
        duration: source.runTime,
        inputs: recipeSlots(source.inputs),
        outputs,
        inputTraits: [],
        // The historical output had standard stats. Preserve the target
        // defaults for neotypes such as the Crude Extractor.
        transforms: fixedOutputTransforms(baseCatalog, outputs),
        sources: [],
        breakpoints: [],
        yieldSources: [],
        yieldBreakpoints: [],
      });
      localSources.set(recipeID, source);
      for (const { typeID } of source.inputs) {
        if (!neotypeIDs.has(typeID)) plainConvertedInputs.add(typeID);
      }
    }
    // Chemistry has one batch cap. Keep it within both historical limits.
    (facilities[facilityTypeID] ??= {})[recipeID] = Math.min(limits.maxInputRuns, limits.maxOutputRuns);
  }

  for (const [facility, recipesByID] of Object.entries(convertedBlueprints)) {
    const facilityTypeID = Number(facility);
    for (const [id, label] of Object.entries(recipesByID)) {
      const recipeID = Number(id);
      const limits = historicalIndustry.facilities[facilityTypeID]?.blueprints.find(row => row.blueprintID === recipeID);
      addAssignment(facilityTypeID, recipeID, label, historicalIndustry.blueprints[recipeID], limits);
    }
  }

  // Field assemblies offer the full Emergency module catalogs and retain
  // their own historical limits for recipes assigned to both types.
  for (const [facility, moduleTypeID] of Object.entries(fieldModuleTypes)) {
    const field = facilities[facility];
    const module = facilities[moduleTypeID];
    if (!field || !module) {
      throw new Error(`Invalid Chemistry facility equivalent ${moduleTypeID} for facility ${facility}`);
    }
    facilities[facility] = { ...module, ...field };
  }

  // Each fitted module inherits its deployed counterpart's historical assignments.
  // Authored Chemistry assignments stay on their original facility types.
  for (const [moduleTypeID, facilityTypeID] of Object.entries(fittedLegacyFacilityTypes)) {
    const target = facilities[moduleTypeID];
    const source = facilities[facilityTypeID];
    const historicalRecipes = convertedBlueprints[facilityTypeID];
    if (!target || !source || !historicalRecipes) {
      throw new Error(`Invalid legacy recipe source ${facilityTypeID} for fitted module ${moduleTypeID}`);
    }
    for (const recipeID of Object.keys(historicalRecipes).map(Number)) {
      if (!Object.hasOwn(source, recipeID) || Object.hasOwn(target, recipeID)) {
        throw new Error(`Invalid historical Chemistry recipe ${recipeID} for fitted module ${moduleTypeID}`);
      }
      target[recipeID] = source[recipeID];
    }
  }

  for (const facilityTypeID of LOCAL_SHIPYARD_FACILITY_TYPE_IDS) {
    for (const recipeID of getLocalShipyardBlueprintIDs(facilityTypeID)) {
      const blueprint = getLocalShipyardRecipeDefinition(facilityTypeID, recipeID, baseCatalog.build);
      addAssignment(facilityTypeID, recipeID, LOCAL_SHIPYARD_RECIPE_LABELS[recipeID], blueprint?.source, blueprint?.configuration);
    }
  }

  function addLocalManufacturingRecipe(recipe: LocalManufacturingRecipe, facilityTypeIDs: readonly number[]) {
    const { recipeID, name, duration, maxMultiplier, inputs, outputs } = recipe;
    if (localSources.has(recipeID) || Object.hasOwn(historicalIndustry.blueprints, recipeID)) {
      throw new Error(`Duplicate local Chemistry recipe ${recipeID}`);
    }
    const source = { runTime: duration, primaryTypeID: outputs[0].typeID, inputs, outputs };
    const limits = { maxInputRuns: maxMultiplier, maxOutputRuns: maxMultiplier };
    for (const facilityTypeID of facilityTypeIDs) {
      if (!Object.hasOwn(facilities, facilityTypeID)) {
        throw new Error(`Invalid local Chemistry facility ${facilityTypeID} for recipe ${recipeID}`);
      }
      addAssignment(facilityTypeID, recipeID, { name, nameID: null }, source, limits);
    }
  }
  addLocalManufacturingRecipe(processorRecipe, [processorRecipe.facilityTypeID]);
  addLocalManufacturingRecipe(optionalInputUpgradeRecipe, optionalInputUpgradeRecipe.facilityTypeIDs);
  if (baseCatalog.build === 3767371) {
    for (const recipe of legacyShipyardRecipes3767371) {
      addLocalManufacturingRecipe(recipe, recipe.facilityTypeIDs);
    }
  }

  const catalog = { ...baseCatalog, recipes, facilities };
  const reservedRecipeIDs = new Set<number>([
    ...recipes.map(recipe => recipe.recipe_id), ...Object.keys(historicalIndustry.blueprints).map(Number),
  ]);
  const nebulaRecipes = loadNebulaRecipeOverlay(reservedRecipeIDs, neotypeIDs, facilities, baseCatalog.build);
  for (const recipe of nebulaRecipes) {
    recipes.push({
      recipe_id: recipe.recipeID, name: recipe.name, nameID: recipe.nameID, recipeType: "manufacturing",
      duration: recipe.duration, inputs: recipeSlots(recipe.inputs), outputs: recipeSlots(recipe.outputs),
      inputTraits: recipe.inputTraits ?? [], transforms: recipe.transforms ?? [],
      sources: [], breakpoints: [], yieldSources: [], yieldBreakpoints: [],
    });
    for (const facilityTypeID of nebulaRecipeFacilityTypeIDs(recipe)) {
      facilities[facilityTypeID][recipe.recipeID] = recipe.maxMultiplier;
    }
    for (const { typeID } of recipe.inputs) {
      if (!neotypeIDs.has(typeID)) plainConvertedInputs.add(typeID);
    }
  }

  const { recipeID, facilityTypeID } = NEBULA_PRINTER_STAGE_CATALYTIC_DUST;
  if (baseCatalog.build === 3712181 && facilities[facilityTypeID] && nebulaRecipes.some(recipe => recipe.recipeID === recipeID) &&
      !Object.hasOwn(facilities[facilityTypeID], recipeID)) {
    catalog.paidRecipeRecovery = { [facilityTypeID]: [recipeID] };
  }
  return { catalog, plainConvertedInputs };
}

const composed = composeLocalChemistryCatalog(retailCatalog);
export const chemistry3712181Catalog = composed.catalog;
export const plainConvertedInputs: ReadonlySet<number> = composed.plainConvertedInputs;
