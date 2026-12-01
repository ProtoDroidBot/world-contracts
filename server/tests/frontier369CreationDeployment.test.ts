"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const database = require("../src/gameStore");
const reference = require("../src/services/_shared/referenceData");
const config = require("../src/config");
const registry = require("../src/services/inventory/itemTypeRegistry");
const originalRows = reference.readStaticRows;
const OWNER = 990369031, SYSTEM = 30000004;
const RECIPES = [
  { typeID: 97520, site: 96050, cost: { 98214: 30, 98376: 3, 98210: 18, 98381: 1 } },
  { typeID: 95276, site: 97511, cost: { 98214: 300, 98376: 10, 98210: 60, 98381: 2, 98176: 4 } },
  { typeID: 98269, site: 98460, cost: { 98214: 1200, 98376: 40, 98210: 240, 98381: 4, 98176: 12 } },
  { typeID: 98324, site: 98461, cost: { 98214: 1500, 98376: 50, 98210: 300, 98381: 4, 98176: 16, 98185: 20 } },
];
const RASP_RECIPE = { typeID: 98323, site: 99396, cost: { 98176: 12, 98210: 240, 98214: 1200, 98376: 40, 98381: 4 } };
const FIXTURE_RECIPES = [...RECIPES, RASP_RECIPE];
const templates = FIXTURE_RECIPES.map(recipe => ({ typeID: recipe.typeID,
  parts: { 0: { type_id: 79001, graphic_id: 3301, position: [0, 0, 0], rotation: [0, 0, 0, 1] },
    1: { type_id: 79001, graphic_id: 3301, position: [1.5, 2.25, -0.1], rotation: [0, 0, 0, 1] } },
  interior_modules: [
    { type_id: 70001, part_id: 0, position: [1, 2, 3], rotation: [0, 0, 0],
      hardpoints: [{ part_id: 0, position: [3, 2, 1], rotation: [0, 0, 0, 1], exterior_type_id: 70003 }] },
    { type_id: 70002, part_id: 1, position: [4, 5, 6], rotation: [0, 0, 0], hardpoints: [] },
  ] }));
test.mock.method(reference, "readStaticRows", table => {
  if (table === reference.TABLE.CREATION_TEMPLATES) return templates;
  if (table === reference.TABLE.CREATION_MODULES) return [70001, 70002, 70003].map(typeID => ({ typeID, behavior: "generic" }));
  if (table === reference.TABLE.CREATION_PARTS) return [{ typeID: 79001, graphicID: 3301 }];
  if (table === reference.TABLE.SPACE_COMPONENTS_BY_TYPE) return [];
  return originalRows(table);
});
const itemStore = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const creation = require("../src/services/frontier/creationRuntime");
const deployment = require("../src/services/frontier/deploymentRuntime");
const definitions = require("../src/services/frontier/creationShipBuildRecipes3693609");
const staticCreation = require("../src/services/frontier/creationStaticData");

