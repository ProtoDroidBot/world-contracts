"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
const path = require("path");
const config = require("../../config");
const { usesFrontier3693609WireProfile } = require("../../space/destiny/stream/frontier3693609WireProfile");
const { NATIVE_CREATION_VELOCITY_PER_THRUST, usesNativeCreationPowerModel, usesStructuredCreationLayout, } = require("./creationCompatibility");
const { getRemoteRepair3712181Data } = require("./remoteRepair3712181Static");
const { buildConvertedCreationModuleBaseEntries, isLegacyShipCreationFitting, isReflexCreationFitting, supportsLegacyShipCreationFitting, usesConvertedCreationModuleCapabilities, CREATION_WEAPON_RECEIVER_TYPE_ID, } = require("./reflexCreationCandidate");
const { isLegacyCreationTurretType } = require("./legacyCreationBoxes3712181");
const { getExotronicProcessor3712181 } = require("./exotronicProcessor3712181");
const { getOptionalInputUpgrade3712181 } = require("./optionalInputUpgrade3712181");
const log = require(path.join(__dirname, "../../utils/logger"));
const { ITEM_FLAGS, SHIP_CATEGORY_ID, applyInventoryTransactionWithAtomicRows, findItemById, getInventoryItemUnitVolume, getItemMutationVersion, grantItemsToCharacterLocation, isPackagedCreationShipyardHull, listContainerItems, moveItemToLocation, moveItemsToLocationsAndUpdateItem, removeInventoryItem, updateInventoryItem, updateShipItem, } = require(path.join(__dirname, "../inventory/itemStore"));
const { buildInventoryDogmaPrimeEntry, syncInventoryItemForSession, } = require(path.join(__dirname, "../character/characterState"));
const { getCapsuleCreation3712181, getCreationModule, getCreationModuleForTemplate, getCreationTemplateForItem, } = require(path.join(__dirname, "./creationStaticData"));
const { isInteriorCreationModule, validateCreationLayout, } = require(path.join(__dirname, "./creationLayoutValidation"));
const { applyModifierGroups, appendDirectModifierEntries, buildEffectiveItemAttributeMap, buildShipResourceState, getAttributeIDByNames, getEffectiveModuleResourceLoad, getPassiveModifierEffectRecords, getModuleChargeGroupIDs, getTypeDogmaEffects, } = require(path.join(__dirname, "../fitting/liveFittingState"));
const { buildGodmaShipEffectEvent, buildModuleAttributeChangeEvent, sendOnMultiEvent, } = require(path.join(__dirname, "../_shared/godmaMultiEvent"));
const { currentFileTime, } = require(path.join(__dirname, "../_shared/serviceHelpers"));
const { ABILITY_RELOAD, ABILITY_UNLOAD, getModuleBehaviorName, getRegisteredBehaviorAbilities, getRegisteredTypeAbilities, resolveCreationAbilityHandler, } = require(path.join(__dirname, "./creationAbilityRuntime"));
const { ATTRIBUTE_FUEL_CAPACITY, ATTRIBUTE_WARP_FUEL_RATE, getFuelEfficiency, getShipFuelCharge, getShipFuelQueue, normalizeFuelQueue, partitionFuelQueueByReserveCapacity, resolveCreationReserveFuelCapacity, resolveShipFuelTank, trimFuelQueueToQuantity, } = require(path.join(__dirname, "./fuelTankRuntime"));
const CREATION_STATE_KEY = "evejsFrontierCreation";
const CREATION_STATE_VERSION = 1;
const CREATION_FITTING_FLAG_ID = ITEM_FLAGS.CREATION_FITTING;
const HIDDEN_CREATION_MODULE_FLAG_ID = CREATION_FITTING_FLAG_ID;
const CREATION_ONLINE_EFFECT_ID = 16;
const ATTRIBUTE_IS_ONLINE = getAttributeIDByNames("isOnline") || 2;
const ATTRIBUTE_CPU_OUTPUT = getAttributeIDByNames("cpuOutput") || 48;
const ATTRIBUTE_CPU_LOAD = getAttributeIDByNames("cpuLoad") || 49;
const CPU_BUDGET_TOLERANCE = 1e-6;
const CREATION_CPU_BUDGET_EXCEEDED = "CREATION_CPU_BUDGET_EXCEEDED";
const ATTRIBUTE_POWER_OUTPUT = 11;
const ATTRIBUTE_POWER_LOAD = 15;
const ATTRIBUTE_CHARGE = 18;
const ATTRIBUTE_MODULE_POWER_NEED = 30;
const ATTRIBUTE_CARGO_CAPACITY = 38;
const ATTRIBUTE_RECHARGE_RATE = 55;
const ATTRIBUTE_WARP_SPEED_MULTIPLIER = 600;
const ATTRIBUTE_BASE_WARP_SPEED = 1281;
const EFFECT_WARP_FUEL_RATE = 12917;
const EFFECT_POWER_OUTPUT_ADD_ONLINE = 3782;
const EFFECT_PROCESS_POWER_ADD_ONLINE = 12326;
const CREATION_FRICTION_CONSTANT = 1.0e-6;
const ATTRIBUTE_MAX_VELOCITY = getAttributeIDByNames("maxVelocity") || 37;
const ATTRIBUTE_AGILITY = getAttributeIDByNames("agility") || 70;
// Attribute 567 also has the display name "Thrust" but is the legacy
// speedBoostFactor. Frontier CreationDogmaItem explicitly uses attribute 6250.
const ATTRIBUTE_THRUST = 6250;
const ATTRIBUTE_PASSIVE_SCAN_GRAV_RESOLUTION = 6168;
const ATTRIBUTE_PASSIVE_SCAN_EM_RESOLUTION = 6171;
const DEFAULT_PASSIVE_SCAN_RESOLUTION = 10;
const DOGMA_OP_PRE_ASSIGNMENT = -1;
const DOGMA_OP_MOD_ADD = 2;
const DOGMA_OP_POST_ASSIGNMENT = 7;
const TYPE_FUEL_BLISTER = 96013;
const TYPE_BLACKSTART_CELL = 96055;
const ATTRIBUTE_RESERVE_FUEL_CHARGE = 6342;
const ATTRIBUTE_CAPACITOR_CAPACITY = getAttributeIDByNames("capacitorCapacity") || 482;
const EFFECT_CAPACITOR_CAPACITY_ADD_ONLINE = 3811;
const EFFECT_CAPACITOR_CAPACITY_ADD_PASSIVE = 12921;
const EFFECT_CAPACITOR_BATTERY_ONLINE = 12922;
const creationStateChangeListeners = new Set();
function subscribeCreationStateChanges(listener) {
    if (typeof listener !== "function") {
        return () => false;
    }
    creationStateChangeListeners.add(listener);
    return () => creationStateChangeListeners.delete(listener);
}
function notifyCreationStateChanged(event = {}) {
    for (const listener of [...creationStateChangeListeners]) {
        try {
            listener(event);
        }
        catch (error) {
            // The state mutation is already durable. Observers are reconciliation
            // helpers and must never turn it into a retryable client mutation.
            log.warn(`[creation] state listener failed reason=${String(event.reason || "unknown")}: ` +
                `${error?.message || error}`);
        }
    }
}
function toInt(value, fallback = 0) {
    const numeric = Number(value);
    return Number.isFinite(numeric) ? Math.trunc(numeric) : fallback;
}
function toPositiveIntOr(value, fallback) {
    const numeric = toInt(value, 0);
    return numeric > 0 ? numeric : fallback;
}
function toFiniteNumber(value, fallback = 0) {
    const numeric = Number(value);
    return Number.isFinite(numeric) ? numeric : fallback;
}
function cloneValue(value) {
    return value === undefined ? undefined : JSON.parse(JSON.stringify(value));
}
function parseCustomInfo(customInfo) {
    const text = String(customInfo || "").trim();
    if (!text) {
        return {};
    }
    try {
        const parsed = JSON.parse(text);
        return parsed && typeof parsed === "object" && !Array.isArray(parsed)
            ? parsed
            : {};
    }
    catch (_) {
        return { legacyCustomInfo: text };
    }
}
function normalizeRotation(value, dimensions) {
    const source = value && typeof value === "object" ? value : {};
    const normalized = {
        x: toFiniteNumber(source.x, 0),
        y: toFiniteNumber(source.y, 0),
        z: toFiniteNumber(source.z, 0),
    };
    if (dimensions === 4) {
        normalized.w = toFiniteNumber(source.w, 1);
    }
    return normalized;
}
function getCreationModuleAbilities(typeID, options = {}) {
    const numericTypeID = toInt(typeID, 0);
    if (numericTypeID <= 0) {
        return [];
    }
    const resolveEffects = typeof options.getTypeDogmaEffects === "function"
        ? options.getTypeDogmaEffects
        : getTypeDogmaEffects;
    const abilities = [];
    if (resolveEffects(numericTypeID).has(CREATION_ONLINE_EFFECT_ID)) {
        abilities.push("online", "offline");
    }
    // Behavior abilities are advertised only when a server handler is
    // registered for them (see creationAbilityRuntime): the client hard-gates
    // activate_ability on this list, so advertising an unimplemented ability
    // would surface broken buttons instead of a clean rejection.
    const resolveBehaviorAbilities = typeof options.getRegisteredBehaviorAbilities === "function"
        ? options.getRegisteredBehaviorAbilities
        : getRegisteredBehaviorAbilities;
    const resolveBehaviorName = typeof options.getModuleBehaviorName === "function"
        ? options.getModuleBehaviorName
        : getModuleBehaviorName;
    for (const ability of resolveBehaviorAbilities(resolveBehaviorName(numericTypeID))) {
        if (!abilities.includes(ability)) {
            abilities.push(ability);
        }
    }
    const resolveTypeAbilities = typeof options.getRegisteredTypeAbilities === "function"
        ? options.getRegisteredTypeAbilities
        : getRegisteredTypeAbilities;
    for (const ability of resolveTypeAbilities(numericTypeID)) {
        if (!abilities.includes(ability)) {
            abilities.push(ability);
        }
    }
    const resolveChargeGroups = typeof options.getModuleChargeGroupIDs === "function"
        ? options.getModuleChargeGroupIDs
        : getModuleChargeGroupIDs;
    const resolveAbilityHandler = typeof options.resolveCreationAbilityHandler === "function"
        ? options.resolveCreationAbilityHandler
        : resolveCreationAbilityHandler;
    const chargeGroups = resolveChargeGroups(numericTypeID);
    if (chargeGroups && Number(chargeGroups.size) > 0) {
        const behaviorName = resolveBehaviorName(numericTypeID);
        for (const ability of [ABILITY_RELOAD, ABILITY_UNLOAD]) {
            if (!abilities.includes(ability) &&
                resolveAbilityHandler(behaviorName, ability, numericTypeID)) {
                abilities.push(ability);
            }
        }
    }
    return abilities;
}
function buildCreationShipAttributeModifierEntries(moduleItems, options = {}) {
    const resolveAttributes = typeof options.buildEffectiveItemAttributeMap === "function"
        ? options.buildEffectiveItemAttributeMap
        : buildEffectiveItemAttributeMap;
    const resolvePassiveEffects = typeof options.getPassiveModifierEffectRecords === "function"
        ? options.getPassiveModifierEffectRecords
        : getPassiveModifierEffectRecords;
    const appendModifiers = typeof options.appendDirectModifierEntries === "function"
        ? options.appendDirectModifierEntries
        : appendDirectModifierEntries;
    const resolveEffects = typeof options.getTypeDogmaEffects === "function"
        ? options.getTypeDogmaEffects
        : getTypeDogmaEffects;
    const modifierEntries = [];
    const seenItemIDs = new Set();
    for (const item of Array.isArray(moduleItems) ? moduleItems : []) {
        const itemID = toInt(item && item.itemID, 0);
        const typeID = toInt(item && item.typeID, 0);
        if (itemID <= 0 || typeID <= 0 || seenItemIDs.has(itemID)) {
            continue;
        }
        seenItemIDs.add(itemID);
        // Modules with Dogma's online effect are power-controlled Creation
        // modules. None of their ship modifiers (including effects authored as
        // "passive", such as capacitor capacity) may remain applied while the
        // module or the whole Creation is powered off. Modules without effect 16
        // are genuinely passive parts (Fuel Bays are the important example) and
        // continue contributing without an online/offline action.
        if (resolveEffects(typeID).has(CREATION_ONLINE_EFFECT_ID) &&
            !isCreationModuleOnline(item, { getTypeDogmaEffects: resolveEffects })) {
            continue;
        }
        appendModifiers(modifierEntries, resolveAttributes(item), resolvePassiveEffects(typeID), "frontierCreationModule");
    }
    return modifierEntries;
}
function buildCreationIntrinsicShipAttributeModifierEntries(shipItem, moduleItems, options = {}) {
    const resolveAttributes = typeof options.buildEffectiveItemAttributeMap === "function"
        ? options.buildEffectiveItemAttributeMap
        : buildEffectiveItemAttributeMap;
    const applyModifiers = typeof options.applyModifierGroups === "function"
        ? options.applyModifierGroups
        : applyModifierGroups;
    const moduleModifierEntries = Array.isArray(options.moduleModifierEntries)
        ? options.moduleModifierEntries
        : buildCreationShipAttributeModifierEntries(moduleItems, options);
    const attributes = resolveAttributes(shipItem);
    const intrinsicEntries = buildConvertedCreationModuleBaseEntries(shipItem);
    const moduleProvidedCapabilities = intrinsicEntries.length > 0;
    const authoredWarpSpeed = toFiniteNumber(attributes?.[ATTRIBUTE_WARP_SPEED_MULTIPLIER], 0);
    const authoredBaseWarpSpeed = toFiniteNumber(attributes?.[ATTRIBUTE_BASE_WARP_SPEED], 1);
    if (moduleProvidedCapabilities)
        applyModifiers(attributes, intrinsicEntries);
    // Frontier defines both passive-scan resolution attributes with a Dogma
    // default of 10. Creation hull rows use 0/absence to mean "no sensor", so
    // their first online sensor multiplier otherwise multiplies zero (Gravity)
    // or the generic modifier fallback of one (Ion). Seed the authored default
    // only when an online Creation module actually modifies that channel.
    for (const attributeID of [
        ATTRIBUTE_PASSIVE_SCAN_GRAV_RESOLUTION,
        ATTRIBUTE_PASSIVE_SCAN_EM_RESOLUTION,
    ]) {
        if (toFiniteNumber(attributes && attributes[attributeID], 0) <= 0 &&
            moduleModifierEntries.some((entry) => toInt(entry && entry.modifiedAttributeID, 0) === attributeID)) {
            intrinsicEntries.push({
                modifiedAttributeID: attributeID,
                operation: DOGMA_OP_PRE_ASSIGNMENT,
                value: DEFAULT_PASSIVE_SCAN_RESOLUTION,
                stackingPenalized: false,
            });
        }
    }
    // Escape propulsion comes from the capsule hull, independent of its small fitting compartment.
    if (getCapsuleCreation3712181(shipItem?.typeID))
        return intrinsicEntries;
    const baseMaxVelocity = toFiniteNumber(attributes && attributes[ATTRIBUTE_MAX_VELOCITY], 0);
    const usesNativeThrustCap = usesNativeCreationPowerModel();
    if (usesNativeThrustCap && !Object.prototype.hasOwnProperty.call(attributes, ATTRIBUTE_THRUST)) {
        // Native6250 defaults to zero. A missing value must not use the generic
        // multiplier fallback of one when only an engine (without thrust) is on.
        attributes[ATTRIBUTE_THRUST] = 0;
        intrinsicEntries.push({ modifiedAttributeID: ATTRIBUTE_THRUST,
            operation: DOGMA_OP_PRE_ASSIGNMENT, value: 0, stackingPenalized: false });
    }
    applyModifiers(attributes, moduleModifierEntries);
    if (moduleProvidedCapabilities) {
        const grid = options.modulePowerGrid ?? sumCreationModulePowerGrid(moduleItems);
        const propulsionOnline = moduleItems.some(module => module.moduleState?.online === true &&
            getTypeDogmaEffects(module.typeID).has(EFFECT_WARP_FUEL_RATE) &&
            toFiniteNumber(resolveAttributes(module)?.[ATTRIBUTE_WARP_FUEL_RATE]) < 0);
        if (!propulsionOnline || grid.powerOutput <= 0 || grid.powerShortfall > CPU_BUDGET_TOLERANCE) {
            return [...intrinsicEntries,
                ...[ATTRIBUTE_THRUST, ATTRIBUTE_MAX_VELOCITY, ATTRIBUTE_WARP_SPEED_MULTIPLIER, ATTRIBUTE_BASE_WARP_SPEED]
                    .map(modifiedAttributeID => ({ modifiedAttributeID, operation: DOGMA_OP_POST_ASSIGNMENT,
                    value: 0, stackingPenalized: false })),
            ];
        }
        // The built-in warp drive unlocks the hull's authored speed.
        intrinsicEntries.push({ modifiedAttributeID: ATTRIBUTE_WARP_SPEED_MULTIPLIER, operation: DOGMA_OP_POST_ASSIGNMENT,
            value: authoredWarpSpeed, stackingPenalized: false }, { modifiedAttributeID: ATTRIBUTE_BASE_WARP_SPEED, operation: DOGMA_OP_POST_ASSIGNMENT,
            value: authoredBaseWarpSpeed, stackingPenalized: false });
    }
    const thrust = Math.max(0, toFiniteNumber(attributes && attributes[ATTRIBUTE_THRUST], 0));
    if (usesNativeThrustCap) {
        // Both native CreationDogmaItem implementations add effective thrust,
        // then multiply the velocity cap by 2e-7 independently of agility.
        return [...intrinsicEntries,
            { modifiedAttributeID: ATTRIBUTE_MAX_VELOCITY, operation: DOGMA_OP_MOD_ADD,
                value: thrust, stackingPenalized: false },
            { modifiedAttributeID: ATTRIBUTE_MAX_VELOCITY, operation: 4,
                value: NATIVE_CREATION_VELOCITY_PER_THRUST, stackingPenalized: false },
        ];
    }
    const agility = Math.max(0, toFiniteNumber(attributes && attributes[ATTRIBUTE_AGILITY], 0));
    const maxVelocity = (baseMaxVelocity + thrust) * CREATION_FRICTION_CONSTANT * agility;
    const additiveVelocity = maxVelocity - baseMaxVelocity;
    if (!Number.isFinite(additiveVelocity) || Math.abs(additiveVelocity) < 1.0e-9) {
        return intrinsicEntries;
    }
    // CreationDogmaItem derives subwarp velocity from thrust rather than using
    // the hull's attribute 37 directly: (base + thrust) * 1e-6 * agility.
    // Collapse that client-authored dependency into one additive Dogma entry so
    // normal skill/environment modifiers still run afterward in global order.
    return [...intrinsicEntries, {
            modifiedAttributeID: ATTRIBUTE_MAX_VELOCITY,
            operation: DOGMA_OP_MOD_ADD,
            value: Math.round(additiveVelocity * 1.0e6) / 1.0e6,
            stackingPenalized: false,
        }];
}
function isCreationModuleOnline(item, options = {}) {
    const typeID = toInt(item && item.typeID, 0);
    const resolveEffects = typeof options.getTypeDogmaEffects === "function"
        ? options.getTypeDogmaEffects
        : getTypeDogmaEffects;
    if (typeID <= 0 ||
        !resolveEffects(typeID).has(CREATION_ONLINE_EFFECT_ID)) {
        return false;
    }
    const moduleState = item && item.moduleState;
    if (moduleState &&
        typeof moduleState === "object" &&
        Object.prototype.hasOwnProperty.call(moduleState, "online")) {
        return moduleState.online === true;
    }
    return true;
}
function normalizeCreationState(value, options = {}) {
    if (!value || typeof value !== "object" || Array.isArray(value)) {
        return null;
    }
    const templateTypeID = toInt(value.templateTypeID, 0);
    if (templateTypeID <= 0) {
        return null;
    }
    const structured = usesStructuredCreationLayout();
    const normalizePartID = raw => structured
        ? (raw !== null && raw !== undefined && Number.isSafeInteger(Number(raw)) && Number(raw) >= 0 ? Number(raw) : -1)
        : toInt(raw, 0);
    const resolveModuleAbilities = typeof options.getModuleAbilities === "function"
        ? options.getModuleAbilities
        : (typeID) => getCreationModuleAbilities(typeID, options);
    const modules = (Array.isArray(value.modules) ? value.modules : [])
        .map((module) => {
        const typeID = toInt(module && module.typeID, 0);
        return {
            itemID: toInt(module && module.itemID, 0),
            typeID,
            abilities: resolveModuleAbilities(typeID),
        };
    })
        .filter((module) => module.itemID > 0 && module.typeID > 0);
    const interiorPlacements = (Array.isArray(value.interiorPlacements) ? value.interiorPlacements : [])
        .map((placement) => ({
        itemID: toInt(placement && placement.itemID, 0),
        partID: normalizePartID(placement && placement.partID),
        x: toFiniteNumber(placement && placement.x, 0),
        y: toFiniteNumber(placement && placement.y, 0),
        z: toFiniteNumber(placement && placement.z, 0),
        rotation: normalizeRotation(placement && placement.rotation, 3),
    }))
        .filter((placement) => placement.itemID > 0 && placement.partID >= (structured ? 0 : 1));
    const hardpoints = (Array.isArray(value.hardpoints) ? value.hardpoints : [])
        .map((hardpoint) => ({
        interiorItemID: toInt(hardpoint && hardpoint.interiorItemID, 0),
        hardpointIndex: Math.max(0, toInt(hardpoint && hardpoint.hardpointIndex, 0)),
        creationID: toInt(hardpoint && hardpoint.creationID, 0),
        partID: normalizePartID(hardpoint && hardpoint.partID),
        x: toFiniteNumber(hardpoint && hardpoint.x, 0),
        y: toFiniteNumber(hardpoint && hardpoint.y, 0),
        z: toFiniteNumber(hardpoint && hardpoint.z, 0),
        rotation: normalizeRotation(hardpoint && hardpoint.rotation, 4),
        attachedItemID: hardpoint && hardpoint.attachedItemID != null
            ? toInt(hardpoint.attachedItemID, 0) || null
            : null,
    }))
        .filter((hardpoint) => hardpoint.interiorItemID > 0 && hardpoint.partID >= (structured ? 0 : 1));
    return {
        version: CREATION_STATE_VERSION,
        templateTypeID,
        poweredOff: value.poweredOff === true,
        modules,
        interiorPlacements,
        hardpoints,
    };
}
function readCreationState(item) {
    return normalizeCreationState(parseCustomInfo(item && item.customInfo)[CREATION_STATE_KEY]);
}
function filterCreationModuleInventoryItems(item, inventoryItems = []) {
    const items = Array.isArray(inventoryItems) ? inventoryItems : [];
    const state = readCreationState(item);
    if (!state || !Array.isArray(state.modules)) {
        return items;
    }
    const activeModuleItemIDs = new Set(state.modules
        .map((module) => toInt(module && module.itemID, 0))
        .filter((itemID) => itemID > 0));
    if (activeModuleItemIDs.size === 0) {
        return items;
    }
    return items.filter((inventoryItem) => (toInt(inventoryItem && inventoryItem.flagID, 0) !== CREATION_FITTING_FLAG_ID ||
        activeModuleItemIDs.has(toInt(inventoryItem && inventoryItem.itemID, 0))));
}
function customInfoWithCreationState(item, state) {
    const info = parseCustomInfo(item && item.customInfo);
    const normalized = normalizeCreationState(state);
    if (info[CREATION_STATE_KEY]?.poweredOff === true && normalized && !normalized.poweredOff) {
        require("./digitalChemistry3712181EmSignature").recordCycleControllerHostPowerOn(info);
    }
    info[CREATION_STATE_KEY] = normalized;
    return JSON.stringify(info);
}
function vector(values, dimensions, fallbackLast = 0) {
    const source = Array.isArray(values) ? values : [];
    return Array.from({ length: dimensions }, (_, index) => toFiniteNumber(source[index], index === dimensions - 1 ? fallbackLast : 0));
}
function buildCreationSeedPlan(template) {
    const plan = [];
    const interiors = Array.isArray(template && template.interior_modules)
        ? template.interior_modules
        : [];
    interiors.forEach((interior, interiorIndex) => {
        plan.push({
            kind: "interior",
            interiorIndex,
            typeID: toInt(interior && interior.type_id, 0),
        });
        (Array.isArray(interior && interior.hardpoints) ? interior.hardpoints : [])
            .forEach((hardpoint, hardpointIndex) => {
            const exteriorTypeID = toInt(hardpoint && hardpoint.exterior_type_id, 0);
            if (exteriorTypeID > 0) {
                plan.push({
                    kind: "exterior",
                    interiorIndex,
                    hardpointIndex,
                    typeID: exteriorTypeID,
                });
            }
        });
    });
    return plan.filter((entry) => entry.typeID > 0);
}
/** Pure grant descriptions for the authored template; inventory assigns IDs. */
function buildCreationSeedGrants(template) {
    const inheritsExteriorPower = usesNativeCreationPowerModel();
    return buildCreationSeedPlan(template).map(entry => ({
        itemType: entry.typeID,
        quantity: 1,
        options: {
            individualItems: true,
            singleton: 1,
            ...(getTypeDogmaEffects(entry.typeID).has(CREATION_ONLINE_EFFECT_ID)
                ? { moduleState: { online: entry.kind === "exterior" && inheritsExteriorPower } } : {}),
        },
    }));
}
function buildSeededCreationState(template, creationID, plan, createdItems) {
    const interiors = Array.isArray(template && template.interior_modules)
        ? template.interior_modules
        : [];
    const itemForPlan = new Map();
    plan.forEach((entry, index) => itemForPlan.set(entry, createdItems[index] || null));
    const interiorItems = new Map();
    const exteriorItems = new Map();
    plan.forEach((entry) => {
        const item = itemForPlan.get(entry);
        if (!item) {
            return;
        }
        if (entry.kind === "interior") {
            interiorItems.set(entry.interiorIndex, item);
        }
        else {
            exteriorItems.set(`${entry.interiorIndex}:${entry.hardpointIndex}`, item);
        }
    });
    const modules = createdItems.map((item) => ({
        itemID: toInt(item && item.itemID, 0),
        typeID: toInt(item && item.typeID, 0),
        abilities: getCreationModuleAbilities(item && item.typeID),
    })).filter((module) => module.itemID > 0 && module.typeID > 0);
    const interiorPlacements = [];
    const hardpoints = [];
    interiors.forEach((interior, interiorIndex) => {
        const interiorItem = interiorItems.get(interiorIndex);
        if (!interiorItem) {
            return;
        }
        const position = vector(interior.position, 3);
        const rotation = vector(interior.rotation, 3);
        interiorPlacements.push({
            itemID: interiorItem.itemID,
            partID: toInt(interior.part_id, 0),
            x: position[0],
            y: position[1],
            z: position[2],
            rotation: { x: rotation[0], y: rotation[1], z: rotation[2] },
        });
        (Array.isArray(interior.hardpoints) ? interior.hardpoints : [])
            .forEach((hardpoint, hardpointIndex) => {
            const hardpointPosition = vector(hardpoint.position, 3);
            const hardpointRotation = vector(hardpoint.rotation, 4, 1);
            const attached = exteriorItems.get(`${interiorIndex}:${hardpointIndex}`);
            hardpoints.push({
                interiorItemID: interiorItem.itemID,
                hardpointIndex,
                creationID,
                partID: toInt(hardpoint.part_id, 0),
                x: hardpointPosition[0],
                y: hardpointPosition[1],
                z: hardpointPosition[2],
                rotation: {
                    x: hardpointRotation[0],
                    y: hardpointRotation[1],
                    z: hardpointRotation[2],
                    w: hardpointRotation[3],
                },
                attachedItemID: attached ? attached.itemID : null,
            });
        });
    });
    return normalizeCreationState({
        version: CREATION_STATE_VERSION,
        templateTypeID: toInt(template && (template.typeID ?? template._key), 0),
        poweredOff: false,
        modules,
        interiorPlacements,
        hardpoints,
    });
}
function reconcileCreationModuleFittingFlags(item, characterID, state) {
    const shipID = toInt(item && item.itemID, 0);
    const ownerID = toInt(characterID, 0);
    const reversals = [];
    const changes = [];
    for (const module of state.modules) {
        const source = findItemById(module.itemID);
        if (!source ||
            toInt(source.ownerID, 0) !== ownerID ||
            toInt(source.locationID, 0) !== shipID ||
            toInt(source.typeID, 0) !== module.typeID) {
            continue;
        }
        if (toInt(source.flagID, 0) === CREATION_FITTING_FLAG_ID &&
            toInt(source.singleton, 0) === 1 &&
            toInt(source.stacksize, 1) === 1) {
            continue;
        }
        const result = moveCreationModuleToFitting(source, shipID);
        if (!result.success) {
            rollbackInventoryActions(reversals);
            return result;
        }
        reversals.push(buildInventoryMoveReversal(source, result));
        changes.push(...(result.data.changes || []));
    }
    return { success: true, data: { changes } };
}
function ensureCreationState(item, characterID) {
    const canonicalItem = findItemById(toInt(item && item.itemID, 0)) || item;
    const ownerID = toInt(characterID, 0);
    if (!canonicalItem ||
        ownerID <= 0 ||
        toInt(canonicalItem.ownerID, 0) !== ownerID) {
        return { success: false, errorMsg: "CREATION_ITEM_NOT_OWNED" };
    }
    if (isPackagedCreationShipyardHull(canonicalItem)) {
        return { success: false, errorMsg: "CREATION_SHIP_NOT_ASSEMBLED" };
    }
    const template = getCreationTemplateForItem(canonicalItem);
    if (!template) {
        return { success: false, errorMsg: "CREATION_TEMPLATE_NOT_FOUND" };
    }
    const existing = readCreationState(canonicalItem);
    if (existing &&
        existing.templateTypeID === toInt(canonicalItem.typeID, 0)) {
        const reconciliation = reconcileCreationModuleFittingFlags(canonicalItem, characterID, existing);
        if (!reconciliation.success) {
            return reconciliation;
        }
        const exteriorRepair = restoreAttachedExteriorOnlineState(canonicalItem, characterID, existing);
        if (!exteriorRepair.success) {
            return exteriorRepair;
        }
        return {
            success: true,
            data: {
                item: canonicalItem,
                state: existing,
                template,
                seeded: false,
                moduleFittingChanges: reconciliation.data.changes,
            },
        };
    }
    // Activation supplies the stock inventory and committed layout together.
    if (isLegacyShipCreationFitting(canonicalItem)) {
        return { success: false, errorMsg: "CREATION_STATE_UNAVAILABLE" };
    }
    const plan = buildCreationSeedPlan(template);
    // Only effect-16 components have a manual online action. Passive parts keep
    // their authored behavior, while power-controlled template parts start off.
    const grantResult = grantItemsToCharacterLocation(characterID, canonicalItem.itemID, HIDDEN_CREATION_MODULE_FLAG_ID, buildCreationSeedGrants(template));
    if (!grantResult.success) {
        return grantResult;
    }
    const createdItems = grantResult.data.items || [];
    if (createdItems.length !== plan.length) {
        for (const createdItem of createdItems) {
            removeInventoryItem(createdItem.itemID, { removeContents: true });
        }
        return { success: false, errorMsg: "CREATION_MODULE_SEED_INCOMPLETE" };
    }
    const state = buildSeededCreationState(template, canonicalItem.itemID, plan, createdItems);
    const updateResult = updateShipItem(canonicalItem.itemID, (currentItem) => ({
        ...currentItem,
        customInfo: customInfoWithCreationState(currentItem, state),
    }));
    if (!updateResult.success) {
        for (const createdItem of createdItems) {
            removeInventoryItem(createdItem.itemID, { removeContents: true });
        }
        return updateResult;
    }
    return {
        success: true,
        data: {
            item: updateResult.data,
            state,
            template,
            seeded: true,
            createdItems,
        },
    };
}
function is3712181RemoteRepairer(typeID) {
    return toInt(typeID, 0) === getRemoteRepair3712181Data()?.typeID;
}
function isExteriorCreationModule(typeID, templateTypeID) {
    return Array.isArray(getCreationModuleForTemplate(typeID, templateTypeID)?.placement?.compatible_hardpoints);
}
function getAttachedExteriorParents(item, characterID, state, getItem = findItemById) {
    const parents = new Map();
    if (!usesNativeCreationPowerModel())
        return parents;
    const shipID = toInt(item?.itemID, 0), ownerID = toInt(characterID, 0);
    const modules = new Map((state?.modules || []).map(module => [module.itemID, module]));
    const candidates = new Map();
    const providerSlots = new Map();
    const interiorIDs = new Set((state?.interiorPlacements || []).map(row => row.itemID));
    for (const point of state?.hardpoints || []) {
        const slotKey = `${point.interiorItemID}:${point.hardpointIndex}`;
        providerSlots.set(slotKey, (providerSlots.get(slotKey) || 0) + 1);
        const childID = toInt(point.attachedItemID, 0);
        if (childID <= 0)
            continue;
        const rows = candidates.get(childID) || [];
        rows.push(point);
        candidates.set(childID, rows);
    }
    const ownedFitted = (id, declaration) => {
        const row = declaration && getItem(id);
        return row && toInt(row.ownerID, 0) === ownerID && toInt(row.locationID, 0) === shipID &&
            toInt(row.flagID, 0) === CREATION_FITTING_FLAG_ID &&
            toInt(row.typeID, 0) === toInt(declaration.typeID, 0) ? row : null;
    };
    for (const [childID, points] of candidates) {
        if (points.length !== 1)
            continue;
        const point = points[0], parentID = toInt(point.interiorItemID, 0);
        if (parentID === childID || interiorIDs.has(childID) ||
            providerSlots.get(`${parentID}:${point.hardpointIndex}`) !== 1 ||
            toInt(point.creationID, 0) !== shipID ||
            (state.interiorPlacements || []).filter(row => row.itemID === parentID).length !== 1)
            continue;
        const child = ownedFitted(childID, modules.get(childID));
        const parent = ownedFitted(parentID, modules.get(parentID));
        if (!child || !parent)
            continue;
        const childPlacement = getCreationModuleForTemplate(child.typeID, state.templateTypeID)?.placement;
        const parentDefinition = getCreationModule(parent.typeID);
        const parentPlacement = parentDefinition?.placement;
        const slot = Number.isSafeInteger(point.hardpointIndex) && point.hardpointIndex >= 0
            ? parentPlacement?.hardpoints?.[point.hardpointIndex] : null;
        if (!slot || !isInteriorCreationModule(parentDefinition) || Array.isArray(parentPlacement?.compatible_hardpoints) ||
            !Array.isArray(childPlacement?.compatible_hardpoints) ||
            !childPlacement.compatible_hardpoints.includes(slot))
            continue;
        parents.set(childID, parent);
    }
    return parents;
}
function resolveMountedLegacyCreationTurret(item, characterID, state, moduleItemID) {
    if (!supportsLegacyShipCreationFitting() || !isLegacyShipCreationFitting(item) ||
        item.ownerID !== characterID || state?.templateTypeID !== item.typeID)
        return null;
    const turret = findItemById(moduleItemID);
    if (!turret || turret.singleton !== 1 || !isLegacyCreationTurretType(turret.typeID))
        return null;
    const receiver = getAttachedExteriorParents(item, characterID, state).get(moduleItemID);
    return receiver?.typeID === CREATION_WEAPON_RECEIVER_TYPE_ID && receiver.singleton === 1
        ? { turret, receiver }
        : null;
}
function restoreAttachedExteriorOnlineState(item, characterID, state) {
    const previous = [];
    for (const childID of getAttachedExteriorParents(item, characterID, state).keys()) {
        const child = findItemById(childID);
        if (!getTypeDogmaEffects(child.typeID).has(CREATION_ONLINE_EFFECT_ID) ||
            child.moduleState?.online !== false)
            continue;
        // The client controls power through the receiver. Restore the enabled bit
        // on valid attachments installed before the server modeled that dependency.
        const result = updateInventoryItem(childID, row => ({ ...row,
            moduleState: { ...(row.moduleState || {}), online: true } }));
        if (!result.success) {
            for (const saved of previous.reverse())
                updateInventoryItem(saved.itemID, saved);
            return result;
        }
        previous.push(child);
    }
    if (previous.length)
        log.info(`[creation] Repaired dependent exterior enabled state ship=${item.itemID} count=${previous.length}`);
    return { success: true };
}
function buildDiagnostic(code, change = null, params = {}) {
    return {
        code,
        severity: "blocker",
        moduleItemID: toInt(change && (change.itemID ?? change.interiorItemID ?? change.attachedItemID), 0) || null,
        changeOp: change && change.op ? String(change.op) : null,
        retryAt: null,
        params,
    };
}
function findHardpoint(state, interiorItemID, hardpointIndex) {
    return state.hardpoints.find((hardpoint) => hardpoint.interiorItemID === interiorItemID &&
        hardpoint.hardpointIndex === hardpointIndex);
}
function validateOwnedSourceItem(itemID, typeID, characterID, change, allowedOwnerIDs = null, inventoryOptions) {
    const item = findItemById(itemID, inventoryOptions);
    if (!item ||
        !(allowedOwnerIDs || new Set([characterID])).has(toInt(item.ownerID, 0)) ||
        toInt(item.typeID, 0) !== typeID) {
        return { diagnostic: buildDiagnostic("item_unavailable", change), item: null };
    }
    const sourceLocationID = toInt(change && change.sourceLocationID, 0);
    const sourceFlagID = toInt(change && change.sourceFlagID, -1);
    if ((sourceLocationID > 0 && toInt(item.locationID, 0) !== sourceLocationID) ||
        (sourceFlagID >= 0 && toInt(item.flagID, 0) !== sourceFlagID)) {
        return { diagnostic: buildDiagnostic("item_unavailable", change), item: null };
    }
    return { diagnostic: null, item };
}
function validatePart(template, partID) {
    return Boolean(template && template.parts && template.parts[String(partID)]);
}
function validateCreationModuleRemoval(item, change, inventoryOptions) {
    if (require("./digitalChemistry3712181Hardpoints").hasChemistryHardpointAttachment(item)) {
        return buildDiagnostic("invalid_post_commit_state", change, {
            reason: "CHEMISTRY_HARDPOINT_OCCUPIED",
        });
    }
    const chemistryJob = require("./digitalChemistry3712181Runtime")
        .getActiveDigitalChemistryJobForFacility(item, undefined, inventoryOptions);
    if (chemistryJob) {
        return buildDiagnostic("invalid_post_commit_state", change, {
            reason: "INDUSTRY_JOB_ACTIVE",
            ...chemistryJob,
        });
    }
    const industryBlueprints = require(path.join(__dirname, "./industryBlueprints"));
    if (!industryBlueprints.isIndustryFacilityType(toInt(item && item.typeID, 0))) {
        return null;
    }
    const industryProduction = require(path.join(__dirname, "./industryProduction"));
    if (industryProduction.invalidStoredProduction(item)) {
        return buildDiagnostic("invalid_post_commit_state", change, {
            reason: "INDUSTRY_PRODUCTION_STATE_INVALID",
        });
    }
    const production = industryProduction.getProductions(item)
        .find(({ production }) => production && production.state !== "STOPPED");
    if (production) {
        return buildDiagnostic("invalid_post_commit_state", change, {
            reason: "INDUSTRY_JOB_ACTIVE",
            laneID: production.laneID,
            jobID: production.production.jobID,
            state: production.production.state,
        });
    }
    const industryRuntime = require(path.join(__dirname, "./industryRuntime"));
    const inputItems = [];
    const outputItems = [];
    for (let laneID = 1; laneID <= industryRuntime.MAX_INDUSTRY_JOB_LANES; laneID += 1) {
        inputItems.push(...listContainerItems(null, toInt(item && item.itemID, 0), industryRuntime.industryInputFlagForLane(laneID), inventoryOptions));
        outputItems.push(...listContainerItems(null, toInt(item && item.itemID, 0), industryRuntime.industryOutputFlagForLane(laneID), inventoryOptions));
    }
    if (inputItems.length > 0 || outputItems.length > 0) {
        return buildDiagnostic("invalid_post_commit_state", change, {
            reason: "INDUSTRY_ESCROW_NOT_EMPTY",
            inputItems: inputItems.length,
            outputItems: outputItems.length,
        });
    }
    return null;
}
function resolveCreationFuelCapacity(shipItem, state, characterID, options = {}) {
    const ownerID = toInt(characterID, 0);
    const poweredOff = state && state.poweredOff === true;
    const onlineOverrides = options.onlineOverrides instanceof Map
        ? options.onlineOverrides
        : new Map();
    const moduleItems = options.moduleItems ?? (state && Array.isArray(state.modules) ? state.modules : [])
        .map((module) => {
        const source = findItemById(toInt(module && module.itemID, 0));
        if (!source ||
            toInt(source.ownerID, 0) !== ownerID ||
            toInt(source.typeID, 0) !== toInt(module && module.typeID, 0)) {
            return null;
        }
        const authoredOnline = onlineOverrides.has(source.itemID)
            ? onlineOverrides.get(source.itemID) === true
            : isCreationModuleOnline(source);
        return {
            ...source,
            moduleState: {
                ...(source.moduleState || {}),
                online: authoredOnline &&
                    (toInt(source.typeID, 0) === TYPE_BLACKSTART_CELL || !poweredOff),
            },
        };
    })
        .filter(Boolean);
    const attributes = buildEffectiveItemAttributeMap(shipItem) || {};
    applyModifierGroups(attributes, [...buildConvertedCreationModuleBaseEntries(shipItem), ...buildCreationShipAttributeModifierEntries(moduleItems)]);
    return Math.max(0, Math.floor(toFiniteNumber(attributes[ATTRIBUTE_FUEL_CAPACITY], 0)));
}
function usesReflexCreationPowerParity(item) {
    return supportsLegacyShipCreationFitting() && isReflexCreationFitting(item);
}
function getReflexCreationPowerState(item, characterID, state, options = {}) {
    if (!usesReflexCreationPowerParity(item))
        return null;
    const moduleItems = options.moduleItems ?? buildCreationEffectiveModuleItems(item, characterID, state, options);
    const grid = options.modulePowerGrid ?? sumCreationModulePowerGrid(moduleItems);
    const shipResources = buildShipResourceState(characterID, item, {
        fittedItems: [],
        additionalAttributeModifierEntries: options.moduleModifierEntries ??
            buildCreationShipAttributeModifierEntries(moduleItems),
    });
    let blackstartCapacity = 0;
    let capacitorRechargeRate = 0;
    for (const module of moduleItems) {
        if (module.moduleState?.online !== true)
            continue;
        const attributes = buildEffectiveItemAttributeMap(module);
        const effects = getTypeDogmaEffects(module.typeID);
        if (!effects.has(EFFECT_CAPACITOR_CAPACITY_ADD_ONLINE) &&
            !effects.has(EFFECT_CAPACITOR_CAPACITY_ADD_PASSIVE))
            continue;
        if (module.typeID === TYPE_BLACKSTART_CELL) {
            blackstartCapacity += Math.max(0, toFiniteNumber(attributes[ATTRIBUTE_CAPACITOR_CAPACITY]));
        }
        else if (effects.has(EFFECT_CAPACITOR_BATTERY_ONLINE) ||
            effects.has(EFFECT_CAPACITOR_CAPACITY_ADD_ONLINE)) {
            capacitorRechargeRate += Math.max(0, toFiniteNumber(attributes[ATTRIBUTE_RECHARGE_RATE]));
        }
    }
    const round = value => Number(value.toFixed(6));
    return {
        capacitorCapacity: Math.max(0, shipResources.capacitorCapacity),
        powerOutput: round(grid.powerOutput),
        powerLoad: round(grid.powerLoad),
        blackstartCapacity: round(blackstartCapacity),
        capacitorRechargeRate: round(capacitorRechargeRate),
    };
}
function resolveCreationCapacitorCapacity(item, state, characterID, options = {}) {
    const reflex = Object.hasOwn(options, "reflexPowerState")
        ? options.reflexPowerState
        : getReflexCreationPowerState(item, characterID, state, options);
    if (reflex) {
        return { blackstartCapacity: reflex.blackstartCapacity, capacitorCapacity: reflex.capacitorCapacity };
    }
    const ownerID = toInt(characterID, 0);
    const poweredOff = state && state.poweredOff === true;
    const onlineOverrides = options.onlineOverrides instanceof Map
        ? options.onlineOverrides
        : new Map();
    let capacitorCapacity = 0;
    let blackstartCapacity = 0;
    for (const module of state && Array.isArray(state.modules) ? state.modules : []) {
        const source = findItemById(toInt(module && module.itemID, 0));
        if (!source ||
            toInt(source.ownerID, 0) !== ownerID ||
            toInt(source.typeID, 0) !== toInt(module && module.typeID, 0)) {
            continue;
        }
        const moduleItemID = toInt(source.itemID, 0);
        const typeID = toInt(source.typeID, 0);
        const authoredOnline = onlineOverrides.has(moduleItemID)
            ? onlineOverrides.get(moduleItemID) === true
            : isCreationModuleOnline(source);
        const effectivelyOnline = typeID === TYPE_BLACKSTART_CELL
            ? authoredOnline
            : authoredOnline && !poweredOff;
        if (!effectivelyOnline) {
            continue;
        }
        const effects = getTypeDogmaEffects(typeID);
        if (!effects.has(EFFECT_CAPACITOR_CAPACITY_ADD_ONLINE) &&
            !effects.has(EFFECT_CAPACITOR_CAPACITY_ADD_PASSIVE)) {
            continue;
        }
        const attributes = buildEffectiveItemAttributeMap(source) || {};
        const contribution = Math.max(0, toFiniteNumber(attributes[ATTRIBUTE_CAPACITOR_CAPACITY], 0));
        capacitorCapacity += contribution;
        if (typeID === TYPE_BLACKSTART_CELL) {
            blackstartCapacity += contribution;
        }
    }
    return {
        blackstartCapacity,
        capacitorCapacity,
    };
}
function transitionCreationCapacitorCapacity(shipItem, previousCapacityState, nextCapacityState, liveCharge) {
    const previousBlackstartCapacity = Math.max(0, toFiniteNumber(previousCapacityState && previousCapacityState.blackstartCapacity, 0));
    const nextBlackstartCapacity = Math.max(0, toFiniteNumber(nextCapacityState && nextCapacityState.blackstartCapacity, 0));
    const previousCapacity = Math.max(0, toFiniteNumber(previousCapacityState && previousCapacityState.capacitorCapacity, 0));
    const nextCapacity = Math.max(0, toFiniteNumber(nextCapacityState && nextCapacityState.capacitorCapacity, 0));
    if (!Number.isFinite(liveCharge) && previousBlackstartCapacity === nextBlackstartCapacity && (previousCapacity === nextCapacity ||
        (!usesReflexCreationPowerParity(shipItem) &&
            !usesFrontier3693609WireProfile({ compatibilityProfile: config.clientCompatibilityProfile,
                clientBuild: config.clientBuild })))) {
        return { item: shipItem, lostEnergy: 0 };
    }
    const previousRatio = Math.max(0, Math.min(1, toFiniteNumber(shipItem?.conditionState?.charge, 1)));
    const previousEnergy = Number.isFinite(liveCharge)
        ? Math.max(0, Math.min(previousCapacity, liveCharge))
        : previousCapacity * previousRatio;
    // Capacity changes never mint capacitor energy. When a Blackstart Cell is
    // removed or offlined, any charge occupying the removed reserve is lost;
    // otherwise the absolute energy already stored by the remaining banks is
    // preserved instead of being rescaled with the old percentage.
    const nextEnergy = Math.min(previousEnergy, nextCapacity);
    const nextRatio = nextCapacity > 0 ? nextEnergy / nextCapacity : 0;
    const lostEnergy = Math.max(0, previousEnergy - nextEnergy);
    if (nextRatio === previousRatio)
        return { item: shipItem, lostEnergy };
    return {
        item: {
            ...shipItem,
            conditionState: {
                ...(shipItem && shipItem.conditionState || {}),
                charge: Math.max(0, Math.min(1, nextRatio)),
            },
        },
        lostEnergy,
    };
}
function readLiveReflexCharge(session, item) {
    if (!session?._space)
        return undefined;
    // Space recharge can advance between periodic persistence writes.
    const snapshot = require("../../space/runtime").getShipAttributeSnapshot(session);
    return snapshot?.itemID === item.itemID ? snapshot.attributes?.[ATTRIBUTE_CHARGE] : undefined;
}
function buildDockedReflexPowerEvents(session, characterID, beforeItem, afterItem, before, after, time) {
    if (!session || session._space || !before || !after)
        return [];
    const previousCharge = before.capacitorCapacity * toFiniteNumber(beforeItem.conditionState?.charge, 1);
    const nextCharge = after.capacitorCapacity * toFiniteNumber(afterItem.conditionState?.charge, 1);
    const attributes = [
        [ATTRIBUTE_POWER_OUTPUT, before.powerOutput, after.powerOutput],
        [ATTRIBUTE_POWER_LOAD, before.powerLoad, after.powerLoad],
        [ATTRIBUTE_RECHARGE_RATE, before.capacitorRechargeRate, after.capacitorRechargeRate],
        [ATTRIBUTE_CAPACITOR_CAPACITY, before.capacitorCapacity, after.capacitorCapacity],
        [ATTRIBUTE_CHARGE, Number(previousCharge.toFixed(6)), Number(nextCharge.toFixed(6))],
    ];
    return attributes.filter(([id, old, value]) => old !== value || (id === ATTRIBUTE_CHARGE && before.capacitorCapacity !== after.capacitorCapacity))
        .map(([id, old, value]) => buildModuleAttributeChangeEvent(characterID, afterItem.itemID, id, value, old, time));
}
function trimCreationFuelToCapacity(shipItem, fuelCapacity) {
    const previousFuelCharge = getShipFuelCharge(shipItem);
    const nextFuelCharge = Math.min(previousFuelCharge, Math.max(0, toFiniteNumber(fuelCapacity, 0)));
    if (nextFuelCharge >= previousFuelCharge) {
        return { item: shipItem, voidedFuel: 0 };
    }
    const fuelQueue = trimFuelQueueToQuantity(getShipFuelQueue(shipItem), nextFuelCharge);
    const conditionState = {
        ...(shipItem.conditionState || {}),
        fuelCharge: nextFuelCharge,
        fuelQueue,
    };
    delete conditionState.fuelComposition;
    if (fuelQueue.length > 0) {
        conditionState.fuelTypeID = fuelQueue[0].fuelTypeID;
    }
    else {
        delete conditionState.fuelTypeID;
    }
    return {
        item: { ...shipItem, conditionState },
        voidedFuel: previousFuelCharge - nextFuelCharge,
    };
}
function buildPlacement(change) {
    return {
        itemID: toInt(change.itemID, 0),
        partID: toInt(change.partID, 0),
        x: toFiniteNumber(change.x, 0),
        y: toFiniteNumber(change.y, 0),
        z: toFiniteNumber(change.z, 0),
        rotation: {
            x: toFiniteNumber(change.rotationX, 0),
            y: toFiniteNumber(change.rotationY, 0),
            z: toFiniteNumber(change.rotationZ, 0),
        },
    };
}
function buildHardpoint(change, creationID, attachedItemID = null) {
    return {
        interiorItemID: toInt(change.interiorItemID, 0),
        hardpointIndex: Math.max(0, toInt(change.hardpointIndex, 0)),
        creationID,
        partID: toInt(change.partID, 0),
        x: toFiniteNumber(change.x, 0),
        y: toFiniteNumber(change.y, 0),
        z: toFiniteNumber(change.z, 0),
        rotation: {
            x: toFiniteNumber(change.rotationX, 0),
            y: toFiniteNumber(change.rotationY, 0),
            z: toFiniteNumber(change.rotationZ, 0),
            w: toFiniteNumber(change.rotationW, 1),
        },
        attachedItemID,
    };
}
function normalizeStructuredDraftPlacement(change, hardpoint) {
    const { position, rotation } = change;
    if (!Number.isSafeInteger(change.partID) || change.partID < 0 || !position || !rotation ||
        ![position.x, position.y, position.z, rotation.x, rotation.y, rotation.z].every(Number.isFinite) ||
        (hardpoint && !Number.isFinite(rotation.w))) {
        return null;
    }
    return {
        ...change,
        x: position.x,
        y: position.y,
        z: position.z,
        rotationX: rotation.x,
        rotationY: rotation.y,
        rotationZ: rotation.z,
        rotationW: rotation.w,
    };
}
// The caller validates source and destination access for its Creation host.
function stageCreationChanges(state, template, creationID, characterID, changes, options = {}) {
    const inventoryOptions = options.readOnly ? { readOnly: true } : undefined;
    const next = cloneValue(state);
    const inventoryActions = [];
    const draftAttachments = new Map();
    let nextTemporaryID = Number.MAX_SAFE_INTEGER;
    const allowedOwnerIDs = new Set([
        characterID,
        ...(Array.isArray(options.allowedOwnerIDs) ? options.allowedOwnerIDs : []),
    ].map((id) => toInt(id, 0)).filter(Boolean));
    const resolveModule = typeof options.getModule === "function"
        ? options.getModule
        : (typeID) => getCreationModuleForTemplate(typeID, template?.typeID ?? template?._key);
    const structuredLayout = usesStructuredCreationLayout();
    for (const rawChange of changes) {
        const submitted = rawChange && typeof rawChange === "object" ? rawChange : {};
        const op = String(submitted.op || "").trim().toLowerCase();
        const nestedPlacement = structuredLayout && ["add", "move", "place"].includes(op) &&
            (Object.hasOwn(submitted, "position") || Object.hasOwn(submitted, "rotation"));
        const change = nestedPlacement ? normalizeStructuredDraftPlacement(submitted, op === "place") : submitted;
        if (!change) {
            return { diagnostic: buildDiagnostic("invalid_placement", submitted, { reason: "INVALID_3D_PLACEMENT" }) };
        }
        const itemID = toInt(change.itemID, 0);
        const interiorItemID = toInt(change.interiorItemID, 0);
        const draftItemID = Number(change.attachedItemID);
        const pendingAttachment = draftAttachments.get(draftItemID);
        let attachedItemID = pendingAttachment?.stateItemID ?? toInt(change.attachedItemID, 0);
        if (op === "add") {
            const typeID = toInt(change.typeID, 0);
            const definition = resolveModule(typeID);
            const source = validateOwnedSourceItem(itemID, typeID, characterID, change, allowedOwnerIDs, inventoryOptions);
            if (!definition ||
                !definition.placement ||
                !isInteriorCreationModule(definition) ||
                !validatePart(template, toInt(change.partID, 0)) ||
                source.diagnostic) {
                return {
                    diagnostic: source.diagnostic || buildDiagnostic("invalid_placement", change),
                };
            }
            next.modules = next.modules.filter((module) => module.itemID !== itemID);
            next.modules.push({
                itemID,
                typeID,
            });
            next.interiorPlacements = next.interiorPlacements
                .filter((placement) => placement.itemID !== itemID);
            next.interiorPlacements.push(buildPlacement(change));
            inventoryActions.push({
                item: source.item,
                locationID: creationID,
                flagID: CREATION_FITTING_FLAG_ID,
                fitToCreation: true,
            });
            continue;
        }
        if (op === "move") {
            const placement = next.interiorPlacements
                .find((entry) => entry.itemID === itemID);
            if (!placement || !validatePart(template, toInt(change.partID, 0))) {
                return { diagnostic: buildDiagnostic("invalid_placement", change) };
            }
            Object.assign(placement, buildPlacement(change));
            continue;
        }
        if (op === "remove") {
            if (!next.modules.some((module) => module.itemID === itemID)) {
                return { diagnostic: buildDiagnostic("item_unavailable", change) };
            }
            const item = findItemById(itemID, inventoryOptions);
            if (!item || !allowedOwnerIDs.has(toInt(item.ownerID, 0))) {
                return { diagnostic: buildDiagnostic("item_unavailable", change) };
            }
            const removalDiagnostic = validateCreationModuleRemoval(item, change, inventoryOptions);
            if (removalDiagnostic) {
                return { diagnostic: removalDiagnostic };
            }
            next.modules = next.modules.filter((module) => module.itemID !== itemID);
            next.interiorPlacements = next.interiorPlacements
                .filter((placement) => placement.itemID !== itemID);
            next.hardpoints = next.hardpoints
                .filter((hardpoint) => hardpoint.interiorItemID !== itemID);
            inventoryActions.push({
                item,
                locationID: toPositiveIntOr(change.destLocationID, creationID),
                flagID: toPositiveIntOr(change.destFlagID, ITEM_FLAGS.CARGO_HOLD),
            });
            continue;
        }
        if (op === "place") {
            const interiorModule = next.modules
                .find((module) => module.itemID === interiorItemID);
            const definition = interiorModule && resolveModule(interiorModule.typeID);
            const hardpointTypes = definition && definition.placement &&
                Array.isArray(definition.placement.hardpoints)
                ? definition.placement.hardpoints
                : [];
            const hardpointIndex = Math.max(0, toInt(change.hardpointIndex, 0));
            if (!interiorModule ||
                !hardpointTypes[hardpointIndex] ||
                !validatePart(template, toInt(change.partID, 0))) {
                return { diagnostic: buildDiagnostic("invalid_placement", change) };
            }
            const existing = findHardpoint(next, interiorItemID, hardpointIndex);
            const replacement = buildHardpoint(change, creationID, existing ? existing.attachedItemID : null);
            if (existing) {
                Object.assign(existing, replacement);
            }
            else {
                next.hardpoints.push(replacement);
            }
            continue;
        }
        if (op === "attach") {
            const typeID = toInt(change.typeID, 0);
            const repairer = is3712181RemoteRepairer(typeID);
            const splitDraftUnit = repairer && change.sourceItemID != null;
            if (splitDraftUnit && (pendingAttachment || !Number.isSafeInteger(draftItemID) || draftItemID >= 0 ||
                !Number.isSafeInteger(Number(change.sourceItemID)) || Number(change.sourceItemID) <= 0)) {
                return { diagnostic: buildDiagnostic("item_unavailable", change) };
            }
            const target = findHardpoint(next, interiorItemID, toInt(change.hardpointIndex, 0));
            const exteriorDefinition = resolveModule(typeID);
            const interiorModule = next.modules
                .find((module) => module.itemID === interiorItemID);
            const interiorDefinition = interiorModule && resolveModule(interiorModule.typeID);
            const hardpointType = interiorDefinition && interiorDefinition.placement &&
                Array.isArray(interiorDefinition.placement.hardpoints)
                ? interiorDefinition.placement.hardpoints[toInt(change.hardpointIndex, 0)]
                : null;
            const compatible = exteriorDefinition && exteriorDefinition.placement &&
                Array.isArray(exteriorDefinition.placement.compatible_hardpoints)
                ? exteriorDefinition.placement.compatible_hardpoints
                : [];
            const source = validateOwnedSourceItem(splitDraftUnit ? Number(change.sourceItemID) : attachedItemID, typeID, characterID, change, allowedOwnerIDs, inventoryOptions);
            if (!target || !hardpointType || !compatible.includes(hardpointType) || source.diagnostic) {
                return {
                    diagnostic: source.diagnostic || buildDiagnostic("invalid_placement", change),
                };
            }
            if (repairer) {
                const sourceItem = source.item;
                const available = Number(sourceItem.chemistryVariant?.quantity ??
                    (sourceItem.singleton === 1 ? 1 : sourceItem.stacksize));
                const reserved = inventoryActions.filter(action => action.fitToCreation && action.item.itemID === sourceItem.itemID);
                if (target.attachedItemID != null || !Number.isSafeInteger(available) || reserved.length >= available ||
                    sourceItem.ownerID !== characterID || sourceItem.locationID !== creationID ||
                    sourceItem.flagID !== ITEM_FLAGS.CARGO_HOLD || Number(change.sourceLocationID) !== creationID ||
                    Number(change.sourceFlagID) !== ITEM_FLAGS.CARGO_HOLD) {
                    return { diagnostic: buildDiagnostic("item_unavailable", change) };
                }
                if (splitDraftUnit) {
                    // Layout validation uses positive IDs. The inventory transaction replaces
                    // this local ID with the physical singleton allocated for the split.
                    while (findItemById(nextTemporaryID, inventoryOptions) || next.modules.some(module => module.itemID === nextTemporaryID)) {
                        nextTemporaryID--;
                    }
                    attachedItemID = nextTemporaryID--;
                }
            }
            target.attachedItemID = attachedItemID;
            next.modules = next.modules.filter((module) => module.itemID !== attachedItemID);
            next.modules.push({
                itemID: attachedItemID,
                typeID,
            });
            const attachmentAction = {
                item: source.item,
                locationID: creationID,
                flagID: CREATION_FITTING_FLAG_ID,
                fitToCreation: true,
                ...(splitDraftUnit ? { stateItemID: attachedItemID, preserveMovedItemID: false } : {}),
            };
            if (splitDraftUnit) {
                draftAttachments.set(draftItemID, attachmentAction);
                // If a draft also fits the original item ID, split its other units first
                // so that the cargo stack remains available until its final move.
                const originalMove = inventoryActions.findIndex(action => action.fitToCreation &&
                    action.item.itemID === source.item.itemID && action.preserveMovedItemID !== false);
                if (originalMove >= 0) {
                    inventoryActions.splice(originalMove, 0, attachmentAction);
                    continue;
                }
            }
            inventoryActions.push(attachmentAction);
            continue;
        }
        if (op === "detach") {
            const target = next.hardpoints
                .find((hardpoint) => hardpoint.attachedItemID === attachedItemID);
            const item = pendingAttachment?.item ?? findItemById(attachedItemID, inventoryOptions);
            if (!target || !item || !allowedOwnerIDs.has(toInt(item.ownerID, 0))) {
                return { diagnostic: buildDiagnostic("item_unavailable", change) };
            }
            target.attachedItemID = null;
            next.modules = next.modules.filter((module) => module.itemID !== attachedItemID);
            if (pendingAttachment) {
                inventoryActions.splice(inventoryActions.indexOf(pendingAttachment), 1);
                draftAttachments.delete(draftItemID);
                continue;
            }
            inventoryActions.push({
                item,
                locationID: toPositiveIntOr(change.destLocationID, creationID),
                flagID: toPositiveIntOr(change.destFlagID, ITEM_FLAGS.CARGO_HOLD),
            });
            continue;
        }
        if (op === "move_attach") {
            const source = next.hardpoints
                .find((hardpoint) => hardpoint.attachedItemID === attachedItemID);
            const target = findHardpoint(next, interiorItemID, toInt(change.hardpointIndex, 0));
            if (!source || !target || (pendingAttachment && target !== source && target.attachedItemID != null)) {
                return { diagnostic: buildDiagnostic("invalid_placement", change) };
            }
            source.attachedItemID = null;
            target.attachedItemID = attachedItemID;
            continue;
        }
        return { diagnostic: buildDiagnostic("invalid_post_commit_state", change) };
    }
    return {
        state: normalizeCreationState(next, options),
        inventoryActions,
        diagnostic: null,
    };
}
function moveCreationModuleToFitting(sourceItem, creationID) {
    const sourceFlagID = toInt(sourceItem && sourceItem.flagID, 0);
    const repairingLegacyFittedStack = sourceFlagID === CREATION_FITTING_FLAG_ID;
    return moveItemToLocation(sourceItem && sourceItem.itemID, creationID, CREATION_FITTING_FLAG_ID, 1, {
        affectsFitting: true,
        preserveMovedItemID: true,
        treatDestinationAsFitting: true,
        ...(repairingLegacyFittedStack
            ? {
                remainderLocationID: creationID,
                remainderFlagID: ITEM_FLAGS.CARGO_HOLD,
            }
            : {}),
    });
}
function buildInventoryMoveReversal(sourceItem, moveResult) {
    const sourceItemID = toInt(sourceItem && sourceItem.itemID, 0);
    const explicitCreatedItemIDs = moveResult && moveResult.data && Array.isArray(moveResult.data.createdItemIDs)
        ? moveResult.data.createdItemIDs
        : [];
    const inferredCreatedItemIDs = (moveResult && moveResult.data && Array.isArray(moveResult.data.changes)
        ? moveResult.data.changes
        : [])
        .map((change) => toInt(change && change.item && change.item.itemID, 0))
        .filter((itemID) => itemID > 0 && itemID !== sourceItemID);
    return {
        sourceItem: cloneValue(sourceItem),
        createdItemIDs: [...new Set([
                ...explicitCreatedItemIDs.map((itemID) => toInt(itemID, 0)),
                ...inferredCreatedItemIDs,
            ].filter((itemID) => itemID > 0 && itemID !== sourceItemID))],
    };
}
function rollbackInventoryActions(reversals) {
    for (const reversal of [...reversals].reverse()) {
        for (const itemID of reversal.createdItemIDs || []) {
            removeInventoryItem(itemID, { removeContents: true });
        }
        if (reversal.sourceItem && reversal.sourceItem.itemID) {
            updateInventoryItem(reversal.sourceItem.itemID, () => cloneValue(reversal.sourceItem));
        }
    }
}
function syncInventoryChangesForSession(session, changes) {
    for (const change of Array.isArray(changes) ? changes : []) {
        if (!change || !change.item) {
            continue;
        }
        const previousState = change.previousData || change.previousState || {};
        const installedCreationModule = toInt(change.item.flagID, 0) === CREATION_FITTING_FLAG_ID &&
            (toInt(previousState.locationID, 0) !== toInt(change.item.locationID, 0) ||
                toInt(previousState.flagID, -1) !== CREATION_FITTING_FLAG_ID);
        const hasOnlineEffect = getTypeDogmaEffects(toInt(change.item.typeID, 0))
            .has(CREATION_ONLINE_EFFECT_ID);
        let onlineOnInstall = installedCreationModule && hasOnlineEffect && isCreationModuleOnline(change.item);
        const hull = onlineOnInstall && usesNativeCreationPowerModel() ? findItemById(change.item.locationID) : null;
        if (hull && isExteriorCreationModule(change.item.typeID, hull.typeID)) {
            const state = readCreationState(hull);
            const receiver = getAttachedExteriorParents(hull, change.item.ownerID, state).get(change.item.itemID);
            onlineOnInstall = state?.poweredOff === false && isCreationModuleOnline(receiver) &&
                isCreationModuleOnline(findItemById(change.item.itemID));
        }
        const now = session && session._space &&
            typeof session._space.simFileTime === "bigint"
            ? session._space.simFileTime
            : currentFileTime();
        if (installedCreationModule &&
            session &&
            typeof session.sendNotification === "function") {
            session.sendNotification("OnGodmaPrimeItem", "clientID", [
                toInt(change.item.locationID, 0),
                buildInventoryDogmaPrimeEntry(change.item, {
                    description: "creation module",
                    includeTypeAttributes: true,
                    attributeOverrides: hasOnlineEffect
                        ? { [ATTRIBUTE_IS_ONLINE]: onlineOnInstall ? 1 : 0 }
                        : {},
                    now,
                    compatibilityProfile: session.compatibilityProfile,
                }),
            ]);
        }
        syncInventoryItemForSession(session, change.item, previousState, { emitCfgLocation: true });
        if (onlineOnInstall) {
            const onlineTime = now + 1n;
            sendOnMultiEvent(session, [
                buildModuleAttributeChangeEvent(toInt(change.item.ownerID, 0), toInt(change.item.itemID, 0), ATTRIBUTE_IS_ONLINE, 1, 0, onlineTime),
                buildGodmaShipEffectEvent(toInt(change.item.itemID, 0), toInt(change.item.ownerID, 0), toInt(change.item.locationID, 0), CREATION_ONLINE_EFFECT_ID, onlineTime, { isStart: 1, shouldStart: 1 }),
            ], onlineTime);
        }
    }
}
function remapCreationStateItemIDs(state, itemIDMap, options = {}) {
    const resolveItemID = (value) => {
        const itemID = toInt(value, 0);
        return itemIDMap instanceof Map && itemIDMap.has(itemID)
            ? toInt(itemIDMap.get(itemID), itemID)
            : itemID;
    };
    return normalizeCreationState({
        ...cloneValue(state),
        modules: (state.modules || []).map((module) => ({
            ...module,
            itemID: resolveItemID(module.itemID),
        })),
        interiorPlacements: (state.interiorPlacements || []).map((placement) => ({
            ...placement,
            itemID: resolveItemID(placement.itemID),
        })),
        hardpoints: (state.hardpoints || []).map((hardpoint) => ({
            ...hardpoint,
            interiorItemID: resolveItemID(hardpoint.interiorItemID),
            attachedItemID: hardpoint.attachedItemID == null
                ? null
                : resolveItemID(hardpoint.attachedItemID),
        })),
    }, options);
}
function creationModuleOnlineOnInstall(source, state, itemID) {
    return ((usesNativeCreationPowerModel() && isExteriorCreationModule(source.typeID, state.templateTypeID) &&
        state.hardpoints.some(point => point.attachedItemID === itemID)) ||
        (toInt(source.flagID, 0) === CREATION_FITTING_FLAG_ID && isCreationModuleOnline(source)));
}
function projectCreationModuleItems(item, state, sources) {
    const shipID = toInt(item && item.itemID, 0);
    const projected = new Map();
    for (const [itemID, source] of sources) {
        const alreadyFitted = Number(source.locationID) === shipID &&
            Number(source.flagID) === CREATION_FITTING_FLAG_ID &&
            Number(source.singleton) === 1 && toInt(source.stacksize, 1) === 1;
        projected.set(itemID, {
            ...source,
            itemID,
            locationID: shipID,
            flagID: CREATION_FITTING_FLAG_ID,
            moduleState: {
                ...source.moduleState,
                online: alreadyFitted
                    ? isCreationModuleOnline(source)
                    : creationModuleOnlineOnInstall(source, state, itemID),
            },
        });
    }
    return projected;
}
function commitCreationStateTransition(item, characterID, ensured, nextState, inventoryActions, session, event = {}) {
    const shipItem = ensured.data.item;
    const moduleProvidedCapabilities = usesConvertedCreationModuleCapabilities(shipItem);
    const projectedSources = new Map();
    for (const action of inventoryActions) {
        if (action.fitToCreation !== true)
            continue;
        const source = findItemById(action.item.itemID) || action.item;
        projectedSources.set(toInt(action.stateItemID, toInt(source.itemID, 0)), source);
    }
    const beforeCpu = getCreationCpuState(shipItem, characterID, ensured.data.state);
    if (supportsCreationCpuBudget(ensured.data.item)) {
        const cpuFailure = getCreationCpuBudgetFailure(beforeCpu, getCreationCpuState(shipItem, characterID, nextState, { projectedSources }));
        const budgetFailure = cpuFailure || getCreationPowerGridFailure(getEnforcedCreationPowerGrid(ensured.data.item, characterID, ensured.data.state), getEnforcedCreationPowerGrid(shipItem, characterID, nextState, { projectedSources }));
        if (budgetFailure) {
            return {
                success: false,
                diagnostics: [buildDiagnostic("invalid_post_commit_state", null, {
                        reason: budgetFailure.errorMsg,
                        ...budgetFailure.data,
                    })],
            };
        }
    }
    // A move between receivers changes effective power even if the same item
    // stays fitted throughout the transaction.
    const inheritsExteriorPower = usesNativeCreationPowerModel();
    const beforeOnline = inheritsExteriorPower
        ? snapshotCreationEffectiveOnline(ensured.data.item, characterID, ensured.data.state) : null;
    const capacityItemIDMap = new Map();
    for (const action of Array.isArray(inventoryActions) ? inventoryActions : []) {
        capacityItemIDMap.set(toInt(action.stateItemID, toInt(action.item && action.item.itemID, 0)), toInt(action.item && action.item.itemID, 0));
    }
    const nextCapacityState = remapCreationStateItemIDs(nextState, capacityItemIDMap) || nextState;
    const projectedModules = moduleProvidedCapabilities
        ? buildCreationEffectiveModuleItems(shipItem, characterID, nextState, {
            moduleItemsByID: projectCreationModuleItems(shipItem, nextState, projectedSources),
        }) : undefined;
    const installOnlineOverrides = new Map();
    for (const action of Array.isArray(inventoryActions) ? inventoryActions : []) {
        if (action.fitToCreation === true &&
            (toInt(action.item && action.item.locationID, 0) !== toInt(action.locationID, 0) ||
                toInt(action.item && action.item.flagID, -1) !== CREATION_FITTING_FLAG_ID)) {
            installOnlineOverrides.set(toInt(action.item && action.item.itemID, 0), false);
        }
    }
    const previousFuelCapacity = resolveCreationFuelCapacity(ensured.data.item, ensured.data.state, characterID);
    const nextFuelCapacity = resolveCreationFuelCapacity(ensured.data.item, nextCapacityState, characterID, { onlineOverrides: installOnlineOverrides, moduleItems: projectedModules });
    if (moduleProvidedCapabilities) {
        let shortage = null;
        const fuelUsed = getShipFuelCharge(shipItem);
        if (nextFuelCapacity < previousFuelCapacity && fuelUsed > nextFuelCapacity + 1e-6) {
            shortage = { reason: "CREATION_FUEL_CAPACITY_EXCEEDED", required: fuelUsed, capacity: nextFuelCapacity };
        }
        const previousCargo = getCreationStateCapacities(shipItem, characterID, ensured.data.state).cargoCapacity;
        const nextCargo = buildShipResourceState(characterID, shipItem, {
            fittedItems: [],
            additionalAttributeModifierEntries: buildCreationShipAttributeModifierEntries(projectedModules),
        }).cargoCapacity;
        const currentCargoUsed = listContainerItems(characterID, shipItem.itemID, ITEM_FLAGS.CARGO_HOLD)
            .reduce((total, row) => total + getInventoryItemUnitVolume(row) * row.stacksize, 0);
        const cargoDelta = inventoryActions.reduce((total, action) => {
            const leaving = action.item.locationID === shipItem.itemID && action.item.flagID === ITEM_FLAGS.CARGO_HOLD;
            const arriving = action.locationID === shipItem.itemID && action.flagID === ITEM_FLAGS.CARGO_HOLD;
            return total + (Number(arriving) - Number(leaving)) * getInventoryItemUnitVolume(action.item);
        }, 0);
        const nextCargoUsed = Math.max(0, currentCargoUsed + cargoDelta);
        if (!shortage && (nextCargo < previousCargo || cargoDelta > 0) && nextCargoUsed > nextCargo + 1e-6) {
            shortage = { reason: "CREATION_CARGO_CAPACITY_EXCEEDED", required: nextCargoUsed, capacity: nextCargo };
        }
        if (shortage)
            return {
                success: false,
                diagnostics: [buildDiagnostic("invalid_post_commit_state", null, shortage)],
            };
    }
    const nextPowerOptions = { onlineOverrides: installOnlineOverrides };
    const previousReflexPower = getReflexCreationPowerState(ensured.data.item, characterID, ensured.data.state);
    const nextReflexPower = getReflexCreationPowerState(ensured.data.item, characterID, nextCapacityState, nextPowerOptions);
    const liveReflexCharge = previousReflexPower ? readLiveReflexCharge(session, ensured.data.item) : undefined;
    const previousCapacitorCapacity = resolveCreationCapacitorCapacity(ensured.data.item, ensured.data.state, characterID, { reflexPowerState: previousReflexPower });
    const nextCapacitorCapacity = resolveCreationCapacitorCapacity(ensured.data.item, nextCapacityState, characterID, { ...nextPowerOptions, reflexPowerState: nextReflexPower });
    const fuelCapacityDecreased = nextFuelCapacity < previousFuelCapacity;
    let voidedFuel = 0;
    let voidedBlackstartEnergy = 0;
    const moveRequests = [];
    const moveStateItemIDs = [];
    const resolvedStateItemIDs = new Map();
    for (const action of Array.isArray(inventoryActions) ? inventoryActions : []) {
        const currentSource = findItemById(action.item.itemID) || action.item;
        const stateItemID = toInt(action.stateItemID, toInt(currentSource.itemID, 0));
        if (toInt(currentSource.locationID, 0) === action.locationID &&
            toInt(currentSource.flagID, 0) === action.flagID &&
            (action.fitToCreation !== true ||
                (toInt(currentSource.singleton, 0) === 1 &&
                    toInt(currentSource.stacksize, 1) === 1))) {
            resolvedStateItemIDs.set(stateItemID, toInt(currentSource.itemID, 0));
            continue;
        }
        if (!currentSource || toInt(currentSource.itemID, 0) <= 0) {
            return {
                success: false,
                diagnostics: [buildDiagnostic("item_unavailable", null, {
                        reason: "ITEM_NOT_FOUND",
                    })],
            };
        }
        if (action.fitToCreation === true) {
            const repairingLegacyFittedStack = toInt(currentSource.flagID, 0) === CREATION_FITTING_FLAG_ID;
            moveRequests.push({
                itemID: currentSource.itemID,
                destinationLocationID: action.locationID,
                destinationFlagID: CREATION_FITTING_FLAG_ID,
                quantity: 1,
                options: {
                    affectsFitting: true,
                    preserveMovedItemID: action.preserveMovedItemID !== false,
                    treatDestinationAsFitting: true,
                    updateMovedItem(movedItem) {
                        if (!getTypeDogmaEffects(toInt(movedItem && movedItem.typeID, 0))
                            .has(CREATION_ONLINE_EFFECT_ID)) {
                            return movedItem;
                        }
                        return {
                            ...movedItem,
                            moduleState: {
                                ...(movedItem.moduleState || {}),
                                online: creationModuleOnlineOnInstall(currentSource, nextState, stateItemID),
                            },
                        };
                    },
                    ...(repairingLegacyFittedStack
                        ? {
                            remainderLocationID: action.locationID,
                            remainderFlagID: ITEM_FLAGS.CARGO_HOLD,
                        }
                        : {}),
                },
            });
            moveStateItemIDs.push(stateItemID);
        }
        else {
            const voidSealedFuel = !moduleProvidedCapabilities && toInt(currentSource.typeID, 0) === TYPE_FUEL_BLISTER
                ? {
                    updateMovedItem(movedItem) {
                        return {
                            ...movedItem,
                            moduleState: {
                                ...(movedItem.moduleState || {}),
                                reserveFuelCharge: 0,
                                reserveFuelQueue: [],
                            },
                        };
                    },
                }
                : {};
            moveRequests.push({
                itemID: currentSource.itemID,
                destinationLocationID: action.locationID,
                destinationFlagID: action.flagID,
                options: { affectsFitting: true, ...voidSealedFuel },
            });
            moveStateItemIDs.push(stateItemID);
        }
    }
    let committedState = nextState;
    const commitResult = moveItemsToLocationsAndUpdateItem(moveRequests, item.itemID, (currentItem, transaction) => {
        const moves = transaction && Array.isArray(transaction.moves)
            ? transaction.moves
            : [];
        moves.forEach((move, index) => {
            const stateItemID = moveStateItemIDs[index];
            const movedItemID = toInt(move && move.movedItemID, 0);
            if (stateItemID > 0 && movedItemID > 0) {
                resolvedStateItemIDs.set(stateItemID, movedItemID);
            }
        });
        committedState = remapCreationStateItemIDs(nextState, resolvedStateItemIDs) || nextState;
        const fuelResult = fuelCapacityDecreased
            ? trimCreationFuelToCapacity(currentItem, nextFuelCapacity)
            : { item: currentItem, voidedFuel: 0 };
        voidedFuel = fuelResult.voidedFuel;
        const capacitorResult = transitionCreationCapacitorCapacity(fuelResult.item, previousCapacitorCapacity, nextCapacitorCapacity, liveReflexCharge);
        voidedBlackstartEnergy = capacitorResult.lostEnergy;
        return {
            ...capacitorResult.item,
            customInfo: customInfoWithCreationState(capacitorResult.item, committedState),
        };
    }, {
        expectedCategoryID: SHIP_CATEGORY_ID,
        flush: true,
    });
    if (!commitResult.success) {
        return {
            success: false,
            diagnostics: [buildDiagnostic("invalid_post_commit_state", null, {
                    reason: commitResult.errorMsg || "CREATION_STATE_WRITE_FAILED",
                })],
        };
    }
    syncInventoryChangesForSession(session, commitResult.data.changes);
    if (beforeOnline) {
        const serverTime = typeof session?._space?.simFileTime === "bigint"
            ? session._space.simFileTime : currentFileTime();
        const events = buildCreationEffectiveOnlineEvents(characterID, item.itemID, beforeOnline, snapshotCreationEffectiveOnline(commitResult.data.item, characterID, committedState), serverTime);
        events.push(...buildCreationCpuAttributeEvents(characterID, item.itemID, beforeCpu, getCreationCpuState(commitResult.data.item, characterID, committedState), serverTime));
        events.push(...buildDockedReflexPowerEvents(session, characterID, ensured.data.item, commitResult.data.item, previousReflexPower, nextReflexPower, serverTime));
        if (events.length > 0)
            sendOnMultiEvent(session, events, serverTime);
    }
    notifyCreationStateChanged({
        reason: String(event.reason || "draft_commit"),
        session,
        characterID,
        creationID: toInt(item && item.itemID, 0),
        item: commitResult.data.item,
        previousState: ensured.data.state,
        state: committedState,
        ...event,
    });
    return {
        success: true,
        diagnostics: [],
        data: {
            item: commitResult.data.item,
            state: committedState,
            template: ensured.data.template,
            previousFuelCapacity,
            nextFuelCapacity,
            previousCapacitorCapacity,
            nextCapacitorCapacity,
            voidedFuel,
            voidedBlackstartEnergy,
        },
    };
}
function commitResolvedCreationState(item, characterID, rawState, session = null, options = {}) {
    const ensured = ensureCreationState(item, characterID);
    if (!ensured.success) {
        return {
            success: false,
            diagnostics: [buildDiagnostic("invalid_post_commit_state", null, {
                    reason: ensured.errorMsg || "CREATION_STATE_UNAVAILABLE",
                })],
        };
    }
    const rawModuleSources = new Map((rawState && Array.isArray(rawState.modules) ? rawState.modules : [])
        .map((module) => [
        toInt(module && module.itemID, 0),
        toInt(module && module.sourceItemID, toInt(module && module.itemID, 0)),
    ]));
    const optionModuleSources = options.moduleSources &&
        typeof options.moduleSources === "object"
        ? options.moduleSources
        : {};
    const nextState = normalizeCreationState(rawState);
    if (!nextState || nextState.templateTypeID !== toInt(item && item.typeID, 0)) {
        return {
            success: false,
            diagnostics: [buildDiagnostic("invalid_post_commit_state", null, {
                    reason: "CREATION_TEMPLATE_MISMATCH",
                })],
        };
    }
    const layoutDiagnostics = validateCreationLayout(nextState, ensured.data.template);
    if (layoutDiagnostics.length > 0) {
        return { success: false, diagnostics: layoutDiagnostics };
    }
    const ownerID = toInt(characterID, 0);
    const creationID = toInt(item && item.itemID, 0);
    const nextModuleIDs = new Set();
    const retainedCurrentModuleIDs = new Set();
    const sourceUseCounts = new Map();
    const inventoryActions = [];
    for (const module of nextState.modules) {
        const moduleItemID = toInt(module && module.itemID, 0);
        const sourceItemID = toInt(optionModuleSources[String(moduleItemID)] ??
            optionModuleSources[moduleItemID] ??
            rawModuleSources.get(moduleItemID), moduleItemID);
        const source = findItemById(sourceItemID);
        const nextSourceUseCount = (sourceUseCounts.get(sourceItemID) || 0) + 1;
        const availableQuantity = source && toInt(source.singleton, 0) === 1
            ? 1
            : Math.max(1, toInt(source && (source.stacksize ?? source.quantity), 1));
        if (!source ||
            nextModuleIDs.has(moduleItemID) ||
            nextSourceUseCount > availableQuantity ||
            toInt(source.ownerID, 0) !== ownerID ||
            toInt(source.locationID, 0) !== creationID ||
            toInt(source.typeID, 0) !== toInt(module && module.typeID, 0) ||
            ![ITEM_FLAGS.CARGO_HOLD, CREATION_FITTING_FLAG_ID].includes(toInt(source.flagID, -1))) {
            return {
                success: false,
                diagnostics: [buildDiagnostic("item_unavailable", { itemID: moduleItemID }, {
                        reason: "PRESET_MODULE_UNAVAILABLE",
                    })],
            };
        }
        nextModuleIDs.add(moduleItemID);
        sourceUseCounts.set(sourceItemID, nextSourceUseCount);
        if (toInt(source.flagID, -1) === CREATION_FITTING_FLAG_ID) {
            retainedCurrentModuleIDs.add(sourceItemID);
        }
        inventoryActions.push({
            item: source,
            stateItemID: moduleItemID,
            locationID: creationID,
            flagID: CREATION_FITTING_FLAG_ID,
            fitToCreation: true,
            preserveMovedItemID: sourceItemID === moduleItemID,
        });
    }
    for (const currentModule of ensured.data.state.modules) {
        const moduleItemID = toInt(currentModule && currentModule.itemID, 0);
        if (nextModuleIDs.has(moduleItemID) || retainedCurrentModuleIDs.has(moduleItemID)) {
            continue;
        }
        const source = findItemById(moduleItemID);
        if (!source || toInt(source.ownerID, 0) !== ownerID) {
            return {
                success: false,
                diagnostics: [buildDiagnostic("item_unavailable", { itemID: moduleItemID })],
            };
        }
        const removalDiagnostic = validateCreationModuleRemoval(source, {
            op: "remove",
            itemID: moduleItemID,
        });
        if (removalDiagnostic) {
            return { success: false, diagnostics: [removalDiagnostic] };
        }
        inventoryActions.push({
            item: source,
            locationID: creationID,
            flagID: ITEM_FLAGS.CARGO_HOLD,
        });
    }
    return commitCreationStateTransition(item, characterID, ensured, nextState, inventoryActions, session, {
        reason: String(options.reason || "resolved_state_commit"),
        presetID: options.presetID || null,
    });
}
function commitCreationDraft(item, characterID, rawChanges, session) {
    const ensured = ensureCreationState(item, characterID);
    if (!ensured.success) {
        return {
            success: false,
            diagnostics: [buildDiagnostic("invalid_post_commit_state", null, {
                    reason: ensured.errorMsg || "CREATION_STATE_UNAVAILABLE",
                })],
        };
    }
    const changes = Array.isArray(rawChanges) ? rawChanges : [];
    const staged = stageCreationChanges(ensured.data.state, ensured.data.template, item.itemID, characterID, changes);
    if (staged.diagnostic) {
        return { success: false, diagnostics: [staged.diagnostic] };
    }
    const capsuleFitting = Boolean(getCapsuleCreation3712181(ensured.data.item.typeID));
    if (capsuleFitting || isLegacyShipCreationFitting(ensured.data.item)) {
        const shipID = Number(item.itemID);
        const dockID = require("../structure/structureLocation").getDockedLocationID(session);
        const available = (locationID, flagID) => ((locationID === shipID && flagID === ITEM_FLAGS.CARGO_HOLD) ||
            (dockID > 0 && dockID === Number(ensured.data.item.locationID) &&
                locationID === dockID && flagID === ITEM_FLAGS.HANGAR));
        const inaccessible = staged.inventoryActions.find(action => action.fitToCreation
            ? !available(action.item.locationID, action.item.flagID) &&
                !(action.item.locationID === shipID && action.item.flagID === CREATION_FITTING_FLAG_ID &&
                    ensured.data.state.modules.some(module => module.itemID === action.item.itemID))
            : !available(action.locationID, action.flagID));
        if (inaccessible) {
            return { success: false, diagnostics: [buildDiagnostic("item_unavailable", {
                        itemID: inaccessible.item.itemID,
                    }, { reason: capsuleFitting ? "CAPSULE_FITTING_INVENTORY_NOT_ACCESSIBLE" : "LEGACY_SHIP_FITTING_INVENTORY_NOT_ACCESSIBLE" })] };
        }
    }
    const layoutDiagnostics = validateCreationLayout(staged.state, ensured.data.template);
    if (layoutDiagnostics.length > 0) {
        return { success: false, diagnostics: layoutDiagnostics };
    }
    return commitCreationStateTransition(item, characterID, ensured, staged.state, staged.inventoryActions, session, { reason: "draft_commit", changes });
}
function setCreationPowerState(item, characterID, poweredOff, session = null) {
    const ensured = ensureCreationState(item, characterID);
    if (!ensured.success) {
        return ensured;
    }
    const beforeOnline = usesNativeCreationPowerModel()
        ? snapshotCreationEffectiveOnline(ensured.data.item, characterID, ensured.data.state) : null;
    const state = { ...ensured.data.state, poweredOff: poweredOff === true };
    const changedPower = ensured.data.state.poweredOff !== state.poweredOff;
    const beforeCpu = changedPower ? getCreationCpuState(ensured.data.item, characterID, ensured.data.state) : null;
    const afterCpu = changedPower ? getCreationCpuState(ensured.data.item, characterID, state) : null;
    if (changedPower && !state.poweredOff) {
        const budgetFailure = getCreationCpuBudgetFailure(null, afterCpu) || getCreationPowerGridFailure(null, getEnforcedCreationPowerGrid(ensured.data.item, characterID, state));
        if (budgetFailure)
            return budgetFailure;
    }
    const beforeReflexPower = getReflexCreationPowerState(ensured.data.item, characterID, ensured.data.state);
    const afterReflexPower = beforeReflexPower && changedPower
        ? getReflexCreationPowerState(ensured.data.item, characterID, state) : beforeReflexPower;
    const liveReflexCharge = beforeReflexPower ? readLiveReflexCharge(session, ensured.data.item) : undefined;
    const updateResult = updateShipItem(item.itemID, (currentItem) => {
        const next = beforeReflexPower && afterReflexPower
            ? transitionCreationCapacitorCapacity(currentItem, beforeReflexPower, afterReflexPower, liveReflexCharge).item
            : currentItem;
        return { ...next, customInfo: customInfoWithCreationState(next, state) };
    });
    if (!updateResult.success) {
        return updateResult;
    }
    if (changedPower) {
        if (beforeOnline) {
            const serverTime = session && session._space && typeof session._space.simFileTime === "bigint"
                ? session._space.simFileTime : currentFileTime();
            const events = buildCreationEffectiveOnlineEvents(characterID, item.itemID, beforeOnline, snapshotCreationEffectiveOnline(updateResult.data, characterID, state), serverTime);
            events.push(...buildCreationCpuAttributeEvents(characterID, item.itemID, beforeCpu, afterCpu, serverTime));
            events.push(...buildDockedReflexPowerEvents(session, characterID, ensured.data.item, updateResult.data, beforeReflexPower, afterReflexPower, serverTime));
            if (events.length > 0)
                sendOnMultiEvent(session, events, serverTime);
        }
        notifyCreationStateChanged({
            reason: "power_state",
            session,
            characterID,
            creationID: toInt(item && item.itemID, 0),
            item: updateResult.data,
            previousState: ensured.data.state,
            state,
        });
    }
    return { success: true, data: { item: updateResult.data, state } };
}
function splitFuelQueueTail(fuelQueue, quantity) {
    const remainingQueue = normalizeFuelQueue(fuelQueue).map((entry) => ({ ...entry }));
    const extractedReversed = [];
    let remaining = Math.max(0, toFiniteNumber(quantity, 0));
    while (remaining > 1.0e-9 && remainingQueue.length > 0) {
        const tail = remainingQueue[remainingQueue.length - 1];
        const take = Math.min(remaining, tail.quantity);
        extractedReversed.push({
            fuelTypeID: tail.fuelTypeID,
            quantity: take,
            reserve: true,
        });
        tail.quantity -= take;
        remaining -= take;
        if (tail.quantity <= 1.0e-9) {
            remainingQueue.pop();
        }
    }
    return {
        remainingQueue: normalizeFuelQueue(remainingQueue),
        extractedQueue: normalizeFuelQueue(extractedReversed.reverse()),
    };
}
function getFuelQueueQuantityLocal(fuelQueue) {
    return normalizeFuelQueue(fuelQueue).reduce((total, entry) => total + Math.max(0, toFiniteNumber(entry.quantity, 0)), 0);
}
function stageFuelBlisterTransition(shipItem, creationState, characterID, moduleItem, nextOnline) {
    if (toInt(moduleItem && moduleItem.typeID, 0) !== TYPE_FUEL_BLISTER) {
        return { success: true, shipItem, moduleStatePatch: {} };
    }
    const moduleAttributes = buildEffectiveItemAttributeMap(moduleItem) || {};
    const moduleCapacity = Math.max(0, toFiniteNumber(moduleAttributes[ATTRIBUTE_FUEL_CAPACITY], 0));
    // Fuel Blister capacity is authored as FuelCapacityAdd (5679), not the
    // ship's resulting fuelCapacity attribute (5633).
    const blisterCapacity = Math.max(moduleCapacity, toFiniteNumber(moduleAttributes[5679], 0));
    if (blisterCapacity <= 0) {
        return { success: true, shipItem, moduleStatePatch: {} };
    }
    const currentQueue = getShipFuelQueue(shipItem);
    if (nextOnline) {
        const storedQueue = normalizeFuelQueue(moduleItem.moduleState && moduleItem.moduleState.reserveFuelQueue).map((entry) => ({ ...entry, reserve: true }));
        if (storedQueue.length === 0) {
            return {
                success: true,
                shipItem,
                moduleStatePatch: { reserveFuelCharge: 0, reserveFuelQueue: [] },
            };
        }
        const nextQueue = normalizeFuelQueue([
            ...currentQueue,
            ...storedQueue,
        ]);
        return {
            success: true,
            shipItem: {
                ...shipItem,
                conditionState: {
                    ...(shipItem.conditionState || {}),
                    fuelCharge: getFuelQueueQuantityLocal(nextQueue),
                    fuelQueue: nextQueue,
                    fuelTypeID: nextQueue[0] ? nextQueue[0].fuelTypeID : 0,
                },
            },
            moduleStatePatch: { reserveFuelCharge: 0, reserveFuelQueue: [] },
        };
    }
    const currentCapacity = resolveCreationFuelCapacity(shipItem, creationState, characterID);
    const fuelTank = resolveShipFuelTank(shipItem, currentCapacity);
    const totalReserveCapacity = resolveCreationReserveFuelCapacity(shipItem, fuelTank);
    const partitioned = partitionFuelQueueByReserveCapacity(currentQueue, currentCapacity, totalReserveCapacity);
    const reserveQuantity = partitioned
        .filter((entry) => entry.reserve === true)
        .reduce((total, entry) => total + entry.quantity, 0);
    const split = splitFuelQueueTail(partitioned, Math.min(blisterCapacity, reserveQuantity));
    const nextQueue = split.remainingQueue;
    return {
        success: true,
        shipItem: {
            ...shipItem,
            conditionState: {
                ...(shipItem.conditionState || {}),
                fuelCharge: getFuelQueueQuantityLocal(nextQueue),
                fuelQueue: nextQueue,
                fuelTypeID: nextQueue[0] ? nextQueue[0].fuelTypeID : 0,
            },
        },
        moduleStatePatch: {
            reserveFuelCharge: getFuelQueueQuantityLocal(split.extractedQueue),
            reserveFuelQueue: split.extractedQueue,
        },
    };
}
function buildCreationEffectiveModuleItems(item, characterID, state, options = {}) {
    const shipID = toInt(item && item.itemID, 0);
    const ownerID = toInt(characterID, 0);
    const poweredOff = state.poweredOff === true;
    const getItem = (itemID) => {
        const source = options.moduleItemsByID?.get(itemID) ?? findItemById(itemID);
        return source && options.onlineOverrides?.has(itemID) ? {
            ...source,
            moduleState: { ...source.moduleState, online: options.onlineOverrides.get(itemID) },
        } : source;
    };
    const exteriorParents = getAttachedExteriorParents(item, characterID, state, getItem);
    const inheritsExteriorPower = usesNativeCreationPowerModel();
    return state.modules
        .map((module) => {
        const source = getItem(module.itemID);
        if (!source ||
            toInt(source.ownerID, 0) !== ownerID ||
            toInt(source.locationID, 0) !== shipID ||
            toInt(source.flagID, 0) !== CREATION_FITTING_FLAG_ID ||
            toInt(source.typeID, 0) !== module.typeID) {
            return null;
        }
        const needsParent = inheritsExteriorPower && isExteriorCreationModule(source.typeID, state.templateTypeID);
        return {
            ...source,
            moduleState: {
                ...(source.moduleState || {}),
                online: toInt(source.typeID, 0) === TYPE_BLACKSTART_CELL
                    ? isCreationModuleOnline(source)
                    : !poweredOff && isCreationModuleOnline(source) &&
                        (!needsParent || isCreationModuleOnline(exteriorParents.get(source.itemID))),
            },
        };
    })
        .filter(Boolean);
}
function supportsCreationCpuBudget(item) {
    return Boolean(getExotronicProcessor3712181() &&
        Number(item?.categoryID) === SHIP_CATEGORY_ID && !getCapsuleCreation3712181(item.typeID));
}
/** Calculates CPU from effective module power without seeding or repairing inventory. */
function getCreationCpuState(item, characterID, state, options = {}) {
    if (!state || !supportsCreationCpuBudget(item))
        return null;
    const moduleItemsByID = options.projectedSources
        ? projectCreationModuleItems(item, state, options.projectedSources)
        : options.moduleItemsByID;
    const moduleItems = options.moduleItems || buildCreationEffectiveModuleItems(item, characterID, state, {
        ...options,
        moduleItemsByID,
    });
    const modifierEntries = options.moduleModifierEntries || buildCreationShipAttributeModifierEntries(moduleItems);
    const shipResources = buildShipResourceState(characterID, item, {
        fittedItems: [],
        hiddenModifierItems: [],
        additionalAttributeModifierEntries: modifierEntries.filter(entry => entry.modifiedAttributeID === ATTRIBUTE_CPU_OUTPUT),
    });
    const sources = moduleItems.filter(module => module.moduleState.online === true ||
        !getTypeDogmaEffects(module.typeID).has(CREATION_ONLINE_EFFECT_ID));
    // Creation flag 183 is separate from ordinary Dogma fitting. Expose only
    // effective Creation modifier sources through the hidden-modifier path.
    const hiddenModifierItems = sources.map(module => ({ ...module, flagID: ITEM_FLAGS.HIDDEN_MODIFIERS }));
    let cpuLoad = 0;
    for (const moduleItem of sources) {
        if (moduleItem.moduleState.online !== true)
            continue;
        const resourceLoad = getEffectiveModuleResourceLoad(item, moduleItem, shipResources.skillMap, [], {
            hiddenModifierItems,
        });
        cpuLoad += Math.max(0, resourceLoad.cpuLoad);
    }
    const cpuOutput = Math.max(0, shipResources.cpuOutput);
    const round = (value) => Math.round(value * 1e6) / 1e6;
    return { cpuOutput, cpuLoad: round(cpuLoad), cpuShortfall: round(Math.max(0, cpuLoad - cpuOutput)) };
}
function getCreationCpuBudgetFailure(before, after) {
    return after && after.cpuShortfall > (before?.cpuShortfall ?? 0) + CPU_BUDGET_TOLERANCE
        ? { success: false, errorMsg: CREATION_CPU_BUDGET_EXCEEDED, data: after }
        : null;
}
function getCreationModulePowerGrid(attributes, effects, moduleItem = null) {
    const hasOverclocker = moduleItem?.moduleState?.online === true && moduleItem.moduleState.chemistryHardpoint &&
        require("./digitalChemistry3712181Hardpoints").readInstalledOverclocker(moduleItem);
    const overclockerPowerLoad = hasOverclocker ? require("./data/creationOverclocker3712181.json").powerGridMw : 0;
    const basePowerLoad = effects.has(CREATION_ONLINE_EFFECT_ID) || effects.has(EFFECT_PROCESS_POWER_ADD_ONLINE)
        ? Math.max(0, toFiniteNumber(attributes[ATTRIBUTE_MODULE_POWER_NEED], 0)) : 0;
    return {
        powerOutput: effects.has(EFFECT_POWER_OUTPUT_ADD_ONLINE)
            ? Math.max(0, toFiniteNumber(attributes[ATTRIBUTE_POWER_OUTPUT], 0)) : 0,
        powerLoad: basePowerLoad + overclockerPowerLoad,
        ...(overclockerPowerLoad > 0 ? { overclockerPowerLoad } : {}),
    };
}
function sumCreationModulePowerGrid(moduleItems) {
    let powerOutput = 0;
    let powerLoad = 0;
    const overclockerModuleIDs = [];
    for (const module of moduleItems) {
        if (module.moduleState?.online !== true)
            continue;
        const grid = getCreationModulePowerGrid(buildEffectiveItemAttributeMap(module), getTypeDogmaEffects(module.typeID), module);
        powerOutput += grid.powerOutput;
        powerLoad += grid.powerLoad;
        if (grid.overclockerPowerLoad > 0)
            overclockerModuleIDs.push(module.itemID);
    }
    return { powerOutput, powerLoad, powerShortfall: Math.max(0, powerLoad - powerOutput), overclockerModuleIDs };
}
function readCreationFittedResources(item, characterID, state, moduleItemsByID) {
    const moduleItems = buildCreationEffectiveModuleItems(item, characterID, state, { moduleItemsByID });
    return {
        effectiveOnline: new Map(moduleItems.map(module => [module.itemID, module.moduleState.online === true])),
        grid: sumCreationModulePowerGrid(moduleItems),
        cpu: getCreationCpuState(item, characterID, state, { moduleItems }),
    };
}
function getEnforcedCreationPowerGrid(item, characterID, state, options = {}) {
    const moduleProvidedCapabilities = usesConvertedCreationModuleCapabilities(item);
    const upgrade = getOptionalInputUpgrade3712181();
    if (!state || (!moduleProvidedCapabilities && !state.modules.some(module => module.typeID === upgrade?.typeID ||
        (upgrade && findItemById(module.itemID)?.moduleState?.chemistryHardpoint))))
        return null;
    const moduleItems = options.moduleItems || buildCreationEffectiveModuleItems(item, characterID, state, {
        ...options,
        moduleItemsByID: options.projectedSources
            ? projectCreationModuleItems(item, state, options.projectedSources) : options.moduleItemsByID,
    });
    const grid = sumCreationModulePowerGrid(moduleItems);
    return moduleProvidedCapabilities || grid.overclockerModuleIDs.length > 0 || moduleItems.some(module => module.typeID === upgrade?.typeID && module.moduleState.online === true)
        ? grid : null;
}
function getCreationPowerGridFailure(before, after) {
    return after && after.powerShortfall > (before?.powerShortfall ?? 0) + CPU_BUDGET_TOLERANCE
        ? { success: false, errorMsg: "CREATION_POWER_GRID_BUDGET_EXCEEDED", data: after } : null;
}
function getCreationOverclockerPowerState(shipItem, characterID) {
    if (shipItem?.categoryID !== SHIP_CATEGORY_ID || Number(shipItem.ownerID) !== Number(characterID))
        return null;
    const state = readCreationState(shipItem);
    if (!state || state.poweredOff)
        return null;
    const moduleItems = buildCreationEffectiveModuleItems(shipItem, characterID, state);
    const grid = getEnforcedCreationPowerGrid(shipItem, characterID, state, { moduleItems });
    if (!grid?.overclockerModuleIDs.length)
        return null;
    const inSpace = shipItem.flagID === 0 && shipItem.locationID > 0 && shipItem.spaceState?.systemID === shipItem.locationID;
    const [fuel] = getShipFuelQueue(shipItem);
    const powered = inSpace && grid.powerShortfall <= CPU_BUDGET_TOLERANCE && fuel && getFuelEfficiency(fuel.fuelTypeID) > 0 &&
        resolveShipFuelTank(shipItem, resolveCreationFuelCapacity(shipItem, state, characterID, { moduleItems })).supported;
    return { ...grid, powered: Boolean(powered) };
}
function getCreationOverclockerWorkMs(shipItem, moduleItemID, includeLive = false) {
    const persistedMs = Math.max(0, toFiniteNumber(shipItem?.conditionState?.overclockerWorkMs?.[moduleItemID], 0));
    if (!includeLive || shipItem?.flagID !== 0 || shipItem.spaceState?.systemID !== shipItem.locationID)
        return persistedMs;
    const scene = require("../../space/runtime").scenes.get(shipItem.locationID);
    const ship = scene?.getEntityByID(shipItem.itemID);
    if (ship?.kind !== "ship" || ship.ownerID !== shipItem.ownerID)
        return persistedMs;
    return Math.max(persistedMs, toFiniteNumber(ship.conditionState?.overclockerWorkMs?.[moduleItemID], 0));
}
function readCreationOptionalInputModuleIDs(item, characterID) {
    const upgrade = getOptionalInputUpgrade3712181();
    if (!upgrade || Number(item?.ownerID) !== Number(characterID) || !supportsCreationCpuBudget(item))
        return [];
    const state = readCreationState(item);
    if (!state || state.poweredOff || !state.modules.some(module => module.typeID === upgrade.typeID))
        return [];
    const template = getCreationTemplateForItem(item);
    if (!template || validateCreationLayout(state, template).length > 0)
        return [];
    const moduleItems = buildCreationEffectiveModuleItems(item, characterID, state);
    const installed = moduleItems.filter(module => module.typeID === upgrade.typeID && module.categoryID === 7 &&
        module.singleton === 1 && module.stacksize === 1 && module.chemistryVariant == null && module.moduleState.online === true &&
        findItemById(module.itemID)?.moduleState?.online === true);
    if (!installed.length)
        return [];
    if (getCreationCpuBudgetFailure(null, getCreationCpuState(item, characterID, state, { moduleItems })) ||
        getCreationPowerGridFailure(null, getEnforcedCreationPowerGrid(item, characterID, state, { moduleItems })))
        return [];
    return installed.map(module => module.itemID).sort((a, b) => a - b);
}
function buildCreationCpuAttributeEvents(characterID, creationID, before, after, serverTime) {
    if (!before || !after)
        return [];
    const events = [];
    if (before.cpuOutput !== after.cpuOutput) {
        events.push(buildModuleAttributeChangeEvent(characterID, creationID, ATTRIBUTE_CPU_OUTPUT, after.cpuOutput, before.cpuOutput, serverTime));
    }
    if (before.cpuLoad !== after.cpuLoad) {
        events.push(buildModuleAttributeChangeEvent(characterID, creationID, ATTRIBUTE_CPU_LOAD, after.cpuLoad, before.cpuLoad, serverTime));
    }
    return events;
}
function snapshotCreationEffectiveOnline(item, characterID, state) {
    return new Map(buildCreationEffectiveModuleItems(item, characterID, state)
        .filter(module => getTypeDogmaEffects(module.typeID).has(CREATION_ONLINE_EFFECT_ID))
        .map(module => [module.itemID, module.moduleState.online === true]));
}
function buildCreationModuleOnlineEvents(characterID, creationID, moduleID, previousOnline, online, serverTime) {
    const onlineValue = online ? 1 : 0;
    return [
        buildModuleAttributeChangeEvent(characterID, moduleID, ATTRIBUTE_IS_ONLINE, onlineValue, previousOnline ? 1 : 0, serverTime),
        buildGodmaShipEffectEvent(moduleID, characterID, creationID, CREATION_ONLINE_EFFECT_ID, serverTime, { isStart: onlineValue, shouldStart: onlineValue }),
    ];
}
function buildCreationEffectiveOnlineEvents(characterID, creationID, before, after, serverTime) {
    const events = [];
    for (const [moduleID, online] of after) {
        const previous = before.get(moduleID);
        if (typeof previous !== "boolean" || online === previous)
            continue;
        events.push(...buildCreationModuleOnlineEvents(characterID, creationID, moduleID, previous, online, serverTime));
    }
    return events;
}
function getCreationDogmaContext(item, characterID) {
    const ensured = ensureCreationState(item, characterID);
    if (!ensured.success) {
        return ensured;
    }
    const moduleItems = buildCreationEffectiveModuleItems(ensured.data.item, characterID, ensured.data.state);
    const moduleModifierEntries = buildCreationShipAttributeModifierEntries(moduleItems);
    const moduleProvidedCapabilities = usesConvertedCreationModuleCapabilities(ensured.data.item);
    const enforcedPowerGrid = getEnforcedCreationPowerGrid(ensured.data.item, characterID, ensured.data.state, { moduleItems });
    const modulePowerGrid = moduleProvidedCapabilities || enforcedPowerGrid?.overclockerModuleIDs.length
        ? enforcedPowerGrid : null;
    return {
        success: true,
        data: {
            ...ensured.data,
            moduleItems,
            moduleProvidedCapabilities,
            modulePowerGrid,
            reflexPowerState: getReflexCreationPowerState(ensured.data.item, characterID, ensured.data.state, {
                moduleItems,
                moduleModifierEntries,
                modulePowerGrid,
            }),
            cpuState: getCreationCpuState(ensured.data.item, characterID, ensured.data.state, {
                moduleItems,
                moduleModifierEntries,
            }),
            shipAttributeModifierEntries: [
                ...moduleModifierEntries,
                ...buildCreationIntrinsicShipAttributeModifierEntries(ensured.data.item, moduleItems, { moduleModifierEntries, modulePowerGrid }),
            ],
        },
    };
}
function getCreationStateCapacities(item, characterID, rawState) {
    const sourceItemIDs = new Map((rawState && Array.isArray(rawState.modules) ? rawState.modules : [])
        .map((module) => [
        toInt(module && module.itemID, 0),
        toInt(module && module.sourceItemID, toInt(module && module.itemID, 0)),
    ]));
    const state = normalizeCreationState(rawState);
    if (!state) {
        return null;
    }
    const shipItem = findItemById(toInt(item && item.itemID, 0)) || item;
    const shipID = toInt(shipItem && shipItem.itemID, 0);
    const ownerID = toInt(characterID, 0);
    const poweredOff = state.poweredOff === true;
    const moduleItems = state.modules.map((module) => {
        const source = findItemById(sourceItemIDs.get(toInt(module.itemID, 0)) || module.itemID);
        if (!source ||
            toInt(source.ownerID, 0) !== ownerID ||
            toInt(source.locationID, 0) !== shipID ||
            toInt(source.typeID, 0) !== module.typeID) {
            return null;
        }
        return {
            ...source,
            moduleState: {
                ...(source.moduleState || {}),
                online: toInt(source.typeID, 0) === TYPE_BLACKSTART_CELL
                    ? isCreationModuleOnline(source)
                    : !poweredOff && isCreationModuleOnline(source),
            },
        };
    }).filter(Boolean);
    const moduleModifierEntries = buildCreationShipAttributeModifierEntries(moduleItems);
    const resourceState = buildShipResourceState(ownerID, shipItem, {
        additionalAttributeModifierEntries: [
            ...moduleModifierEntries,
            ...buildCreationIntrinsicShipAttributeModifierEntries(shipItem, moduleItems, { moduleModifierEntries }),
        ],
    });
    return {
        cargoCapacity: Math.max(0, toFiniteNumber(resourceState && resourceState.cargoCapacity, 0)),
        capacitorCapacity: resolveCreationCapacitorCapacity(shipItem, state, ownerID, { moduleItems }),
        fuelCapacity: resolveCreationFuelCapacity(shipItem, state, ownerID),
    };
}
function setCreationModuleOnlineState(item, characterID, moduleItemID, online, session = null) {
    const ensured = ensureCreationState(item, characterID);
    if (!ensured.success) {
        return ensured;
    }
    syncInventoryChangesForSession(session, ensured.data && ensured.data.moduleFittingChanges);
    const numericModuleItemID = toInt(moduleItemID, 0);
    const module = ensured.data.state.modules
        .find((entry) => entry.itemID === numericModuleItemID);
    const moduleItem = module ? findItemById(numericModuleItemID) : null;
    if (!module ||
        !moduleItem ||
        toInt(moduleItem.ownerID, 0) !== toInt(characterID, 0) ||
        toInt(moduleItem.locationID, 0) !== toInt(item && item.itemID, 0) ||
        getCreationModuleAbilities(module.typeID).length === 0) {
        return { success: false, errorMsg: "CREATION_MODULE_ABILITY_NOT_FOUND" };
    }
    const previousOnline = isCreationModuleOnline(moduleItem);
    const nextOnline = online === true;
    if (usesNativeCreationPowerModel() && isExteriorCreationModule(moduleItem.typeID, ensured.data.state.templateTypeID)) {
        // The native management UI toggles exterior power through the receiver.
        return { success: false, errorMsg: "CREATION_MODULE_ABILITY_NOT_FOUND" };
    }
    if (previousOnline && !nextOnline &&
        require("./digitalChemistry3712181Hardpoints").cycleControllerHasExecutingJob(moduleItem)) {
        return { success: false, errorMsg: "CHEMISTRY_HARDPOINT_JOB_ACTIVE" };
    }
    const expectedItemMutationVersion = getItemMutationVersion();
    const beforeEffectiveOnline = usesNativeCreationPowerModel()
        ? snapshotCreationEffectiveOnline(ensured.data.item, characterID, ensured.data.state) : null;
    let beforeCpu = null;
    let afterCpu = null;
    if (previousOnline !== nextOnline && supportsCreationCpuBudget(ensured.data.item)) {
        const state = ensured.data.state;
        const onlineOverrides = new Map([[numericModuleItemID, nextOnline]]);
        beforeCpu = getCreationCpuState(ensured.data.item, characterID, state);
        afterCpu = getCreationCpuState(ensured.data.item, characterID, state, { onlineOverrides });
        const budgetFailure = getCreationCpuBudgetFailure(beforeCpu, afterCpu) || getCreationPowerGridFailure(getEnforcedCreationPowerGrid(ensured.data.item, characterID, state), getEnforcedCreationPowerGrid(ensured.data.item, characterID, state, { onlineOverrides }));
        if (budgetFailure)
            return budgetFailure;
    }
    const previousPowerOptions = { onlineOverrides: new Map([[numericModuleItemID, previousOnline]]) };
    const nextPowerOptions = { onlineOverrides: new Map([[numericModuleItemID, nextOnline]]) };
    const beforeReflexPower = getReflexCreationPowerState(ensured.data.item, characterID, ensured.data.state, previousPowerOptions);
    const afterReflexPower = beforeReflexPower
        ? getReflexCreationPowerState(ensured.data.item, characterID, ensured.data.state, nextPowerOptions) : null;
    const liveReflexCharge = beforeReflexPower ? readLiveReflexCharge(session, ensured.data.item) : undefined;
    const previousCapacitorCapacity = resolveCreationCapacitorCapacity(ensured.data.item, ensured.data.state, characterID, { ...previousPowerOptions, reflexPowerState: beforeReflexPower });
    const nextCapacitorCapacity = resolveCreationCapacitorCapacity(ensured.data.item, ensured.data.state, characterID, { ...nextPowerOptions, reflexPowerState: afterReflexPower });
    const fuelTransition = previousOnline !== nextOnline
        ? stageFuelBlisterTransition(ensured.data.item, ensured.data.state, characterID, moduleItem, nextOnline)
        : { success: true, shipItem: ensured.data.item, moduleStatePatch: {} };
    const capacitorTransition = transitionCreationCapacitorCapacity(fuelTransition.shipItem, previousCapacitorCapacity, nextCapacitorCapacity, liveReflexCharge);
    const transitionedShipItem = capacitorTransition.item;
    const shipFuelChanged = fuelTransition.shipItem !== ensured.data.item;
    const shipCapacitorChanged = transitionedShipItem !== fuelTransition.shipItem;
    const shipStateChanged = shipFuelChanged || shipCapacitorChanged;
    const buildModuleState = currentItem => ({
        ...(currentItem.moduleState || {}),
        ...(fuelTransition.moduleStatePatch || {}),
        ...(!previousOnline && nextOnline
            ? require("./digitalChemistry3712181EmSignature").cycleControllerModulePowerOnPatch(currentItem) : {}),
        online: nextOnline,
    });
    let updatedModule;
    if (beforeReflexPower && shipStateChanged) {
        // Both rows determine the saved absolute charge after a capacity change.
        const result = applyInventoryTransactionWithAtomicRows({
            characterID,
            expectedItemMutationVersion,
            itemUpdates: [
                { itemID: item.itemID, changes: { conditionState: transitionedShipItem.conditionState } },
                { itemID: numericModuleItemID, changes: { moduleState: buildModuleState(moduleItem) } },
            ],
        });
        if (!result.success)
            return result;
        updatedModule = result.data.changes.find(change => change.item?.itemID === numericModuleItemID).item;
    }
    else {
        if (shipStateChanged) {
            const shipUpdate = updateShipItem(item.itemID, transitionedShipItem);
            if (!shipUpdate.success)
                return shipUpdate;
        }
        const result = updateInventoryItem(numericModuleItemID, currentItem => ({
            ...currentItem, moduleState: buildModuleState(currentItem),
        }));
        if (!result.success) {
            if (shipStateChanged)
                updateShipItem(item.itemID, ensured.data.item);
            return result;
        }
        updatedModule = result.data;
    }
    const serverTime = (session &&
        session._space &&
        typeof session._space.simFileTime === "bigint") ? session._space.simFileTime : currentFileTime();
    if (previousOnline !== nextOnline) {
        // Native Creation dogma aggregates every active effect16 directly. Keep
        // cached child effects synchronized with effective provider/global power,
        // rather than exposing their internally enabled but unpowered state.
        const subEvents = beforeEffectiveOnline
            ? buildCreationEffectiveOnlineEvents(characterID, item.itemID, beforeEffectiveOnline, snapshotCreationEffectiveOnline(ensured.data.item, characterID, ensured.data.state), serverTime)
            : buildCreationModuleOnlineEvents(characterID, item.itemID, numericModuleItemID, previousOnline, nextOnline, serverTime);
        subEvents.push(...buildCreationCpuAttributeEvents(characterID, item.itemID, beforeCpu, afterCpu, serverTime));
        subEvents.push(...buildDockedReflexPowerEvents(session, characterID, ensured.data.item, transitionedShipItem, beforeReflexPower, afterReflexPower, serverTime));
        if (toInt(moduleItem.typeID, 0) === TYPE_FUEL_BLISTER) {
            subEvents.push(buildModuleAttributeChangeEvent(characterID, numericModuleItemID, ATTRIBUTE_RESERVE_FUEL_CHARGE, toFiniteNumber(fuelTransition.moduleStatePatch &&
                fuelTransition.moduleStatePatch.reserveFuelCharge, toFiniteNumber(moduleItem.moduleState && moduleItem.moduleState.reserveFuelCharge, 0)), toFiniteNumber(moduleItem.moduleState && moduleItem.moduleState.reserveFuelCharge, 0), serverTime));
        }
        if (subEvents.length > 0)
            sendOnMultiEvent(session, subEvents, serverTime);
        notifyCreationStateChanged({
            reason: "module_online_state",
            session,
            characterID,
            creationID: toInt(item && item.itemID, 0),
            item: transitionedShipItem,
            moduleItemID: numericModuleItemID,
            moduleTypeID: toInt(moduleItem && moduleItem.typeID, 0),
            previousOnline,
            nextOnline,
        });
    }
    else if (nextOnline && beforeEffectiveOnline) {
        // Set Online can also recover the native client's cached effect state.
        const effectiveOnline = beforeEffectiveOnline.get(numericModuleItemID);
        if (typeof effectiveOnline === "boolean") {
            sendOnMultiEvent(session, buildCreationModuleOnlineEvents(characterID, item.itemID, numericModuleItemID, effectiveOnline, effectiveOnline, serverTime), serverTime);
        }
    }
    return {
        success: true,
        data: {
            item: updatedModule,
            previousOnline,
            nextOnline,
            voidedBlackstartEnergy: capacitorTransition.lostEnergy,
            serverTime,
        },
    };
}
module.exports = {
    _notifyCreationStateChangedForTests: notifyCreationStateChanged,
    CREATION_FITTING_FLAG_ID,
    CREATION_ONLINE_EFFECT_ID,
    CREATION_STATE_KEY,
    CREATION_STATE_VERSION,
    HIDDEN_CREATION_MODULE_FLAG_ID,
    buildCreationCpuAttributeEvents,
    buildCreationSeedPlan,
    buildCreationSeedGrants,
    buildSeededCreationState,
    buildConvertedCreationModuleBaseEntries,
    customInfoWithCreationState,
    buildCreationIntrinsicShipAttributeModifierEntries,
    buildCreationShipAttributeModifierEntries,
    commitCreationDraft,
    commitResolvedCreationState,
    ensureCreationState,
    filterCreationModuleInventoryItems,
    getCreationCpuBudgetFailure,
    getCreationCpuState,
    getCreationDogmaContext,
    getCreationModulePowerGrid,
    getCreationOverclockerPowerState,
    getCreationOverclockerWorkMs,
    getAttachedExteriorParents,
    resolveMountedLegacyCreationTurret,
    getCreationStateCapacities,
    getCreationModuleAbilities,
    isCreationModuleOnline,
    normalizeCreationState,
    readCreationFittedResources,
    readCreationOptionalInputModuleIDs,
    readCreationState,
    remapCreationStateItemIDs,
    subscribeCreationStateChanges,
    syncInventoryChangesForSession,
    usesConvertedCreationModuleCapabilities,
    setCreationModuleOnlineState,
    setCreationPowerState,
    stageCreationChanges,
    validateCreationModuleRemoval,
};
//# sourceMappingURL=creationRuntime.js.map