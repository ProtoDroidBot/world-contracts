import { createHash } from "node:crypto";
import { listCreationInteriorPlacementOptions } from "./legacyCreationPlacement3712181";

const log = require("../../utils/logger");
const itemStore = require("../inventory/itemStore");
const { getDockedLocationID } = require("../structure/structureLocation");
const { normalizePositiveInteger, resolveSessionCharacterID } = require("./creationCompatibility");
const { getCreationHardpointType, getCreationModuleForTemplate, getCreationPart, getCreationTemplateForItem } = require("./creationStaticData");
const { HARDPOINT_POSITION_TOLERANCE_SQ, validateCreationLayout } = require("./creationLayoutValidation");
const creation = require("./creationRuntime");

const READ_ONLY = Object.freeze({ readOnly: true });
const OPERATIONS = ["creations", "creation_fitting", "creation_fitting_action"];
const ACTIONS = ["fit", "unfit", "module_online", "module_offline", "set_online", "set_offline"];
const ACTIVE_REQUIRED = "Board this Creation to manage its fitting and power.";
const { CARGO_HOLD } = itemStore.ITEM_FLAGS;

type Change = Record<string, unknown>;
type Placement = { id: string; label: string; changes: Change[] };

export function getCreationWebCapability() {
  const config = require("../../config");
  return config.clientCompatibilityProfile === "frontier" && Number(config.clientBuild) === 3767371
    ? { version: 1, operations: [...OPERATIONS], actions: [...ACTIONS] }
    : null;
}

function refuse(code: string, message: string): never {
  throw Object.assign(new Error(message), { code });
}

function digest(value: unknown): string {
  return createHash("sha256").update(JSON.stringify(value)).digest("hex");
}

function nameForType(typeID: number) {
  return String(itemStore.getItemMetadata(typeID)?.name || `Type ${typeID}`);
}

function selectedCharacter(session) {
  const characterID = resolveSessionCharacterID(session);
  if (!characterID) refuse("CALL_REFUSED", "Select a pilot to manage Creations.");
  return characterID;
}

function activeShipID(session) {
  return normalizePositiveInteger(session?._space?.shipID || session?.shipid || session?.shipID || session?.activeShipID);
}

function isBoarded(session, item) {
  if (activeShipID(session) !== item.itemID) return false;
  const dockID = getDockedLocationID(session);
  if (dockID) return item.locationID === dockID;
  const entity = session._space && require("../../space/runtime").getSceneForSession(session)?.getShipEntityForSession?.(session);
  return entity?.itemID === item.itemID;
}

function readShip(item, characterID: number) {
  if (!item || item.ownerID !== characterID || item.categoryID !== itemStore.SHIP_CATEGORY_ID ||
      itemStore.isPackagedCreationShipyardHull(item)) return null;
  const template = getCreationTemplateForItem(item);
  if (!template) return null;
  const state = creation.readCreationState(item);
  // Empty templates such as the capsule can be previewed without writing to storage.
  // The native draft and power operations initialize their state when first used.
  const emptyFit = !state && !template.interior_modules?.length
    ? creation.normalizeCreationState({ templateTypeID: item.typeID, poweredOff: false, modules: [] }) : null;
  return { item, template, state: state?.templateTypeID === item.typeID ? state : emptyFit, characterID };
}

type Ship = NonNullable<ReturnType<typeof readShip>>;

function readOwnedShip(session, id: number): Ship {
  const ship = readShip(itemStore.findShipItemById(id, READ_ONLY), selectedCharacter(session));
  if (!ship) refuse("CREATION_UNAVAILABLE", "This Creation is unavailable to the selected pilot.");
  return ship;
}

function fittedItems(ship: Ship) {
  const items = new Map<number, any>();
  for (const module of ship.state?.modules ?? []) {
    const row = itemStore.findItemById(module.itemID, READ_ONLY);
    if (row?.ownerID !== ship.characterID || row.locationID !== ship.item.itemID ||
        row.typeID !== module.typeID || row.flagID !== creation.CREATION_FITTING_FLAG_ID ||
        row.singleton !== 1 || row.stacksize !== 1 || items.has(row.itemID)) continue;
    items.set(row.itemID, row);
  }
  return items;
}

