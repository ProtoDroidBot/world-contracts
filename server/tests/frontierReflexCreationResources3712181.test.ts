import assert = require("node:assert/strict");
import test = require("node:test");
import path = require("node:path");

const REFLEX = 87847;
const RUNNER = 84216;
const REIVER = 97520;
const CAPACITOR = 95325;
const GENERATOR = 95318;
const ENGINE = 95320;
const STATION = 64000001;
const SYSTEM = 30000004;
const ATTR_GRID_OUTPUT = 11;
const ATTR_GRID_LOAD = 15;
const ATTR_CAPACITOR_CHARGE = 18;
const ATTR_WARP_REQUIREMENT = 153;
const ATTR_CAPACITOR_CAPACITY = 482;
const ATTR_CARGO_CAPACITY = 38;
const ATTR_CPU_OUTPUT = 48;
const ATTR_FUEL_CAPACITY = 5633;
const ATTR_MAX_VELOCITY = 37;
const ATTR_WARP_SPEED = 600;
const REFLEX_WARP_REQUIREMENT = 0.00000866;

function assertClose(actual: number, expected: number, label: string) {
  assert.ok(Math.abs(actual - expected) < 1e-8, `${label}: expected ${expected}, got ${actual}`);
}

function prepareShip(t: test.TestContext, typeID: number, charge: number) {
  assert.equal(process.env.EVEJS_TEST_STORE_ISOLATED, "1");
  assert.equal(path.resolve(process.env.EVEJS_TEST_STORE_BASELINE_ROOT!),
    path.resolve("_local/frontier-gameStore/3712181"));
  const storeRoot = process.env.EVEJS_TEST_STORE_ROOT!;
  assert.equal(path.resolve(process.env.EVEJS_GAMESTORE_DATA_DIR!), path.join(storeRoot, "data"));
  const database = require("../src/gameStore");
  assert.equal(database._sqliteDbPath, path.join(storeRoot, "gamestore.sqlite"));
  const inventory = require("../src/services/inventory/itemStore");
  const space = require("../src/space/runtime");
  const creation = require("../src/services/frontier/creationRuntime");
  const DogmaService = require("../src/services/dogma/dogmaService");
  const CreationService = require("../src/services/frontier/creationService");
  const dogma = new DogmaService();
  const fitting = new CreationService();
  const ownerID = 177000000 + typeID;
  const shipID = 271000000 + typeID;
  const character = { characterID: ownerID, shipID, stationID: STATION, solarSystemID: SYSTEM };
  const docked = {
    characterID: ownerID, shipid: shipID, stationid: STATION,
    solarsystemid2: SYSTEM, compatibilityProfile: "frontier", clientBuild: 3712181,
    sendNotification() {},
  };
  const inSpace = { ...docked, stationid: null, solarsystemid: SYSTEM,
    _space: { systemID: SYSTEM, shipID } };

  assert.equal(database.write("characters", String(ownerID), character).success, true);
  database.ensureTable("items");
  assert.equal(database.write("items", `/${shipID}`, inventory.buildInventoryItem({
    itemID: shipID, typeID, ownerID, locationID: STATION, flagID: inventory.ITEM_FLAGS.HANGAR,
    singleton: 1, conditionState: { charge },
  })).success, true);
  inventory.resetInventoryStoreForTests();

  const previousScene = space.scenes.get(SYSTEM);
  const scene = new space._testing.SolarSystemScene(SYSTEM);
  space.scenes.set(SYSTEM, scene);
  t.after(() => previousScene ? space.scenes.set(SYSTEM, previousScene) : space.scenes.delete(SYSTEM));
  const ship = () => inventory.findShipItemById(shipID);
  const buildEntity = () => space._testing.buildShipEntityForTesting(inSpace, ship(), SYSTEM);

  function assertResources(expected: {
    capacity: number; output: number; load?: number; energy?: number; warpRequirement?: number;
    cargo?: number; fuel?: number; cpu?: number; velocity?: number; warpSpeed?: number;
  }, entity = buildEntity()) {
    scene.dynamicEntities.set(shipID, entity);
    try {
      const snapshot = space.getShipAttributeSnapshot(inSpace);
      assert.equal(snapshot?.itemID, shipID, "in-space session resolves the inserted ship");
      const shipItem = ship();
      const dockedAttributes = dogma._buildShipAttributes(character, shipItem, docked);
      const spaceAttributes = dogma._buildShipAttributes(character, shipItem, inSpace);
      for (const [label, attributes] of Object.entries({
        docked: dockedAttributes, inSpace: spaceAttributes, passive: entity.passiveDerivedState.attributes,
      })) {
        assert.equal(attributes[ATTR_CAPACITOR_CAPACITY], expected.capacity, `${label} capacitor capacity`);
        assert.equal(attributes[ATTR_GRID_OUTPUT], expected.output, `${label} grid output`);
        if (expected.load !== undefined) {
          assert.equal(attributes[ATTR_GRID_LOAD], expected.load, `${label} grid load`);
        }
        if (expected.warpRequirement !== undefined) {
          assert.equal(attributes[ATTR_WARP_REQUIREMENT], expected.warpRequirement, `${label} warp requirement`);
        }
        for (const [id, value] of [
          [ATTR_CARGO_CAPACITY, expected.cargo], [ATTR_FUEL_CAPACITY, expected.fuel],
          [ATTR_CPU_OUTPUT, expected.cpu], [ATTR_MAX_VELOCITY, expected.velocity],
          [ATTR_WARP_SPEED, expected.warpSpeed],
        ]) {
          if (value !== undefined) assert.equal(attributes[id], value, `${label} Dogma attribute ${id}`);
        }
      }
      assert.equal(entity.capacitorCapacity, expected.capacity, "live capacitor capacity");
      const creationState = creation.readCreationState(shipItem);
      if (creationState) {
        const capacities = creation.getCreationStateCapacities(shipItem, ownerID, creationState);
        assert.equal(capacities.capacitorCapacity.capacitorCapacity, expected.capacity, "Creation layout capacitor capacity");
      }
      if (expected.energy !== undefined) {
        assertClose(dockedAttributes[ATTR_CAPACITOR_CHARGE], expected.energy, "docked Dogma charge");
        assertClose(spaceAttributes[ATTR_CAPACITOR_CHARGE], expected.energy, "in-space Dogma charge");
        assertClose(shipItem.conditionState.charge, expected.energy / expected.capacity, "saved capacitor ratio");
        assertClose(entity.capacitorCapacity * entity.capacitorChargeRatio, expected.energy, "live capacitor energy");
      }
    } finally {
      scene.dynamicEntities.delete(shipID);
    }
  }

  function setModulePower(type: number, online: boolean, session = docked) {
    const module = creation.readCreationState(ship()).modules.find(row => row.typeID === type);
    assert.ok(module, `stock module ${type}`);
    assert.ok(fitting.Handle_activate_ability([shipID, module.itemID, online ? "online" : "offline"], session));
    assert.equal(inventory.findItemById(module.itemID).moduleState.online, online);
  }

  return { database, inventory, creation, fitting, ownerID, shipID, docked, inSpace, scene,
    ship, buildEntity, assertResources, setModulePower,
    checkWarp: space._testing.checkEntityWarpFuelAvailabilityForTesting };
}

