import {
  buildConvertedCreationModuleBaseEntries,
  getLegacyShipCreationCandidate,
  getLegacyShipCreationRevision,
  LEGACY_SHIP_CREATION_REVISION_KEY,
  previewLegacyShipCreationLayout,
  REFLEX_CREATION_REPAIRER_TYPE_ID,
  REFLEX_CREATION_REVISION_KEY,
  REFLEX_CREATION_TYPE_ID,
  supportsLegacyShipCreationFitting,
} from "./reflexCreationCandidate";
import { isLegacyCreationBoxType, isLegacyCreationTurretType, LEGACY_CREATION_BOX_REVISION } from "./legacyCreationBoxes3712181";
import { planLegacyCreationTurretUpgrade } from "./legacyCreationTurretUpgrade3712181";

const gameStore = require("../../gameStore");
const worldData = require("../../space/worldData");
const {
  ITEM_FLAGS,
  applyInventoryTransactionWithAtomicRows,
  findShipItemById,
  getInventoryItemUnitVolume,
  getItemMutationVersion,
  listContainerItems,
} = require("../inventory/itemStore");
const {
  SLOT_FAMILY_FLAGS,
  buildShipResourceState,
  getRequiredSlotFamily,
  getSlotFlagsForFamily,
  isChargeItem,
  isShipFittingFlag,
} = require("../fitting/liveFittingState");
const { getFuelBayCapacity } = require("../inventory/fuelBayInventory");
const { ATTRIBUTE_FUEL_CAPACITY, getShipFuelCharge } = require("./fuelTankRuntime");
const { validateCreationLayout } = require("./creationLayoutValidation");
const {
  buildCreationSeedGrants,
  buildCreationSeedPlan,
  buildCreationShipAttributeModifierEntries,
  buildSeededCreationState,
  customInfoWithCreationState,
  getCreationCpuBudgetFailure,
  getCreationCpuState,
  isCreationModuleOnline,
  readCreationState,
} = require("./creationRuntime");

const CAPACITY_TOLERANCE = 1e-6;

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
  conditionState?: Readonly<{ charge?: number }>;
  moduleState?: unknown;
  spaceState?: unknown;
}>;

type MigrationBlocker = {
  code: string;
  itemID?: number;
  typeID?: number;
  flagID?: number;
};

type StorageCapacityBlocker = MigrationBlocker & { used: number; capacity: number };

function resolveLegacyMigrationSeed(layout) {
  const plan = buildCreationSeedPlan(layout.template);
  const reusedByInterior = new Map(layout.reusedModules.map(({ interiorIndex, itemID }) => [interiorIndex, itemID]));
  const reusedByHardpoint = new Map(layout.reusedTurrets.map(({ interiorIndex, hardpointIndex, itemID }) => (
    [`${interiorIndex}:${hardpointIndex}`, itemID]
  )));
  const reusedBySeedIndex = new Map<number, number>();
  plan.forEach((entry, index) => {
    const itemID = entry.kind === "interior" ? reusedByInterior.get(entry.interiorIndex)
      : reusedByHardpoint.get(`${entry.interiorIndex}:${entry.hardpointIndex}`);
    if (typeof itemID === "number") reusedBySeedIndex.set(index, itemID);
  });
  return { plan, reusedBySeedIndex };
}

function buildMigratedShip(ship: InventoryItem, state, candidateRevision: number) {
  return {
    ...ship,
    customInfo: JSON.stringify({
      ...JSON.parse(customInfoWithCreationState(ship, state)),
      [LEGACY_SHIP_CREATION_REVISION_KEY]: candidateRevision,
    }),
  };
}

function shouldResetInteriorModulePower(entry, item) {
  // Reused interior consumers need the same startup sequence as stock modules.
  return entry.kind === "interior" && isCreationModuleOnline(item);
}

