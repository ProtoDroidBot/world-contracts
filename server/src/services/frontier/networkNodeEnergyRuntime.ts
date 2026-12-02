"use strict";

import { normalizeSuiAddress } from "@mysten/sui/utils";
import type { SuiAssemblyChainObject, SuiAssemblyEnergyState } from "./suiAssemblyChain";
import type { AssemblySnapshot } from "./suiAssemblySnapshot";
import { getSuiAssemblyStateGeneration, isSuiAssemblyStateAuthoritative, readSuiAssemblyStatusIntent } from "./suiAssemblyState";
import { isSmartNetworkResourceRecipient } from "./smartAssemblyResourcePilot3712181";
import {
  networkBindingKindForAssembly, readStorageNetworkBinding, type NetworkBindingAssemblyKind, type StorageNetworkBinding,
  type StorageNetworkBindingState,
} from "./storageNetworkBindingState";
import { readSupplementalNetworkBinding } from "./supplementalNetworkBindingState";
import { isSlingshotGateType } from "./suiGateSync";

const itemStore = require("../inventory/itemStore");
const { getAssemblyRelocationState, isAssemblyRelocationSuspended } = require("./smartAssemblyRelocationState");
const { readStaticRows, TABLE } = require("../_shared/referenceData");
const { NETWORK_NODE_RADIUS_METERS, NETWORK_NODE_TYPE_ID, DEFAULT_NETWORK_NODE_MAX_ENERGY,
  getAssemblyEnergyRequirements, getConfiguredAssemblyEnergyRequirements, isAssemblyEnergyConfigLoaded,
  getAssemblyEnergyConfigSource } = require("./networkNodeEnergyConfig");
const ENERGY_INFO_KEY = "evejsFrontierEnergy";
const LOW_FUEL_RATIO = 0.2;
const MEDIUM_POWER_USAGE_RATIO = 0.5;
const HIGH_POWER_USAGE_RATIO = 0.8;
let reconciling = false;
// Observations are scoped to the running deployment and refreshed by its worker.
// Do not persist them across restarts, where the active chain may have changed.
const chainEnergy = new Map<number, { identity: string; state: SuiAssemblyEnergyState }>();
const CREATION_RESOURCE_OBSERVATION_TTL_MS = 30_000;
type CreationResourceObservation = {
  identity: string;
  generation: number;
  deploymentKey: string;
  observedAtMs: number;
  online: boolean;
  objectID: string;
  networkNodeID: number;
  nodeObjectID: string | null;
  bindingRevision: number;
  connectedObjects: ReadonlySet<string> | null;
};
const chainCreationResources = new Map<number, CreationResourceObservation>();

function energyIdentity(item) {
  return JSON.stringify([item.itemID, item.typeID, item.ownerID, item.locationID,
    item.spaceState?.position, getAssemblyRelocationState(item).revision]);
}
function projectSuiNetworkNodeEnergy(itemID, state: SuiAssemblyEnergyState) {
  const item = itemStore.findItemById(Number(itemID));
  if (!item || Number(item.typeID) !== NETWORK_NODE_TYPE_ID) throw new Error(`Network Node ${itemID} is unavailable`);
  chainEnergy.set(Number(itemID), { identity: energyIdentity(item), state: { ...state } });
}
function clearSuiNetworkNodeEnergy(itemID?: number) {
  if (itemID === undefined) {
    chainEnergy.clear();
    chainCreationResources.clear();
  } else {
    chainEnergy.delete(Number(itemID));
    chainCreationResources.delete(Number(itemID));
  }
}
function readSuiNetworkNodeEnergy(item) {
  if (!item || isAssemblyRelocationSuspended(item) ||
      !require("./suiAssemblyState").isSuiAssemblyStateAuthoritative()) return null;
  const observation = chainEnergy.get(Number(item.itemID));
  return observation?.identity === energyIdentity(item) ? observation.state : null;
}

function deployment() { return require("./deploymentRuntime"); }
function info(item) {
  try {
    const value = typeof item?.customInfo === "object" ? item.customInfo : JSON.parse(item?.customInfo || "{}");
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch { return {}; }
}
function positiveID(value) {
  const id = Number(value);
  return Number.isSafeInteger(id) && id > 0 ? id : 0;
}
function components() { return readStaticRows(TABLE.SPACE_COMPONENTS_BY_TYPE); }
function trackedNodeID(itemID) {
  return positiveID(require("./suiAssemblySync").getTrackedSuiAssemblyNetworkNodeID?.(String(itemID)));
}
function storageNetworkBinding(item): StorageNetworkBinding {
  const binding = readStorageNetworkBinding(item);
  if (binding.kind !== "confirmed") return binding;
  const deploymentKey = require("./suiAssemblySync").getSuiStorageNetworkBindingDeploymentKey?.(binding.state.assemblyKind);
  return deploymentKey === binding.state.deploymentKey ? binding : { kind: "invalid" };
}
function supplementalDeploymentReader() {
  const deploymentKeys = new Map<NetworkBindingAssemblyKind, string | null>();
  return (kind: NetworkBindingAssemblyKind = "storage_unit") => {
    if (!deploymentKeys.has(kind)) {
      deploymentKeys.set(kind, require("./suiAssemblySync").getSuiSupplementalNetworkBindingDeploymentKey?.(kind) ?? null);
    }
    return deploymentKeys.get(kind);
  };
}
function getAssemblyEnergyConfig() { return getConfiguredAssemblyEnergyRequirements(); }
function getNetworkNodeEnergyCapacity(typeID = NETWORK_NODE_TYPE_ID) {
  const row = components().find(row => Number(row.typeID ?? row._key) === Number(typeID));
  const capacity = Number(row?.smartAnchor?.maxEnergyCapacity ?? DEFAULT_NETWORK_NODE_MAX_ENERGY);
  return Number.isSafeInteger(capacity) && capacity > 0 ? capacity : DEFAULT_NETWORK_NODE_MAX_ENERGY;
}
function distance(left, right) {
  const a = left?.spaceState?.position;
  const b = right?.spaceState?.position;
  if (!a || !b || ![a.x, a.y, a.z, b.x, b.y, b.z].every(value => typeof value === "number" && Number.isFinite(value))) return Infinity;
  return Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z);
}
function relativePosition(item, node) {
  const position = item?.spaceState?.position;
  const origin = node?.spaceState?.position;
  if (!position || !origin || ![position.x, position.y, position.z, origin.x, origin.y, origin.z]
    .every(value => typeof value === "number" && Number.isFinite(value))) return null;
  return { x: position.x - origin.x, y: position.y - origin.y, z: position.z - origin.z };
}
function eligible(assembly, node) {
  return assembly.ownerID === node.ownerID && radarEligible(assembly, node);
}
function radarEligible(assembly, node) {
  return assembly.itemID !== node.itemID && assembly.locationID === node.locationID &&
    distance(assembly, node) <= NETWORK_NODE_RADIUS_METERS;
}
function boundGridEligible(assembly, node, binding = storageNetworkBinding(assembly)) {
  if (binding.kind === "absent") return eligible(assembly, node);
  return binding.kind === "confirmed" && binding.state.networkNodeID === Number(node.itemID) &&
    binding.state.networkNodeOwnerID === Number(node.ownerID) && radarEligible(assembly, node);
}
function requiresNetworkBindingApproval(item, component) {
  if (readStorageNetworkBinding(item).kind !== "absent") return true;
  if (Number(component?.smartDeployable?.createOnChain) !== 1) return false;
  return Boolean(component.smartStorageUnit || component.smartTurret ||
    (component.smartGate && !isSlingshotGateType(item.typeID)) || require("./industryBlueprints").isIndustryFacilityType(item.typeID));
}
function componentAssemblyKind(component) {
  if (component?.smartAnchor) return "network_node";
  if (component?.smartGate) return "gate";
  if (component?.smartStorageUnit) return "storage_unit";
  if (component?.smartTurret) return "turret";
  return "assembly";
}
function assemblyKind(item, component) {
  const kind = componentAssemblyKind(component);
  return kind === "assembly" && require("./industryBlueprints").isIndustryFacilityType(item.typeID) ? "industry" : kind;
}
function activeIndustry(item) {
  const blueprints = require("./industryBlueprints");
  if (!blueprints.isIndustryFacilityType(item.typeID)) return null;
  const active = require("./industryProduction").getProductions(item)
    .find(({ production }) => production && ["RUNNING", "DISCONTINUING"].includes(production.state));
  if (!active) return null;
  const { laneID, production } = active;
  const blueprint = blueprints.getSelectedBlueprint(item, laneID);
  const products = Object.values<any>(blueprint?.outputs || {}).map(slot => {
    const name = itemStore.getItemMetadata(slot.type_id)?.name;
    return {
      typeID: Number(slot.type_id),
      name: name && name !== "Item" ? name : `Type ${slot.type_id}`,
      quantityPerRun: Number(slot.quantity_per_run),
    };
  }).sort((a, b) => a.typeID - b.typeID);
  return { laneID, state: production.state, jobID: production.jobID,
    runEndAtMs: production.runEndAtMs, products };
}
function completed(item, state = deployment().readConstructionState(item)) {
  return state && [1, 2].includes(state.assemblyStatus) &&
    Number(state.assemblyTypeID) === Number(item.typeID) &&
    Number(state.solarSystemID) === Number(item.locationID);
}
function retainedNodeID(item) {
  const relocation = getAssemblyRelocationState(item);
  const nodeID = positiveID(relocation.retainedPowerNodeID);
  if (!nodeID || Number(item.typeID) === NETWORK_NODE_TYPE_ID) return 0;
  if (relocation.phase !== "anchored") return nodeID;
  return require("./suiAssemblyState").readSuiAssemblyStatusIntent(item)?.targetStatus === 2 ? nodeID : 0;
}
function snapshot(systemID?: number) {
  const componentRows = components();
  const costs = new Map<number, number>(getAssemblyEnergyRequirements(componentRows).map(row => [row.typeID, row.energyRequired]));
  const deployed = (systemID === undefined ? Object.values<any>(itemStore.getAllItems()) :
    itemStore.listSystemSpaceItems(systemID)).filter(item => completed(item));
  const items = deployed.filter(item => !isAssemblyRelocationSuspended(item) && costs.has(Number(item.typeID)))
    .sort((a, b) => Number(a.itemID) - Number(b.itemID));
  const retained = deployed.flatMap(item => {
    const nodeID = retainedNodeID(item);
    return nodeID ? [{ item, nodeID, cost: costs.get(Number(item.typeID)) ?? 0 }] : [];
  }).sort((a, b) => Number(a.item.itemID) - Number(b.item.itemID));
  const nodes = items.filter(item => Number(item.typeID) === NETWORK_NODE_TYPE_ID);
  const bindingDeploymentKey = require("./suiAssemblySync").getSuiStorageNetworkBindingDeploymentKey;
  const bindingDeployments = {
    storage_unit: bindingDeploymentKey?.(), turret: bindingDeploymentKey?.("turret"), gate: bindingDeploymentKey?.("gate"),
    industry: bindingDeploymentKey?.("industry"),
  };
  const bindings = new Map<number, number>();
  for (const item of items) {
    if (Number(item.typeID) === NETWORK_NODE_TYPE_ID) continue;
    const binding = readStorageNetworkBinding(item);
    if (binding.kind !== "absent") {
      const bound = binding.kind === "confirmed" &&
        bindingDeployments[binding.state.assemblyKind ?? "storage_unit"] === binding.state.deploymentKey &&
        nodes.find(node => boundGridEligible(item, node, binding));
      if (bound) bindings.set(Number(item.itemID), Number(bound.itemID));
      continue;
    }
    const stored = info(item)[ENERGY_INFO_KEY];
    const trackedID = trackedNodeID(item.itemID);
    const boundID = trackedID || positiveID(stored?.networkNodeID);
    const bound = nodes.find(node => Number(node.itemID) === boundID && eligible(item, node));
    // An explicit connection never silently migrates to a different owner's grid.
    const selected = bound || (trackedID || stored?.autoConnect === false ? null : nodes.filter(node => eligible(item, node))
      .sort((a, b) => distance(item, a) - distance(item, b) || Number(a.itemID) - Number(b.itemID))[0]);
    if (selected) bindings.set(Number(item.itemID), Number(selected.itemID));
  }
  return { deployed, items, nodes, bindings, costs, retained, componentRows };
}
function nodeOnline(node) {
  if (!node || isAssemblyRelocationSuspended(node)) return false;
  const fuel = require("./networkNodeFuelRuntime");
  const confirmedFuel = fuel.readSuiNetworkNodeFuel(node)?.quantity;
  if (require("./suiAssemblyState").isSuiAssemblyStateAuthoritative()) {
    return confirmedFuel !== 0 && !deployment().isAssemblyActivationPending(node) &&
      (readSuiNetworkNodeEnergy(node)?.currentEnergyProduction ?? 0) > 0;
  }
  return deployment().readConstructionState(node)?.assemblyStatus === 2 &&
    !deployment().isAssemblyActivationPending(node) &&
    (confirmedFuel ?? fuel.calculateNetworkNodeFuelBurn(node).state.quantity) > 0;
}