function fixture(t, clientBuild = 3693609) {
  const previousConfig = [config.clientBuild, config.clientCompatibilityProfile];
  config.clientBuild = clientBuild;
  config.clientCompatibilityProfile = "frontier";
  // The fixture supplies its own templates and module metadata.
  t.mock.method(require("../src/services/frontier/remoteRepair3712181Static"), "getRemoteRepair3712181Data", () => null);
  const materialIDs = [...new Set(FIXTURE_RECIPES.flatMap(recipe => Object.keys(recipe.cost).map(Number)))];
  const metadata = [
    { typeID: 670, groupID: 29, categoryID: 6, name: "Capsule", volume: 1, radius: 2 },
    ...FIXTURE_RECIPES.flatMap(recipe => [
      { typeID: recipe.typeID, groupID: 5128, categoryID: 6, name: `Hull ${recipe.typeID}`, volume: 1000, radius: 1 },
      { typeID: recipe.site, groupID: 5021, categoryID: 22, name: `Site ${recipe.site}`, volume: 1, radius: 100 },
    ]),
    ...materialIDs.map(typeID => ({ typeID, groupID: 18, categoryID: 4, name: `Material ${typeID}`, volume: 0.01 })),
    ...[70001, 70002, 70003].map(typeID => ({ typeID, groupID: 5000, categoryID: 66, name: `Module ${typeID}`, volume: 1 })),
  ];
  registry._setEntriesForTests(metadata);
  staticCreation.resetCreationStaticDataForTests();
  deployment._testing.clearBuildDefinitionCache();
  assert.equal(database.write("characters", String(OWNER), { characterID: OWNER, characterName: "Creation Deployment Test",
    corporationID: 1000442, stationID: null, solarSystemID: SYSTEM }, { transient: true }).success, true);
  const capsule = itemStore.createSpaceItemForCharacter(OWNER, SYSTEM, 670,
    { position: { x: 0, y: 0, z: 0 } });
  assert.equal(capsule.success, true, capsule.errorMsg);
  assert.equal(itemStore.setActiveShipForCharacter(OWNER, capsule.data.itemID).success, true);
  const notices = [];
  const session = { characterID: OWNER, solarsystemid2: SYSTEM, shipid: capsule.data.itemID,
    sendNotification: (...args) => notices.push(args) };
  t.mock.method(itemStore, "getActiveShipItem", () => itemStore.findItemById(capsule.data.itemID));
  t.mock.method(space, "getEntity", (_session, id) => Number(id) === capsule.data.itemID
    ? { itemID: id, position: { x: 0, y: 0, z: 0 } } : null);
  t.mock.method(space, "removeDynamicEntity", () => ({ success: true }));
  const state = { failShipSpawn: false, onShipSpawn: null as any, presentations: [] };
  t.mock.method(space, "spawnDynamicInventoryEntity", (_system, id) => {
    const item = itemStore.findItemById(id);
    state.presentations.push(item);
    if (item.categoryID === 6 && state.onShipSpawn) state.onShipSpawn(item);
    return item.categoryID === 6 && state.failShipSpawn
      ? { success: false, errorMsg: "INJECTED_SPAWN_FAILURE" } : { success: true, data: {} };
  });
  t.after(() => {
    deployment._testing.clearCompletionTimers();
    for (const item of itemStore.listOwnedItems(OWNER)) itemStore.removeInventoryItem(item.itemID, { removeContents: true });
    database.remove("characters", String(OWNER));
    registry._setEntriesForTests(); staticCreation.resetCreationStaticDataForTests();
    [config.clientBuild, config.clientCompatibilityProfile] = previousConfig;
    deployment._testing.clearBuildDefinitionCache();
  });
  return { ...state, state, session, capsule: capsule.data, notices, metadata,
    place(recipe = RECIPES[0], x = 1000) {
      return deployment.buildDeployable(session, recipe.typeID, [x, 0, 0], [0, 0, 0]);
    },
    fill(siteID, recipe = RECIPES[0]) {
      for (const [id, quantity] of Object.entries(recipe.cost)) {
        const grant = itemStore.grantItemToCharacterLocation(OWNER, siteID, 0, Number(id), quantity, { singleton: 0 });
        assert.equal(grant.success, true, grant.errorMsg);
      }
    },
  };
}
function inventory() { return structuredClone(itemStore.getAllItems()); }

test("exact369 native hull recipes place empty owned construction depots without charging materials", t => {
  const f = fixture(t);
  for (const [index, recipe] of RECIPES.entries()) {
    const definition = definitions.getCreationShipBuildDefinition(recipe.typeID);
    assert.equal(definition.kind, "creation-ship"); assert.equal(definition.durationSeconds, 1);
    assert.deepEqual(definition.constructionCost, recipe.cost);
    const placed = f.place(recipe, 600 * index + 100);
    assert.equal(placed.success, true, placed.errorMsg);
    assert.equal(placed.data.item.typeID, recipe.site);
    assert.equal(placed.data.item.ownerID, OWNER);
    assert.equal(itemStore.listContainerItems(OWNER, placed.data.item.itemID).length, 0);
    assert.equal(JSON.parse(placed.data.item.customInfo).evejsSuiAssemblyStatusIntent, undefined);
  }
  assert.deepEqual(deployment.listAssemblyDefinitions(), []);
  config.clientBuild = 3640684;
  assert.equal(definitions.getCreationShipBuildDefinition(97520), null);
  assert.equal(f.place().errorMsg, "ASSEMBLY_TYPE_NOT_SUPPORTED");
});

