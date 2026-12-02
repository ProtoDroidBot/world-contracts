import { isAssemblyRelocationSuspended } from "./smartAssemblyRelocationState";
import { isRaspBerth3767371Profile } from "./raspBerth3767371";

const itemStore = require("../inventory/itemStore");
const { canEntitiesInteractLocally } = require("../../space/destiny/identity/interactionScope");
const { getItemSolarSystemID, getJobLanes, MAX_INTERACTION_DISTANCE } = require("./industryRuntime");

// These deployed types share the exact-build Printer read fixtures.
const SUPPORTED_TYPES = new Set([87119, 88067]);
const READ_ONLY = Object.freeze({ readOnly: true });

export function getIndustryWebCapability() {
  const config = require("../../config");
  return isRaspBerth3767371Profile(config) ? {
    version: 1,
    operations: ["industry_discover", "industry"],
    retailChemistry: config.frontier3767371RetailChemistryEnabled === true,
  } : null;
}

function refuse(code: string, message: string): never {
  throw Object.assign(new Error(message), { code });
}

function positiveID(value: unknown): number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0 ? value : 0;
}

function liveScope(session, scene) {
  const characterID = positiveID(Number(session.characterID || session.charid));
  const shipID = positiveID(Number(session._space?.shipID));
  const systemID = positiveID(Number(session._space?.systemID));
  if (!characterID || !shipID || !systemID || session.stationid || session.stationid2 ||
      session.structureid || session.structureID) return null;
  if (!scene || typeof scene.getShipEntityForSession !== "function" ||
      typeof scene.getCommandTimeEntitySurfaceDistance !== "function" ||
      typeof scene.getVisibleEntitiesForSession !== "function") {
    refuse("CALL_SERVICE_UNAVAILABLE", "The selected pilot’s current scene is unavailable.");
  }
  const shipEntity = scene.getShipEntityForSession(session);
  const ship = itemStore.findItemById(shipID, READ_ONLY);
  if (shipEntity?.itemID !== shipID || ship?.categoryID !== 6 || ship.ownerID !== characterID ||
      getItemSolarSystemID(ship) !== systemID) return null;
  return { characterID, shipEntity, scene, systemID };
}

function ownedFacility(scope: ReturnType<typeof liveScope>, entity) {
  const itemID = positiveID(entity?.itemID);
  const typeID = positiveID(Number(entity?.slimTypeID || entity?.typeID));
  if (!scope || !itemID || !SUPPORTED_TYPES.has(typeID) ||
      !canEntitiesInteractLocally(scope.shipEntity, entity)) return null;
  const item = itemStore.findItemById(itemID, READ_ONLY);
  if (item?.itemID !== itemID || item.categoryID !== 22 || item.typeID !== typeID ||
      item.ownerID !== scope.characterID || item.flagID !== 0 || item.locationID !== scope.systemID ||
      !item.spaceState?.position || getItemSolarSystemID(item) !== scope.systemID ||
      isAssemblyRelocationSuspended(item)) return null;
  const { readConstructionState, ASSEMBLY_STATUS_ONLINE, ASSEMBLY_STATUS_OFFLINE,
    ASSEMBLY_STATUS_UNDER_CONSTRUCTION } = require("./deploymentRuntime");
  const state = readConstructionState(item);
  if (!state || state.assemblyTypeID !== typeID || state.ownerID !== scope.characterID ||
      state.solarSystemID !== scope.systemID || ![ASSEMBLY_STATUS_ONLINE, ASSEMBLY_STATUS_OFFLINE,
        ASSEMBLY_STATUS_UNDER_CONSTRUCTION].includes(state.assemblyStatus)) return null;
  const distance = scope.scene.getCommandTimeEntitySurfaceDistance(scope.shipEntity, entity);
  return { item, inRange: Number.isFinite(distance) && distance <= MAX_INTERACTION_DISTANCE,
    online: state.assemblyStatus === ASSEMBLY_STATUS_ONLINE && !state.activationCompleteAtMs };
}

export function readIndustrySceneFacilities(session, scene, visible): Set<number> {
  const scope = liveScope(session, scene);
  const ids = new Set<number>();
  if (!scope) return ids;
  for (const entity of visible) {
    const result = ownedFacility(scope, entity);
    if (result?.inRange) ids.add(result.item.itemID);
  }
  return ids;
}

