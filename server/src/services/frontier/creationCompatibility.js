"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
const { buildDict, buildList, unwrapMarshalValue, } = require("../_shared/serviceHelpers");
const NATIVE_CREATION_VELOCITY_PER_THRUST = 2.0e-7;
// Stillness 3712181 converts every snapshot ability to its native AbilityId
// enum. Adapter-only RPCs remain registered on the server for direct calls.
const NATIVE_3712181_CREATION_ABILITY_IDS = new Set([
    "activate_effect",
    "deactivate_effect",
    "online",
    "offline",
    "power",
    "manage",
    "reload",
    "unload",
    "inventory_open",
    "inventory_deposit",
    "inventory_withdraw",
    "inventory_transfer",
    "inventory_jettison",
    "industry_load_blueprint",
    "industry_start_production",
    "industry_discontinue_production",
    "industry_deposit_input",
    "industry_withdraw_input",
    "industry_withdraw_output",
    "industry_withdraw_to_jettison_input",
    "industry_withdraw_to_jettison_output",
    "digital_chemistry_list_recipes",
    "digital_chemistry_preview",
    "digital_chemistry_start",
    "digital_chemistry_list_jobs",
    "digital_chemistry_discontinue",
    "digital_chemistry_complete",
    "digital_chemistry_jettison",
    "directional_scan",
    "iff_reconfigure",
    "deploy",
]);
function normalizePositiveInteger(value) {
    const numeric = Number(unwrapMarshalValue(value));
    return Number.isSafeInteger(numeric) && numeric > 0 ? numeric : 0;
}
function resolveSessionCharacterID(session) {
    return normalizePositiveInteger(session && (session.characterID || session.charID || session.charid));
}
function toFiniteNumber(value, fallback = 0) {
    const numeric = Number(value);
    return Number.isFinite(numeric) ? numeric : fallback;
}
function buildRotation(value, includeW = false) {
    const source = value && typeof value === "object" ? value : {};
    const entries = [
        ["x", toFiniteNumber(source.x, 0)],
        ["y", toFiniteNumber(source.y, 0)],
        ["z", toFiniteNumber(source.z, 0)],
    ];
    if (includeW) {
        entries.push(["w", toFiniteNumber(source.w, 1)]);
    }
    return buildDict(entries);
}
function usesStructuredCreationLayout(options = {}) {
    const config = require("../../config");
    return [3693609, 3712181].includes(Number(options.clientBuild ?? config.clientBuild)) &&
        String(options.compatibilityProfile ?? config.clientCompatibilityProfile).trim().toLowerCase() === "frontier";
}
function usesNativeCreationPowerModel() {
    const config = require("../../config");
    return [3693609, 3712181].includes(Number(config.clientBuild)) &&
        String(config.clientCompatibilityProfile).trim().toLowerCase() === "frontier";
}
function creationPartID(value) {
    const id = Number(unwrapMarshalValue(value));
    if (!Number.isSafeInteger(id) || id < 0)
        throw new TypeError("Creation part ID must be a nonnegative integer");
    return id;
}
function targetPosition(value) {
    const position = Array.isArray(value) ? { x: value[0], y: value[1], z: value[2] } : value;
    if (!position || ![position.x, position.y, position.z].every(Number.isFinite)) {
        throw new TypeError("Creation position requires three finite coordinates");
    }
    return buildDict([["x", position.x], ["y", position.y], ["z", position.z]]);
}
function buildCreationLayout(template, options = {}) {
    const parts = template && template.parts && typeof template.parts === "object"
        ? template.parts
        : null;
    if (!parts) {
        return buildDict([]);
    }
    const structured = usesStructuredCreationLayout(options);
    const entries = Object.entries(parts)
        .map(([rawPartID, part]) => {
        const partID = structured ? creationPartID(rawPartID) : normalizePositiveInteger(rawPartID);
        const position = Array.isArray(part && part.position) ? part.position : [];
        const rotation = Array.isArray(part && part.rotation) ? part.rotation : [];
        if (!partID && !structured) {
            return null;
        }
        if (structured) {
            const typeID = normalizePositiveInteger(part && part.type_id);
            if (!typeID)
                throw new TypeError("Creation layout requires the authored part type_id");
            return [partID, buildDict([
                    ["type_id", typeID], ["position", targetPosition(position)],
                    ["rotation", buildRotation({ x: rotation[0], y: rotation[1], z: rotation[2], w: rotation[3] }, true)],
                    ["mirrored", part.mirrored === true],
                ])];
        }
        return [
            partID,
            buildDict([
                ["graphic_id", normalizePositiveInteger(part && part.graphic_id)],
                ["x", toFiniteNumber(position[0], 0)],
                ["y", toFiniteNumber(position[1], 0)],
                ["z", toFiniteNumber(position[2], 0)],
                ["rotation", buildRotation({
                        x: rotation[0],
                        y: rotation[1],
                        z: rotation[2],
                        w: rotation[3],
                    }, true)],
            ]),
        ];
    })
        .filter(Boolean)
        .sort((left, right) => left[0] - right[0]);
    return buildDict([["parts", buildDict(entries)]]);
}
function buildCreationModules(state, options = {}) {
    const config = require("../../config");
    const usesNative3712181Abilities = Number(options?.clientBuild ?? config.clientBuild) === 3712181 &&
        String(options?.compatibilityProfile ?? config.clientCompatibilityProfile).trim().toLowerCase() === "frontier";
    const resolveLoadedCharge = options && typeof options.getLoadedCharge === "function"
        ? options.getLoadedCharge
        : () => null;
    return buildDict((Array.isArray(state && state.modules) ? state.modules : [])
        .map((module) => {
        const moduleItemID = normalizePositiveInteger(module && module.itemID);
        const loaded = resolveLoadedCharge(moduleItemID) || null;
        const loadedTypeID = normalizePositiveInteger(loaded && (loaded.typeID ?? loaded.type_id)) || null;
        const loadedCount = normalizePositiveInteger(loaded && (loaded.quantity ?? loaded.count ?? loaded.loaded_count));
        const abilities = (Array.isArray(module && module.abilities) ? module.abilities : [])
            .map(String);
        return [
            moduleItemID,
            buildDict([
                ["item_id", normalizePositiveInteger(module && module.itemID)],
                ["type_id", normalizePositiveInteger(module && module.typeID)],
                ["abilities", buildList(usesNative3712181Abilities
                        ? abilities.filter(ability => NATIVE_3712181_CREATION_ABILITY_IDS.has(ability))
                        : abilities)],
                ["loaded_type_id", loadedTypeID],
                ["loaded_count", loadedCount],
            ]),
        ];
    })
        .filter(([itemID]) => itemID > 0)
        .sort((left, right) => left[0] - right[0]));
}
function buildInteriorPlacements(state, options = {}) {
    const structured = usesStructuredCreationLayout(options);
    return buildDict((Array.isArray(state && state.interiorPlacements)
        ? state.interiorPlacements
        : [])
        .map((placement) => [
        normalizePositiveInteger(placement && placement.itemID),
        buildDict([
            ["part_id", structured ? creationPartID(placement && placement.partID) : normalizePositiveInteger(placement && placement.partID)],
            ...(structured ? [["position", targetPosition(placement)]] : [
                ["x", toFiniteNumber(placement && placement.x, 0)],
                ["y", toFiniteNumber(placement && placement.y, 0)],
                ["z", toFiniteNumber(placement && placement.z, 0)],
            ]),
            ["rotation", buildRotation(placement && placement.rotation)],
        ]),
    ])
        .filter(([itemID]) => itemID > 0)
        .sort((left, right) => left[0] - right[0]));
}
function buildHardpoints(state, options = {}) {
    const structured = usesStructuredCreationLayout(options);
    return buildList((Array.isArray(state && state.hardpoints) ? state.hardpoints : [])
        .map((hardpoint) => buildDict([
        ["interior_item_id", normalizePositiveInteger(hardpoint && hardpoint.interiorItemID)],
        ["hardpoint_index", Math.max(0, Number(hardpoint && hardpoint.hardpointIndex) || 0)],
        ["creation_id", normalizePositiveInteger(hardpoint && hardpoint.creationID)],
        ["part_id", structured ? creationPartID(hardpoint && hardpoint.partID) : normalizePositiveInteger(hardpoint && hardpoint.partID)],
        ...(structured ? [["position", targetPosition(hardpoint)]] : [
            ["x", toFiniteNumber(hardpoint && hardpoint.x, 0)],
            ["y", toFiniteNumber(hardpoint && hardpoint.y, 0)],
            ["z", toFiniteNumber(hardpoint && hardpoint.z, 0)],
        ]),
        ["rotation", buildRotation(hardpoint && hardpoint.rotation, true)],
        ["attached_item_id", normalizePositiveInteger(hardpoint && hardpoint.attachedItemID) || null],
    ])));
}
function buildCreationSnapshot(item, characterID, state = null, template = null, options = {}) {
    return buildDict([
        ["item_id", item.itemID],
        ["type_id", item.typeID],
        ["owner_id", item.ownerID || characterID],
        ["access_control", buildDict([["default", "owner"]])],
        ["layout", state && template ? buildCreationLayout(template, options) : buildDict([])],
        ["modules", state ? buildCreationModules(state, options) : buildDict([])],
        ["interior_placements", state ? buildInteriorPlacements(state, options) : buildDict([])],
        ["hardpoints", state ? buildHardpoints(state, options) : buildList([])],
    ]);
}
function buildCreationDiagnostic(diagnostic = {}) {
    return buildDict([
        ["code", String(diagnostic.code || "invalid_post_commit_state")],
        ["severity", String(diagnostic.severity || "blocker")],
        ["moduleItemID", normalizePositiveInteger(diagnostic.moduleItemID) || null],
        ["changeOp", diagnostic.changeOp == null ? null : String(diagnostic.changeOp)],
        ["retryAt", diagnostic.retryAt == null ? null : diagnostic.retryAt],
        ["params", buildDict(Object.entries(diagnostic.params && typeof diagnostic.params === "object"
                ? diagnostic.params
                : {}))],
    ]);
}
module.exports = {
    NATIVE_CREATION_VELOCITY_PER_THRUST,
    buildCreationDiagnostic,
    buildCreationLayout,
    buildCreationModules,
    buildCreationSnapshot,
    buildHardpoints,
    buildInteriorPlacements,
    normalizePositiveInteger,
    resolveSessionCharacterID,
    usesNativeCreationPowerModel,
    usesStructuredCreationLayout,
};
//# sourceMappingURL=creationCompatibility.js.map