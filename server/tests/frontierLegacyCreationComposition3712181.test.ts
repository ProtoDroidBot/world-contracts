import assert = require("node:assert/strict");
import test = require("node:test");

test("3712181 sends saved exterior weapon mounts in initial and live ship CR data", {
  skip: process.env.EVEJS_CLIENT_BUILD !== "3712181",
}, t => {
  const database = require("../src/gameStore");
  const config = require("../src/config");
  const inventory = require("../src/services/inventory/itemStore");
  const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
  const {
    LEGACY_SHIP_CREATION_REVISION_KEY,
    previewLegacyShipCreationLayout,
  } = require("../src/services/frontier/reflexCreationCandidate");
  const creation = require("../src/services/frontier/creationRuntime");
  const CreationService = require("../src/services/frontier/creationService");
  const space = require("../src/space/runtime");
  const destiny = require("../src/space/destiny");

  const ownerID = 140973251;
  const systemID = 30000004;
  const shipID = 299883251;
  const shipTypeID = 87847;
  const turretID = shipID + 200;
  const turretTypeID = 92402;
  const { CREATION_FITTING, CARGO_HOLD } = inventory.ITEM_FLAGS;
  const previousProfile = config.clientCompatibilityProfile;
  const previousBuild = config.clientBuild;
  const previousScene = space.scenes.get(systemID);
  config.clientCompatibilityProfile = "frontier";
  config.clientBuild = 3712181;
  t.after(() => {
    config.clientCompatibilityProfile = previousProfile;
    config.clientBuild = previousBuild;
    if (previousScene) space.scenes.set(systemID, previousScene);
    else space.scenes.delete(systemID);
    inventory.removeInventoryItem(shipID, { removeContents: true });
    database.remove("characters", String(ownerID));
  });

  const layout = previewLegacyShipCreationLayout(shipTypeID, undefined, [], [
    { itemID: turretID, typeID: turretTypeID, flagID: 27 },
  ]);
  assert.deepEqual(layout.diagnostics, []);
  const plan = creation.buildCreationSeedPlan(layout.template);
  const reusedTurret = layout.reusedTurrets[0];
  const fitted = plan.map((entry, index) => ({
    itemID: entry.interiorIndex === reusedTurret.interiorIndex && entry.hardpointIndex === reusedTurret.hardpointIndex
      ? turretID
      : shipID + index + 1,
    typeID: entry.typeID,
  }));
  const state = creation.buildSeededCreationState(layout.template, shipID, plan, fitted);
  const mounted = state.hardpoints.find(point => point.attachedItemID === turretID);
  const otherSocket = state.hardpoints.find(point => point.attachedItemID === null &&
    fitted.some(module => module.itemID === point.interiorItemID && module.typeID === 95303));
  assert.ok(mounted && otherSocket);

  assert.equal(database.write("characters", String(ownerID), {
    characterID: ownerID, solarSystemID: systemID, shipID, corporationID: 1000442,
  }, { transient: true }).success, true);
  database.ensureTable("items");
  function seed(itemID, typeID, locationID, flagID, extra = {}) {
    const item = inventory.buildInventoryItem({
      itemID, typeID, ownerID, locationID, flagID, singleton: 1, ...extra,
    });
    assert.equal(database.write("items", String(itemID), item).success, true);
  }
  seed(shipID, shipTypeID, systemID, 0, {
    customInfo: creation.customInfoWithCreationState({
      customInfo: JSON.stringify({ [LEGACY_SHIP_CREATION_REVISION_KEY]: layout.revision }),
    }, state),
    spaceState: {
      systemID, position: { x: 100, y: 200_000_000_000, z: 300_000_000_000 },
    },
  });
  for (const module of fitted) seed(module.itemID, module.typeID, shipID, CREATION_FITTING);
  inventory.resetInventoryStoreForTests();

  const scene = new space._testing.SolarSystemScene(systemID);
  space.scenes.set(systemID, scene);
  const owner: Record<string, any> = {
    characterID: ownerID, charid: ownerID, shipid: shipID, shipID,
    solarsystemid: systemID, solarsystemid2: systemID, compatibilityProfile: "frontier",
    socket: { destroyed: false }, sendNotification() { return true; },
  };
  const entity = scene.attachSession(owner, inventory.findShipItemById(shipID), {
    broadcast: false, initialStateSent: true, initialBallparkVisualsSent: true,
    initialBallparkClockSynced: true, beyonceBound: true, emitSimClockRebase: false,
    spawnAsteroidBeltRats: false,
  });
  assert.ok(entity);

  function observer(offset, visible) {
    const characterID = ownerID + offset;
    const session = {
      characterID, compatibilityProfile: "frontier", socket: { destroyed: false },
      _space: {
        systemID, shipID: shipID + offset + 300, initialStateSent: true,
        visibleDynamicEntityIDs: new Set(visible ? [shipID] : []),
      },
    };
    scene.sessions.set(characterID, session);
    return session;
  }
  const viewer = observer(1, true);
  const hidden = observer(2, false);
  const unpatched = observer(3, true);
  const service = new CreationService();
  const delivered: { session: unknown; fields: Record<string, any> }[] = [];
  t.mock.method(scene, "sendDestinyUpdates", (session, updates) => {
    for (const { payload } of updates) {
      if (payload[0] === "OnCrDataChange" && payload[1][0] === shipID) {
        delivered.push({ session, fields: unwrapMarshalValue(payload[1][1]) });
      }
    }
  });

  function readAddBalls(session) {
    const addUpdate = scene.buildAddBallsUpdatesForSession(session, [entity]).updates
      .find(update => update.payload[0] === "AddBalls2");
    assert.ok(addUpdate);
    const [, [[, addBalls]]] = addUpdate.payload;
    return unwrapMarshalValue(addBalls.items[0][1]).composition;
  }
  function readSetState(session) {
    const [, [setState]] = destiny.buildSetStatePayload(1, { solarSystemID: systemID, constellationID: 1 },
      shipID, [entity], undefined, [], [], session);
    const [, crdata] = setState.args.entries.find(([key]) => key === "crdata");
    const [, shipData] = crdata.entries.find(([id]) => id === shipID);
    return unwrapMarshalValue(shipData).composition;
  }
  assert.equal(service.Handle_enable_legacy_turret_rendering([2], viewer), false);
  assert.equal(readAddBalls(viewer), undefined);
  assert.equal(readSetState(viewer), undefined);
  assert.equal(service.Handle_enable_legacy_turret_rendering([1], hidden), true);
  assert.deepEqual(delivered, []);
  assert.equal(service.Handle_enable_legacy_turret_rendering([1], owner), true);
  assert.equal(service.Handle_enable_legacy_turret_rendering([1], viewer), true);
  assert.equal(service.Handle_enable_legacy_turret_rendering([1], viewer), true);
  assert.deepEqual(delivered.map(record => record.session), [owner, viewer]);

  const addComposition = readAddBalls(viewer);
  const setComposition = readSetState(viewer);
  assert.deepEqual(delivered[1].fields.composition, addComposition);
  assert.deepEqual(setComposition, addComposition);
  assert.equal(readAddBalls(unpatched), undefined);
  assert.equal(readSetState(unpatched), undefined);
  assert.deepEqual(addComposition.parts, [{ part_id: 0, type_id: shipTypeID, position: [0, 0, 0],
    rotation: { x: 0, y: 0, z: 0, w: 1 }, mirrored: false }]);
  assert.equal(addComposition.hardpoints.length, 1, "only occupied weapon sockets are public");
  assert.deepEqual(addComposition.hardpoints[0].position, [mounted.x, mounted.y, mounted.z]);
  assert.equal(addComposition.hardpoints[0].hardpoint_type, "weapon");
  assert.equal(addComposition.hardpoints[0].attached_type_id, turretTypeID);
  assert.equal(addComposition.hardpoints[0].attached_item_id, turretID);
  assert.equal(addComposition.hardpoints[0].interior_item_id, undefined);
  const conventional = { kind: "ship", itemID: shipID + 100, typeID: shipTypeID, categoryID: 6 };
  assert.equal(unwrapMarshalValue(destiny.buildCrDataUpdate(conventional, "frontier", viewer)).composition, undefined);
  config.clientBuild = 3693609;
  assert.equal(unwrapMarshalValue(destiny.buildCrDataUpdate(entity, "frontier", viewer)).composition, undefined);
  config.clientBuild = 3712181;

  function commit(change) {
    delivered.length = 0;
    assert.deepEqual(unwrapMarshalValue(service.Handle_commit_management_draft([shipID, [change]], owner)), []);
    assert.deepEqual(delivered.map(record => record.session), [owner, viewer]);
    assert.equal(delivered[1].fields.itemID, undefined);
    return delivered[1].fields.composition;
  }
  const moved = commit({ op: "move_attach", attachedItemID: turretID,
    interiorItemID: otherSocket.interiorItemID, hardpointIndex: otherSocket.hardpointIndex });
  assert.deepEqual(moved.hardpoints[0].position, [otherSocket.x, otherSocket.y, otherSocket.z]);
  assert.equal(moved.hardpoints[0].attached_item_id, turretID);
  const detached = commit({ op: "detach", attachedItemID: turretID,
    destLocationID: shipID, destFlagID: CARGO_HOLD });
  assert.deepEqual(detached.hardpoints, []);
  assert.equal(inventory.findItemById(turretID).flagID, CARGO_HOLD);

  assert.equal(inventory.updateShipItem(shipID, item => ({ ...item, customInfo: "" })).success, true);
  delivered.length = 0;
  scene.broadcastSlimItemChanges([entity], null, { compositionOnly: true });
  assert.deepEqual(delivered.map(record => record.fields.composition), [null, null]);
});
