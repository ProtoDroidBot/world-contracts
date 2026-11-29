import assert = require("node:assert/strict");
import test = require("node:test");

const targetBuild = { skip: process.env.EVEJS_CLIENT_BUILD !== "3712181" };
if (!targetBuild.skip) process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const STATION_ID = 64000001;

function seedStationShip(ownerID: number, shipID: number) {
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  database.ensureTable("items");
  assert.equal(database.write("characters", String(ownerID), {
    characterID: ownerID, stationID: STATION_ID, shipID,
  }, { transient: true }).success, true);

  return (itemID: number, typeID: number, locationID: number, flagID: number, state = {}) => {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID, singleton: 1, ...state });
    assert.equal(database.write("items", String(itemID), item).success, true);
  };
}

test("3712181 supplies valid stock Creation layouts for each audited legacy hull", targetBuild, () => {
  const { REFLEX_CREATION_TYPE_ID, getLegacyShipCreationCandidate, previewLegacyShipCreationLayout } =
    require("../src/services/frontier/reflexCreationCandidate");
  const { getCreationTemplate, getCreationTemplateForItem } = require("../src/services/frontier/creationStaticData");
  const catalog = require("../src/services/frontier/data/legacyShipCreations3712181.json");
  const audited = [
    // type, high, medium, low, turret, launcher
    [81609, 2, 3, 4, 2, 2],
    [81611, 0, 5, 7, 0, 0],
    [81808, 3, 4, 2, 3, 3],
    [81904, 2, 3, 2, 2, 2],
    [82424, 2, 3, 3, 2, 2],
    [82425, 2, 2, 2, 2, 2],
    [82426, 0, 2, 4, 0, 0],
    [82430, 4, 3, 3, 4, 4],
    [87698, 1, 3, 0, 1, 0],
    [87846, 2, 3, 1, 2, 2],
    [87847, 2, 4, 1, 1, 2],
    [87848, 2, 2, 2, 2, 2],
    [91106, 2, 2, 1, 2, 2],
    [91107, 2, 3, 1, 2, 2],
  ];
  const candidateIDs = [...new Set([REFLEX_CREATION_TYPE_ID, ...Object.keys(catalog.ships).map(Number)])]
    .sort((left, right) => left - right);
  assert.deepEqual(candidateIDs, audited.map(([typeID]) => typeID));

  for (const [typeID, high, medium, low, turret, launcher] of audited) {
    const candidate = getLegacyShipCreationCandidate(typeID);
    const stock = previewLegacyShipCreationLayout(typeID);
    assert.ok(candidate && stock, `missing stock layout for ${typeID}`);
    assert.equal(candidate.build, 3712181);
    assert.equal(stock.template._key, typeID);
    assert.ok(stock.template.interior_modules.length > 0, `empty stock layout for ${typeID}`);
    assert.deepEqual(stock.limits, { high, medium, low, turret, launcher, engine: 1 }, `slot limits for ${typeID}`);
    assert.deepEqual(stock.diagnostics, [], `stock layout for ${typeID}`);
    assert.equal(getCreationTemplate(typeID), null, `classic template registration for ${typeID}`);
    assert.equal(getCreationTemplateForItem({ typeID, customInfo: "" }), null, `classic item ${typeID}`);
  }
});