function projectMigrationFit(ship: InventoryItem, fittedItems: InventoryItem[], layout) {
  const { plan, reusedBySeedIndex } = resolveLegacyMigrationSeed(layout);
  const fittedByID = new Map(fittedItems.map(item => [item.itemID, item]));
  const seedGrants = buildCreationSeedGrants(layout.template);
  const modules = plan.map((entry, index) => {
    const fitted = fittedByID.get(reusedBySeedIndex.get(index));
    const moduleState = fitted ? fitted.moduleState : seedGrants[index]?.options?.moduleState;
    return {
      ...fitted,
      itemID: fitted?.itemID ?? Number.MAX_SAFE_INTEGER - index,
      typeID: entry.typeID,
      ownerID: ship.ownerID,
      locationID: ship.itemID,
      flagID: ITEM_FLAGS.CREATION_FITTING,
      moduleState: shouldResetInteriorModulePower(entry, fitted)
        ? { ...moduleState as Record<string, unknown>, online: false } : moduleState,
    };
  });
  const state = buildSeededCreationState(layout.template, ship.itemID, plan, modules);
  const projectedShip = buildMigratedShip(ship, state, layout.revision);
  return { ship: projectedShip, state, modules };
}

function previewLegacyMigration(ownerID: number, shipItemID: number, expectedTypeID?: number) {
  if (!Number.isSafeInteger(ownerID) || ownerID <= 0 ||
      !Number.isSafeInteger(shipItemID) || shipItemID <= 0) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_INVALID_REQUEST" };
  }

  const readOnly = { readOnly: true };
  const ship: InventoryItem | null = findShipItemById(shipItemID, readOnly);
  if (!ship || ship.ownerID !== ownerID) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_SHIP_NOT_FOUND" };
  }
  const candidate = getLegacyShipCreationCandidate(ship.typeID);
  if (!candidate || (expectedTypeID !== undefined && ship.typeID !== expectedTypeID)) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_WRONG_HULL" };
  }

  const character = gameStore.read("characters", String(ownerID));
  if (!character.success) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_SOURCE_UNAVAILABLE" };
  }

  const blockers: MigrationBlocker[] = [];
  if (ship.singleton !== 1) blockers.push({ code: "PACKAGED_HULL" });
  if (ship.flagID !== ITEM_FLAGS.HANGAR || !worldData.getStationByID(ship.locationID)) {
    blockers.push({ code: "HULL_OUTSIDE_STATION_HANGAR" });
  } else if (Number(character.data?.stationID ?? character.data?.stationid) !== ship.locationID) {
    blockers.push({ code: "HULL_NOT_IN_CURRENT_STATION" });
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
  let repairerItemID: number | undefined;
  const boxItems: InventoryItem[] = [];
  const turretItems: InventoryItem[] = [];
  for (const item of fittedItems) {
    const details = { itemID: item.itemID, typeID: item.typeID, flagID: item.flagID };
    const isCharge = isChargeItem(item);
    const slotFamily = getRequiredSlotFamily(item.typeID);
    if (!legalFlags.has(item.flagID)) {
      blockers.push({ code: "UNSUPPORTED_LEGACY_SLOT", ...details });
    } else if (isCharge) {
      blockers.push({ code: "UNSUPPORTED_LOADED_CHARGE", ...details });
    } else if (moduleFlags.has(item.flagID)) {
      blockers.push({ code: "DUPLICATE_LEGACY_MODULE_SLOT", ...details });
    } else if (item.singleton !== 1) {
      blockers.push({ code: "LEGACY_MODULE_NOT_SINGLETON", ...details });
    } else if (item.typeID === REFLEX_CREATION_REPAIRER_TYPE_ID && SLOT_FAMILY_FLAGS.med.includes(item.flagID)) {
      if (candidate.legacyLayout.repairerPlacement && repairerItemID === undefined) repairerItemID = item.itemID;
      else blockers.push({ code: "REPAIRER_PLACEMENT_UNAVAILABLE", ...details });
    } else if (!isLegacyCreationBoxType(item.typeID) && !isLegacyCreationTurretType(item.typeID)) {
      blockers.push({ code: "UNMAPPED_LEGACY_MODULE", ...details });
    } else if (!SLOT_FAMILY_FLAGS[slotFamily]?.includes(item.flagID)) {
      blockers.push({ code: "LEGACY_MODULE_WRONG_SLOT", ...details });
    } else if (isLegacyCreationTurretType(item.typeID)) {
      turretItems.push(item);
    } else {
      boxItems.push(item);
    }
    if (!isCharge) moduleFlags.add(item.flagID);
  }

  for (const item of contents) {
    if (isShipFittingFlag(item.flagID) || item.flagID === ITEM_FLAGS.CARGO_HOLD ||
        item.flagID === ITEM_FLAGS.FUEL_BAY) continue;
    blockers.push({ code: "UNSUPPORTED_INVENTORY_FLAG", itemID: item.itemID, flagID: item.flagID });
  }

  const layout = previewLegacyShipCreationLayout(ship.typeID, repairerItemID, boxItems, turretItems);
  if (!layout) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_LAYOUT_INVALID" };
  }
  const existingState = readCreationState(ship);
  const projected = existingState ? null : projectMigrationFit(ship, fittedItems, layout);
  const cpuState = existingState ? getCreationCpuState(ship, ownerID, existingState)
    : getCreationCpuState(projected.ship, ownerID, projected.state, {
      moduleItemsByID: new Map(projected.modules.map(module => [module.itemID, module])),
    });
  const cpuFailure = existingState ? null : getCreationCpuBudgetFailure(null, cpuState);
  const storageBlockers = projected && blockers.length === 0 && !cpuFailure &&
    layout.placementBlockers.length === 0 && layout.diagnostics.length === 0
    ? getMigrationStorageBlockers(ship, contents, buildMigrationResourceState(projected.ship, projected.modules))
    : [];
  return {
    success: true as const,
    data: {
      shipItemID,
      ownerID,
      typeID: ship.typeID,
      locationID: ship.locationID,
      candidateRevision: candidate.revision,
      ship,
      contents,
      fittedItems,
      legacyBoxItemCount: boxItems.length,
      legacyTurretItemCount: turretItems.length,
      layout,
      cpuState,
      storageBlockers,
      blockers: [...blockers, ...layout.placementBlockers,
        ...(cpuFailure ? [{ code: cpuFailure.errorMsg, ...cpuFailure.data }] : []), ...storageBlockers],
    },
  };
}

