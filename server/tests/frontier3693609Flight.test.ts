const test = require("node:test");
const assert = require("node:assert/strict");
const { getShipFuelPropertyAttributeEntries, usesNativeShipFuelPropertyAttributes } =
  require("../src/services/frontier/fuelPropertyCompatibility");
const target = { compatibilityProfile: "frontier", clientBuild: 3693609 };

test("supported cycle-7 builds project raw FIFO fuel properties onto separate ship attributes", () => {
  for (const clientBuild of [3693609, 3712181, 3767371]) {
    const options = { ...target, clientBuild };
    assert.equal(usesNativeShipFuelPropertyAttributes(options), true);
    assert.deepEqual(getShipFuelPropertyAttributeEntries(options), [
      [6493, "fuelEfficiency"],
      [6494, "fuelThermalInefficiency"],
      [6495, "fuelContainmentBurden"],
      [6496, "fuelVolatility"],
    ]);
  }
  for (const options of [{}, { ...target, clientBuild: 3640684 }, { ...target, clientBuild: 3693608 }, { ...target, clientBuild: 3767372 },
    { compatibilityProfile: "tranquility", clientBuild: 3712181 }]) {
    assert.equal(usesNativeShipFuelPropertyAttributes(options), false);
    assert.deepEqual(getShipFuelPropertyAttributeEntries(options).map(row => row[0]), [5607, 6123, 6124, 6311]);
  }
});

test("3767371 uses structured Creation layouts and the Stillness ability IDs", () => {
  const { buildCreationLayout, buildCreationModules } = require("../src/services/frontier/creationCompatibility");
  const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
  const template = { parts: { 0: { type_id: 95718, position: [1, 2, 3], rotation: [0, 0, 0, 1] } } };
  const state = { modules: [{ itemID: 1, typeID: 95718, abilities: ["power", "custom_adapter_command"] }] };
  const options = { ...target, clientBuild: 3767371 };
  const layout = unwrapMarshalValue(buildCreationLayout(template, options));
  const modules = unwrapMarshalValue(buildCreationModules(state, options));
  assert.deepEqual(layout.parts[0], {
    type_id: 95718, position: { x: 1, y: 2, z: 3 }, rotation: { x: 0, y: 0, z: 0, w: 1 }, mirrored: false,
  });
  assert.deepEqual(modules[1].abilities, ["power"]);
  assert.deepEqual(unwrapMarshalValue(buildCreationLayout(template, { ...options, clientBuild: 3767372 })).parts, {});
  assert.deepEqual(unwrapMarshalValue(buildCreationModules(state, target))[1].abilities,
    ["power", "custom_adapter_command"]);
});

