import { getAssemblyWorkClock } from "./smartAssemblyRelocationState";

const { getExecutingProductionLaneCount } = require("./industryProduction");
const { getExecutingDigitalChemistryLanes } = require("./digitalChemistry3712181Runtime");

// Initial emulator tuning in the shared temperature solver's heat-rate units.
export const PRODUCTION_HEAT_RATE_PER_LANE = 10;

function readChemistryLanes(facility, wallNowMs: number, readOnly: boolean): Array<{ extraLaneModuleID?: number }> {
  try {
    return getExecutingDigitalChemistryLanes(facility, wallNowMs, readOnly);
  } catch {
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
): { continuousHeat: number, activeModuleIDs: Set<number> } {
  const activeModuleIDs = new Set<number>();
  if (!online || !Number.isFinite(wallNowMs)) return { continuousHeat: 0, activeModuleIDs };
  const clock = getAssemblyWorkClock(assembly, wallNowMs, { readOnly });
  if (clock.paused || (clock.suspended && !clock.retainedPower)) {
    return { continuousHeat: 0, activeModuleIDs };
  }

  const onlineModules = new Map<number, any>();
  for (const module of fittedItems) {
    // Older fitted facilities can lack a stored online bit. The Chemistry
    // access check treats them as on unless they are explicitly offlined.
    if (module.moduleState?.online !== false) onlineModules.set(module.itemID, module);
  }

  let activeLaneCount = getExecutingProductionLaneCount(assembly, wallNowMs, { readOnly });
  for (const { extraLaneModuleID } of readChemistryLanes(assembly, wallNowMs, readOnly)) {
    if (extraLaneModuleID !== undefined) {
      // A stock extra lane requires the explicitly powered module that granted it.
      if (onlineModules.get(extraLaneModuleID)?.moduleState?.online !== true) continue;
      activeModuleIDs.add(extraLaneModuleID);
    }
    activeLaneCount += 1;
  }

  for (const [moduleID, module] of onlineModules) {
    const industryLanes = getExecutingProductionLaneCount(module, wallNowMs, { readOnly });
    const chemistryLanes = readChemistryLanes(module, wallNowMs, readOnly).length;
    if (industryLanes + chemistryLanes > 0) activeModuleIDs.add(moduleID);
    activeLaneCount += industryLanes + chemistryLanes;
  }

  return { continuousHeat: activeLaneCount * PRODUCTION_HEAT_RATE_PER_LANE, activeModuleIDs };
}
