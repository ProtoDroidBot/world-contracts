"use strict";

// _CREATION_SHIP_BUILD_RECIPES in frontier/base_building/common/build/util.pyc,
// resolved through inventorycommon/const.pyc. Builds 3693609 and 3712181
// declare the same hull IDs, depot IDs and material costs.
// These are Creation construction depots, distinct from smartDeployable assemblies.
// Evidence: docs/client-builds/E6C7mc-Stillness-3693609/creation-ship-build-evidence.json
// 3712181 util SHA256: 0f20f22f02b066ea956751429b6a5af4e3ff0e70f01d3c1150f823eaed6e2f8b
const RECIPES = Object.freeze({
  97520: Object.freeze({ siteTypeID: 96050, cost: Object.freeze({ 98214: 30, 98376: 3, 98210: 18, 98381: 1 }) }),
  95276: Object.freeze({ siteTypeID: 97511, cost: Object.freeze({ 98214: 300, 98376: 10, 98210: 60, 98381: 2, 98176: 4 }) }),
  98269: Object.freeze({ siteTypeID: 98460, cost: Object.freeze({ 98214: 1200, 98376: 40, 98210: 240, 98381: 4, 98176: 12 }) }),
  98324: Object.freeze({ siteTypeID: 98461, cost: Object.freeze({ 98214: 1500, 98376: 50, 98210: 300, 98381: 4, 98176: 16, 98185: 20 }) }),
});

function supportsCreationShipConstruction(clientBuild) {
  return clientBuild === 3693609 || clientBuild === 3712181;
}

function getAuthoredCreationShipBuildRecipe(typeID) {
  return RECIPES[Number(typeID)] || null;
}

function getCreationShipBuildDefinition(typeID) {
  const clientBuild = Number(require("../../config").clientBuild);
  if (!supportsCreationShipConstruction(clientBuild)) return null;
  const recipe = getAuthoredCreationShipBuildRecipe(typeID);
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

module.exports = { getAuthoredCreationShipBuildRecipe, getCreationShipBuildDefinition, supportsCreationShipConstruction };