test("actual369 Reiver repairs only owned attached thrusters, follows engine power, flies and stops, and recharges from real fuel", {
  skip: process.env.EVEJS_TEST_3693609_CREATION_CATALOG !== "1",
}, t => {
  const config = require("../src/config");
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const runtime = require("../src/space/runtime");
  const creation = require("../src/services/frontier/creationRuntime");
  const fuel = require("../src/services/frontier/fuelTankRuntime");
  const fitting = require("../src/services/fitting/liveFittingState");
  const CreationService = require("../src/services/frontier/creationService");
  const DogmaService = require("../src/services/dogma/dogmaService");
  const BeyonceService = require("../src/services/ship/beyonceService");
  const owner = 990369071, system = 39999071;
  const beforeConfig = { clientBuild: config.clientBuild, clientCompatibilityProfile: config.clientCompatibilityProfile };
  Object.assign(config, { clientBuild: 3693609, clientCompatibilityProfile: "frontier" });
  assert.equal(database.write("characters", String(owner), { characterID: owner, accountId: 1,
    characterName: "Isolated flight", corporationID: 1000442, solarSystemID: system, stationID: null }, { transient: true }).success, true);
  const created = inventory.createSpaceItemForCharacter(owner, system, 97520, { position: { x: 0, y: 0, z: 0 } });
  assert.equal(created.success, true, created.errorMsg);
  const id = created.data.itemID;
  assert.equal(inventory.setActiveShipForCharacter(owner, id).success, true);
  const notices = [];
  const session = { characterID: owner, charid: owner, clientID: owner, corporationID: 1000442,
    shipid: id, shipID: id, solarsystemid: system, solarsystemid2: system, compatibilityProfile: "frontier",
    socket: { destroyed: false }, _space: { systemID: system, shipID: id, beyonceBound: true,
      initialStateSent: true, initialBallparkClockSynced: true, initialBallparkVisualsSent: true,
      visibleDynamicEntityIDs: new Set(), visibleBubbleScopedStaticEntityIDs: new Set(), simFileTime: 134000000000000000n },
    sendNotification(...args) { notices.push(args); return true; } };
  const ensured = creation.ensureCreationState(created.data, owner);
  assert.equal(ensured.success, true, ensured.errorMsg);
  const modules = ensured.data.state.modules.map(row => inventory.findItemById(row.itemID));
  assert.equal(modules.length, 23);
  const engine = modules.find(row => row.typeID === 95320);
  const children = modules.filter(row => row.typeID === 95326);
  const capacitors = modules.filter(row => row.typeID === 95325);
  assert.equal(children.length, 6); assert.equal(capacitors.length, 2);
  const unrelated = inventory.grantItemToCharacterLocation(owner, id, 183, 95326, 1, { singleton: 1, moduleState: { online: false } });
  assert.equal(unrelated.success, true, unrelated.errorMsg);
  const unrelatedID = unrelated.data.items[0].itemID;
  // Reproduce the earlier server seed bug from the saved player hull. This
  // mutation is confined to the disposable test store.
  for (const child of children) inventory.updateInventoryItem(child.itemID, row => ({ ...row,
    moduleState: { ...row.moduleState, online: false } }));
  const moduleIDs = inventory.listContainerItems(owner, id).map(row => row.itemID);
  const canonicalBefore = inventory.findItemById(id);
  creation.ensureCreationState(canonicalBefore, owner);
  assert.ok(children.every(child => inventory.findItemById(child.itemID).moduleState.online === true));
  assert.equal(inventory.findItemById(unrelatedID).moduleState.online, false);
  assert.equal(inventory.findItemById(engine.itemID).moduleState.online, false);
  const entity = runtime._testing.buildShipEntityForTesting(session, inventory.findItemById(id), system);
  assert.equal(entity.maxVelocity, 0, "an off engine cannot receive a generic nonzero speed fallback");
  const scene = new runtime._testing.SolarSystemScene(system);
  scene.dynamicEntities.set(id, entity); scene.sessions.set(owner, session);
  const previousScene = runtime.scenes.get(system); runtime.scenes.set(system, scene);
  t.after(() => {
    if (previousScene) runtime.scenes.set(system, previousScene); else runtime.scenes.delete(system);
    for (const row of inventory.listOwnedItems(owner)) inventory.removeInventoryItem(row.itemID, { removeContents: true });
    database.remove("characters", String(owner)); Object.assign(config, beforeConfig);
  });
  const service = new CreationService();
  const dogma = new DogmaService();
  const toggle = (moduleID, on) => service.Handle_activate_ability([id, moduleID, on ? "online" : "offline"], session);
  // Hydrate once through the real shipInfo wire builder with the provider OFF.
  // Then apply only actual emitted events: rebuilding a fresh context after
  // every toggle would hide a native client's stale child effect16 cache.
  const hydration = dogma._buildShipInventoryInfoEntries(owner, id, owner, system, session, {
    creationModuleItems: runtime._testing.getEntityRuntimeCreationDogmaContextForTesting(entity).moduleItems,
  });
  const clientOnline = new Map<number, boolean>();
  const clientAttributes = new Map<number, number>();
  for (const [itemID, entry] of hydration) {
    const info = Object.fromEntries(entry.args.entries);
    clientOnline.set(itemID, info.activeEffects.entries.some(row => row[0] === 16));
    clientAttributes.set(itemID, new Map(info.attributes.entries).get(2)[0]);
  }
  assert.equal(clientOnline.get(engine.itemID), false);
  assert.ok(children.every(child => clientOnline.get(child.itemID) === false));
  const passiveModuleIDs = new Set<number>(modules.filter(row => !fitting.getTypeDogmaEffects(row.typeID).has(16)).map(row => row.itemID));
  assert.equal(passiveModuleIDs.size, 10);
  assert.ok([...passiveModuleIDs].every(itemID => clientOnline.get(itemID) === false),
    "passive cargo and fuel parts hydrate without an invented effect16");
  let noticeCursor = notices.length;
  const replayOnlineEvents = () => {
    const effects = [];
    for (const row of notices.slice(noticeCursor)) {
      if (row[0] !== "OnMultiEvent") continue;
      assert.equal(row[1], "clientID");
      for (const pair of row[2][0].items) {
        const event = pair.items[0].items;
        assert.equal(pair.items[1], event[event[0] === "OnGodmaShipEffect" ? 3 : 4]);
        if (event[0] === "OnModuleAttributeChange" && event[3] === 2) {
          clientAttributes.set(event[2], event[5]);
        } else if (event[0] === "OnGodmaShipEffect" && event[2] === 16) {
          assert.equal(event[4], event[5]);
          assert.deepEqual(event[6].items.slice(0, 3), [event[1], owner, id]);
          clientOnline.set(event[1], event[4] === 1);
          effects.push(event);
        }
      }
    }
    noticeCursor = notices.length;
    return effects;
  };
  const assertCachedChildren = on => {
    assert.equal(clientOnline.get(engine.itemID), on);
    assert.equal(clientAttributes.get(engine.itemID), on ? 1 : 0);
    for (const child of children) {
      assert.equal(clientOnline.get(child.itemID), on);
      assert.equal(clientAttributes.get(child.itemID), on ? 1 : 0);
      assert.equal(clientOnline.get(child.itemID) && clientOnline.get(engine.itemID), on);
    }
  };
  let previousPower = false;
  for (const on of [false, true, false, true]) {
    toggle(engine.itemID, on);
    const effects = replayOnlineEvents();
    assert.equal(effects.filter(event => children.some(child => child.itemID === event[1])).length,
      previousPower === on ? 0 : 6, "all six effective child transitions are delivered exactly once");
    assertCachedChildren(on);
    previousPower = on;
    assert.equal(entity.maxVelocity, on ? 360 : 0);
    const context = runtime._testing.getEntityRuntimeCreationDogmaContextForTesting(entity);
    assert.equal(context.moduleItems.filter(row => row.typeID === 95326 && row.moduleState.online).length, on ? 6 : 0);
    assert.ok(context.moduleItems.filter(row => row.typeID === 95326)
      .every(row => dogma._buildInventoryItemAttributes(row, session)[2] === (on ? 1 : 0)));
  }
  assert.equal(creation.setCreationModuleOnlineState(inventory.findItemById(id), owner,
    children[0].itemID, false, session).success, false, "attached exterior has no independent online/offline control");
  assert.equal(inventory.findItemById(children[0].itemID).moduleState.online, true);
  service.Handle_set_power_state([id, true], session);
  assert.ok(replayOnlineEvents().every(event => !passiveModuleIDs.has(event[1])),
    "global power cannot invent effect16 for passive cargo or fuel parts");
  assertCachedChildren(false);
  assert.equal(entity.maxVelocity, 0);
  assert.ok(runtime._testing.getEntityRuntimeCreationDogmaContextForTesting(entity).moduleItems
    .filter(row => row.typeID === 95326).every(row => dogma._buildInventoryItemAttributes(row, session)[2] === 0));
  assert.equal(inventory.findItemById(engine.itemID).moduleState.online, true);
  service.Handle_set_power_state([id, false], session);
  assert.ok(replayOnlineEvents().every(event => !passiveModuleIDs.has(event[1])));
  assertCachedChildren(true);
  assert.equal(entity.maxVelocity, 360);
  assert.deepEqual(inventory.listContainerItems(owner, id).map(row => row.itemID), moduleIDs);
  toggle(modules.find(row => row.typeID === 95318).itemID, true);
  toggle(capacitors[0].itemID, true);
  assert.equal(entity.capacitorCapacity, 100);
  assert.equal(scene.getShipCapacitorState(session).amount, 0, "adding capacity must not mint stored energy");
  toggle(capacitors[1].itemID, true);
  assert.equal(entity.capacitorCapacity, 200);
  assert.equal(scene.getShipCapacitorState(session).amount, 0);
  assert.equal(entity.capacitorRechargeRate, 2.4);
  const source = inventory.grantItemToCharacterLocation(owner, id, 5, 88335, 100, { singleton: 0 });
  assert.equal(source.success, true, source.errorMsg);
  dogma.Handle_LoadFuel([id, 88335, 100, null, null], session);
  assert.equal(inventory.listContainerItems(owner, id, 5).length, 0);
  assert.deepEqual(fuel.getShipFuelQueue(entity), [{ fuelTypeID: 88335, quantity: 100 }]);
  assert.deepEqual([6493, 6494, 6495, 6496].map(key => entity.passiveDerivedState.attributes[key]), [17, 4, 3, 0.6]);
  assert.equal(fuel.getFuelProperties(88335).fuelEfficiency, 17, "fuel item property IDs remain unchanged");
  const charge = runtime._testing.advanceEntityCapacitorRechargeForTesting(entity, 10, scene.getCurrentSimTimeMs() + 10000);
  assert.equal(charge.rechargedEnergy, 24);
  assert.ok(charge.consumedFuel > 0 && charge.consumedFuel < 2);
  assert.equal(scene.getShipCapacitorState(session).amount, 24);
  assert.ok(Math.abs(fuel.getShipFuelCharge(entity) - (100 - charge.consumedFuel)) < 1e-6);
  const attrs = dogma._buildShipAttributes({ characterID: owner }, inventory.findItemById(id), session);
  assert.equal(attrs[6493], 17); assert.equal(attrs[482], 200); assert.equal(attrs[18], 24);
  const beyonce = new BeyonceService();
  beyonce.Handle_CmdGotoDirection([0, 0, 1], session);
  beyonce.Handle_CmdSetSpeedFraction([0.5], session);
  const start = { ...entity.position };
  for (let i = 1; i <= 10; i++) runtime._testing.advanceMovementForTesting(entity, null, 1, Date.now() + i * 1000);
  const speed = Math.hypot(entity.velocity.x, entity.velocity.y, entity.velocity.z);
  assert.ok(speed > 100 && speed <= 180);
  assert.notDeepEqual(entity.position, start);
  beyonce.Handle_CmdStop([], session);
  for (let i = 1; i <= 50; i++) runtime._testing.advanceMovementForTesting(entity, null, 1, Date.now() + (10 + i) * 1000);
  assert.equal(entity.mode, "STOP"); assert.equal(entity.speedFraction, 0);
  assert.ok(Math.hypot(entity.velocity.x, entity.velocity.y, entity.velocity.z) < 0.01);
  assert.deepEqual(entity.manualStrafingThrust, { x: 0, y: 0, z: 0 });
  assert.deepEqual(inventory.listContainerItems(owner, id).filter(row => row.flagID === 183).map(row => row.itemID), moduleIDs);
  const allChanges = notices.filter(row => row[0] === "OnModuleAttributeChanges").flatMap(row => row[2][0].items);
  assert.ok(allChanges.some(row => row[3] === 6493 && row[5] === 17));
  assert.ok(allChanges.some(row => row[3] === 18 && row[5] > 0));
  assert.equal(fitting.getTypeDogmaAttributes(88335)[5607], 17);
  const originalState = creation.readCreationState(inventory.findItemById(id));
  const point = originalState.hardpoints.find(row => row.attachedItemID === children[0].itemID);
  const writeState = state => inventory.updateShipItem(id, row => ({ ...row,
    customInfo: creation.customInfoWithCreationState(row, state) }));
  const setChildOff = childID => inventory.updateInventoryItem(childID, row => ({ ...row,
    moduleState: { ...row.moduleState, online: false } }));
  setChildOff(children[0].itemID);
  writeState({ ...originalState, modules: [...originalState.modules, { itemID: unrelatedID, typeID: 95326 }],
    hardpoints: [...originalState.hardpoints, { ...point, attachedItemID: unrelatedID }] });
  creation.ensureCreationState(inventory.findItemById(id), owner);
  assert.equal(inventory.findItemById(children[0].itemID).moduleState.online, false);
  assert.equal(inventory.findItemById(unrelatedID).moduleState.online, false, "two children cannot claim one provider slot");
  writeState({ ...originalState, interiorPlacements: [...originalState.interiorPlacements,
    { ...originalState.interiorPlacements[0], itemID: children[0].itemID }] });
  creation.ensureCreationState(inventory.findItemById(id), owner);
  assert.equal(inventory.findItemById(children[0].itemID).moduleState.online, false, "an exterior cannot also be an interior module");
  writeState({ ...originalState, interiorPlacements: [...originalState.interiorPlacements,
    { ...originalState.interiorPlacements.find(row => row.itemID === engine.itemID) }] });
  creation.ensureCreationState(inventory.findItemById(id), owner);
  assert.equal(inventory.findItemById(children[0].itemID).moduleState.online, false, "an ambiguously placed provider is not repairable");
  writeState(originalState);
  config.clientBuild = 3640684;
  creation.ensureCreationState(inventory.findItemById(id), owner);
  assert.equal(inventory.findItemById(children[0].itemID).moduleState.online, false, "historical builds do not apply the repair");
  noticeCursor = notices.length;
  assert.equal(creation.setCreationModuleOnlineState(inventory.findItemById(id), owner,
    engine.itemID, false, session).success, true);
  assert.deepEqual(replayOnlineEvents().map(event => event[1]), [engine.itemID],
    "historical provider toggles retain their original single-module notification");
  assert.equal(creation.setCreationModuleOnlineState(inventory.findItemById(id), owner,
    engine.itemID, true, session).success, true);
  config.clientBuild = 3693609;
  creation.ensureCreationState(inventory.findItemById(id), owner);
  assert.equal(inventory.findItemById(children[0].itemID).moduleState.online, true);
});