function normalizedSuiID(value: unknown): string | null {
  if (typeof value !== "string" || !/^0x[\da-f]{1,64}$/i.test(value)) return null;
  return normalizeSuiAddress(value);
}

function clearSuiCreationResourceObservation(itemID: number) {
  chainCreationResources.delete(itemID);
}

/** Called by the chain worker only after identity, binding and lifecycle verification. */
function projectSuiCreationResourceObservation(assembly: AssemblySnapshot, state: SuiAssemblyChainObject, deploymentKey: string) {
  const item = itemStore.findItemById(Number(assembly.itemId));
  const objectID = normalizedSuiID(state.id);
  if (!item || !objectID || state.released) return;
  let connectedObjects: Set<string> | null = null;
  if (assembly.kind === "network_node") {
    const ids = state.fields.connected_assembly_ids;
    if (!Array.isArray(ids)) return;
    const addresses = ids.map(raw => {
      const value = raw?.fields ?? raw;
      return normalizedSuiID(typeof value === "string" ? value : value?.id ?? value?.bytes);
    });
    if (addresses.some(address => !address) || new Set(addresses).size !== addresses.length) return;
    connectedObjects = new Set(addresses);
  }
  chainCreationResources.set(Number(item.itemID), {
    identity: energyIdentity(item), generation: getSuiAssemblyStateGeneration(), deploymentKey, observedAtMs: Date.now(),
    online: state.online, objectID, networkNodeID: positiveID(assembly.networkNodeId),
    nodeObjectID: normalizedSuiID(state.networkNodeId), bindingRevision: assembly.networkBindingRevision ?? 0,
    connectedObjects,
  });
}

function freshResourceObservation(observedAtMs: number) {
  const age = Date.now() - observedAtMs;
  return age >= 0 && age <= CREATION_RESOURCE_OBSERVATION_TTL_MS;
}

function readSuiCreationResourceObservation(item): CreationResourceObservation | undefined {
  const observation = chainCreationResources.get(Number(item.itemID));
  return observation && observation.identity === energyIdentity(item) &&
    observation.generation === getSuiAssemblyStateGeneration() && freshResourceObservation(observation.observedAtMs)
    ? observation : undefined;
}

function isAnchoredCreationResourceAssembly(item) {
  if (item?.flagID !== 0 || item.spaceState?.systemID !== item.locationID || item.spaceState?.mode !== "STOP" ||
      isAssemblyRelocationSuspended(item)) return false;
  const state = deployment().readConstructionState(item);
  return state && !state.activationCompleteAtMs && [1, 2].includes(state.assemblyStatus) && state.ownerID === item.ownerID &&
    state.assemblyTypeID === item.typeID && state.solarSystemID === item.locationID;
}

function assemblyNetworkStatePending(item, options?) {
  return deployment().hasPendingAssemblyStateTransition(item.itemID, options) ||
    Boolean(readSuiAssemblyStatusIntent(item)) ||
    require("./storageNetworkBindingRuntime").isStorageNetworkBindingFenced(item.itemID);
}

/** Use persisted connections only. A nearest-node candidate is never a resource binding. */
function resolveCreationResourceNodeBinding(item, findItem = itemStore.findItemById) {
  if (!isAnchoredCreationResourceAssembly(item) || Number(item.typeID) === NETWORK_NODE_TYPE_ID || retainedNodeID(item)) return null;
  const chain = isSuiAssemblyStateAuthoritative();
  const tracked = chain ? trackedNodeID(item.itemID) : 0;
  const approved = storageNetworkBinding(item);
  if (approved.kind === "invalid") return null;
  const saved = info(item)[ENERGY_INFO_KEY];
  let networkNodeID: number;
  let bindingRevision: number;
  if (approved.kind === "confirmed") {
    networkNodeID = positiveID(approved.state.networkNodeID);
    if (!chain || tracked !== networkNodeID) return null;
    bindingRevision = approved.state.revision;
  } else {
    const savedID = positiveID(saved?.networkNodeID);
    if (chain && (!tracked || (savedID && savedID !== tracked) || (!savedID && saved?.autoConnect === false))) return null;
    networkNodeID = chain ? tracked : savedID;
    bindingRevision = chain ? 0 : positiveID(saved?.revision);
  }
  const node = networkNodeID ? findItem(networkNodeID) : null;
  if (!isAnchoredCreationResourceAssembly(node) || Number(node.typeID) !== NETWORK_NODE_TYPE_ID ||
      !eligible(item, node) || !boundGridEligible(item, node, approved)) return null;
  const deploymentKey = chain ? require("./networkNodeFuelRuntime").readSuiNetworkNodeFuel(node)?.deploymentKey ?? null : "local";
  const identity = [approved.kind === "confirmed" ? approved.state.deploymentKey : null,
    bindingRevision, energyIdentity(item), energyIdentity(node)];
  return { networkNodeID, bindingRevision, deploymentKey,
    identityKey: JSON.stringify([chain, ...identity]),
    bindingKey: deploymentKey ? JSON.stringify([deploymentKey, ...identity]) : null };
}

