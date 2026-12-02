import { readAssemblyMapEnergy } from "./networkNodeEnergyRuntime";
import { NETWORK_NODE_TYPE_ID } from "./networkNodeEnergyConfig";
import { getAssemblyRelocationState, isAssemblyRelocationSuspended } from "./smartAssemblyRelocationState";
import { readRealizedSmartAssemblyFittedItems } from "./smartAssemblyFittingRuntime";
import { readSmartAssemblyProductionActivity } from "./smartAssemblyProductionActivity";
import { isSlingshotGateType } from "./suiGateSync";

const itemStore = require("../inventory/itemStore");
const deployment = require("./deploymentRuntime");
const { isIndustryFacilityType } = require("./industryBlueprints");
const chemistry = require("./digitalChemistry3712181Runtime");
const destruction = require("./smartAssemblyMapDestructionStore");
const logistics = require("./smartAssemblyRequestRuntime");
const log = require("../../utils/logger");

export type AssemblyMapAssetStatus = "online" | "offline" | "unknown" | "producing" | "productionIdle" | "unanchored" | "destroyed";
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
  lastAnchored?: true;
  activeLaneCount?: number;
  transition?: "unanchoring" | "anchoring";
  destroyedAtMs?: number;
  travelKind?: "gate" | "catapult";
};

export type AssemblyMapLink = {
  id: string;
  kind: "power" | "creation" | "network" | "production" | "gate" | "catapult";
  sourceItemID: number;
  sourceSystemID: number;
  destinationItemID: number | null;
  destinationSystemID: number | null;
  status: "active" | "inactive" | "unknown";
};

export type AssemblyMapProjection = {
  assets: AssemblyMapAsset[]; links: AssemblyMapLink[];
  serverNowMs?: number; nextRefreshAtMs?: number | null;
};

function hasKnownAssemblyStatus(state) {
  return state.assemblyStatus === deployment.ASSEMBLY_STATUS_OFFLINE || state.assemblyStatus === deployment.ASSEMBLY_STATUS_ONLINE;
}

export function readDeployedAssemblyMapRecord(item, nowMs = Date.now()) {
  if (!item || !Number.isSafeInteger(item.ownerID) || item.ownerID <= 0 || item.categoryID !== 22 ||
      item.flagID !== 0 || !Number.isSafeInteger(item.itemID) ||
      item.itemID <= 0 || !Number.isSafeInteger(item.typeID) || item.typeID <= 0 ||
      !Number.isSafeInteger(item.locationID) || item.locationID <= 0 || item.spaceState?.systemID !== item.locationID ||
      (Number.isFinite(item.expiresAtMs) && item.expiresAtMs <= nowMs)) return null;
  const state = deployment.readConstructionState(item);
  if (!state || state.constructionKind === "creation-ship" || state.ownerID !== item.ownerID || state.assemblyTypeID !== item.typeID ||
      state.solarSystemID !== item.locationID || (!hasKnownAssemblyStatus(state) &&
        (state.assemblyStatus === deployment.ASSEMBLY_STATUS_UNDER_CONSTRUCTION || !(state.completedAtMs > 0)))) return null;
  return { item, state };
}

type MapRecord = NonNullable<ReturnType<typeof readDeployedAssemblyMapRecord>>;
type MapRole = "primary" | "context" | null;

export function isOwnedAssemblyMapAsset(characterID: number, itemID: number): boolean {
  const item = itemStore.findItemById(itemID, { readOnly: true });
  return item?.ownerID === characterID && Boolean(readDeployedAssemblyMapRecord(item));
}

function readOptionalRow<T>(itemID: number, read: () => T): T | null {
  try {
    return read();
  } catch (error) {
    log.debug(`[AssemblyMap] Could not read optional details for ${itemID}: ${error.message}`);
    return null;
  }
}

function readAssetActivity(item, online: boolean | undefined, nowMs: number, includeDetails: boolean) {
  const relocation = getAssemblyRelocationState(item);
  const released = relocation.phase === "unanchored" || relocation.phase === "anchoring";
  const fitted = (includeDetails || online === true) && !released
    ? readOptionalRow(item.itemID, () => readRealizedSmartAssemblyFittedItems(item, { readOnly: true })) : [];
  const producer = fitted && [item, ...fitted].some(row => isIndustryFacilityType(row.typeID) ||
    chemistry.isDigitalChemistryFacilityType(row.typeID));
  const production = producer && readOptionalRow(item.itemID, () =>
    readSmartAssemblyProductionActivity(item, fitted, true, nowMs, { readOnly: true }));
  let status: AssemblyMapAssetStatus;
  if (released) status = "unanchored";
  else if (relocation.phase === "unanchoring" || online === undefined || !fitted) status = "unknown";
  else if (!online) status = "offline";
  else if (!producer) status = "online";
  else if (!production) status = "unknown";
  else status = production.activeLaneCount > 0 ? "producing" : "productionIdle";
  return { status, fitted: fitted ?? [], production, relocation };
}

