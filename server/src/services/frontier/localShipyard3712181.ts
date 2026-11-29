const config = require("../../config");

export const MINI_BERTH_TYPE_ID = 88069;
export const RUNNER_HULL_TYPE_ID = 84216;
export const RUNNER_BLUEPRINT_ID = 10084216;
export const LOCAL_MINI_BERTH_BLUEPRINT_IDS = Object.freeze([1009, RUNNER_BLUEPRINT_ID]);

const BERTH_TYPE_IDS = new Set([MINI_BERTH_TYPE_ID, 88070, 88071]);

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
  return usesLocalShipyardProfile() && BERTH_TYPE_IDS.has(typeID);
}

export function allowsNewShipyardPlacement(typeID: number): boolean {
  return !isLocalShipyardPolicyType(typeID) ||
    (typeID === MINI_BERTH_TYPE_ID && localShipyardProductionEnabled());
}
