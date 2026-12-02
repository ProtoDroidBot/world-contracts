import { isAssemblyRelocationSuspended } from "./smartAssemblyRelocationState";
import { readRealizedSmartAssembly } from "./smartAssemblyFittingRuntime";
import { supportsLocalSmartAssemblyFittingPower } from "./smartAssemblyLayouts";
import { canUseLocalSuiAssemblyPower, executeLocalSuiAssemblyPower, isLocalSuiAssemblyPowerPending } from "./suiAssemblyAdmin";
import { readSuiAssemblyStatusIntent, runWithSuiAssemblyState } from "./suiAssemblyState";

const itemStore = require("../inventory/itemStore");
const deployment = require("./deploymentRuntime");
const fuelRuntime = require("./networkNodeFuelRuntime");
const space = require("../../space/runtime");
const log = require("../../utils/logger");
const { emitItemsChangedBatchForSession } = require("../character/characterState");
const { canEntitiesInteractLocally } = require("../../space/destiny/identity/interactionScope");
const { getItemSolarSystemID, MAX_INTERACTION_DISTANCE } = require("./industryRuntime");
const { ASSEMBLY_STATUS_ONLINE: ONLINE, ASSEMBLY_STATUS_OFFLINE: OFFLINE } = deployment;
const { CARGO_HOLD } = itemStore.ITEM_FLAGS;
const READ_ONLY = Object.freeze({ readOnly: true });
const STATES = ["Unknown", "Offline", "Online", "Destroyed", "Broken", "Under construction"];
const ACTIONS = ["set_online", "set_offline", "refuel"];
const MAX_FUEL_QUANTITY = 0xffffffff;
const OUT_OF_RANGE = "Move within 5,000 m of this assembly.";
const POWER_PENDING = "A power change is in progress. Refresh ownership to check its status.";

export function getSmartAssemblyWebCapability() {
  const config = require("../../config");
  return config.clientCompatibilityProfile === "frontier" && Number(config.clientBuild) === 3767371 ? {
    version: 1,
    operations: ["assemblies", "assembly", "assembly_fuel", "assembly_refuel_sources", "assembly_action"],
    actions: [...ACTIONS],
  } : null;
}

function refuse(code: string, message: string): never {
  throw Object.assign(new Error(message), { code });
}

function positiveID(value: unknown): number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0 ? value : 0;
}

function characterIDFor(session) {
  return positiveID(Number(session?.characterID || session?.charid));
}

function liveScope(session, scene?) {
  const characterID = characterIDFor(session);
  const shipID = positiveID(Number(session?._space?.shipID));
  const systemID = positiveID(Number(session?._space?.systemID));
  if (!characterID || !shipID || !systemID || session.stationid || session.stationid2 ||
      session.structureid || session.structureID) return null;
  scene ??= space.getSceneForSession(session);
  const ship = itemStore.findItemById(shipID, READ_ONLY);
  const shipEntity = scene?.getShipEntityForSession?.(session);
  if (shipEntity?.itemID !== shipID || ship?.categoryID !== 6 || ship.ownerID !== characterID ||
      getItemSolarSystemID(ship) !== systemID) return null;
  return { characterID, shipID, systemID, shipEntity, scene };
}

function readOwnedAssembly(item, characterID: number) {
  if (!item || !positiveID(item.itemID) || item.ownerID !== characterID) return null;
  const state = deployment.readConstructionState(item);
  if (!state || state.ownerID !== characterID || !positiveID(state.solarSystemID) ||
      !positiveID(state.assemblyTypeID) || state.constructionKind === "creation-ship") return null;
  const position = isAssemblyRelocationSuspended(item) ? null : deployment.normalizeWorldVector(item.spaceState?.position);
  return { item, state, position };
}

function visibleByItemID(scope: ReturnType<typeof liveScope>, session) {
  const entities = scope?.scene.getVisibleEntitiesForSession?.(session);
  if (!Array.isArray(entities)) return new Map<number, any>();
  return new Map<number, any>(entities.filter(entity => positiveID(entity?.itemID))
    .map(entity => [entity.itemID, entity]));
}