function readPosition(position): AssemblyMapPosition | null {
  return position && [position.x, position.y, position.z].every(Number.isFinite)
    ? { x: position.x, y: position.y, z: position.z }
    : null;
}

function linkStatus(online: boolean | undefined): AssemblyMapLink["status"] {
  return online === undefined ? "unknown" : online ? "active" : "inactive";
}

/** Resolve current personal map rows through the inventory owner and location indexes. */
export function getOwnedAssemblyMapProjection(
  characterID: number, systemIDs: readonly number[] | null, canDisplaySystem: (systemID: number) => boolean,
  includePersonalSystemDetails = false,
): AssemblyMapProjection {
  if (!Number.isSafeInteger(characterID) || characterID <= 0) return { assets: [], links: [] };
  const items = listAssemblyMapItems(characterID, systemIDs, canDisplaySystem);
  return projectAssemblyMapItems(items, systemIDs, canDisplaySystem,
    ({ item }) => item.ownerID === characterID ? "primary" : null, false,
    includePersonalSystemDetails && systemIDs?.length === 1 ? characterID : null);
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
  personalSystemCharacterID: number | null = null,
): AssemblyMapProjection {
  const assets: AssemblyMapAsset[] = [];
  const links: AssemblyMapLink[] = [];
  const nowMs = Date.now();
  let nextRefreshAtMs = Infinity;
  function setDeadline(deadline: number | null | undefined) {
    if (deadline > nowMs) nextRefreshAtMs = Math.min(nextRefreshAtMs, deadline);
  }
  const includePersonalDetails = personalSystemCharacterID !== null;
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
  if (records.length === 0 && !includePersonalDetails) return { assets, links };

  const localRows = new Map(records.map(record => [Number(record.item.itemID), record]));
  const redactedGateRoutes: AssemblyMapLink[] = [];
  const productionLinks = new Map<string, AssemblyMapLink>();
  function addProductionLink(sourceID: number, destinationID: number, active: boolean) {
    const source = localRows.get(sourceID)?.item;
    const destination = localRows.get(destinationID)?.item;
    if (!source || !destination || sourceID === destinationID || source.locationID !== destination.locationID ||
        getAssemblyRelocationState(source).phase !== "anchored" || getAssemblyRelocationState(destination).phase !== "anchored") return;
    const id = `production:${sourceID}:${destinationID}`;
    if (!productionLinks.has(id) || active) productionLinks.set(id, {
      id, kind: "production", sourceItemID: sourceID, sourceSystemID: source.locationID,
      destinationItemID: destinationID, destinationSystemID: destination.locationID, status: linkStatus(active),
    });
  }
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
    const route = readOptionalRow<any>(item.itemID, () =>
      deployment.readAssemblyMapTravelRoute(item, state, routeEndpoint, includePersonalDetails));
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
  const energy: ReturnType<typeof readAssemblyMapEnergy> = relevantItems.size === 0 ? new Map()
    : readAssemblyMapEnergy([...relevantItems.values()], findItem, nowMs);
  for (const { item, state, role } of records) {
    const { online, links: energyLinks = [] } = energy.get(item.itemID) ?? {};
    const { status, fitted, production, relocation } = readAssetActivity(item,
      hasKnownAssemblyStatus(state) ? online : undefined, nowMs, includePersonalDetails);
    const lastAnchored = includePersonalDetails && status === "unanchored" && readPosition(relocation.lastAnchoredPosition);
    const position = lastAnchored || ((relocation.phase === "anchored" || relocation.phase === "unanchoring") &&
      item.spaceState?.mode === "STOP" ? readPosition(item.spaceState.position) : null);
    const isTravelAssembly = includePersonalDetails && deployment.getBuildDefinition(item.typeID)?.smartGate?.rangeLightYears > 0;
    assets.push({
      itemID: item.itemID, typeID: item.typeID, systemID: item.locationID,
      category: item.typeID === NETWORK_NODE_TYPE_ID ? "node" : "assembly",
      name: String(item.itemName || itemStore.getItemMetadata(state.assemblyTypeID)?.name || `Assembly ${item.itemID}`),
      status, position,
      ...(role === "context" ? { context: true } : {}),
      ...(lastAnchored ? { lastAnchored: true } : {}),
      ...(includePersonalDetails && production && production.activeLaneCount > 0 ? { activeLaneCount: production.activeLaneCount } : {}),
      ...(includePersonalDetails && (relocation.phase === "anchoring" || relocation.phase === "unanchoring")
        ? { transition: relocation.phase } : {}),
      ...(isTravelAssembly ? { travelKind: isSlingshotGateType(item.typeID) ? "catapult" : "gate" } : {}),
    });
    for (const { kind, nodeID, online: active, retained } of energyLinks) {
      if (retained) continue;
      const node = localRows.get(nodeID);
      if (!node || node.item.locationID !== item.locationID || (role === "context" && node.role === "context")) continue;
      links.push({
        id: `${kind}:${nodeID}:${item.itemID}`, kind, sourceItemID: nodeID, sourceSystemID: node.item.locationID,
        destinationItemID: item.itemID, destinationSystemID: item.locationID, status: linkStatus(active),
      });
    }
    if (includePersonalDetails) {
      if (production) setDeadline(production.nextRefreshAtMs);
      for (const facility of [item, ...fitted]) {
        const assignments = readOptionalRow<ReturnType<typeof chemistry.readDigitalChemistryMapStorageAssignments>>(item.itemID,
          () => chemistry.readDigitalChemistryMapStorageAssignments(facility, personalSystemCharacterID, nowMs));
        for (const { sourceIDs, destinationID, active, extraLaneModuleID } of assignments ?? []) {
          const canRun = active && facility.moduleState?.online !== false && (extraLaneModuleID === undefined ||
            fitted.some(module => module.itemID === extraLaneModuleID && module.moduleState?.online === true));
          for (const sourceID of sourceIDs) addProductionLink(sourceID, item.itemID, canRun);
          if (destinationID !== null) addProductionLink(item.itemID, destinationID, canRun);
        }
      }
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
  if (includePersonalDetails) {
    const endpoints = new Map([...localRows.values()].flatMap(({ item }) => {
      const relocation = getAssemblyRelocationState(item);
      return relocation.phase === "anchored" ? [[item.itemID, { item, revision: relocation.revision }] as const] : [];
    }));
    if (endpoints.size > 1) {
      const operations = readOptionalRow<ReturnType<typeof logistics.readPersonalMapLogistics>>(personalSystemCharacterID,
        () => logistics.readPersonalMapLogistics(personalSystemCharacterID, endpoints, nowMs));
      for (const { supplierID, requesterID, active, nextRefreshAtMs: deadline } of operations ?? []) {
        addProductionLink(supplierID, requesterID, active && energy.get(supplierID)?.online === true &&
          energy.get(requesterID)?.online === true);
        setDeadline(deadline);
      }
    }
    const tombstones = readOptionalRow<ReturnType<typeof destruction.listPersonalAssemblyDestructions>>(personalSystemCharacterID,
      () => destruction.listPersonalAssemblyDestructions(personalSystemCharacterID, systemIDs[0], nowMs));
    for (const row of tombstones ?? []) {
      if (row.ownerID !== personalSystemCharacterID || row.solarSystemID !== systemIDs[0] || localRows.has(row.itemID)) continue;
      const position = readPosition(row.position);
      assets.push({
        itemID: row.itemID, typeID: row.typeID, systemID: row.solarSystemID,
        category: row.typeID === NETWORK_NODE_TYPE_ID ? "node" : "assembly", name: row.name || `Assembly ${row.itemID}`,
        status: "destroyed", position, destroyedAtMs: row.destroyedAtMs, ...(position ? { lastAnchored: true } : {}),
      });
    }
  }
  links.push(...productionLinks.values());
  links.push(...redactedGateRoutes);
  const linkedItems = new Set(links.flatMap(link => [link.sourceItemID, link.destinationItemID]));
  return {
    assets: assets.filter(asset => !asset.context || linkedItems.has(asset.itemID)), links,
    ...(includePersonalDetails ? { serverNowMs: nowMs, nextRefreshAtMs: Number.isFinite(nextRefreshAtMs) ? nextRefreshAtMs : null } : {}),
  };
}
