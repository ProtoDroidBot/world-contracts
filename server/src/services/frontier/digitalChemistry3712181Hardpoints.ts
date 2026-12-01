"use strict";

const inventory = require("../inventory/itemStore");
const logger = require("../../utils/logger");
const controllerType = require("./data/chemistryCycleController3712181.json");
const overclocker = require("./data/creationOverclocker3712181.json");

export const CHEMISTRY_CYCLE_CONTROLLER_TYPE_ID = controllerType.typeID;
export const CHEMISTRY_HARDPOINT_SLOT = "controller";
const EMERGENCY_PRINTER_TYPE_ID = 95302;
const HARDPOINT_VERSION = 1;
const CONTROLLER_DEFINITION_REVISION = 1;
const DURATION_FACTOR_BPS = 9000;
const CONTROLLER_RECIPES = [80, 82];
const ATTACHMENT_TAG = "evejs:chemistry-hardpoint:controller:1";
const OVERCLOCKER_TAG = "evejs:chemistry-hardpoint:overclocker:1";
const { CARGO_HOLD, CREATION_FITTING, CHEMISTRY_HARDPOINT } = inventory.ITEM_FLAGS;

export function usesChemistryHardpointProfile() {
  const config = require("../../config");
  return config.clientCompatibilityProfile === "frontier" && [3712181, 3767371].includes(Number(config.clientBuild));
}

export function chemistryHardpointPilotEnabled() {
  return usesChemistryHardpointProfile() && process.env.EVEJS_FRONTIER_CHEMISTRY_HARDPOINT_PILOT === "1";
}

function fail(code: string): never {
  throw Object.assign(new Error(code), { code });
}

function attachmentTag(typeID: number) {
  return typeID === overclocker.typeID ? OVERCLOCKER_TAG : ATTACHMENT_TAG;
}

function acceptsAttachment(moduleTypeID: number, attachmentTypeID: number, assembly = false) {
  return attachmentTypeID === CHEMISTRY_CYCLE_CONTROLLER_TYPE_ID
    ? moduleTypeID === EMERGENCY_PRINTER_TYPE_ID
    : !assembly && attachmentTypeID === overclocker.typeID && overclocker.moduleTypeIDs.includes(moduleTypeID);
}

function readSlot(moduleItem) {
  const saved = moduleItem.moduleState?.chemistryHardpoint;
  const revision = saved === undefined ? 0 : saved?.revision;
  const children = inventory.listContainerItems(null, moduleItem.itemID, CHEMISTRY_HARDPOINT);
  const installed = children[0] ?? null;
  const valid = (saved === undefined || (saved?.version === HARDPOINT_VERSION &&
    Number.isSafeInteger(revision) && revision > 0)) && children.length <= 1 &&
    (!installed || (revision > 0 && installed.ownerID === moduleItem.ownerID &&
      acceptsAttachment(moduleItem.typeID, installed.typeID) &&
      installed.singleton === 1 && installed.customInfo === attachmentTag(installed.typeID)));
  return { revision, installed, valid };
}

export function hasChemistryHardpointAttachment(moduleItem) {
  return overclocker.moduleTypeIDs.includes(moduleItem?.typeID) &&
    inventory.listContainerItems(null, moduleItem.itemID, CHEMISTRY_HARDPOINT).length > 0;
}

export function readInstalledCycleController(moduleItem) {
  if (moduleItem?.typeID !== EMERGENCY_PRINTER_TYPE_ID || moduleItem.singleton !== 1 ||
      !moduleItem.moduleState?.chemistryHardpoint) return null;
  const slot = readSlot(moduleItem);
  return slot.valid && slot.installed?.typeID === CHEMISTRY_CYCLE_CONTROLLER_TYPE_ID ? slot.installed : null;
}

export function hasInstalledCycleController(moduleItem) {
  return readInstalledCycleController(moduleItem) !== null;
}

export function readInstalledOverclocker(moduleItem) {
  if (!overclocker.moduleTypeIDs.includes(moduleItem?.typeID) || moduleItem.singleton !== 1 ||
      moduleItem.flagID !== CREATION_FITTING || !moduleItem.moduleState?.chemistryHardpoint ||
      !usesChemistryHardpointProfile()) return null;
  const slot = readSlot(moduleItem);
  return slot.valid && slot.installed?.typeID === overclocker.typeID ? slot.installed : null;
}

