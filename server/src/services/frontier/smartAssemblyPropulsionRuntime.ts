import { getAssemblyRelocationState } from "./smartAssemblyRelocationState";

const inventory = require("../inventory/itemStore");
const fitting = require("./smartAssemblyFittingRuntime");
const deployment = require("./deploymentRuntime");
const { buildCreationIntrinsicShipAttributeModifierEntries, buildCreationShipAttributeModifierEntries,
  getCreationModulePowerGrid, syncInventoryChangesForSession } = require("./creationRuntime");
const { applyModifierGroups, buildEffectiveItemAttributeMap, getTypeDogmaEffects } = require("../fitting/liveFittingState");
const { ATTRIBUTE_FUEL_CAPACITY, appendFuelQueueBatch, calculateFueledCapacitorRecharge,
  getShipFuelCharge, getShipFuelQueue, isSupportedFuelType } = require("./fuelTankRuntime");
const log = require("../../utils/logger");

const ATTRIBUTE_MAX_VELOCITY = 37;
const ATTRIBUTE_THRUST = 6250;
const FUEL_EPSILON = 1e-9;
const NOMINAL_MOVEMENT_STEP_SECONDS = 0.1;
const CARGO_HOLD = inventory.ITEM_FLAGS.CARGO_HOLD;

function failure(errorMsg: string) {
  return { success: false as const, errorMsg };
}

export function readSmartAssemblyPropulsion(item) {
  if (!fitting.supportsSmartAssemblyMobilityFitting(item.typeID)) return null;
  const fit = fitting.readSmartAssemblyMobilityFittedItems(item);
  const attributes = { [ATTRIBUTE_THRUST]: 0, [ATTRIBUTE_MAX_VELOCITY]: 0, [ATTRIBUTE_FUEL_CAPACITY]: 0 };
  applyModifierGroups(attributes, buildCreationShipAttributeModifierEntries(fit?.fuelBay ? [fit.fuelBay] : []));
  const fuelCapacity = Math.max(0, Math.floor(attributes[ATTRIBUTE_FUEL_CAPACITY]));
  const fuelQuantity = getShipFuelCharge(item);
  const idle = { fuelCapacity, fuelQuantity, maxVelocity: 0, powerOutput: 0, powerLoad: 0 };
  if (!fuelCapacity || !fit?.generator?.moduleState?.online || !fit?.engine?.moduleState?.online ||
      fit.thrusters.length === 0) return idle;

  // The assembly validates each connected exterior singleton before inheriting engine power.
  const thrusters = fit.thrusters.map(thruster => ({ ...thruster,
    moduleState: { ...thruster.moduleState, online: true },
  }));
  const modules = [fit.generator, fit.engine, ...thrusters];
  let powerOutput = 0;
  let powerLoad = 0;
  for (const module of modules) {
    const grid = getCreationModulePowerGrid(buildEffectiveItemAttributeMap(module), getTypeDogmaEffects(module.typeID));
    powerOutput += grid.powerOutput;
    powerLoad += grid.powerLoad;
  }
  if (powerLoad <= 0 || powerOutput < powerLoad) return idle;

  const modifiers = buildCreationShipAttributeModifierEntries(modules);
  const hull = buildCreationIntrinsicShipAttributeModifierEntries(item, modules, {
    moduleModifierEntries: modifiers,
    buildEffectiveItemAttributeMap: target => target === item ? { ...attributes } : buildEffectiveItemAttributeMap(target),
  });
  applyModifierGroups(attributes, [...modifiers, ...hull]);
  const maxVelocity = attributes[ATTRIBUTE_MAX_VELOCITY];
  return Number.isFinite(maxVelocity) && maxVelocity > 0
    ? { fuelCapacity, fuelQuantity, maxVelocity, powerOutput, powerLoad } : idle;
}

export function listSmartAssemblyFuelSources(shipID: number, ownerID: number) {
  return inventory.listContainerItems(ownerID, shipID, CARGO_HOLD)
    .filter(item => isSupportedFuelType(item.typeID))
    .map(item => ({ itemID: item.itemID, typeID: item.typeID, quantity: item.singleton === 1 ? 1 : item.stacksize }));
}

function fuelCondition(item, queue, quantity: number, typeID: number) {
  return { ...item.conditionState, fuelQueue: queue, fuelCharge: quantity, fuelTypeID: typeID };
}

