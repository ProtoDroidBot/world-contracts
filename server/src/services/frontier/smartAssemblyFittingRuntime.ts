import {
  getPlayerSmartAssemblyLayout,
  isSmartNetworkNodePilotProvider,
  SMART_ASSEMBLY_MOBILITY_BOOSTER_LOCATOR_SET,
  SMART_ASSEMBLY_MOBILITY_ENGINE_TYPE_ID,
  SMART_ASSEMBLY_MOBILITY_FUEL_BAY_TYPE_ID,
  SMART_ASSEMBLY_MOBILITY_GENERATOR_TYPE_ID,
  SMART_ASSEMBLY_MOBILITY_THRUSTER_TYPE_ID,
  STRUCTURAL_BRACE_TYPE_ID,
  validateAuthoredSmartAssemblyLayout,
} from "./smartAssemblyLayouts";
import { isSmartNetworkResourcePilotEnabled, isSmartNetworkResourceRecipient } from "./smartAssemblyResourcePilot3712181";
import { getAssemblyRelocationState, isAssemblyRelocationSuspended } from "./smartAssemblyRelocationState";
import { getOptionalInputUpgrade3712181 } from "./optionalInputUpgrade3712181";
import { isSuiAssemblyStateAuthoritative, readSuiAssemblyStatusIntent, runWithSuiAssemblyState } from "./suiAssemblyState";
import { NETWORK_NODE_TYPE_ID } from "./networkNodeEnergyConfig";

export { supportsSmartAssemblyMobilityFitting } from "./smartAssemblyLayouts";

const inventory = require("../inventory/itemStore");
const deployment = require("./deploymentRuntime");
const log = require("../../utils/logger");
const { resolveSessionCharacterID } = require("./creationCompatibility");
const { getRegisteredTypeAbilities } = require("./creationAbilityRuntime");
const { currentFileTime } = require("../_shared/serviceHelpers");
const { buildGodmaShipEffectEvent, buildModuleAttributeChangeEvent, sendOnMultiEvent } = require("../_shared/godmaMultiEvent");
const { applyModifierGroups, buildEffectiveItemAttributeMap } = require("../fitting/liveFittingState");
const { CREATION_FITTING_FLAG_ID, CREATION_ONLINE_EFFECT_ID, buildCreationShipAttributeModifierEntries, stageCreationChanges,
  remapCreationStateItemIDs } = require("./creationRuntime");

const FITTING_KEY = "evejsFrontierAssemblyFitting";
const FITTING_VERSION = 1;
const CARGO_HOLD = inventory.ITEM_FLAGS.CARGO_HOLD;
const ATTRIBUTE_IS_ONLINE = 2;
const ATTRIBUTE_HULL_HP = 9;
const ATTRIBUTE_MODULE_CPU_NEED = 50;
const ATTRIBUTE_MODULE_POWER_NEED = 30;
const DOGMA_ADD = 2;
const DRAFT_LIMIT = 64;
const MINI_PRINTER_TYPE_ID = 87119;
const EMERGENCY_PRINTER_TYPE_ID = 95302;
// These production assemblies have no authored Dogma CPU or power-grid
// output. This local fitting budget is independent of Network Node energy.
const OPTIONAL_INPUT_ASSEMBLY_CPU_TF = 15;
const OPTIONAL_INPUT_ASSEMBLY_POWER_MW = 3;
const RESOURCE_TOLERANCE = 1e-6;
const EMPTY_FUEL_TOLERANCE = 1e-9;

function failure(errorMsg: string) {
  return { success: false as const, errorMsg };
}

