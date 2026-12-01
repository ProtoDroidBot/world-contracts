import { readAssemblyMapEnergy } from "./networkNodeEnergyRuntime";
import { NETWORK_NODE_TYPE_ID } from "./networkNodeEnergyConfig";
import { getAssemblyRelocationState } from "./smartAssemblyRelocationState";
import { readRealizedSmartAssemblyFittedItems } from "./smartAssemblyFittingRuntime";
import { readSmartAssemblyProductionActivity } from "./smartAssemblyProductionActivity";

const itemStore = require("../inventory/itemStore");
const deployment = require("./deploymentRuntime");
const { isIndustryFacilityType } = require("./industryBlueprints");
const { isDigitalChemistryFacilityType } = require("./digitalChemistry3712181Runtime");

export type AssemblyMapAssetStatus = "online" | "offline" | "unknown" | "producing" | "productionIdle" | "unanchored";
type AssemblyMapPosition = { x: number; y: number; z: number };

export type AssemblyMapAsset = {
  itemID: number;
  typeID: number;
  systemID: number;
  category: "node" | "assembly";
  name: string;
  status: AssemblyMapAssetStatus;
  position: AssemblyMapPosition | null;
};

export type AssemblyMapLink = {
  id: string;
  kind: "power" | "creation" | "gate" | "catapult";
  sourceItemID: number;
  sourceSystemID: number;
  destinationItemID: number | null;
  destinationSystemID: number | null;
  status: "active" | "inactive" | "unknown";
};

export type AssemblyMapProjection = { assets: AssemblyMapAsset[]; links: AssemblyMapLink[] };

function readOwnedAssembly(item, characterID: number, nowMs: number) {
  if (!item || item.ownerID !== characterID || item.categoryID !== 22 || item.flagID !== 0 || !Number.isSafeInteger(item.itemID) ||
      item.itemID <= 0 || !Number.isSafeInteger(item.typeID) || item.typeID <= 0 ||
      !Number.isSafeInteger(item.locationID) || item.locationID <= 0 || item.spaceState?.systemID !== item.locationID ||
      (Number.isFinite(item.expiresAtMs) && item.expiresAtMs <= nowMs)) return null;
  const state = deployment.readConstructionState(item);
  if (!state || state.ownerID !== characterID || state.assemblyTypeID !== item.typeID ||
      state.solarSystemID !== item.locationID || ![deployment.ASSEMBLY_STATUS_OFFLINE, deployment.ASSEMBLY_STATUS_ONLINE]
        .includes(state.assemblyStatus)) return null;
  return { item, state };
}

function readAssetStatus(item, online: boolean | undefined, nowMs: number): AssemblyMapAssetStatus {
  const relocation = getAssemblyRelocationState(item);
  if (relocation.phase === "unanchored" || relocation.phase === "anchoring") return "unanchored";
  if (relocation.phase === "unanchoring" || online === undefined) return "unknown";
  if (!online) return "offline";
  const fitted = readRealizedSmartAssemblyFittedItems(item, { readOnly: true });
  const producer = [item, ...fitted].some(row => isIndustryFacilityType(row.typeID) ||
    isDigitalChemistryFacilityType(row.typeID));
  if (!producer) return "online";
  const production = readSmartAssemblyProductionActivity(item, fitted, online, nowMs, { readOnly: true });
  return production.continuousHeat > 0 ? "producing" : "productionIdle";
}

function readAssetPosition(item): AssemblyMapPosition | null {
  const position = item.spaceState?.position;
  return getAssemblyRelocationState(item).phase === "anchored" && item.spaceState?.mode === "STOP" &&
    position && [position.x, position.y, position.z].every(Number.isFinite)
    ? { x: position.x, y: position.y, z: position.z }
    : null;
}

function linkStatus(online: boolean | undefined): AssemblyMapLink["status"] {
  return online === undefined ? "unknown" : online ? "active" : "inactive";
}

