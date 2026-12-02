import { chemistry3712181Catalog } from "./digitalChemistry3712181Catalog";
import { chemistry3767371Catalog } from "./digitalChemistry3767371Catalog";
import { isLocalShipyardPolicyType } from "./localShipyard3712181";
import { isShelterCargoHull, isShelterInventoryType, validateShelterCargoAccess } from "./shelterInventoryRuntime";
const industry = require("./industryRuntime");
const { isNeotype } = require("./digitalChemistry3712181Plan");
const { resolveIndustryInventory, isIndustryInventoryItemAllowed } = require("./industryInventoryAccess");
const { readConstructionState, isPortableAssemblyType, ASSEMBLY_STATUS_ONLINE } = require("./deploymentRuntime");
const inventory = require("../inventory/itemStore");
const reference = require("../_shared/referenceData");
const { SMART_STORAGE_FLAG, getStorageComponent } = require("./smartStorageUnitRuntime");
const { FIELD_STORAGE_INVENTORY_FLAG, getFieldStorageComponent } = require("./fieldStorageInventoryRuntime");
const { isSuiStorageSingletonAvailable } = require("./suiStorageSingletonState");
const jettison = require("../ship/jettisonRuntime");
const { MAX_CARGO_CONTAINER_TRANSFER_DISTANCE_METERS } = require("../ship/cargoContainerRuntime");
const space = require("../../space/runtime");
const { canEntitiesInteractLocally } = require("../../space/destiny/identity/interactionScope");

export type FittedChemistryHost = number | { assemblyID: number };

function deny(code: string): never {
  throw Object.assign(new Error(code), { code });
}

export function readSmartAssemblyChemistryCargoBay(assembly) {
  if (Number(assembly?.categoryID) !== 22) return null;
  const smartStorage = getStorageComponent(assembly.typeID);
  if (smartStorage) {
    return {
      location_id: assembly.itemID,
      flag_id: SMART_STORAGE_FLAG,
      capacity: smartStorage.storageCapacity,
      allow_take: true,
      allow_add: true,
      inventory_kind: "smart_storage",
    };
  }
  const capacity = Number(assembly.capacity ?? inventory.getItemMetadata(assembly.typeID)?.capacity);
  if (!Number.isFinite(capacity) || capacity <= 0) return null;

  const component = reference.readStaticRows(reference.TABLE.SPACE_COMPONENTS_BY_TYPE)
    .find(row => Number(row.typeID ?? row._key) === Number(assembly.typeID));
  const bay = component?.cargoBay;
  if (!component?.smartDeployable || !bay || Number(bay.hidden) === 1) return null;

  const allow_take = Number(bay.allowUserTake) === 1;
  const allow_add = Number(bay.allowUserAdd) === 1;
  const fieldStorage = getFieldStorageComponent(assembly.typeID);
  return allow_take || allow_add ? {
    location_id: assembly.itemID,
    flag_id: fieldStorage ? FIELD_STORAGE_INVENTORY_FLAG : inventory.ITEM_FLAGS.CARGO_HOLD,
    capacity,
    allow_take,
    allow_add,
    ...(fieldStorage ? { inventory_kind: "field_storage" } : {}),
  } : null;
}

function resolveAssemblyHostedFacility(session, facilityID, assemblyID: number, catalog) {
  const { resolveSmartAssemblyFittingHost, findSmartAssemblyFittedModule } = require("./smartAssemblyFittingRuntime");
  const host = resolveSmartAssemblyFittingHost(session, assemblyID);
  if (!host.success) return host;
  const { item: assembly, ship } = host.data;
  const facility = findSmartAssemblyFittedModule(assembly, facilityID);
  if (!facility || !catalog.facilities[facility.typeID]) {
    return { success: false, errorMsg: "FACILITY_NOT_FOUND" };
  }
  return { success: true, data: { facility, ship, assembly } };
}