export function getCreationResourceNodeBinding(assemblyID: number) {
  return resolveCreationResourceNodeBinding(itemStore.findItemById(assemblyID));
}

function readVerifiedCreationMemberOnline(item, binding: NonNullable<ReturnType<typeof resolveCreationResourceNodeBinding>>,
    nodeObservation: CreationResourceObservation | undefined) {
  const observation = readSuiCreationResourceObservation(item);
  if (observation?.networkNodeID === binding.networkNodeID && observation.bindingRevision === binding.bindingRevision &&
      observation.deploymentKey === binding.deploymentKey && nodeObservation?.deploymentKey === binding.deploymentKey &&
      observation.nodeObjectID === nodeObservation.objectID && nodeObservation.connectedObjects?.has(observation.objectID)) {
    return observation.online;
  }
}

export function getCreationResourceGrid(networkNodeID: number) {
  const node = itemStore.findItemById(networkNodeID);
  if (!isAnchoredCreationResourceAssembly(node) || Number(node.typeID) !== NETWORK_NODE_TYPE_ID) return null;
  const chain = isSuiAssemblyStateAuthoritative();
  const fuelRuntime = require("./networkNodeFuelRuntime");
  const chainFuel = fuelRuntime.readSuiNetworkNodeFuel(node);
  const nodeObservation = chain ? readSuiCreationResourceObservation(node) : undefined;
  const chainEnergyState = chain && readSuiNetworkNodeEnergy(node);
  let online: boolean | undefined;
  if (!assemblyNetworkStatePending(node)) {
    if (chain) {
      if (nodeObservation && chainEnergyState && chainFuel && !chainFuel.pending &&
          chainFuel.deploymentKey === nodeObservation.deploymentKey && freshResourceObservation(chainFuel.observedAtMs) &&
          freshResourceObservation(chainEnergyState.observedAtMs)) {
        online = nodeObservation.online && chainEnergyState.currentEnergyProduction > 0 && chainFuel.quantity > 0;
      }
    } else if (!chainFuel) online = nodeOnline(node);
  }
  const members = itemStore.listSystemSpaceItems(node.locationID).flatMap(item => {
    if (item.ownerID !== node.ownerID || item.itemID === node.itemID) return [];
    const binding = resolveCreationResourceNodeBinding(item);
    if (binding?.networkNodeID !== networkNodeID || !binding.bindingKey) return [];
    let memberOnline: boolean | undefined;
    if (!assemblyNetworkStatePending(item)) {
      memberOnline = chain ? readVerifiedCreationMemberOnline(item, binding, nodeObservation) :
        deployment().readConstructionState(item).assemblyStatus === 2;
    }
    return [{ item, bindingKey: binding.bindingKey, online: memberOnline }];
  }).sort((a, b) => a.item.itemID - b.item.itemID);
  return { node, nodeOnline: online, members };
}
function waitingForNodeEnergyObservation(node, observed) {
  return Boolean(node && !observed && require("./suiAssemblyState").isSuiAssemblyStateAuthoritative() &&
    require("./networkNodeFuelRuntime").readSuiNetworkNodeFuel(node)?.quantity !== 0 &&
    !deployment().isAssemblyActivationPending(node) && deployment().readConstructionState(node)?.assemblyStatus === 2);
}
function energyUsed(view, nodeID, excludedID = 0) {
  return view.items.reduce((total, item) => total + (Number(item.itemID) !== excludedID &&
    view.bindings.get(Number(item.itemID)) === nodeID && deployment().readConstructionState(item).assemblyStatus === 2
    && !retainedNodeID(item)
    ? view.costs.get(Number(item.typeID)) : 0), 0);
}

/** A releasing chain object still appears in the Node's observed on-chain total. */
function observedReleaseIncludesPower(item, nodeID, observed) {
  return Boolean(observed && getAssemblyRelocationState(item).phase === "unanchoring" &&
    trackedNodeID(item.itemID) === Number(nodeID));
}

function relocationEnergyUsed(view, node, excludedID = 0, observed = readSuiNetworkNodeEnergy(node)) {
  if (!node) return 0;
  return (view.retained ?? []).reduce((total, { item, nodeID, cost }) => total + (
    Number(item.itemID) !== excludedID && nodeID === Number(node.itemID) && boundGridEligible(item, node) &&
      !observedReleaseIncludesPower(item, nodeID, observed) ? cost : 0), 0);
}

function pendingOnlineEnergy(view, nodeID, excludedID = 0) {
  const state = require("./suiAssemblyState");
  return view.items.reduce((total, item) => total + (
    Number(item.itemID) !== excludedID && view.bindings.get(Number(item.itemID)) === nodeID &&
      !retainedNodeID(item) && state.readSuiAssemblyStatusIntent(item)?.targetStatus === 2
      ? view.costs.get(Number(item.typeID)) : 0), 0);
}

function getNetworkNodeRelocationReservedEnergy(nodeID, excludedAssemblyID = 0, observed?: SuiAssemblyEnergyState) {
  const view = snapshot();
  const node = view.nodes.find(candidate => Number(candidate.itemID) === Number(nodeID));
  return relocationEnergyUsed(view, node, Number(excludedAssemblyID), observed);
}

function getRelocationPowerNodeID(item, position = item?.spaceState?.position): number {
  if (!completed(item) || Number(item.typeID) === NETWORK_NODE_TYPE_ID || !position ||
      deployment().readConstructionState(item).assemblyStatus !== 2 ||
      deployment().isAssemblyActivationPending(item)) return 0;

  const view = snapshot();
  const itemID = Number(item.itemID), stored = info(item)[ENERGY_INFO_KEY];
  const binding = storageNetworkBinding(item);
  if (binding.kind === "invalid" || binding.kind === "confirmed" && binding.state.networkNodeID === null) return 0;
  const relocation = getAssemblyRelocationState(item);
  const retainedID = retainedNodeID(item), trackedID = trackedNodeID(itemID);
  if (relocation.phase !== "anchored" && !retainedID) return 0;
  const boundID = binding.kind === "confirmed" ? binding.state.networkNodeID :
    retainedID || trackedID || positiveID(stored?.networkNodeID) || view.bindings.get(itemID);
  const candidatePose = { ...item, spaceState: { ...item.spaceState, position } };
  const nearby = view.nodes.filter(node => boundGridEligible(item, node, binding) && boundGridEligible(candidatePose, node, binding) &&
    (nodeOnline(node) || Number(node.itemID) === retainedID &&
      waitingForNodeEnergyObservation(node, readSuiNetworkNodeEnergy(node))));
  // Bind to the same source through the whole displacement. Unbound local
  // assemblies may pick a source at release if automatic connection is allowed.
  const node = boundID ? nearby.find(node => Number(node.itemID) === boundID)
    : stored?.autoConnect === false ? null : nearby.sort((a, b) => distance(item, a) - distance(item, b) || a.itemID - b.itemID)[0];
  if (!node) return 0;

  const observed = readSuiNetworkNodeEnergy(node);
  const chain = require("./suiAssemblyState");
  const hasChainEnergyRequirement = view.costs.has(Number(item.typeID));
  const nodeID = Number(node.itemID);
  // The worker invalidates its aggregate after releasing the old chain draw.
  // Keep the existing lease while the replacement observation is in flight.
  if (chain.isSuiAssemblyStateAuthoritative() && !observed) return retainedID === nodeID ? nodeID : 0;
  if (hasChainEnergyRequirement && !isAssemblyEnergyConfigLoaded()) return retainedID === nodeID ? nodeID : 0;
  const cost = view.costs.get(Number(item.typeID)) ?? 0;
  if (!cost) return nodeID;
  const alreadyReservedOnChain = Boolean(observed && trackedID === nodeID &&
    (relocation.phase === "unanchoring" || (relocation.phase === "anchored" && !chain.readSuiAssemblyStatusIntent(item))));
  const demand = (observed?.energyUsed ?? energyUsed(view, nodeID, itemID)) +
    temporaryEnergyHeld(nodeID) + relocationEnergyUsed(view, node, itemID, observed) +
    (observed ? pendingOnlineEnergy(view, nodeID, itemID) : 0) +
    (alreadyReservedOnChain ? 0 : cost);
  return demand <= (observed?.currentEnergyProduction ?? getNetworkNodeEnergyCapacity(node.typeID)) ? nodeID : 0;
}

