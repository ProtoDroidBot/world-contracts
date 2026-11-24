const assert = require("node:assert/strict");
const test = require("node:test");

test("3712181 restores saved Reiver thrust and keeps new thrusters tied to engine power", {
  skip: process.env.EVEJS_CLIENT_BUILD !== "3712181",
}, t => {
  process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const runtime = require("../src/space/runtime");
  const creation = require("../src/services/frontier/creationRuntime");
  const CreationService = require("../src/services/frontier/creationService");
  const BeyonceService = require("../src/services/ship/beyonceService");
  const owner = 990371071;
  const system = 39999071;
  const hullType = 97520;
  const engineType = 95320;
  const thrusterType = 95326;

  assert.equal(database.write("characters", String(owner), {
    characterID: owner, accountId: 1, characterName: "Isolated flight",
    corporationID: 1000442, solarSystemID: system, stationID: null,
  }, { transient: true }).success, true);
  const previousScene = runtime.scenes.get(system);
  t.after(() => {
    if (previousScene) runtime.scenes.set(system, previousScene);
    else runtime.scenes.delete(system);
    for (const row of inventory.listOwnedItems(owner)) {
      inventory.removeInventoryItem(row.itemID, { removeContents: true });
    }
    database.remove("characters", String(owner));
  });

  const start = { x: 0, y: 0, z: 0 };
  const created = inventory.createSpaceItemForCharacter(owner, system, hullType, { position: start });
  assert.equal(created.success, true, created.errorMsg);
  const ship = created.data.itemID;
  assert.equal(inventory.setActiveShipForCharacter(owner, ship).success, true);
  const shipItem = () => inventory.findItemById(ship);
  const seeded = creation.ensureCreationState(shipItem(), owner);
  assert.equal(seeded.success, true, seeded.errorMsg);
  const modules = seeded.data.state.modules;
  const engine = modules.find(row => row.typeID === engineType);
  assert.ok(engine);
  const thrusters = modules.filter(row => row.typeID === thrusterType);
  assert.equal(thrusters.length, 6);
  const wasSeededOnline = thrusters.map(row => inventory.findItemById(row.itemID).moduleState.online);

  // Reproduce the saved fitting where the engine was online and all six attached thrusters were offline.
  function savePower(itemID, online) {
    const updated = inventory.updateInventoryItem(itemID, row => ({
      ...row, moduleState: { ...row.moduleState, online },
    }));
    assert.equal(updated.success, true, updated.errorMsg);
  }
  savePower(engine.itemID, true);
  for (const thruster of thrusters) savePower(thruster.itemID, false);

  const notices: any[][] = [];
  const session = {
    characterID: owner, charid: owner, clientID: owner, corporationID: 1000442,
    shipid: ship, shipID: ship, solarsystemid: system, solarsystemid2: system,
    compatibilityProfile: "frontier", clientBuild: 3712181, socket: { destroyed: false },
    _space: { systemID: system, shipID: ship, beyonceBound: true, initialStateSent: true,
      initialBallparkClockSynced: true, initialBallparkVisualsSent: true,
      visibleDynamicEntityIDs: new Set(), visibleBubbleScopedStaticEntityIDs: new Set(),
      simFileTime: 134000000000000000n },
    sendNotification(...args) { notices.push(args); return true; },
  };
  const entity = runtime._testing.buildShipEntityForTesting(session, shipItem(), system);
  assert.equal(entity.maxVelocity, 360, "the saved engine and six thrusters restore the authored speed cap");
  assert.ok(thrusters.every(row => inventory.findItemById(row.itemID).moduleState.online));
  assert.ok(wasSeededOnline.every(online => online === true), "newly seeded attached thrusters are enabled");

  const scene = new runtime._testing.SolarSystemScene(system);
  scene.dynamicEntities.set(ship, entity);
  scene.sessions.set(owner, session);
  runtime.scenes.set(system, scene);
  const controls = new BeyonceService();
  const service = new CreationService();
  const speed = () => Math.hypot(entity.velocity.x, entity.velocity.y, entity.velocity.z);
  function changeEnginePower(online) {
    const cursor = notices.length;
    assert.ok(service.Handle_activate_ability(
      [ship, engine.itemID, online ? "online" : "offline"], session,
    ));
    const events = notices.slice(cursor).filter(([name]) => name === "OnMultiEvent")
      .flatMap(([, , args]) => args[0].items.map(pair => pair.items[0].items));
    const childIDs = thrusters.map(row => row.itemID);
    const effects = events.filter(event =>
      event[0] === "OnGodmaShipEffect" && event[2] === 16 && childIDs.includes(event[1]));
    assert.deepEqual(effects.map(event => event[1]).sort(), childIDs.sort());
    for (const effect of effects) {
      assert.equal(effect[4], Number(online));
      assert.equal(effect[5], Number(online));
    }
  }
  function assertEffectiveThrusterPower(online) {
    const { moduleItems } = runtime._testing.getEntityRuntimeCreationDogmaContextForTesting(entity);
    const attached = moduleItems.filter(row => row.typeID === thrusterType);
    assert.equal(attached.length, thrusters.length);
    for (const thruster of attached) assert.equal(thruster.moduleState.online, online);
  }

  assertEffectiveThrusterPower(true);
  controls.Handle_CmdSetHeading([[1, 0, 0]], session);
  controls.Handle_CmdSetSpeedFraction([1], session);
  const now = scene.getCurrentSimTimeMs();
  for (let step = 1; step <= 10; step++) {
    runtime._testing.advanceMovementForTesting(entity, null, 1, now + step * 1000);
  }
  assert.ok(speed() > 100 && speed() <= 360);
  assert.notDeepEqual(entity.position, start);

  changeEnginePower(false);
  assertEffectiveThrusterPower(false);
  assert.equal(entity.maxVelocity, 0);
  assert.ok(thrusters.every(row => inventory.findItemById(row.itemID).moduleState.online));
  assert.equal(runtime._testing.buildShipEntityForTesting(session, shipItem(), system).maxVelocity, 0);
  assert.equal(creation.setCreationModuleOnlineState(shipItem(), owner,
    thrusters[0].itemID, false, session).success, false);
  changeEnginePower(true);
  assertEffectiveThrusterPower(true);
  assert.equal(entity.maxVelocity, 360);
});