test("3712181 blocks a loaded Recurve fit and atomically migrates it once the charge is removed", targetBuild, () => {
  const database = require("../src/gameStore");
  const sqliteStore = require("../src/gameStore/sqliteStore");
  const inventory = require("../src/services/inventory/itemStore");
  const { readCreationState } = require("../src/services/frontier/creationRuntime");
  const { getCreationTemplateForItem } = require("../src/services/frontier/creationStaticData");
  const { getLegacyShipCreationCandidate, LEGACY_SHIP_CREATION_REVISION_KEY } =
    require("../src/services/frontier/reflexCreationCandidate");
  const { LEGACY_CREATION_BOX_REVISION } = require("../src/services/frontier/legacyCreationBoxes3712181");
  const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
  const CreationService = require("../src/services/frontier/creationService");

  const ownerID = 140971846;
  const shipID = 299878460;
  const shipTypeID = 87846;
  const turretID = shipID + 1;
  const chargeID = shipID + 2;
  const cargoID = shipID + 3;
  const highSlot = 27;
  const { HANGAR, CARGO_HOLD, CREATION_FITTING } = inventory.ITEM_FLAGS;
  const seed = seedStationShip(ownerID, shipID);
  const moduleState = { online: false, damage: 0.125 };
  seed(shipID, shipTypeID, STATION_ID, HANGAR, {
    itemName: "Test Recurve",
    customInfo: JSON.stringify({ fixture: "preserved" }),
    conditionState: { charge: 0.1, fuelCharge: 12, fuelTypeID: 77818 },
  });
  seed(turretID, 92402, shipID, highSlot, { moduleState });
  seed(chargeID, 82126, shipID, highSlot, { singleton: 0, quantity: 7 });
  seed(cargoID, 77818, shipID, CARGO_HOLD, { singleton: 0, quantity: 3 });
  inventory.resetInventoryStoreForTests();

  const service = new CreationService();
  const session = { characterID: ownerID, shipid: shipID, stationid: STATION_ID };
  const revision = getLegacyShipCreationCandidate(shipTypeID).revision;
  const preview = () => unwrapMarshalValue(service.Handle_preview_legacy_ship_conversion([shipID], session));
  const activate = (requester = session) => unwrapMarshalValue(service.Handle_activate_legacy_ship_fitting(
    [shipID, revision, LEGACY_CREATION_BOX_REVISION], requester,
  ));
  const findShip = () => inventory.findShipItemById(shipID);
  const contents = () => inventory.listContainerItems(ownerID, shipID)
    .sort((left, right) => left.itemID - right.itemID);
  const classicShip = findShip();
  const originalContents = contents();
  assert.equal(getCreationTemplateForItem(classicShip), null);
  assert.equal(activate({ ...session, characterID: ownerID + 1 }).errorMsg, "LEGACY_SHIP_ACTIVE_REQUIRED");
  const blocked = preview();
  assert.equal(blocked.success, true);
  assert.ok(blocked.data.blockers.some(({ code, itemID }) => code === "UNSUPPORTED_LOADED_CHARGE" && itemID === chargeID));
  assert.equal(activate().errorMsg, "LEGACY_SHIP_MIGRATION_BLOCKED");
  assert.deepEqual(findShip(), classicShip);
  assert.deepEqual(contents(), originalContents);

  assert.equal(inventory.removeInventoryItem(chargeID).success, true);
  const clear = preview();
  assert.equal(clear.success, true);
  assert.deepEqual(clear.data.blockers, []);
  assert.deepEqual(clear.data.layout.diagnostics, []);
  assert.deepEqual(clear.data.layout.reusedTurrets.map(({ itemID }) => itemID), [turretID]);
  const activated = activate();
  assert.equal(activated.success, true, activated.errorMsg);
  assert.equal(activated.data.snapshot.type_id, shipTypeID);

  const converted = findShip();
  const fitting = contents();
  const state = readCreationState(converted);
  assert.equal(converted.itemID, shipID);
  assert.equal(converted.itemName, classicShip.itemName);
  assert.deepEqual(converted.conditionState.fuelQueue, classicShip.conditionState.fuelQueue);
  const customInfo = JSON.parse(converted.customInfo);
  assert.equal(customInfo.fixture, "preserved");
  assert.equal(customInfo[LEGACY_SHIP_CREATION_REVISION_KEY], revision);
  assert.ok(getCreationTemplateForItem(converted));
  assert.equal(state.interiorPlacements.some(({ itemID }) => itemID === turretID), false);
  const turretMount = state.hardpoints.find(({ attachedItemID }) => attachedItemID === turretID);
  assert.equal(fitting.find(({ itemID }) => itemID === turretMount.interiorItemID).typeID, 95303);
  assert.deepEqual(fitting.filter(({ flagID }) => flagID === CREATION_FITTING).map(({ itemID }) => itemID),
    state.modules.map(({ itemID }) => itemID).sort((left, right) => left - right));
  const beforeTurret = originalContents.find(({ itemID }) => itemID === turretID);
  const fittedTurret = fitting.find(({ itemID }) => itemID === turretID);
  assert.deepEqual(fittedTurret, { ...beforeTurret, flagID: CREATION_FITTING });
  assert.deepEqual(fitting.find(({ itemID }) => itemID === cargoID), originalContents.find(({ itemID }) => itemID === cargoID));

  const durable = sqliteStore.loadTableObject("items");
  assert.deepEqual(readCreationState(durable[String(shipID)]), state);
  assert.equal(durable[String(turretID)].flagID, CREATION_FITTING);
  assert.ok(state.modules.every(({ itemID }) => durable[String(itemID)].locationID === shipID));
  assert.equal(database.read("characters", String(ownerID)).data.shipID, shipID);
  assert.equal(activate().success, true);
  assert.deepEqual(contents(), fitting, "retry does not recreate the migrated fitting");
});