function reconcileRelocationPower(view = snapshot()) {
  const remaining = new Map<number, number>();
  for (const { item, nodeID, cost } of view.retained) {
    const node = view.nodes.find(node => Number(node.itemID) === nodeID);
    const observed = readSuiNetworkNodeEnergy(node);
    // A restart or chain reset may briefly invalidate the cached observation.
    const validGrid = node && boundGridEligible(item, node);
    if (validGrid && waitingForNodeEnergyObservation(node, observed)) continue;
    if (!remaining.has(nodeID)) {
      const production = nodeOnline(node) ? observed?.currentEnergyProduction ?? getNetworkNodeEnergyCapacity(node.typeID) : 0;
      remaining.set(nodeID, production - (observed?.energyUsed ?? energyUsed(view, nodeID)) - temporaryEnergyHeld(nodeID));
    }
    const available = remaining.get(nodeID) ?? 0;
    const alreadyReserved = observedReleaseIncludesPower(item, nodeID, observed);
    const effectiveCost = alreadyReserved ? 0 : cost;
    if (!validGrid || !nodeOnline(node) || (cost > 0 && available < effectiveCost)) {
      const result = require("./smartAssemblyRelocationRuntime").dropRelocationPower(item.itemID, getAssemblyRelocationState(item).revision);
      if (result?.success === false && result.errorMsg !== "ASSEMBLY_RELOCATION_STALE") {
        throw new Error(`Cannot drop relocation power for assembly ${item.itemID}: ${result.errorMsg}`);
      }
    } else {
      remaining.set(nodeID, available - effectiveCost);
    }
  }
}

function temporaryEnergyHeld(nodeID, nowMs = Date.now()) {
  return Math.max(
    0,
    Number(require("./networkNodeEnergyHoldRuntime")
      .getNetworkNodeHeldEnergy(nodeID, nowMs)) || 0,
  );
}

function getNetworkNodeRelocationBlocker(item): string | null {
  if (Number(item?.typeID) !== NETWORK_NODE_TYPE_ID) return null;
  const nodeID = Number(item.itemID);
  if (require("./remoteSystemScanRuntime").hasActiveNetworkNodeScan(nodeID)) return "NETWORK_NODE_HAS_ACTIVE_SCAN";
  if (require("./networkNodeEnergyHoldRuntime").listNetworkNodeEnergyHolds(nodeID).length > 0) {
    return "NETWORK_NODE_HAS_ENERGY_HOLDS";
  }
  const fuel = require("./networkNodeFuelRuntime");
  return fuel.hasPendingNetworkNodeFuelTransaction(nodeID) || fuel.readSuiNetworkNodeFuelIntent(item)
    ? "NETWORK_NODE_FUEL_TRANSACTION_PENDING" : null;
}

function hasSupplementalNetworkBindingDependencies(item): boolean {
  const binding = readSupplementalNetworkBinding(item);
  if (binding.kind === "invalid" || (binding.kind === "confirmed" && binding.state.links.length > 0)) return true;
  if (Number(item?.typeID) !== NETWORK_NODE_TYPE_ID) return false;
  const nodeID = Number(item.itemID);
  const readDeploymentKey = supplementalDeploymentReader();
  return itemStore.listContainerItems(null, item.locationID, 0, { readOnly: true }).some(candidate => {
    const additional = readSupplementalNetworkBinding(candidate);
    if (additional.kind !== "confirmed" || additional.state.links.length === 0) return false;
    const stock = readStorageNetworkBinding(candidate, additional.state.deploymentKey);
    const deploymentKey = readDeploymentKey(stock.kind === "confirmed" ? stock.state.assemblyKind : undefined);
    if (deploymentKey && deploymentKey !== additional.state.deploymentKey) return false;
    if (additional.state.links.some(link => link.networkNodeID === nodeID)) return true;
    return (stock.kind === "confirmed" ? stock.state.networkNodeID : trackedNodeID(candidate.itemID)) === nodeID;
  });
}

function canRestoreLocalAssemblyPower(item): boolean {
  if (Number(item.typeID) === NETWORK_NODE_TYPE_ID) {
    return require("./networkNodeFuelRuntime").calculateNetworkNodeFuelBurn(item).state.quantity > 0;
  }
  return !getAssemblyEnergyRequirements(components()).some(row => row.typeID === Number(item.typeID));
}

function getPowerUsageLevel(online, energyUsed, energyProduction, overLimit = false) {
  if (overLimit || energyUsed > energyProduction) return "over_limit";
  if (!online || energyProduction <= 0) return "offline";
  const ratio = energyProduction > 0 ? energyUsed / energyProduction : 0;
  if (ratio <= MEDIUM_POWER_USAGE_RATIO) return "low";
  if (ratio <= HIGH_POWER_USAGE_RATIO) return "medium";
  return "high";
}

function buildNetworkNodeOperationalStatus(node, view, options: Record<string, any> = {}) {
  const fuelRuntime = require("./networkNodeFuelRuntime");
  const fuel = fuelRuntime.readNetworkNodeFuelState(node);
  const fuelVolume = fuel.typeID > 0
    ? Math.max(0, Number(require("../inventory/itemStore").getInventoryItemUnitVolume({ typeID: fuel.typeID })))
    : 0;
  const fuelCapacityVolume = fuelRuntime.getNetworkNodeFuelAttributes().fuelMaxCapacityVolume;
  const fuelUsedVolume = fuel.quantity * fuelVolume;
  const fuelRatio = fuelCapacityVolume > 0 ? fuelUsedVolume / fuelCapacityVolume : 0;
  const observed = readSuiNetworkNodeEnergy(node);
  const maxEnergy = observed?.maxEnergy ?? getNetworkNodeEnergyCapacity(node.typeID);
  const online = nodeOnline(node);
  const energyProduction = observed?.currentEnergyProduction ?? (online ? maxEnergy : 0);
  const assemblyEnergyUsed = observed?.energyUsed ?? energyUsed(view, Number(node.itemID));
  const relocationReservedEnergy = relocationEnergyUsed(view, node, 0, observed);
  const heldEnergy = temporaryEnergyHeld(Number(node.itemID));
  const actualEnergyUsed = assemblyEnergyUsed + relocationReservedEnergy + heldEnergy;
  const reportedEnergyUsed = Math.max(actualEnergyUsed, Number(options.projectedEnergyUsed) || 0);
  const overLimit = options.errorCode === "NETWORK_NODE_ENERGY_EXCEEDED" ||
    reportedEnergyUsed > energyProduction;
  const usageRatio = energyProduction > 0
    ? reportedEnergyUsed / energyProduction
    : (reportedEnergyUsed > 0 ? null : 0);
  const fuelLevel = fuel.quantity <= 0 ? "empty" : fuelRatio <= LOW_FUEL_RATIO ? "low" : "normal";
  const powerUsageLevel = getPowerUsageLevel(online, reportedEnergyUsed, energyProduction, overLimit);
  const activeFlags = [
    ...(fuelLevel === "empty" ? ["FUEL_EMPTY"] : fuelLevel === "low" ? ["FUEL_LOW"] : []),
    `POWER_USAGE_${powerUsageLevel.toUpperCase()}`,
    ...(overLimit ? ["POWER_LIMIT_EXCEEDED"] : []),
  ];
  return {
    fuel: {
      level: fuelLevel,
      low: fuelLevel === "empty" || fuelLevel === "low",
      typeID: fuel.typeID,
      quantity: fuel.quantity,
      capacityVolume: fuelCapacityVolume,
      usedVolume: fuelUsedVolume,
      fillRatio: fuelRatio,
    },
    power: {
      usageLevel: powerUsageLevel,
      usageRatio,
      energyUsed: reportedEnergyUsed,
      actualEnergyUsed,
      assemblyEnergyUsed,
      relocationReservedEnergy,
      temporaryEnergyHeld: heldEnergy,
      energyProduction,
      maxEnergy,
      energyAvailable: Math.max(0, energyProduction - actualEnergyUsed),
      overLimit,
    },
    activeFlags,
    ...(options.errorCode ? {
      error: {
        code: String(options.errorCode),
        requestedAssemblyID: positiveID(options.requestedAssemblyID) || null,
        requestedEnergy: Math.max(0, Number(options.requestedEnergy) || 0),
      },
    } : {}),
  };
}