function revisionFor(ship: Ship, items: Map<number, any>) {
  const state = ship.state;
  return digest([ship.item.itemID, state?.poweredOff, state?.interiorPlacements, state?.hardpoints,
    state?.modules.map(({ itemID, typeID }) => [itemID, typeID, items.get(itemID)?.moduleState?.online ?? null])]);
}

function editRestriction(ship: Ship, session, items?: Map<number, any>) {
  if (!isBoarded(session, ship.item)) return ACTIVE_REQUIRED;
  if (!ship.state) return "Open this Creation in the game to initialize its fitting.";
  if (items && items.size !== ship.state.modules.length) return "This Creation’s fitted inventory could not be verified.";
  return null;
}

function summary(ship: Ship, session) {
  const { item, state } = ship;
  const editDisabledReason = editRestriction(ship, session);
  return { itemID: String(item.itemID), typeID: String(item.typeID),
    name: String(item.itemName || nameForType(item.typeID)), poweredOff: state?.poweredOff === true,
    canEdit: !editDisabledReason, editDisabledReason };
}

function stage(ship: Ship, changes: Change[]) {
  const staged = creation.stageCreationChanges(ship.state, ship.template, ship.item.itemID, ship.characterID, changes, READ_ONLY);
  return staged.diagnostic || validateCreationLayout(staged.state, ship.template)[0] || null;
}

function fitRestriction(ship: Ship) {
  const diagnostic = validateCreationLayout(ship.state, ship.template)[0];
  if (!diagnostic) return null;
  if (diagnostic.params?.reason === "CELL_OUTSIDE_PART") {
    return "A fitted module extends outside this Creation’s hull grid. Correct its placement in the game before adding modules.";
  }
  return "The current layout violates the Creation’s fitting rules. Correct it in the game before adding modules.";
}

function diagnosticMessage(diagnostic) {
  switch (diagnostic?.params?.reason ?? diagnostic?.code) {
    case "CREATION_CPU_BUDGET_EXCEEDED": return "This change exceeds the Creation’s CPU capacity.";
    case "CREATION_POWER_GRID_BUDGET_EXCEEDED": return "This change exceeds the Creation’s power grid capacity.";
    case "CREATION_FUEL_CAPACITY_EXCEEDED": return "Unload enough fuel before reducing the Creation’s fuel capacity.";
    case "CREATION_CARGO_CAPACITY_EXCEEDED": return "Free cargo space before removing this module.";
    case "CHEMISTRY_HARDPOINT_OCCUPIED": return "Remove the installed chemistry attachment first.";
    case "INDUSTRY_JOB_ACTIVE": return "Finish or stop the active production job first.";
    case "INDUSTRY_ESCROW_NOT_EMPTY": return "Empty the module’s industry inventory first.";
    case "multiplicity_below_minimum": return "This Creation requires this module to meet its layout rules.";
    default: return "The Creation’s fitting or inventory rules prevent this change.";
  }
}

function unfitChange(ship: Ship, module) {
  const attached = ship.state.hardpoints.some(point => point.attachedItemID === module.itemID);
  return { ...(attached ? { op: "detach", attachedItemID: module.itemID } : { op: "remove", itemID: module.itemID }),
    destLocationID: ship.item.itemID, destFlagID: CARGO_HOLD };
}

function unfitRestriction(ship: Ship, module) {
  if (ship.state.hardpoints.some(point => point.interiorItemID === module.itemID && point.attachedItemID)) {
    return "Unfit the attached exterior modules first.";
  }
  const diagnostic = creation.validateCreationModuleRemoval(module, { itemID: module.itemID }, READ_ONLY) ||
    stage(ship, [unfitChange(ship, module)]);
  return diagnostic ? diagnosticMessage(diagnostic) : null;
}