function customInfo(item) {
  try {
    const value = typeof item?.customInfo === "string" ? JSON.parse(item.customInfo) : item?.customInfo;
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch {
    return {};
  }
}

function assemblyLayout(item) {
  return Number(item?.categoryID) === 22
    ? getPlayerSmartAssemblyLayout(deployment.readConstructionState(item)?.assemblyTypeID)
    : null;
}

export function isSmartAssemblyFittingTarget(itemID: number) {
  return Boolean(assemblyLayout(inventory.findItemById(itemID)));
}

export function smartAssemblyFittingUsesSui(assemblyID: number) {
  const assembly = inventory.findItemById(assemblyID);
  return deployment.getBuildDefinition(assembly?.typeID)?.createOnChain !== false;
}

export function runWithSmartAssemblyFittingState<T>(assemblyID: number, operation: () => T) {
  return smartAssemblyFittingUsesSui(assemblyID) ? runWithSuiAssemblyState(assemblyID, operation) : operation();
}

function isRealizedSmartAssembly(item, construction) {
  const position = item?.spaceState?.position;
  return construction && [deployment.ASSEMBLY_STATUS_OFFLINE, deployment.ASSEMBLY_STATUS_ONLINE]
    .includes(construction.assemblyStatus) && item.typeID === construction.assemblyTypeID &&
    item.flagID === 0 && item.locationID === construction.solarSystemID && construction.ownerID === item.ownerID &&
    Number.isSafeInteger(construction.solarSystemID) && construction.solarSystemID > 0 &&
    position && [position.x, position.y, position.z].every(Number.isFinite);
}

function persistsAnchoredAssembly(item, construction) {
  return item?.spaceState?.mode === "STOP" && isRealizedSmartAssembly(item, construction);
}

export function readRealizedSmartAssembly(item) {
  if (item?.categoryID !== 22) return null;
  const construction = deployment.readConstructionState(item);
  return isRealizedSmartAssembly(item, construction) ? construction : null;
}

function moduleAbilities(layout, typeID: number) {
  const definition = layout.modules[typeID];
  if (!definition) return [];
  const power = definition.online_effect_id === CREATION_ONLINE_EFFECT_ID ? ["online", "offline"] : [];
  return [...power, ...getRegisteredTypeAbilities(typeID).filter(ability => ability.startsWith("digital_chemistry_"))];
}

function readStoredSmartAssemblyFitting(item, layout) {
  const stored = customInfo(item)[FITTING_KEY];
  if (stored === undefined) {
    return { version: FITTING_VERSION, templateTypeID: item.typeID, revision: 0, modules: [],
      interiorPlacements: [], hardpoints: [] };
  }
  if (!stored || stored.version !== FITTING_VERSION || stored.templateTypeID !== item.typeID ||
      !Number.isSafeInteger(stored.revision) || stored.revision <= 0 ||
      ![stored.modules, stored.interiorPlacements, stored.hardpoints].every(Array.isArray) ||
      stored.modules.some(module => !Number.isSafeInteger(module?.itemID) || module.itemID <= 0 ||
        !Object.hasOwn(layout.modules, module?.typeID))) return null;
  return stored;
}

export function readSmartAssemblyFittingState(item, layout = assemblyLayout(item)) {
  const construction = deployment.readConstructionState(item);
  if (!layout || !persistsAnchoredAssembly(item, construction)) return null;
  const stored = readStoredSmartAssemblyFitting(item, layout);
  return stored && { ...stored, modules: stored.modules.map(module => ({
    itemID: module.itemID, typeID: module.typeID, abilities: moduleAbilities(layout, module.typeID),
  })) };
}

export function getVisibleSmartAssemblyModuleDefinitions(item, state, layout) {
  if (isSmartNetworkResourcePilotEnabled()) return layout.modules;
  const fittedTypes = new Set(state.modules.map(module => module.typeID));
  return Object.fromEntries(Object.entries(layout.modules).filter(([typeID]) =>
    !isSmartNetworkNodePilotProvider(item.typeID, Number(typeID)) || fittedTypes.has(Number(typeID))));
}

function fittedChildMatches(child, assembly, typeID) {
  return child?.typeID === typeID && child.ownerID === assembly.ownerID && child.locationID === assembly.itemID &&
    child.flagID === CREATION_FITTING_FLAG_ID && child.categoryID === 7 && child.singleton === 1 && child.stacksize === 1 &&
    (child.chemistryVariant == null || child.chemistryVariant.quantity === 1);
}

export function readCompleteSmartAssemblyFittedItems(assembly, state = readSmartAssemblyFittingState(assembly),
  options: { readOnly?: boolean } = {}) {
  if (!state || validateAuthoredSmartAssemblyLayout(state).length > 0) return null;
  const children = inventory.listContainerItems(null, assembly.itemID, CREATION_FITTING_FLAG_ID, options);
  const childrenByID = new Map<number, any>(children.map(child => [child.itemID, child]));
  if (childrenByID.size !== state.modules.length || state.modules.some(module =>
    !fittedChildMatches(childrenByID.get(module.itemID), assembly, module.typeID))) return null;
  return state.modules.map(module => childrenByID.get(module.itemID));
}

export function readRealizedSmartAssemblyFittedItems(assembly, options: { readOnly?: boolean } = {}) {
  const layout = getPlayerSmartAssemblyLayout(assembly.typeID);
  const stored = layout && readStoredSmartAssemblyFitting(assembly, layout);
  if (!stored || stored.modules.length === 0 || validateAuthoredSmartAssemblyLayout(stored).length > 0) {
    return [];
  }
  const children = new Map();
  for (const { itemID, typeID } of stored.modules) {
    const child = inventory.findItemById(itemID, options);
    if (fittedChildMatches(child, assembly, typeID)) children.set(itemID, child);
  }
  return [...children.values()];
}

export function readSmartAssemblyMobilityFittedItems(assembly) {
  const layout = assemblyLayout(assembly);
  if (!layout?.mobility || !isRealizedSmartAssembly(assembly, deployment.readConstructionState(assembly))) {
    return null;
  }
  const state = readStoredSmartAssemblyFitting(assembly, layout);
  if (!state || validateAuthoredSmartAssemblyLayout(state).length > 0) return null;
  const inventoryRows = inventory.listContainerItems(null, assembly.itemID, CREATION_FITTING_FLAG_ID);
  const rowsByID = new Map<number, any>(inventoryRows.map(row => [row.itemID, row]));
  if (rowsByID.size !== state.modules.length || state.modules.some(module =>
    !fittedChildMatches(rowsByID.get(module.itemID), assembly, module.typeID))) return null;
  const getModule = (typeID: number) => {
    const installed = state.modules.find(module => module.typeID === typeID);
    return installed ? rowsByID.get(installed.itemID) : null;
  };
  const engine = getModule(SMART_ASSEMBLY_MOBILITY_ENGINE_TYPE_ID);
  return {
    generator: getModule(SMART_ASSEMBLY_MOBILITY_GENERATOR_TYPE_ID),
    engine,
    fuelBay: getModule(SMART_ASSEMBLY_MOBILITY_FUEL_BAY_TYPE_ID),
    thrusters: engine ? state.hardpoints.flatMap(point => {
      const child = rowsByID.get(point.attachedItemID);
      return point.interiorItemID === engine.itemID && child?.typeID === SMART_ASSEMBLY_MOBILITY_THRUSTER_TYPE_ID
        ? [child] : [];
    }) : [],
  };
}

export function findSmartAssemblyFittedModule(assembly, itemID: number, options: { readOnly?: boolean } = {}) {
  const stored = readSmartAssemblyFittingState(assembly)?.modules.find(module => module.itemID === itemID);
  const child = stored && inventory.findItemById(itemID, options);
  return child && fittedChildMatches(child, assembly, stored.typeID) ? child : null;
}

export function readSmartAssemblyFittedHullBonus(assembly, state = readSmartAssemblyFittingState(assembly)) {
  const fitted = state?.modules.find(module => module.typeID === STRUCTURAL_BRACE_TYPE_ID);
  if (!fitted) return 0;
  const brace = inventory.findItemById(fitted.itemID);
  if (!fittedChildMatches(brace, assembly, STRUCTURAL_BRACE_TYPE_ID) ||
      validateAuthoredSmartAssemblyLayout(state).length > 0) return 0;
  const modifiers = buildCreationShipAttributeModifierEntries([brace])
    .filter(entry => entry.modifiedAttributeID === ATTRIBUTE_HULL_HP && entry.operation === DOGMA_ADD);
  const attributes = { [ATTRIBUTE_HULL_HP]: 0 };
  applyModifierGroups(attributes, modifiers);
  return Math.max(0, attributes[ATTRIBUTE_HULL_HP]);
}

export function readSmartAssemblyChemistryLaneEffect(assembly, options: { readOnly?: boolean } = {}) {
  if (assembly?.typeID !== MINI_PRINTER_TYPE_ID || !assemblyLayout(assembly)) return null;

  const state = readSmartAssemblyFittingState(assembly);
  const fitted = state?.modules.find(module => module.typeID === EMERGENCY_PRINTER_TYPE_ID);
  const child = fitted && inventory.findItemById(fitted.itemID, options);
  const powered = fittedChildMatches(child, assembly, EMERGENCY_PRINTER_TYPE_ID) &&
    child.moduleState?.online === true && validateAuthoredSmartAssemblyLayout(state).length === 0;
  return { assemblyID: assembly.itemID, moduleItemID: powered ? child.itemID : null };
}

function optionalInputAssemblyGrid(assembly, enabledItemID?: number, options: { readOnly?: boolean } = {}) {
  const upgrade = getOptionalInputUpgrade3712181();
  const layout = upgrade && assemblyLayout(assembly);
  if (!layout || !Object.hasOwn(layout.modules, upgrade.typeID)) return null;
  const state = readSmartAssemblyFittingState(assembly, layout);
  if (!state || !state.modules.some(module => module.typeID === upgrade.typeID)) return null;
  const modules = readRealizedSmartAssemblyFittedItems(assembly, options);
  if (modules.length !== state.modules.length) return null;
  const online = modules.filter(module => module.moduleState?.online === true || module.itemID === enabledItemID);
  const providers = online.filter(module => module.typeID === upgrade.typeID && module.chemistryVariant == null);
  if (!providers.length) return null;

  let cpuLoad = 0;
  let powerLoad = 0;
  for (const module of online) {
    const attributes = buildEffectiveItemAttributeMap(module);
    cpuLoad += Math.max(0, Number(attributes[ATTRIBUTE_MODULE_CPU_NEED]) || 0);
    powerLoad += Math.max(0, Number(attributes[ATTRIBUTE_MODULE_POWER_NEED]) || 0);
  }
  return { providers, resources: { cpuLoad, powerLoad, cpuOutput: OPTIONAL_INPUT_ASSEMBLY_CPU_TF,
    powerOutput: OPTIONAL_INPUT_ASSEMBLY_POWER_MW },
    exceedsBudget: cpuLoad > OPTIONAL_INPUT_ASSEMBLY_CPU_TF + RESOURCE_TOLERANCE ||
      powerLoad > OPTIONAL_INPUT_ASSEMBLY_POWER_MW + RESOURCE_TOLERANCE };
}

export function readLocalSmartAssemblyFittingBudget(assembly, options: { readOnly?: boolean } = {}) {
  return optionalInputAssemblyGrid(assembly, undefined, options)?.resources ?? null;
}

export function readSmartAssemblyOptionalInputModuleIDs(assembly, options: { readOnly?: boolean } = {}) {
  if (deployment.readConstructionState(assembly)?.assemblyStatus !== deployment.ASSEMBLY_STATUS_ONLINE) return [];
  if (isSmartNetworkResourceRecipient(assembly)) {
    return require("./smartAssemblyResourceSharing").readSmartNetworkResourceAllocation(assembly)?.poweredModuleIDs ?? [];
  }
  const fitted = optionalInputAssemblyGrid(assembly, undefined, options);
  return fitted && !fitted.exceedsBudget ? fitted.providers.map(module => module.itemID).sort((a, b) => a - b) : [];
}

export function resolveSmartAssemblyFittingHost(session, assemblyID: number, { requireOffline = false } = {}) {
  const characterID = resolveSessionCharacterID(session);
  const item = inventory.findItemById(assemblyID);
  const layout = assemblyLayout(item);
  if (!layout) return failure("ASSEMBLY_NOT_FOUND");
  if (!characterID || item.ownerID !== characterID) return failure("ASSEMBLY_ACCESS_DENIED");
  const construction = deployment.readConstructionState(item);
  if (construction.assemblyStatus === deployment.ASSEMBLY_STATUS_UNDER_CONSTRUCTION) {
    return failure("ASSEMBLY_UNDER_CONSTRUCTION");
  }
  if (isAssemblyRelocationSuspended(item) || !persistsAnchoredAssembly(item, construction)) {
    return failure("ASSEMBLY_NOT_ANCHORED");
  }
  if (deployment.isAssemblyActivationPending(item) || deployment.hasPendingAssemblyStateTransition(assemblyID) ||
      (requireOffline && smartAssemblyFittingUsesSui(assemblyID) && isSuiAssemblyStateAuthoritative() &&
        readSuiAssemblyStatusIntent(item)?.targetStatus === deployment.ASSEMBLY_STATUS_ONLINE)) {
    return failure("ASSEMBLY_ACTIVATING");
  }
  if (requireOffline && construction.assemblyStatus !== deployment.ASSEMBLY_STATUS_OFFLINE) {
    return failure("ASSEMBLY_NOT_OFFLINE");
  }
  if (!session?._space?.shipID) return failure("INVALID_SHIP");
  // Use the same scene, owner, active ship and surface-distance checks as assembly Industry.
  const access = require("./industryRuntime").validateFacility(session, assemblyID, {}, typeID => typeID === item.typeID);
  if (!access.success) return failure(access.errorMsg.replace(/^FACILITY_/, "ASSEMBLY_"));
  if (access.data.ship.categoryID !== 6) return failure("INVALID_SHIP");
  const state = readSmartAssemblyFittingState(item, layout);
  if (!readCompleteSmartAssemblyFittedItems(item, state)) return failure("ASSEMBLY_LAYOUT_INVALID");
  return { success: true as const, data: { item, ship: access.data.ship, state, layout, characterID, construction } };
}

function rejected(reason: string, change = null, code = "invalid_post_commit_state") {
  return { success: false as const, diagnostics: [{ code, severity: "blocker", moduleItemID: change?.itemID,
    changeOp: change?.op, params: { reason } }] };
}

function cargoVolume(item, quantity = item.singleton === 1 ? 1 : item.stacksize) {
  return inventory.getInventoryItemUnitVolume(item) * quantity;
}

function hasRoomForRemovals(ship, characterID: number, actions) {
  const netVolume = actions.reduce((total, { item, fitToCreation }) => {
    if (!fitToCreation) return total + cargoVolume(item);
    const unitVolume = cargoVolume(item, 1) / (item.chemistryVariant?.quantity ?? 1);
    return total - unitVolume;
  }, 0);
  if (netVolume <= 0) return true;
  const used = inventory.listContainerItems(null, ship.itemID, CARGO_HOLD)
    .reduce((total, item) => total + cargoVolume(item), 0);
  const capacity = require("./smartStorageUnitRuntime").getShipCargoCapacity(characterID, ship);
  return Number.isFinite(used + netVolume) && used + netVolume <= capacity + 1e-6;
}

type FittingHost = Extract<ReturnType<typeof resolveSmartAssemblyFittingHost>, { success: true }>["data"];
type ValidateFittingCommit = (host: FittingHost) => ReturnType<typeof rejected> | null;

function ownedCargoModule(itemID: number, typeID: number, characterID: number, shipID: number,
  options: { readOnly?: boolean }) {
  const source = inventory.findItemById(itemID, options);
  const variant = source?.chemistryVariant;
  return source?.categoryID === 7 && source.ownerID === characterID && source.typeID === typeID &&
    source.locationID === shipID && source.flagID === CARGO_HOLD &&
    (variant == null || Number.isSafeInteger(variant.quantity) && variant.quantity > 0);
}

function boosterPlacementChanges(layout, engineItemID: number) {
  const partID = 0;
  const graphicID = layout.template.parts[partID].type_id;
  const locators = layout.parts[graphicID].hardpoints[SMART_ASSEMBLY_MOBILITY_BOOSTER_LOCATOR_SET];
  return locators.map(({ position: [x, y, z], rotation: [rx, ry, rz, w] }, hardpointIndex) => ({
    op: "place", interiorItemID: engineItemID, partID, hardpointIndex,
    position: { x, y, z }, rotation: { x: rx, y: ry, z: rz, w },
  }));
}

export function planSmartAssemblyFittingDraft(host: FittingHost, changes, expectedRevision,
  inventoryOptions: { readOnly?: boolean } = {}) {
  const { item, ship, state, layout, characterID } = host;
  const assemblyID = item.itemID;
  if (!Number.isSafeInteger(expectedRevision) || expectedRevision !== state.revision ||
    state.revision >= Number.MAX_SAFE_INTEGER) return rejected("ASSEMBLY_LAYOUT_STALE");
  if (!Array.isArray(changes) || changes.length > DRAFT_LIMIT) return rejected("INVALID_ASSEMBLY_DRAFT");

  const draft = [];
  const transferred = new Set<number>();
  const boosters = new Map<number, Map<number, number | null>>();
  if (layout.mobility) {
    for (const point of state.hardpoints) {
      const slots = boosters.get(point.interiorItemID) ?? new Map();
      slots.set(point.hardpointIndex, point.attachedItemID ?? null);
      boosters.set(point.interiorItemID, slots);
    }
  }
  for (const change of changes) {
    if (layout.mobility && ["attach", "detach", "move_attach"].includes(change?.op)) {
      const { op, attachedItemID, interiorItemID, hardpointIndex } = change;
      if (!Number.isSafeInteger(attachedItemID) || attachedItemID <= 0 || transferred.has(attachedItemID)) {
        return rejected("INVALID_ASSEMBLY_DRAFT", change);
      }
      const target = boosters.get(interiorItemID);
      if (op !== "detach" && (!Number.isSafeInteger(interiorItemID) ||
          !Number.isSafeInteger(hardpointIndex) || target?.get(hardpointIndex) !== null)) {
        return rejected("ASSEMBLY_BOOSTER_SLOT_UNAVAILABLE", change, "invalid_placement");
      }
      if (op === "attach") {
        if (change.typeID !== SMART_ASSEMBLY_MOBILITY_THRUSTER_TYPE_ID ||
            !ownedCargoModule(attachedItemID, change.typeID, characterID, ship.itemID, inventoryOptions)) {
          return rejected("ASSEMBLY_MODULE_SOURCE_INVALID", change, "item_unavailable");
        }
        transferred.add(attachedItemID);
        target.set(hardpointIndex, attachedItemID);
        draft.push({ op, attachedItemID, interiorItemID, hardpointIndex, typeID: change.typeID,
          sourceLocationID: ship.itemID, sourceFlagID: CARGO_HOLD });
      } else {
        const fitted = findSmartAssemblyFittedModule(item, attachedItemID, inventoryOptions);
        if (fitted?.typeID !== SMART_ASSEMBLY_MOBILITY_THRUSTER_TYPE_ID) {
          return rejected("ASSEMBLY_MODULE_NOT_FITTED", change, "item_unavailable");
        }
        const source = [...boosters.values()].find(slots => [...slots.values()].includes(attachedItemID));
        if (!source) return rejected("ASSEMBLY_BOOSTER_SLOT_UNAVAILABLE", change, "invalid_placement");
        for (const [index, attached] of source) {
          if (attached === attachedItemID) source.set(index, null);
        }
        if (op === "move_attach") {
          target.set(hardpointIndex, attachedItemID);
          draft.push({ op, attachedItemID, interiorItemID, hardpointIndex });
        } else {
          transferred.add(attachedItemID);
          draft.push({ op, attachedItemID, destLocationID: ship.itemID, destFlagID: CARGO_HOLD });
        }
      }
      continue;
    }
    if (!Number.isSafeInteger(change?.itemID) || change.itemID <= 0 || !["add", "move", "remove"].includes(change.op)) {
      return rejected("INVALID_ASSEMBLY_DRAFT");
    }
    if (change.op !== "remove" && (!Number.isSafeInteger(change.partID) || !change.position || !change.rotation)) {
      return rejected("INVALID_3D_PLACEMENT", change, "invalid_placement");
    }
    if (change.op === "move") {
      draft.push(change);
      continue;
    }
    if (transferred.has(change.itemID)) return rejected("DUPLICATE_MODULE_TRANSFER", change, "duplicate_change");
    transferred.add(change.itemID);
    if (change.op === "add") {
      if (!Number.isSafeInteger(change.typeID) || !Object.hasOwn(layout.modules, change.typeID) ||
          (isSmartNetworkNodePilotProvider(item.typeID, change.typeID) && !isSmartNetworkResourcePilotEnabled()) ||
          !ownedCargoModule(change.itemID, change.typeID, characterID, ship.itemID, inventoryOptions)) {
        return rejected("ASSEMBLY_MODULE_SOURCE_INVALID", change, "item_unavailable");
      }
      draft.push({ ...change, sourceLocationID: ship.itemID, sourceFlagID: CARGO_HOLD });
      if (change.typeID === SMART_ASSEMBLY_MOBILITY_ENGINE_TYPE_ID) {
        const points = boosterPlacementChanges(layout, change.itemID);
        boosters.set(change.itemID, new Map(points.map(point => [point.hardpointIndex, null])));
        draft.push(...points);
      }
    } else {
      const fitted = findSmartAssemblyFittedModule(item, change.itemID, inventoryOptions);
      if (!fitted) {
        return rejected("ASSEMBLY_MODULE_NOT_FITTED", change, "item_unavailable");
      }
      if (fitted.typeID === SMART_ASSEMBLY_MOBILITY_THRUSTER_TYPE_ID) {
        return rejected("ASSEMBLY_BOOSTER_DETACH_REQUIRED", change);
      }
      if (fitted.typeID === SMART_ASSEMBLY_MOBILITY_ENGINE_TYPE_ID) {
        const slots = boosters.get(change.itemID);
        if (slots && [...slots.values()].some(attached => attached != null)) {
          return rejected("ASSEMBLY_BOOSTER_DETACH_REQUIRED", change);
        }
        boosters.delete(change.itemID);
      }
      if (fitted.typeID === SMART_ASSEMBLY_MOBILITY_FUEL_BAY_TYPE_ID &&
          require("./fuelTankRuntime").getShipFuelCharge(item) > EMPTY_FUEL_TOLERANCE) {
        return rejected("ASSEMBLY_MOBILITY_FUEL_LOADED", change);
      }
      if (require("./digitalChemistry3712181Hardpoints").hasChemistryHardpointAttachment(fitted)) {
        return rejected("CHEMISTRY_HARDPOINT_ATTACHED", change);
      }
      if (require("./digitalChemistry3712181Runtime").getActiveDigitalChemistryJobForFacility(item, change.itemID, inventoryOptions)) {
        return rejected("ASSEMBLY_CHEMISTRY_LANE_JOB_ACTIVE", change);
      }
      draft.push({ ...change, destLocationID: ship.itemID, destFlagID: CARGO_HOLD });
    }
  }
  const options = {
    ...inventoryOptions,
    getModule: (typeID: number) => layout.modules[typeID],
    getModuleAbilities: (typeID: number) => moduleAbilities(layout, typeID),
  };
  const staged = stageCreationChanges(state, layout.template, assemblyID, characterID, draft, options);
  if (staged.diagnostic) return { success: false as const, diagnostics: [staged.diagnostic] };
  const diagnostics = validateAuthoredSmartAssemblyLayout(staged.state);
  if (diagnostics.length) return { success: false as const, diagnostics };
  if (!inventoryOptions.readOnly && !hasRoomForRemovals(ship, characterID, staged.inventoryActions)) return rejected("CARGO_FULL");
  return { success: true as const, diagnostics: [], data: { staged, options } };
}

function commitFitting(session, assemblyID: number, changes, expectedRevision,
    expectedRelocationRevision: unknown = 0, validateBeforeCommit?: ValidateFittingCommit) {
  const target = resolveSmartAssemblyFittingHost(session, assemblyID, { requireOffline: true });
  if (target.success === false) return rejected(target.errorMsg);
  const blocked = validateBeforeCommit?.(target.data);
  if (blocked) return blocked;
  const relocationRevision = typeof expectedRelocationRevision === "bigint"
    ? Number(expectedRelocationRevision) : expectedRelocationRevision;
  if (!Number.isSafeInteger(relocationRevision) ||
      relocationRevision !== getAssemblyRelocationState(target.data.item).revision) {
    return rejected("ASSEMBLY_RELOCATION_STALE");
  }
  const plan = planSmartAssemblyFittingDraft(target.data, changes, expectedRevision);
  if (plan.success === false) return plan;
  if (!changes.length) return { success: true as const, diagnostics: [], data: { ...target.data, changes: [] } };
  const { layout, characterID } = target.data;
  const { staged, options } = plan.data;

  const requests = staged.inventoryActions.map(action => ({
    itemID: action.item.itemID,
    destinationLocationID: action.locationID,
    destinationFlagID: action.flagID,
    ...(action.fitToCreation ? { quantity: 1 } : {}),
    options: {
      allowAssemblyFittingMutation: true,
      affectsFitting: true,
      ...(action.fitToCreation ? { treatDestinationAsFitting: true, preserveMovedItemID: true } : {}),
      updateMovedItem: module => layout.modules[module.typeID].online_effect_id === CREATION_ONLINE_EFFECT_ID
        ? { ...module, moduleState: { ...module.moduleState, online: false, smartNetworkResourceClaim: undefined } }
        : module,
    },
  }));
  let committedState;
  let relocationChanged = false;
  const result = inventory.moveItemsToLocationsAndUpdateItem(requests, assemblyID, (current, transaction) => {
    const relocation = getAssemblyRelocationState(current);
    if (relocation.revision !== relocationRevision) {
      relocationChanged = true;
      return null;
    }
    const latest = readSmartAssemblyFittingState(current, layout);
    if (latest?.revision !== expectedRevision || current.ownerID !== characterID || relocation.phase !== "anchored" ||
        deployment.readConstructionState(current)?.assemblyStatus !== deployment.ASSEMBLY_STATUS_OFFLINE) return null;
    const movedIDs = new Map<number, number>(transaction.moves.map((move, index) =>
      [requests[index].itemID, move.movedItemID]));
    committedState = { ...remapCreationStateItemIDs(staged.state, movedIDs, options), revision: expectedRevision + 1 };
    return { ...current, customInfo: JSON.stringify({ ...customInfo(current), [FITTING_KEY]: committedState }) };
  }, { expectedCategoryID: 22, flush: true });
  if (!result.success) {
    return rejected(relocationChanged ? "ASSEMBLY_RELOCATION_STALE" : result.errorMsg || "ASSEMBLY_FITTING_WRITE_FAILED");
  }
  try {
    const { emitItemsChangedForSession } = require("../character/characterState");
    for (const change of result.data.changes) emitItemsChangedForSession(session, change.item, change.previousData || {});
    deployment.refreshAssemblyStatePresentation(session, result.data.item, target.data.construction);
  } catch (error) {
    log.warn(`[assembly fitting] revision ${committedState.revision} saved for ${assemblyID}, refresh failed: ${error.message}`);
  }
  return { success: true as const, diagnostics: [], data: { ...target.data, item: result.data.item,
    state: committedState, changes: result.data.changes } };
}

function readResourceBinding(assemblyID: number): ReturnType<typeof import("./networkNodeEnergyRuntime").getCreationResourceNodeBinding> {
  return require("./networkNodeEnergyRuntime").getCreationResourceNodeBinding(assemblyID);
}

function resourceAdmissionNodeIDs(assemblyID: number): number[] {
  if (!isSmartNetworkResourcePilotEnabled()) return [];
  const item = inventory.findItemById(assemblyID);
  if (item?.typeID === NETWORK_NODE_TYPE_ID) return [assemblyID];
  if (!isSmartNetworkResourceRecipient(item)) return [];
  const binding = readResourceBinding(assemblyID);
  return binding ? [binding.networkNodeID] : [];
}

export function commitSmartAssemblyFittingDraft(session, assemblyID: number, changes, expectedRevision,
    expectedRelocationRevision?: unknown, validateBeforeCommit?: ValidateFittingCommit) {
  const ownerID = resolveSessionCharacterID(session);
  if (!ownerID || inventory.findItemById(assemblyID)?.ownerID !== ownerID) return rejected("ASSEMBLY_ACCESS_DENIED");
  const commit = () => commitFitting(
    session, assemblyID, changes, expectedRevision, expectedRelocationRevision, validateBeforeCommit,
  );
  const result = runWithSmartAssemblyFittingState(assemblyID, () => {
    const nodes = resourceAdmissionNodeIDs(assemblyID);
    return nodes.length ? require("./smartAssemblyResourceSharing").runWithSmartNetworkResourceAdmission(
      nodes, commit, () => rejected("SMART_NETWORK_RESOURCE_STATE_UNAVAILABLE"),
    ) : commit();
  });
  return result instanceof Promise ? result.catch(error => rejected(error.code || "ASSEMBLY_STATE_UNAVAILABLE")) : result;
}

export function setSmartAssemblyModuleOnlineState(session, assemblyID: number, moduleItemID: number, online: boolean,
  validateBeforeCommit?: (host: FittingHost) => void) {
  const assembly = isSuiAssemblyStateAuthoritative() && inventory.findItemById(assemblyID);
  // A power request queued against one fit/binding must not be applied to its replacement.
  const queued = isSmartNetworkResourceRecipient(assembly) && {
    binding: readResourceBinding(assemblyID), revision: readSmartAssemblyFittingState(assembly)?.revision,
  };
  const result = runWithSmartAssemblyFittingState(assemblyID, () => {
    const serverTime = typeof session?._space?.simFileTime === "bigint" ? session._space.simFileTime : currentFileTime();
    const commit = () => {
      const target = resolveSmartAssemblyFittingHost(session, assemblyID);
      if (target.success === false) return target;
      validateBeforeCommit?.(target.data);
      const { item, layout, construction, characterID, state } = target.data;
      const module = findSmartAssemblyFittedModule(item, moduleItemID);
      if (!module || layout.modules[module.typeID]?.online_effect_id !== CREATION_ONLINE_EFFECT_ID) {
        return failure("MODULE_NOT_IN_CREATION");
      }
      const networkHost = isSmartNetworkResourceRecipient(item);
      const sharing: typeof import("./smartAssemblyResourceSharing") = networkHost ? require("./smartAssemblyResourceSharing") : null;
      const resourceModule = sharing?.isSmartNetworkResourceModule(module);
      const binding = resourceModule ? readResourceBinding(assemblyID) : null;
      if (resourceModule && queued && (queued.revision !== state.revision ||
          queued.binding?.identityKey !== binding?.identityKey ||
          (queued.binding?.bindingKey && queued.binding.bindingKey !== binding?.bindingKey))) {
        return failure("SMART_NETWORK_RESOURCE_STATE_UNAVAILABLE");
      }
      const claimUnchanged = !resourceModule || (online
        ? sharing.isCurrentSmartNetworkResourceClaim(module, binding) : !module.moduleState?.smartNetworkResourceClaim);
      if (module.moduleState?.online === online && claimUnchanged) {
        return { success: true as const };
      }
      const admission = online && resourceModule ? sharing.admitSmartNetworkResourceModule(item, module, binding) : null;
      if (admission?.success === false) return admission;
      const grid = online && !networkHost ? optionalInputAssemblyGrid(item, moduleItemID) : null;
      if (grid?.exceedsBudget) {
        return { ...failure("ASSEMBLY_FITTING_RESOURCE_BUDGET_EXCEEDED"), data: grid.resources };
      }
      if (!online && require("./digitalChemistry3712181Hardpoints").cycleControllerHasExecutingJob(module)) {
        return failure("CHEMISTRY_HARDPOINT_JOB_ACTIVE");
      }
      const powerOnPatch = online
        ? require("./digitalChemistry3712181EmSignature").cycleControllerModulePowerOnPatch(module) : {};
      const update = current => ({
        ...current, moduleState: { ...current.moduleState, ...powerOnPatch, online,
          smartNetworkResourceClaim: admission?.claim },
      });
      const saved = resourceModule ? inventory.updateInventoryItem(moduleItemID, update, { durable: true })
        : inventory.moveItemsToLocationsAndUpdateItem([], moduleItemID, update, { expectedCategoryID: 7, flush: true });
      if (!saved.success) return failure(saved.errorMsg || "ONLINE_STATE_FAILED");
      const notification = construction.assemblyStatus === deployment.ASSEMBLY_STATUS_ONLINE &&
        { characterID, wasOnline: module.moduleState?.online === true };
      return { success: true as const, notification };
    };
    const nodes = resourceAdmissionNodeIDs(assemblyID);
    const previousClaim = isSmartNetworkResourcePilotEnabled() && !online &&
      inventory.findItemById(moduleItemID)?.moduleState?.smartNetworkResourceClaim;
    if (previousClaim && !nodes.includes(previousClaim.nodeID)) nodes.push(previousClaim.nodeID);
    const transition: ReturnType<typeof commit> = nodes.length
      ? require("./smartAssemblyResourceSharing").runWithSmartNetworkResourceAdmission(
        nodes, commit, () => failure("SMART_NETWORK_RESOURCE_STATE_UNAVAILABLE"),
      ) : commit();
    if (transition.success === false) return transition;
    if (transition.notification) {
      const { characterID, wasOnline } = transition.notification;
      try {
        sendOnMultiEvent(session, [
          buildModuleAttributeChangeEvent(characterID, moduleItemID, ATTRIBUTE_IS_ONLINE,
            Number(online), Number(wasOnline), serverTime),
          buildGodmaShipEffectEvent(moduleItemID, characterID, assemblyID, CREATION_ONLINE_EFFECT_ID, serverTime,
            { isStart: online, shouldStart: online }),
        ], serverTime);
      } catch (error) {
        log.warn(`[assembly fitting] online state saved for ${moduleItemID}, notification failed: ${error.message}`);
      }
    }
    return { success: true as const, data: { serverTime } };
  });
  return result instanceof Promise ? result.catch(error => failure(error.code || "ASSEMBLY_STATE_UNAVAILABLE")) : result;
}