function publishNetworkNodeOperationalStatus(nodeID, options: Record<string, any> = {}) {
  const view = snapshot();
  const node = view.nodes.find(candidate => Number(candidate.itemID) === Number(nodeID));
  if (!node) return { success: false as const, errorMsg: "ASSEMBLY_NOT_FOUND" };
  const status = buildNetworkNodeOperationalStatus(node, view, options);
  // The journal records band transitions, not every fuel tick or energy-unit
  // change. Exact counters remain available from getNetworkNodeEnergyStatus.
  const signalStatus = {
    fuel: {
      level: status.fuel.level,
      low: status.fuel.low,
      typeID: status.fuel.typeID,
    },
    power: {
      usageLevel: status.power.usageLevel,
      overLimit: status.power.overLimit,
    },
    activeFlags: status.activeFlags,
    ...(status.error ? { error: status.error } : {}),
  };
  try {
    const published = require("./smartAssemblyRequestRuntime").publishAssemblyStatusSignal(
      Number(node.itemID),
      "network_node.resources",
      signalStatus,
      { ownerID: Number(node.ownerID), actorAssemblyID: Number(node.itemID) },
    );
    return { ...published, status };
  } catch (error) {
    return { success: false as const, errorMsg: "ASSEMBLY_SIGNAL_PUBLISH_FAILED", status };
  }
}
function writeBinding(item, networkNodeID, autoConnect) {
  const previous = info(item)[ENERGY_INFO_KEY];
  if (previous?.networkNodeID === networkNodeID && previous?.autoConnect === autoConnect) return { success: true, data: item };
  const previousNodeID = positiveID(previous?.networkNodeID);
  // A detached or replaced binding must not revive old fitted claims after a restart.
  const pilot = isSmartNetworkResourceRecipient(item);
  const durable = previousNodeID !== networkNodeID && (previousNodeID > 0 || pilot);
  const write = () => itemStore.updateInventoryItem(item.itemID, current => {
    const latest = info(current);
    const currentBinding = latest[ENERGY_INFO_KEY];
    const revision = positiveID(currentBinding?.revision) + Number(positiveID(currentBinding?.networkNodeID) !== networkNodeID);
    if (!Number.isSafeInteger(revision)) throw new Error("Network Node binding revision is outside the local range");
    return { ...current, customInfo: JSON.stringify({ ...latest,
      [ENERGY_INFO_KEY]: { networkNodeID, autoConnect, ...(revision ? { revision } : {}) },
    }) };
  }, { durable });
  if (!pilot) return write();
  return require("./smartAssemblyResourceSharing").runWithSmartNetworkResourceAdmission(
    [previousNodeID, networkNodeID].filter(Boolean), write,
    () => ({ success: false as const, errorMsg: "SMART_NETWORK_RESOURCE_STATE_UNAVAILABLE" }),
  );
}

/** Local-only fallback; the chain worker owns projection and explicit power-loss requests. */
function reconcileNetworkNodeEnergy() {
  // Notifications and energy reads must not turn a confirmed chain observation
  // into an offline request based on a graph that has not been refreshed yet.
  // Explicit connection writes remain available; the worker resolves initial
  // bindings and cascades fuel exhaustion through confirmed chain transitions.
  if (reconciling) return;
  reconciling = true;
  try {
    const view = snapshot();
    if (require("./suiAssemblyState").isSuiAssemblyStateAuthoritative()) {
      reconcileRelocationPower(view);
      return;
    }
    const remaining = new Map<number, number>(view.nodes.map(node => [
      Number(node.itemID),
      nodeOnline(node)
        ? Math.max(0, getNetworkNodeEnergyCapacity(node.typeID) - temporaryEnergyHeld(node.itemID))
        : 0,
    ]));
    for (const item of view.items) {
      if (Number(item.typeID) === NETWORK_NODE_TYPE_ID || readStorageNetworkBinding(item).kind !== "absent") continue;
      const nodeID = view.bindings.get(Number(item.itemID)) || 0;
      const result = writeBinding(item, nodeID, info(item)[ENERGY_INFO_KEY]?.autoConnect !== false);
      if (!result.success) throw new Error(`Cannot save assembly ${item.itemID} energy connection`);
      if (deployment().readConstructionState(item).assemblyStatus !== 2) continue;
      const cost = view.costs.get(Number(item.typeID));
      const node = view.nodes.find(node => Number(node.itemID) === nodeID);
      if (!nodeID || !nodeOnline(node) || (isAssemblyEnergyConfigLoaded() && remaining.get(nodeID) < cost)) {
        if (nodeID && node && isAssemblyEnergyConfigLoaded() && remaining.get(nodeID) < cost) {
          publishNetworkNodeOperationalStatus(nodeID, {
            errorCode: "NETWORK_NODE_ENERGY_EXCEEDED",
            requestedAssemblyID: item.itemID,
            requestedEnergy: cost,
            projectedEnergyUsed: getNetworkNodeEnergyCapacity(node.typeID) - remaining.get(nodeID) + cost,
          });
        }
        const offline = deployment().offlineAssemblyForFuelDepletion(item.itemID);
        if (!offline.success) throw new Error(`Cannot take unpowered assembly ${item.itemID} offline`);
      } else remaining.set(nodeID, remaining.get(nodeID) - cost);
    }
    if (view.retained.length) reconcileRelocationPower();
  } finally { reconciling = false; }
}

/** Called at prepare and commit; pending operations never reserve or double-charge energy. */
function validateAssemblyOnline(item) {
  if (deployment().isAssemblyActivationPending(item)) return { success: false as const, errorMsg: "ASSEMBLY_ACTIVATING" };
  if (isAssemblyRelocationSuspended(item)) return { success: false as const, errorMsg: "ASSEMBLY_OFFLINE" };
  if (require("./storageNetworkBindingRuntime").isStorageNetworkBindingFenced(Number(item.itemID))) {
    return { success: false as const, errorMsg: "STORAGE_BINDING_PENDING" };
  }
  const view = snapshot();
  if (Number(item.typeID) === NETWORK_NODE_TYPE_ID || !view.costs.has(Number(item.typeID))) return { success: true as const };
  if (!isAssemblyEnergyConfigLoaded()) return { success: false as const, errorMsg: "NETWORK_NODE_ENERGY_CONFIG_UNAVAILABLE" };
  const nodeID = view.bindings.get(Number(item.itemID));
  if (!nodeID) return { success: false as const, errorMsg: "NETWORK_NODE_CONNECTION_REQUIRED" };
  const node = view.nodes.find(node => Number(node.itemID) === nodeID);
  const observed = readSuiNetworkNodeEnergy(node);
  if (require("./suiAssemblyState").isSuiAssemblyStateAuthoritative() && !observed) {
    return { success: false as const, errorMsg: "NETWORK_NODE_ENERGY_STATE_UNAVAILABLE" };
  }
  if (!nodeOnline(node)) return { success: false as const, errorMsg: "NETWORK_NODE_OFFLINE" };
  // A confirmed online assembly already has its reservation. Pending local
  // transitions do not prove that the chain has reserved or released anything.
  if (observed && deployment().readConstructionState(item).assemblyStatus === 2 &&
      !require("./suiAssemblyState").readSuiAssemblyStatusIntent(item)) {
    publishNetworkNodeOperationalStatus(nodeID);
    return { success: true as const };
  }
  // Native commits can queue online requests before the worker submits them.
  // Hold their cost for admission only; the displayed total stays chain-derived.
  const pendingEnergy = observed ? pendingOnlineEnergy(view, nodeID, Number(item.itemID)) : 0;
  const relocationReservedEnergy = relocationEnergyUsed(view, node, Number(item.itemID), observed);
  const heldEnergy = temporaryEnergyHeld(nodeID);
  const available = observed ? Math.max(0,
    observed.currentEnergyProduction - observed.energyUsed - pendingEnergy - relocationReservedEnergy - heldEnergy)
    : getNetworkNodeEnergyCapacity(node.typeID) - heldEnergy - relocationReservedEnergy -
      energyUsed(view, nodeID, Number(item.itemID));
  if (view.costs.get(Number(item.typeID)) > available) {
    publishNetworkNodeOperationalStatus(nodeID, {
      errorCode: "NETWORK_NODE_ENERGY_EXCEEDED",
      requestedAssemblyID: item.itemID,
      requestedEnergy: view.costs.get(Number(item.typeID)),
      projectedEnergyUsed: (observed?.energyUsed ?? energyUsed(view, nodeID, Number(item.itemID))) +
        pendingEnergy + relocationReservedEnergy + heldEnergy + view.costs.get(Number(item.typeID)),
    });
    return { success: false as const, errorMsg: "NETWORK_NODE_ENERGY_EXCEEDED" };
  }
  publishNetworkNodeOperationalStatus(nodeID);
  return { success: true as const };
}
function getAssemblyEnergyState(itemID) {
  const view = snapshot();
  const retained = view.retained.find(({ item }) => Number(item.itemID) === Number(itemID));
  const item = retained?.item ?? view.items.find(item => Number(item.itemID) === Number(itemID));
  const nodeID = retained?.nodeID ?? view.bindings.get(Number(itemID)) ?? 0;
  const cost = item ? view.costs.get(Number(item.typeID)) ?? 0 : 0;
  const node = view.nodes.find(node => Number(node.itemID) === nodeID);
  const powered = item && node && boundGridEligible(item, node) && nodeOnline(node);
  return { networkNodeID: nodeID, energyRequired: cost, energyUsed: powered && deployment().readConstructionState(item).assemblyStatus === 2 ? cost : 0 };
}
function validateNode(characterID, nodeID) {
  if (!positiveID(characterID)) return { success: false as const, errorMsg: "ACCESS_DENIED" };
  const node = itemStore.findItemById(positiveID(nodeID));
  if (!node || Number(node.typeID) !== NETWORK_NODE_TYPE_ID || !completed(node)) return { success: false as const, errorMsg: "ASSEMBLY_NOT_FOUND" };
  if (Number(node.ownerID) !== Number(characterID)) return { success: false as const, errorMsg: "ASSEMBLY_ACCESS_DENIED" };
  if (isAssemblyRelocationSuspended(node)) return { success: false as const, errorMsg: "ASSEMBLY_OFFLINE" };
  if (deployment().isAssemblyActivationPending(node)) return { success: false as const, errorMsg: "ASSEMBLY_ACTIVATING" };
  return { success: true as const, node };
}

