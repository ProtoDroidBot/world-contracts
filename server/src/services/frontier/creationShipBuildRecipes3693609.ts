"use strict";

// _CREATION_SHIP_BUILD_RECIPES in frontier/base_building/common/build/util.pyc,
// resolved through inventorycommon/const.pyc. Builds 3693609 and 3712181
// declare the same hull IDs, depot IDs and material costs.
// These are Creation construction depots, distinct from smartDeployable assemblies.
// Evidence: docs/client-builds/E6C7mc-Stillness-3693609/creation-ship-build-evidence.json
// 3712181 util SHA256: 0f20f22f02b066ea956751429b6a5af4e3ff0e70f01d3c1150f823eaed6e2f8b
const RECIPES = require("./data/creationShipBuildRecipes3693609.json");
for (const recipe of Object.values<{ siteTypeID: number; cost: Record<number, number> }>(RECIPES)) {
  Object.freeze(recipe.cost);
  Object.freeze(recipe);
}

const rasp = require("./data/raspBerth3767371.json");
const RASP_HULL_TYPE_ID = rasp.hullTypeID;
// Stillness 3767371 adds the RASP as its fifth field construction recipe.
// Evidence: docs/FRONTIER_BUILD_3767371_COMPARISON_EVIDENCE.json.
const RASP_FIELD_RECIPE = Object.freeze({
  siteTypeID: rasp.siteTypeID,
  cost: Object.freeze(rasp.cost),
});

function supportsCreationShipConstruction(clientBuild) {
  return clientBuild === 3693609 || clientBuild === 3712181 || clientBuild === 3767371;
}

function getAuthoredCreationShipBuildRecipe(typeID, clientBuild?: number) {
  if (clientBuild === 3767371 && Number(typeID) === RASP_HULL_TYPE_ID) return RASP_FIELD_RECIPE;
  return RECIPES[Number(typeID)] || null;
}

function getCreationShipBuildDefinition(typeID) {
  const clientBuild = Number(require("../../config").clientBuild);
  if (!supportsCreationShipConstruction(clientBuild)) return null;
  const recipe = getAuthoredCreationShipBuildRecipe(typeID, clientBuild);
  if (!recipe) return null;
  const inventory = require("../inventory/itemStore");
  const metadata = inventory.getItemMetadata(Number(typeID));
  const site = inventory.getItemMetadata(recipe.siteTypeID);
  const template = require("./creationStaticData").getCreationTemplate(Number(typeID));
  if (!metadata || metadata.categoryID !== 6 || metadata.groupID !== 5128 || metadata.published === false ||
      !site || site.groupID !== 5021 || site.categoryID !== 22 || site.published === false || !template ||
      Number(template.typeID ?? template._key) !== Number(typeID) ||
      !Array.isArray(template.interior_modules) || template.interior_modules.length === 0 ||
      Object.keys(recipe.cost).some(id => {
        const material = inventory.getItemMetadata(Number(id));
        return !material || Number(material.categoryID) <= 0 || Number(material.groupID) <= 0;
      })) return null;
  return {
    kind: "creation-ship",
    clientBuild,
    // Existing construction-site state uses assemblyTypeID as its target key.
    // This is never inserted into the assembly definition registry.
    assemblyTypeID: Number(typeID),
    constructionSiteTypeID: recipe.siteTypeID,
    constructionCost: { ...recipe.cost },
    createOnChain: false,
    durationSeconds: 1,
  };
}

module.exports = { RASP_HULL_TYPE_ID, getAuthoredCreationShipBuildRecipe, getCreationShipBuildDefinition, supportsCreationShipConstruction };