const skip = process.env.EVEJS_CLIENT_BUILD !== "3712181" ||
  process.env.EVEJS_CLIENT_BUILD_PROFILE !== "frontier-3712181";

test("3712181 Reflex preserves absolute capacitor charge and effective grid across fitting and flight", { skip }, t => {
  const fixture = prepareShip(t, REFLEX, 0.5);
  const { getTypeDogmaAttributes, buildEffectiveItemAttributeMap } = require("../src/services/fitting/liveFittingState");
  const { activateLegacyShipCreation } = require("../src/services/frontier/reflexCreationMigration");
  const unpowered = { capacity: 50, output: 0, load: 0, cargo: 36, fuel: 500, cpu: 0, velocity: 0, warpSpeed: 0 };
  const powered = { ...unpowered, capacity: 150, output: 15, load: 0.1, velocity: 240, warpSpeed: 3.5 };
  const check = (expected: typeof unpowered, entity?: ReturnType<typeof fixture.buildEntity>, energy = 25) => {
    fixture.assertResources({ ...expected, energy, warpRequirement: REFLEX_WARP_REQUIREMENT }, entity);
  };
  const launch = () => {
    const entity = fixture.buildEntity();
    fixture.scene.dynamicEntities.set(fixture.shipID, entity);
    fixture.scene.sessions.set(fixture.ownerID, fixture.inSpace);
    return entity;
  };
  function assertPersistedCharge(expectedRatio: number) {
    fixture.database.flushAllSync();
    const Database = require("better-sqlite3");
    const sqlite = new Database(fixture.database._sqliteDbPath, { readonly: true });
    try {
      const { json } = sqlite.prepare("SELECT json FROM items WHERE key = ?").get(String(fixture.shipID));
      const persisted = JSON.parse(json);
      assertClose(persisted.conditionState.charge, expectedRatio, "durable capacitor ratio");
      assert.equal(fixture.creation.readCreationState(persisted).poweredOff, false);
    } finally {
      sqlite.close();
    }
  }

  assert.equal(getTypeDogmaAttributes(REFLEX)[ATTR_WARP_REQUIREMENT], REFLEX_WARP_REQUIREMENT);
  assert.equal(fixture.creation.readCreationState(fixture.ship()), null);
  check({ ...unpowered, output: 35, cargo: 520, fuel: 1750, cpu: 32, velocity: 260, warpSpeed: 3.5 });
  const activation = activateLegacyShipCreation(fixture.ownerID, fixture.shipID);
  assert.equal(activation.success, true, activation.errorMsg);
  assert.equal(activation.data.item.itemID, fixture.shipID);
  assert.equal(buildEffectiveItemAttributeMap(fixture.ship())[ATTR_WARP_REQUIREMENT], REFLEX_WARP_REQUIREMENT);
  check(unpowered);
  const engine = fixture.creation.readCreationState(fixture.ship()).modules.find(row => row.typeID === ENGINE);
  const denied = fixture.creation.setCreationModuleOnlineState(fixture.ship(), fixture.ownerID, engine.itemID, true);
  assert.equal(denied.errorMsg, "CREATION_POWER_GRID_BUDGET_EXCEEDED");
  assert.equal(fixture.checkWarp(fixture.buildEntity()).errorMsg, "PROPULSION_REQUIRED");

  fixture.setModulePower(CAPACITOR, true);
  check({ ...unpowered, capacity: 150 });
  fixture.setModulePower(GENERATOR, true);
  check({ ...unpowered, capacity: 150, output: 15 });
  fixture.setModulePower(ENGINE, true);
  check(powered);

  const live = launch();
  fixture.setModulePower(CAPACITOR, false, fixture.inSpace);
  check({ ...powered, capacity: 50 }, live);
  fixture.setModulePower(CAPACITOR, true);
  check(powered);

  assert.ok(fixture.fitting.Handle_set_power_state([fixture.shipID, true], fixture.docked));
  check(unpowered);
  assert.ok(fixture.fitting.Handle_set_power_state([fixture.shipID, false], fixture.docked));
  check(powered);

  assertPersistedCharge(25 / 150);
  fixture.inventory.resetInventoryStoreForTests();
  check(powered);

  const recharging = launch();
  // A recharge tick changed the live ball before the periodic inventory save.
  recharging.capacitorChargeRatio = 35 / powered.capacity;
  recharging.conditionState.charge = recharging.capacitorChargeRatio;
  assertClose(fixture.ship().conditionState.charge, 25 / powered.capacity, "pre-tick inventory ratio");
  fixture.setModulePower(CAPACITOR, false, fixture.inSpace);
  check({ ...powered, capacity: 50 }, recharging, 35);
  assertPersistedCharge(35 / 50);

  fixture.setModulePower(CAPACITOR, true);
  check(powered, undefined, 35);
  const aboveReducedCapacity = launch();
  aboveReducedCapacity.capacitorChargeRatio = 75 / powered.capacity;
  aboveReducedCapacity.conditionState.charge = aboveReducedCapacity.capacitorChargeRatio;
  fixture.setModulePower(CAPACITOR, false, fixture.inSpace);
  check({ ...powered, capacity: 50 }, aboveReducedCapacity, 50);
  assertPersistedCharge(1);
});