export function previewLegacyShipCreationMigration(ownerID: number, shipItemID: number) {
  return previewLegacyMigration(ownerID, shipItemID);
}

function reflexError(errorMsg: string) {
  if (errorMsg === "LEGACY_SHIP_BOX_REVISION_MISMATCH") return "REFLEX_LEGACY_BOX_REVISION_MISMATCH";
  return errorMsg.replace(/^LEGACY_SHIP_MIGRATION_/, "REFLEX_MIGRATION_");
}

export function previewReflexCreationMigration(ownerID: number, shipItemID: number) {
  const preview = previewLegacyMigration(ownerID, shipItemID, REFLEX_CREATION_TYPE_ID);
  return preview.success === false ? { ...preview, errorMsg: reflexError(preview.errorMsg) } : preview;
}

function hasLegacyRevisionMarker(ship: InventoryItem) {
  try {
    const customInfo = JSON.parse(ship.customInfo) ?? {};
    return Object.hasOwn(customInfo, LEGACY_SHIP_CREATION_REVISION_KEY) ||
      (ship.typeID === REFLEX_CREATION_TYPE_ID && Object.hasOwn(customInfo, REFLEX_CREATION_REVISION_KEY));
  } catch (_) {
    return false;
  }
}

function exceedsCapacity(used: number, capacity: number) {
  return !Number.isFinite(used) || !Number.isFinite(capacity) ||
    used < 0 || capacity < 0 || used > capacity + CAPACITY_TOLERANCE;
}