function visibleAssembly(scope: ReturnType<typeof liveScope>, assembly: NonNullable<ReturnType<typeof readOwnedAssembly>>, entity) {
  const { item, state, position } = assembly;
  return Boolean(scope && position && item.locationID === scope.systemID && state.solarSystemID === scope.systemID &&
    entity?.itemID === item.itemID && Number(entity.slimTypeID || entity.typeID) === item.typeID &&
    canEntitiesInteractLocally(scope.shipEntity, entity));
}

export function readSmartAssemblyScene(session, scene, visible) {
  const scope = liveScope(session, scene);
  const ids = new Set<number>();
  if (!scope) return ids;
  for (const entity of visible) {
    const itemID = positiveID(entity?.itemID);
    if (!itemID) continue;
    const assembly = readOwnedAssembly(itemStore.findItemById(itemID, READ_ONLY), scope.characterID);
    if (assembly && visibleAssembly(scope, assembly, entity)) ids.add(itemID);
  }
  return ids;
}

function assemblyStateRestriction(item) {
  if (!readRealizedSmartAssembly(item) || isAssemblyRelocationSuspended(item)) {
    return "Only anchored online or offline assemblies can be operated.";
  }
  if (deployment.isAssemblyActivationPending(item)) return "The assembly is still activating.";
  return null;
}

function assemblyAccess(assembly: NonNullable<ReturnType<typeof readOwnedAssembly>>,
  scope: ReturnType<typeof liveScope>, entity) {
  if (!scope) return "Board your active ship to operate this assembly.";
  if (assembly.state.solarSystemID !== scope.systemID) return "This assembly is in another system.";
  if (!visibleAssembly(scope, assembly, entity)) return "This assembly is unavailable in the current scene.";
  const distance = scope.scene.getCommandTimeEntitySurfaceDistance?.(scope.shipEntity, entity);
  return Number.isFinite(distance) && distance <= MAX_INTERACTION_DISTANCE ? null : OUT_OF_RANGE;
}

function assemblyPowerRestriction(item, definition, startingNetworkNode: boolean) {
  if (definition?.createOnChain === true) {
    if (isLocalSuiAssemblyPowerPending(item.itemID) || readSuiAssemblyStatusIntent(item) ||
        deployment.hasPendingAssemblyStateTransition(item.itemID, READ_ONLY)) return POWER_PENDING;
    if (!canUseLocalSuiAssemblyPower()) return "The local Sui assembly power service is unavailable.";
    if (startingNetworkNode && fuelRuntime.readSuiNetworkNodeFuelIntent(item)) {
      return "Fuel is synchronizing with the local Sui World. Refresh ownership before bringing this Network Node online.";
    }
  } else if (definition?.createOnChain !== false || !supportsLocalSmartAssemblyFittingPower(item.typeID)) {
    return "Local power control is unavailable for this assembly type.";
  }
  return item.spaceState?.mode !== "STOP" ? "The assembly must be stationary." : null;
}

function projectAssembly(assembly: NonNullable<ReturnType<typeof readOwnedAssembly>>,
  scope: ReturnType<typeof liveScope>, entity) {
  const { item, state, position } = assembly;
  const definition = deployment.getBuildDefinition(state.assemblyTypeID);
  const isNetworkNode = state.assemblyTypeID === fuelRuntime.NETWORK_NODE_TYPE_ID;
  const stateCode = !state.activationCompleteAtMs && Object.hasOwn(STATES, state.assemblyStatus) ? state.assemblyStatus : 0;
  const stateRestriction = assemblyStateRestriction(item);
  const access = stateRestriction || assemblyAccess(assembly, scope, entity);
  const powerDisabledReason = access || assemblyPowerRestriction(item, definition, isNetworkNode && stateCode === OFFLINE);
  return {
    itemID: String(item.itemID), typeID: String(state.assemblyTypeID), ownerID: String(item.ownerID),
    solarSystemID: String(state.solarSystemID), destinationSystemID: positiveID(state.targetSolarSystemID) ? String(state.targetSolarSystemID) : null,
    name: String(item.itemName || itemStore.getItemMetadata(state.assemblyTypeID)?.name || `Assembly ${item.itemID}`),
    stateCode, state: STATES[stateCode], position: position ? [position.x, position.y, position.z] : null,
    isNetworkNode, canReadFuel: isNetworkNode && !stateRestriction, canOnline: !powerDisabledReason && stateCode === OFFLINE,
    canOffline: !powerDisabledReason && stateCode === ONLINE, canRefuel: isNetworkNode && !access,
    disabledReason: access || (isNetworkNode ? null : powerDisabledReason), powerDisabledReason,
    canSign: false, prepared: null,
  };
}

