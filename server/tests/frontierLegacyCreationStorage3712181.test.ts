import assert = require("node:assert/strict");
import path = require("node:path");
import test = require("node:test");

const REFLEX = 87847;
const CRAWLER = 84213;
const STATION = 64000001;
const CARGO_CONTAINER = 95315;
const FUEL_BAY = 95324;
const UNSTABLE_FUEL = 77818;
const EU_90_FUEL = 78437;

const skip = process.env.EVEJS_CLIENT_BUILD !== "3712181" ||
  process.env.EVEJS_CLIENT_BUILD_PROFILE !== "frontier-3712181";

function prepareStorageFixture(typeID: number, fuelQueue: { fuelTypeID: number; quantity: number }[] = []) {
  assert.equal(process.env.EVEJS_TEST_STORE_ISOLATED, "1");
  assert.equal(path.resolve(process.env.EVEJS_TEST_STORE_BASELINE_ROOT!),
    path.resolve("_local/frontier-gameStore/3712181"));
  const storeRoot = process.env.EVEJS_TEST_STORE_ROOT!;
  assert.equal(path.resolve(process.env.EVEJS_GAMESTORE_DATA_DIR!), path.join(storeRoot, "data"));
  const database = require("../src/gameStore");
  assert.equal(database._sqliteDbPath, path.join(storeRoot, "gamestore.sqlite"));
  const inventory = require("../src/services/inventory/itemStore");
  const creation = require("../src/services/frontier/creationRuntime");
  const migration = require("../src/services/frontier/reflexCreationMigration");
  const fuel = require("../src/services/frontier/fuelTankRuntime");

  const ownerID = 148000000 + typeID;
  const shipID = 277000000 + typeID;
  const flags = inventory.ITEM_FLAGS;
  assert.equal(database.write("characters", String(ownerID), {
    characterID: ownerID, shipID, stationID: STATION, solarSystemID: 30000004,
  }).success, true);
  database.ensureTable("items");
  function seed(itemID: number, itemTypeID: number, locationID: number, flagID: number, options = {}) {
    assert.equal(database.write("items", `/${itemID}`, inventory.buildInventoryItem({
      itemID, typeID: itemTypeID, ownerID, locationID, flagID, singleton: 1, ...options,
    })).success, true);
  }
  seed(shipID, typeID, STATION, flags.HANGAR, { conditionState: { charge: 0.5, fuelQueue,
    fuelCharge: fuelQueue.reduce((total, batch) => total + batch.quantity, 0) } });
  const ship = () => inventory.findShipItemById(shipID);
  const contents = () => inventory.listContainerItems(ownerID, shipID)
    .sort((a, b) => a.itemID - b.itemID);
  const preview = () => migration.previewLegacyShipCreationMigration(ownerID, shipID);
  const activate = () => migration.activateLegacyShipCreation(ownerID, shipID);
  const capacities = () => {
    const item = ship();
    return creation.getCreationStateCapacities(item, ownerID, creation.readCreationState(item));
  };
  inventory.resetInventoryStoreForTests();
  return { inventory, ownerID, shipID, seed, ship, contents, preview, activate, capacities, flags, fuel };
}

