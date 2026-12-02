"use strict";

const crypto = require("node:crypto");
const config = require("../../config");
const staticData = require("./industryStaticData.json");
const {
  RUNNER_BLUEPRINT_ID,
  RUNNER_HULL_TYPE_ID,
  getLocalShipyardRecipeDefinition,
  getLocalShipyardBlueprintIDs,
  isLocalShipyardPolicyType,
  localShipyardProductionEnabled,
  usesLocalShipyardProfile,
} = require("./localShipyard3712181");
const { getCreationShipyardHullTypeID } = require("./creationShipyardRecipes3712181");

// Extracted with the client's native industry_*Loader modules, build 3502403.
// Source resource hashes live alongside the authored rows in the JSON file.
const INDUSTRY_INFO_KEY = "evejsFrontierIndustry";
const SWITCHABLE_FACILITY_TYPES_3767371 = new Set([87119, 88067]);
const CHEMISTRY_ONLY_PRODUCTION_TYPES_3712181 = new Set([
  87119, 87120, 87161, 87162, 88063, 88064, 88067, 88068, 91978, 95302, 95486,
]);
const FRONTIER_INDUSTRY_FACILITY_TYPE_IDS = new Set(
  Object.keys(staticData.facilities).map(Number),
);

function isPositiveInteger(value) {
  return Number.isSafeInteger(value) && value > 0;
}

function isIndustryFacilityType(typeID) {
  return FRONTIER_INDUSTRY_FACILITY_TYPE_IDS.has(Number(typeID));
}

function constructItemSlots(items, maxRuns) {
  return Object.fromEntries(items.map((item) => [item.typeID, {
    // Match Python's json.dumps(sort_keys=True) for FacilityBlueprint.content_hash.
    max_storable_quantity: item.quantity * maxRuns,
    quantity_per_run: item.quantity,
    type_id: item.typeID,
  }]));
}

function getStoredBlueprintForFacility(facilityTypeID, blueprintID,
  localBuild = Number(config.clientBuild) === 3712181 ? 3712181 : undefined) {
  const numericFacilityTypeID = Number(facilityTypeID);
  const numericBlueprintID = Number(blueprintID);
  if (!isPositiveInteger(numericBlueprintID)) {
    return null;
  }
  const localRecipe = localBuild === undefined ? null :
    getLocalShipyardRecipeDefinition(numericFacilityTypeID, numericBlueprintID, localBuild);
  const configuration = localRecipe?.configuration ?? staticData.facilities[numericFacilityTypeID]?.blueprints.find(
    (entry) => entry.blueprintID === numericBlueprintID,
  );
  const source = localRecipe?.source ?? staticData.blueprints[numericBlueprintID];
  if (!configuration || !source) {
    return null;
  }
  // Python sorts integer item-type keys numerically. JavaScript's object key
  // enumeration gives the same order for the client's positive type IDs.
  const blueprint = {
    blueprint_id: numericBlueprintID,
    inputs: constructItemSlots(source.inputs, configuration.maxInputRuns),
    outputs: constructItemSlots(source.outputs, configuration.maxOutputRuns),
    run_time: source.runTime,
  };
  return {
    ...blueprint,
    content_hash: getBlueprintContentHash(blueprint),
  };
}