function resolveChemistryAccess(session, facilityID, fittedHost: FittedChemistryHost = null, target3767371 = false) {
  const characterID = Number(session?.characterID || session?.charid);
  const fitted = fittedHost !== null;
  const catalog = target3767371 ? chemistry3767371Catalog : chemistry3712181Catalog;
  const options = typeof fittedHost === "number"
    ? { creationHost: { creationID: fittedHost, moduleItemID: facilityID, characterID } } : {};
  const valid = fittedHost && typeof fittedHost === "object"
    ? resolveAssemblyHostedFacility(session, facilityID, fittedHost.assemblyID, catalog)
    : industry.validateFacility(session, facilityID, options, typeID => Object.hasOwn(catalog.facilities, typeID));
  if (!valid.success) {
    if (["FACILITY_OUT_OF_RANGE", "FACILITY_NOT_IN_CURRENT_SYSTEM", "ASSEMBLY_OUT_OF_RANGE",
      "ASSEMBLY_NOT_IN_CURRENT_SYSTEM"].includes(valid.errorMsg)) deny("DigitalChemistryFacilityError_OutOfRange");
    if (["ASSEMBLY_UNDER_CONSTRUCTION", "ASSEMBLY_ACTIVATING", "FACILITY_OFFLINE"].includes(valid.errorMsg))
      deny("DigitalChemistryFacilityError_FacilityOffline");
    if (valid.errorMsg === "FACILITY_NOT_FOUND" || valid.errorMsg === "ASSEMBLY_NOT_FOUND") deny("DigitalChemistryFacilityError_NotAFacility");
    deny("DigitalChemistryFacilityError_AccessDenied");
  }
  const { facility, ship, assembly } = valid.data;
  if (Number(facility.categoryID) !== (fitted ? 7 : 22)) deny("DigitalChemistryFacilityError_NotAFacility");
  const hostOnline = fitted && !assembly
    ? !require("./creationRuntime").readCreationState(ship)?.poweredOff
    : readConstructionState(assembly || facility)?.assemblyStatus === ASSEMBLY_STATUS_ONLINE;
  if (!hostOnline || (fitted && facility.moduleState?.online === false)) {
    deny("DigitalChemistryFacilityError_FacilityOffline");
  }
  const stationID = Number(session.stationid2 || session.stationid || 0);
  const anchorID = assembly?.itemID ?? (fitted ? ship.itemID : facility.itemID);
  const onboardCargo = assembly ? readSmartAssemblyChemistryCargoBay(assembly) : null;
  const isBerth = !fitted && isLocalShipyardPolicyType(Number(facility.typeID));
  const assemblyLaneEffect = fitted ? null : require("./smartAssemblyFittingRuntime")
    .readSmartAssemblyChemistryLaneEffect(facility);
  const optionalInputModuleIDs: number[] = fitted && !assembly
    ? require("./creationRuntime").readCreationOptionalInputModuleIDs(ship, characterID)
    : require("./smartAssemblyFittingRuntime").readSmartAssemblyOptionalInputModuleIDs(assembly || facility);
  // Unfitted facilities measure from the pilot's ship. A fitted facility uses
  // the cargo transfer distance from the hull or assembly carrying its module.
  const range = fitted ? MAX_CARGO_CONTAINER_TRANSFER_DISTANCE_METERS : 5000;
  const locations = new Set<number>(), flags = new Set<number>();
  const capacities = new Map<string, number>();
  const destinationOwners = new Map<string, number>();
  function container(locationID: number, flagID: number, rangeError: string,
    forInput = false, refreshingStatus = false) {
    if (onboardCargo) {
      if (locationID !== onboardCargo.location_id || flagID !== onboardCargo.flag_id ||
          !(forInput ? onboardCargo.allow_take : onboardCargo.allow_add)) return null;
      if (onboardCargo.inventory_kind) {
        // Structured holds retain their stock pilot-to-assembly access and capacity rules.
        const resolved = resolveIndustryInventory(session, locationID, flagID, { ...options, refreshingStatus });
        if (["FACILITY_OUT_OF_RANGE", "FACILITY_NOT_IN_CURRENT_SYSTEM", "ASSEMBLY_OUT_OF_RANGE",
          "ASSEMBLY_NOT_IN_CURRENT_SYSTEM"].includes(resolved.errorMsg)) deny(rangeError);
        if (!resolved.success) return null;
        if (onboardCargo.inventory_kind === "smart_storage") {
          return resolved.data.smartAssemblyKind === "storage_unit" && resolved.data.inventoryOwnerID === characterID
            ? resolved.data : null;
        }
        return resolved.data.inventoryKind === "field_storage" ? resolved.data : null;
      }
      return { item: assembly, flagID, capacity: onboardCargo.capacity };
    }
    if (fitted && stationID && locationID === stationID && flagID === inventory.ITEM_FLAGS.HANGAR) {
      return { flagID, capacity: Infinity, station: true };
    }
    const resolved = resolveIndustryInventory(session, locationID, flagID,
      { ...options, refreshingStatus, allowCapsuleCargoSource: forInput && isBerth },
      range, assembly?.itemID ?? null);
    if (["FACILITY_OUT_OF_RANGE", "FACILITY_NOT_IN_CURRENT_SYSTEM", "ASSEMBLY_OUT_OF_RANGE",
      "ASSEMBLY_NOT_IN_CURRENT_SYSTEM"].includes(resolved.errorMsg)) deny(rangeError);
    if (!resolved.success || resolved.data.virtualInventory) return null;
    if (resolved.data.smartAssemblyID &&
        !(resolved.data.smartAssemblyKind === "storage_unit" && (assembly || (forInput && !fitted)))) return null;
    if (assembly && resolved.data.inventoryKind === "field_storage") {
      const policy = getFieldStorageComponent(resolved.data.item.typeID);
      if (!(forInput ? policy?.allowUserTake : policy?.allowUserAdd)) return null;
    }
    if (!assembly && locationID !== ship.itemID && !stationID) {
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
  function resolveShelterDestination(shelter, flagID: number, outputs) {
    if (!isBerth || flagID !== inventory.ITEM_FLAGS.CARGO_HOLD) {
      deny("DigitalChemistryJobError_DestinationRefused");
    }
    const target = validateShelterCargoAccess(session, shelter, "add");
    if (!target.success) {
      deny(target.errorMsg === "FACILITY_OUT_OF_RANGE" ? "DigitalChemistryJobError_DestinationOutOfRange"
        : "DigitalChemistryJobError_DestinationRefused");
    }
    for (const output of outputs) {
      const typeID = output.typeID ?? output.type_id;
      const metadata = inventory.getItemMetadata(typeID);
      if (output.refund || isNeotype(catalog, typeID) || !isShelterCargoHull({ ...metadata, singleton: 0 })) {
        deny("DigitalChemistryJobError_DestinationRefused");
      }
    }
    return target.data;
  }
  function inputSource({ locationID, flagID }, refreshingStatus = false) {
    return container(locationID, flagID, "DigitalChemistryInputError_OutOfRange", true, refreshingStatus);
  }
  function canReadFrom(source, item) {
    return source && (source.station || isIndustryInventoryItemAllowed(source, item));
  }
  return {
    characterID, facilityID: facility.itemID, facilityTypeID: facility.typeID,
    laneCount: fitted || isPortableAssemblyType(facility.typeID) ? 1 : industry.configuredLaneCountForType(facility.typeID),
    assemblyLaneEffect,
    optionalInputModuleIDs,
    assemblyCargoOriginID: assembly?.itemID,
    onboardCargo,
    locationID: anchorID, shipID: ship.itemID,
    get sourceLocationIDs() { return [...locations]; },
    get sourceFlagIDs() { return [...flags]; },
    accessibleLocationIDs: stationID ? [stationID] : [],
    resolveStorageSource, resolveStorageDestination,
    canReadItem(item, refreshingStatus = false) {
      if (!item || item.ownerID !== characterID) return false;
      if (!canReadFrom(inputSource(item, refreshingStatus), item)) return false;
      locations.add(item.locationID);
      flags.add(item.flagID);
      return true;
    },
    filterReadableItems<T extends { ownerID: number; locationID: number; flagID: number }>(items: T[]): T[] {
      const sources = new Map<string, ReturnType<typeof inputSource>>();
      return items.filter(item => {
        if (item.ownerID !== characterID) return false;
        const key = `${item.locationID}:${item.flagID}`;
        if (!sources.has(key)) {
          try {
            sources.set(key, inputSource(item));
          } catch (error) {
            if (error?.code !== "DigitalChemistryInputError_OutOfRange") throw error;
            sources.set(key, null);
          }
        }
        return canReadFrom(sources.get(key), item);
      });
    },
    validateDestination(locationID, flagID, outputs = [], storageDelivery = false) {
      if (locationID == null || flagID == null || !Number.isSafeInteger(Number(locationID)) ||
          Number(locationID) <= 0 || !Number.isSafeInteger(Number(flagID)) || Number(flagID) < 0)
        deny("DigitalChemistryJobError_DestinationNotFound");
      const destinationItem = inventory.findItemById(Number(locationID));
      if (isShelterInventoryType(destinationItem?.typeID)) {
        const shelter = resolveShelterDestination(destinationItem, Number(flagID), outputs);
        capacities.set(`${locationID}:${flagID}`, shelter.capacity);
        return true;
      }
      const target = storageDelivery || (assembly && Number(flagID) === SMART_STORAGE_FLAG)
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

function resolveChemistry3767371Access(session, facilityID, fittedHost: FittedChemistryHost = null) {
  return resolveChemistryAccess(session, facilityID, fittedHost, true);
}

function withChemistryJettison(session, access, deliver) {
  if (!session?._space || session.stationid || session.stationid2) deny("DigitalChemistryJobError_DestinationNotFound");
  if (access.onboardCargo) deny("DigitalChemistryJobError_DestinationRefused");
  const created = jettison.createJetcanForSession(session);
  if (!created.success) deny("DigitalChemistryJobError_DestinationNotFound");
  const canID = created.data.containerID;
  try {
    const capacity = Number(inventory.findItemById(canID)?.capacity);
    if (!(capacity > 0)) deny("DigitalChemistryJobError_DestinationRefused");
    if (access.assemblyCargoOriginID) access.validateDestination(canID, 0);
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

export { resolveChemistryAccess, resolveChemistry3767371Access, withChemistryJettison };
