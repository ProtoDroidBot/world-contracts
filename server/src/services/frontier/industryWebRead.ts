import { isAssemblyRelocationSuspended } from "./smartAssemblyRelocationState";
import { isRaspBerth3767371Profile } from "./raspBerth3767371";
import { chemistry3767371Catalog } from "./digitalChemistry3767371Catalog";

const itemStore = require("../inventory/itemStore");
const { canEntitiesInteractLocally } = require("../../space/destiny/identity/interactionScope");
const { getItemSolarSystemID, getJobLanes, MAX_INTERACTION_DISTANCE } = require("./industryRuntime");
const { isSwitchableIndustryType3767371, withFacilityChemistryMode } = require("./industryBlueprints");

const READ_ONLY = Object.freeze({ readOnly: true });
const START_PRODUCTION_ERRORS = {
  FACILITY_OFFLINE: "Bring the Industry facility online before starting production.",
  INVALID_JOB_LANE: "Choose an enabled Industry lane.",
  PRODUCTION_ALREADY_RUNNING: "Production is already running in this lane.",
  INVALID_BLUEPRINT_HASH: "The loaded blueprint changed. Refresh the facility before trying again.",
  BLUEPRINT_NOT_LOADED: "Load a valid Legacy Industry blueprint in this lane before starting production.",
  INSUFFICIENT_INPUTS: "Deposit the materials for at least one run in the Industry lane.",
  OUTPUT_CAPACITY_EXCEEDED: "Withdraw stored products to make room for the next run.",
};

export function getIndustryWebCapability() {
  const config = require("../../config");
  return isRaspBerth3767371Profile(config) ? {
    version: 1,
    operations: ["industry_discover", "industry", "industry_set_mode", "industry_start_production",
      "industry_preview_recipe", "industry_start_recipe"],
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
  const { isDigitalChemistryFacilityType } = require("./digitalChemistry3712181Runtime");
  if (!scope || !itemID || !isDigitalChemistryFacilityType(typeID) ||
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
    ready: state.assemblyStatus !== ASSEMBLY_STATUS_UNDER_CONSTRUCTION && !state.activationCompleteAtMs,
    online: state.assemblyStatus === ASSEMBLY_STATUS_ONLINE && !state.activationCompleteAtMs };
}

function isVisibleIndustryFacility({ item }: NonNullable<ReturnType<typeof ownedFacility>>) {
  const { admits3767371Work, hasDigitalChemistry3767371Job } = require("./digitalChemistry3712181Runtime");
  return isSwitchableIndustryType3767371(item.typeID) || admits3767371Work(item.typeID, item) ||
    hasDigitalChemistry3767371Job(item.itemID, item.ownerID);
}

export function readIndustrySceneFacilities(session, scene, visible): Set<number> {
  const scope = liveScope(session, scene);
  const ids = new Set<number>();
  if (!scope) return ids;
  for (const entity of visible) {
    const result = ownedFacility(scope, entity);
    if (result?.inRange && isVisibleIndustryFacility(result)) ids.add(result.item.itemID);
  }
  return ids;
}

function facilitySummary(result: NonNullable<ReturnType<typeof ownedFacility>>) {
  const { item, online, ready } = result;
  const { admits3767371Work } = require("./digitalChemistry3712181Runtime");
  const chemistry = admits3767371Work(item.typeID, item);
  return {
    itemID: String(item.itemID),
    typeID: String(item.typeID),
    name: String(item.itemName || itemStore.getItemMetadata(item.typeID)?.name || `Facility ${item.typeID}`),
    source: "deployed",
    availability: online ? "online" : "offline",
    mode: chemistry ? "chemistry" : "legacy",
    supportedModes: !chemistry && ready && isSwitchableIndustryType3767371(item.typeID) ? ["chemistry"] : [],
  };
}

function readRecipeInputItems(session, facilityID: number, visible, recipes) {
  const { resolveChemistry3767371Access } = require("./digitalChemistry3712181Access");
  const { requiredInputMaterial } = require("./digitalChemistry3712181Plan");
  const access = resolveChemistry3767371Access(session, facilityID);
  const inputTypes = new Set<string | null>(recipes.flatMap(recipe => recipe.inputs.map(slot => slot.typeID)));
  const locations = new Set<number>([access.shipID]);
  for (const entity of visible) {
    const locationID = positiveID(entity?.itemID);
    if (locationID) locations.add(locationID);
  }
  const items = [];
  for (const locationID of locations) {
    const materials = new Map<number, ReturnType<typeof requiredInputMaterial>>();
    const candidates = itemStore.listContainerItems(access.characterID, locationID, null, READ_ONLY).filter(item => {
      const fixedType = inputTypes.has(String(item.typeID));
      if (!fixedType && !inputTypes.has(null)) return false;
      const material = requiredInputMaterial(chemistry3767371Catalog, item);
      if (!material || (!fixedType && material.quantity_kind !== "continuous")) return false;
      materials.set(item.itemID, material);
      return true;
    });
    const readable = access.filterReadableItems(candidates);
    if (!readable.length) continue;
    const source = locationID === access.shipID ? null : itemStore.findItemById(locationID, READ_ONLY);
    const storageName = source && (source.itemName || itemStore.getItemMetadata(source.typeID)?.name || `Storage ${locationID}`);
    for (const item of readable) {
      const material = materials.get(item.itemID);
      const sourceName = locationID !== access.shipID
        ? storageName || `Storage ${locationID}`
        : item.flagID === itemStore.ITEM_FLAGS.CARGO_HOLD ? "Ship cargo" : "Ship hold";
      items.push({ itemID: String(item.itemID), typeID: String(item.typeID), quantity: material.quantity,
        quantityKind: material.quantity_kind, sourceName });
    }
  }
  return items;
}

function readFacilityDetail(result: ReturnType<typeof resolveIndustryFacility>, session) {
  const { item, online } = result;
  const facility = facilitySummary(result);
  const chemistryEnabled = facility.mode === "chemistry";
  const { readDigitalChemistry3767371Facility } = require("./digitalChemistry3712181Runtime");
  const chemistryState = readDigitalChemistry3767371Facility(item, item.ownerID, online, Number(session._space.shipID));
  const chemistry = chemistryState && { ...chemistryState, inputItems: online && chemistryState.admissionEnabled
    ? readRecipeInputItems(session, item.itemID, result.visible, chemistryState.recipes) : [] };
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
    for (const slot of [...lane.job.inputs, ...lane.job.outputs, ...(lane.job.optionalInputs || [])]) typeIDs.add(slot.typeID);
  }
  for (const item of chemistry?.optionalInputItems || []) typeIDs.add(item.typeID);
  for (const item of chemistry?.inputItems || []) typeIDs.add(item.typeID);
  const typeNames = Object.fromEntries([...typeIDs].map(id => [id, itemStore.getItemMetadata(Number(id))?.name]));
  return { facility, details: {
    job_lane_count: lanes.filter(lane => lane.enabled).length, job_lanes: lanes,
  }, blueprints: [], typeNames, chemistry };
}

