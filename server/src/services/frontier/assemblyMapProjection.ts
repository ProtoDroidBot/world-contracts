import { readAssemblyMapEnergy } from "./networkNodeEnergyRuntime";
import { NETWORK_NODE_TYPE_ID } from "./networkNodeEnergyConfig";
import { getAssemblyRelocationState, isAssemblyRelocationSuspended } from "./smartAssemblyRelocationState";
import { readRealizedSmartAssemblyFittedItems } from "./smartAssemblyFittingRuntime";
import { readSmartAssemblyProductionActivity } from "./smartAssemblyProductionActivity";
import { isSlingshotGateType } from "./suiGateSync";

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
  context?: true;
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

export function readDeployedAssemblyMapRecord(item, nowMs = Date.now()) {
  if (!item || !Number.isSafeInteger(item.ownerID) || item.ownerID <= 0 || item.categoryID !== 22 ||
      item.flagID !== 0 || !Number.isSafeInteger(item.itemID) ||
      item.itemID <= 0 || !Number.isSafeInteger(item.typeID) || item.typeID <= 0 ||
      !Number.isSafeInteger(item.locationID) || item.locationID <= 0 || item.spaceState?.systemID !== item.locationID ||
      (Number.isFinite(item.expiresAtMs) && item.expiresAtMs <= nowMs)) return null;
  const state = deployment.readConstructionState(item);
  if (!state || state.ownerID !== item.ownerID || state.assemblyTypeID !== item.typeID ||
      state.solarSystemID !== item.locationID || ![deployment.ASSEMBLY_STATUS_OFFLINE, deployment.ASSEMBLY_STATUS_ONLINE]
        .includes(state.assemblyStatus)) return null;
  return { item, state };
}

type MapRecord = NonNullable<ReturnType<typeof readDeployedAssemblyMapRecord>>;
type MapRole = "primary" | "context" | null;

export function isOwnedAssemblyMapAsset(characterID: number, itemID: number): boolean {
  const item = itemStore.findItemById(itemID, { readOnly: true });
  return item?.ownerID === characterID && Boolean(readDeployedAssemblyMapRecord(item));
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
  if (!Number.isSafeInteger(characterID) || characterID <= 0) return { assets: [], links: [] };
  const items = listAssemblyMapItems(characterID, systemIDs, canDisplaySystem);
  return projectAssemblyMapItems(items, systemIDs, canDisplaySystem,
    ({ item }) => item.ownerID === characterID ? "primary" : null);
}

export function listAssemblyMapItems(
  ownerID: number, systemIDs: readonly number[] | null, canDisplaySystem: (systemID: number) => boolean,
): any[] {
  return systemIDs === null
    ? itemStore.listOwnedItems(ownerID, { flagID: 0, readOnly: true })
    : [...new Set(systemIDs)].filter(canDisplaySystem)
      .flatMap(systemID => itemStore.listContainerItems(ownerID, systemID, 0, { readOnly: true }));
}