test("3712181 deployment RPC places and completes the Reiver with a target build receipt", t => {
  const f = fixture(t, 3712181);
  const recipe = RECIPES[0];
  const DeploymentMgrService = require("../src/services/frontier/deploymentMgrService");
  const service = new DeploymentMgrService();
  assert.equal(service.Handle_build_deployable([recipe.typeID, [1000, 0, 0], [0, 0, 0]], f.session), null);
  const depot = itemStore.listOwnedItems(OWNER).find(item => item.typeID === recipe.site);
  assert.ok(depot);
  assert.equal(itemStore.listContainerItems(OWNER, depot.itemID).length, 0);
  f.fill(depot.itemID, recipe);
  const completed = deployment.completeConstruction(depot.itemID, { session: f.session });
  assert.equal(completed.success, true, completed.errorMsg);
  const ship = itemStore.findItemById(depot.itemID);
  assert.equal(ship.typeID, recipe.typeID);
  assert.equal(creation.readCreationState(ship).interiorPlacements[0].partID, 0);
  assert.equal(JSON.parse(ship.customInfo).evejsFrontierCreationBuild.build, 3712181);
  assert.deepEqual(deployment.getDepositedItemsByType(f.session, depot.itemID).data, recipe.cost);
  assert.equal(deployment.completeConstruction(depot.itemID).data.alreadyComplete, true);

  const updated = itemStore.updateInventoryItem(depot.itemID, current => {
    const info = JSON.parse(current.customInfo);
    info.evejsFrontierCreationBuild.build = 3693609;
    return { ...current, customInfo: JSON.stringify(info) };
  });
  assert.equal(updated.success, true, updated.errorMsg);
  assert.equal(deployment.completeConstruction(depot.itemID).data.alreadyComplete, true);
});

test("3767371 builds the RASP at its field site and matches its regular Berth material cost", t => {
  const f = fixture(t, 3712181);
  const recipe = RASP_RECIPE;
  const blueprintID = 10098323;
  const { BERTH_TYPE_ID, getLocalShipyardRecipeDefinition } = require("../src/services/frontier/localShipyard3712181");
  const getCost = blueprint => Object.fromEntries(blueprint.source.inputs.map(({ typeID, quantity }) => [typeID, quantity]));

  assert.equal(definitions.getCreationShipBuildDefinition(recipe.typeID), null);
  const originalBerth = getLocalShipyardRecipeDefinition(BERTH_TYPE_ID, blueprintID, 3712181);
  assert.deepEqual(getCost(originalBerth), { 98176: 18, 98210: 360, 98214: 1800, 98376: 60, 98381: 6 });

  config.clientBuild = 3767371;
  const definition = definitions.getCreationShipBuildDefinition(recipe.typeID);
  assert.equal(definition.constructionSiteTypeID, recipe.site);
  assert.deepEqual(definition.constructionCost, recipe.cost);
  const berth = getLocalShipyardRecipeDefinition(BERTH_TYPE_ID, blueprintID, 3767371);
  assert.deepEqual(getCost(berth), definition.constructionCost);
  assert.deepEqual(berth.source.outputs, [{ typeID: recipe.typeID, quantity: 1 }]);
  assert.equal(berth.source.runTime, originalBerth.source.runTime);
  assert.deepEqual(getLocalShipyardRecipeDefinition(BERTH_TYPE_ID, blueprintID), originalBerth);

  const DeploymentMgrService = require("../src/services/frontier/deploymentMgrService");
  assert.equal(new DeploymentMgrService().Handle_build_deployable([recipe.typeID, [1000, 0, 0], [0, 0, 0]], f.session), null);
  const depot = itemStore.listOwnedItems(OWNER).find(item => item.typeID === recipe.site);
  assert.ok(depot);
  assert.equal(deployment.completeConstruction(depot.itemID).errorMsg, "CONSTRUCTION_MATERIALS_INCOMPLETE");
  f.fill(depot.itemID, recipe);
  const completed = deployment.completeConstruction(depot.itemID, { session: f.session });
  assert.equal(completed.success, true, completed.errorMsg);
  const ship = itemStore.findItemById(depot.itemID);
  assert.equal(ship.typeID, recipe.typeID);
  assert.equal(creation.readCreationState(ship).templateTypeID, recipe.typeID);
  assert.equal(JSON.parse(ship.customInfo).evejsFrontierCreationBuild.build, 3767371);
  const stable = inventory();
  assert.equal(deployment.completeConstruction(depot.itemID).data.alreadyComplete, true);
  assert.deepEqual(inventory(), stable);
});

