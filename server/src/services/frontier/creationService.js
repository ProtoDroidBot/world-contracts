"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
const path = require("path");
const BaseService = require(path.join(__dirname, "../baseService"));
const log = require(path.join(__dirname, "../../utils/logger"));
const { usesFrontierNativeDestinyWireProfile } = require("../../space/destiny/stream/frontier3693609WireProfile");
const { throwWrappedObject, throwWrappedUserError, } = require(path.join(__dirname, "../../common/machoErrors"));
const { buildCreationDiagnostic, buildCreationSnapshot, normalizePositiveInteger, resolveSessionCharacterID, } = require(path.join(__dirname, "./creationCompatibility"));
const { buildDict, buildList, currentFileTime, unwrapMarshalValue, } = require(path.join(__dirname, "../_shared/serviceHelpers"));
const { commitCreationDraft, ensureCreationState, getCreationCpuState, setCreationPowerState, } = require(path.join(__dirname, "./creationRuntime"));
const { buildModuleAttributeChangeEvent, sendOnMultiEvent } = require("../_shared/godmaMultiEvent");
const { applyCreationPreset, deleteCreationPreset, listCreationPresets, previewCreationPreset, saveCreationPreset, updateCreationPresetMetadata, } = require(path.join(__dirname, "./creationPresetRuntime"));
const { dispatchCreationAbility, normalizeAbilityId, } = require(path.join(__dirname, "./creationAbilityRuntime"));
const { registerFallbackCreationAbilityHandlers, } = require(path.join(__dirname, "./creationAbilityHandlers"));
const { registerCreationChargeAbilityHandlers, } = require(path.join(__dirname, "./creationChargeAbilityHandlers"));
const { buildCreationSnapshotForSession, registerCreationLaunchBayAbilityHandler, } = require(path.join(__dirname, "./creationChargeRuntime"));
const { registerIffAbilityHandlers, } = require(path.join(__dirname, "./iffAbilityHandlers"));
const { registerScanningAbilityHandlers, } = require(path.join(__dirname, "./scanningAbilityHandlers"));
const { registerCreationIndustryAbilityHandlers, } = require(path.join(__dirname, "./creationIndustryAbilityHandlers"));
const { registerCreationActiveModuleAbilityHandlers, } = require(path.join(__dirname, "./creationActiveModuleAbilityHandlers"));
const scanningRuntime = require(path.join(__dirname, "./scanningRuntime"));
const assemblyFitting = require("./smartAssemblyFittingRuntime");
const { getAssemblyRelocationState } = require("./smartAssemblyRelocationState");
const assemblyPresets = require("./smartAssemblyPresetRuntime");
const { isSmartNetworkNodePilotProvider } = require("./smartAssemblyLayouts");
const { isSmartNetworkResourcePilotEnabled } = require("./smartAssemblyResourcePilot3712181");
const { readSmartAssemblyResourcePreview } = require("./smartAssemblyResourcePreview");
const { getCapsuleCreation3712181 } = require("./creationStaticData");
const { formatCreationCpuBudgetError } = require("./exotronicProcessor3712181");
// Behavior handlers must be registered before any get_creation snapshot is
// built: module ability advertisement reads the handler registry.
registerFallbackCreationAbilityHandlers();
registerCreationChargeAbilityHandlers();
registerCreationLaunchBayAbilityHandler();
registerIffAbilityHandlers();
registerScanningAbilityHandlers();
registerCreationIndustryAbilityHandlers();
require("./creationDigitalChemistryAbilities").registerCreationDigitalChemistryAbilities();
registerCreationActiveModuleAbilityHandlers();
const CREATION_ERROR_CLASS = "frontier.creation.common.errors.CreationError";
const CREATION_ERROR_GENERIC = "CreationError_Generic";
const CREATION_ERROR_UNKNOWN = "CreationError_UnknownCreation";
const CREATION_BOARDING_DENIALS = new Set([
    "NOT_IN_SPACE", "SHIP_NOT_FOUND", "SHIP_NOT_OWNED", "SHIP_NOT_IN_SYSTEM",
    "SHIP_ALREADY_OCCUPIED", "TARGET_SHIP_NOT_ON_GRID", "TOO_FAR_AWAY",
    "WARP_LANDING_PENDING", "BOARD_IN_PROGRESS", "STRATEGIC_CRUISER_FIT_INCOMPLETE",
]);
function mapAbilityFailureToCreationError(errorMsg) {
    switch (String(errorMsg || "")) {
        case "MODULE_NOT_IN_CREATION":
        case "MODULE_NOT_FOUND":
        case "FACILITY_NOT_FOUND":
            return "CreationError_UnknownModule";
        case "ABILITY_EMPTY":
        case "ABILITY_NOT_ADVERTISED":
        case "ABILITY_HANDLER_MISSING":
            return "CreationError_UnknownAbility";
        case "MODULE_NOT_ONLINE":
        case "MODULE_OFFLINE":
        case "CREATION_MODULE_OFFLINE":
        case "FACILITY_OFFLINE":
            return "CreationError_ModuleOffline";
        case "CREATION_POWERED_OFF":
        case "POWERED_OFF":
            return "CreationError_PoweredOff";
        case "TARGET_REQUIRED":
        case "TARGET_NOT_FOUND":
        case "INVALID_TARGET":
        case "TARGET_NOT_LOCKED":
        case "TARGET_OUT_OF_RANGE":
            return "CreationError_NoTarget";
        case "NO_FUEL":
            return "CreationError_MissingFuel";
        case "NO_AMMO":
        case "CREATION_NO_AMMO":
            return "CreationError_NoAmmo";
        case "ACCESS_DENIED":
        case "INVALID_SHIP":
        case "FACILITY_NOT_IN_CURRENT_SYSTEM":
            return "CreationError_AccessDenied";
        case "MODULE_ALREADY_ACTIVE":
        case "CHEMISTRY_HARDPOINT_JOB_ACTIVE":
        case "MODULE_REACTIVATING":
        case "CREATION_MODULE_RELOADING":
        case "PRODUCTION_ALREADY_RUNNING":
            return "CreationError_ModuleBusy";
        case "CARGO_FULL":
        case "CREATION_CARGO_CAPACITY_EXCEEDED":
        case "OUTPUT_CAPACITY_EXCEEDED":
            return "CreationError_CargoFull";
        default:
            return "CreationError_CannotActivate";
    }
}
function recordCreationModuleEmission(session, creationItemID) {
    if (!session || !session._space) {
        return;
    }
    try {
        const spaceRuntime = require(path.join(__dirname, "../../space/runtime"));
        const entity = typeof spaceRuntime.getEntity === "function"
            ? spaceRuntime.getEntity(session, creationItemID)
            : null;
        if (entity) {
            scanningRuntime.recordEntityScannerEmissionActivity(entity, {
                nowMs: Date.now(),
            });
        }
    }
    catch (_) {
        // Ability success must not be rolled back because its optional live-space
        // scan emission could not be recorded during a session transition.
    }
}
function throwCreationError(reason = CREATION_ERROR_GENERIC) {
    const normalized = String(reason || CREATION_ERROR_GENERIC);
    throwWrappedObject(CREATION_ERROR_CLASS, [normalized], { msg: normalized });
}
function throwCreationResourceBudgetError(result) {
    if (result?.errorMsg === "CREATION_CPU_BUDGET_EXCEEDED") {
        throwWrappedUserError("CustomNotify", { notify: formatCreationCpuBudgetError(result.data) });
    }
    if (result?.errorMsg === "CREATION_POWER_GRID_BUDGET_EXCEEDED") {
        const shortfall = Number(result.data?.powerShortfall);
        const detail = Number.isFinite(shortfall) && shortfall > 0
            ? `This fit needs ${Number(shortfall.toPrecision(3))} MW more Power Grid.`
            : "This fit exceeds the ship's Power Grid output.";
        throwWrappedUserError("CustomNotify", { notify: `${detail} Switch off a module or bring a Power Generator online.` });
    }
    if (result?.errorMsg === "ASSEMBLY_FITTING_RESOURCE_BUDGET_EXCEEDED") {
        const { cpuOutput, powerOutput } = result.data;
        throwWrappedUserError("CustomNotify", { notify: `This fit exceeds the assembly's ${cpuOutput} tf CPU or ` +
                `${powerOutput} MW Power Grid budget. Switch off a fitted module to free capacity.` });
    }
    const networkErrors = {
        SMART_NETWORK_RESOURCE_LINK_REQUIRED: "Link this assembly to a Network Node you own before enabling this module.",
        SMART_NETWORK_RESOURCE_HOST_OFFLINE: "Bring this assembly online before enabling a network-powered module.",
        SMART_NETWORK_RESOURCE_NODE_OFFLINE: "Fuel the linked Network Node and bring it online before enabling this module.",
        SMART_NETWORK_RESOURCE_STATE_UNAVAILABLE: "The Network Node's resource state could not be verified. Refresh the fitting and try again.",
    };
    if (Object.hasOwn(networkErrors, result?.errorMsg)) {
        throwWrappedUserError("CustomNotify", { notify: networkErrors[result.errorMsg] });
    }
    if (result?.errorMsg === "SMART_NETWORK_RESOURCE_BUDGET_EXCEEDED") {
        const { powerRequired, cpuRequired, powerAvailable, cpuAvailable } = result.data || {};
        const shortfalls = [[powerRequired - powerAvailable, "MW of Power Grid"], [cpuRequired - cpuAvailable, "tf of CPU"]]
            .filter(([amount]) => Number.isFinite(amount) && Number(amount) > 0)
            .map(([amount, resource]) => `${Number(Number(amount).toPrecision(3))} ${resource}`);
        const detail = shortfalls.length
            ? `This module needs ${shortfalls.join(" and ")} more from the linked Network Node.`
            : "The linked Network Node lacks capacity for this module.";
        throwWrappedUserError("CustomNotify", { notify: `${detail} Free capacity or add an appropriate provider to the node.` });
    }
}
/**
 * Marshalled kwargs arrive as a dict wrapper; ability handlers expect a
 * plain object keyed by the client's parameter names.
 */
