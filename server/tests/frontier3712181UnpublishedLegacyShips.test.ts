"use strict";

// Run with EVEJS_TEST_3712181_UNPUBLISHED_LEGACY=1 through the isolated runner
// against the exact 3712181 generated seed. Candidate hulls and engines are
// provisioned for qualification without exposing a player acquisition path.
const assert = require("node:assert/strict");
const path = require("node:path");
const test = require("node:test");

const SYSTEM = 30000004;
const STATION = 64000001;
const MAUL = 82430;
const LORHA = 82426;
const RUNNER = 84216;
const UNSTABLE_FUEL = 77818;
const EU40_FUEL = 78516;
const START = 1700000000000;
const QUALIFICATIONS = [
  {
    name: "Crawler and Jauv for Mini Berth", ownerID: 990371075,
    haulerTypeID: MAUL, haulerCapacity: 20_800, fuelTypeID: UNSTABLE_FUEL,
    candidates: [
      { typeID: 84213, name: "Crawler", groupID: 31, graphicID: 27630,
        packagedVolume: 500, cargo: 440, fuel: 150, speed: 250, slots: [2, 1, 1], engineTypeID: 77753 },
      { typeID: 77799, name: "Jauv", groupID: 237, graphicID: 26977,
        packagedVolume: 20_500, cargo: 520, fuel: 360, speed: 290, slots: [2, 2, 2], engineTypeID: 81846 },
    ],
  },
  {
    name: "Samoskyd-1 and Harpia for regular Berth", ownerID: 990371076,
    haulerTypeID: LORHA, haulerCapacity: 6240, fuelTypeID: EU40_FUEL,
    candidates: [
      { typeID: 81810, name: "Samoskyd-1", groupID: 25, graphicID: 27369,
        packagedVolume: 2500, cargo: 5720, fuel: 300, speed: 305, slots: [0, 2, 4], engineTypeID: 78490 },
      { typeID: 82427, name: "Harpia", groupID: 420, graphicID: 27402,
        packagedVolume: 5000, cargo: 3120, fuel: 1020, speed: 324, slots: [3, 4, 3], engineTypeID: 78490 },
    ],
  },
];

function ok(result, stage: string) {
  assert.equal(result.success, true, `${stage}: ${result.errorMsg}`);
  return result.data;
}

function distance(left, right) {
  return Math.hypot(left.x - right.x, left.y - right.y, left.z - right.z);
}

for (const qualification of QUALIFICATIONS) {
  test(`3712181 qualifies ${qualification.name} without exposing shipyard recipes`, {
    skip: process.env.EVEJS_TEST_3712181_UNPUBLISHED_LEGACY !== "1",
  }, t => qualifyCandidates(t, qualification));
}