test("3712181 opens an existing Reflex layout with the original revision marker", targetBuild, () => {
  const inventory = require("../src/services/inventory/itemStore");
  const creation = require("../src/services/frontier/creationRuntime");
  const { activateLegacyShipCreation, activateReflexCreation } = require("../src/services/frontier/reflexCreationMigration");
  const { getCreationTemplateForItem } = require("../src/services/frontier/creationStaticData");
  const { previewLegacyShipCreationLayout, REFLEX_CREATION_REVISION_KEY } =
    require("../src/services/frontier/reflexCreationCandidate");
  const ownerID = 140971848;
  const shipID = 299878480;
  const reflexTypeID = 87847;
  const { HANGAR, CREATION_FITTING } = inventory.ITEM_FLAGS;
  const seed = seedStationShip(ownerID, shipID);
  const template = previewLegacyShipCreationLayout(reflexTypeID).template;
  const plan = creation.buildCreationSeedPlan(template);
  const modules = plan.map(({ typeID }, index) => ({ itemID: shipID + index + 1, typeID }));
  const state = creation.buildSeededCreationState(template, shipID, plan, modules);
  const customInfo = creation.customInfoWithCreationState({
    customInfo: JSON.stringify({ [REFLEX_CREATION_REVISION_KEY]: 2 }),
  }, state);
  seed(shipID, reflexTypeID, STATION_ID, HANGAR, { customInfo });
  for (const { itemID, typeID } of modules) seed(itemID, typeID, shipID, CREATION_FITTING);
  inventory.resetInventoryStoreForTests();

  assert.equal(getCreationTemplateForItem(inventory.findShipItemById(shipID))._key, reflexTypeID);
  for (const activate of [activateLegacyShipCreation, activateReflexCreation]) {
    const result = activate(ownerID, shipID);
    assert.equal(result.success, true, result.errorMsg);
    assert.equal(result.data.alreadyActive, true);
    assert.deepEqual(result.data.state, state);
    assert.deepEqual(result.data.changes, []);
  }
  assert.equal(inventory.findShipItemById(shipID).customInfo, customInfo);
  assert.equal(inventory.listContainerItems(ownerID, shipID).length, modules.length);
});