function ownedTarget(characterID: number, assemblyID: number) {
  const assembly = readOwnedAssembly(itemStore.findItemById(assemblyID, READ_ONLY), characterID);
  if (!assembly) refuse("ASSEMBLY_UNAVAILABLE", "This Smart Assembly is unavailable to the selected pilot.");
  return assembly;
}

function nameForType(typeID: number) {
  return String(itemStore.getItemMetadata(typeID)?.name || `Type ${typeID}`);
}

function readFuel(characterID: number, assemblyID: number) {
  const result = fuelRuntime.validateNetworkNodeFuelInventory(characterID, assemblyID);
  if (result.errorMsg) refuse("ASSEMBLY_ACTION_UNAVAILABLE", "Fuel is unavailable for this Network Node.");
  const { fuelState, capacity, usedVolume } = result;
  return { typeID: fuelState.typeID ? String(fuelState.typeID) : null, quantity: fuelState.quantity, capacity, usedVolume,
    unitVolume: fuelState.quantity ? usedVolume / fuelState.quantity : 0,
    name: fuelState.typeID ? nameForType(fuelState.typeID) : null };
}

function fuelSources(scope: NonNullable<ReturnType<typeof liveScope>>, fuel: ReturnType<typeof readFuel>) {
  const configs = fuelRuntime.getNetworkNodeFuelConfig();
  const fuelTypes = configs.map(({ typeID, efficiency }) => ({ typeID: String(typeID), efficiency, name: nameForType(typeID) }));
  const accepted = new Set(configs.map(config => config.typeID));
  const items = itemStore.listContainerItems(scope.characterID, scope.shipID, CARGO_HOLD, READ_ONLY).flatMap(item => {
    const quantity = positiveID(item.stacksize ?? item.quantity);
    if (!positiveID(item.itemID) || !quantity || Number(item.singleton) !== 0 || !accepted.has(item.typeID) ||
        (fuel.quantity > 0 && fuel.typeID !== String(item.typeID))) return [];
    return [{ itemID: String(item.itemID), typeID: String(item.typeID), name: nameForType(item.typeID),
      quantity: Math.min(quantity, MAX_FUEL_QUANTITY) }];
  });
  return { shipID: String(scope.shipID), items, fuelTypes, disabledReason: null };
}

function projectAssemblies(characterID: number, scope: ReturnType<typeof liveScope>, visible: Map<number, any>) {
  return itemStore.listOwnedItems(characterID, READ_ONLY).flatMap(item => {
    const owned = readOwnedAssembly(item, characterID);
    return owned ? [projectAssembly(owned, scope, visible.get(item.itemID))] : [];
  }).sort((left, right) => Number(left.itemID) - Number(right.itemID));
}

export function readSmartAssemblyWeb(session, operation: string, assemblyID: number | null) {
  const characterID = characterIDFor(session);
  if (!characterID) refuse("ASSEMBLY_UNAVAILABLE", "Select a pilot to acquire owned Smart Assemblies.");
  const scope = liveScope(session);
  const visible = visibleByItemID(scope, session);
  const target = assemblyID === null ? null : ownedTarget(characterID, assemblyID);
  const assembly = target ? projectAssembly(target, scope, visible.get(assemblyID)) : null;
  if (operation === "assembly_fuel" || operation === "assembly_refuel_sources") {
    const allowed = operation === "assembly_fuel" ? assembly?.canReadFuel : assembly?.canRefuel;
    if (!allowed) refuse(assembly?.disabledReason === OUT_OF_RANGE
      ? "ASSEMBLY_OUT_OF_RANGE" : "ASSEMBLY_ACTION_UNAVAILABLE", assembly?.disabledReason || "Choose an acquired Network Node.");
    const fuel = readFuel(characterID, assemblyID);
    if (operation === "assembly_fuel") return { assemblyID: assembly.itemID, state: assembly.state, fuel };
    return { assemblies: projectAssemblies(characterID, scope, visible), assembly, catalogError: null, stale: false, assemblyID: assembly.itemID,
      fuel, refuel: fuelSources(scope, fuel) };
  }
  return { assemblies: projectAssemblies(characterID, scope, visible), assembly, catalogError: null, stale: false };
}