function partCatalog(ship: Ship) {
  return Object.entries<any>(ship.template.parts ?? {}).map(([key, reference]) => {
    const partID = Number(key);
    const typeID = Number(reference.type_id);
    const definition = getCreationPart(typeID);
    const name = String(reference.name || definition?.name || (partID === 0 ? "Main hull" : `Hull part ${partID}`));
    return { partID, typeID, definition, name };
  });
}

function coordinates([x, y, z]: number[]) { return { x, y, z }; }

function hardpointPlacements(ship: Ship, partRows: ReturnType<typeof partCatalog>, interiorItemID: number,
  hardpoints: string[]) {
  const changes: Change[] = [];
  const used = [...ship.state.hardpoints];
  for (const [hardpointIndex, hardpointType] of hardpoints.entries()) {
    const type = getCreationHardpointType(hardpointType);
    const locatorSet = type?.locator_set ?? type?.locatorSet;
    const options = partRows.flatMap(({ partID, definition }) =>
      (definition?.hardpoints?.[locatorSet] ?? []).map(locator => ({ partID, ...locator })));
    const available = options.find(({ partID, position, rotation }) => Array.isArray(position) && position.length === 3 &&
      Array.isArray(rotation) && rotation.length === 4 && !used.some(point => point.partID === partID &&
        (position[0] - point.x) ** 2 + (position[1] - point.y) ** 2 + (position[2] - point.z) ** 2 <= HARDPOINT_POSITION_TOLERANCE_SQ));
    if (!available) return null;
    const { partID, position, rotation } = available;
    used.push({ partID, ...coordinates(position) });
    changes.push({ op: "place", interiorItemID, hardpointIndex, partID, position: coordinates(position),
      rotation: { ...coordinates(rotation), w: rotation[3] } });
  }
  return changes;
}

function fittingCandidates(ship: Ship, partRows: ReturnType<typeof partCatalog>, selectedItemID?: number) {
  const sources = selectedItemID ? [itemStore.findItemById(selectedItemID, READ_ONLY)] :
    itemStore.listContainerItems(ship.characterID, ship.item.itemID, CARGO_HOLD, READ_ONLY);
  const getModule = (typeID: number) => getCreationModuleForTemplate(typeID, ship.item.typeID);
  const parts = Object.fromEntries(partRows.map(row => [row.typeID, row.definition]));
  const modules = new Map<number, number>(ship.state.modules.map(module => [module.itemID, module.typeID]));
  const gridTemplate = { parts: ship.template.parts, interior_modules: ship.state.interiorPlacements.map(point => ({
    type_id: modules.get(point.itemID), part_id: point.partID, position: [point.x, point.y, point.z],
    rotation: [point.rotation.x, point.rotation.y, point.rotation.z],
  })) };
  const gridOptions = new Map<number, ReturnType<typeof listCreationInteriorPlacementOptions>>();
  return sources.flatMap(source => {
    if (source?.ownerID !== ship.characterID || source.locationID !== ship.item.itemID || source.flagID !== CARGO_HOLD) return [];
    const { itemID, typeID } = source;
    const definition = getModule(typeID);
    const quantity = source.singleton === 1 ? 1 : source.stacksize;
    if (!definition?.placement || !Number.isSafeInteger(quantity) || quantity < 1) return [];

    const placements: Placement[] = [];
    const add = (label: string, changes: Change[]) => {
      if (!stage(ship, changes)) placements.push({ id: digest(changes), label, changes });
    };
    const custody = { sourceLocationID: ship.item.itemID, sourceFlagID: CARGO_HOLD, typeID };
    const compatible = definition.placement.compatible_hardpoints;
    if (Array.isArray(compatible)) {
      for (const point of ship.state.hardpoints) {
        const parentTypeID = modules.get(point.interiorItemID);
        const hardpointType = getModule(parentTypeID)?.placement?.hardpoints?.[point.hardpointIndex];
        if (point.attachedItemID || !compatible.includes(hardpointType)) continue;
        const partName = partRows.find(part => part.partID === point.partID)?.name ?? `Hull part ${point.partID}`;
        const position = [point.x, point.y, point.z].map(value => Number(value.toFixed(3))).join(", ");
        add(`${partName} · ${nameForType(parentTypeID)} hardpoint ${point.hardpointIndex + 1} · (${position})`, [
          { op: "attach", attachedItemID: itemID, interiorItemID: point.interiorItemID,
            hardpointIndex: point.hardpointIndex, ...custody },
        ]);
      }
    } else {
      const hardpoints = hardpointPlacements(ship, partRows, itemID, definition.placement.hardpoints ?? []);
      if (!hardpoints) return [];
      if (!gridOptions.has(typeID)) {
        gridOptions.set(typeID, listCreationInteriorPlacementOptions(gridTemplate, parts, typeID, getModule));
      }
      for (const { part_id, position, rotation } of gridOptions.get(typeID)) {
        add(`${partRows.find(part => part.partID === part_id).name} · (${position.join(", ")})`, [
          { op: "add", itemID, partID: part_id, position: coordinates(position), rotation: coordinates(rotation), ...custody },
          ...hardpoints,
        ]);
      }
    }

    return placements.length ? [{ itemID: String(itemID), typeID: String(typeID), name: nameForType(typeID), quantity, placements }] : [];
  });
}