test("completion preserves the depot ID, atomically consumes exact materials and seeds a real Creation ship", t => {
  const f = fixture(t), placed = f.place(), id = placed.data.item.itemID;
  assert.equal(deployment.completeConstruction(id).errorMsg, "CONSTRUCTION_MATERIALS_INCOMPLETE");
  f.fill(id);
  const completed = deployment.completeConstruction(id, { session: f.session });
  assert.equal(completed.success, true, completed.errorMsg);
  const ship = itemStore.findItemById(id), state = creation.readCreationState(ship);
  assert.equal(ship.itemID, id); assert.equal(ship.categoryID, 6); assert.equal(ship.groupID, 5128);
  assert.equal(ship.typeID, 97520); assert.equal(ship.ownerID, OWNER); assert.equal(ship.flagID, 0);
  assert.equal(deployment.readConstructionState(ship), null);
  assert.equal(deployment.getAssemblyRecord(id), null);
  assert.equal(state.templateTypeID, 97520); assert.equal(state.modules.length, 3); assert.equal(state.interiorPlacements.length, 2);
  assert.equal(state.interiorPlacements[0].partID, 0); assert.equal(state.hardpoints[0].partID, 0);
  const children = itemStore.listContainerItems(OWNER, id);
  assert.equal(children.length, 3);
  assert.ok(children.every(child => child.flagID === creation.CREATION_FITTING_FLAG_ID && child.ownerID === OWNER && child.singleton === 1));
  assert.equal(f.session.shipid, f.capsule.itemID);
  assert.equal(f.notices.filter(row => row[0] === "OnAssemblyAdded").length, 1); // The depot only.
  const stable = inventory();
  assert.equal(deployment.completeConstruction(id).data.alreadyComplete, true);
  assert.deepEqual(inventory(), stable);
  const CreationService = require("../src/services/frontier/creationService");
  const snapshot = new CreationService().Handle_get_creation([id], f.session);
  assert.equal(Object.fromEntries(snapshot.entries).type_id, 97520);
  assert.equal(Object.fromEntries(snapshot.entries).modules.entries.length, 3);
  const entity = space.buildRuntimeSpaceEntityFromItemRecord(ship, SYSTEM, Date.now());
  assert.equal(entity.kind, "ship"); assert.equal(entity.itemID, id);
  assert.equal(entity.pilotCharacterID, 0); assert.equal(entity.characterID, 0); assert.equal(entity.session, null);
  assert.equal(entity.ownerID, OWNER); assert.equal(entity.inventoryCharacterID, OWNER);
  assert.equal(database.read("characters", String(OWNER)).data.shipID, f.capsule.itemID);
});

test("369 authored root part zero is retained while missing IDs and historical root-zero states stay rejected", t => {
  fixture(t);
  const value = { templateTypeID: 97520, modules: [], interiorPlacements: [{ itemID: 1, partID: 0 }, { itemID: 2 }],
    hardpoints: [{ interiorItemID: 1, partID: 0 }, { interiorItemID: 2 }] };
  assert.equal(creation.normalizeCreationState(value).interiorPlacements.length, 1);
  assert.equal(creation.normalizeCreationState(value).hardpoints.length, 1);
  config.clientBuild = 3640684;
  assert.equal(creation.normalizeCreationState(value).interiorPlacements.length, 0);
  assert.equal(creation.normalizeCreationState(value).hardpoints.length, 0);
});