type SmartNetworkLink = "valid" | "other_node" | "disconnected" | "unverified";
type SmartNetworkLinkStatus = "online" | "offline" | "disconnected";

function linkToNode(boundID: number | undefined, nodeID: number): SmartNetworkLink {
  return boundID === nodeID ? "valid" : boundID ? "other_node" : "disconnected";
}

function readTacticalCreationLink(
  item, nodeID: number, chain: boolean, assemblyLink: SmartNetworkLink, readOptions: { readOnly: true; nowMs: number },
): { state: SmartNetworkLink | null; online?: boolean } {
  if (!isSmartNetworkResourceRecipient(item)) return { state: null };
  if (assemblyNetworkStatePending(item, readOptions)) return { state: "unverified" };
  const binding = resolveCreationResourceNodeBinding(item);
  if (!binding) return { state: assemblyLink === "unverified" ? "unverified" : "disconnected" };
  const state = linkToNode(binding.networkNodeID, nodeID);
  if (!chain) return { state, online: state === "valid" };
  const source = itemStore.findItemById(binding.networkNodeID);
  if (!source || !binding.bindingKey || assemblyNetworkStatePending(source, readOptions)) return { state: "unverified" };
  const nodeObservation = readSuiCreationResourceObservation(source);
  const memberOnline = readVerifiedCreationMemberOnline(item, binding, nodeObservation);
  if (memberOnline === undefined) return { state: "unverified" };
  return { state, online: state === "valid" && memberOnline && nodeObservation?.online === true };
}

/** Read the tactical topology without settling fuel, reconciling bindings or publishing status. */
export function getSmartNetworkLinks(characterID: number, nodeID: number, systemID: number) {
  const access = validateNode(characterID, nodeID);
  if (!access.success) return access.errorMsg === "ASSEMBLY_OFFLINE" ?
    { success: false as const, errorMsg: "ASSEMBLY_RELOCATION_NOT_ANCHORED" } : access;
  const node = access.node;
  if (positiveID(systemID) !== Number(node.locationID)) {
    return { success: false as const, errorMsg: "ASSEMBLY_NOT_IN_CURRENT_SYSTEM" };
  }
  const view = snapshot(systemID);
  const chain = isSuiAssemblyStateAuthoritative();
  const componentsByType = chain ? new Map(view.componentRows.map(row => [Number(row.typeID ?? row._key), row])) : null;
  const readSupplementalDeploymentKey = supplementalDeploymentReader();
  const nowMs = Date.now();
  const readOptions = { readOnly: true as const, nowMs };
  const nodeIsOnline = !assemblyNetworkStatePending(node, readOptions) && readNetworkNodeOnline(node, chain, nowMs) === true;
  const nodes = new Map<number, any>(view.nodes.map(item => [Number(item.itemID), item]));
  const retained = new Map<number, number>(view.retained.map(({ item, nodeID: retainedID }) => [Number(item.itemID), retainedID]));
  const assets = view.deployed.flatMap(item => {
    const itemID = Number(item.itemID), typeID = Number(item.typeID);
    if (typeID === NETWORK_NODE_TYPE_ID || !view.costs.has(typeID) || !radarEligible(item, node)) return [];
    const binding = storageNetworkBinding(item);
    const retainedSource = nodes.get(retained.get(itemID));
    const keepingPower = retainedSource && boundGridEligible(item, retainedSource, binding);
    const boundID = keepingPower ? Number(retainedSource.itemID) : view.bindings.get(itemID);
    const trackedID = chain ? trackedNodeID(itemID) : 0;
    const local = info(item)[ENERGY_INFO_KEY];
    const detached = binding.kind === "confirmed" ? binding.state.networkNodeID === null :
      !positiveID(local?.networkNodeID) && local?.autoConnect === false;
    const awaitingWorldBinding = chain && (boundID ? trackedID !== boundID :
      !trackedID && !detached && !isAssemblyRelocationSuspended(item));
    const activationPending = deployment().isAssemblyActivationPending(item);
    const assemblyLink = !keepingPower && (binding.kind === "invalid" || awaitingWorldBinding ||
      activationPending || (chain && assemblyNetworkStatePending(item, readOptions)))
      ? "unverified" : linkToNode(boundID, nodeID);
    const supplemental = chain && !keepingPower && assemblyLink === "other_node" &&
      binding.kind === "confirmed" && readSupplementalNetworkNodeIDs(
        item, binding.state, componentsByType.get(typeID), readSupplementalDeploymentKey, nowMs,
        id => id === nodeID ? node : null,
      ).length > 0;
    const sameOwner = item.ownerID === node.ownerID;
    if (!sameOwner && assemblyLink !== "valid" && !supplemental) return [];
    const assemblyStatus = deployment().readConstructionState(item).assemblyStatus;
    const creation = readTacticalCreationLink(item, nodeID, chain, assemblyLink, readOptions);
    const powerOrNetworkLinked = assemblyLink === "valid" || supplemental;
    const connected = powerOrNetworkLinked || creation.state === "valid";
    const online = nodeIsOnline && assemblyStatus === 2 && !activationPending && (powerOrNetworkLinked || creation.online);
    const linkStatus: SmartNetworkLinkStatus = online ? "online" : connected ? "offline" : "disconnected";
    return [{ itemID, typeID,
      name: item.itemName || itemStore.getItemMetadata(typeID)?.name || `Assembly ${itemID}`,
      assemblyStatus,
      distanceMeters: distance(item, node), relativePosition: relativePosition(item, node),
      networkNodeID: assemblyLink === "valid" || (sameOwner && assemblyLink === "other_node") ? boundID : null,
      assemblyLink, creationLink: creation.state, linkStatus,
      ...(supplemental ? { networkLink: "valid" as const } : {}),
    }];
  }).sort((left, right) => left.distanceMeters - right.distanceMeters || left.itemID - right.itemID);
  return { success: true as const, data: { networkNodeID: nodeID, radiusMeters: NETWORK_NODE_RADIUS_METERS, assets } };
}

export type AssemblyMapEnergyLink = {
  kind: "power" | "creation" | "network";
  nodeID: number;
  online: boolean | undefined;
  retained?: true;
};

type AssemblyMapEnergy = {
  online: boolean | undefined;
  links: AssemblyMapEnergyLink[];
  invalidPowerNodeID?: number | null;
};

function isSupplementalNetworkEndpoint(item, nowMs: number) {
  const state = deployment().readConstructionState(item);
  return item?.flagID === 0 && item.spaceState?.systemID === item.locationID &&
    item.spaceState?.mode === "STOP" && completed(item, state) && state.ownerID === item.ownerID &&
    !isAssemblyRelocationSuspended(item) && !deployment().isAssemblyActivationPending(item) &&
    (!Number.isFinite(item.expiresAtMs) || item.expiresAtMs > nowMs);
}

function readSupplementalNetworkNodeIDs(
  item, primary: StorageNetworkBindingState, component, readDeploymentKey: ReturnType<typeof supplementalDeploymentReader>,
  nowMs: number, findItem: (itemID: number) => any,
): number[] {
  const { assemblyKind: kind = "storage_unit", deploymentKey, revision } = primary;
  const supplemental = readSupplementalNetworkBinding(item, deploymentKey);
  const typeId = Number(item.typeID);
  if (supplemental.kind !== "confirmed" || supplemental.state.links.length === 0 || supplemental.state.revision !== revision ||
      networkBindingKindForAssembly({ kind: componentAssemblyKind(component), typeId }) !== kind ||
      readDeploymentKey(kind) !== deploymentKey || !isSupplementalNetworkEndpoint(item, nowMs)) return [];

  return supplemental.state.links.flatMap(link => {
    const peer = findItem(link.networkNodeID);
    if (link.networkNodeID === primary.networkNodeID || peer?.typeID !== NETWORK_NODE_TYPE_ID ||
        peer.ownerID !== link.networkNodeOwnerID || !isSupplementalNetworkEndpoint(peer, nowMs) ||
        !radarEligible(item, peer)) return [];
    return [link.networkNodeID];
  });
}