export function projectAssemblyMapItems(
  items: readonly any[], systemIDs: readonly number[] | null, canDisplaySystem: (systemID: number) => boolean,
  classify: (record: MapRecord) => MapRole, showRouteWithUnsharedDestination = false,
): AssemblyMapProjection {
  const assets: AssemblyMapAsset[] = [];
  const links: AssemblyMapLink[] = [];
  const nowMs = Date.now();
  const requestedSystems = systemIDs === null ? null : new Set(systemIDs.filter(canDisplaySystem));
  const lookedUp = new Map<number, any>(items.filter(Boolean).map(item => [item.itemID, item]));
  const findItem = (itemID: number) => {
    if (!lookedUp.has(itemID)) lookedUp.set(itemID, itemStore.findItemById(itemID, { readOnly: true }));
    return lookedUp.get(itemID);
  };
  const classified = new Map<number, (MapRecord & { role: MapRole }) | null>();
  const findRecord = (itemID: number) => {
    if (!classified.has(itemID)) {
      const record = readDeployedAssemblyMapRecord(findItem(itemID), nowMs);
      classified.set(itemID, record ? { ...record, role: classify(record) } : null);
    }
    return classified.get(itemID);
  };
  const records = [...lookedUp.keys()].flatMap(itemID => {
    const record = findRecord(itemID);
    return record?.role && (requestedSystems ? requestedSystems.has(record.item.locationID) : canDisplaySystem(record.item.locationID))
      ? [record] : [];
  }).sort((left, right) => left.item.locationID - right.item.locationID || left.item.itemID - right.item.itemID);
  if (records.length === 0) return { assets, links };

  const localRows = new Map(records.map(record => [Number(record.item.itemID), record]));
  const redactedGateRoutes: AssemblyMapLink[] = [];
  const routeEndpoint = (itemID: number) => {
    const record = findRecord(itemID);
    return record?.role ? record.item : null;
  };
  const routes = records.flatMap(({ item, state, role }) => {
    if (showRouteWithUnsharedDestination && role === "primary" && state.destinationGateID > 0 && state.targetSolarSystemID > 0 &&
        !isSlingshotGateType(item.typeID) && !isAssemblyRelocationSuspended(item) && !deployment.isAssemblyActivationPending(item) &&
        deployment.getBuildDefinition(item.typeID)?.smartGate?.rangeLightYears > 0 &&
        (!canDisplaySystem(state.targetSolarSystemID) || !findRecord(state.destinationGateID)?.role)) {
      // The shared source supplies this status. Validation of a hidden peer
      // would let private changes at that endpoint change the Tribe response.
      redactedGateRoutes.push({
        id: `gate:${item.itemID}`, kind: "gate", sourceItemID: item.itemID, sourceSystemID: item.locationID,
        destinationItemID: null, destinationSystemID: null, status: "unknown",
      });
      return [];
    }
    const route = deployment.readAssemblyMapTravelRoute(item, state, routeEndpoint);
    if (!route) return [];
    const destination = route.kind === "gate" ? findRecord(route.destinationItemID) : null;
    const visible = canDisplaySystem(route.destinationSystemID) && (route.kind !== "gate" || Boolean(destination?.role));
    if (role === "context" && (!visible || destination?.role !== "primary")) return [];
    if (visible && destination && localRows.has(route.destinationItemID) && item.itemID > route.destinationItemID) return [];
    return [{ source: item, route, destination, visible }];
  });

  const relevantItems = new Map(records.map(({ item }) => [Number(item.itemID), item]));
  for (const { destination, visible } of routes) {
    if (visible && destination) relevantItems.set(destination.item.itemID, destination.item);
  }
  const energy = readAssemblyMapEnergy([...relevantItems.values()], findItem, nowMs);
  for (const { item, state, role } of records) {
    const { online, powerNodeID, creationNodeID, creationActive } = energy.get(item.itemID);
    assets.push({
      itemID: item.itemID, typeID: item.typeID, systemID: item.locationID,
      category: item.typeID === NETWORK_NODE_TYPE_ID ? "node" : "assembly",
      name: String(item.itemName || itemStore.getItemMetadata(state.assemblyTypeID)?.name || `Assembly ${item.itemID}`),
      status: readAssetStatus(item, online, nowMs), position: readAssetPosition(item),
      ...(role === "context" ? { context: true } : {}),
    });
    for (const [kind, nodeID, active] of [["power", powerNodeID, online], ["creation", creationNodeID, creationActive]] as const) {
      const node = localRows.get(nodeID);
      if (!node || node.item.locationID !== item.locationID || (role === "context" && node.role === "context")) continue;
      links.push({
        id: `${kind}:${nodeID}:${item.itemID}`, kind, sourceItemID: nodeID, sourceSystemID: node.item.locationID,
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
  links.push(...redactedGateRoutes);
  const linkedItems = new Set(links.flatMap(link => [link.sourceItemID, link.destinationItemID]));
  return { assets: assets.filter(asset => !asset.context || linkedItems.has(asset.itemID)), links };
}