function normalizeAbilityKwargs(kwargs) {
    const unwrapped = unwrapMarshalValue(kwargs);
    if (!unwrapped || typeof unwrapped !== "object" || Array.isArray(unwrapped)) {
        return {};
    }
    return unwrapped;
}
const { findItemById, findShipItemById, } = require(path.join(__dirname, "../inventory/itemStore"));
function resolveOwnedCreationItem(requestedItemID, session) {
    const itemID = normalizePositiveInteger(requestedItemID);
    const characterID = resolveSessionCharacterID(session);
    if (!itemID || !characterID) {
        return null;
    }
    const item = findShipItemById(itemID);
    if (!item || normalizePositiveInteger(item.ownerID) !== characterID) {
        return null;
    }
    return { item, characterID };
}
function resolveActiveOwnedCreationItem(requestedItemID, session) {
    const owned = resolveOwnedCreationItem(requestedItemID, session);
    const activeShipID = normalizePositiveInteger(session && session._space && session._space.shipID ||
        session && (session.activeShipID || session.shipID || session.shipid));
    return owned && activeShipID === normalizePositiveInteger(owned.item.itemID)
        ? owned
        : null;
}
function resolveOwnedCreation(requestedItemID, session) {
    const owned = resolveOwnedCreationItem(requestedItemID, session);
    if (!owned) {
        throwCreationError(CREATION_ERROR_UNKNOWN);
    }
    const ensured = ensureCreationState(owned.item, owned.characterID);
    if (!ensured.success) {
        const expectedUnknown = [
            "CREATION_ITEM_NOT_OWNED",
            "CREATION_TEMPLATE_NOT_FOUND",
        ].includes(String(ensured.errorMsg || ""));
        const message = `[creation] get_creation ${expectedUnknown ? "unknown" : "failed"} ` +
            `ship=${owned.item.itemID} type=${owned.item.typeID} ` +
            `reason=${ensured.errorMsg || "unknown"}`;
        if (expectedUnknown) {
            log.info(message);
        }
        else {
            log.warn(message);
        }
        if (expectedUnknown) {
            throwCreationError(CREATION_ERROR_UNKNOWN);
        }
        throwCreationError(CREATION_ERROR_GENERIC);
    }
    if (ensured.data.seeded) {
        log.info(`[creation] Seeded ship=${owned.item.itemID} type=${owned.item.typeID} ` +
            `modules=${ensured.data.state.modules.length} ` +
            `hardpoints=${ensured.data.state.hardpoints.length}`);
    }
    return buildCreationSnapshotForSession(ensured.data.item, owned.characterID, ensured.data.state, ensured.data.template, session);
}
function unpackArgs(args) {
    const unpacked = unwrapMarshalValue(args);
    return Array.isArray(unpacked) ? unpacked : [unpacked];
}
function diagnosticList(diagnostics) {
    return buildList((Array.isArray(diagnostics) ? diagnostics : [])
        .map((diagnostic) => buildCreationDiagnostic(diagnostic)));
}
function getSessionFileTime(session) {
    return (session &&
        session._space &&
        typeof session._space.simFileTime === "bigint") ? session._space.simFileTime : currentFileTime();
}
function buildServerTimeResult(serverTime) {
    return buildDict([["server_time", serverTime || currentFileTime()]]);
}
function marshalPresetValue(value) {
    if (Array.isArray(value)) {
        return buildList(value.map((entry) => marshalPresetValue(entry)));
    }
    if (value && typeof value === "object") {
        return buildDict(Object.entries(value)
            .map(([key, entry]) => [key, marshalPresetValue(entry)]));
    }
    return value;
}
function withChemistryHardpoint(rawHostID, moduleID, session, operation) {
    const hostID = normalizePositiveInteger(rawHostID);
    const itemID = normalizePositiveInteger(moduleID);
    const assembly = hostID && assemblyFitting.isSmartAssemblyFittingTarget(hostID);
    const host = assembly ? findItemById(hostID) : resolveActiveOwnedCreationItem(hostID, session)?.item;
    if (!host || !itemID || (assembly && host.ownerID !== resolveSessionCharacterID(session))) {
        return marshalPresetValue({ success: false, data: null, error: "HARDPOINT_UNAVAILABLE" });
    }
    const finish = data => marshalPresetValue({ success: true, data, error: null });
    const reject = error => {
        if (!error?.code)
            log.warn(`[creation] chemistry hardpoint failed: ${error?.message}`);
        return marshalPresetValue({ success: false, data: null, error: error?.code || "HARDPOINT_WRITE_FAILED" });
    };
    try {
        const data = assembly
            ? assemblyFitting.runWithSmartAssemblyFittingState(hostID, () => operation(host, itemID))
            : operation(host, itemID);
        return data instanceof Promise ? data.then(finish, reject) : finish(data);
    }
    catch (error) {
        return reject(error);
    }
}
const MARSHAL_VALUE_TYPES = new Set([
    "dict", "wstring", "frontier-string", "long", "real", "tuple", "list",
    "bytes", "frontier-bytes", "rawstr", "object", "packedrow", "substruct",
    "substream", "token", "objectex1", "objectex2", "cpicked",
]);
function marshalAbilityResponseValue(value) {
    if (Array.isArray(value)) {
        return buildList(value.map((entry) => marshalAbilityResponseValue(entry)));
    }
    if (value && typeof value === "object" && !Buffer.isBuffer(value)) {
        // Scan and industry handlers already return wire-format descriptors.
        if (MARSHAL_VALUE_TYPES.has(value.type)) {
            return value;
        }
        return buildDict(Object.entries(value)
            .map(([key, entry]) => [key, marshalAbilityResponseValue(entry)]));
    }
    return value;
}
function buildCreationAbilityResponse(data, session) {
    const entries = [[
            "server_time",
            data.serverTime || getSessionFileTime(session),
        ]];
    for (const [key, value] of Object.entries(data)) {
        if (key !== "serverTime") {
            entries.push([key, marshalAbilityResponseValue(value)]);
        }
    }
    return buildDict(entries);
}
function buildPresetResult(result) {
    return buildDict([
        ["success", result && result.success === true],
        ["diagnostics", diagnosticList(result && result.diagnostics)],
        ["data", result && result.data ? marshalPresetValue(result.data) : null],
    ]);
}
function presentCreationCommit(result, owned, session) {
    if (result.success !== true) {
        return;
    }
    if (session && typeof session.sendNotification === "function") {
        try {
            const snapshot = buildCreationSnapshotForSession(result.data.item, owned.characterID, result.data.state, result.data.template, session);
            session.sendNotification("OnCreationChanged", "clientID", [owned.item.itemID, snapshot]);
        }
        catch (error) {
            log.warn(`[creation] snapshot notification failed ship=${owned.item.itemID}: ` +
                `${error && error.message ? error.message : error}`);
        }
    }
    if (session && session._space) {
        try {
            const spaceRuntime = require(path.join(__dirname, "../../space/runtime"));
            spaceRuntime.refreshShipDerivedState(session, { broadcast: true });
        }
        catch (error) {
            log.warn(`[creation] derived-state refresh failed ship=${owned.item.itemID}: ` +
                `${error && error.message ? error.message : error}`);
        }
    }
}
function buildAssemblyFittingSnapshot({ item, state, layout, characterID, construction }) {
    const snapshot = buildCreationSnapshot(item, characterID, state, layout.template);
    const { readSmartAssemblyChemistryCargoBay } = require("./digitalChemistry3712181Access");
    const moduleOnline = state.modules.map(({ itemID }) => [itemID,
        assemblyFitting.findSmartAssemblyFittedModule(item, itemID)?.moduleState?.online === true]);
    const fittedTypes = new Set(state.modules.map(module => module.typeID));
    const pilotEnabled = isSmartNetworkResourcePilotEnabled();
    const moduleDefinitions = Object.fromEntries(Object.entries(layout.modules).filter(([typeID]) => pilotEnabled || !isSmartNetworkNodePilotProvider(item.typeID, Number(typeID)) || fittedTypes.has(Number(typeID))));
    const resourcePreview = readSmartAssemblyResourcePreview(item);
    return buildDict([...snapshot.entries,
        ["revision", state.revision],
        ["relocation_revision", getAssemblyRelocationState(item).revision],
        ["layout_fingerprint", layout.fingerprint],
        ["part_definitions", marshalPresetValue(layout.parts)],
        ["module_definitions", marshalPresetValue(moduleDefinitions)],
        ["assembly_status", construction.assemblyStatus],
        ["onboard_cargo", marshalPresetValue(readSmartAssemblyChemistryCargoBay(item))],
        ["module_online", buildDict(moduleOnline)],
        ...(resourcePreview ? [["resource_preview", marshalPresetValue(resourcePreview)]] : []),
    ]);
}
function notifyAssemblyFittingChanged(itemID, data, session) {
    if (typeof session?.sendNotification !== "function")
        return;
    try {
        session.sendNotification("OnSmartAssemblyFittingChanged", "clientID", [
            itemID, buildAssemblyFittingSnapshot(data),
        ]);
    }
    catch (error) {
        log.warn(`[assembly fitting] snapshot notification failed item=${itemID}: ${error.message}`);
    }
}
class CreationService extends BaseService {
    constructor() {
        super("creation");
    }
    Handle_get_creation(args, session) {
        const [requestedItemID] = unpackArgs(args);
        const itemID = normalizePositiveInteger(requestedItemID);
        if (assemblyFitting.isSmartAssemblyFittingTarget(itemID)) {
            const target = assemblyFitting.resolveSmartAssemblyFittingHost(session, itemID);
            if (!target.success)
                throwCreationError(CREATION_ERROR_UNKNOWN);
            return buildAssemblyFittingSnapshot(target.data);
        }
        return resolveOwnedCreation(requestedItemID, session);
    }
    Handle_preview_reflex_conversion(args, session) {
        return this.previewLegacyShipConversion(args, session, true);
    }
    Handle_preview_legacy_ship_conversion(args, session) {
        return this.previewLegacyShipConversion(args, session);
    }
    Handle_enable_legacy_turret_rendering(args, session) {
        const [version] = unpackArgs(args);
        const { supportsLegacyShipCreationFitting } = require("./reflexCreationCandidate");
        if (normalizePositiveInteger(version) !== 1 || !resolveSessionCharacterID(session) ||
            !supportsLegacyShipCreationFitting())
            return false;
        return require("../../space/runtime").enableLegacyCreationTurretRendering(session);
    }
    previewLegacyShipConversion(args, session, reflexOnly = false) {
        const { supportsLegacyShipCreationFitting } = require("./reflexCreationCandidate");
        if (!supportsLegacyShipCreationFitting()) {
            return marshalPresetValue({ success: false, errorMsg: reflexOnly
                    ? "REFLEX_PREVIEW_BUILD_UNSUPPORTED" : "LEGACY_SHIP_CREATION_BUILD_UNSUPPORTED" });
        }
        const migration = require("./reflexCreationMigration");
        const previewMigration = reflexOnly ? migration.previewReflexCreationMigration : migration.previewLegacyShipCreationMigration;
        const [requestedItemID] = unpackArgs(args);
        const preview = previewMigration(resolveSessionCharacterID(session), normalizePositiveInteger(requestedItemID));
        if (!preview.success) {
            return marshalPresetValue(preview);
        }
        const { shipItemID, typeID, fittedItems, layout, blockers, cpuState } = preview.data;
        return marshalPresetValue({
            success: true,
            data: {
                shipItemID,
                typeID,
                fittedItems,
                blockers,
                layout,
                cpuState,
            },
        });
    }
    Handle_activate_reflex_fitting(args, session) {
        return this.activateLegacyShipFitting(args, session, true);
    }
    Handle_activate_legacy_ship_fitting(args, session) {
        return this.activateLegacyShipFitting(args, session);
    }
    activateLegacyShipFitting(args, session, reflexOnly = false) {
        const { REFLEX_CREATION_TYPE_ID, getLegacyShipCreationCandidate, supportsLegacyShipCreationFitting, } = require("./reflexCreationCandidate");
        const [requestedItemID, requestedRevision, legacyBoxRevision] = unpackArgs(args);
        if (!supportsLegacyShipCreationFitting()) {
            return marshalPresetValue({ success: false, errorMsg: reflexOnly
                    ? "REFLEX_PREVIEW_BUILD_UNSUPPORTED" : "LEGACY_SHIP_CREATION_BUILD_UNSUPPORTED" });
        }
        const owned = resolveActiveOwnedCreationItem(requestedItemID, session);
        const typeID = Number(owned?.item.typeID);
        const candidate = getLegacyShipCreationCandidate(typeID);
        if (!owned || !candidate || (reflexOnly && typeID !== REFLEX_CREATION_TYPE_ID)) {
            return marshalPresetValue({ success: false, errorMsg: reflexOnly
                    ? "REFLEX_ACTIVE_SHIP_REQUIRED" : "LEGACY_SHIP_ACTIVE_REQUIRED" });
        }
        if (normalizePositiveInteger(requestedRevision) !== candidate.revision) {
            return marshalPresetValue({ success: false, errorMsg: reflexOnly
                    ? "REFLEX_LAYOUT_REVISION_MISMATCH" : "LEGACY_SHIP_LAYOUT_REVISION_MISMATCH" });
        }
        const migration = require("./reflexCreationMigration");
        const activate = reflexOnly ? migration.activateReflexCreation : migration.activateLegacyShipCreation;
        const activation = activate(owned.characterID, owned.item.itemID, normalizePositiveInteger(legacyBoxRevision));
        if (!activation.success) {
            return marshalPresetValue(activation);
        }
        const { item, state, changes, alreadyActive } = activation.data;
        const template = require("./creationStaticData").getCreationTemplateForItem(item);
        const snapshot = buildCreationSnapshotForSession(item, owned.characterID, state, template, session);
        if (!alreadyActive) {
            presentCreationCommit({ success: true, data: { item, state, template } }, owned, session);
            try {
                require("./creationRuntime").syncInventoryChangesForSession(session, changes);
            }
            catch (error) {
                log.warn(`[creation] Legacy ship inventory refresh failed ship=${item.itemID}: ${error.message}`);
            }
            try {
                const cpu = getCreationCpuState(item, owned.characterID, state);
                if (cpu) {
                    const when = getSessionFileTime(session);
                    sendOnMultiEvent(session, [
                        buildModuleAttributeChangeEvent(owned.characterID, item.itemID, 48, cpu.cpuOutput, cpu.cpuOutput, when),
                        buildModuleAttributeChangeEvent(owned.characterID, item.itemID, 49, cpu.cpuLoad, cpu.cpuLoad, when),
                    ], when);
                }
            }
            catch (error) {
                log.warn(`[creation] Legacy ship CPU refresh failed ship=${item.itemID}: ${error.message}`);
            }
        }
        return buildDict([
            ["success", true],
            ["data", buildDict([
                    ["layoutRevision", candidate.revision],
                    ["snapshot", snapshot],
                ])],
        ]);
    }
    Handle_commit_management_draft(args, session) {
        const [requestedItemID, changes, expectedRevision, expectedRelocationRevision] = unpackArgs(args);
        const itemID = normalizePositiveInteger(requestedItemID);
        if (assemblyFitting.isSmartAssemblyFittingTarget(itemID)) {
            const finish = result => {
                if (result.success && changes.length)
                    notifyAssemblyFittingChanged(itemID, result.data, session);
                return diagnosticList(result.diagnostics);
            };
            const result = assemblyFitting.commitSmartAssemblyFittingDraft(session, itemID, changes, expectedRevision, expectedRelocationRevision);
            return result instanceof Promise ? result.then(finish) : finish(result);
        }
        const owned = resolveOwnedCreationItem(requestedItemID, session);
        if (!owned) {
            return diagnosticList([{
                    code: "item_unavailable",
                    severity: "blocker",
                    params: { reason: "CREATION_NOT_FOUND" },
                }]);
        }
        const capsuleFitting = Boolean(getCapsuleCreation3712181(owned.item.typeID));
        if ((capsuleFitting || require("./reflexCreationCandidate").isLegacyShipCreationFitting(owned.item)) &&
            !resolveActiveOwnedCreationItem(requestedItemID, session)) {
            return diagnosticList([{
                    code: "item_unavailable",
                    severity: "blocker",
                    params: { reason: capsuleFitting ? "CAPSULE_ACTIVE_REQUIRED" : "LEGACY_SHIP_ACTIVE_REQUIRED" },
                }]);
        }
        const result = commitCreationDraft(owned.item, owned.characterID, changes, session);
        log.info(`[creation] commit_management_draft ship=${owned.item.itemID} ` +
            `changes=${Array.isArray(changes) ? changes.length : 0} ` +
            `accepted=${result.success === true} diagnostics=${result.diagnostics.length}`);
        presentCreationCommit(result, owned, session);
        return diagnosticList(result.diagnostics);
    }
    Handle_list_presets(_args, session) {
        const characterID = resolveSessionCharacterID(session);
        return buildList(listCreationPresets(characterID)
            .map((preset) => marshalPresetValue(preset)));
    }
    Handle_get_presets(args, session) {
        return this.Handle_list_presets(args, session);
    }
    Handle_save_preset(args, session) {
        const [requestedItemID, name, description] = unpackArgs(args);
        const owned = resolveActiveOwnedCreationItem(requestedItemID, session);
        if (!owned) {
            return buildPresetResult({
                success: false,
                diagnostics: [{
                        code: "item_unavailable",
                        severity: "blocker",
                        params: { reason: "ACTIVE_CREATION_REQUIRED" },
                    }],
            });
        }
        return buildPresetResult(saveCreationPreset(owned.item, owned.characterID, name, description));
    }
    Handle_rename_preset(args, session) {
        const [presetID, name, description] = unpackArgs(args);
        const characterID = resolveSessionCharacterID(session);
        const changes = { name };
        if (description !== undefined && description !== null) {
            changes.description = description;
        }
        const result = updateCreationPresetMetadata(characterID, String(presetID || ""), changes);
        return buildPresetResult(result.success
            ? { success: true, diagnostics: [], data: result.data }
            : {
                success: false,
                diagnostics: [{
                        code: "item_unavailable",
                        severity: "blocker",
                        params: { reason: result.errorMsg || "PRESET_RENAME_FAILED" },
                    }],
            });
    }
    Handle_delete_preset(args, session) {
        const [presetID] = unpackArgs(args);
        const characterID = resolveSessionCharacterID(session);
        const result = deleteCreationPreset(characterID, String(presetID || ""));
        return buildPresetResult(result.success
            ? { success: true, diagnostics: [], data: result.data }
            : {
                success: false,
                diagnostics: [{
                        code: "item_unavailable",
                        severity: "blocker",
                        params: { reason: result.errorMsg || "PRESET_DELETE_FAILED" },
                    }],
            });
    }
    Handle_preview_preset(args, session) {
        const [requestedItemID, presetID] = unpackArgs(args);
        const owned = resolveActiveOwnedCreationItem(requestedItemID, session);
        if (!owned) {
            return buildPresetResult({
                success: false,
                diagnostics: [{
                        code: "item_unavailable",
                        severity: "blocker",
                        params: { reason: "ACTIVE_CREATION_REQUIRED" },
                    }],
            });
        }
        return buildPresetResult(previewCreationPreset(owned.item, owned.characterID, String(presetID || "")));
    }
    Handle_apply_preset(args, session) {
        const [requestedItemID, presetID, previewToken] = unpackArgs(args);
        const owned = resolveActiveOwnedCreationItem(requestedItemID, session);
        if (!owned) {
            return buildPresetResult({
                success: false,
                diagnostics: [{
                        code: "item_unavailable",
                        severity: "blocker",
                        params: { reason: "ACTIVE_CREATION_REQUIRED" },
                    }],
            });
        }
        const result = applyCreationPreset(owned.item, owned.characterID, String(presetID || ""), String(previewToken || ""), session);
        presentCreationCommit(result, owned, session);
        return buildPresetResult(result);
    }
    Handle_list_assembly_presets(args, session) {
        const [assemblyID] = unpackArgs(args);
        return buildPresetResult(assemblyPresets.listSmartAssemblyPresets(session, normalizePositiveInteger(assemblyID)));
    }
    Handle_save_assembly_preset(args, session) {
        const [assemblyID, name, description] = unpackArgs(args);
        return buildPresetResult(assemblyPresets.saveSmartAssemblyPreset(session, normalizePositiveInteger(assemblyID), String(name ?? ""), String(description ?? "")));
    }
    Handle_rename_assembly_preset(args, session) {
        const [assemblyID, presetID, name, description] = unpackArgs(args);
        return buildPresetResult(assemblyPresets.renameSmartAssemblyPreset(session, normalizePositiveInteger(assemblyID), String(presetID ?? ""), String(name ?? ""), description === undefined ? undefined : String(description ?? "")));
    }
    Handle_delete_assembly_preset(args, session) {
        const [assemblyID, presetID] = unpackArgs(args);
        return buildPresetResult(assemblyPresets.deleteSmartAssemblyPreset(session, normalizePositiveInteger(assemblyID), String(presetID ?? "")));
    }
    async Handle_preview_assembly_preset(args, session) {
        const [assemblyID, presetID] = unpackArgs(args);
        return buildPresetResult(await assemblyPresets.previewSmartAssemblyPreset(session, normalizePositiveInteger(assemblyID), String(presetID ?? "")));
    }
    async Handle_apply_assembly_preset(args, session) {
        const [assemblyID, presetID, token] = unpackArgs(args);
        const itemID = normalizePositiveInteger(assemblyID);
        const result = await assemblyPresets.applySmartAssemblyPreset(session, itemID, String(presetID ?? ""), String(token ?? ""));
        if (!result.success)
            return buildPresetResult(result);
        if (result.data.changed)
            notifyAssemblyFittingChanged(itemID, result.data, session);
        return buildPresetResult({ ...result, data: {
                assemblyID: itemID, revision: result.data.state.revision, preset: result.data.preset,
            } });
    }
    async Handle_get_assembly_fitted_chemistry_storage_inventory(args, session) {
        const [assemblyID, moduleID, storageID] = unpackArgs(args).map(normalizePositiveInteger);
        const { nativeChemistry3712181Value, nativeChemistry3767371Value, throwChemistryError } = require("./digitalChemistryService");
        try {
            const { listSmartAssemblyFittedChemistryStorage } = require("./digitalChemistry3712181Runtime");
            const native = require("./raspBerth3767371").isRaspBerth3767371Profile()
                ? nativeChemistry3767371Value : nativeChemistry3712181Value;
            return native(await listSmartAssemblyFittedChemistryStorage(session, assemblyID, moduleID, storageID));
        }
        catch (error) {
            return throwChemistryError(error);
        }
    }
    Handle_get_chemistry_hardpoint(args, session) {
        const [hostID, moduleID] = unpackArgs(args);
        return withChemistryHardpoint(hostID, moduleID, session, (host, itemID) => require("./digitalChemistry3712181Hardpoints").getChemistryHardpointSnapshot(session, host, itemID));
    }
    Handle_edit_chemistry_hardpoint(args, session) {
        const [hostID, moduleID, slot_id, operation, expected_revision, source_item_id] = unpackArgs(args);
        return withChemistryHardpoint(hostID, moduleID, session, (host, itemID) => require("./digitalChemistry3712181Hardpoints").editChemistryHardpoint(session, host, itemID, {
            slot_id, operation, expected_revision, source_item_id,
        }));
    }
    async _setLocalAssemblyFittingPower(args, session, expectedTypeID) {
        const [assemblyID, online] = unpackArgs(args);
        let result;
        try {
            result = typeof online === "boolean"
                ? await require("./deploymentRuntime").setLocalAssemblyFittingPower(session, normalizePositiveInteger(assemblyID), online, expectedTypeID)
                : { success: false, errorMsg: "INVALID_ASSEMBLY_STATE" };
        }
        catch (error) {
            result = { success: false, errorMsg: error.code || "ASSEMBLY_STATE_UNAVAILABLE" };
        }
        return buildPresetResult(result.success
            ? { success: true, diagnostics: [], data: { assembly_status: result.data.assemblyStatus } }
            : { success: false, diagnostics: [{ code: "item_unavailable", severity: "blocker",
                        params: { reason: result.errorMsg } }] });
    }
    Handle_set_local_assembly_fitting_power(args, session) {
        return this._setLocalAssemblyFittingPower(args, session);
    }
    Handle_set_field_storage_fitting_power(args, session) {
        return this._setLocalAssemblyFittingPower(args, session, 87566);
    }
    Handle_take_command(args, session) {
        const [requestedItemID] = unpackArgs(args);
        const owned = resolveOwnedCreationItem(requestedItemID, session);
        const config = require("../../config");
        if (usesFrontierNativeDestinyWireProfile({
            compatibilityProfile: config.clientCompatibilityProfile,
            clientBuild: config.clientBuild,
        })) {
            // The native Frontier Board menu uses take_command as its session-change
            // callback. An ownership acknowledgement never changes the native ego.
            // Keep all boarding authority (grid, range, occupancy and handoff) in
            // the same transition used by ship.Board.
            const template = owned && require("./creationStaticData")
                .getCreationTemplateForItem(owned.item);
            if (!owned || !template ||
                normalizePositiveInteger(template.typeID ?? template._key) !== Number(owned.item.typeID)) {
                throwCreationError(CREATION_ERROR_UNKNOWN);
            }
            let result;
            try {
                result = require("../../space/transitions").boardSpaceShip(session, owned.item.itemID);
            }
            catch (error) {
                if (error && error.machoErrorResponse)
                    throw error;
                log.warn(`[creation] take_command failed ship=${owned.item.itemID} reason=BOARD_EXCEPTION`);
                throwCreationError(CREATION_ERROR_GENERIC);
            }
            if (!result || result.success !== true) {
                log.warn(`[creation] take_command rejected ship=${owned.item.itemID} ` +
                    `reason=${result && result.errorMsg || "BOARD_FAILED"}`);
                // Native PerformSessionChange restores its cooldown only on an
                // exception. Returning false would silently leave the old ego active.
                throwCreationError(CREATION_BOARDING_DENIALS.has(String(result && result.errorMsg))
                    ? "CreationError_AccessDenied" : CREATION_ERROR_GENERIC);
            }
            log.info(`[creation] take_command boarded ship=${owned.item.itemID}`);
            return true;
        }
        log.info(`[creation] take_command ship=${normalizePositiveInteger(requestedItemID)} ` +
            `accepted=${Boolean(owned)}`);
        return Boolean(owned);
    }
    Handle_set_power_state(args, session) {
        const [requestedItemID, poweredOff] = unpackArgs(args);
        const owned = resolveOwnedCreationItem(requestedItemID, session);
        if (!owned) {
            throwCreationError(CREATION_ERROR_UNKNOWN);
        }
        const result = setCreationPowerState(owned.item, owned.characterID, poweredOff === true, session);
        throwCreationResourceBudgetError(result);
        log.info(`[creation] set_power_state ship=${owned.item.itemID} ` +
            `poweredOff=${poweredOff === true} accepted=${result.success === true}`);
        if (result.success === true && session && session._space) {
            const spaceRuntime = require(path.join(__dirname, "../../space/runtime"));
            spaceRuntime.refreshShipDerivedState(session, {
                broadcast: true,
            });
        }
        return result.success === true
            ? buildServerTimeResult(getSessionFileTime(session))
            : false;
    }
    /**
     * activate_ability(creation_id, module_item_id, ability_id, **params).
     * Ability arguments arrive as marshalled kwargs; dispatch is registry
     * driven so only abilities with a complete handler (and advertised on the
     * module) can execute. Successful abilities return a dict carrying
     * server_time plus any ability-specific payload (e.g. scan_response).
     */
    Handle_activate_ability(args, session, kwargs) {
        const values = unpackArgs(args);
        const requestedItemID = normalizePositiveInteger(values[0]);
        const moduleItemID = normalizePositiveInteger(values[1]);
        const ability = normalizeAbilityId(values[2]);
        const assembly = assemblyFitting.isSmartAssemblyFittingTarget(requestedItemID)
            ? assemblyFitting.resolveSmartAssemblyFittingHost(session, requestedItemID) : null;
        const owned = assembly ? assembly.data : resolveOwnedCreationItem(requestedItemID, session);
        if (!owned) {
            log.warn(`[creation] activate_ability rejected ship=${requestedItemID} ` +
                `module=${moduleItemID} ability=${ability || "<empty>"} reason=CREATION_NOT_FOUND`);
            throwCreationError(CREATION_ERROR_UNKNOWN);
        }
        const ensured = assembly ?? ensureCreationState(owned.item, owned.characterID);
        if (!ensured.success) {
            log.warn(`[creation] activate_ability rejected ship=${requestedItemID} ` +
                `module=${moduleItemID} ability=${ability} ` +
                `reason=${ensured.errorMsg || "CREATION_STATE_UNAVAILABLE"}`);
            const unknownCreation = [
                "CREATION_ITEM_NOT_OWNED",
                "CREATION_TEMPLATE_NOT_FOUND",
            ].includes(String(ensured.errorMsg || ""));
            throwCreationError(unknownCreation
                ? CREATION_ERROR_UNKNOWN
                : "CreationError_CannotActivate");
        }
        if (assembly && !assemblyFitting.findSmartAssemblyFittedModule(owned.item, moduleItemID)) {
            throwCreationError("CreationError_UnknownModule");
        }
        const dispatched = dispatchCreationAbility({
            ability,
            kwargs: normalizeAbilityKwargs(kwargs),
            session,
            creationContext: {
                item: ensured.data.item,
                state: ensured.data.state,
                template: assembly ? assembly.data.layout.template : ensured.data.template,
                assemblyHostID: assembly ? requestedItemID : undefined,
                characterID: owned.characterID,
            },
            moduleItemID,
        });
        const finish = (result) => {
            log.info(`[creation] activate_ability ship=${requestedItemID} ` +
                `module=${moduleItemID} ability=${ability} accepted=${result.success === true} ` +
                `reason=${result.success ? "OK" : result.errorMsg || "UNKNOWN"}`);
            if (result.success !== true) {
                // The 3.12 Creation client translates this exception into the
                // module-specific UI error. Returning false is not sufficient: the
                // modular Industry controller optimistically changes RUNNING state
                // after the RPC unless a CreationError is raised.
                throwCreationResourceBudgetError(result);
                throwCreationError(mapAbilityFailureToCreationError(result.errorMsg));
            }
            if (!assembly)
                recordCreationModuleEmission(session, requestedItemID);
            return buildCreationAbilityResponse(result.data || {}, session);
        };
        return dispatched && typeof dispatched.then === "function"
            ? dispatched.then(finish)
            : finish(dispatched);
    }
}
module.exports = CreationService;
module.exports.buildCreationAbilityResponse = buildCreationAbilityResponse;
module.exports.buildCreationSnapshot = buildCreationSnapshot;
module.exports.resolveOwnedCreation = resolveOwnedCreation;
module.exports.resolveOwnedCreationItem = resolveOwnedCreationItem;
module.exports.resolveActiveOwnedCreationItem = resolveActiveOwnedCreationItem;
module.exports.resolveSessionCharacterID = resolveSessionCharacterID;
//# sourceMappingURL=creationService.js.map