function readNetworkNodeOnline(node, chain: boolean, nowMs: number): boolean | undefined {
  const fuel = require("./networkNodeFuelRuntime");
  const confirmedFuel = fuel.readSuiNetworkNodeFuel(node);
  if (isAssemblyRelocationSuspended(node) || deployment().isAssemblyActivationPending(node) ||
      deployment().readConstructionState(node)?.assemblyStatus === 1 || confirmedFuel?.quantity === 0) return false;
  if (chain) {
    const energy = readSuiNetworkNodeEnergy(node);
    return energy ? energy.currentEnergyProduction > 0 : undefined;
  }
  return (confirmedFuel?.quantity ?? fuel.calculateNetworkNodeFuelBurn(node, nowMs).state.quantity) > 0;
}

/** Read effective power and committed links without settling fuel or choosing candidate nodes. */
export function readAssemblyMapEnergy(
  items: readonly any[], findItem: (itemID: number) => any, nowMs: number,
): Map<number, AssemblyMapEnergy> {
  const chain = isSuiAssemblyStateAuthoritative();
  const componentRows = components();
  const requiresNode = new Set<number>(getAssemblyEnergyRequirements(componentRows).map(row => row.typeID));
  const componentsByType = chain ? new Map(componentRows.map(row => [Number(row.typeID ?? row._key), row])) : null;
  const readSupplementalDeploymentKey = supplementalDeploymentReader();
  const nodeStates = new Map<number, boolean | undefined>();
  const readNodeOnline = (node): boolean | undefined => {
    const nodeID = Number(node.itemID);
    if (nodeStates.has(nodeID)) return nodeStates.get(nodeID);
    const online = readNetworkNodeOnline(node, chain, nowMs);
    nodeStates.set(nodeID, online);
    return online;
  };

  const states = new Map<number, AssemblyMapEnergy>();
  for (const item of items) {
    const state = deployment().readConstructionState(item);
    const relocation = getAssemblyRelocationState(item);
    const activationPending = deployment().isAssemblyActivationPending(item);
    const canRun = state?.assemblyStatus === 2 && relocation.phase === "anchored" && !activationPending;
    const result: AssemblyMapEnergy = { online: canRun, links: [] };
    states.set(Number(item.itemID), result);
    if (Number(item.typeID) === NETWORK_NODE_TYPE_ID) {
      result.online = readNodeOnline(item);
      continue;
    }
    const unanchored = relocation.phase === "unanchored";
    const retainedID = unanchored ? positiveID(relocation.retainedPowerNodeID) : 0;
    const requiresGrid = requiresNode.has(Number(item.typeID));
    if ((!requiresGrid && !retainedID) || (!unanchored && relocation.phase !== "anchored")) continue;
    const tracksBindingOnChain = chain && requiresGrid;
    // A pending or previous-deployment release cannot attest to a current lease.
    if (unanchored && relocation.pendingChain) continue;
    if (unanchored && (tracksBindingOnChain || relocation.chainDeploymentKey) &&
        (!tracksBindingOnChain || !relocation.chainDeploymentKey || !Number.isSafeInteger(relocation.chainRevision) ||
          relocation.chainDeploymentKey !== require("./suiAssemblySync").getSuiAssemblyRelocationDeploymentKey(item.typeID))) continue;

    const binding = storageNetworkBinding(item);
    const saved = info(item)[ENERGY_INFO_KEY];
    const tracked = tracksBindingOnChain ? trackedNodeID(item.itemID) : 0;
    const savedID = positiveID(saved?.networkNodeID);
    const approvedID = binding.kind === "confirmed" ? positiveID(binding.state.networkNodeID) : 0;
    const boundID = binding.kind === "confirmed" ? approvedID : tracksBindingOnChain ? tracked : savedID;
    const nodeID = unanchored ? retainedID : boundID;
    const detached = binding.kind === "confirmed" ? !approvedID : !savedID && saved?.autoConnect === false;
    const mismatchedChainBinding = tracksBindingOnChain &&
      (binding.kind === "confirmed" ? approvedID !== tracked : (savedID > 0 && savedID !== tracked));
    const mismatchedRetainedBinding = unanchored && nodeID > 0 && (detached ||
      ((tracksBindingOnChain || binding.kind === "confirmed" || savedID > 0) && nodeID !== boundID));
    const unverified = binding.kind === "invalid" || assemblyNetworkStatePending(item, { readOnly: true, nowMs }) ||
      mismatchedRetainedBinding || ((!unanchored || retainedID > 0) && mismatchedChainBinding);
    const node = nodeID ? findItem(nodeID) : null;
    const committed = !unverified && node && Number(node.typeID) === NETWORK_NODE_TYPE_ID &&
      node.flagID === 0 && node.spaceState?.systemID === node.locationID && completed(node) &&
      (!unanchored || !isAssemblyRelocationSuspended(node)) &&
      boundGridEligible(item, node, binding);
    if (!committed) {
      if (canRun) result.online = !nodeID && detached && !unverified ? false : undefined;
      if (!unverified && !activationPending && (nodeID || unanchored || !chain || detached)) {
        result.invalidPowerNodeID = nodeID || null;
      }
      continue;
    }

    if (unanchored) {
      result.links.push({ kind: "power", nodeID, retained: true,
        online: state?.assemblyStatus === 2 && !activationPending ? readNodeOnline(node) : false });
      continue;
    }
    if (canRun) result.online = readNodeOnline(node);
    result.links.push({ kind: "power", nodeID, online: result.online });
    if (chain && binding.kind === "confirmed") {
      const supplementalIDs = readSupplementalNetworkNodeIDs(
        item, binding.state, componentsByType.get(Number(item.typeID)), readSupplementalDeploymentKey, nowMs, findItem,
      );
      for (const supplementalID of supplementalIDs) {
        // Additional memberships are available independently of either endpoint's energy state.
        result.links.push({ kind: "network", nodeID: supplementalID, online: true });
      }
    }
    if (!isSmartNetworkResourceRecipient(item)) continue;
    const creation = resolveCreationResourceNodeBinding(item, findItem);
    if (creation?.networkNodeID !== nodeID || !creation.bindingKey) continue;
    const nodeObservation = chain ? readSuiCreationResourceObservation(node) : undefined;
    const memberOnline = chain ? readVerifiedCreationMemberOnline(item, creation, nodeObservation) : canRun;
    if (memberOnline === undefined) continue;
    const creationOnline = !memberOnline || result.online === false ? false :
      result.online === true ? !chain || nodeObservation.online : undefined;
    result.links.push({ kind: "creation", nodeID, online: creationOnline });
  }
  return states;
}

function buildCreationResourcePreview(node, connected: any[], online: boolean, chainVerified: boolean) {
  const { readSmartAssemblyResourcePreview }: typeof import("./smartAssemblyResourcePreview") =
    require("./smartAssemblyResourcePreview");
  const nodePreview = readSmartAssemblyResourcePreview(node, chainVerified ? online : undefined);
  if (!nodePreview) return undefined;

  const nodeID = Number(node.itemID);
  const ownerID = Number(node.ownerID);
  const members = connected.flatMap(member => {
    const itemID = Number(member.itemID);
    if (Number(member.ownerID) !== ownerID || retainedNodeID(member) ||
        (chainVerified && trackedNodeID(itemID) !== nodeID)) return [];
    // A Node status request verifies the Node on chain. Let the evaluator withhold
    // chain member live values when its own status has not been verified.
    const preview = readSmartAssemblyResourcePreview(member);
    return preview ? [{ itemID, preview }] : [];
  });

  const live = { status: "available" as const, power_output_mw: 0, power_load_mw: 0,
    cpu_output_tf: 0, cpu_load_tf: 0 };
  for (const preview of [nodePreview, ...members.map(member => member.preview)]) {
    if (preview.status === "unavailable" || preview.live.status === "unavailable") {
      return { node: nodePreview, members, live: { status: "unavailable" as const } };
    }
    live.power_output_mw += preview.live.power_output_mw;
    live.power_load_mw += preview.live.power_load_mw;
    live.cpu_output_tf += preview.live.cpu_output_tf;
    live.cpu_load_tf += preview.live.cpu_load_tf;
  }
  return { node: nodePreview, members, live: { status: live.status,
    power_output_mw: Number(live.power_output_mw.toFixed(6)), power_load_mw: Number(live.power_load_mw.toFixed(6)),
    cpu_output_tf: Number(live.cpu_output_tf.toFixed(6)), cpu_load_tf: Number(live.cpu_load_tf.toFixed(6)),
  } };
}