test("foreign owners and invalid placement cannot mutate a Creation depot", t => {
  const f = fixture(t);
  assert.equal(deployment.buildDeployable(f.session, 97520, [Infinity, 0, 0], [0, 0, 0]).success, false);
  const placed = f.place(), id = placed.data.item.itemID;
  const before = inventory();
  assert.equal(deployment.depositItems({ ...f.session, characterID: OWNER + 1 }, id, f.capsule.itemID, { 98214: 30 }).errorMsg,
    "CONSTRUCTION_SITE_ACCESS_DENIED");
  assert.deepEqual(inventory(), before);
});

test("Creation seed failure and atomic write failure leave depot and material rows unchanged", t => {
  const f = fixture(t), id = f.place().data.item.itemID;
  f.fill(id); const before = inventory();
  const seed = t.mock.method(creation, "buildSeededCreationState", () => { throw new Error("INJECTED_SEED_FAILURE"); });
  assert.equal(deployment.completeConstruction(id).errorMsg, "INJECTED_SEED_FAILURE");
  assert.deepEqual(inventory(), before); seed.mock.restore();
  t.mock.method(database, "commitAtomicRowWrites", () => ({ success: false, errorMsg: "INJECTED_ATOMIC_FAILURE" }));
  assert.equal(deployment.completeConstruction(id).errorMsg, "INJECTED_ATOMIC_FAILURE");
  assert.deepEqual(inventory(), before);
});

test("ship spawn failure restores exact depot/material rows and preserves unrelated concurrent edits", t => {
  const f = fixture(t), id = f.place().data.item.itemID;
  f.fill(id); const before = inventory();
  f.state.failShipSpawn = true;
  f.state.onShipSpawn = () => itemStore.updateInventoryItem(f.capsule.itemID, current => ({ ...current, itemName: "Concurrent capsule edit" }));
  const result = deployment.completeConstruction(id);
  assert.equal(result.success, false); assert.equal(result.errorMsg, "CREATION_SPAWN_FAILED");
  assert.equal(result.data.rollback.success, true); assert.equal(result.data.restoredPresentation.success, true);
  const after = inventory();
  assert.equal(after[String(f.capsule.itemID)].itemName, "Concurrent capsule edit");
  delete before[String(f.capsule.itemID)]; delete after[String(f.capsule.itemID)];
  assert.deepEqual(after, before);
});

test("rollback refuses to overwrite a touched ship edited during failed presentation", t => {
  const f = fixture(t), id = f.place().data.item.itemID;
  f.fill(id); f.state.failShipSpawn = true;
  f.state.onShipSpawn = item => itemStore.updateInventoryItem(item.itemID, current => ({ ...current, itemName: "Concurrent hull edit" }));
  const result = deployment.completeConstruction(id);
  assert.equal(result.success, false); assert.equal(result.errorMsg, "CREATION_COMPLETION_ROLLBACK_BLOCKED");
  assert.equal(itemStore.findItemById(id).itemName, "Concurrent hull edit");
  assert.equal(itemStore.findItemById(id).categoryID, 6);
});

test("missing authored child metadata is rejected before any material or depot mutation", t => {
  const f = fixture(t), id = f.place().data.item.itemID;
  f.fill(id); const before = inventory();
  registry._setEntriesForTests(f.metadata.filter(row => row.typeID !== 70003));
  assert.equal(deployment.completeConstruction(id).errorMsg, "CREATION_MODULE_TYPE_NOT_FOUND");
  assert.deepEqual(inventory(), before);
});

