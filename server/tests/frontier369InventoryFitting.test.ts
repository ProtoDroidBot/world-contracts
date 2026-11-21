"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");

test("actual369 Reiver inventory exposes authored Creation cargo capacity and reversible same-hold partial stacks", {
  skip: process.env.EVEJS_TEST_3693609_CREATION_CATALOG !== "1",
}, t => {
  const database = require("../src/gameStore");
  const config = require("../src/config");
  const inventory = require("../src/services/inventory/itemStore");
  const creation = require("../src/services/frontier/creationRuntime");
  const fitting = require("../src/_secondary/fitting/fittingRuntime");
  const dogma = require("../src/services/fitting/liveFittingState");
  const InvBroker = require("../src/services/inventory/invBrokerService");
  const staticCreation = require("../src/services/frontier/creationStaticData");
  const validation = require("../src/services/frontier/creationLayoutValidation");
  const OWNER = 990369081, SYSTEM = 30000004, previousBuild = config.clientBuild, previousProfile = config.clientCompatibilityProfile;
  config.clientBuild = 3693609; config.clientCompatibilityProfile = "frontier";
  assert.equal(database.write("characters", String(OWNER), { characterID: OWNER, accountId: 1,
    characterName: "369 inventory fixture", corporationID: 1000442, solarSystemID: SYSTEM, stationID: null }, { transient: true }).success, true);
  t.after(() => {
    for (const actor of [OWNER, OWNER + 1]) {
      for (const item of inventory.listOwnedItems(actor)) inventory.removeInventoryItem(item.itemID, { removeContents: true });
      database.remove("characters", String(actor));
    }
    config.clientBuild = previousBuild; config.clientCompatibilityProfile = previousProfile;
  });
  const created = inventory.createSpaceItemForCharacter(OWNER, SYSTEM, 97520, { position: { x: 100, y: 100, z: 100 } });
  assert.equal(created.success, true, created.errorMsg);
  const ship = created.data, id = ship.itemID;
  assert.equal(inventory.setActiveShipForCharacter(OWNER, id).success, true);
  const state = creation.readCreationState(ship), moduleIDs = state.modules.map(module => module.itemID);
  assert.equal(moduleIDs.length, 23);
  const session = { characterID: OWNER, charid: OWNER, clientID: OWNER, shipid: id, shipID: id,
    solarsystemid2: SYSTEM, solarsystemid: SYSTEM, stationID: null, sendNotification() { return true; },
    currentBoundObjectID: `test:369-inventory:${id}` };
  const broker = new InvBroker();
  broker._rememberBoundContext(session.currentBoundObjectID, { inventoryID: id, locationID: SYSTEM, flagID: 5,
    kind: "shipInventory", ownerID: OWNER });
  const resources = fitting.getShipFittingSnapshot(OWNER, id, { forceRefresh: true }).resourceState;
  const creationCapacity = creation.getCreationStateCapacities(ship, OWNER, state);
  const info = Object.fromEntries(broker.Handle_GetCapacity([5], session).args.entries);
  const layoutDiagnostics = validation.validateCreationLayout(state, staticCreation.getCreationTemplate(97520));
  assert.deepEqual(layoutDiagnostics, [], "all 23 real target modules pass the exact369 3D layout validator");
  const receiver = inventory.listContainerItems(OWNER, id, 183).find(item => item.typeID === 95303);
  assert.ok(receiver);
  assert.equal(creation.setCreationModuleOnlineState(ship, OWNER, receiver.itemID, true, session).success, true);
  const moduleRowsBeforeToggle = structuredClone(inventory.listContainerItems(OWNER, id, 183));
  const Service = require("../src/services/frontier/creationService");
  const service = new Service();
  const offline = service.Handle_activate_ability([id, receiver.itemID, "offline"], session, {});
  assert.ok(offline.entries.some(([key]) => key === "server_time"));
  assert.equal(creation.isCreationModuleOnline(inventory.findItemById(receiver.itemID)), false);
  const online = service.Handle_activate_ability([id, receiver.itemID, "online"], session, {});
  assert.ok(online.entries.some(([key]) => key === "server_time"));
  assert.equal(creation.isCreationModuleOnline(inventory.findItemById(receiver.itemID)), true);
  assert.deepEqual(inventory.listContainerItems(OWNER, id, 183), moduleRowsBeforeToggle,
    "receiver OFF/ON preserves module IDs and the other 22 module records");
  const diagnostic = {
    resourceState: resources, creationCapacity, inventoryCapacity: info,
    fittedModuleItems: moduleIDs.length, layoutDiagnostics,
    fuelTypeDogma88335: dogma.getTypeDogmaAttributes(88335),
    engineTypeDogma95320: dogma.getTypeDogmaAttributes(95320),
  };
  if (process.env.EVEJS_TEST_3693609_INVENTORY_REPORT) require("node:fs").writeFileSync(
    process.env.EVEJS_TEST_3693609_INVENTORY_REPORT, JSON.stringify(diagnostic, null, 2) + "\n");
  assert.ok(creationCapacity.cargoCapacity > 0, "authored cargo modules provide positive cargo capacity");
  assert.equal(info.capacity, creationCapacity.cargoCapacity, "inventory capacity includes real Creation dogma");
  const fuel = inventory.grantItemToCharacterLocation(OWNER, id, 5, 88335, 1000, { singleton: 0 });
  assert.equal(fuel.success, true, fuel.errorMsg);
  const sourceID = fuel.data.itemID ?? fuel.data.items[0].itemID;
  const before = Object.fromEntries(broker.Handle_GetCapacity([5], session).args.entries);
  assert.equal(before.used, 280); assert.equal(before.capacity, 216);
  const splitID = broker.Handle_Add([sourceID, id], session, { flag: 5, qty: 1 });
  assert.ok(Number(splitID) > 0); assert.notEqual(Number(splitID), sourceID);
  const fuelRows = () => inventory.listContainerItems(OWNER, id, 5).filter(item => item.typeID === 88335);
  assert.deepEqual(fuelRows().map(item => item.stacksize).sort((a, b) => a - b), [1, 999]);
  assert.equal(broker.Handle_StackAll([5], session), true);
  assert.deepEqual(fuelRows().map(item => item.stacksize), [1000]);
  assert.deepEqual(Object.fromEntries(broker.Handle_GetCapacity([5], session).args.entries), before);
  assert.deepEqual(creation.readCreationState(inventory.findItemById(id)).modules.map(module => module.itemID), moduleIDs);
  const stable = structuredClone(inventory.getAllItems());
  assert.throws(() => broker.Handle_GetCapacity([5], { ...session, characterID: OWNER + 1, charid: OWNER + 1 }), error =>
    JSON.stringify(error.machoErrorResponse).includes("FakeItemNotFound"));
  assert.deepEqual(inventory.getAllItems(), stable, "foreign capacity reads do not change owner inventory");
  assert.equal(database.write("characters", String(OWNER + 1), { characterID: OWNER + 1, accountId: 2,
    characterName: "Foreign inventory fixture", corporationID: 1000442, solarSystemID: SYSTEM, stationID: null }, { transient: true }).success, true);
  const foreignCapsule = inventory.createSpaceItemForCharacter(OWNER + 1, SYSTEM, 670, { position: { x: 1000, y: 1000, z: 1000 } });
  assert.equal(foreignCapsule.success, true);
  assert.equal(inventory.setActiveShipForCharacter(OWNER + 1, foreignCapsule.data.itemID).success, true);
  const foreignModule = inventory.grantItemToCharacterLocation(OWNER + 1, foreignCapsule.data.itemID, 5, 95315, 1, { singleton: 1 });
  assert.equal(foreignModule.success, true);
  const foreignModuleID = foreignModule.data.itemID ?? foreignModule.data.items[0].itemID;
  const draftBefore = structuredClone(inventory.getAllItems());
  const foreignDraft = creation.stageCreationChanges(state, staticCreation.getCreationTemplate(97520), id, OWNER, [{
    op: "add", itemID: foreignModuleID, typeID: 95315, partID: state.interiorPlacements[0].partID,
    x: 0, y: 0, z: 0, rotationX: 0, rotationY: 0, rotationZ: 0,
  }]);
  assert.equal(foreignDraft.diagnostic.code, "item_unavailable");
  assert.deepEqual(inventory.getAllItems(), draftBefore, "a foreign fitting source cannot enter an owned Creation draft");
  const beforeForeignMove = structuredClone(inventory.getAllItems());
  let foreignResult;
  try {
    foreignResult = broker.Handle_Add([sourceID, id], { ...session, characterID: OWNER + 1, charid: OWNER + 1,
      shipID: foreignCapsule.data.itemID, shipid: foreignCapsule.data.itemID }, { flag: 5, qty: 1 });
  } catch (error) {
    assert.ok(error.machoErrorResponse, "owner denial is a wrapped native error"); foreignResult = null;
  }
  assert.equal(foreignResult, null);
  assert.deepEqual(inventory.getAllItems(), beforeForeignMove, "another selected character cannot split this active hull's cargo");
  const foreignSession = { ...session, characterID: OWNER + 1, charid: OWNER + 1,
    shipID: foreignCapsule.data.itemID, shipid: foreignCapsule.data.itemID, currentBoundObjectID: "test:foreign-own-cargo" };
  broker._rememberBoundContext(foreignSession.currentBoundObjectID, { inventoryID: foreignCapsule.data.itemID,
    locationID: SYSTEM, flagID: 5, kind: "shipInventory", ownerID: OWNER + 1 });
  assert.throws(() => broker.Handle_Add([sourceID, id], foreignSession, { flag: 5, qty: 1 }), error =>
    JSON.stringify(error.machoErrorResponse).includes("FakeItemNotFound"));
  assert.deepEqual(inventory.getAllItems(), beforeForeignMove, "foreign source protection also holds with the attacker's own bound destination");
  config.clientBuild = 3640684;
  assert.equal(Object.fromEntries(broker.Handle_GetCapacity([5], session).args.entries).capacity, resources.cargoCapacity);
  config.clientBuild = 3693609;
  const cargoModule = inventory.listContainerItems(OWNER, id, 183).find(item => item.typeID === 95315);
  assert.equal(inventory.updateInventoryItem(cargoModule.itemID, item => ({ ...item, locationID: OWNER })).success, true);
  assert.equal(Object.fromEntries(broker.Handle_GetCapacity([5], session).args.entries).capacity, 180,
    "a stale reference to an owned module outside this ship does not provide capacity");
  assert.equal(inventory.updateInventoryItem(cargoModule.itemID, () => cargoModule).success, true);
  const unitVolume = inventory.getInventoryItemUnitVolume(inventory.findItemById(sourceID));
  assert.ok(unitVolume > 0);
  const tooMuch = Math.ceil(216 / unitVolume) + 1001;
  const external = inventory.grantItemToCharacterLocation(OWNER, OWNER, 0, 88335, tooMuch, { singleton: 0 });
  assert.equal(external.success, true, external.errorMsg);
  const externalID = external.data.itemID ?? external.data.items[0].itemID;
  const beforeOverflow = structuredClone(inventory.getAllItems());
  assert.throws(() => broker.Handle_Add([externalID, OWNER], session, { flag: 5, qty: tooMuch }), error =>
    JSON.stringify(error.machoErrorResponse).includes("NotEnoughCargoSpace"));
  assert.deepEqual(inventory.getAllItems(), beforeOverflow, "overflow denial does not spend, split or transfer items");
  if (process.env.EVEJS_TEST_3693609_INVENTORY_REPORT) require("node:fs").writeFileSync(
    process.env.EVEJS_TEST_3693609_INVENTORY_REPORT, JSON.stringify({ ...diagnostic,
      validation: { passed: true, cargoCapacity: 216, fuelStackQuantity: 1000, partialMoveQuantity: 1,
        fuelUnitVolume: 0.28, usedVolumeBeforeAndAfter: 280, overfullCargoPreservedWithoutTruncationOrEnlargement: true,
        splitQuantities: [999, 1], mergedQuantity: 1000, unchangedUsedCapacityAfterMerge: true,
        moduleIDsPreserved: true, foreignCharacterAddDeniedWithoutMutation: true, overflowAddDeniedWithoutMutation: true,
        receiverNativeOfflineOnlineRpcRoundTrip: true, receiverTypeID: 95303,
        staleModuleOutsideShipExcluded: true, historicalBuildBehaviorPreserved: true, liveStateMutated: false } }, null, 2) + "\n");
});
