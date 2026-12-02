import { getAssemblyRelocationState, isAssemblyRelocationSuspended } from "./smartAssemblyRelocationState";
import { commitSmartAssemblyFittingDraft, getVisibleSmartAssemblyModuleDefinitions, planSmartAssemblyFittingDraft,
  readCompleteSmartAssemblyFittedItems, readLocalSmartAssemblyFittingBudget, readRealizedSmartAssembly,
  readSmartAssemblyFittingState, readSmartAssemblyOptionalInputModuleIDs,
  setSmartAssemblyModuleOnlineState } from "./smartAssemblyFittingRuntime";
import { getPlayerSmartAssemblyLayout, isSmartNetworkNodePilotProvider, SMART_ASSEMBLY_MOBILITY_THRUSTER_TYPE_ID,
  supportsLocalSmartAssemblyFittingPower } from "./smartAssemblyLayouts";
import { listCreationInteriorPlacementOptions } from "./legacyCreationPlacement3712181";
import { getOptionalInputUpgrade3712181 } from "./optionalInputUpgrade3712181";
import { isSmartNetworkResourcePilotEnabled } from "./smartAssemblyResourcePilot3712181";
import { readDeployedAssemblyMapRecord } from "./assemblyMapProjection";
import { NETWORK_NODE_TYPE_ID } from "./networkNodeEnergyConfig";
import { readAssemblyMapEnergy } from "./networkNodeEnergyRuntime";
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
const FITTING_ACTIONS = ["fit", "unfit", "module_online", "module_offline"] as const;
type FittingAction = typeof FITTING_ACTIONS[number];
type FittingRequest = { moduleItemID: number; sourceShipID: number; revision: number;
  relocationRevision: number; placementID?: string };
const MAX_FUEL_QUANTITY = 0xffffffff;
const OUT_OF_RANGE = "Move within 5,000 m of this assembly.";
const POWER_PENDING = "A power change is in progress. Refresh ownership to check its status.";