function getNetworkNodeEnergyStatus(characterID, nodeID, { includeCreationResourcePreview = false } = {}) {
  const access = validateNode(characterID, nodeID);
  if (!access.success) return access;
  if (!isAssemblyEnergyConfigLoaded()) return { success: false as const, errorMsg: "NETWORK_NODE_ENERGY_CONFIG_UNAVAILABLE" };
  require("./networkNodeFuelRuntime").settleNetworkNodeFuel(access.node.itemID);
  reconcileNetworkNodeEnergy();
  const view = snapshot();
  const node = view.nodes.find(item => Number(item.itemID) === Number(nodeID));
  const observed = readSuiNetworkNodeEnergy(node);
  if (require("./suiAssemblyState").isSuiAssemblyStateAuthoritative() && !observed) {
    return { success: false as const, errorMsg: "NETWORK_NODE_ENERGY_STATE_UNAVAILABLE" };
  }
  const maxEnergy = observed?.maxEnergy ?? getNetworkNodeEnergyCapacity(node.typeID);
  const production = observed?.currentEnergyProduction ?? (nodeOnline(node) ? maxEnergy : 0);
  const assemblyEnergyUsed = observed?.energyUsed ?? energyUsed(view, Number(nodeID));
  const relocationReservedEnergy = relocationEnergyUsed(view, node, 0, observed);
  const heldEnergy = temporaryEnergyHeld(Number(nodeID));
  const used = assemblyEnergyUsed + relocationReservedEnergy + heldEnergy;
  const operational = buildNetworkNodeOperationalStatus(node, view);
  publishNetworkNodeOperationalStatus(nodeID);
  const componentsByType = new Map(components().map(component => [Number(component.typeID ?? component._key), component]));
  const entry = item => {
    const typeID = Number(item.typeID);
    const assemblyStatus = deployment().readConstructionState(item).assemblyStatus;
    const storageBindingRequired = requiresNetworkBindingApproval(item, componentsByType.get(typeID));
    const disconnectReason = isAssemblyRelocationSuspended(item) ? "Anchor this assembly before changing its connection." :
      storageBindingRequired ? "Binding changes require finalized Network Node owner approval." :
      trackedNodeID(item.itemID) ? "This assembly is anchored to its Network Node on the blockchain." :
      assemblyStatus === 2 ? "Take this assembly offline before disconnecting it." : null;
    return { itemID: Number(item.itemID), typeID,
      name: item.itemName || itemStore.getItemMetadata(item.typeID)?.name || `Assembly ${item.itemID}`,
      assemblyStatus, networkNodeID: retainedNodeID(item) || view.bindings.get(Number(item.itemID)) || 0,
      distanceMeters: distance(item, node), energyRequired: view.costs.get(typeID) ?? 0,
      storageBindingRequired, canDisconnect: disconnectReason === null, disconnectReason,
      energyUsed: assemblyStatus === 2 && nodeOnline(node) && boundGridEligible(item, node)
        ? view.costs.get(typeID) ?? 0 : 0,
    };
  };
  const radarEntry = item => {
    const typeID = Number(item.typeID);
    const typeName = itemStore.getItemMetadata(typeID)?.name;
    return {
      itemID: Number(item.itemID), typeID,
      name: item.itemName || typeName || `Assembly ${item.itemID}`,
      typeName: typeName && typeName !== "Item" ? typeName : `Type ${typeID}`,
      structureType: assemblyKind(item, componentsByType.get(typeID)),
      assemblyStatus: deployment().readConstructionState(item).assemblyStatus,
      distanceMeters: distance(item, node),
      relativePosition: relativePosition(item, node),
      linkedToNode: view.bindings.get(Number(item.itemID)) === Number(nodeID),
      industry: activeIndustry(item),
    };
  };
  const connected = view.items.filter(item => view.bindings.get(Number(item.itemID)) === Number(nodeID));
  const online = nodeOnline(node);
  const creationResourcePreview = includeCreationResourcePreview
    ? buildCreationResourcePreview(node, connected, online, Boolean(observed)) : undefined;
  const connectedIDs = new Set(connected.map(item => Number(item.itemID)));
  const retaining = view.retained.filter(row => row.nodeID === Number(nodeID) && boundGridEligible(row.item, node));
  for (const { item } of retaining) {
    if (!connectedIDs.has(Number(item.itemID))) connected.push(item);
  }
  return { success: true as const, data: { networkNodeID: Number(nodeID), radiusMeters: NETWORK_NODE_RADIUS_METERS,
    maxEnergy, energyUsed: used, assemblyEnergyUsed, relocationReservedEnergy, temporaryEnergyHeld: heldEnergy,
    energyAvailable: Math.max(0, production - used),
    fuelLevel: operational.fuel.level, lowFuel: operational.fuel.low,
    fuelFillRatio: operational.fuel.fillRatio,
    powerUsageLevel: operational.power.usageLevel,
    powerUsageRatio: operational.power.usageRatio,
    overPowerLimit: operational.power.overLimit,
    resourceSignals: operational,
    online, energyConfigSource: getAssemblyEnergyConfigSource(),
    ...(creationResourcePreview ? { creationResourcePreview } : {}),
    connectedAssemblies: connected.map(entry),
    nearbyAssemblies: view.items.filter(item => Number(item.typeID) !== NETWORK_NODE_TYPE_ID && eligible(item, node) &&
      view.bindings.get(Number(item.itemID)) !== Number(nodeID)).map(entry),
    radarAssemblies: view.items.filter(item => radarEligible(item, node)).map(radarEntry)
      .sort((left, right) => left.distanceMeters - right.distanceMeters || left.itemID - right.itemID),
  } };
}
function changeConnection(session, assemblyID, nodeID, connect) {
  const access = validateNode(session?.characterID ?? session?.charid, nodeID);
  if (!access.success) return access;
  if (!isAssemblyEnergyConfigLoaded()) return { success: false as const, errorMsg: "NETWORK_NODE_ENERGY_CONFIG_UNAVAILABLE" };
  const systemID = positiveID(session?.solarsystemid2 || session?.solarsystemid || session?.locationid);
  if (systemID !== Number(access.node.locationID)) return { success: false as const, errorMsg: "ASSEMBLY_NOT_IN_CURRENT_SYSTEM" };
  const view = snapshot();
  const item = view.items.find(item => Number(item.itemID) === positiveID(assemblyID) && Number(item.typeID) !== NETWORK_NODE_TYPE_ID);
  if (!item) return { success: false as const, errorMsg: "ASSEMBLY_NOT_FOUND" };
  if (Number(item.ownerID) !== Number(access.node.ownerID)) return { success: false as const, errorMsg: "ASSEMBLY_ACCESS_DENIED" };
  if (deployment().isAssemblyActivationPending(item)) return { success: false as const, errorMsg: "ASSEMBLY_ACTIVATING" };
  const component = components().find(row => Number(row.typeID ?? row._key) === Number(item.typeID));
  if (requiresNetworkBindingApproval(item, component)) {
    return { success: false as const, errorMsg: "NETWORK_NODE_OWNER_APPROVAL_REQUIRED" };
  }
  const boundID = view.bindings.get(Number(item.itemID)) || 0;
  const chainNodeID = trackedNodeID(item.itemID);
  if (chainNodeID && (!connect || chainNodeID !== Number(nodeID))) {
    return { success: false as const, errorMsg: "NETWORK_NODE_BINDING_LOCKED" };
  }
  if (!connect && boundID !== Number(nodeID)) return { success: false as const, errorMsg: "NETWORK_NODE_CONNECTION_MISMATCH" };
  if (connect && !eligible(item, access.node)) return { success: false as const, errorMsg: "NETWORK_NODE_OUT_OF_RANGE" };
  if (connect && boundID && boundID !== Number(nodeID)) return { success: false as const, errorMsg: "ASSEMBLY_ALREADY_CONNECTED" };
  if (deployment().readConstructionState(item).assemblyStatus === 2 && !(connect && boundID === Number(nodeID))) {
    return { success: false as const, errorMsg: "ASSEMBLY_MUST_BE_OFFLINE" };
  }
  const result = writeBinding(item, connect ? Number(nodeID) : 0, false);
  if (!result.success) return result;
  // The API reads fresh chain state after leaving the mutation queue. A missing
  // observation must not turn this successful write into an apparent failure.
  return { success: true as const };
}

module.exports = { ENERGY_INFO_KEY, getAssemblyEnergyConfig, getNetworkNodeEnergyCapacity,
  getNetworkNodeRelocationBlocker, hasSupplementalNetworkBindingDependencies, canRestoreLocalAssemblyPower,
  getRelocationPowerNodeID, getNetworkNodeRelocationReservedEnergy, reconcileRelocationPower,
  projectSuiNetworkNodeEnergy, clearSuiNetworkNodeEnergy,
  getCreationResourceGrid, getCreationResourceNodeBinding, getSmartNetworkLinks, readAssemblyMapEnergy,
  projectSuiCreationResourceObservation, clearSuiCreationResourceObservation,
  getAssemblyEnergyState, getNetworkNodeEnergyStatus, validateAssemblyOnline, reconcileNetworkNodeEnergy,
  buildNetworkNodeOperationalStatus, publishNetworkNodeOperationalStatus,
  connectAssembly: (session, assemblyID, nodeID) => changeConnection(session, assemblyID, nodeID, true),
  disconnectAssembly: (session, assemblyID, nodeID) => changeConnection(session, assemblyID, nodeID, false),
};
