import { chemistryHardpointPilotEnabled, hasInstalledCycleController, usesChemistryHardpointProfile } from "./digitalChemistry3712181Hardpoints";

const inventory = require("../inventory/itemStore");
const ONLINE_AT_KEY = "evejsCycleControllerOnlineAtMs";
const SIGNATURE_PER_SECOND = 0.5;
const MAX_SIGNATURE_PER_CONTROLLER = 30;

export function recordCycleControllerHostPowerOn(info, at = Date.now()) {
  if (usesChemistryHardpointProfile()) info[ONLINE_AT_KEY] = at;
}

export function cycleControllerModulePowerOnPatch(moduleItem) {
  return usesChemistryHardpointProfile() && hasInstalledCycleController(moduleItem)
    ? { cycleControllerOnlineAtMs: Date.now() } : {};
}

function hostPowerOnTime(host) {
  try {
    const info = typeof host.customInfo === "string" ? JSON.parse(host.customInfo) : host.customInfo;
    const value = info?.[ONLINE_AT_KEY];
    return Number.isSafeInteger(value) && value > 0 ? value : 0;
  } catch {
    return 0;
  }
}

// The ramp uses wall time because paid jobs keep a wall clock across resumes.
// Every power-on boundary is saved with the power change, even between scans.
export function readCycleControllerEmBonus(entity, at = Date.now()): number {
  const categoryID = Number(entity?.categoryID);
  if ((categoryID !== 6 && categoryID !== 22) || !chemistryHardpointPilotEnabled()) return 0;
  const host = inventory.findItemById(Number(entity.itemID));
  if (!host || host.categoryID !== categoryID) return 0;
  const candidates = inventory.listContainerItems(host.ownerID, host.itemID, inventory.ITEM_FLAGS.CREATION_FITTING)
    .filter(module => module.moduleState?.online === true && hasInstalledCycleController(module));
  if (!candidates.length) return 0;

  let fitted: any[];
  if (categoryID === 6) {
    const state = require("./creationRuntime").readCreationState(host);
    if (!state || state.poweredOff) return 0;
    fitted = state.modules;
  } else {
    const deployment = require("./deploymentRuntime");
    const construction = deployment.readConstructionState(host);
    if (construction?.assemblyStatus !== deployment.ASSEMBLY_STATUS_ONLINE || construction.activationCompleteAtMs > 0) return 0;
    const state = require("./smartAssemblyFittingRuntime").readSmartAssemblyFittingState(host);
    if (!state) return 0;
    fitted = state.modules;
  }

  const { getActiveFittedChemistryWorkStart } = require("./digitalChemistry3712181Runtime");
  const hostOnlineAt = hostPowerOnTime(host);
  let bonus = 0;
  for (const module of candidates) {
    if (!fitted.some(entry => entry.itemID === module.itemID && entry.typeID === module.typeID)) continue;
    let workStartMs;
    try {
      workStartMs = getActiveFittedChemistryWorkStart(module.itemID, at);
    } catch {
      // An unavailable job row must not block the rest of a scan.
      continue;
    }
    if (workStartMs === null) continue;
    const since = Math.max(workStartMs, hostOnlineAt, module.moduleState.cycleControllerOnlineAtMs ?? 0);
    const seconds = Math.max(0, at - since) / 1000;
    bonus += Math.min(MAX_SIGNATURE_PER_CONTROLLER, seconds * SIGNATURE_PER_SECOND);
  }
  return bonus;
}