function occupiedVolume(contents: InventoryItem[], flagID: number) {
  return contents.filter((item) => item.flagID === flagID).reduce((volume, item) => {
    const quantity = item.singleton > 0 ? 1 : item.stacksize;
    return volume + getInventoryItemUnitVolume(item) * quantity;
  }, 0);
}

function buildMigrationResourceState(migratedShip: InventoryItem, creationModules) {
  return buildShipResourceState(migratedShip.ownerID, migratedShip, {
    fittedItems: [],
    additionalAttributeModifierEntries: [
      ...buildConvertedCreationModuleBaseEntries(migratedShip),
      ...buildCreationShipAttributeModifierEntries(creationModules),
    ],
  });
}

function getMigrationStorageBlockers(ship: InventoryItem, contents: InventoryItem[], resources) {
  const limits: StorageCapacityBlocker[] = [
    { code: "LEGACY_SHIP_MIGRATION_CARGO_OVERFLOW", used: occupiedVolume(contents, ITEM_FLAGS.CARGO_HOLD),
      capacity: resources.cargoCapacity },
    { code: "LEGACY_SHIP_MIGRATION_FUEL_BAY_OVERFLOW", used: occupiedVolume(contents, ITEM_FLAGS.FUEL_BAY),
      capacity: getFuelBayCapacity(resources) },
    { code: "LEGACY_SHIP_MIGRATION_FUEL_OVERFLOW", used: getShipFuelCharge(ship),
      capacity: Math.max(0, Math.floor(Number(resources.attributes[ATTRIBUTE_FUEL_CAPACITY] ?? 0))) },
  ];
  return limits.filter(({ used, capacity }) => exceedsCapacity(used, capacity));
}

function migratedConditionState(
  ship: InventoryItem,
  migratedShip: InventoryItem,
  contents: InventoryItem[],
  fittedItems: InventoryItem[],
  creationModules: InventoryItem[],
) {
  const resources = buildMigrationResourceState(migratedShip, creationModules);
  const [storageBlocker] = getMigrationStorageBlockers(ship, contents, resources);
  if (storageBlocker) throw new Error(storageBlocker.code);
  const legacy = buildShipResourceState(ship.ownerID, ship, { fittedItems });
  const chargeRatio = Math.max(0, Math.min(1, Number(ship.conditionState?.charge ?? 1)));
  const charge = legacy.capacitorCapacity * chargeRatio;
  if (exceedsCapacity(charge, resources.capacitorCapacity)) {
    throw new Error("LEGACY_SHIP_MIGRATION_CAPACITOR_OVERFLOW");
  }
  return {
    ...ship.conditionState,
    charge: resources.capacitorCapacity > 0 ? Math.min(1, charge / resources.capacitorCapacity) : 0,
  };
}

