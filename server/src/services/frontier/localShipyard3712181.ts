const config = require("../../config");
const { CREATION_SHIPYARD_BLUEPRINT_IDS, getCreationShipyardBlueprint } = require("./creationShipyardRecipes3712181");

export const MINI_BERTH_TYPE_ID = 88069;
export const BERTH_TYPE_ID = 88070;
export const HEAVY_BERTH_TYPE_ID = 88071;
export const RUNNER_HULL_TYPE_ID = 84216;
export const RUNNER_BLUEPRINT_ID = 10084216;
export const MAUL_BLUEPRINT_ID = 1233;
export const LEGACY_MINI_BERTH_PROFILE_BLUEPRINT_IDS = Object.freeze([1009, RUNNER_BLUEPRINT_ID]);

// Recipes are tied to exact facility and blueprint IDs. Adding a Creation
// template to an output hull does not change its facility assignment.
// Footprint floors round up the exact 3712181 model bounds in metres.
const FACILITIES: Readonly<Record<number, { blueprintIDs: readonly number[]; footprintRadius: number }>> = Object.freeze({
  [MINI_BERTH_TYPE_ID]: Object.freeze({
    blueprintIDs: Object.freeze([...LEGACY_MINI_BERTH_PROFILE_BLUEPRINT_IDS, 1224, 1226, 1227, 1471, 1470]),
    footprintRadius: 187,
  }),
  [BERTH_TYPE_ID]: Object.freeze({
    blueprintIDs: Object.freeze([
      1228, 1229, 1230, 1231, 1232, 1483, MAUL_BLUEPRINT_ID, ...CREATION_SHIPYARD_BLUEPRINT_IDS,
    ]),
    footprintRadius: 325,
  }),
  [HEAVY_BERTH_TYPE_ID]: Object.freeze({
    blueprintIDs: Object.freeze([MAUL_BLUEPRINT_ID, 1234]),
    footprintRadius: 641,
  }),
});
export const LOCAL_SHIPYARD_FACILITY_TYPE_IDS = Object.freeze(Object.keys(FACILITIES).map(Number));

// Local recipe for the conventional Runner. The published inputs are also
// used by the historical Reflex recipe. Keep the exact output type when a
// future Creation conversion provides a template for this hull.
export const RUNNER_BLUEPRINT = Object.freeze({
  configuration: Object.freeze({ blueprintID: RUNNER_BLUEPRINT_ID, maxInputRuns: 6, maxOutputRuns: 1 }),
  source: Object.freeze({
    inputs: Object.freeze([
      Object.freeze({ typeID: 78418, quantity: 1 }),
      Object.freeze({ typeID: 84182, quantity: 12 }),
      Object.freeze({ typeID: 89258, quantity: 20 }),
    ]),
    outputs: Object.freeze([Object.freeze({ typeID: RUNNER_HULL_TYPE_ID, quantity: 1 })]),
    primaryTypeID: RUNNER_HULL_TYPE_ID,
    runTime: 50,
  }),
});

export function usesLocalShipyardProfile(): boolean {
  return Number(config.clientBuild) === 3712181;
}

export function localShipyardProductionEnabled(): boolean {
  return usesLocalShipyardProfile() && config.frontierLocalShipyardEnabled === true;
}

export function isLocalShipyardPolicyType(typeID: number): boolean {
  return usesLocalShipyardProfile() && LOCAL_SHIPYARD_FACILITY_TYPE_IDS.includes(typeID);
}

export function getLocalShipyardBlueprintIDs(typeID: number): readonly number[] {
  return FACILITIES[typeID]?.blueprintIDs || [];
}

export function getLocalShipyardBlueprint(facilityTypeID: number, blueprintID: number) {
  if (!usesLocalShipyardProfile()) return null;
  if (facilityTypeID === MINI_BERTH_TYPE_ID && blueprintID === RUNNER_BLUEPRINT_ID) return RUNNER_BLUEPRINT;
  return facilityTypeID === BERTH_TYPE_ID ? getCreationShipyardBlueprint(blueprintID) : null;
}

export function allowsNewShipyardPlacement(typeID: number): boolean {
  return !isLocalShipyardPolicyType(typeID) || localShipyardProductionEnabled();
}

export function getLocalShipyardFootprintRadius(typeID: number): number {
  return usesLocalShipyardProfile() ? FACILITIES[typeID]?.footprintRadius || 0 : 0;
}
