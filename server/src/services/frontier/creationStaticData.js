"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
const path = require("path");
const { TABLE, clearReferenceCache, readStaticRows, } = require(path.join(__dirname, "../_shared/referenceData"));
const CREATION_TABLES = Object.freeze([
    TABLE.CREATION_HARDPOINT_TYPES,
    TABLE.CREATION_MODULES,
    TABLE.CREATION_PARTS,
    TABLE.CREATION_TEMPLATES,
]);
let indexes = null;
function toInt(value, fallback = 0) {
    const numeric = Number(value);
    return Number.isFinite(numeric) ? Math.trunc(numeric) : fallback;
}
function cloneValue(value) {
    return value === undefined ? undefined : JSON.parse(JSON.stringify(value));
}
function indexRows(tableName) {
    return new Map(readStaticRows(tableName)
        .map((row) => [toInt(row && (row.typeID ?? row._key), 0), row])
        .filter(([typeID]) => typeID > 0));
}
function indexNamedRows(tableName) {
    return new Map(readStaticRows(tableName)
        .map((row) => [String(row && (row.hardpointType ?? row._key) || ""), row])
        .filter(([key]) => key.length > 0));
}
function getIndexes() {
    if (!indexes) {
        indexes = {
            hardpointTypes: indexNamedRows(TABLE.CREATION_HARDPOINT_TYPES),
            modules: indexRows(TABLE.CREATION_MODULES),
            parts: indexRows(TABLE.CREATION_PARTS),
            templates: indexRows(TABLE.CREATION_TEMPLATES),
        };
        const repair = require("./remoteRepair3712181Static").getRemoteRepair3712181Data();
        if (repair) {
            indexes.templates.set(repair.creationTemplate.typeID, repair.creationTemplate);
            for (const row of Object.values(repair.creationModules))
                indexes.modules.set(row.typeID, row);
            for (const row of Object.values(repair.creationParts))
                indexes.parts.set(row.typeID, row);
            for (const [name, row] of Object.entries(repair.hardpointTypes))
                indexes.hardpointTypes.set(name, row);
        }
        for (const { typeID, occupancy } of require("./heavyCreationModules3712181").getHeavyCreationModules3712181()) {
            indexes.modules.set(typeID, {
                _key: typeID,
                typeID,
                behavior: "industry",
                capability: "industry",
                occupancy,
                placement: { must_be_in_root: 0 },
                system: "stowage_crafting",
            });
        }
        const processor = require("./exotronicProcessor3712181").getExotronicProcessor3712181();
        if (processor) {
            const { typeID, occupancy } = processor;
            indexes.modules.set(typeID, {
                _key: typeID,
                typeID,
                behavior: "generic",
                occupancy,
                placement: { must_be_in_root: 0 },
                system: "engineering",
            });
        }
        const optionalInputUpgrade = require("./optionalInputUpgrade3712181").getOptionalInputUpgrade3712181();
        if (optionalInputUpgrade) {
            const { typeID, occupancy } = optionalInputUpgrade;
            indexes.modules.set(typeID, {
                _key: typeID,
                typeID,
                behavior: "generic",
                occupancy,
                placement: { must_be_in_root: 0 },
                system: "engineering",
            });
        }
    }
    return indexes;
}
function getCreationHardpointType(typeID) {
    return cloneValue(getIndexes().hardpointTypes.get(String(typeID || "")) || null);
}
function getCreationModule(typeID) {
    return cloneValue(getIndexes().modules.get(toInt(typeID, 0)) || null);
}
function getCapsuleCreation3712181(typeID) {
    if (toInt(typeID, 0) !== 670)
        return null;
    const config = require("../../config");
    if (![3712181, 3767371].includes(Number(config.clientBuild)) || config.clientCompatibilityProfile !== "frontier")
        return null;
    return require("./data/capsuleCreation3712181.json");
}
function getCreationModuleForTemplate(typeID, templateTypeID) {
    const capsule = getCapsuleCreation3712181(templateTypeID);
    if (capsule && !capsule.allowedModuleTypeIDs.includes(toInt(typeID, 0)))
        return null;
    const nativeModule = getCreationModule(typeID);
    if (nativeModule)
        return nativeModule;
    const legacyShips = require("./reflexCreationCandidate");
    if (!legacyShips.supportsLegacyShipCreationFitting() ||
        !legacyShips.isLegacyShipCreationType(templateTypeID))
        return null;
    const boxes = require("./legacyCreationBoxes3712181");
    return boxes.getLegacyCreationTurretModule(typeID) ||
        boxes.getLegacyCreationBoxModule(typeID, getCreationModule(boxes.LEGACY_CREATION_BOX_MESH_TYPE_ID));
}
function getCreationPart(typeID) {
    const id = toInt(typeID, 0);
    const row = getIndexes().parts.get(id);
    if (row)
        return cloneValue(row);
    const capsule = getCapsuleCreation3712181(id);
    if (capsule)
        return cloneValue(capsule.parts[id]);
    const legacyShips = require("./reflexCreationCandidate");
    if (!legacyShips.supportsLegacyShipCreationFitting())
        return null;
    return cloneValue(legacyShips.getLegacyShipCreationCandidate(id)?.parts[id] ?? null);
}
function getCreationTemplate(typeID) {
    return cloneValue(getIndexes().templates.get(toInt(typeID, 0)) || null);
}
function getCreationTemplateForComposition(typeID) {
    const template = getCreationTemplate(typeID);
    if (template)
        return template;
    const capsule = getCapsuleCreation3712181(typeID);
    if (capsule)
        return cloneValue(capsule.template);
    const legacyShips = require("./reflexCreationCandidate");
    if (!legacyShips.supportsLegacyShipCreationFitting())
        return null;
    return cloneValue(legacyShips.getLegacyShipCreationCandidate(toInt(typeID, 0))?.template ?? null);
}
function getCreationTemplateForItem(item) {
    const retailTemplate = getCreationTemplate(item?.typeID);
    if (retailTemplate)
        return retailTemplate;
    // Capsule fittings use the standard editor on assembled escape pods. Keep
    // the template out of the shipyard and generic ship-grant catalog.
    const capsule = getCapsuleCreation3712181(item?.typeID);
    if (capsule)
        return Number(item.singleton) === 0 ? null : cloneValue(capsule.template);
    const legacyShips = require("./reflexCreationCandidate");
    if (!legacyShips.supportsLegacyShipCreationFitting() || !legacyShips.isLegacyShipCreationType(item?.typeID)) {
        return null;
    }
    // In-space resource projections carry the inventory ID without customInfo.
    const hull = item.customInfo === undefined
        ? require("../inventory/itemStore").findShipItemById(item.itemID, { readOnly: true })
        : item;
    if (!legacyShips.isLegacyShipCreationFitting(hull))
        return null;
    const candidate = legacyShips.getLegacyShipCreationCandidate(Number(hull.typeID));
    return legacyShips.getLegacyShipCreationRevision(hull) === candidate?.revision
        ? cloneValue(candidate?.template ?? null)
        : null;
}
function isCreationModuleType(typeID) {
    return getIndexes().modules.has(toInt(typeID, 0));
}
function resetCreationStaticDataForTests() {
    indexes = null;
    clearReferenceCache(CREATION_TABLES);
}
module.exports = {
    CREATION_TABLES,
    getCapsuleCreation3712181,
    getCreationHardpointType,
    getCreationModule,
    getCreationModuleForTemplate,
    getCreationPart,
    getCreationTemplate,
    getCreationTemplateForComposition,
    getCreationTemplateForItem,
    isCreationModuleType,
    resetCreationStaticDataForTests,
};
//# sourceMappingURL=creationStaticData.js.map