function upgradeInteriorTurrets(
  preview: Extract<ReturnType<typeof previewLegacyMigration>, { success: true }>["data"],
  existingState,
  expectedItemMutationVersion: number,
) {
  const { ship, contents, candidateRevision, layout } = preview;
  const modules = new Map<number, { itemID: number; typeID: number }>(existingState.modules
    .map(module => [module.itemID, module]));
  const turretItemIDs: number[] = existingState.interiorPlacements.map(({ itemID }) => itemID)
    .filter(itemID => isLegacyCreationTurretType(modules.get(itemID)?.typeID));
  if (turretItemIDs.length === 0) {
    return { success: true as const, data: { item: ship, state: existingState, changes: [], candidateRevision, alreadyActive: true } };
  }
  const locationBlockers = preview.blockers.filter(({ code }) => code.startsWith("HULL_") || code === "FOREIGN_CONTENTS");
  if (locationBlockers.length > 0) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_BLOCKED", blockers: locationBlockers };
  }
  const planned = planLegacyCreationTurretUpgrade(existingState, turretItemIDs);
  if (planned.blockers.length > 0) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_BLOCKED", blockers: planned.blockers };
  }

  const changedTurrets = new Set(turretItemIDs);
  const receiverIDs = planned.state.hardpoints.filter(point => changedTurrets.has(point.attachedItemID))
    .map(point => point.interiorItemID);
  const fitted = new Map(contents.filter(item => item.flagID === ITEM_FLAGS.CREATION_FITTING && item.singleton === 1)
    .map(item => [item.itemID, item]));
  if ([...turretItemIDs, ...receiverIDs].some(itemID => !fitted.has(itemID) || fitted.get(itemID).typeID !== modules.get(itemID)?.typeID)) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_FITTED_ITEM_MISSING" };
  }
  const diagnostics = validateCreationLayout(planned.state, layout.template);
  if (diagnostics.length > 0) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_LAYOUT_INVALID", blockers: diagnostics };
  }
  const cpuFailure = getCreationCpuBudgetFailure(
    getCreationCpuState(ship, ship.ownerID, existingState),
    getCreationCpuState(ship, ship.ownerID, planned.state),
  );
  if (cpuFailure) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_BLOCKED",
      blockers: [{ code: cpuFailure.errorMsg, ...cpuFailure.data }] };
  }

  const result = applyInventoryTransactionWithAtomicRows({
    characterID: ship.ownerID,
    expectedItemMutationVersion,
    itemUpdates: [{ itemID: ship.itemID, expectedOwnerID: ship.ownerID,
      changes: { customInfo: customInfoWithCreationState(ship, planned.state) } }],
  });
  if (!result.success) return { success: false as const, errorMsg: result.errorMsg };
  const { changes } = result.data;
  return { success: true as const, data: { item: changes[0].item, state: planned.state, changes, candidateRevision, alreadyActive: false } };
}