function resolveIndustryScene(session) {
  const spaceRuntime = require("../../space/runtime");
  const scope = session._space ? liveScope(session, spaceRuntime.getSceneForSession(session)) : null;
  const visible = scope ? scope.scene.getVisibleEntitiesForSession(session) : [];
  if (!Array.isArray(visible)) refuse("CALL_SERVICE_UNAVAILABLE", "The current scene cannot supply Industry targets.");
  return { scope, visible };
}

function resolveIndustryFacility({ scope, visible }: ReturnType<typeof resolveIndustryScene>, facilityID: number) {
  const result = ownedFacility(scope, visible.find(entity => entity?.itemID === facilityID));
  if (!result || !isVisibleIndustryFacility(result)) {
    refuse("INDUSTRY_FACILITY_UNAVAILABLE", "The facility is no longer acquired by this pilot.");
  }
  if (!result.inRange) refuse("INDUSTRY_FACILITY_OUT_OF_RANGE", "The Industry facility is out of range.");
  return { ...result, visible };
}

export function resolveIndustryWebFacility(session, facilityID: number) {
  return resolveIndustryFacility(resolveIndustryScene(session), facilityID);
}

export function readIndustryWeb(session, requestedFacilityID: number | null) {
  const scene = resolveIndustryScene(session);
  if (requestedFacilityID === null) {
    const facilities = new Map();
    for (const entity of scene.visible) {
      const result = ownedFacility(scene.scope, entity);
      if (result?.inRange && isVisibleIndustryFacility(result)) facilities.set(result.item.itemID, facilitySummary(result));
    }
    return { facilities: [...facilities.values()] };
  }
  return readFacilityDetail(resolveIndustryFacility(scene, requestedFacilityID), session);
}