test("3712181 Reflex blocks over-capacity cargo and fuel before conversion and preserves exact-limit contents", { skip }, () => {
  const fuelQueue = [{ fuelTypeID: UNSTABLE_FUEL, quantity: 271 }, { fuelTypeID: EU_90_FUEL, quantity: 230 }];
  const fixture = prepareStorageFixture(REFLEX, fuelQueue);
  const { inventory, ownerID, shipID, flags, fuel } = fixture;
  const cargoOverLimit = shipID + 1;
  const cargoAtLimit = shipID + 2;
  fixture.seed(cargoOverLimit, FUEL_BAY, shipID, flags.CARGO_HOLD);
  fixture.seed(cargoAtLimit, CARGO_CONTAINER, shipID, flags.CARGO_HOLD);
  inventory.resetInventoryStoreForTests();

  const classic = fixture.ship();
  assert.deepEqual(fuel.resolveShipFuelTank(classic, 1750), {
    isShip: true, creationType: false, source: "hull-attribute", baseCapacity: 1750, capacity: 1750, supported: true,
  });
  const children = fixture.contents();
  assert.deepEqual(fixture.preview().data.storageBlockers, [
    { code: "LEGACY_SHIP_MIGRATION_CARGO_OVERFLOW", used: 116, capacity: 36 },
    { code: "LEGACY_SHIP_MIGRATION_FUEL_OVERFLOW", used: 501, capacity: 500 },
  ]);
  assert.equal(fixture.activate().errorMsg, "LEGACY_SHIP_MIGRATION_CARGO_OVERFLOW");
  assert.deepEqual(fixture.ship(), classic);
  assert.deepEqual(fixture.contents(), children);

  assert.equal(inventory.moveItemToLocation(cargoOverLimit, STATION, flags.HANGAR).success, true);
  const beforeFuelBlock = fixture.contents();
  assert.equal(fixture.activate().errorMsg, "LEGACY_SHIP_MIGRATION_FUEL_OVERFLOW");
  assert.deepEqual(fixture.ship(), classic);
  assert.deepEqual(fixture.contents(), beforeFuelBlock);

  const exactFuelQueue = [{ ...fuelQueue[0], quantity: 270 }, fuelQueue[1]];
  assert.equal(inventory.updateShipItem(shipID, ship => ({
    ...ship, conditionState: { ...ship.conditionState, fuelCharge: 500, fuelQueue: exactFuelQueue },
  })).success, true);
  const accepted = fixture.activate();
  assert.equal(accepted.success, true, accepted.errorMsg);
  assert.equal(fixture.capacities().cargoCapacity, 36);
  assert.equal(fixture.capacities().fuelCapacity, 500);
  assert.equal(fixture.ship().conditionState.charge, 0.5);
  assert.deepEqual(fuel.getShipFuelQueue(fixture.ship()), exactFuelQueue);
  assert.deepEqual(inventory.findItemById(cargoAtLimit), children.find(row => row.itemID === cargoAtLimit));
  assert.deepEqual(fuel.resolveShipFuelTank(fixture.ship(), 500), {
    isShip: true, creationType: true, source: "creation-module", baseCapacity: 0, capacity: 500, supported: true,
  });

  // Emulate a previously converted save filled above the new module capacity.
  assert.equal(inventory.updateShipItem(shipID, ship => ({
    ...ship, conditionState: { ...ship.conditionState, fuelCharge: 501, fuelQueue },
  })).success, true);
  const fuelStockID = shipID + 3;
  fixture.seed(fuelStockID, EU_90_FUEL, STATION, flags.HANGAR, { singleton: 0, quantity: 10 });
  inventory.resetInventoryStoreForTests();
  const overfull = fixture.ship();
  const supply = inventory.findItemById(fuelStockID);
  const load = fuel.loadFuelIntoShipTank({
    characterID: ownerID, shipID, fuelTypeID: EU_90_FUEL, quantity: 1,
    fuelItems: [fuelStockID], sourceLocationID: STATION, dockedLocationID: STATION, fuelCapacity: 500,
  });
  assert.equal(load.errorMsg, "FUEL_TANK_OVERFLOW");
  assert.deepEqual(fixture.ship(), overfull);
  assert.deepEqual(inventory.findItemById(fuelStockID), supply);
});

test("3712181 a converted Crawler has neither cargo nor fuel capacity without storage modules", { skip }, () => {
  const fixture = prepareStorageFixture(CRAWLER);
  assert.equal(fixture.fuel.resolveShipFuelTank(fixture.ship(), 150).baseCapacity, 150);
  const result = fixture.activate();
  assert.equal(result.success, true, result.errorMsg);
  assert.equal(fixture.capacities().cargoCapacity, 0);
  assert.equal(fixture.capacities().fuelCapacity, 0);
  assert.deepEqual(fixture.fuel.resolveShipFuelTank(fixture.ship(), 0), {
    isShip: true, creationType: true, source: "creation-module", baseCapacity: 0, capacity: 0, supported: false,
  });
});