function hasIndependentPowerSwitch(module, ship: Ship) {
  if (!module?.abilities.includes("online")) return false;
  const definition = getCreationModuleForTemplate(module.typeID, ship.item.typeID);
  return definition && !Array.isArray(definition.placement?.compatible_hardpoints);
}

function projectFitting(ship: Ship, session) {
  const rows = fittedItems(ship);
  const editDisabledReason = editRestriction(ship, session, rows);
  const fitDisabledReason = editDisabledReason || fitRestriction(ship);
  const partRows = partCatalog(ship);
  const candidates = fitDisabledReason ? [] : fittingCandidates(ship, partRows);
  const resources = ship.state && rows.size === ship.state.modules.length
    ? creation.readCreationFittedResources(ship.item, ship.characterID, ship.state, rows) : null;
  const modules = (ship.state?.modules ?? []).map(module => {
    const row = rows.get(module.itemID);
    const online = row && hasIndependentPowerSwitch(module, ship) ? creation.isCreationModuleOnline(row) : null;
    const unfitDisabledReason = editDisabledReason || unfitRestriction(ship, row);
    return { itemID: String(module.itemID), typeID: String(module.typeID), name: nameForType(module.typeID),
      online, effectiveOnline: module.abilities.includes("online") ? resources?.effectiveOnline.get(module.itemID) ?? null : null,
      canUnfit: !unfitDisabledReason, unfitDisabledReason };
  });
  return {
    creationID: String(ship.item.itemID), typeID: String(ship.item.typeID), name: String(ship.item.itemName || nameForType(ship.item.typeID)),
    poweredOff: ship.state?.poweredOff === true, revision: revisionFor(ship, rows), canEdit: !editDisabledReason,
    editDisabledReason: fitDisabledReason,
    modules, parts: partRows.map(({ partID, name }) => ({ partID, name })),
    cargoModules: candidates.map(candidate => ({ ...candidate, placements: candidate.placements.map(({ id, label }) => ({ id, label })) })),
    power: resources ? { output: resources.grid.powerOutput, draw: resources.grid.powerLoad, shortfall: resources.grid.powerShortfall } : null,
    cpu: resources?.cpu ? { output: resources.cpu.cpuOutput, draw: resources.cpu.cpuLoad, shortfall: resources.cpu.cpuShortfall } : null,
  };
}

export function readCreationWeb(session, operation: string, id: number | null) {
  if (operation === "creations") {
    const characterID = selectedCharacter(session);
    const creations = itemStore.listOwnedItems(characterID, { ...READ_ONLY, categoryID: itemStore.SHIP_CATEGORY_ID })
      .map(item => readShip(item, characterID)).filter(Boolean)
      .sort((left, right) => Number(right.item.itemID === activeShipID(session)) - Number(left.item.itemID === activeShipID(session)) ||
        left.item.itemID - right.item.itemID)
      .map(ship => summary(ship, session));
    return { creations };
  }
  if (operation === "creation_fitting" && id) return { fitting: projectFitting(readOwnedShip(session, id), session) };
  return refuse("CALL_INVALID", "Choose an owned Creation to view its fitting.");
}