test("3712181 the same Propulsion Engine unlocks each converted hull's authored warp speed", { skip }, t => {
  const fixture = prepareShip(t, RUNNER, 0);
  const { activateLegacyShipCreation } = require("../src/services/frontier/reflexCreationMigration");
  assert.equal(activateLegacyShipCreation(fixture.ownerID, fixture.shipID).success, true);
  fixture.setModulePower(GENERATOR, true);
  fixture.setModulePower(ENGINE, true);
  const engineOnline = fixture.buildEntity();
  assert.equal(engineOnline.warpSpeedAU, 1, "Runner authored 1 AU/s for the same R10 as Reflex");
  assert.equal(fixture.checkWarp(engineOnline).errorMsg, "NO_FUEL");
  assert.ok(fixture.inventory.updateShipItem(fixture.shipID, item => ({
    ...item, conditionState: { ...item.conditionState, fuelCharge: 10, fuelTypeID: 77818,
      fuelQueue: [{ fuelTypeID: 77818, quantity: 10 }] },
  })).success);
  assert.equal(fixture.checkWarp(fixture.buildEntity()).success, true);
  fixture.setModulePower(ENGINE, false);
  const engineOffline = fixture.buildEntity();
  assert.equal(engineOffline.warpSpeedAU, 0);
  assert.equal(fixture.checkWarp(engineOffline).errorMsg, "PROPULSION_REQUIRED");
  assert.equal(fixture.ship().conditionState.fuelCharge, 10);
});

test("3712181 native Reiver retains module-only grid and capacitor contributions", { skip }, t => {
  const fixture = prepareShip(t, REIVER, 0);
  const ensured = fixture.creation.ensureCreationState(fixture.ship(), fixture.ownerID);
  assert.equal(ensured.success, true, ensured.errorMsg);
  fixture.assertResources({ capacity: 0, output: 0, load: 0 });
  fixture.setModulePower(GENERATOR, true);
  fixture.setModulePower(CAPACITOR, true);
  fixture.assertResources({ capacity: 100, output: 15, load: 0, energy: 0 });
});
