"use strict";

// Exact369 frontier/base_building/common/build/util.pyc
// _CREATION_SHIP_BUILD_RECIPES, resolved through exact369 invconst constants.
// These are Creation construction depots, distinct from smartDeployable assemblies.
// Evidence: docs/client-builds/E6C7mc-Stillness-3693609/creation-ship-build-evidence.json
// util SHA256: 7d2b7f1d14fcff19488430f5df1941130ae9e6a6fa3021d43da3525c0f08e1b6
const RECIPES = Object.freeze({
  97520: Object.freeze({ siteTypeID: 96050, cost: Object.freeze({ 98214: 30, 98376: 3, 98210: 18, 98381: 1 }) }),
  95276: Object.freeze({ siteTypeID: 97511, cost: Object.freeze({ 98214: 300, 98376: 10, 98210: 60, 98381: 2, 98176: 4 }) }),
  98269: Object.freeze({ siteTypeID: 98460, cost: Object.freeze({ 98214: 1200, 98376: 40, 98210: 240, 98381: 4, 98176: 12 }) }),
  98324: Object.freeze({ siteTypeID: 98461, cost: Object.freeze({ 98214: 1500, 98376: 50, 98210: 300, 98381: 4, 98176: 16, 98185: 20 }) }),
});

function getCreationShipBuildDefinition(typeID) {
  if (Number(require("../../config").clientBuild) !== 3693609) return null;
  const recipe = RECIPES[Number(typeID)];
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
    // Existing construction-site state uses assemblyTypeID as its target key.
    // This is never inserted into the assembly definition registry.
    assemblyTypeID: Number(typeID),
    constructionSiteTypeID: recipe.siteTypeID,
    constructionCost: { ...recipe.cost },
    createOnChain: false,
    durationSeconds: 1,
  };
}

module.exports = { getCreationShipBuildDefinition };
