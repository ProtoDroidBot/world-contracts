const { normalizePersistentEntityID } = require("../../space/destiny/identity/entityID");

const fieldStorageWebSession = Symbol("fieldStorageWebSession");
const READ_ONLY = Object.freeze({ readOnly: true });

export function markFieldStorageWebSession(session) {
  const config = require("../../config");
  if (config.clientCompatibilityProfile === "frontier" && Number(config.clientBuild) === 3767371) {
    session[fieldStorageWebSession] = true;
  }
  return session;
}

function findFieldStorage(itemID: unknown) {
  const id = normalizePersistentEntityID(itemID);
  if (typeof id !== "number") return null;
  const inventory = require("../inventory/itemStore");
  const { getFieldStorageComponent } = require("./fieldStorageInventoryRuntime");
  const item = inventory.findItemById(id, READ_ONLY);
  const component = item?.categoryID === 22 && getFieldStorageComponent(item.typeID);
  return component ? { item, component } : null;
}

function resolveFieldStorage(session, itemID) {
  const { FIELD_STORAGE_INVENTORY_FLAG } = require("./fieldStorageInventoryRuntime");
  const { resolveIndustryInventory } = require("./industryInventoryAccess");
  return resolveIndustryInventory(session, itemID, FIELD_STORAGE_INVENTORY_FLAG, READ_ONLY);
}

export function readFieldStorageWebScene(session, visible) {
  const targets = new Map<number, { itemID: string; canAdd: boolean; canTake: boolean }>();
  for (const entity of visible) {
    if (Number(entity?.slimCategoryID || entity?.categoryID) !== 22) continue;
    const field = findFieldStorage(entity.itemID);
    if (!field || Number(entity.slimTypeID || entity.typeID) !== field.item.typeID) continue;
    const resolution = resolveFieldStorage(session, field.item.itemID);
    if (!resolution.success || resolution.data.inventoryKind !== "field_storage") continue;
    targets.set(field.item.itemID, { itemID: String(field.item.itemID),
      canAdd: field.component.allowUserAdd, canTake: field.component.allowUserTake });
  }
  return targets;
}

export function assertFieldStorageWebAccess(session, itemID, action: "read" | "take" | "add", flagID, stackOwnerID?) {
  if (!session?.[fieldStorageWebSession]) return null;
  const field = findFieldStorage(itemID);
  if (!field) return null;
  const { FIELD_STORAGE_INVENTORY_FLAG } = require("./fieldStorageInventoryRuntime");
  const { ITEM_FLAGS } = require("../inventory/itemStore");
  const { throwWrappedUserError } = require("../../common/machoErrors");
  const resolution = resolveFieldStorage(session, field.item.itemID);
  if (resolution.errorMsg === "ASSEMBLY_OUT_OF_RANGE") {
    const range = field.component.accessRange.toLocaleString("en-US");
    throwWrappedUserError("CustomNotify", { notify: `Move within ${range} m of Field Storage to use its cargo hold.` });
  }
  const cargoFlag = flagID === FIELD_STORAGE_INVENTORY_FLAG ||
    (action === "take" && flagID === ITEM_FLAGS.CARGO_HOLD) ||
    (action === "read" && flagID === null);
  if (!resolution.success || resolution.data.inventoryKind !== "field_storage" || !cargoFlag ||
      (action === "add" && !field.component.allowUserAdd) ||
      (action === "take" && (!field.component.allowUserTake || Number(stackOwnerID) !== field.item.ownerID))) {
    throwWrappedUserError("CustomNotify", { notify: "The selected Field Storage cargo hold is unavailable for this action." });
  }
  return FIELD_STORAGE_INVENTORY_FLAG;
}