export function cycleControllerHasExecutingJob(moduleItem, nowMs = Date.now()) {
  if (!chemistryHardpointPilotEnabled() || !hasInstalledCycleController(moduleItem)) return false;
  const { getActiveFittedChemistryWorkStart } = require("./digitalChemistry3712181Runtime");
  if (getActiveFittedChemistryWorkStart(moduleItem.itemID, nowMs) !== null) return true;

  const { getExecutingProductionLaneCount } = require("./industryProduction");
  if (!getExecutingProductionLaneCount(moduleItem, nowMs)) return false;
  const { getAssemblyWorkClock } = require("./smartAssemblyRelocationState");
  const clock = getAssemblyWorkClock(moduleItem, nowMs);
  return !clock.paused && (!clock.suspended || clock.retainedPower);
}

function fittedProductionModule(moduleItem, hostID: number, characterID: number, assembly = false) {
  return overclocker.moduleTypeIDs.includes(moduleItem?.typeID) &&
    (!assembly || moduleItem.typeID === EMERGENCY_PRINTER_TYPE_ID) && moduleItem.categoryID === 7 &&
    moduleItem.ownerID === characterID && moduleItem.locationID === hostID &&
    moduleItem.flagID === CREATION_FITTING && moduleItem.singleton === 1;
}

export function readChemistryHardpointForJob(
  moduleItemID: number,
  shipID: number,
  characterID: number,
  recipeID: number,
) {
  if (!usesChemistryHardpointProfile()) return null;
  const moduleItem = inventory.findItemById(moduleItemID);
  if (!fittedProductionModule(moduleItem, shipID, characterID)) return null;
  const slot = readSlot(moduleItem);
  if (!slot.valid) fail("DigitalChemistryFacilityError_HardpointInvalid");
  if (!slot.installed || !chemistryHardpointPilotEnabled()) return null;
  const common = { revision: slot.revision, typeID: slot.installed.typeID, definitionRevision: CONTROLLER_DEFINITION_REVISION };
  if (slot.installed.typeID === overclocker.typeID) {
    return { ...common, kind: "overclocker", name: overclocker.name, powerGridMw: overclocker.powerGridMw,
      durationFactorBps: overclocker.durationFactorBps };
  }
  return CONTROLLER_RECIPES.includes(recipeID) ? { ...common, durationFactorBps: DURATION_FACTOR_BPS } : null;
}

function resolveTarget(session, hostID: number, moduleItemID: number, requireOffline = false) {
  if (!usesChemistryHardpointProfile()) fail("CHEMISTRY_HARDPOINT_DISABLED");
  const characterID = Number(session?.characterID || session?.charID || session?.charid);
  const activeShipID = Number(session?._space?.shipID || session?.activeShipID || session?.shipID || session?.shipid);
  const host = inventory.findItemById(hostID);
  let ship = host;
  let moduleItem;
  let assemblyOnline = false;
  const assembly = host?.categoryID === 22;
  if (assembly) {
    const fitting = require("./smartAssemblyFittingRuntime");
    const resolved = fitting.resolveSmartAssemblyFittingHost(session, hostID, { requireOffline });
    if (!resolved.success) fail(resolved.errorMsg);
    ship = resolved.data.ship;
    moduleItem = fitting.findSmartAssemblyFittedModule(resolved.data.item, moduleItemID);
    assemblyOnline = resolved.data.construction.assemblyStatus === require("./deploymentRuntime").ASSEMBLY_STATUS_ONLINE;
  } else if (activeShipID === hostID && host?.categoryID === 6 && host.ownerID === characterID) {
    const state = require("./creationRuntime").readCreationState(host);
    const entry = state?.modules.find(module => module.itemID === moduleItemID);
    const fitted = entry && inventory.findItemById(moduleItemID);
    if (entry && fitted?.typeID === entry.typeID) {
      moduleItem = fitted;
    }
  }
  if (!fittedProductionModule(moduleItem, hostID, characterID, assembly)) {
    fail("CHEMISTRY_HARDPOINT_MODULE_UNAVAILABLE");
  }
  const slot = readSlot(moduleItem);
  if (slot.installed && !acceptsAttachment(moduleItem.typeID, slot.installed.typeID, assembly)) slot.valid = false;
  const enabled = chemistryHardpointPilotEnabled();
  if (!enabled && !slot.installed && slot.valid) fail("CHEMISTRY_HARDPOINT_DISABLED");
  return { characterID, host, ship, moduleItem, slot, enabled, assembly, assemblyOnline };
}