test("3712181 publishes exactly the qualified legacy hulls without changing shipyard recipes", targetBuild, t => {
  const config = require("../src/config");
  const database = require("../src/gameStore");
  const { getAllShipTypes, getUnpublishedShipTypes, resolveShipByTypeID } = require("../src/services/chat/shipTypeRegistry");
  const { resolveItemByTypeID } = require("../src/services/inventory/itemTypeRegistry");
  const { getItemMetadata } = require("../src/services/inventory/itemStore");
  const { chemistry3712181Catalog } = require("../src/services/frontier/digitalChemistry3712181Catalog");
  const { recipesAtFacility } = require("../src/services/frontier/digitalChemistry3712181Plan");
  const { getCreationShipBuildDefinition } = require("../src/services/frontier/creationShipBuildRecipes3693609");
  const { getCreationTemplate, getCreationTemplateForItem } = require("../src/services/frontier/creationStaticData");
  const { getLegacyShipCreationCandidate, isLegacyShipCreationType, previewLegacyShipCreationLayout } =
    require("../src/services/frontier/reflexCreationCandidate");
  const catalog = require("../src/services/frontier/data/unpublishedLegacyShipCreations3712181.json");
  const { MINI_BERTH_TYPE_ID, BERTH_TYPE_ID, HEAVY_BERTH_TYPE_ID, RUNNER_BLUEPRINT_ID, RUNNER_HULL_TYPE_ID } =
    require("../src/services/frontier/localShipyard3712181");
  const byTypeID = (left: number, right: number) => left - right;
  const stockIDs = Object.keys(catalog.ships).map(Number);
  const excludedIDs = Object.keys(catalog.excluded).map(Number);
  const stockSet = new Set(stockIDs);
  const rawFlags = new Map<number, boolean>(database.read("shipTypes", "/").data.ships
    .map(({ typeID, published }) => [typeID, published]));
  const rawItemFlags = new Map<number, boolean>(database.read("itemTypes", "/").data.types
    .filter(({ categoryID }) => categoryID === 6).map(({ typeID, published }) => [typeID, published]));
  const auditedIDs = [...rawFlags].filter(([typeID, published]) => !published && !getCreationTemplate(typeID))
    .map(([typeID]) => typeID);

  assert.equal(catalog.build, 3712181);
  assert.equal(stockIDs.length, 58);
  assert.deepEqual(excludedIDs.sort(byTypeID), [670, 72512, 82429, 86368, 95748]);
  assert.equal(auditedIDs.length, 63);
  assert.deepEqual([...stockIDs, ...excludedIDs].sort(byTypeID), auditedIDs.sort(byTypeID));
  for (const [typeID, graphicID] of [[77799, 26977], [84213, 27630], [84216, 27629]]) {
    assert.ok(stockIDs.includes(typeID), `missing qualified hull ${typeID}`);
    assert.equal(catalog.ships[typeID].source.graphicID, graphicID);
  }

  const publishedIDs = getAllShipTypes({ includeUnpublished: false }).map(({ typeID }) => typeID).sort(byTypeID);
  const hiddenIDs = getUnpublishedShipTypes().map(({ typeID }) => typeID).sort(byTypeID);
  assert.deepEqual(publishedIDs, [...rawFlags].filter(([typeID, published]) => published || stockSet.has(typeID))
    .map(([typeID]) => typeID).sort(byTypeID));
  assert.deepEqual(hiddenIDs, [...rawFlags].filter(([typeID, published]) => !published && !stockSet.has(typeID))
    .map(([typeID]) => typeID).sort(byTypeID));
  for (const [typeID, original] of rawFlags) {
    const published = original || stockSet.has(typeID);
    assert.equal(resolveShipByTypeID(typeID).published, published, `ship registry for ${typeID}`);
    assert.equal(resolveItemByTypeID(typeID).published, published, `item registry for ${typeID}`);
    assert.equal(getItemMetadata(typeID).published, published, `inventory metadata for ${typeID}`);
    assert.equal(rawItemFlags.get(typeID), original, `source flag parity for ${typeID}`);
  }
  assert.deepEqual(new Map(database.read("shipTypes", "/").data.ships.map(({ typeID, published }) => [typeID, published])),
    rawFlags, "runtime publication leaves the raw ship seed intact");
  assert.deepEqual(new Map(database.read("itemTypes", "/").data.types
    .filter(({ categoryID }) => categoryID === 6).map(({ typeID, published }) => [typeID, published])),
    rawItemFlags, "runtime publication leaves the raw item seed intact");

  const previousShipyardSetting = config.frontierLocalShipyardEnabled;
  config.frontierLocalShipyardEnabled = true;
  t.after(() => { config.frontierLocalShipyardEnabled = previousShipyardSetting; });
  const production = [MINI_BERTH_TYPE_ID, BERTH_TYPE_ID, HEAVY_BERTH_TYPE_ID].flatMap(facilityID =>
    recipesAtFacility(chemistry3712181Catalog, facilityID));
  const runnerRecipe = production.find(recipe => recipe.recipe_id === RUNNER_BLUEPRINT_ID);
  assert.deepEqual(runnerRecipe.outputs, [{ index: 0, typeID: RUNNER_HULL_TYPE_ID, quantity: 1 }]);
  assert.deepEqual(production.flatMap(recipe => recipe.outputs.map(output => output.typeID))
    .filter(typeID => stockIDs.includes(typeID)), [RUNNER_HULL_TYPE_ID]);

  for (const typeID of stockIDs) {
    assert.ok(isLegacyShipCreationType(typeID), `missing activation policy for ${typeID}`);
    assert.equal(getCreationShipBuildDefinition(typeID), null, `unexpected depot recipe for ${typeID}`);
    assert.equal(getCreationTemplate(typeID), null, `unexpected native/NPC template for ${typeID}`);
    assert.equal(getCreationTemplateForItem({ typeID, customInfo: "" }), null, `unconverted item ${typeID}`);
    const stock = previewLegacyShipCreationLayout(typeID);
    assert.equal(stock.template._key, typeID);
    assert.deepEqual(stock.diagnostics, [], `stock layout for ${typeID}`);
  }

  for (const typeID of [...excludedIDs, 97233, 98323]) {
    assert.ok(!isLegacyShipCreationType(typeID), `unavailable or native ship ${typeID} in policy`);
    assert.equal(getLegacyShipCreationCandidate(typeID), null);
  }
  for (const { reason } of Object.values<{ reason: string }>(catalog.excluded)) assert.ok(reason);
  for (const nativeTypeID of [97233, 98323]) assert.ok(getCreationTemplate(nativeTypeID));
});

