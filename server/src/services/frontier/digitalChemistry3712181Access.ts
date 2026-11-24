const catalog = require("./data/chemistry3712181.json");
const industry = require("./industryRuntime");
const { resolveIndustryInventory, isIndustryInventoryItemAllowed } = require("./industryInventoryAccess");
const { readConstructionState, isPortableAssemblyType, ASSEMBLY_STATUS_ONLINE } = require("./deploymentRuntime");
const inventory = require("../inventory/itemStore");
const { SMART_STORAGE_FLAG } = require("./smartStorageUnitRuntime");
const { isSuiStorageSingletonAvailable } = require("./suiStorageSingletonState");
const jettison = require("../ship/jettisonRuntime");
const { MAX_CARGO_CONTAINER_TRANSFER_DISTANCE_METERS } = require("../ship/cargoContainerRuntime");
const space = require("../../space/runtime");
const { canEntitiesInteractLocally } = require("../../space/destiny/identity/interactionScope");

function deny(code: string): never {
  throw Object.assign(new Error(code), { code });
}

function resolveChemistryAccess(session, facilityID, creationID = null) {
  const characterID = Number(session?.characterID || session?.charid);
  const fitted = creationID !== null;
  const options = fitted ? { creationHost: { creationID, moduleItemID: facilityID, characterID } } : {};
  const valid = industry.validateFacility(session, facilityID, options, typeID => Boolean(catalog.facilities[typeID]));
  if (!valid.success) {
    if (valid.errorMsg === "FACILITY_OUT_OF_RANGE" || valid.errorMsg === "FACILITY_NOT_IN_CURRENT_SYSTEM") deny("DigitalChemistryFacilityError_OutOfRange");
    if (valid.errorMsg === "ASSEMBLY_UNDER_CONSTRUCTION" || valid.errorMsg === "ASSEMBLY_ACTIVATING") deny("DigitalChemistryFacilityError_FacilityOffline");
    if (valid.errorMsg === "FACILITY_NOT_FOUND") deny("DigitalChemistryFacilityError_NotAFacility");
    deny("DigitalChemistryFacilityError_AccessDenied");
  }
  const { facility, ship } = valid.data;
  if (Number(facility.categoryID) !== (fitted ? 7 : 22)) deny("DigitalChemistryFacilityError_NotAFacility");
  const online = fitted
    ? facility.moduleState?.online !== false && !require("./creationRuntime").readCreationState(ship)?.poweredOff
    : readConstructionState(facility)?.assemblyStatus === ASSEMBLY_STATUS_ONLINE;
  if (!online) {
    deny("DigitalChemistryFacilityError_FacilityOffline");
  }
  const stationID = Number(session.stationid2 || session.stationid || 0);
  const anchorID = fitted ? ship.itemID : facility.itemID;
  // AssemblyClientFacility measures from the pilot's ship with
  // maxAssemblyInteractionDistance. Creation uses the cargo transfer distance.
  const range = fitted ? MAX_CARGO_CONTAINER_TRANSFER_DISTANCE_METERS : 5000;
  const locations = new Set<number>(), flags = new Set<number>();
  const capacities = new Map<string, number>();
  const destinationOwners = new Map<string, number>();
  function container(locationID: number, flagID: number, rangeError: string,
    storageSource = false, refreshingStatus = false) {
    if (fitted && stationID && locationID === stationID && flagID === inventory.ITEM_FLAGS.HANGAR) {
      return { flagID, capacity: Infinity, station: true };
    }
    const resolved = resolveIndustryInventory(session, locationID, flagID, { ...options, refreshingStatus }, range);
    if (["FACILITY_OUT_OF_RANGE", "FACILITY_NOT_IN_CURRENT_SYSTEM", "ASSEMBLY_OUT_OF_RANGE",
      "ASSEMBLY_NOT_IN_CURRENT_SYSTEM"].includes(resolved.errorMsg)) deny(rangeError);
    if (!resolved.success || resolved.data.virtualInventory) return null;
    if (resolved.data.smartAssemblyID && !(storageSource && !fitted && resolved.data.smartAssemblyKind === "storage_unit")) return null;
    if (locationID !== ship.itemID && !stationID) {
      const anchor = space.getEntity(session, ship.itemID), other = space.getEntity(session, locationID);
      if (!anchor || !other || !canEntitiesInteractLocally(anchor, other)) return null;
      const distance = space.getSceneForSession(session)?.getCommandTimeEntitySurfaceDistance?.(anchor, other);
      if (!Number.isFinite(distance) || distance > range) deny(rangeError);
    }
    return resolved.data;
  }
  function resolveStorageSource(storageID: number, refreshingStatus = false) {
    const source = container(storageID, SMART_STORAGE_FLAG, "DigitalChemistryInputError_OutOfRange", true, refreshingStatus);
    if (source?.smartAssemblyKind !== "storage_unit") deny("DigitalChemistryInputError_AccessDenied");
    return source;
  }
  function resolveStorageDestination(storageID: number, refreshingStatus = false) {
    const target = container(storageID, SMART_STORAGE_FLAG, "DigitalChemistryJobError_DestinationOutOfRange", true, refreshingStatus);
    if (target?.smartAssemblyKind !== "storage_unit" || Number(target.item.ownerID) !== characterID ||
        (!refreshingStatus && !isSuiStorageSingletonAvailable(storageID, characterID))) {
      deny("DigitalChemistryJobError_DestinationRefused");
    }
    return target;
  }
  return {
    characterID, facilityID: facility.itemID, facilityTypeID: facility.typeID,
    laneCount: fitted || isPortableAssemblyType(facility.typeID) ? 1 : industry.configuredLaneCountForType(facility.typeID),
    locationID: anchorID, shipID: ship.itemID,
    get sourceLocationIDs() { return [...locations]; },
    get sourceFlagIDs() { return [...flags]; },
    accessibleLocationIDs: stationID ? [stationID] : [],
    resolveStorageSource, resolveStorageDestination,
    canReadItem(item, refreshingStatus = false) {
      if (!item || item.ownerID !== characterID) return false;
      const source = container(item.locationID, item.flagID, "DigitalChemistryInputError_OutOfRange", true, refreshingStatus);
      if (!source || (!source.station && !isIndustryInventoryItemAllowed(source, item))) return false;
      locations.add(item.locationID);
      flags.add(item.flagID);
      return true;
    },
    validateDestination(locationID, flagID, outputs = [], storageDelivery = false) {
      if (locationID == null || flagID == null || !Number.isSafeInteger(Number(locationID)) ||
          Number(locationID) <= 0 || !Number.isSafeInteger(Number(flagID)) || Number(flagID) < 0)
        deny("DigitalChemistryJobError_DestinationNotFound");
      const target = storageDelivery
        ? resolveStorageDestination(Number(locationID))
        : container(Number(locationID), Number(flagID), "DigitalChemistryJobError_DestinationOutOfRange");
      if (!target) deny("DigitalChemistryJobError_DestinationRefused");
      for (const output of outputs) {
        const metadata = inventory.getItemMetadata(output.typeID ?? output.type_id);
        if (!target.station && !isIndustryInventoryItemAllowed(target, metadata)) deny("DigitalChemistryJobError_DestinationRefused");
      }
      capacities.set(`${locationID}:${flagID}`, target.capacity);
      if (storageDelivery) destinationOwners.set(`${locationID}:${flagID}`, target.inventoryOwnerID);
      return true;
    },
    getDestinationCapacity({ locationID, flagID }) { return capacities.get(`${locationID}:${flagID}`); },
    getDestinationInventoryOwnerID({ locationID, flagID }) { return destinationOwners.get(`${locationID}:${flagID}`); },
  };
}

function withChemistryJettison(session, access, deliver) {
  if (!session?._space || session.stationid || session.stationid2) deny("DigitalChemistryJobError_DestinationNotFound");
  const created = jettison.createJetcanForSession(session);
  if (!created.success) deny("DigitalChemistryJobError_DestinationNotFound");
  const canID = created.data.containerID;
  try {
    const capacity = Number(inventory.findItemById(canID)?.capacity);
    if (!(capacity > 0)) deny("DigitalChemistryJobError_DestinationRefused");
    deliver(canID, 0, { ...access,
      validateDestination: (locationID, flagID) => {
        if (locationID !== canID || flagID !== 0) deny("DigitalChemistryJobError_DestinationRefused");
        return true;
      },
      getDestinationCapacity: () => capacity,
    });
    return canID;
  } catch (error) {
    jettison.maybeExpireEmptySpaceContainer(session, canID);
    throw error;
  }
}

module.exports = { resolveChemistryAccess, withChemistryJettison };
