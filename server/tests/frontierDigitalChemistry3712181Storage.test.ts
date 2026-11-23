"use strict";
process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";
process.env.EVEJS_FRONTIER_SMART_INDUSTRY_JOB_LANE_COUNT = "4";

const assert = require("node:assert/strict");
const test = require("node:test");
const database = require("../src/gameStore");
const { createTableRepository } = require("../src/gameStore/tableRepository");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
const { createDigitalChemistry3712181Runtime } = require("../src/services/frontier/digitalChemistry3712181Runtime");
const { registerSuiAssemblyStatesRunner } = require("../src/services/frontier/suiAssemblyState");

const SYSTEM = 30000001;
const SHIP = 71495; // Ratcatcher, with a conventional cargo hold.
const PRINTER = 88067;
const FIELD_STORAGE = 87566;
const SMART_STORAGE = 77917;
const CARGO_FLAG = 5;
const SMART_STORAGE_FLAG = 66;
const STRUCTURAL_BRACE_RECIPE = 149;
const STRUCTURAL_PLATE = 98214;
const SILICON_CARBIDE = 96715;
const BRACE_DURATION = 750;
const RUNS = 5;
const LANE = 2;
const PLATE_STOCK = 10_100;
const CARBIDE_STOCK = 100_000;

function readDict(value) {
  assert.equal(value?.type, "dict");
  return Object.fromEntries(value.entries);
}

function fixture(t, actor, ship, storageType, storageFlag) {
  const printer = ship + 1, storage = ship + 2;
  const plate = ship + 3, carbide = ship + 4, otherPlate = ship + 5, foreignPlate = ship + 6;
  const characters = createTableRepository("service:character", { strict: true });
  const stock = createTableRepository("service:inventory", { strict: true });
  characters.ensureTable("characters");
  stock.ensureTable("items");
  for (const characterID of [actor, actor + 1]) {
    const result = characters.write("characters", `/${characterID}`, {
      characterID, accountId: characterID - 140000000, shipID: ship, solarSystemID: SYSTEM,
    });
    assert.equal(result.success, true, result.errorMsg);
  }

  function seed(itemID, typeID, locationID, flagID, quantity, ownerID = actor, customInfo = "") {
    const row = inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID,
      flagID, quantity, stacksize: quantity, singleton: locationID === SYSTEM ? 1 : 0, customInfo });
    const result = stock.write("items", `/${itemID}`, row);
    assert.equal(result.success, true, result.errorMsg);
  }
  function construction(typeID, assemblyStatus = 2) {
    return JSON.stringify({ evejsFrontierConstruction: { assemblyStatus, assemblyTypeID: typeID,
      ownerID: actor, solarSystemID: SYSTEM } });
  }
  seed(ship, SHIP, SYSTEM, 0, 1);
  seed(printer, PRINTER, SYSTEM, 0, 1, actor, construction(PRINTER));
  seed(storage, storageType, SYSTEM, 0, 1, actor, construction(storageType));
  seed(plate, STRUCTURAL_PLATE, storage, storageFlag, PLATE_STOCK);
  seed(carbide, SILICON_CARBIDE, storage, storageFlag, CARBIDE_STOCK);
  seed(otherPlate, STRUCTURAL_PLATE, storage, storageFlag, 23);
  seed(foreignPlate, STRUCTURAL_PLATE, storage, storageFlag, 71, actor + 1);
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const entities = new Map([ship, printer, storage].map((itemID, i) =>
    [itemID, { itemID, position: { x: i * 100, y: 0, z: 0 } }]));
  t.mock.method(space, "getEntity", (_session, id) => entities.get(id));
  t.mock.method(space, "getSceneForSession", () => ({
    getCommandTimeEntitySurfaceDistance: (first, second) => Math.abs(first.position.x - second.position.x),
  }));
  const runtime = createDigitalChemistry3712181Runtime({ now: () => 1700000000000,
    timers: false, onInventoryChanged() {} });
  const service = new DigitalChemistryService(runtime);
  const session = { characterID: actor, _space: { shipID: ship, systemID: SYSTEM } };
  const args = [printer, STRUCTURAL_BRACE_RECIPE, { 0: [plate], 1: [carbide] }, RUNS, LANE];

  function updateItem(itemID, changes) {
    const result = inventory.updateInventoryItem(itemID, row => ({ ...row, ...changes }));
    assert.equal(result.success, true, result.errorMsg);
  }
  function setStorageStatus(status) {
    updateItem(storage, { customInfo: construction(storageType, status) });
  }
  function setStorageDistance(distance) {
    entities.get(storage).position.x = distance;
  }
  function snapshot() {
    return [plate, carbide, otherPlate, foreignPlate].map(id => inventory.findItemById(id));
  }
  function job(laneID) {
    return service.Handle_get_facility_job([printer, laneID], session);
  }
  return { actor, ship, printer, storage, plate, carbide, otherPlate, foreignPlate, args, service,
    session, updateItem, setStorageStatus, setStorageDistance, snapshot, job };
}