function qualifyCandidates(t, { ownerID, haulerTypeID, haulerCapacity, fuelTypeID, candidates }) {
  t.mock.timers.enable({ apis: ["Date"], now: START });
  const config = require("../src/config");
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const fitting = require("../src/services/fitting/liveFittingState");
  const space = require("../src/space/runtime");
  const transitions = require("../src/space/transitions");
  const { getCreationTemplate, getCreationTemplateForItem } = require("../src/services/frontier/creationStaticData");
  const { readCreationState } = require("../src/services/frontier/creationRuntime");
  const { listBlueprintsForFacility } = require("../src/services/frontier/industryBlueprints");
  const { getShipFuelCharge } = require("../src/services/frontier/fuelTankRuntime");
  const { loadCollisionBundle } = require("../src/space/destiny/collision/collisionBundle");
  const ShipService = require("../src/services/ship/shipService");
  const DogmaService = require("../src/services/dogma/dogmaService");
  const InvBrokerService = require("../src/services/inventory/invBrokerService");
  const BeyonceService = require("../src/services/ship/beyonceService");
  const { CARGO_HOLD, HANGAR, ENGINE_SLOT } = inventory.ITEM_FLAGS;
  const snapshot = {
    clientBuild: config.clientBuild,
    clientCompatibilityProfile: config.clientCompatibilityProfile,
    frontierLocalShipyardEnabled: config.frontierLocalShipyardEnabled,
  };
  const previousScene = space.scenes.get(SYSTEM);
  Object.assign(config, { clientBuild: 3712181, clientCompatibilityProfile: "frontier",
    frontierLocalShipyardEnabled: true });
  t.after(() => {
    if (previousScene) space.scenes.set(SYSTEM, previousScene);
    else space.scenes.delete(SYSTEM);
    for (const item of inventory.listOwnedItems(ownerID)) inventory.removeInventoryItem(item.itemID, { removeContents: true });
    database.remove("characters", String(ownerID));
    Object.assign(config, snapshot);
  });
  const baseline = process.env.EVEJS_TEST_STORE_BASELINE_ROOT;
  assert.ok(baseline, "the qualification needs the exact generated seed and its collision asset");
  const collision = loadCollisionBundle(path.join(baseline, "assets", "collision", "bundle.collision"));
  ok(database.write("characters", String(ownerID), {
    characterID: ownerID, accountId: 1, characterName: "Isolated legacy candidates",
    corporationID: 1000442, solarSystemID: SYSTEM, stationID: STATION,
  }, { transient: true }), "create owner");

  let scene = new space._testing.SolarSystemScene(SYSTEM);
  space.scenes.set(SYSTEM, scene);
  function makeSession(shipID = 0, stationID: number | null = STATION): Record<string, any> {
    return {
      characterID: ownerID, charid: ownerID, clientID: ownerID, accountID: 1, corporationID: 1000442,
      solarsystemid: SYSTEM, solarsystemid2: SYSTEM, shipid: shipID, shipID,
      stationid: stationID, stationid2: stationID, stationID,
      compatibilityProfile: "frontier", clientBuild: 3712181,
      socket: { destroyed: false, destroy() { this.destroyed = true; } },
      sendNotification() { return true; }, sendSessionChange() { return true; },
    };
  }
  let session = makeSession();
  const ship = new ShipService();
  const dogma = new DogmaService();
  const broker = new InvBrokerService();
  const controls = new BeyonceService();
  const find = itemID => inventory.findItemById(itemID);
  const enabledOutputs = [88069, 88070, 88071].flatMap(facilityTypeID =>
    listBlueprintsForFacility(facilityTypeID).map(blueprint => blueprint.primary_type_id));
  assert.ok(enabledOutputs.includes(RUNNER), "existing opt-in recipes are visible during the qualification");

  function readyForFlight() {
    Object.assign(session._space, { beyonceBound: true, initialStateSent: true,
      initialBallparkClockSynced: true, initialBallparkVisualsSent: true });
    return scene.getShipEntityForSession(session);
  }
  function tick() {
    const next = Date.now() + 1000;
    t.mock.timers.setTime(next);
    scene.tick(next);
  }
  function tickUntil(predicate, seconds = 90) {
    for (let step = 0; step < seconds && !predicate(); step++) tick();
    return predicate();
  }
  function speed(entity) {
    return Math.hypot(entity.velocity.x, entity.velocity.y, entity.velocity.z);
  }
  function grant(typeID, singleton = 0, quantity = 1) {
    return ok(inventory.grantItemToCharacterLocation(ownerID, STATION, HANGAR, typeID, quantity, { singleton }),
      `grant ${typeID}`).items[0];
  }
  function bindInventory(result) {
    session.currentBoundObjectID = broker._extractBoundObjectId(result);
    assert.ok(session.currentBoundObjectID);
  }
  function warp(entity, point, label) {
    const capacitorBefore = scene.getShipCapacitorState(session).amount;
    const fuelBefore = getShipFuelCharge(entity);
    ok(space.warpToPoint(session, point), label);
    assert.ok(entity.pendingWarp, `${label}: accepted as a real warp`);
    assert.ok(tickUntil(() => Boolean(entity.warpState) && !entity.pendingWarp), `${label}: alignment entered warp`);
    assert.ok(scene.getShipCapacitorState(session).amount < capacitorBefore, `${label}: capacitor debit`);
    assert.ok(tickUntil(() => !entity.warpState && !entity.pendingWarp), `${label}: landed`);
    assert.ok(distance(entity.position, point) < 500, `${label}: reached the specified coordinates`);
    assert.ok(getShipFuelCharge(entity) < fuelBefore, `${label}: propulsion fuel debit`);
  }

  const hauler = grant(haulerTypeID, 1);
  assert.equal(inventory.getItemMetadata(haulerTypeID).published, true);
  for (const candidate of candidates) {
    const { typeID, name, groupID, graphicID, packagedVolume, cargo, fuel, slots, engineTypeID } = candidate;
    const metadata = inventory.getItemMetadata(typeID);
    assert.equal(metadata.name, name);
    assert.equal(metadata.groupID, groupID);
    assert.equal(metadata.categoryID, 6);
    assert.equal(metadata.graphicID, graphicID);
    assert.equal(metadata.published, false);
    assert.ok(collision.getMetadata(graphicID)?.boundingRadius > 0, `${name}: exact hull collision exists`);
    assert.equal(getCreationTemplate(typeID), null);
    assert.ok(!enabledOutputs.includes(typeID), `${name}: qualification adds no recipe`);
    const count = fitting.getShipSlotCounts(typeID);
    assert.deepEqual([count.high, count.med, count.low], slots);
    assert.equal(count.engine, 1);

    const packaged = grant(typeID);
    const itemID = packaged.itemID;
    assert.equal(packaged.singleton, 0);
    assert.equal(getCreationTemplateForItem(packaged), null);
    assert.equal(inventory.getInventoryItemUnitVolume(packaged), packagedVolume);
    assert.ok(ship.Handle_ActivateShip([hauler.itemID], session, {}));
    bindInventory(broker.Handle_GetInventoryFromId([hauler.itemID], session, {}));
    assert.equal(broker.Handle_Add([itemID, STATION], session, { flag: CARGO_HOLD }), itemID);
    assert.deepEqual(Object.fromEntries(broker.Handle_GetCapacity([CARGO_HOLD], session).args.entries), {
      capacity: haulerCapacity,
      used: packagedVolume,
    });
    assert.equal(find(itemID).locationID, hauler.itemID);
    assert.equal(find(itemID).singleton, 0);
    bindInventory(broker.Handle_GetInventory([STATION], session));
    assert.equal(broker.Handle_Add([itemID, hauler.itemID], session, { flag: HANGAR }), itemID);
    assert.equal(find(itemID).locationID, STATION);
    assert.equal(ship.Handle_AssembleShip([[itemID]], session, {})[0].items.length, 1);
    assert.equal(find(itemID).singleton, 1);
    assert.equal(find(itemID).typeID, typeID);
    assert.equal(getCreationTemplateForItem(find(itemID)), null);
    assert.equal(readCreationState(find(itemID)), null);
    assert.deepEqual(inventory.listContainerItems(ownerID, itemID), []);
    assert.ok(ship.Handle_ActivateShip([itemID], session, {}));

    const engine = grant(engineTypeID);
    bindInventory(broker.Handle_GetInventoryFromId([itemID], session, {}));
    assert.equal(broker.Handle_Add([engine.itemID, STATION], session, { flag: 0, qty: 1 }), engine.itemID);
    assert.equal(find(engine.itemID).locationID, itemID);
    assert.equal(find(engine.itemID).flagID, ENGINE_SLOT);
    assert.equal(find(engine.itemID).moduleState.online, true);
    if (fuelTypeID === EU40_FUEL) {
      const source = grant(fuelTypeID, 0, fuel);
      assert.equal(dogma.Handle_LoadFuel([itemID, fuelTypeID, fuel, [source.itemID], STATION], session), null);
      assert.equal(find(source.itemID), null);
    } else {
      assert.equal(dogma.Handle_LoadFuel([itemID, fuelTypeID, fuel], session), null);
    }
    assert.equal(getShipFuelCharge(find(itemID)), fuel);

    ok(transitions.undockSession(session), `${name} undock`);
    let entity = readyForFlight();
    assert.equal(entity.itemID, itemID);
    assert.equal(entity.typeID, typeID);
    assert.equal(entity.maxVelocity, candidate.speed);
    assert.equal(entity.passiveDerivedState.cargoCapacity, cargo);
    const undockPosition = { ...entity.position };
    controls.Handle_CmdSetHeading([[1, 0, 0]], session);
    controls.Handle_CmdSetSpeedFraction([1], session);
    assert.ok(tickUntil(() => speed(entity) > 100 && distance(entity.position, undockPosition) > 100, 15),
      `${name} accelerates and moves on a heading`);
    assert.ok(speed(entity) <= candidate.speed);
    controls.Handle_CmdStop([], session);
    assert.equal(entity.mode, "STOP");
    assert.ok(tickUntil(() => speed(entity) < 0.01, 180), `${name} brakes to a stop`);
    warp(entity, { ...undockPosition, x: undockPosition.x + 2_000_000 }, `${name} outbound warp`);

    ok(space.persistSessionShipState(session), `${name} save`);
    ok(database.flushAllSync(), `${name} flush`);
    const saved = structuredClone(find(itemID));
    scene = new space._testing.SolarSystemScene(SYSTEM);
    space.scenes.set(SYSTEM, scene);
    session = makeSession(itemID, null);
    assert.equal(transitions.restoreSpaceSession(session), true);
    entity = readyForFlight();
    assert.equal(entity.itemID, itemID);
    assert.equal(entity.typeID, typeID);
    assert.deepEqual(entity.position, saved.spaceState.position);
    assert.equal(getShipFuelCharge(entity), getShipFuelCharge(saved));
    assert.equal(find(engine.itemID).locationID, itemID);
    assert.equal(find(engine.itemID).moduleState.online, true);

    warp(entity, undockPosition, `${name} return warp`);
    assert.ok(space.canDockAtStation(session, STATION), `${name} is eligible to dock at its origin station`);
    assert.ok(controls.Handle_CmdDock([STATION], session));
    assert.ok(tickUntil(() => Number(session.stationid2 || session.stationid) === STATION), `${name} docked`);
    assert.equal(find(itemID).locationID, STATION);
    assert.equal(find(itemID).flagID, HANGAR);
    assert.equal(find(itemID).typeID, typeID);
    assert.equal(getCreationTemplateForItem(find(itemID)), null);
  }
}
