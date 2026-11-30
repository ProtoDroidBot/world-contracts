import { NETWORK_NODE_TYPE_ID } from "./networkNodeEnergyConfig";
import { readCompleteSmartAssemblyFittedItems } from "./smartAssemblyFittingRuntime";
import { isSmartNetworkResourcePilotEnabled, isSmartNetworkResourceRecipient } from "./smartAssemblyResourcePilot3712181";
import { isAssemblyRelocationSuspended } from "./smartAssemblyRelocationState";
import { isSuiAssemblyStateAuthoritative, readSuiAssemblyStatusIntent } from "./suiAssemblyState";

const deployment = require("./deploymentRuntime");
const { applyModifierGroups, buildEffectiveItemAttributeMap, getTypeDogmaEffects, getTypeDogmaRecord } =
  require("../fitting/liveFittingState");
const { buildCreationShipAttributeModifierEntries, CREATION_ONLINE_EFFECT_ID, getCreationModulePowerGrid } =
  require("./creationRuntime");

const MINI_PRINTER_TYPE_ID = 87119;
const ATTRIBUTE_CPU_OUTPUT = 48;
const ATTRIBUTE_MODULE_CPU_NEED = 50;

const unavailable = { status: "unavailable" } as const;

function amount(value: number) {
  return Number.isFinite(value) && value > 0 ? Number(value.toFixed(6)) : 0;
}

function measureFittedResources(modules) {
  const cpuModifiers = buildCreationShipAttributeModifierEntries(modules)
    .filter(entry => entry.modifiedAttributeID === ATTRIBUTE_CPU_OUTPUT);
  const hostAttributes = { [ATTRIBUTE_CPU_OUTPUT]: 0 };
  applyModifierGroups(hostAttributes, cpuModifiers);

  let powerOutput = 0;
  let powerLoad = 0;
  let cpuLoad = 0;
  for (const module of modules) {
    const attributes = buildEffectiveItemAttributeMap(module);
    const grid = getCreationModulePowerGrid(attributes, getTypeDogmaEffects(module.typeID), module);
    powerOutput += grid.powerOutput;
    powerLoad += grid.powerLoad;
    cpuLoad += Math.max(0, attributes[ATTRIBUTE_MODULE_CPU_NEED] ?? 0);
  }

  return { status: "available" as const, power_output_mw: amount(powerOutput), power_load_mw: amount(powerLoad),
    cpu_output_tf: amount(hostAttributes[ATTRIBUTE_CPU_OUTPUT]), cpu_load_tf: amount(cpuLoad) };
}

function liveHostStatus(item, observedOnline?: boolean): boolean | undefined {
  const authority = isSuiAssemblyStateAuthoritative();
  if (deployment.isAssemblyActivationPending(item) || deployment.hasPendingAssemblyStateTransition(item.itemID) ||
      (authority && readSuiAssemblyStatusIntent(item)) ||
      require("./storageNetworkBindingRuntime").isStorageNetworkBindingFenced(item.itemID)) return undefined;

  const online = authority ? observedOnline :
    deployment.readConstructionState(item)?.assemblyStatus === deployment.ASSEMBLY_STATUS_ONLINE;
  if (!online || item.typeID !== NETWORK_NODE_TYPE_ID) return online;

  // The pilot uses availability of the Node's existing fuel reserve as an
  // operating condition. It introduces no additional generator fuel debit.
  const fuel = require("./networkNodeFuelRuntime");
  const state = authority ? fuel.readSuiNetworkNodeFuel(item) : fuel.calculateNetworkNodeFuelBurn(item).state;
  if (!state) return undefined;
  return state.quantity > 0 && fuel.isAcceptedNetworkNodeFuelType(state.typeID);
}

/** Project the committed fit. observedOnline is supplied only by a freshly synchronized status read. */
export function readSmartAssemblyResourcePreview(item, observedOnline?: boolean) {
  if (!isSmartNetworkResourcePilotEnabled() ||
      (item?.typeID !== NETWORK_NODE_TYPE_ID && item?.typeID !== MINI_PRINTER_TYPE_ID)) return undefined;
  if (isAssemblyRelocationSuspended(item)) return unavailable;
  const modules = readCompleteSmartAssemblyFittedItems(item);
  if (!modules || modules.some(module => !getTypeDogmaRecord(module.typeID))) return unavailable;

  const fitted = measureFittedResources(modules.map(module => ({
    ...module, moduleState: { ...module.moduleState, online: true },
  })));
  const online = liveHostStatus(item, observedOnline);
  const sharing: typeof import("./smartAssemblyResourceSharing") = isSmartNetworkResourceRecipient(item)
    ? require("./smartAssemblyResourceSharing") : null;
  const resource = sharing?.readSmartNetworkResourceAllocation(item);
  const powered = resource && new Set(resource.poweredModuleIDs);
  const live = online === undefined ? unavailable : measureFittedResources(online ? modules.filter(module =>
    (module.moduleState?.damage ?? 0) < 1 && !module.moduleState?.incapacitated &&
    (!sharing?.isSmartNetworkResourceModule(module) || powered?.has(module.itemID)) && (module.moduleState?.online === true ||
      !getTypeDogmaEffects(module.typeID).has(CREATION_ONLINE_EFFECT_ID))) : []);
  return { ...fitted, mode: "fitted" as const, live, ...(resource ? { network: resource.meter } : {}) };
}