function facilitySummary(result: NonNullable<ReturnType<typeof ownedFacility>>, chemistryEnabled: boolean) {
  const { item, online } = result;
  return {
    itemID: String(item.itemID),
    typeID: String(item.typeID),
    name: String(item.itemName || itemStore.getItemMetadata(item.typeID)?.name || `Facility ${item.typeID}`),
    source: "deployed",
    availability: online ? "online" : "offline",
    mode: chemistryEnabled ? "chemistry" : "legacy",
  };
}

function readFacilityDetail(result: NonNullable<ReturnType<typeof ownedFacility>>, session, chemistryEnabled: boolean) {
  const { item, online } = result;
  const { readDigitalChemistry3767371Facility } = require("./digitalChemistry3712181Runtime");
  const chemistry = readDigitalChemistry3767371Facility(item, item.ownerID, online);
  const typeIDs = new Set<string>();
  function slots(rows) {
    return Object.fromEntries(Object.entries<any>(rows).map(([id, row]) => {
      typeIDs.add(id);
      return [id, { type_id: id, quantity_per_run: row.quantity_per_run,
        max_storable_quantity: row.max_storable_quantity }];
    }));
  }
  const lanes = getJobLanes(item, session, READ_ONLY).flatMap(lane => {
    const { blueprint, items, production } = lane;
    const materialIDs = [...Object.keys(items.inputs), ...Object.keys(items.outputs)];
    if (chemistryEnabled && !blueprint && !production && !materialIDs.length) return [];
    for (const id of materialIDs) typeIDs.add(id);
    return [{ lane_id: lane.laneID, enabled: lane.enabled && !chemistryEnabled,
      can_use: online && lane.canUse && !chemistryEnabled,
      can_manage: online && lane.canManage && !chemistryEnabled,
      items, blueprint: blueprint ? { blueprint_id: String(blueprint.blueprint_id),
        run_time: blueprint.run_time, content_hash: blueprint.content_hash,
        inputs: slots(blueprint.inputs), outputs: slots(blueprint.outputs) } : null,
      production: production ? {
        job_id: String(production.jobID), state: production.state,
        start_time: production.runStartedAtMs, end_time: production.runEndAtMs,
        requested_runs: production.requestedRuns, completed_runs: production.completedRuns,
        stop_reason: production.stopReason,
      } : null,
    }];
  });
  for (const recipe of chemistry?.recipes || []) {
    for (const slot of [...recipe.inputs, ...recipe.outputs]) if (slot.typeID) typeIDs.add(slot.typeID);
  }
  for (const lane of chemistry?.lanes || []) {
    if (!lane.job) continue;
    for (const slot of [...lane.job.inputs, ...lane.job.outputs]) typeIDs.add(slot.typeID);
  }
  const typeNames = Object.fromEntries([...typeIDs].map(id => [id, itemStore.getItemMetadata(Number(id))?.name]));
  return { facility: facilitySummary(result, chemistryEnabled), details: {
    job_lane_count: lanes.filter(lane => lane.enabled).length, job_lanes: lanes,
  }, blueprints: [], typeNames, chemistry };
}

export function readIndustryWeb(session, requestedFacilityID: number | null, chemistryEnabled: boolean) {
  const spaceRuntime = require("../../space/runtime");
  const scope = session._space ? liveScope(session, spaceRuntime.getSceneForSession(session)) : null;
  const visible = scope ? scope.scene.getVisibleEntitiesForSession(session) : [];
  if (!Array.isArray(visible)) refuse("CALL_SERVICE_UNAVAILABLE", "The current scene cannot supply Industry targets.");
  if (requestedFacilityID === null) {
    const facilities = new Map();
    for (const entity of visible) {
      const result = ownedFacility(scope, entity);
      if (result?.inRange) facilities.set(result.item.itemID, facilitySummary(result, chemistryEnabled));
    }
    return { facilities: [...facilities.values()] };
  }
  const result = ownedFacility(scope, visible.find(entity => entity?.itemID === requestedFacilityID));
  if (!result) refuse("INDUSTRY_FACILITY_UNAVAILABLE", "The facility is no longer acquired by this pilot.");
  if (!result.inRange) refuse("INDUSTRY_FACILITY_OUT_OF_RANGE", "The Industry facility is out of range.");
  return readFacilityDetail(result, session, chemistryEnabled);
}
