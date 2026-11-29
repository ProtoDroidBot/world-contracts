import { getLocalShipyardBlueprintIDs, getLocalShipyardRecipeDefinition,
  LOCAL_SHIPYARD_FACILITY_TYPE_IDS, LOCAL_SHIPYARD_RECIPE_LABELS } from "./localShipyard3712181";

const retailCatalog = require("./data/chemistry3712181.json");
const historicalIndustry = require("./industryStaticData.json");

// These local recipes retain the historical blueprint IDs. The retail export
// is also used as the reference for client-authored Chemistry recipe parity.
const convertedBlueprints: Record<string, Record<string, { name: string; nameID: number }>> =
  require("./data/legacyChemistryBlueprints3712181.json");

type BlueprintSlot = { typeID: number; quantity: number };
type BlueprintSource = { runTime: number; inputs: BlueprintSlot[]; outputs: BlueprintSlot[] };
type BlueprintLimits = { maxInputRuns: number; maxOutputRuns: number };
type RecipeLabel = { name: string; nameID: number };

function recipeSlots(items: BlueprintSlot[]) {
  return items.map(({ typeID, quantity }, index) => ({ index, typeID, quantity }));
}

function fixedOutputTransforms(outputs: ReturnType<typeof recipeSlots>) {
  return outputs.flatMap(({ index, typeID }) =>
    Object.keys(retailCatalog.propertyRanges[typeID] || {}).map(key => {
      const fixedValue = retailCatalog.defaultProperties[typeID]?.[key];
      if (!Number.isFinite(fixedValue)) {
        throw new Error(`Missing default Chemistry property ${key} for type ${typeID}`);
      }
      return { outputIndex: index, propertyID: Number(key), op: "fixed", fixedValue };
    }),
  );
}

function composeCatalog() {
  const recipes = [...retailCatalog.recipes];
  const retailRecipeIDs = new Set(recipes.map(recipe => recipe.recipe_id));
  const facilities = { ...retailCatalog.facilities };
  const localSources = new Map<number, BlueprintSource>();
  const neotypeIDs = new Set(retailCatalog.types.filter(type => type.quantityKind != null).map(type => type.typeID));
  const plainShipyardInputs = new Set<number>();

  function addAssignment(facilityTypeID: number, recipeID: number, label: RecipeLabel,
    source: BlueprintSource, limits: BlueprintLimits) {
    const previous = localSources.get(recipeID);
    if (!source || !limits || !label || retailRecipeIDs.has(recipeID) || (previous && previous !== source)) {
      throw new Error(`Invalid converted Chemistry blueprint ${recipeID} for facility ${facilityTypeID}`);
    }

    // MAUL shares one recipe definition across Berth and Heavy Berth.
    if (!previous) {
      const outputs = recipeSlots(source.outputs);
      recipes.push({
        recipe_id: recipeID,
        ...label,
        recipeType: "manufacturing",
        duration: source.runTime,
        inputs: recipeSlots(source.inputs),
        outputs,
        inputTraits: [],
        // The historical output had standard stats. Preserve the target
        // defaults for neotypes such as the Crude Extractor.
        transforms: fixedOutputTransforms(outputs),
        sources: [],
        breakpoints: [],
        yieldSources: [],
        yieldBreakpoints: [],
      });
      localSources.set(recipeID, source);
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

  for (const facilityTypeID of LOCAL_SHIPYARD_FACILITY_TYPE_IDS) {
    for (const recipeID of getLocalShipyardBlueprintIDs(facilityTypeID)) {
      const blueprint = getLocalShipyardRecipeDefinition(facilityTypeID, recipeID);
      addAssignment(facilityTypeID, recipeID, LOCAL_SHIPYARD_RECIPE_LABELS[recipeID], blueprint?.source, blueprint?.configuration);
      for (const { typeID } of blueprint.source.inputs) {
        if (!neotypeIDs.has(typeID)) plainShipyardInputs.add(typeID);
      }
    }
  }

  return { catalog: { ...retailCatalog, recipes, facilities }, plainShipyardInputs };
}

const composed = composeCatalog();
export const chemistry3712181Catalog = composed.catalog;
export const plainShipyardInputs: ReadonlySet<number> = composed.plainShipyardInputs;
