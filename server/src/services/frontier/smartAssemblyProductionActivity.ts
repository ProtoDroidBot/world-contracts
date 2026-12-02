import { getAssemblyWorkClock } from "./smartAssemblyRelocationState";

const { getExecutingProductionLanes } = require("./industryProduction");
const { getExecutingDigitalChemistryLanes } = require("./digitalChemistry3712181Runtime");

// Initial emulator tuning in the shared temperature solver's heat-rate units.
export const PRODUCTION_HEAT_RATE_PER_LANE = 10;

function readChemistryLanes(facility, wallNowMs: number, readOnly: boolean): Array<{ extraLaneModuleID?: number; endMs: number }> {
  try {
    return getExecutingDigitalChemistryLanes(facility, wallNowMs, readOnly);
  } catch (error) {
    if (readOnly) throw error;
    // An unavailable Chemistry observation should leave other signals readable.
    return [];
  }
}

export function readSmartAssemblyProductionActivity(
  assembly,
  fittedItems: readonly any[],
  online: boolean,
  wallNowMs: number,
  { readOnly = false } = {},
): { continuousHeat: number; activeModuleIDs: Set<number>; activeLaneCount: number; nextRefreshAtMs: number | null } {
  const activeModuleIDs = new Set<number>();
  const idle = { continuousHeat: 0, activeModuleIDs, activeLaneCount: 0, nextRefreshAtMs: null };
  if (!online || !Number.isFinite(wallNowMs)) return idle;
  const clock = getAssemblyWorkClock(assembly, wallNowMs, { readOnly });
  if (clock.paused || (clock.suspended && !clock.retainedPower)) {
    return idle;
  }

  const onlineModules = new Map<number, any>();
  for (const module of fittedItems) {
    // Older fitted facilities can lack a stored online bit. The Chemistry
    // access check treats them as on unless they are explicitly offlined.
    if (module.moduleState?.online !== false) onlineModules.set(module.itemID, module);
  }

  let nextDeadline = Infinity;
  function countIndustryLanes(facility) {
    const lanes = getExecutingProductionLanes(facility, wallNowMs, { readOnly });
    for (const { production } of lanes) nextDeadline = Math.min(nextDeadline, production.runEndAtMs);
    return lanes.length;
  }

  let activeLaneCount = countIndustryLanes(assembly);
  for (const { extraLaneModuleID, endMs } of readChemistryLanes(assembly, wallNowMs, readOnly)) {
    if (extraLaneModuleID !== undefined) {
      // A stock extra lane requires the explicitly powered module that granted it.
      if (onlineModules.get(extraLaneModuleID)?.moduleState?.online !== true) continue;
      activeModuleIDs.add(extraLaneModuleID);
    }
    activeLaneCount += 1;
    nextDeadline = Math.min(nextDeadline, endMs);
  }

  for (const [moduleID, module] of onlineModules) {
    const industryLanes = countIndustryLanes(module);
    const chemistryLanes = readChemistryLanes(module, wallNowMs, readOnly);
    for (const { endMs } of chemistryLanes) nextDeadline = Math.min(nextDeadline, endMs);
    if (industryLanes + chemistryLanes.length > 0) activeModuleIDs.add(moduleID);
    activeLaneCount += industryLanes + chemistryLanes.length;
  }

  return { continuousHeat: activeLaneCount * PRODUCTION_HEAT_RATE_PER_LANE, activeModuleIDs, activeLaneCount,
    nextRefreshAtMs: Number.isFinite(nextDeadline) ? nextDeadline : null };
}
