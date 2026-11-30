import { OPTIONAL_INPUT_UPGRADE_3712181 } from "./optionalInputUpgrade3712181";
import { readCompleteSmartAssemblyFittedItems } from "./smartAssemblyFittingRuntime";
import { isSmartNetworkResourceRecipient } from "./smartAssemblyResourcePilot3712181";
import { readSmartAssemblyResourcePreview } from "./smartAssemblyResourcePreview";

const { buildEffectiveItemAttributeMap } = require("../fitting/liveFittingState");
const deployment = require("./deploymentRuntime");

const UNITS_PER_RESOURCE = 1_000_000;
const ATTRIBUTE_POWER_LOAD = 30;
const ATTRIBUTE_CPU_LOAD = 50;

type Resources = { power: number; cpu: number };
type GridStatus = "available" | "offline" | "unavailable" | "unlinked";
type Binding = ReturnType<typeof import("./networkNodeEnergyRuntime").getCreationResourceNodeBinding>;
type Claim = { version: 1; nodeID: number; bindingKey: string };

const committingNodes = new Set<number>();

// Enter after any Sui refresh. All reads and the durable write finish without
// yielding; the guard also fences synchronous reentry during an inventory commit.
export function runWithSmartNetworkResourceAdmission<T, B>(nodeIDs: readonly number[], operation: () => T, busy: () => B) {
  if (nodeIDs.some(nodeID => committingNodes.has(nodeID))) return busy();
  for (const nodeID of nodeIDs) committingNodes.add(nodeID);
  try {
    return operation();
  } finally {
    for (const nodeID of nodeIDs) committingNodes.delete(nodeID);
  }
}

function energy(): typeof import("./networkNodeEnergyRuntime") {
  return require("./networkNodeEnergyRuntime");
}

export function isSmartNetworkResourceModule(module): boolean {
  return module?.typeID === OPTIONAL_INPUT_UPGRADE_3712181.typeID && module.chemistryVariant == null;
}

function units(value: number) {
  const scaled = Math.round(value * UNITS_PER_RESOURCE);
  return Number.isSafeInteger(scaled) && scaled >= 0 ? scaled : null;
}

function fittedDemand(module): Resources | null {
  const attributes = buildEffectiveItemAttributeMap(module);
  const power = units(attributes[ATTRIBUTE_POWER_LOAD]);
  const cpu = units(attributes[ATTRIBUTE_CPU_LOAD]);
  return power !== null && cpu !== null && (power > 0 || cpu > 0) ? { power, cpu } : null;
}

function isOperationalModule(module) {
  return (module.moduleState?.damage ?? 0) < 1 && !module.moduleState?.incapacitated;
}

function claimMatches(module, nodeID: number, bindingKey: string) {
  const claim = module.moduleState?.smartNetworkResourceClaim;
  return claim?.version === 1 && claim.nodeID === nodeID && claim.bindingKey === bindingKey;
}

export function isCurrentSmartNetworkResourceClaim(module, binding: Binding) {
  return module.moduleState?.online === true && Boolean(binding?.bindingKey &&
    claimMatches(module, binding.networkNodeID, binding.bindingKey));
}

function fits(available: Resources, required: Resources) {
  return required.power <= available.power && required.cpu <= available.cpu;
}

function readGrid(nodeID: number) {
  const grid = energy().getCreationResourceGrid(nodeID);
  if (!grid || grid.nodeOnline === undefined) return { status: "unavailable" as const };
  if (!grid.nodeOnline) return { status: "offline" as const };
  const preview = readSmartAssemblyResourcePreview(grid.node, grid.nodeOnline);
  if (preview?.status !== "available" || preview.live.status !== "available") return { status: "unavailable" as const };
  const { power_output_mw, power_load_mw, cpu_output_tf, cpu_load_tf } = preview.live;
  const power = units(Math.max(0, power_output_mw - power_load_mw));
  const cpu = units(Math.max(0, cpu_output_tf - cpu_load_tf));
  if (power === null || cpu === null) return { status: "unavailable" as const };

  const available = { power, cpu };
  const allocations = new Map<number, Resources>();
  const members = new Map<number, typeof grid.members[number]>();
  const claims: { itemID: number; demand: Resources; online: boolean | undefined }[] = [];
  for (const member of grid.members) {
    if (!isSmartNetworkResourceRecipient(member.item)) continue;
    members.set(member.item.itemID, member);
    if (member.online === false) continue;
    const fitted = readCompleteSmartAssemblyFittedItems(member.item);
    if (!fitted) return { status: "unavailable" as const };
    for (const module of fitted) {
      if (!isSmartNetworkResourceModule(module) || module.moduleState?.online !== true ||
          !claimMatches(module, nodeID, member.bindingKey) || !isOperationalModule(module)) continue;
      const demand = fittedDemand(module);
      if (!demand) return { status: "unavailable" as const };
      claims.push({ itemID: module.itemID, demand, online: member.online });
    }
  }
  for (const { itemID, demand, online } of claims.sort((left, right) => left.itemID - right.itemID)) {
    if (!fits(available, demand)) continue;
    // A still-bound claim with an uncertain host observation may resume. Hold its
    // capacity conservatively until verification, without granting its effect.
    available.power -= demand.power;
    available.cpu -= demand.cpu;
    if (online === true) allocations.set(itemID, demand);
  }
  return { status: "available" as const, available, members, allocations };
}