function getBlueprintForFacility(facilityTypeID, blueprintID, facility = null) {
  const numericFacilityTypeID = Number(facilityTypeID);
  const numericBlueprintID = Number(blueprintID);
  const localShipyard = isLocalShipyardPolicyType(numericFacilityTypeID);
  const converted = CHEMISTRY_ONLY_PRODUCTION_TYPES_3712181.has(numericFacilityTypeID);
  const build = Number(config.clientBuild);
  // Converted facilities start new work in Digital Chemistry.
  // Stored Industry definitions still support paid runs and escrow recovery.
  if (config.clientCompatibilityProfile === "frontier") {
    if (build === 3712181 && (converted || localShipyard)) return null;
    if (build === 3767371) {
      const chemistryEnabled = localShipyard ? localShipyardProductionEnabled()
        : converted && (config.frontier3767371RetailChemistryEnabled === true || hasFacilityChemistryMode(facility));
      return chemistryEnabled ? null : getStoredBlueprintForFacility(numericFacilityTypeID, numericBlueprintID);
    }
  }
  if (!localShipyard) {
    return getStoredBlueprintForFacility(numericFacilityTypeID, numericBlueprintID);
  }
  if (!localShipyardProductionEnabled() || !getLocalShipyardBlueprintIDs(numericFacilityTypeID).includes(numericBlueprintID)) {
    return null;
  }
  return getValidatedLocalShipyardBlueprint(numericFacilityTypeID, numericBlueprintID);
}

function listBlueprintsForFacility(facilityTypeID, facility = null) {
  const typeID = Number(facilityTypeID);
  const blueprintIDs = Number(config.clientBuild) === 3712181 && isLocalShipyardPolicyType(typeID)
    ? getLocalShipyardBlueprintIDs(typeID) :
    staticData.facilities[typeID]?.blueprints.map(assignment => assignment.blueprintID) || [];
  return blueprintIDs.map(blueprintID => getBlueprintForFacility(typeID, blueprintID, facility)).filter(Boolean).map(withPrimaryTypeID);
}

function withPrimaryTypeID(blueprint) {
  const blueprintID = blueprint.blueprint_id;
  const primaryTypeID = blueprintID === RUNNER_BLUEPRINT_ID ? RUNNER_HULL_TYPE_ID :
    getCreationShipyardHullTypeID(blueprintID) ?? staticData.blueprints[blueprintID].primaryTypeID;
  return { ...blueprint, primary_type_id: primaryTypeID };
}

// The stage still needs display metadata for a selected or paid recipe after
// disabling new work. Production admission uses getBlueprintForFacility.
function getLocalShipyardBlueprints(facilityTypeID) {
  return getLocalShipyardBlueprintIDs(facilityTypeID)
    .map(blueprintID => getValidatedLocalShipyardBlueprint(facilityTypeID, blueprintID)).filter(Boolean).map(withPrimaryTypeID);
}

function getValidatedLocalShipyardBlueprint(facilityTypeID, blueprintID) {
  const localBuild = usesLocalShipyardProfile() ? Number(config.clientBuild) : undefined;
  const blueprint = getStoredBlueprintForFacility(facilityTypeID, blueprintID, localBuild);
  const { getItemMetadata } = require("../inventory/itemStore");
  const facility = getItemMetadata(facilityTypeID);
  if (!blueprint || facility.categoryID !== 22 || facility.groupID !== 4848 ||
      Object.keys(blueprint.inputs).some(typeID => getItemMetadata(Number(typeID)).groupID <= 0) ||
      Object.keys(blueprint.outputs).some(typeID => getItemMetadata(Number(typeID)).categoryID !== 6)) {
    return null;
  }
  const hullTypeID = getCreationShipyardHullTypeID(blueprintID);
  if (hullTypeID !== null) {
    const template = require("./creationStaticData").getCreationTemplate(hullTypeID);
    if (getItemMetadata(hullTypeID).groupID !== 5128 ||
        Number(template?.typeID ?? template?._key) !== hullTypeID ||
        !Object.keys(template?.parts || {}).length || !template?.interior_modules?.length) {
      return null;
    }
  }
  return blueprint;
}

function getBlueprintContentHash(blueprint) {
  const slots = side => Object.fromEntries(Object.entries<any>(blueprint[side]).map(([typeID, slot]) =>
    [typeID, { max_storable_quantity: slot.max_storable_quantity,
      quantity_per_run: slot.quantity_per_run, type_id: slot.type_id }]));
  return crypto.createHash("sha256").update(JSON.stringify({ blueprint_id: blueprint.blueprint_id,
    inputs: slots("inputs"), outputs: slots("outputs"), run_time: blueprint.run_time }), "utf8").digest("hex");
}

