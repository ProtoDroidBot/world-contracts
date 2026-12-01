const { getAuthoredCreationShipBuildRecipe, RASP_HULL_TYPE_ID } = require("./creationShipBuildRecipes3693609");
const rasp = require("./data/raspBerth3767371.json");

const LOCAL_BLUEPRINT_ID_OFFSET = 10_000_000;
const RECIPES_BY_HULL_TYPE_ID: Readonly<Record<number, {
  runTime: number;
  localCost?: Readonly<Record<number, number>>;
}>> = require("./data/localShipyardBlueprints3712181.json").creation;

export const CREATION_SHIPYARD_BLUEPRINT_IDS = Object.freeze(
  Object.keys(RECIPES_BY_HULL_TYPE_ID).map(typeID => LOCAL_BLUEPRINT_ID_OFFSET + Number(typeID)),
);

export function isCreationShipyardHullType(typeID: number): boolean {
  return Object.hasOwn(RECIPES_BY_HULL_TYPE_ID, Number(typeID));
}

export function getCreationShipyardHullTypeID(blueprintID: number): number | null {
  const hullTypeID = blueprintID - LOCAL_BLUEPRINT_ID_OFFSET;
  return isCreationShipyardHullType(hullTypeID) ? hullTypeID : null;
}

export function getCreationShipyardBlueprint(blueprintID: number, clientBuild = 3712181) {
  const hullTypeID = getCreationShipyardHullTypeID(blueprintID);
  if (hullTypeID === null) return null;
  const recipe = RECIPES_BY_HULL_TYPE_ID[hullTypeID];
  const fieldCost = getAuthoredCreationShipBuildRecipe(hullTypeID, clientBuild)?.cost;
  // New 3767371 Berth work uses the corresponding field recipe for the RASP.
  const targetRasp = clientBuild === rasp.build && hullTypeID === RASP_HULL_TYPE_ID;
  const cost = targetRasp ? fieldCost : recipe.localCost ?? fieldCost;
  if (!cost) return null;
  const maxRuns = targetRasp ? rasp.maxMultiplier : 1;
  return {
    configuration: { blueprintID, maxInputRuns: maxRuns, maxOutputRuns: maxRuns },
    source: {
      inputs: Object.entries<number>(cost).map(([typeID, quantity]) => ({ typeID: Number(typeID), quantity })),
      outputs: [{ typeID: hullTypeID, quantity: 1 }],
      runTime: targetRasp ? rasp.duration : recipe.runTime,
      primaryTypeID: hullTypeID,
    },
  };
}