export function enableIndustryWebChemistry(session, facilityID: number) {
  const result = resolveIndustryWebFacility(session, facilityID);
  if (!isSwitchableIndustryType3767371(result.item.typeID)) {
    refuse("INDUSTRY_MODE_UNAVAILABLE", "This facility does not support changing Industry modes.");
  }
  if (!result.ready) refuse("INDUSTRY_MODE_UNAVAILABLE", "Wait for the facility to finish construction or activation before changing modes.");
  const { admits3767371Work } = require("./digitalChemistry3712181Runtime");
  if (admits3767371Work(result.item.typeID, result.item)) return readFacilityDetail(result, session);
  const { getProductions, invalidStoredProduction } = require("./industryProduction");
  if (invalidStoredProduction(result.item)) {
    refuse("INDUSTRY_MODE_UNAVAILABLE", "The facility’s saved Legacy Industry production could not be read.");
  }
  if (getProductions(result.item, Date.now(), READ_ONLY).some(({ production }) => production && production.state !== "STOPPED")) {
    refuse("INDUSTRY_MODE_UNAVAILABLE", "Finish or discontinue Legacy Industry production before changing modes.");
  }

  const updated = itemStore.updateInventoryItem(facilityID,
    (current) => ({ ...current, customInfo: withFacilityChemistryMode(current) }), { durable: true });
  if (!updated.success) refuse("INDUSTRY_MODE_STORE_UNAVAILABLE", "The facility mode could not be saved. Try again.");
  return readFacilityDetail({ ...result, item: updated.data }, session);
}

export function startIndustryWebProduction(session, facilityID: number, fields: Record<string, unknown>) {
  const { laneID, blueprintID, blueprintHash, runs, expectedJobID } = fields;
  const isDecimalID = (value: unknown): value is string => typeof value === "string" &&
    /^[1-9]\d{0,15}$/.test(value) && positiveID(Number(value)) > 0;
  if (!positiveID(laneID) || !isDecimalID(blueprintID) || typeof blueprintHash !== "string" ||
      !/^[a-f0-9]{64}$/.test(blueprintHash) || (runs !== null && !positiveID(runs)) ||
      (expectedJobID !== null && !isDecimalID(expectedJobID))) {
    refuse("CALL_INVALID", "Provide an exact blueprint, lane, run count, and current job ID to start production.");
  }

  const facility = resolveIndustryWebFacility(session, facilityID);
  if (!isSwitchableIndustryType3767371(facility.item.typeID) || facilitySummary(facility).mode !== "legacy") {
    refuse("INDUSTRY_PRODUCTION_UNAVAILABLE", "This facility does not accept new Legacy Industry jobs.");
  }
  if (!facility.online) refuse("FACILITY_OFFLINE", START_PRODUCTION_ERRORS.FACILITY_OFFLINE);

  const { getProduction, startProduction } = require("./industryProduction");
  const previous = getProduction(facility.item, laneID, Date.now(), READ_ONLY);
  if ((previous ? String(previous.jobID) : null) !== expectedJobID) {
    refuse("INDUSTRY_PRODUCTION_CHANGED", "The lane’s production changed. Refresh the facility before starting another job.");
  }

  const started = startProduction(session, facilityID, Number(blueprintID), blueprintHash, runs, { laneID });
  if (!started.success) {
    const code = started.errorMsg;
    if (Object.hasOwn(START_PRODUCTION_ERRORS, code)) refuse(code, START_PRODUCTION_ERRORS[code]);
    refuse("INDUSTRY_PRODUCTION_UNAVAILABLE", "Legacy Industry could not start the job. Refresh the facility and try again.");
  }

  const { trackIndustryProduction } = require("./industryProductionWorker");
  const { publishIndustryProductionResult } = require("./industryNotifications");
  trackIndustryProduction(started.data.facility);
  try { publishIndustryProductionResult(started, session); }
  catch (error) { require("../../utils/logger").warn(`[industry] Production notification failed: ${error.message}`); }
  return {
    ...readFacilityDetail({ ...facility, item: started.data.facility }, session),
    startedJobID: String(started.data.production.jobID),
  };
}