function refreshPowerPresentation(session, id: number) {
  if (!session?._space) return;
  try { require("../../space/runtime").refreshShipDerivedState(session, { broadcast: true }); }
  catch (error) { log.warn(`[CreationWeb] Power update saved for ${id}, live refresh failed: ${error.message}`); }
}

export function actOnCreationWeb(session, id: number, action: string, revision: string,
  moduleItemID?: number, placementID?: string) {
  const ship = readOwnedShip(session, id);
  const rows = fittedItems(ship);
  const restricted = editRestriction(ship, session, rows);
  if (restricted) refuse("CREATION_FITTING_UNAVAILABLE", restricted);
  if (revision !== revisionFor(ship, rows)) refuse("CREATION_FITTING_CHANGED", "The Creation’s fitting changed. Refresh and try again.");

  const { item, characterID } = ship;
  const module = rows.get(moduleItemID);
  let fittedItemID: string | undefined;
  if (action === "fit" || action === "unfit") {
    let changes: Change[];
    if (action === "fit") {
      const denied = fitRestriction(ship);
      if (denied) refuse("CREATION_FITTING_UNAVAILABLE", denied);
      const [candidate] = fittingCandidates(ship, partCatalog(ship), moduleItemID);
      changes = candidate?.placements.find(placement => placement.id === placementID)?.changes;
      if (!changes) refuse("CREATION_FITTING_CHANGED", "That cargo module or fitting placement is unavailable. Refresh and try again.");
    } else {
      if (!module) refuse("CREATION_FITTING_CHANGED", "That module is no longer fitted to this Creation.");
      const denied = unfitRestriction(ship, module);
      if (denied) refuse("CREATION_FITTING_UNAVAILABLE", denied);
      changes = [unfitChange(ship, module)];
    }
    const result = creation.commitCreationDraft(item, characterID, changes, session);
    if (!result.success) refuse("CREATION_FITTING_UNAVAILABLE", diagnosticMessage(result.diagnostics[0]));
    if (action === "fit") {
      const added = result.data.state.modules.find(row => !rows.has(row.itemID));
      if (added) fittedItemID = String(added.itemID);
    }
    require("./creationService").presentCreationCommit(result, ship, session);
  } else {
    const shipSwitch = action === "set_online" || action === "set_offline";
    if (!shipSwitch && action !== "module_online" && action !== "module_offline") {
      refuse("CALL_INVALID", "Choose a supported Creation fitting action.");
    }
    if (!shipSwitch && !hasIndependentPowerSwitch(ship.state.modules.find(row => row.itemID === moduleItemID), ship)) {
      refuse("CREATION_FITTING_UNAVAILABLE", "This fitted module has no independent power switch.");
    }
    const result = shipSwitch ? creation.setCreationPowerState(item, characterID, action === "set_offline", session) :
      creation.setCreationModuleOnlineState(item, characterID, moduleItemID, action === "module_online", session);
    if (!result.success) {
      const message = result.errorMsg === "CHEMISTRY_HARDPOINT_JOB_ACTIVE" ? "Finish or stop the active chemistry job first." :
        result.errorMsg === "CREATION_MODULE_ABILITY_NOT_FOUND" ? "This fitted module has no independent power switch." :
          diagnosticMessage({ code: result.errorMsg });
      refuse("CREATION_FITTING_UNAVAILABLE", message);
    }
    refreshPowerPresentation(session, id);
  }

  try {
    return { acknowledged: true, ...(fittedItemID ? { fittedItemID } : {}), fitting: projectFitting(readOwnedShip(session, id), session) };
  } catch (error) {
    log.warn(`[CreationWeb] Fitting update saved for ${id}, projection failed: ${error.message}`);
    return refuse("REQUEST_UNCERTAIN", "The change completed, but the current fitting could not be read. Refresh the fitting.");
  }
}