function readAssemblyGrid(assembly, binding = energy().getCreationResourceNodeBinding(assembly.itemID)) {
  if (!binding) return { status: "unlinked" as const };
  const { networkNodeID, bindingKey } = binding;
  if (!bindingKey) return { status: "unavailable" as const, nodeID: networkNodeID };
  const grid = readGrid(networkNodeID);
  if (grid.status !== "available") return { status: grid.status, nodeID: networkNodeID };
  const member = grid.members.get(assembly.itemID);
  if (!member || member.bindingKey !== bindingKey || member.online === undefined) {
    return { status: "unavailable" as const, nodeID: networkNodeID };
  }
  return { ...grid, nodeID: networkNodeID, bindingKey, hostOnline: member.online };
}

export function admitSmartNetworkResourceModule(assembly, module, binding?: Binding) {
  if (deployment.readConstructionState(assembly)?.assemblyStatus !== deployment.ASSEMBLY_STATUS_ONLINE) {
    return { success: false as const, errorMsg: "SMART_NETWORK_RESOURCE_HOST_OFFLINE" };
  }
  const grid = readAssemblyGrid(assembly, binding);
  if (grid.status === "unlinked") return { success: false as const, errorMsg: "SMART_NETWORK_RESOURCE_LINK_REQUIRED" };
  if (grid.status === "offline") return { success: false as const, errorMsg: "SMART_NETWORK_RESOURCE_NODE_OFFLINE" };
  if (grid.status !== "available" || !isOperationalModule(module)) {
    return { success: false as const, errorMsg: "SMART_NETWORK_RESOURCE_STATE_UNAVAILABLE" };
  }
  if (!grid.hostOnline) return { success: false as const, errorMsg: "SMART_NETWORK_RESOURCE_HOST_OFFLINE" };
  const required = fittedDemand(module);
  if (!required) return { success: false as const, errorMsg: "SMART_NETWORK_RESOURCE_STATE_UNAVAILABLE" };
  const claim: Claim = { version: 1, nodeID: grid.nodeID, bindingKey: grid.bindingKey };
  if (!fits(grid.available, required)) return { success: false as const, errorMsg: "SMART_NETWORK_RESOURCE_BUDGET_EXCEEDED", data: {
    powerRequired: required.power / UNITS_PER_RESOURCE, cpuRequired: required.cpu / UNITS_PER_RESOURCE,
    powerAvailable: grid.available.power / UNITS_PER_RESOURCE, cpuAvailable: grid.available.cpu / UNITS_PER_RESOURCE,
  } };
  return { success: true as const, claim };
}

export function readSmartNetworkResourceAllocation(assembly) {
  if (!isSmartNetworkResourceRecipient(assembly)) return undefined;
  const grid = readAssemblyGrid(assembly);
  const poweredModuleIDs: number[] = [];
  let suspendedModules = 0;
  let powerDraw = 0;
  let cpuDraw = 0;
  for (const module of readCompleteSmartAssemblyFittedItems(assembly) ?? []) {
    if (!isSmartNetworkResourceModule(module) || module.moduleState?.online !== true) continue;
    const demand = grid.status === "available" && grid.hostOnline ? grid.allocations.get(module.itemID) : null;
    if (!demand) {
      suspendedModules++;
      continue;
    }
    poweredModuleIDs.push(module.itemID);
    powerDraw += demand.power;
    cpuDraw += demand.cpu;
  }
  poweredModuleIDs.sort((left, right) => left - right);
  const status: GridStatus = grid.status === "available" && !grid.hostOnline ? "offline" : grid.status;
  return { poweredModuleIDs, meter: { status,
    ...("nodeID" in grid ? { node_id: grid.nodeID } : {}),
    power_draw_mw: powerDraw / UNITS_PER_RESOURCE, cpu_draw_tf: cpuDraw / UNITS_PER_RESOURCE,
    powered_modules: poweredModuleIDs.length, suspended_modules: suspendedModules,
  } };
}