const ACTION_ERRORS: Record<string, string> = {
  ACCESS_DENIED: "The selected pilot’s local Sui wallet could not authorize this assembly.",
  ASSEMBLY_OCCUPIED: "Pilots are still using this assembly.",
  ASSEMBLY_STATE_CHANGED: "The assembly or its network changed. Refresh ownership before trying again.",
  ASSEMBLY_STATE_PENDING: "This assembly has a pending state change. Refresh before continuing.",
  ASSEMBLY_STATE_UNAVAILABLE: "The assembly’s Sui state is unavailable. Refresh before continuing.",
  DEPLOYMENT_UNAVAILABLE: "The local Sui assembly power service is unavailable.",
  FUEL_CAPACITY_EXCEEDED: "The requested fuel exceeds the Network Node’s available capacity.",
  INSUFFICIENT_SOURCE_FUEL: "A selected stack no longer contains enough fuel.",
  MIXED_FUEL_TYPES: "The selected fuel type must match the Network Node’s current fuel.",
  NETWORK_NODE_CONNECTION_REQUIRED: "Connect this assembly to a Network Node before bringing it online.",
  NETWORK_NODE_ENERGY_EXCEEDED: "The connected Network Node has insufficient energy.",
  NETWORK_NODE_FUEL_REQUIRED: "Add fuel to this Network Node before bringing it online.",
  NETWORK_NODE_OFFLINE: "Bring the connected Network Node online first.",
  SMART_CATAPULT_DESTINATION_REQUIRED: "Configure a destination before bringing this Smart Catapult online.",
  SMART_GATE_DESTINATION_REQUIRED: "Configure a destination before bringing this Smart Gate online.",
  SOURCE_ITEM_NOT_FOUND: "A selected fuel stack is no longer in your ship’s cargo hold.",
  SPONSOR_BUSY: "The local Sui World is processing another assembly transaction. Refresh and try again.",
  TRANSACTION_FAILED: "The local Sui World rejected the power change. Refresh ownership for the current state.",
};

function actionRefused(code?: string): never {
  refuse("CALL_REFUSED", ACTION_ERRORS[code] || "The game server refused this Smart Assembly action. Refresh before continuing.");
}