test("Digital Chemistry previews and starts Lane 2 from Field Storage cargo flag 5", async t => {
  const f = fixture(t, 140971320, 9988400010320, FIELD_STORAGE, CARGO_FLAG);
  const before = f.snapshot();
  const preview = readDict(await f.service.Handle_preview(f.args, f.session));
  assert.equal(preview.duration, BRACE_DURATION);
  assert.equal(preview.multiplier, RUNS);
  assert.deepEqual(f.snapshot(), before);
  assert.equal(f.job(1), null);
  assert.equal(f.job(LANE), null);

  const job = readDict(await f.service.Handle_start(f.args, f.session));
  assert.equal(job.state, 1);
  assert.equal(job.recipe_id, STRUCTURAL_BRACE_RECIPE);
  assert.equal(job.multiplier, RUNS);
  assert.equal(f.job(1), null);
  assert.equal(readDict(f.job(LANE)).recipe_job_id, job.recipe_job_id);
  const [plate, carbide, other, foreign] = f.snapshot();
  assert.equal(plate.locationID, f.storage);
  assert.equal(carbide.locationID, f.storage);
  assert.equal(plate.chemistryVariant?.quantity ?? plate.stacksize, PLATE_STOCK - 9_040);
  assert.equal(carbide.chemistryVariant?.quantity ?? carbide.stacksize, CARBIDE_STOCK - 56_675);
  assert.deepEqual([other, foreign], before.slice(2));
});

test("Digital Chemistry lists real SSU stack IDs and commits whole-unit Lane 2 debits atomically", async t => {
  const f = fixture(t, 140971330, 9988400010330, SMART_STORAGE, SMART_STORAGE_FLAG);
  const refreshes: number[][] = [];
  let duringRefresh = () => {};
  t.after(registerSuiAssemblyStatesRunner(async (ids, operation) => {
    refreshes.push([...ids]);
    await Promise.resolve();
    duringRefresh();
    return operation();
  }));

  const before = f.snapshot();
  const list = readDict(await f.service.Handle_get_storage_inventory([f.printer, f.storage], f.session));
  assert.deepEqual(Object.keys(list).sort(), ["capacity", "items", "used"]);
  assert.equal(list.capacity, 25_000_000);
  assert.ok(list.capacity > list.used);
  const expectedUsed = before.slice(0, 3).reduce((total, row) =>
    total + inventory.getInventoryItemUnitVolume(row) * row.stacksize, 0);
  assert.ok(Math.abs(list.used - expectedUsed) < 1e-6);
  assert.equal(list.items.type, "list");
  const rows = list.items.items.map(readDict);
  const rowShape = ({ itemID, typeID, ownerID, locationID, flagID, quantity }) =>
    ({ itemID, typeID, ownerID, locationID, flagID, quantity });
  assert.deepEqual(rows.map(rowShape), before.slice(0, 3).map(rowShape));
  assert.deepEqual(rows.map(row => row.variantQuantity), [PLATE_STOCK, CARBIDE_STOCK, 23]);
  assert.ok(rows.every(row => BigInt(row.variantID) > 0n));
  assert.equal(rows[0].variantID, rows[2].variantID);
  assert.deepEqual(refreshes, [[f.storage]]);

  async function rejectsStart(error, expected = before) {
    await assert.rejects(async () => f.service.Handle_start(f.args, f.session), error);
    assert.deepEqual(f.snapshot(), expected);
    assert.equal(f.job(1), null);
    assert.equal(f.job(LANE), null);
  }
  await assert.rejects(async () => f.service.Handle_start([
    f.printer, STRUCTURAL_BRACE_RECIPE, { 0: [f.foreignPlate], 1: [f.carbide] }, RUNS, LANE,
  ], f.session), /DigitalChemistryInputError_AccessDenied/);
  assert.deepEqual(f.snapshot(), before);

  f.setStorageDistance(5001);
  await rejectsStart(/DigitalChemistryInputError_OutOfRange/);
  f.setStorageDistance(200);

  duringRefresh = () => f.setStorageStatus(1);
  await rejectsStart(/DigitalChemistryInputError_AccessDenied/);
  duringRefresh = () => {};
  f.setStorageStatus(2);

  duringRefresh = () => f.updateItem(f.plate, { locationID: f.ship, flagID: CARGO_FLAG });
  await rejectsStart(/DigitalChemistryInputError_MaterialChanged/, [
    { ...before[0], locationID: f.ship, flagID: CARGO_FLAG }, ...before.slice(1),
  ]);
  duringRefresh = () => {};
  f.updateItem(f.plate, { locationID: f.storage, flagID: SMART_STORAGE_FLAG });
  assert.deepEqual(f.snapshot(), before);

  const refreshCount = refreshes.length;
  const job = readDict(await f.service.Handle_start(f.args, f.session));
  assert.deepEqual(refreshes.slice(refreshCount), [[f.storage]]);
  assert.equal(job.state, 1);
  assert.equal(job.recipe_id, STRUCTURAL_BRACE_RECIPE);
  assert.equal(job.multiplier, RUNS);
  assert.equal(f.job(1), null);
  assert.equal(readDict(f.job(LANE)).recipe_job_id, job.recipe_job_id);
  const [plate, carbide, other, foreign] = f.snapshot();
  assert.deepEqual(rowShape(plate), { ...rowShape(before[0]), quantity: PLATE_STOCK - 9_040 });
  assert.deepEqual(rowShape(carbide), { ...rowShape(before[1]), quantity: CARBIDE_STOCK - 56_675 });
  assert.equal(plate.singleton, 0);
  assert.equal(carbide.singleton, 0);
  assert.equal(plate.chemistryVariant, undefined);
  assert.equal(carbide.chemistryVariant, undefined);
  assert.deepEqual([other, foreign], before.slice(2));
});