test("an insurance observer exception after atomic commit cannot report failed Creation initialization", t => {
  const f = fixture(t), id = f.place().data.item.itemID;
  f.fill(id);
  t.mock.method(require("../src/services/insurance/insuranceRuntime"), "handleInventoryMutation", () => { throw new Error("INJECTED_OBSERVER_FAILURE"); });
  const result = deployment.completeConstruction(id);
  assert.equal(result.success, true, result.errorMsg);
  assert.equal(creation.readCreationState(itemStore.findItemById(id)).modules.length, 3);
});

test("post-commit inventory notification failure leaves a successful ship and other notifications usable", t => {
  const f = fixture(t), id = f.place().data.item.itemID;
  f.fill(id);
  const energy = t.mock.method(require("../src/services/frontier/networkNodeEnergyRuntime"), "reconcileNetworkNodeEnergy", () => { throw new Error("ASSEMBLY_ONLY_OBSERVER"); });
  const characterState = require("../src/services/character/characterState");
  const emit = characterState.emitItemsChangedForSession;
  let calls = 0;
  t.mock.method(characterState, "emitItemsChangedForSession", (...args) => {
    if (++calls === 1) throw new Error("INJECTED_NOTIFICATION_FAILURE");
    return emit(...args);
  });
  const result = deployment.completeConstruction(id, { session: f.session });
  assert.equal(result.success, true, result.errorMsg);
  assert.equal(result.data.notificationWarnings.length, 1);
  assert.ok(calls > 1);
  assert.equal(energy.mock.calls.length, 0);
  assert.equal(itemStore.findItemById(id).categoryID, 6);
});

test("stale completed-depot GET returns only the owner's attested funded recipe and rejects later mutations", t => {
  const f = fixture(t), id = f.place().data.item.itemID;
  f.fill(id); assert.equal(deployment.completeConstruction(id, { session: f.session }).success, true);
  const before = inventory();
  const result = deployment.getDepositedItemsByType(f.session, id);
  assert.equal(result.success, true); assert.equal(result.completed, true);
  assert.deepEqual(result.data, RECIPES[0].cost);
  assert.equal(deployment.getDepositedItemsByType({ ...f.session, characterID: OWNER + 1 }, id).errorMsg, "CONSTRUCTION_SITE_ACCESS_DENIED");
  assert.equal(deployment.getDepositedItemsByType({ ...f.session, solarsystemid2: SYSTEM + 1 }, id).errorMsg, "CONSTRUCTION_SITE_NOT_IN_CURRENT_SYSTEM");
  assert.equal(deployment.depositItems(f.session, id, f.capsule.itemID, { 98214: 1 }).errorMsg, "CONSTRUCTION_ALREADY_COMPLETE");
  assert.equal(deployment.cancelConstruction(f.session, id).errorMsg, "CONSTRUCTION_ALREADY_COMPLETE");
  assert.equal(deployment.completeConstruction(id, { session: { ...f.session, characterID: OWNER + 1 } }).errorMsg, "CONSTRUCTION_SITE_ACCESS_DENIED");
  assert.deepEqual(inventory(), before);
});

test("completed-depot read requires matching native recipe, completion receipt and populated Creation state", t => {
  const f = fixture(t), id = f.place().data.item.itemID;
  f.fill(id); assert.equal(deployment.completeConstruction(id).success, true);
  const ship = itemStore.findItemById(id), original = JSON.parse(ship.customInfo);
  for (const info of [
    { ...original, evejsFrontierCreationBuild: { ...original.evejsFrontierCreationBuild, constructionSiteTypeID: 98460 } },
    { ...original, evejsFrontierCreationBuild: { ...original.evejsFrontierCreationBuild, targetTypeID: 98269 } },
    { ...original, evejsFrontierCreationBuild: { ...original.evejsFrontierCreationBuild, build: 3640684 } },
    { ...original, evejsFrontierCreation: { ...original.evejsFrontierCreation, modules: [] } },
  ]) {
    assert.equal(itemStore.updateInventoryItem(id, current => ({ ...current, customInfo: JSON.stringify(info) })).success, true);
    assert.equal(deployment.getDepositedItemsByType(f.session, id).errorMsg, "CONSTRUCTION_SITE_NOT_FOUND");
  }
});