export async function actOnSmartAssemblyWeb(session, assemblyID: number, action: string,
  items?: Record<string, number>, sourceShipID?: number, assertSessionCurrent?: () => void) {
  if (!ACTIONS.includes(action)) refuse("CALL_INVALID", "Choose a supported Smart Assembly action.");
  const acquire = () => {
    assertSessionCurrent?.();
    const target = ownedTarget(characterIDFor(session), assemblyID);
    const scope = liveScope(session);
    const entity = visibleByItemID(scope, session).get(assemblyID);
    const row = projectAssembly(target, scope, entity);
    const permitted = action === "refuel" ? row.canRefuel : action === "set_online" ? row.canOnline : row.canOffline;
    if (!permitted) {
      const reason = action === "refuel" ? row.disabledReason : row.powerDisabledReason;
      refuse(reason === OUT_OF_RANGE ? "ASSEMBLY_OUT_OF_RANGE" : reason === POWER_PENDING ? "ASSEMBLY_POWER_PENDING" : "ASSEMBLY_ACTION_UNAVAILABLE",
        reason || "The current assembly state does not permit this action.");
    }
    return { scope, target };
  };
  const refreshAfterCommit = (operation: string, status?: number) => {
    try {
      assertSessionCurrent?.();
      const view = readSmartAssemblyWeb(session, operation, assemblyID);
      if (status !== undefined && (!("assembly" in view) || view.assembly?.stateCode !== status)) {
        throw new Error("The confirmed target state was not available.");
      }
      return { ...view, acknowledged: true };
    } catch (error) {
      log.warn(`[SmartAssemblyWeb] Committed ${action} for ${assemblyID}, refresh failed: ${error.message}`);
      refuse("REQUEST_UNCERTAIN", "Refresh the assembly and ship cargo before retrying this action.");
    }
  };
  const { target } = acquire();
  if (action !== "refuel") {
    const online = action === "set_online";
    if (deployment.getBuildDefinition(target.item.typeID)?.createOnChain === true) {
      const result = await executeLocalSuiAssemblyPower({ session, assemblyID, characterID: characterIDFor(session),
        action: online ? "online" : "offline", assertAccess: () => { acquire(); } });
      if (!result.success) {
        if (["TRANSACTION_PENDING", "ASSEMBLY_POWER_PENDING"].includes(result.errorMsg)) refuse("ASSEMBLY_POWER_PENDING", POWER_PENDING);
        if (result.errorMsg === "SESSION_NOT_FOUND") refuse("SESSION_NOT_FOUND", "The selected pilot’s session has ended.");
        if (result.errorMsg === "ASSEMBLY_OUT_OF_RANGE") refuse("ASSEMBLY_OUT_OF_RANGE", OUT_OF_RANGE);
        if (result.errorMsg === "ASSEMBLY_UNAVAILABLE") refuse("ASSEMBLY_UNAVAILABLE", "This Smart Assembly is unavailable to the selected pilot.");
        if (result.errorMsg === "REQUEST_UNCERTAIN") refuse("REQUEST_UNCERTAIN", "Refresh ownership to check the current power state.");
        actionRefused(result.errorMsg);
      }
      if (result.data?.gameCommitted !== true) refuse("REQUEST_UNCERTAIN", "Refresh ownership to check the current power state.");
    } else {
      const result = await deployment.setLocalAssemblyFittingPower(session, assemblyID, online, target.item.typeID);
      if (!result.success) actionRefused(result.errorMsg);
    }
    return refreshAfterCommit("assembly", online ? ONLINE : OFFLINE);
  }

  const requests = Object.entries(items ?? {});
  if (!positiveID(sourceShipID) || !requests.length || requests.length > 1024 || requests.some(([itemID, quantity]) =>
      !/^[1-9][0-9]*$/.test(itemID) || !positiveID(Number(itemID)) || !positiveID(quantity) || quantity > MAX_FUEL_QUANTITY)) {
    refuse("CALL_INVALID", "Choose exact ship cargo stacks and positive whole fuel quantities.");
  }
  try {
    return await runWithSuiAssemblyState(assemblyID, () => {
      const { scope } = acquire();
      if (scope.shipID !== sourceShipID) refuse("ASSEMBLY_ACTION_UNAVAILABLE", "Your active ship changed. Refresh eligible fuel stacks.");
      const fuel = readFuel(scope.characterID, assemblyID);
      const eligible = new Map<string, number>(fuelSources(scope, fuel).items.map(item => [item.itemID, item.quantity]));
      if (requests.some(([itemID, quantity]) => (eligible.get(itemID) ?? 0) < quantity)) actionRefused("INSUFFICIENT_SOURCE_FUEL");
      const result = fuelRuntime.depositNetworkNodeFuelFromInventory({ characterID: scope.characterID,
        networkNodeID: assemblyID, sourceItemID: scope.shipID, sourceFlagID: CARGO_HOLD,
        items: requests.map(([itemID, quantity]) => ({ itemID: Number(itemID), quantity })),
        flush: true, publishNotice: true });
      if (!result.success) actionRefused(result.errorMsg);
      try { emitItemsChangedBatchForSession(session, result.data.changes); }
      catch (error) { log.warn(`[SmartAssemblyWeb] Fuel cargo update saved for ${assemblyID}, notification failed: ${error.message}`); }
      return refreshAfterCommit("assembly_refuel_sources");
    });
  } catch (error) {
    if (["ASSEMBLY_STATE_PENDING", "ASSEMBLY_STATE_UNAVAILABLE"].includes(error?.code)) actionRefused(error.code);
    throw error;
  }
}