function activateLegacyMigration(
  ownerID: number,
  shipItemID: number,
  legacyBoxRevision: number,
  expectedTypeID?: number,
) {
  if (!supportsLegacyShipCreationFitting()) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_UNSUPPORTED_BUILD" };
  }

  const expectedItemMutationVersion = getItemMutationVersion();
  const preview = previewLegacyMigration(ownerID, shipItemID, expectedTypeID);
  if (preview.success === false) return preview;
  const { ship, contents, fittedItems, layout, legacyBoxItemCount, legacyTurretItemCount,
    candidateRevision, blockers, storageBlockers } = preview.data;
  const existingState = readCreationState(ship);
  const hasBoxes = legacyBoxItemCount > 0 || existingState?.modules.some(module => isLegacyCreationBoxType(module.typeID));
  const hasTurrets = legacyTurretItemCount > 0 || existingState?.modules.some(module => isLegacyCreationTurretType(module.typeID));
  if (legacyBoxRevision !== LEGACY_CREATION_BOX_REVISION &&
      !(!hasTurrets && (legacyBoxRevision === 1 || (legacyBoxRevision === 0 && !hasBoxes)))) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_BOX_REVISION_MISMATCH" };
  }
  const revision = getLegacyShipCreationRevision(ship);
  if (revision === candidateRevision &&
      existingState?.templateTypeID === ship.typeID && ship.singleton === 1) {
    return upgradeInteriorTurrets(preview.data, existingState, expectedItemMutationVersion);
  }
  if (hasLegacyRevisionMarker(ship)) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_INVALID_EXISTING_REVISION" };
  }
  if (blockers.length > 0) {
    return { success: false as const, errorMsg: storageBlockers[0]?.code ?? "LEGACY_SHIP_MIGRATION_BLOCKED", blockers };
  }

  if (layout.diagnostics.length > 0) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_LAYOUT_INVALID", blockers: layout.diagnostics };
  }
  const { template } = layout;
  const { plan, reusedBySeedIndex } = resolveLegacyMigrationSeed(layout);
  const reusedItemIDs = new Set(reusedBySeedIndex.values());
  if (template._key !== ship.typeID || !plan.length || reusedBySeedIndex.size !== fittedItems.length ||
      reusedItemIDs.size !== fittedItems.length || fittedItems.some((item) => !reusedItemIDs.has(item.itemID))) {
    return { success: false as const, errorMsg: "LEGACY_SHIP_MIGRATION_LAYOUT_INVALID" };
  }
  const grants = buildCreationSeedGrants(template).filter((_entry, index) => !reusedBySeedIndex.has(index))
    .map((entry) => ({ ...entry, singleton: 1 }));
  const fittedByID = new Map(fittedItems.map(item => [item.itemID, item]));
  let state;
  const result = applyInventoryTransactionWithAtomicRows({
    characterID: ownerID,
    expectedItemMutationVersion,
    sourceLocationIDs: [shipItemID],
    sourceFlagIDs: fittedItems.map((item) => item.flagID),
    destinationLocationID: shipItemID,
    destinationFlagID: ITEM_FLAGS.CREATION_FITTING,
    moves: Array.from(reusedBySeedIndex, ([index, itemID]) => ({
      itemID,
      locationID: shipItemID,
      flagID: ITEM_FLAGS.CREATION_FITTING,
      quantity: 1,
      resetModulePower: shouldResetInteriorModulePower(plan[index], fittedByID.get(itemID)),
    })),
    grants,
    // Structural occupancy is enforced by the Creation layout validator.
    getDestinationCapacity: () => Number.MAX_SAFE_INTEGER,
    itemUpdates: ({ grantedItems, changes }) => {
      const movedItems = new Map(changes.filter(change => !change.created && change.item)
        .map(change => [change.item.itemID, change.item]));
      let grantIndex = 0;
      const items: InventoryItem[] = plan.map((_entry, index) => (
        reusedBySeedIndex.has(index) ? movedItems.get(reusedBySeedIndex.get(index)) : grantedItems[grantIndex++]
      ));
      if (grantIndex !== grantedItems.length || items.some((item, index) => (
        !item || item.typeID !== plan[index].typeID || item.ownerID !== ownerID ||
        item.locationID !== shipItemID || item.flagID !== ITEM_FLAGS.CREATION_FITTING || item.singleton !== 1
      ))) {
        throw new Error("LEGACY_SHIP_MIGRATION_SEED_INCOMPLETE");
      }
      state = buildSeededCreationState(template, shipItemID, plan, items);
      if (!state || state.templateTypeID !== ship.typeID || state.modules.length !== items.length ||
          state.interiorPlacements.length !== template.interior_modules.length) {
        throw new Error("LEGACY_SHIP_MIGRATION_SEED_INCOMPLETE");
      }
      const migratedShip = buildMigratedShip(ship, state, candidateRevision);
      const conditionState = migratedConditionState(ship, migratedShip, contents, fittedItems, items);
      return [{ itemID: shipItemID, expectedOwnerID: ownerID,
        changes: { customInfo: migratedShip.customInfo, conditionState } }];
    },
  });
  if (result.success === false) return { success: false as const, errorMsg: result.errorMsg };
  const { changes } = result.data;
  const item = changes.find((change) => change.item?.itemID === shipItemID)?.item;
  return { success: true as const, data: { item, state, changes, candidateRevision, alreadyActive: false } };
}

export function activateLegacyShipCreation(ownerID: number, shipItemID: number, legacyBoxRevision = LEGACY_CREATION_BOX_REVISION) {
  return activateLegacyMigration(ownerID, shipItemID, legacyBoxRevision);
}

export function activateReflexCreation(ownerID: number, shipItemID: number, legacyBoxRevision = LEGACY_CREATION_BOX_REVISION) {
  const activation = activateLegacyMigration(ownerID, shipItemID, legacyBoxRevision, REFLEX_CREATION_TYPE_ID);
  return activation.success === false ? { ...activation, errorMsg: reflexError(activation.errorMsg) } : activation;
}