test("legacy hull publication applies only to the exact 3712181 Frontier profile", targetBuild, t => {
  const config = require("../src/config");
  const { TABLE, readStaticRows, clearReferenceCache } = require("../src/services/_shared/referenceData");
  const original = { clientBuild: config.clientBuild, clientCompatibilityProfile: config.clientCompatibilityProfile };
  t.after(() => {
    Object.assign(config, original);
    clearReferenceCache([TABLE.ITEM_TYPES, TABLE.SHIP_TYPES]);
  });

  for (const [clientBuild, clientCompatibilityProfile, expected] of [
    [3693609, "frontier", false], [3712181, "eve", false], [3712181, "frontier", true],
  ]) {
    Object.assign(config, { clientBuild, clientCompatibilityProfile });
    clearReferenceCache([TABLE.ITEM_TYPES, TABLE.SHIP_TYPES]);
    for (const table of [TABLE.ITEM_TYPES, TABLE.SHIP_TYPES]) {
      const rows = readStaticRows(table);
      assert.equal(rows.find(({ typeID }) => typeID === 84213).published, expected, `${table} Crawler on ${clientCompatibilityProfile}-${clientBuild}`);
      assert.equal(rows.find(({ typeID }) => typeID === 82430).published, true, `${table} retail MAUL`);
    }
  }
});

test("3712181 HyperNet restock keeps its retail-source hull order when the seed hangar is empty", targetBuild, t => {
  const config = require("../src/config");
  const inventory = require("../src/services/inventory/itemStore");
  const { ensureSeedShips } = require("../src/services/raffles/raffleSeed");
  const ownerID = 140971850;
  seedStationShip(ownerID, 0);
  const previous = config.hyperNetSeedRestockEnabled;
  config.hyperNetSeedRestockEnabled = true;
  t.after(() => { config.hyperNetSeedRestockEnabled = previous; });

  assert.deepEqual(inventory.getCharacterHangarShipItems(ownerID, STATION_ID), []);
  const restocked = ensureSeedShips({ isItemReserved: () => false }, STATION_ID, 5, ownerID);
  assert.deepEqual(restocked.map(({ typeID }) => typeID), [9854, 9860, 1233, 81905, 85157]);
});