function getEditBlocker(target: ReturnType<typeof resolveTarget>) {
  if (!target.slot.valid) return "CHEMISTRY_HARDPOINT_INVALID";
  const { getActiveDigitalChemistryJobForFacility } = require("./digitalChemistry3712181Runtime");
  if (getActiveDigitalChemistryJobForFacility(target.moduleItem) || (target.assembly &&
      getActiveDigitalChemistryJobForFacility(target.host, target.moduleItem.itemID))) return "CHEMISTRY_HARDPOINT_JOB_PENDING";
  if (target.assemblyOnline) return "ASSEMBLY_NOT_OFFLINE";
  if (target.moduleItem.moduleState?.online !== false) return "CHEMISTRY_HARDPOINT_MODULE_ONLINE";
  return null;
}

function sourceQuantity(item) {
  return item.singleton === 1 ? 1 : item.stacksize;
}

function isEligibleSource(item, target: ReturnType<typeof resolveTarget>) {
  return acceptsAttachment(target.moduleItem.typeID, item.typeID, target.assembly) && !item.chemistryVariant &&
    (item.singleton === 0 || item.singleton === 1) && sourceQuantity(item) > 0;
}

export function getChemistryHardpointSnapshot(session, hostItem, moduleItemID: number) {
  const target = resolveTarget(session, hostItem.itemID, moduleItemID);
  const { host, ship, moduleItem, slot, enabled, characterID, assembly } = target;
  const blocker = getEditBlocker(target);
  const installed = slot.installed;
  const effect = installed?.typeID === overclocker.typeID
    ? { duration_factor_bps: overclocker.durationFactorBps, recipe_ids: [], power_grid_mw: overclocker.powerGridMw }
    : assembly ? {} : { duration_factor_bps: DURATION_FACTOR_BPS, recipe_ids: CONTROLLER_RECIPES };
  return {
    host_id: host.itemID,
    module_item_id: moduleItem.itemID,
    slot_id: CHEMISTRY_HARDPOINT_SLOT,
    revision: slot.revision ?? 0,
    blocker,
    can_edit: blocker === null,
    can_install: enabled && blocker === null,
    installed: installed ? {
      item_id: installed.itemID,
      type_id: installed.typeID,
      name: installed.itemName,
      definition_revision: CONTROLLER_DEFINITION_REVISION,
      ...effect,
      active: enabled && slot.valid,
    } : null,
    eligible_items: !enabled ? [] : inventory.listContainerItems(characterID, ship.itemID, CARGO_HOLD)
      .filter(item => isEligibleSource(item, target)).map(item => ({
        item_id: item.itemID, quantity: sourceQuantity(item), type_id: item.typeID, name: item.itemName,
      })),
  };
}