/** Resolve current personal map rows through the inventory owner and location indexes. */
export function getOwnedAssemblyMapProjection(
  characterID: number, systemIDs: readonly number[] | null, canDisplaySystem: (systemID: number) => boolean,
): AssemblyMapProjection {
  const assets: AssemblyMapAsset[] = [];
  const links: AssemblyMapLink[] = [];
  if (!Number.isSafeInteger(characterID) || characterID <= 0) return { assets, links };

  const nowMs = Date.now();
  const requestedSystems = systemIDs === null ? null : new Set(systemIDs.filter(canDisplaySystem));
  const rows: any[] = requestedSystems === null
    ? itemStore.listOwnedItems(characterID, { flagID: 0, readOnly: true })
    : [...requestedSystems].flatMap(systemID => itemStore.listContainerItems(characterID, systemID, 0, { readOnly: true }));
  const records = rows.flatMap(item => {
    const record = readOwnedAssembly(item, characterID, nowMs);
    return record && (requestedSystems ? requestedSystems.has(item.locationID) : canDisplaySystem(item.locationID))
      ? [record] : [];
  }).sort((left, right) => left.item.locationID - right.item.locationID || left.item.itemID - right.item.itemID);
  if (records.length === 0) return { assets, links };

  const primaryRows = new Map<number, any>(records.map(({ item }) => [item.itemID, item]));
  const lookedUp = new Map(primaryRows);
  const findItem = (itemID: number) => {
    if (!lookedUp.has(itemID)) lookedUp.set(itemID, itemStore.findItemById(itemID, { readOnly: true }));
    return lookedUp.get(itemID);
  };
  const findOwnedEndpoint = (itemID: number) => readOwnedAssembly(findItem(itemID), characterID, nowMs)?.item ?? null;
  const routes = records.flatMap(({ item, state }) => {
    const route = deployment.readAssemblyMapTravelRoute(item, state, findOwnedEndpoint);
    if (!route) return [];
    const visible = canDisplaySystem(route.destinationSystemID);
    if (visible && route.kind === "gate" && primaryRows.has(route.destinationItemID) && item.itemID > route.destinationItemID) {
      return [];
    }
    return [{ source: item, route, visible }];
  });

  const relevantItems = new Map(primaryRows);
  for (const { route, visible } of routes) {
    if (visible && route.kind === "gate") relevantItems.set(route.destinationItemID, findOwnedEndpoint(route.destinationItemID));
  }
  const energy = readAssemblyMapEnergy([...relevantItems.values()], findItem, nowMs);
  for (const { item, state } of records) {
    const { online, powerNodeID, creationNodeID, creationActive } = energy.get(item.itemID);
    assets.push({
      itemID: item.itemID, typeID: item.typeID, systemID: item.locationID,
      category: item.typeID === NETWORK_NODE_TYPE_ID ? "node" : "assembly",
      name: String(item.itemName || itemStore.getItemMetadata(state.assemblyTypeID)?.name || `Assembly ${item.itemID}`),
      status: readAssetStatus(item, online, nowMs), position: readAssetPosition(item),
    });
    for (const [kind, nodeID, active] of [["power", powerNodeID, online], ["creation", creationNodeID, creationActive]] as const) {
      const node = primaryRows.get(nodeID);
      if (!node || node.locationID !== item.locationID) continue;
      links.push({
        id: `${kind}:${nodeID}:${item.itemID}`, kind, sourceItemID: nodeID, sourceSystemID: node.locationID,
        destinationItemID: item.itemID, destinationSystemID: item.locationID, status: linkStatus(active),
      });
    }
  }
  for (const { source, route, visible } of routes) {
    const destinationItemID = visible ? route.destinationItemID : null;
    const destinationSystemID = visible ? route.destinationSystemID : null;
    const id = destinationItemID === null ? `${route.kind}:${source.itemID}` :
      `${route.kind}:${Math.min(source.itemID, destinationItemID)}:${Math.max(source.itemID, destinationItemID)}`;
    const sourceOnline = energy.get(source.itemID)?.online;
    const destinationOnline = route.kind === "gate" ? energy.get(destinationItemID)?.online : true;
    const status = !visible ? "unknown" : linkStatus(!route.available || sourceOnline === false || destinationOnline === false
      ? false : sourceOnline && destinationOnline);
    links.push({
      id, kind: route.kind, sourceItemID: source.itemID, sourceSystemID: source.locationID,
      destinationItemID, destinationSystemID, status,
    });
  }
  return { assets, links };
}