test("3712181 leaves a packaged Crawler conventional and reuses its Embark engine on explicit conversion", targetBuild, () => {
  const inventory = require("../src/services/inventory/itemStore");
  const { readCreationState } = require("../src/services/frontier/creationRuntime");
  const { activateLegacyShipCreation, previewLegacyShipCreationMigration } =
    require("../src/services/frontier/reflexCreationMigration");
  const { getCreationTemplateForItem } = require("../src/services/frontier/creationStaticData");
  const { setActiveShipForCharacter, findShipItemById, findItemById, listContainerItems, grantItemToCharacterLocation } = inventory;
  const { CREATION_FITTING, ENGINE_SLOT, HANGAR } = inventory.ITEM_FLAGS;
  const ShipService = require("../src/services/ship/shipService");
  const ownerID = 140971849;
  const crawlerTypeID = 84213;
  seedStationShip(ownerID, 0);
  const packageResult = grantItemToCharacterLocation(ownerID, STATION_ID, HANGAR, crawlerTypeID, 1, { singleton: 0 });
  assert.equal(packageResult.success, true, packageResult.errorMsg);
  const packaged = packageResult.data.items[0];
  const shipID = packaged.itemID;
  assert.equal(packaged.singleton, 0);
  assert.equal(getCreationTemplateForItem(packaged), null);
  const blocked = activateLegacyShipCreation(ownerID, shipID);
  assert.equal(blocked.errorMsg, "LEGACY_SHIP_MIGRATION_BLOCKED");
  assert.ok(blocked.blockers.some(({ code }) => code === "PACKAGED_HULL"));
  assert.deepEqual(findShipItemById(shipID), packaged);
  assert.deepEqual(listContainerItems(ownerID, shipID), []);

  const session = { characterID: ownerID, stationid: STATION_ID, stationID: STATION_ID };
  assert.equal(new ShipService().Handle_AssembleShip([[shipID]], session, {})[0].items.length, 1);
  assert.equal(setActiveShipForCharacter(ownerID, shipID).success, true);
  const assembled = findShipItemById(shipID);
  assert.equal(assembled.typeID, crawlerTypeID);
  assert.equal(assembled.singleton, 1);
  assert.equal(readCreationState(assembled), null);
  assert.equal(getCreationTemplateForItem(assembled), null);
  assert.deepEqual(listContainerItems(ownerID, shipID), []);

  const engine = grantItemToCharacterLocation(ownerID, shipID, ENGINE_SLOT, 77753, 1,
    { singleton: 1, moduleState: { online: true, damage: 0.1 } });
  assert.equal(engine.success, true, engine.errorMsg);
  const legacyEngine = engine.data.items[0];
  const preview = previewLegacyShipCreationMigration(ownerID, shipID);
  assert.equal(preview.success, true);
  assert.deepEqual(preview.data.blockers, []);
  assert.deepEqual(preview.data.layout.diagnostics, []);
  assert.deepEqual(preview.data.layout.reusedModules.map(({ itemID }) => itemID), [legacyEngine.itemID]);
  assert.equal(preview.data.cpuState.cpuLoad, 0);
  assert.equal(findItemById(legacyEngine.itemID).moduleState.online, true);

  const migrated = activateLegacyShipCreation(ownerID, shipID);
  assert.equal(migrated.success, true, migrated.errorMsg);
  assert.equal(migrated.data.item.itemID, shipID);
  assert.equal(migrated.data.item.typeID, crawlerTypeID);
  assert.equal(getCreationTemplateForItem(findShipItemById(shipID))._key, crawlerTypeID);
  assert.equal(inventory.getItemMetadata(crawlerTypeID).published, true);
  assert.deepEqual(findItemById(legacyEngine.itemID), {
    ...legacyEngine, flagID: CREATION_FITTING, moduleState: { ...legacyEngine.moduleState, online: false },
  });
});
