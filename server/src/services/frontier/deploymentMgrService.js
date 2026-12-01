"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
const BaseService = require("../baseService");
const { buildDict, buildList } = require("../_shared/serviceHelpers");
const { throwWrappedUserError } = require("../../common/machoErrors");
const log = require("../../utils/logger");
const { MINI_BERTH_TYPE_ID, LEGACY_MINI_BERTH_PROFILE_BLUEPRINT_IDS, LOCAL_SHIPYARD_FACILITY_TYPE_IDS, localShipyardProductionEnabled, usesLocalShipyardProfile, } = require("./localShipyard3712181");
const { SHELTER_TYPE_IDS } = require("./shelterInventoryRuntime");
const { usesLocalSmartAssemblyBuildCatalog } = require("./smartAssemblyBuildCatalog3712181");
const { isRaspBerth3767371Profile, RASP_BERTH_TYPE_ID } = require("./raspBerth3767371");
const config = require("../../config");
const ERROR_MESSAGES = Object.freeze({
    ASSEMBLY_CREATE_FAILED: "The assembly could not be created in the current ballpark.",
    ASSEMBLY_PLACEMENT_OCCUPIED: "That placement overlaps an existing assembly or construction site.",
    ASSEMBLY_TYPE_NOT_FOUND: "This client build does not contain the requested assembly type.",
    ASSEMBLY_TYPE_NOT_SUPPORTED: "This assembly cannot be deployed by the local Frontier server yet.",
    BUILDING_PACK_REQUIRED: "The required building pack has not been claimed.",
    CONSTRUCTION_SITE_TYPE_NOT_FOUND: "The construction-depot type is absent from this client build.",
    DEPLOYMENT_TOO_FAR: "The construction site must be placed within range of your ship.",
    INSUFFICIENT_PLACEMENT_MATERIALS: "You do not have the required placement materials in your ship cargo or personal inventory.",
    INVALID_DEPLOYMENT_PLACEMENT: "The client supplied an invalid construction-site position.",
    NOT_IN_SPACE: "You must be in space to place a construction site.",
    SHIP_NOT_IN_SPACE: "Your active ship is not available in the current ballpark.",
    TOO_MANY_CONSTRUCTION_SITES: "You already have the maximum number of active construction sites.",
});
function throwDeploymentError(result) {
    const reason = String(result && result.errorMsg || "DEPLOYMENT_FAILED");
    throwWrappedUserError("CustomNotify", {
        notify: ERROR_MESSAGES[reason] || `Construction request failed: ${reason}`,
    });
}
function getDeploymentRuntime() {
    return require("./deploymentRuntime");
}
function buildShipyardFacilityEntries(facility, legacyMiniProfile = false) {
    const blueprints = facility.blueprints
        .filter(blueprint => !legacyMiniProfile || LEGACY_MINI_BERTH_PROFILE_BLUEPRINT_IDS.includes(blueprint.blueprint_id))
        .map(blueprint => buildDict([
        ["blueprint_id", blueprint.blueprint_id],
        ["run_time", blueprint.run_time],
        ["content_hash", blueprint.content_hash],
        ...(legacyMiniProfile ? [] : [["primary_type_id", blueprint.primary_type_id]]),
        ...["inputs", "outputs"].map(side => [side, buildDict(Object.entries(blueprint[side]).map(([typeID, slot]) => [Number(typeID), buildDict(Object.entries(slot))]))]),
    ]));
    return [
        ["facility_type_id", facility.typeID],
        ["build_enabled", facility.buildEnabled],
        ["production_enabled", facility.productionEnabled],
        ["blueprints", buildList(blueprints)],
    ];
}
class DeploymentMgrService extends BaseService {
    constructor() {
        super("deploymentMgr");
    }
    Handle_get_claimed_packs(args, session) {
        return buildList(require("./frontierClaimsRuntime").getFrontierClaimsRuntime().getClaimedPacks(session));
    }
    Handle_get_local_smart_assembly_build_catalog(_args, session) {
        const characterID = Number(session?.characterID || session?.charid);
        if (!Number.isSafeInteger(characterID) || characterID <= 0)
            return null;
        const use3712181Catalog = usesLocalSmartAssemblyBuildCatalog();
        const offerRaspBerth = isRaspBerth3767371Profile(config) && config.frontierLocalShipyardEnabled === true;
        if (!use3712181Catalog && !offerRaspBerth)
            return null;
        const deployment = getDeploymentRuntime();
        const claims = require("./frontierClaimsRuntime").getFrontierClaimsRuntime();
        const berth = offerRaspBerth ? deployment.getBuildDefinition(RASP_BERTH_TYPE_ID) : null;
        const definitions = use3712181Catalog ? deployment.listAssemblyDefinitions() : berth ? [berth] : [];
        return buildList(definitions.map(definition => {
            const typeID = definition.assemblyTypeID;
            const siteTypeID = deployment.isConstructionDepotExemptAssemblyType(typeID) ? 0 : definition.constructionSiteTypeID;
            return buildDict([
                ["type_id", typeID],
                ["construction_site_type_id", siteTypeID],
                ["construction_cost", buildDict(Object.entries(definition.constructionCost)
                        .map(([materialTypeID, quantity]) => [Number(materialTypeID), quantity]))],
                ["build_enabled", claims.canBuild(session, typeID)],
                ...(deployment.usesNetworkNodePlacementMode(typeID) ? [["uses_network_node_placement_mode", true]] : []),
            ]);
        }));
    }
    Handle_get_local_construction_site_details(args, session) {
        const itemID = Number(args?.[0]);
        if (!Number.isSafeInteger(itemID) || itemID <= 0)
            return null;
        const details = getDeploymentRuntime().getLocalConstructionSiteDetails(session, itemID);
        return details ? buildDict([
            ["assembly_type_id", details.assemblyTypeID],
            ["construction_site_type_id", details.constructionSiteTypeID],
            ["construction_cost", buildDict(Object.entries(details.constructionCost)
                    .map(([typeID, quantity]) => [Number(typeID), quantity]))],
        ]) : null;
    }
    Handle_get_local_construction_site_render_types(args, session) {
        const entries = getDeploymentRuntime().getLocalConstructionSiteRenderTypes(session, args?.[0]);
        return entries ? buildDict(entries) : null;
    }
    Handle_get_local_shipyard_profile(_args, session) {
        const characterID = Number(session?.characterID || session?.charid);
        if (!Number.isSafeInteger(characterID) || characterID <= 0 || !usesLocalShipyardProfile())
            return null;
        const productionEnabled = localShipyardProductionEnabled();
        const claims = require("./frontierClaimsRuntime").getFrontierClaimsRuntime();
        const { getLocalShipyardBlueprints } = require("./industryBlueprints");
        const facilities = LOCAL_SHIPYARD_FACILITY_TYPE_IDS.map(typeID => ({
            typeID,
            buildEnabled: claims.canBuild(session, typeID),
            productionEnabled,
            blueprints: getLocalShipyardBlueprints(typeID),
        }));
        const miniBerth = facilities.find(facility => facility.typeID === MINI_BERTH_TYPE_ID);
        return buildDict([
            ...buildShipyardFacilityEntries(miniBerth, true),
            ["facilities", buildList(facilities.map(facility => buildDict(buildShipyardFacilityEntries(facility))))],
            ["shelters", buildList(SHELTER_TYPE_IDS.map(typeID => buildDict([
                    ["facility_type_id", typeID],
                    ["build_enabled", claims.canBuild(session, typeID)],
                ])))],
        ]);
    }
    Handle_build_deployable(args, session) {
        const typeID = Number(args && args[0]) || 0;
        if (!require("./frontierClaimsRuntime").getFrontierClaimsRuntime().canBuild(session, typeID)) {
            throwDeploymentError({ errorMsg: "BUILDING_PACK_REQUIRED" });
        }
        const result = getDeploymentRuntime().buildDeployable(session, typeID, args && args[1], args && args[2]);
        if (!result || result.success !== true) {
            const details = result && result.data && typeof result.data === "object"
                ? result.data
                : {};
            const placementDetails = Number.isFinite(Number(details.deploymentDistance))
                ? ` distance=${Number(details.deploymentDistance).toFixed(1)}` +
                    ` limit=${Number(details.maxDeploymentDistance || 0).toFixed(1)}` +
                    ` frame=${details.positionFrame || "unknown"}` +
                    ` anchor=${details.buildAnchor || "unknown"}`
                : "";
            log.info(`[deploymentMgr] build_deployable rejected char=${session && session.characterID} ` +
                `type=${typeID} reason=${result && result.errorMsg || "UNKNOWN"}` +
                placementDetails);
            throwDeploymentError(result);
        }
        return null;
    }
    Handle_cancel_construction(args, session) {
        const itemID = Number(args && args[0]) || 0;
        const result = getDeploymentRuntime().cancelConstruction(session, itemID);
        if (!result || result.success !== true) {
            throwDeploymentError(result);
        }
        return null;
    }
}
module.exports = DeploymentMgrService;
//# sourceMappingURL=deploymentMgrService.js.map