export function loadSmartAssemblyFuel(session, item, shipID: number, sourceID: number, quantity: number) {
  if (!Number.isSafeInteger(sourceID) || sourceID <= 0 || !Number.isSafeInteger(quantity) || quantity <= 0) {
    return failure("ASSEMBLY_PROPULSION_INVALID_FUEL_LOAD");
  }
  const source = inventory.findItemById(sourceID);
  if (!source || source.ownerID !== item.ownerID || source.locationID !== shipID ||
      source.flagID !== CARGO_HOLD || !isSupportedFuelType(source.typeID)) {
    return failure("ASSEMBLY_PROPULSION_INVALID_FUEL_LOAD");
  }
  const profile = readSmartAssemblyPropulsion(item);
  if (!profile?.fuelCapacity) return failure("ASSEMBLY_PROPULSION_FUEL_BAY_REQUIRED");
  if (profile.fuelQuantity + quantity > profile.fuelCapacity + FUEL_EPSILON) {
    return failure("ASSEMBLY_PROPULSION_FUEL_BAY_FULL");
  }
  const result = inventory.consumeInventoryItemsAndUpdateItem([{
    itemID: sourceID, quantity, expected: { ownerID: item.ownerID, locationID: shipID,
      flagID: CARGO_HOLD, typeID: source.typeID },
  }], item.itemID, current => {
    if (current.ownerID !== item.ownerID || current.customInfo !== item.customInfo) return null;
    const fuelQuantity = getShipFuelCharge(current) + quantity;
    if (fuelQuantity > profile.fuelCapacity + FUEL_EPSILON) return null;
    const queue = appendFuelQueueBatch(getShipFuelQueue(current), source.typeID, quantity);
    return { ...current, conditionState: fuelCondition(current, queue, fuelQuantity, queue[0].fuelTypeID) };
  }, { flush: true });
  if (result.success) {
    try {
      syncInventoryChangesForSession(session, result.data.changes);
    } catch (error) {
      log.warn(`[SmartAssemblyPropulsion] Fuel load saved for item ${item.itemID}: ${error.message}`);
    }
  }
  return result;
}

function calculatePropulsionWork(item, profile, seconds: number) {
  return calculateFueledCapacitorRecharge({
    powerOutput: profile.powerOutput, powerLoad: profile.powerLoad,
    fuelQueue: getShipFuelQueue(item), deltaSeconds: seconds, powerFuelProfile: "creation",
  });
}

export function hasSmartAssemblyPropulsionFuel(item, profile) {
  if (!profile?.maxVelocity || profile.fuelQuantity <= FUEL_EPSILON) return false;
  const work = calculatePropulsionWork(item, profile, NOMINAL_MOVEMENT_STEP_SECONDS);
  return work.consumedFuel > 0 && work.suppliedConsumerEnergy + FUEL_EPSILON >= work.requestedConsumerEnergy;
}

export function validateSmartAssemblyMotionEnvelope(itemID: number, destination) {
  const item = inventory.findItemById(itemID);
  if (!item || getAssemblyRelocationState(item).phase !== "unanchored") return false;
  const definition = deployment.getBuildDefinition(item.typeID);
  return Boolean(definition && (!definition.createOnChain || require("./suiAssemblySync")
    .validateSuiAssemblyRelocationDestination(itemID, destination).success));
}

// The scene has resolved this frame's movement and collision before calling us.
// Returning false leaves the prior durable pose and fuel available for a passive step.
export function commitSmartAssemblyPropulsionStep(entity, propulsion, seconds: number, spaceState) {
  if (!Number.isFinite(seconds) || seconds <= 0 || !spaceState?.position) return false;
  const item = inventory.findItemById(entity.itemID);
  const relocation = getAssemblyRelocationState(item);
  if (item?.ownerID !== propulsion.ownerID || relocation.phase !== "unanchored" ||
      relocation.revision !== propulsion.revision) return false;
  const profile = readSmartAssemblyPropulsion(item);
  if (!profile?.maxVelocity || profile.maxVelocity !== propulsion.maxVelocity) return false;
  const work = calculatePropulsionWork(item, profile, seconds);
  if (work.consumedFuel <= 0 || work.suppliedConsumerEnergy + FUEL_EPSILON < work.requestedConsumerEnergy) return false;

  const result = inventory.updateInventoryItem(item.itemID, current => {
    if (current.ownerID !== item.ownerID || current.customInfo !== item.customInfo ||
        getShipFuelCharge(current) !== profile.fuelQuantity) return null;
    return {
      ...current,
      conditionState: fuelCondition(current, work.nextFuelQueue, work.nextFuelCharge, work.nextFuelTypeID),
      dunRotation: entity.dunRotation ?? current.dunRotation,
      spaceState: { ...spaceState, mode: "STOP", speedFraction: 0, targetPoint: spaceState.position },
    };
  }, { durable: true });
  return result.success === true;
}