function parseCustomInfo(value) {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return { ...value };
  }
  const text = String(value ?? "");
  if (!text.trim()) {
    return {};
  }
  try {
    const parsed = JSON.parse(text);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      return parsed;
    }
  } catch (_) {
    // Older items also store free-form text here. Preserve it when adding state.
  }
  return { legacyCustomInfo: text };
}

function isSwitchableIndustryType3767371(typeID) {
  return SWITCHABLE_FACILITY_TYPES_3767371.has(typeID);
}

function hasFacilityChemistryMode(facility) {
  return isSwitchableIndustryType3767371(facility?.typeID) &&
    parseCustomInfo(facility.customInfo)[INDUSTRY_INFO_KEY]?.mode === "chemistry";
}

function withFacilityChemistryMode(facility) {
  const info = parseCustomInfo(facility.customInfo);
  info[INDUSTRY_INFO_KEY] = { ...info[INDUSTRY_INFO_KEY], mode: "chemistry" };
  return JSON.stringify(info);
}

function getSelectedBlueprint(item, requestedLaneID = 1, options: { admitNewWork?: boolean } = {}) {
  const laneID = Number(requestedLaneID);
  if (!Number.isSafeInteger(laneID) || laneID <= 0) return null;
  const state = parseCustomInfo(item?.customInfo)[INDUSTRY_INFO_KEY];
  const laneBlueprintID = state?.lanes?.[String(laneID)]?.blueprintID;
  // The original single-lane field remains the lane-one projection so older
  // clients, dApps and chain snapshots keep their established contract.
  const blueprintID = laneBlueprintID ?? (laneID === 1 ? state?.blueprintID : null);
  return options.admitNewWork ? getBlueprintForFacility(item?.typeID, blueprintID, item)
    : getStoredBlueprintForFacility(item?.typeID, blueprintID);
}

// Pure metadata update so the caller can validate access and empty input/output
// inventories, then persist the selection in its existing item transaction.
function withSelectedBlueprint(item, blueprintID, requestedLaneID = 1) {
  const blueprint = getBlueprintForFacility(item?.typeID, blueprintID, item);
  if (!blueprint) {
    throw new Error("INDUSTRY_BLUEPRINT_INVALID");
  }
  const laneID = Number(requestedLaneID);
  if (!Number.isSafeInteger(laneID) || laneID <= 0) {
    throw new Error("INDUSTRY_JOB_LANE_INVALID");
  }
  const info = parseCustomInfo(item?.customInfo);
  const previous = info[INDUSTRY_INFO_KEY];
  const industry = {
    ...(previous && typeof previous === "object" && !Array.isArray(previous)
      ? previous : {}),
    version: 1,
  };
  const lanes = { ...(industry.lanes || {}) };
  // Do not materialize a lane-one entry solely for recipe selection: the
  // legacy top-level shape remains byte-for-byte compatible until lane state
  // (production/access) actually exists. If it does exist, keep both mirrors.
  if (laneID !== 1 || lanes[String(laneID)]) {
    lanes[String(laneID)] = {
      ...(lanes[String(laneID)] || {}),
      blueprintID: blueprint.blueprint_id,
    };
    industry.lanes = lanes;
  }
  if (laneID === 1) industry.blueprintID = blueprint.blueprint_id;
  info[INDUSTRY_INFO_KEY] = industry;
  return JSON.stringify(info);
}

module.exports = {
  INDUSTRY_INFO_KEY,
  FRONTIER_INDUSTRY_FACILITY_TYPE_IDS,
  isIndustryFacilityType,
  getBlueprintForFacility,
  getBlueprintContentHash,
  getLocalShipyardBlueprints,
  getStoredBlueprintForFacility,
  listBlueprintsForFacility,
  getSelectedBlueprint,
  hasFacilityChemistryMode,
  isSwitchableIndustryType3767371,
  parseCustomInfo,
  withFacilityChemistryMode,
  withSelectedBlueprint,
};