export function editChemistryHardpoint(session, hostItem, moduleItemID: number, request) {
  const target = resolveTarget(session, hostItem.itemID, moduleItemID, true);
  const { characterID, host, ship, moduleItem, slot, enabled, assembly } = target;
  const operation = request?.operation;
  if (request?.slot_id !== CHEMISTRY_HARDPOINT_SLOT || !["install", "replace", "remove"].includes(operation)) {
    fail("CHEMISTRY_HARDPOINT_INVALID_EDIT");
  }
  const blocker = getEditBlocker(target);
  if (blocker) fail(blocker);
  if (!["number", "bigint"].includes(typeof request.expected_revision) ||
      Number(request.expected_revision) !== slot.revision || !Number.isSafeInteger(slot.revision + 1)) {
    fail("CHEMISTRY_HARDPOINT_REVISION_CHANGED");
  }
  if (operation === "install" && slot.installed) fail("CHEMISTRY_HARDPOINT_OCCUPIED");
  if (operation !== "install" && !slot.installed) fail("CHEMISTRY_HARDPOINT_EMPTY");
  const removing = operation === "remove";
  if (!removing && !enabled) fail("CHEMISTRY_HARDPOINT_DISABLED");
  const sourceID = request.source_item_id;
  const source = removing || !["number", "bigint"].includes(typeof sourceID) ||
    !Number.isSafeInteger(Number(sourceID)) ? null : inventory.findItemById(Number(sourceID));
  if (!removing && (!source || source.ownerID !== characterID || source.locationID !== ship.itemID ||
    source.flagID !== CARGO_HOLD || !isEligibleSource(source, target))) {
    fail("CHEMISTRY_HARDPOINT_SOURCE_UNAVAILABLE");
  }
  const netVolume = (slot.installed ? inventory.getInventoryItemUnitVolume(slot.installed) : 0) -
    (source ? inventory.getInventoryItemUnitVolume(source) : 0);
  if (netVolume > 0) {
    const used = inventory.listContainerItems(null, ship.itemID, CARGO_HOLD)
      .reduce((total, item) => total + inventory.getInventoryItemUnitVolume(item) * sourceQuantity(item), 0);
    const capacity = require("./smartStorageUnitRuntime").getShipCargoCapacity(characterID, ship);
    if (used + netVolume > capacity + 1e-6) fail("CHEMISTRY_HARDPOINT_CARGO_FULL");
  }

  const moves = [];
  if (slot.installed) moves.push({
    itemID: slot.installed.itemID,
    destinationLocationID: ship.itemID,
    destinationFlagID: CARGO_HOLD,
  });
  if (source) moves.push({
    itemID: source.itemID,
    destinationLocationID: moduleItem.itemID,
    destinationFlagID: CHEMISTRY_HARDPOINT,
    quantity: 1,
    options: {
      updateMovedItem: moved => ({ ...moved, singleton: 1, quantity: -1, stacksize: 1, customInfo: attachmentTag(moved.typeID) }),
    },
  });
  const result = inventory.moveItemsToLocationsAndUpdateItem(moves, moduleItem.itemID, current => {
    if (!fittedProductionModule(current, host.itemID, characterID, assembly) || current.moduleState?.online !== false ||
      (current.moduleState.chemistryHardpoint?.revision ?? 0) !== slot.revision) return null;
    return { ...current, moduleState: { ...current.moduleState,
      chemistryHardpoint: { version: HARDPOINT_VERSION, revision: slot.revision + 1 } } };
  }, { expectedCategoryID: 7, allowChemistryHardpointMutation: true });
  if (!result.success) fail(result.errorMsg || "CHEMISTRY_HARDPOINT_WRITE_FAILED");

  for (const change of result.data.changes) {
    try {
      const { emitItemsChangedBatchForSession } = require("../character/characterState");
      if (change.item.flagID === CHEMISTRY_HARDPOINT) {
        // The client tracks the cargo row and receives the slot through the
        // hardpoint snapshot. Keep the server's internal flag off the wire.
        if (change.previousData.locationID === ship.itemID) {
          emitItemsChangedBatchForSession(session, [{ removed: true, previousData: change.previousData }]);
        }
      } else {
        const previousData = change.previousData.flagID === CHEMISTRY_HARDPOINT
          ? { locationID: 0, flagID: CARGO_HOLD, quantity: 0, stacksize: 0 }
          : change.previousData;
        emitItemsChangedBatchForSession(session, [{ ...change, previousData }]);
      }
    } catch (error) {
      logger.warn(`[DigitalChemistry] Controller change committed, inventory notification failed: ${error.message}`);
    }
  }
  // Keep the empty result visible long enough for a disabled client's removal.
  if (removing && !enabled) return {
    host_id: host.itemID, module_item_id: moduleItem.itemID, slot_id: CHEMISTRY_HARDPOINT_SLOT,
    revision: slot.revision + 1, blocker: null, can_edit: false, can_install: false,
    installed: null, eligible_items: [],
  };
  return getChemistryHardpointSnapshot(session, host, moduleItemID);
}
