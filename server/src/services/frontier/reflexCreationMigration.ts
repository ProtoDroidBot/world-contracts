import {
  REFLEX_CREATION_CANDIDATE_REVISION,
  REFLEX_CREATION_REPAIRER_TYPE_ID,
  REFLEX_CREATION_TYPE_ID,
} from "./reflexCreationCandidate";

const gameStore = require("../../gameStore");
const worldData = require("../../space/worldData");
const {
  ITEM_FLAGS,
  findShipItemById,
  listContainerItems,
} = require("../inventory/itemStore");
const {
  SLOT_FAMILY_FLAGS,
  getSlotFlagsForFamily,
  isChargeItem,
  isShipFittingFlag,
} = require("../fitting/liveFittingState");
const { readCreationState } = require("./creationRuntime");

type InventoryItem = Readonly<{
  itemID: number;
  typeID: number;
  ownerID: number;
  locationID: number;
  flagID: number;
  categoryID: number;
  singleton: number;
  stacksize: number;
  quantity: number;
  customInfo: string;
  itemName: string;
  conditionState?: unknown;
  moduleState?: unknown;
  spaceState?: unknown;
}>;

type MigrationBlocker = {
  code: string;
  itemID?: number;
  typeID?: number;
  flagID?: number;
};

export function previewReflexCreationMigration(ownerID: number, shipItemID: number) {
  if (!Number.isSafeInteger(ownerID) || ownerID <= 0 ||
      !Number.isSafeInteger(shipItemID) || shipItemID <= 0) {
    return { success: false as const, errorMsg: "REFLEX_MIGRATION_INVALID_REQUEST" };
  }

  const readOnly = { readOnly: true };
  const ship: InventoryItem | null = findShipItemById(shipItemID, readOnly);
  if (!ship || ship.ownerID !== ownerID) {
    return { success: false as const, errorMsg: "REFLEX_MIGRATION_SHIP_NOT_FOUND" };
  }
  if (ship.typeID !== REFLEX_CREATION_TYPE_ID) {
    return { success: false as const, errorMsg: "REFLEX_MIGRATION_WRONG_HULL" };
  }

  const character = gameStore.read("characters", String(ownerID));
  if (!character.success) {
    return { success: false as const, errorMsg: "REFLEX_MIGRATION_SOURCE_UNAVAILABLE" };
  }

  const blockers: MigrationBlocker[] = [];
  if (ship.singleton !== 1) blockers.push({ code: "PACKAGED_HULL" });
  if (Number(character.data?.shipID) === shipItemID) blockers.push({ code: "ACTIVE_HULL" });
  if (ship.flagID !== ITEM_FLAGS.HANGAR || !worldData.getStationByID(ship.locationID)) {
    blockers.push({ code: "HULL_OUTSIDE_STATION_HANGAR" });
  }
  if (readCreationState(ship)) blockers.push({ code: "EXISTING_CREATION_STATE" });

  const children: InventoryItem[] = listContainerItems(null, shipItemID, null, readOnly);
  const contents = children.filter((item) => item.ownerID === ownerID)
    .sort((left, right) => left.flagID - right.flagID || left.itemID - right.itemID);
  if (contents.length !== children.length) blockers.push({ code: "FOREIGN_CONTENTS" });
  if (contents.some((item) => listContainerItems(null, item.itemID, null, readOnly).length > 0)) {
    blockers.push({ code: "NESTED_CONTENTS_UNSUPPORTED" });
  }

  const fittedItems = contents.filter((item) => isShipFittingFlag(item.flagID));
  const legalFlags = new Set<number>(["low", "med", "high", "engine"].flatMap((family) =>
    getSlotFlagsForFamily(family, ship.typeID)));
  const moduleFlags = new Set<number>();
  const reusableModuleItemIDs: number[] = [];
  for (const item of fittedItems) {
    const details = { itemID: item.itemID, typeID: item.typeID, flagID: item.flagID };
    const isCharge = isChargeItem(item);
    if (!legalFlags.has(item.flagID)) {
      blockers.push({ code: "UNSUPPORTED_LEGACY_SLOT", ...details });
    } else if (isCharge) {
      blockers.push({ code: "UNSUPPORTED_LOADED_CHARGE", ...details });
    } else if (moduleFlags.has(item.flagID)) {
      blockers.push({ code: "DUPLICATE_LEGACY_MODULE_SLOT", ...details });
    } else if (item.typeID !== REFLEX_CREATION_REPAIRER_TYPE_ID || !SLOT_FAMILY_FLAGS.med.includes(item.flagID)) {
      blockers.push({ code: "UNMAPPED_LEGACY_MODULE", ...details });
    } else if (item.singleton !== 1) {
      blockers.push({ code: "LEGACY_MODULE_NOT_SINGLETON", ...details });
    } else if (reusableModuleItemIDs.length > 0) {
      blockers.push({ code: "REPAIRER_PLACEMENT_UNAVAILABLE", ...details });
    } else {
      reusableModuleItemIDs.push(item.itemID);
    }
    if (!isCharge) moduleFlags.add(item.flagID);
  }

  for (const item of contents) {
    if (isShipFittingFlag(item.flagID) || item.flagID === ITEM_FLAGS.CARGO_HOLD ||
        item.flagID === ITEM_FLAGS.FUEL_BAY) continue;
    blockers.push({ code: "UNSUPPORTED_INVENTORY_FLAG", itemID: item.itemID, flagID: item.flagID });
  }

  return {
    success: true as const,
    data: {
      shipItemID,
      ownerID,
      typeID: ship.typeID,
      locationID: ship.locationID,
      candidateRevision: REFLEX_CREATION_CANDIDATE_REVISION,
      ship,
      contents,
      fittedItems,
      reusableModuleItemIDs,
      blockers,
    },
  };
}
