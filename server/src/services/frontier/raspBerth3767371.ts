import { getLocalShipyardRecipeDefinition } from "./localShipyard3712181";

const definition = require("./data/raspBerth3767371.json");

export const RASP_BERTH_BUILD = definition.build as number;
export const RASP_BERTH_TYPE_ID = definition.facilityTypeID as number;
export const RASP_BERTH_RECIPE_ID = definition.recipeID as number;

export function isRaspBerth3767371Profile(config = require("../../config")): boolean {
  return config.clientCompatibilityProfile === "frontier" && Number(config.clientBuild) === RASP_BERTH_BUILD;
}

const { source, configuration } = getLocalShipyardRecipeDefinition(
  RASP_BERTH_TYPE_ID, RASP_BERTH_RECIPE_ID, RASP_BERTH_BUILD,
);
const slots = (items: Array<{ typeID: number; quantity: number }>) =>
  items.map(({ typeID, quantity }, index) => ({ index, typeID, quantity }));

export const raspBerth3767371Catalog = {
  build: RASP_BERTH_BUILD,
  recipes: [{
    recipe_id: RASP_BERTH_RECIPE_ID,
    recipeType: "manufacturing",
    name: definition.name,
    nameID: definition.nameID,
    duration: source.runTime,
    inputs: slots(source.inputs),
    outputs: slots(source.outputs),
    inputTraits: [],
    transforms: [],
    sources: [],
    breakpoints: [],
    yieldSources: [],
    yieldBreakpoints: [],
  }],
  facilities: {
    [RASP_BERTH_TYPE_ID]: { [RASP_BERTH_RECIPE_ID]: configuration.maxInputRuns },
  },
  types: definition.types as Array<{ typeID: number; quantityKind: "discrete" }>,
  defaultProperties: definition.defaultProperties,
  propertyRanges: definition.propertyRanges,
};
