"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const config = require("../src/config");
const database = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const registry = require("../src/services/inventory/itemTypeRegistry");
const runtime = require("../src/space/runtime");
const transitions = require("../src/space/transitions");
const worldData = require("../src/space/worldData");

const shapeUndockTransition =
  transitions._testing.applyUndockSessionChangeShapeForTesting;
const preserveShipConditionState =
  transitions._testing.preserveShipConditionStateForTransitionForTesting;

test("undock session changes clear both station identities before entering space", () => {
  const plan = {
    sessionChanges: {
      locationid: [64000001, 30000004],
      solarsystemid: [null, 30000004],
      stationid2: [64000001, null],
      stationid: [64000001, null],
    },
  };

  assert.equal(shapeUndockTransition(plan), plan);
  assert.deepEqual(Object.keys(plan.sessionChanges), [
    "stationid",
    "stationid2",
    "locationid",
    "solarsystemid",
  ]);
  assert.deepEqual(plan.sessionChanges.stationid2, [64000001, null]);
});

test("dock and undock transitions preserve damage, capacitor, shields, and fuel", () => {
  const ship = {
    itemID: 140000010,
    conditionState: {
      damage: 0.41,
      armorDamage: 0.32,
      shieldCharge: 0.23,
      charge: 0.14,
      incapacitated: false,
      fuelCharge: 75,
      fuelTypeID: 77818,
      fuelQueue: [{ fuelTypeID: 77818, quantity: 75 }],
      temperature: 612,
    },
  };

  const preserved = preserveShipConditionState(ship);

  assert.notEqual(preserved, ship);
  assert.deepEqual(preserved.conditionState, ship.conditionState);
  assert.equal(preserved.conditionState.damage, 0.41);
  assert.equal(preserved.conditionState.armorDamage, 0.32);
  assert.equal(preserved.conditionState.shieldCharge, 0.23);
  assert.equal(preserved.conditionState.charge, 0.14);
});

function undockFromKeep(t, solidOverlap = false) {
  const characterID = 990369091;
  const systemID = 30000004;
  const stationID = 64000001;
  const stationPosition = { x: 100_000_000_000, y: 200_000_000_000, z: 300_000_000_000 };
  const undockPosition = { ...stationPosition, y: stationPosition.y + 40_000 };
  const undockDirection = { x: 0, y: 1, z: 0 };
  const station = {
    stationID,
    solarSystemID: systemID,
    stationTypeID: 990369092,
    stationName: "Fixture Keep",
    position: stationPosition,
    radius: 33_811,
    undockPosition,
    undockDirection,
  };
  const previousScene = runtime.scenes.get(systemID);
  const previousConfig = [config.clientBuild, config.clientCompatibilityProfile];
  config.clientBuild = 3712181;
  config.clientCompatibilityProfile = "frontier";
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 1700000000000 });
  t.mock.method(worldData, "getStationByID", id => id === stationID ? station : null);
  t.mock.method(worldData, "getStationsForSystem", () => [station]);
  t.mock.method(worldData, "getCelestialsForSystem", () => [{
    itemID: 412000001,
    solarSystemID: systemID,
    typeID: 88163,
    kind: "lagrangePoint",
    itemName: "P1 L1",
    position: stationPosition,
    radius: 105_000,
  }]);
  registry._setEntriesForTests([
    { typeID: 670, groupID: 29, categoryID: 6, name: "Capsule", radius: 2, volume: 1 },
  ]);
  t.after(() => {
    if (previousScene) runtime.scenes.set(systemID, previousScene);
    else runtime.scenes.delete(systemID);
    for (const item of inventory.listOwnedItems(characterID)) {
      inventory.removeInventoryItem(item.itemID, { removeContents: true });
    }
    database.remove("characters", String(characterID));
    registry._setEntriesForTests();
    [config.clientBuild, config.clientCompatibilityProfile] = previousConfig;
  });
  assert.equal(database.write("characters", String(characterID), {
    characterID,
    characterName: "Undock Fixture",
    corporationID: 1000442,
    solarSystemID: systemID,
    stationID,
  }, { transient: true }).success, true);
  const grant = inventory.grantItemToCharacterLocation(
    characterID, stationID, inventory.ITEM_FLAGS.HANGAR, 670, 1,
    { individualItems: true, singleton: 1 },
  );
  assert.equal(grant.success, true, grant.errorMsg);
  const shipID = grant.data.items[0].itemID;
  assert.equal(inventory.setActiveShipForCharacter(characterID, shipID).success, true);

  const scene = new runtime._testing.SolarSystemScene(systemID);
  runtime.scenes.set(systemID, scene);
  const obstaclePosition = { ...undockPosition, z: undockPosition.z + 20 };
  const obstacleRadius = 50;
  if (solidOverlap) {
    assert.equal(scene.addStaticEntity({
      kind: "dungeonProp",
      itemID: 912000001,
      position: obstaclePosition,
      radius: obstacleRadius,
    }), true);
  }
  const session = {
    characterID,
    clientID: characterID,
    shipid: shipID,
    stationid: stationID,
    solarsystemid2: systemID,
    compatibilityProfile: "frontier",
    socket: { destroyed: false },
    sendNotification() { return true; },
    sendSessionChange() { return true; },
  };
  const result = transitions.undockSession(session);
  assert.equal(result.success, true, result.errorMsg);
  const ship = scene.getShipEntityForSession(session);
  assert.ok(ship);
  const savedState = inventory.findShipItemById(shipID).spaceState;
  assert.deepEqual(savedState.position, ship.position);
  assert.deepEqual(ship.direction, undockDirection);
  assert.equal(ship.mode, "GOTO");
  assert.equal(ship.speedFraction, 1);
  assert.ok(ship.maxVelocity > 0);
  assert.deepEqual(ship.velocity, { x: 0, y: ship.maxVelocity, z: 0 });
  assert.deepEqual(savedState.velocity, ship.velocity);
  return { ship, undockPosition, obstaclePosition, obstacleRadius };
}

test("undock keeps the station's authored position and velocity inside a nonphysical marker", t => {
  const { ship, undockPosition } = undockFromKeep(t);
  assert.deepEqual(ship.position, undockPosition);
});

test("undock clears a solid overlap and retains its launch movement", t => {
  const { ship, undockPosition, obstaclePosition, obstacleRadius } = undockFromKeep(t, true);
  assert.notDeepEqual(ship.position, undockPosition);
  const separation = Math.hypot(
    ship.position.x - obstaclePosition.x,
    ship.position.y - obstaclePosition.y,
    ship.position.z - obstaclePosition.z,
  );
  assert.ok(separation >= obstacleRadius + ship.radius);
});
