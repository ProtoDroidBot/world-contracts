const itemStore = require("../inventory/itemStore");
const { usesLocalShipyardProfile } = require("./localShipyard3712181");
const { canEntitiesInteractLocally } = require("../../space/destiny/identity/interactionScope");

export const SHELTER_TYPE_IDS = Object.freeze([88093, 88094]);

export function isShelterInventoryType(typeID: number): boolean {
  return usesLocalShipyardProfile() && SHELTER_TYPE_IDS.includes(Number(typeID));
}

export function isShelterCargoHull(item: any): boolean {
  return Number(item?.categoryID) === 6 && Number(item?.singleton) === 0;
}

export function validateShelterCargoAccess(
  session: any,
  shelter: any,
  action: "add" | "take",
  { refreshingStatus = false } = {},
) {
  const characterID = Number(session?.characterID || session?.charid);
  const systemID = Number(session?._space?.systemID || session?.solarsystemid2 || session?.solarsystemid);
  const shipID = Number(session?._space?.shipID || session?.shipid || session?.shipID);
  if (!isShelterInventoryType(shelter?.typeID) || Number(shelter.categoryID) !== 22 ||
      Number(shelter.flagID) !== 0 || !characterID || Number(shelter.ownerID) !== characterID ||
      !systemID || Number(shelter.locationID) !== systemID ||
      session?.stationid || session?.stationid2 || session?.structureid || session?.structureid2) {
    return { success: false as const, errorMsg: "ACCESS_DENIED" };
  }

  const deployment = require("./deploymentRuntime");
  const state = deployment.readConstructionState(shelter);
  const { isAssemblyRelocationSuspended } = require("./smartAssemblyRelocationState");
  const definition = require("./berthingRuntime").getSmartHangarDefinition(shelter.typeID);
  const allowsAction = action === "add" ? definition?.allowUserAdd : definition?.allowUserTake;
  if (!allowsAction || !state || Number(state.assemblyTypeID) !== Number(shelter.typeID) ||
      state.assemblyStatus === deployment.ASSEMBLY_STATUS_UNDER_CONSTRUCTION ||
      (!refreshingStatus && state.assemblyStatus !== deployment.ASSEMBLY_STATUS_ONLINE) ||
      deployment.isAssemblyActivationPending(shelter) || isAssemblyRelocationSuspended(shelter)) {
    return { success: false as const, errorMsg: "ASSEMBLY_OFFLINE" };
  }

  const activeShip = itemStore.getActiveShipItem(characterID);
  if (!activeShip || Number(activeShip.itemID) !== shipID || Number(activeShip.ownerID) !== characterID ||
      Number(activeShip.locationID) !== systemID || Number(activeShip.flagID) !== 0) {
    return { success: false as const, errorMsg: "ACCESS_DENIED" };
  }
  const space = require("../../space/runtime");
  const shipEntity = space.getEntity(session, shipID);
  const shelterEntity = space.getEntity(session, shelter.itemID);
  const distance = shipEntity && shelterEntity && canEntitiesInteractLocally(shipEntity, shelterEntity)
    ? space.getSceneForSession(session)?.getCommandTimeEntitySurfaceDistance?.(shipEntity, shelterEntity)
    : Infinity;
  if (!Number.isFinite(distance) || distance > definition.accessRange) {
    return { success: false as const, errorMsg: "FACILITY_OUT_OF_RANGE" };
  }

  const capacity = Number(itemStore.getItemMetadata(shelter.typeID).capacity);
  if (!Number.isFinite(capacity) || capacity <= 0) {
    return { success: false as const, errorMsg: "INVALID_INVENTORY" };
  }
  return { success: true as const, data: { item: shelter, capacity, flagID: itemStore.ITEM_FLAGS.CARGO_HOLD,
    inventoryKind: "shelter_cargo" } };
}