export function getSmartAssemblyWebCapability() {
  const config = require("../../config");
  return config.clientCompatibilityProfile === "frontier" && Number(config.clientBuild) === 3767371 ? {
    version: 1,
    operations: ["assemblies", "assembly", "assembly_fitting", "assembly_fitting_action", "assembly_fuel", "assembly_refuel_sources", "assembly_action"],
    actions: [...ACTIONS],
    fittingActions: [...FITTING_ACTIONS],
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
  return { characterID, shipID, systemID, ship, shipEntity, scene };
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

type SmartAssemblyNetworkLink = {
  sourceItemID: string;
  targetItemID: string | null;
  kind: "power" | "creation";
  status: "online" | "offline" | "invalid";
};

type SmartAssemblyMarkerStatus = {
  itemID: string;
  status: SmartAssemblyNetworkLink["status"] | "unanchored-linked";
};

export function readSmartAssemblyNetworkScene(session, scene, visible) {
  const networkLinks: SmartAssemblyNetworkLink[] = [];
  const assemblyMarkerStatuses: SmartAssemblyMarkerStatus[] = [];
  const scope = liveScope(session, scene);
  if (!scope) return { networkLinks, assemblyMarkerStatuses };

  const nowMs = Date.now();
  const items = new Map<number, any>();
  const findItem = (itemID: number) => {
    if (!items.has(itemID)) items.set(itemID, itemStore.findItemById(itemID, READ_ONLY));
    return items.get(itemID);
  };
  const visibleAssemblies = new Map<number, any>();
  for (const entity of visible) {
    const itemID = positiveID(entity?.itemID);
    if (!itemID || Number(entity.slimCategoryID || entity.categoryID) !== 22 ||
        !canEntitiesInteractLocally(scope.shipEntity, entity)) continue;
    const item = findItem(itemID);
    if (item?.locationID === scope.systemID && item.typeID === Number(entity.slimTypeID || entity.typeID) &&
        readDeployedAssemblyMapRecord(item, nowMs)) visibleAssemblies.set(itemID, item);
  }

  const energy = readAssemblyMapEnergy([...visibleAssemblies.values()], findItem, nowMs);
  for (const [itemID, item] of visibleAssemblies) {
    const { online, powerNodeID, invalidPowerNodeID, unanchoredPower, creationNodeID, creationActive } = energy.get(itemID);
    const sourceItemID = String(itemID);
    const owned = item.ownerID === scope.characterID;
    if (item.typeID === NETWORK_NODE_TYPE_ID) {
      if (owned && online !== undefined) assemblyMarkerStatuses.push({ itemID: sourceItemID, status: online ? "online" : "offline" });
      continue;
    }

    if (invalidPowerNodeID !== undefined && owned) {
      const target = visibleAssemblies.get(invalidPowerNodeID);
      networkLinks.push({ sourceItemID, targetItemID: target?.typeID === NETWORK_NODE_TYPE_ID ? String(target.itemID) : null,
        kind: "power", status: "invalid" });
      assemblyMarkerStatuses.push({ itemID: sourceItemID, status: "invalid" });
    }

    const boundNodeID = unanchoredPower?.nodeID ?? powerNodeID;
    const powerOnline = unanchoredPower ? unanchoredPower.online : online;
    const boundNode = visibleAssemblies.get(boundNodeID);
    if (boundNodeID && (owned || boundNode?.ownerID === scope.characterID)) {
      if (unanchoredPower) assemblyMarkerStatuses.push({ itemID: sourceItemID, status: "unanchored-linked" });
      else if (powerOnline !== undefined) assemblyMarkerStatuses.push({ itemID: sourceItemID, status: powerOnline ? "online" : "offline" });
    }
    for (const [kind, nodeID, active] of [["power", boundNodeID, powerOnline], ["creation", creationNodeID, creationActive]] as const) {
      const target = visibleAssemblies.get(nodeID);
      if (!target || active === undefined || (!owned && target.ownerID !== scope.characterID)) continue;
      networkLinks.push({ sourceItemID, targetItemID: String(nodeID), kind, status: active ? "online" : "offline" });
    }
  }
  return { networkLinks, assemblyMarkerStatuses };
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

function acquireAssemblyFitting(target: NonNullable<ReturnType<typeof readOwnedAssembly>>,
  scope: ReturnType<typeof liveScope>, entity) {
  const { item, state } = target;
  const layout = getPlayerSmartAssemblyLayout(state.assemblyTypeID);
  if (!layout) refuse("ASSEMBLY_FITTING_UNAVAILABLE", "This assembly type has no supported fitting layout.");
  const restriction = assemblyStateRestriction(item) || assemblyAccess(target, scope, entity);
  if (restriction) refuse(restriction === OUT_OF_RANGE ? "ASSEMBLY_OUT_OF_RANGE" : "ASSEMBLY_FITTING_UNAVAILABLE", restriction);
  if (item.spaceState?.mode !== "STOP") refuse("ASSEMBLY_FITTING_UNAVAILABLE", "The assembly must be stationary.");
  if (deployment.hasPendingAssemblyStateTransition(item.itemID, READ_ONLY) ||
      isLocalSuiAssemblyPowerPending(item.itemID) || readSuiAssemblyStatusIntent(item)) {
    refuse("ASSEMBLY_FITTING_UNAVAILABLE", "Wait for the assembly’s state change to finish before checking its fitting.");
  }
  const fitting = readSmartAssemblyFittingState(item, layout);
  const fittedItems = readCompleteSmartAssemblyFittedItems(item, fitting, READ_ONLY);
  if (!fittedItems) refuse("ASSEMBLY_FITTING_UNAVAILABLE", "The assembly’s fitting could not be verified.");
  const moduleDefinitions = getVisibleSmartAssemblyModuleDefinitions(item, fitting, layout);
  return { item, ship: scope.ship, characterID: scope.characterID, state: fitting, layout,
    construction: state, fittedItems, moduleDefinitions, relocationRevision: getAssemblyRelocationState(item).revision };
}

type AssemblyFitting = ReturnType<typeof acquireAssemblyFitting>;

function placementOptions(host: AssemblyFitting, source) {
  const { state, layout } = host;
  if (source.typeID === SMART_ASSEMBLY_MOBILITY_THRUSTER_TYPE_ID) {
    return state.hardpoints.filter(point => point.attachedItemID == null).flatMap(point => {
      const { interiorItemID, hardpointIndex } = point;
      const change = { op: "attach", attachedItemID: source.itemID, interiorItemID, hardpointIndex, typeID: source.typeID };
      return planSmartAssemblyFittingDraft(host, [change], state.revision, READ_ONLY).success ? [{
        id: `booster-${interiorItemID}-${hardpointIndex}`, label: `Booster hardpoint ${hardpointIndex + 1}`, change,
      }] : [];
    });
  }
  const types = new Map<number, number>(state.modules.map(module => [module.itemID, module.typeID]));
  const occupied = state.interiorPlacements.map(({ itemID, partID, x, y, z, rotation }) => ({
    type_id: types.get(itemID), part_id: partID, position: [x, y, z], rotation: [rotation.x, rotation.y, rotation.z],
  }));
  const placements = listCreationInteriorPlacementOptions({ ...layout.template, interior_modules: occupied }, layout.parts,
    source.typeID, typeID => layout.modules[typeID]);
  return placements.flatMap(({ part_id: partID, position: [x, y, z], rotation: [rx, ry, rz] }) => {
    const change = { op: "add", itemID: source.itemID, typeID: source.typeID, partID,
      position: { x, y, z }, rotation: { x: rx, y: ry, z: rz } };
    return planSmartAssemblyFittingDraft(host, [change], state.revision, READ_ONLY).success ? [{
      id: `grid-${partID}-${x}_${y}_${z}-${rx}_${ry}_${rz}`, label: `Interior grid (${x}, ${y}, ${z})`, change,
    }] : [];
  });
}

function removalChange(itemID: number, typeID: number) {
  return typeID === SMART_ASSEMBLY_MOBILITY_THRUSTER_TYPE_ID
    ? { op: "detach", attachedItemID: itemID } : { op: "remove", itemID };
}

function readCargoModule(source, host: AssemblyFitting) {
  const variant = source.chemistryVariant;
  if (source.categoryID !== 7 || source.ownerID !== host.characterID || source.locationID !== host.ship.itemID ||
      source.flagID !== CARGO_HOLD || !Object.hasOwn(host.moduleDefinitions, source.typeID) ||
      (isSmartNetworkNodePilotProvider(host.item.typeID, source.typeID) && !isSmartNetworkResourcePilotEnabled())) return 0;
  return positiveID(variant == null ? source.stacksize ?? source.quantity : variant.quantity);
}

const EDIT_OFFLINE = "Take this assembly offline to fit or remove modules.";
const FITTING_REFUSALS: Record<string, string> = {
  ASSEMBLY_BOOSTER_DETACH_REQUIRED: "Remove the attached thrusters before removing this module.",
  ASSEMBLY_CHEMISTRY_LANE_JOB_ACTIVE: "Wait for this module’s chemistry job to finish before removing it.",
  ASSEMBLY_FITTING_RESOURCE_BUDGET_EXCEEDED: "This fit exceeds the assembly’s power grid or CPU budget.",
  ASSEMBLY_MODULE_NOT_FITTED: "This module is no longer fitted to the assembly.",
  ASSEMBLY_MODULE_SOURCE_INVALID: "This module is no longer in the active ship’s cargo hold or compatible with this assembly.",
  ASSEMBLY_NOT_OFFLINE: EDIT_OFFLINE,
  ASSEMBLY_MOBILITY_FUEL_LOADED: "Unload the fuel bay before removing it.",
  CARGO_FULL: "The active ship does not have enough cargo space for this module.",
  CHEMISTRY_HARDPOINT_ATTACHED: "Remove this module’s chemistry hardpoint attachment first.",
  CHEMISTRY_HARDPOINT_JOB_ACTIVE: "Wait for the chemistry job to finish before taking this module offline.",
  MODULE_NOT_IN_CREATION: "This module does not have an independent power switch.",
  SMART_NETWORK_RESOURCE_BUDGET_EXCEEDED: "The linked Network Node does not have enough power or CPU available.",
  SMART_NETWORK_RESOURCE_HOST_OFFLINE: "Bring this assembly online before enabling the network-powered module.",
  SMART_NETWORK_RESOURCE_LINK_REQUIRED: "Link this assembly to a Network Node you own first.",
  SMART_NETWORK_RESOURCE_NODE_OFFLINE: "Fuel the linked Network Node and bring it online first.",
};

function readFittingOperationError(result) {
  return result.diagnostics?.[0]?.params?.reason || result.errorMsg || result.diagnostics?.[0]?.code;
}

const FITTING_CHANGED = "The assembly’s fitting changed. Refresh it before trying again.";

function fittingActionRefused(code: string): never {
  if (code === "SESSION_NOT_FOUND") refuse(code, "The selected pilot’s session has ended.");
  if (code === "ASSEMBLY_OUT_OF_RANGE") refuse(code, OUT_OF_RANGE);
  if (code === "ASSEMBLY_UNAVAILABLE") refuse(code, "This Smart Assembly is unavailable to the selected pilot.");
  if (["ASSEMBLY_LAYOUT_STALE", "ASSEMBLY_RELOCATION_STALE"].includes(code)) {
    refuse("ASSEMBLY_FITTING_UNAVAILABLE", FITTING_CHANGED);
  }
  if (code === "ASSEMBLY_SOURCE_SHIP_CHANGED") {
    refuse("ASSEMBLY_FITTING_UNAVAILABLE", "Your active ship changed. Refresh the fitting and ship cargo.");
  }
  refuse("ASSEMBLY_FITTING_UNAVAILABLE", FITTING_REFUSALS[code] ||
    "The game server refused this fitting action. Refresh the fitting before trying again.");
}

function readAssemblyFitting(target: NonNullable<ReturnType<typeof readOwnedAssembly>>,
  scope: ReturnType<typeof liveScope>, entity) {
  const host = acquireAssemblyFitting(target, scope, entity);
  const { item, state, fittedItems, moduleDefinitions } = host;
  const canEdit = host.construction.assemblyStatus === OFFLINE;
  const budget = readLocalSmartAssemblyFittingBudget(item, READ_ONLY);
  const optionalInputTypeID = getOptionalInputUpgrade3712181()?.typeID;
  const poweredOptionalInputIDs = !canEdit && state.modules.some(module => module.typeID === optionalInputTypeID)
    ? new Set(readSmartAssemblyOptionalInputModuleIDs(item, READ_ONLY)) : null;
  const meter = (output: number, draw: number) => ({ output, draw, shortfall: Math.max(0, draw - output) });
  const placementsByType = new Map<number, { id: string; label: string }[]>();
  const cargoModules = itemStore.listContainerItems(host.characterID, host.ship.itemID, CARGO_HOLD, READ_ONLY).flatMap(source => {
    const quantity = readCargoModule(source, host);
    if (!quantity) return [];
    if (canEdit && !placementsByType.has(source.typeID)) {
      placementsByType.set(source.typeID, placementOptions(host, source).map(({ id, label }) => ({ id, label })));
    }
    return [{ itemID: String(source.itemID), typeID: String(source.typeID), name: nameForType(source.typeID),
      quantity, placements: placementsByType.get(source.typeID) ?? [] }];
  });

  return {
    assemblyID: String(item.itemID), typeID: String(item.typeID), revision: state.revision,
    relocationRevision: host.relocationRevision, sourceShipID: String(host.ship.itemID),
    canEdit, editDisabledReason: canEdit ? null : EDIT_OFFLINE,
    modules: state.modules.map(({ itemID, typeID, abilities }, index) => {
      const module = fittedItems[index];
      const online = abilities.includes("online") ? module.moduleState?.online === true : null;
      const effectiveOnline = online === null ? null : !canEdit && online &&
        (module.moduleState?.damage ?? 0) < 1 && !module.moduleState?.incapacitated &&
        (typeID !== optionalInputTypeID || poweredOptionalInputIDs?.has(itemID) === true);
      const plan = canEdit && planSmartAssemblyFittingDraft(host, [removalChange(itemID, typeID)], state.revision, READ_ONLY);
      const canUnfit = plan && plan.success;
      return { itemID: String(itemID), typeID: String(typeID), name: nameForType(typeID), online, effectiveOnline,
        canSwitchPower: online !== null,
        canUnfit, unfitDisabledReason: !plan ? EDIT_OFFLINE : canUnfit ? null :
          FITTING_REFUSALS[readFittingOperationError(plan)] || "This module cannot be removed from the current fit." };
    }),
    compatibleModules: Object.keys(moduleDefinitions).map(typeID => ({ typeID, name: nameForType(Number(typeID)) })),
    cargoModules,
    power: budget ? meter(budget.powerOutput, budget.powerLoad) : null,
    cpu: budget ? meter(budget.cpuOutput, budget.cpuLoad) : null,
  };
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
  if (operation === "assembly_fitting") {
    if (!target) refuse("CALL_INVALID", "Choose an owned Smart Assembly to view its fitting.");
    return readAssemblyFitting(target, scope, visible.get(assemblyID));
  }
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

export async function actOnSmartAssemblyFittingWeb(session, assemblyID: number, action: FittingAction,
  request: FittingRequest, assertSessionCurrent?: () => void) {
  if (!FITTING_ACTIONS.includes(action) || !request || !positiveID(request.moduleItemID) ||
      !positiveID(request.sourceShipID) || !Number.isSafeInteger(request.revision) || request.revision < 0 ||
      !Number.isSafeInteger(request.relocationRevision) || request.relocationRevision < 0 ||
      (action === "fit" && (typeof request.placementID !== "string" || !request.placementID))) {
    refuse("CALL_INVALID", "Choose a fitting action and the IDs and revisions from the acquired fitting.");
  }
  const { moduleItemID, sourceShipID, revision, relocationRevision, placementID } = request;
  const acquire = () => {
    assertSessionCurrent?.();
    const target = ownedTarget(characterIDFor(session), assemblyID);
    const scope = liveScope(session);
    const entity = visibleByItemID(scope, session).get(assemblyID);
    return acquireAssemblyFitting(target, scope, entity);
  };
  const validate = (host: AssemblyFitting) => {
    if (host.ship.itemID !== sourceShipID) fittingActionRefused("ASSEMBLY_SOURCE_SHIP_CHANGED");
    if (host.state.revision !== revision || host.relocationRevision !== relocationRevision) {
      fittingActionRefused("ASSEMBLY_LAYOUT_STALE");
    }
  };
  const host = acquire();
  validate(host);
  const fitted = host.state.modules.find(module => module.itemID === moduleItemID);
  let fittedItemID: string | undefined;
  if (action === "fit" || action === "unfit") {
    if (host.construction.assemblyStatus !== OFFLINE) fittingActionRefused("ASSEMBLY_NOT_OFFLINE");
    let change;
    if (action === "fit") {
      const source = itemStore.findItemById(moduleItemID, READ_ONLY);
      if (!source || !readCargoModule(source, host)) fittingActionRefused("ASSEMBLY_MODULE_SOURCE_INVALID");
      change = placementOptions(host, source).find(option => option.id === placementID)?.change;
      if (!change) refuse("ASSEMBLY_FITTING_UNAVAILABLE", "This fitting location is unavailable. Refresh the fitting and choose an available location.");
    } else {
      if (!fitted) fittingActionRefused("ASSEMBLY_MODULE_NOT_FITTED");
      change = removalChange(moduleItemID, fitted.typeID);
    }
    const result = await commitSmartAssemblyFittingDraft(session, assemblyID, [change], revision,
      relocationRevision, () => { validate(acquire()); return null; });
    if (!result.success) fittingActionRefused(readFittingOperationError(result));
    if (action === "fit") {
      const known = new Set(host.state.modules.map(module => module.itemID));
      const added = result.data.state.modules.find(module => !known.has(module.itemID));
      if (added) fittedItemID = String(added.itemID);
    }
  } else {
    if (!fitted) fittingActionRefused("ASSEMBLY_MODULE_NOT_FITTED");
    const result = await setSmartAssemblyModuleOnlineState(session, assemblyID, moduleItemID,
      action === "module_online", () => { validate(acquire()); });
    if (!result.success) fittingActionRefused(readFittingOperationError(result));
  }
  try {
    assertSessionCurrent?.();
    if (action === "fit" && !fittedItemID) throw new Error("The newly fitted module could not be identified.");
    const view = readSmartAssemblyWeb(session, "assembly_fitting", assemblyID);
    return { ...view, acknowledged: true, ...(fittedItemID ? { fittedItemID } : {}) };
  } catch (error) {
    log.warn(`[SmartAssemblyWeb] Committed ${action} for ${assemblyID}, fitting refresh failed: ${error.message}`);
    refuse("REQUEST_UNCERTAIN", "Refresh the assembly fitting and ship cargo before retrying this action.");
  }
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
    }, { allowEmptyNetworkNodeRefuel: true });
  } catch (error) {
    if (["ASSEMBLY_STATE_PENDING", "ASSEMBLY_STATE_UNAVAILABLE"].includes(error?.code)) actionRefused(error.code);
    throw error;
  }
}
