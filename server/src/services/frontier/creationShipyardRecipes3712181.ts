const { getAuthoredCreationShipBuildRecipe } = require("./creationShipBuildRecipes3693609");

const LOCAL_BLUEPRINT_ID_OFFSET = 10_000_000;
const THUNDERDOME_COST = Object.freeze({ 98214: 360, 98376: 13, 98210: 78, 98381: 3, 98176: 6 });

const RECIPES_BY_HULL_TYPE_ID: Readonly<Record<number, {
  runTime: number;
  localCost?: Readonly<Record<number, number>>;
}>> = Object.freeze({
  97520: { runTime: 60 },
  95276: { runTime: 300 },
  98269: { runTime: 1200 },
  98324: { runTime: 1500 },

  // Creation and Refuge Ship share Reiver's four-part frame. Their emergency
  // production equipment increases the electronics and thermal material cost.
  95968: { runTime: 90, localCost: Object.freeze({ 98214: 45, 98376: 5, 98210: 24, 98381: 1 }) },
  97521: { runTime: 120, localCost: Object.freeze({ 98214: 60, 98376: 6, 98210: 36, 98381: 1, 98176: 2 }) },

  // OLD Refuge Ship uses LAI's 11-part layout and adds production equipment.
  95735: { runTime: 360, localCost: Object.freeze({ 98214: 360, 98376: 14, 98210: 84, 98381: 2, 98176: 6 }) },

  // The arena and race variants share an 11-part LAI-family frame and R50
  // propulsion. The arena variants add a repairer and differ in stock ammo.
  97231: { runTime: 360, localCost: THUNDERDOME_COST },
  97232: { runTime: 360, localCost: THUNDERDOME_COST },
  97233: { runTime: 330, localCost: Object.freeze({ 98214: 330, 98376: 12, 98210: 72, 98381: 3, 98176: 5 }) },

  // RASP has no authored depot. Its 80-part Dataist template shares 11 part
  // types with the 53-part EREV. Use 1.5 times EREV's cost for this local recipe.
  98323: { runTime: 1800, localCost: Object.freeze({ 98214: 1800, 98376: 60, 98210: 360, 98381: 6, 98176: 18 }) },
});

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

export function getCreationShipyardBlueprint(blueprintID: number) {
  const hullTypeID = getCreationShipyardHullTypeID(blueprintID);
  if (hullTypeID === null) return null;
  const recipe = RECIPES_BY_HULL_TYPE_ID[hullTypeID];
  const cost = recipe.localCost ?? getAuthoredCreationShipBuildRecipe(hullTypeID)?.cost;
  if (!cost) return null;
  return {
    configuration: { blueprintID, maxInputRuns: 1, maxOutputRuns: 1 },
    source: {
      inputs: Object.entries<number>(cost).map(([typeID, quantity]) => ({ typeID: Number(typeID), quantity })),
      outputs: [{ typeID: hullTypeID, quantity: 1 }],
      runTime: recipe.runTime,
      primaryTypeID: hullTypeID,
    },
  };
}
