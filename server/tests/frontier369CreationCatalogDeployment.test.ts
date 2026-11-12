"use strict";
// Optional integration: run in a disposable store with the exact369 static
// tables, EVEJS_TEST_3693609_CREATION_CATALOG=1. Never uses a live store.
const test = require("node:test");
const assert = require("node:assert/strict");

test("all four actual369 Creation hulls complete from real depots into populated same-ID ship entities", {
  skip: process.env.EVEJS_TEST_3693609_CREATION_CATALOG !== "1",
}, t => {
  const database = require("../src/gameStore");
  const itemStore = require("../src/services/inventory/itemStore");
  const config = require("../src/config");
  const oldBuild = config.clientBuild; config.clientBuild = 3693609;
  const space = require("../src/space/runtime");
  const creation = require("../src/services/frontier/creationRuntime");
  const staticCreation = require("../src/services/frontier/creationStaticData");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const definitionFor = require("../src/services/frontier/creationShipBuildRecipes3693609").getCreationShipBuildDefinition;
  const OWNER = 990369032, SYSTEM = 30000004, reports = [];
  assert.equal(database.write("characters", String(OWNER), { characterID: OWNER, accountId: 1, characterName: "Actual Catalog Creation Test",
    corporationID: 1000442, solarSystemID: SYSTEM, stationID: null }, { transient: true }).success, true);
  t.after(() => {
    deployment._testing.clearCompletionTimers();
    for (const item of itemStore.listOwnedItems(OWNER)) itemStore.removeInventoryItem(item.itemID, { removeContents: true });
    database.remove("characters", String(OWNER)); config.clientBuild = oldBuild;
    deployment._testing.clearBuildDefinitionCache();
  });
  const capsule = itemStore.createSpaceItemForCharacter(OWNER, SYSTEM, 670, { position: { x: 0, y: 0, z: 0 } });
  assert.equal(capsule.success, true, capsule.errorMsg);
  assert.equal(itemStore.setActiveShipForCharacter(OWNER, capsule.data.itemID).success, true);
  const session = { characterID: OWNER, solarsystemid2: SYSTEM, shipid: capsule.data.itemID, sendNotification() {} };
  t.mock.method(itemStore, "getActiveShipItem", () => itemStore.findItemById(capsule.data.itemID));
  t.mock.method(space, "getEntity", (_session, id) => Number(id) === capsule.data.itemID ? { itemID: id, position: { x: 0, y: 0, z: 0 } } : null);
  t.mock.method(space, "removeDynamicEntity", () => ({ success: true }));
  t.mock.method(space, "spawnDynamicInventoryEntity", (_system, id) => ({ success: true,
    data: { entity: space.buildRuntimeSpaceEntityFromItemRecord(itemStore.findItemById(id), SYSTEM, Date.now()) } }));
  const CreationService = require("../src/services/frontier/creationService");
  for (const [index, typeID] of [97520, 95276, 98269, 98324].entries()) {
    const definition = definitionFor(typeID);
    assert.ok(definition, `Exact target catalog recipe missing ${typeID}`);
    const placed = deployment.buildDeployable(session, typeID, [100 + 600 * index, 0, 0], [0, 0, 0]);
    assert.equal(placed.success, true, placed.errorMsg);
    const id = placed.data.item.itemID;
    assert.equal(placed.data.item.typeID, definition.constructionSiteTypeID);
    assert.equal(itemStore.listContainerItems(OWNER, id).length, 0);
    for (const [materialID, quantity] of Object.entries(definition.constructionCost)) {
      const granted = itemStore.grantItemToCharacterLocation(OWNER, id, 0, Number(materialID), quantity, { singleton: 0 });
      assert.equal(granted.success, true, granted.errorMsg);
    }
    const completed = deployment.completeConstruction(id, { session });
    assert.equal(completed.success, true, `${typeID}: ${completed.errorMsg}`);
    const ship = itemStore.findItemById(id), state = creation.readCreationState(ship);
    const template = staticCreation.getCreationTemplate(typeID), plan = creation.buildCreationSeedPlan(template);
    assert.equal(ship.itemID, id); assert.equal(ship.categoryID, 6); assert.equal(ship.groupID, 5128);
    assert.equal(deployment.readConstructionState(ship), null); assert.equal(deployment.getAssemblyRecord(id), null);
    assert.equal(state.modules.length, plan.length); assert.ok(state.modules.length > 0);
    assert.equal(state.interiorPlacements.length, template.interior_modules.length);
    assert.equal(itemStore.listContainerItems(OWNER, id).length, plan.length);
    const snapshot = new CreationService().Handle_get_creation([id], session);
    assert.equal(Object.fromEntries(snapshot.entries).modules.entries.length, plan.length);
    assert.equal(completed.data.presentation.data.entity.kind, "ship");
    const entity = completed.data.presentation.data.entity;
    assert.equal(entity.pilotCharacterID, 0); assert.equal(entity.characterID, 0); assert.equal(entity.session, null);
    assert.equal(entity.ownerID, OWNER); assert.equal(entity.inventoryCharacterID, OWNER);
    const slim = Object.fromEntries(require("../src/space/destiny").buildSlimItemDict(entity).entries);
    // Creation category66/flag183 children use the Creation model, rather than
    // the legacy category7 turret/module list in slim.modules.
    const runtimeContext = space._testing.getEntityRuntimeCreationDogmaContextForTesting(entity);
    assert.equal(runtimeContext.moduleItems.length, plan.length);
    assert.equal(deployment.completeConstruction(id).data.alreadyComplete, true);
    assert.equal(itemStore.getActiveShipItem(OWNER).itemID, capsule.data.itemID);
    assert.equal(database.read("characters", String(OWNER)).data.shipID, capsule.data.itemID);
    reports.push({ typeID, constructionSiteTypeID: definition.constructionSiteTypeID, itemID: id,
      moduleItems: plan.length, interiorPlacements: state.interiorPlacements.length, hardpoints: state.hardpoints.length,
      authoredRootPlacements: state.interiorPlacements.filter(row => row.partID === 0).length,
      sameItemID: true, categoryID: ship.categoryID, groupID: ship.groupID, entityKind: "ship", positiveGetCreation: true,
      ownerID: entity.ownerID, inventoryCharacterID: entity.inventoryCharacterID, pilotCharacterID: entity.pilotCharacterID,
      characterID: entity.characterID, session: entity.session, slimModuleCount: slim.modules.items.length,
      runtimeCreationModuleCount: runtimeContext.moduleItems.length });
  }
  const inventoryBeforeRestore = structuredClone(itemStore.listOwnedItems(OWNER));
  const sceneRestorations = [];
  const { encodeEntityBall } = require("../src/space/destiny/stream/ballEncoding");
  for (let restart = 0; restart < 2; restart += 1) {
    const scene = new space._testing.SolarSystemScene(SYSTEM);
    assert.equal(scene.getEntityByID(capsule.data.itemID), null, "active capsule waits for its pilot's login attachment");
    const restored = [];
    for (const report of reports) {
      const item = itemStore.findItemById(report.itemID);
      assert.equal(item.spaceState.offlinePersistent, false);
      const entity = scene.getEntityByID(report.itemID);
      assert.ok(entity, `completed hull ${report.itemID} must restore from its original inventory record`);
      assert.equal(entity.itemID, report.itemID);
      assert.equal(entity.ownerID, OWNER);
      assert.equal(entity.inventoryCharacterID, OWNER);
      assert.equal(entity.pilotCharacterID, 0);
      assert.equal(entity.characterID, 0);
      assert.equal(entity.session, null);
      assert.deepEqual(entity.position, item.spaceState.position);
      assert.equal(encodeEntityBall(entity, { compatibilityProfile: "frontier", clientBuild: 3693609 })[37] & 0x08, 0);
      const context = space._testing.getEntityRuntimeCreationDogmaContextForTesting(entity);
      assert.equal(context.moduleItems.length, report.moduleItems);
      assert.equal(itemStore.listContainerItems(OWNER, report.itemID).length, report.moduleItems);
      assert.equal([...scene.dynamicEntities.values()].filter(value => value.itemID === report.itemID).length, 1);
      restored.push({ itemID: entity.itemID, typeID: entity.typeID, ownerID: entity.ownerID,
        pilotCharacterID: entity.pilotCharacterID, characterID: entity.characterID, session: entity.session,
        nativeInteractive: false, moduleItems: context.moduleItems.length, position: entity.position });
    }
    assert.equal(database.read("characters", String(OWNER)).data.shipID, capsule.data.itemID);
    assert.deepEqual(itemStore.listOwnedItems(OWNER), inventoryBeforeRestore,
      "cold scene reconstruction must not replace hulls, consume materials or alter the owned fittings");
    sceneRestorations.push({ restart, restored });
  }
  if (process.env.EVEJS_TEST_3693609_CREATION_REPORT) {
    require("node:fs").writeFileSync(process.env.EVEJS_TEST_3693609_CREATION_REPORT, JSON.stringify({
      format: "evejs-3693609-creation-catalog-deployment-validation-v1", observedAtUTC: new Date().toISOString(),
      isolation: { storeDataDir: process.env.EVEJS_GAMESTORE_DATA_DIR, baselineRoot: process.env.EVEJS_TEST_STORE_BASELINE_ROOT,
        liveStoreMutated: false, nativeClientLaunched: false, activeCapsuleChanged: false,
        spacePresentation: "Real server entity factory and two cold scene restorations; no live scene or native client" },
      hulls: reports, sceneRestorations }, null, 2) + "\n");
  }
});
