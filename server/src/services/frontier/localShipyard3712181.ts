const config = require("../../config");
const { getCreationShipyardBlueprint } = require("./creationShipyardRecipes3712181");
const historical = require("./industryStaticData.json");
const shipyard = require("./data/localShipyardBlueprints3712181.json");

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
const FACILITIES: Readonly<Record<number, { blueprintIDs: readonly number[]; footprintRadius: number }>> = shipyard.facilities;
for (const { blueprintIDs } of Object.values(FACILITIES)) Object.freeze(blueprintIDs);
export const LOCAL_SHIPYARD_FACILITY_TYPE_IDS = Object.freeze(Object.keys(FACILITIES).map(Number));
export const LOCAL_SHIPYARD_RECIPE_LABELS: Readonly<Record<number, {name: string; nameID: number}>> = shipyard.labels;

// Local recipe for the conventional Runner. The published inputs are also
// used by the historical Reflex recipe. Keep the exact output type when a
// future Creation conversion provides a template for this hull.
const RUNNER_BLUEPRINT = shipyard.runner;

export function usesLocalShipyardProfile(): boolean {
  return Number(config.clientBuild) === 3712181 ||
    (config.clientCompatibilityProfile === "frontier" && Number(config.clientBuild) === 3767371);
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

// The 3712181 Chemistry catalog is composed at module load for its own build.
export function getLocalShipyardRecipeDefinition(facilityTypeID: number, blueprintID: number, clientBuild = 3712181) {
  if (!getLocalShipyardBlueprintIDs(facilityTypeID).includes(blueprintID)) return null;
  if (facilityTypeID === MINI_BERTH_TYPE_ID && blueprintID === RUNNER_BLUEPRINT_ID) return RUNNER_BLUEPRINT;
  const creation = getCreationShipyardBlueprint(blueprintID, clientBuild);
  if (creation) return creation;
  const assignmentTypeID = shipyard.legacyAssignmentSources[facilityTypeID]?.[blueprintID] ?? facilityTypeID;
  const configuration = historical.facilities[assignmentTypeID]?.blueprints.find(row => row.blueprintID === blueprintID);
  const source = historical.blueprints[blueprintID];
  return source && configuration ? { source, configuration } : null;
}

export function getLocalShipyardFootprintRadius(typeID: number): number {
  return usesLocalShipyardProfile() ? FACILITIES[typeID]?.footprintRadius || 0 : 0;
}
