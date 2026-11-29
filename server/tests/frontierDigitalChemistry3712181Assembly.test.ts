"use strict";
process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const assert = require("node:assert/strict");
const test = require("node:test");
const database = require("../src/gameStore");
const { createTableRepository } = require("../src/gameStore/tableRepository");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
const { createDigitalChemistry3712181Runtime } = require("../src/services/frontier/digitalChemistry3712181Runtime");

test("deployed Mini Printer enforces owner, online and range checks and jettisons completed variants once", t => {
  const actor = 140971300, system = 30000001, ship = 299971300;
  const printer = 299971301, offlinePrinter = 299971302, inputCan = 299971303;
  const material = 299971304, feedstock = 299971305, foreignMaterial = 299971306;
  const characters = createTableRepository("service:character", { strict: true });
  const stock = createTableRepository("service:inventory", { strict: true });
  characters.ensureTable("characters");
  stock.ensureTable("items");
  characters.write("characters", "/" + actor, { characterID: actor, accountId: 971300, shipID: ship });
  function seed(itemID, typeID, locationID, quantity = 1, ownerID = actor, extra = {}) {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID: 0,
      singleton: locationID === system ? 1 : 0, quantity, stacksize: quantity });
    stock.write("items", "/" + itemID, { ...item, ...extra });
  }
  function construction(assemblyStatus) {
    return { customInfo: JSON.stringify({ evejsFrontierConstruction: { assemblyStatus, assemblyTypeID: 87119,
      ownerID: actor, solarSystemID: system } }) };
  }
  seed(ship, 97520, system);
  seed(printer, 87119, system, 1, actor, construction(2));
  seed(offlinePrinter, 87119, system, 1, actor, construction(1));
  seed(inputCan, 23, system);
  seed(material, 88335, inputCan, 600);
  seed(feedstock, 83839, inputCan, 318);
  seed(foreignMaterial, 88335, inputCan, 600, actor + 1);
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  let at = 1700000000000;
  // The scene supplies ship-relative distances and records presentation. Inventory
  // grants, cargo rights, job persistence and the jetcan itself use production code.
  const entities = new Map([ship, printer, offlinePrinter, inputCan].map((itemID, i) =>
    [itemID, { itemID, position: { x: i * 100, y: 0, z: 0 }, direction: { x: 1, y: 0, z: 0 } }]));
  const presented = [];
  const scene = {
    getCommandTimeEntitySurfaceDistance: (a, b) => Math.abs(a.position.x - b.position.x),
    broadcastAddBalls: balls => presented.push(...balls.map(ball => ball.itemID)),
    broadcastSpecialFx() {},
  };
  t.mock.method(space, "getEntity", (_session, id) => entities.get(id));
  t.mock.method(space, "getSceneForSession", () => scene);
  t.mock.method(space, "ensureScene", () => scene);
  t.mock.method(space, "getSimulationTimeMsForSession", () => at);
  t.mock.method(space, "spawnDynamicInventoryEntity", (_system, id) => ({ success: true, data: { entity: { itemID: id } } }));

  const notices = [];
  const session = { characterID: actor, _space: { shipID: ship, systemID: system },
    sendNotification: (name, _target, args) => notices.push({ name, args }) };
  const runtime = createDigitalChemistry3712181Runtime({ now: () => at, timers: false, onInventoryChanged() {} });
  const service = new DigitalChemistryService(runtime);
  const inputs = { 0: [material], 1: [feedstock] };
  const stranger = { ...session, characterID: actor + 1 };
  const cans = () => inventory.listContainerItems(actor, system, 0).filter(i => i.typeID === 23).map(i => i.itemID).sort();

  assert.equal(service.Handle_list_recipes([printer], session).items.length, 148);
  assert.throws(() => service.Handle_list_recipes([printer], stranger), /FacilityError_AccessDenied/);
  assert.throws(() => service.Handle_list_recipes([offlinePrinter], session), /FacilityError_FacilityOffline/);
  entities.get(printer).position.x = 5001;
  assert.throws(() => service.Handle_start([printer, 52, inputs, 1], session), /FacilityError_OutOfRange/);
  entities.get(printer).position.x = 5000;
  assert.throws(() => service.Handle_start([printer, 52, { ...inputs, 0: [foreignMaterial] }, 1], session), /InputError_AccessDenied/);
  entities.get(inputCan).position.x = 5001;
  assert.throws(() => service.Handle_start([printer, 52, inputs, 1], session), /InputError_OutOfRange/);
  entities.get(inputCan).position.x = 5000;
  assert.equal(inventory.findItemById(material).stacksize, 600);
  assert.equal(service.Handle_get_facility_job([printer], session), null);
  assert.equal(Object.fromEntries(service.Handle_preview([printer, 52, inputs, 1], session).entries).duration, 16);

  const job = Object.fromEntries(service.Handle_start([printer, 52, inputs, 1], session).entries);
  assert.equal(job.state, 1);
  assert.equal(job.location_id, printer);
  assert.throws(() => service.Handle_jettison([printer], session), /JobError_TimerNotReached/);
  at += Number(job.end_time - job.start_time) / 10000;
  assert.throws(() => service.Handle_jettison([printer], stranger), /FacilityError_AccessDenied/);
  entities.get(printer).position.x = 5001;
  assert.throws(() => service.Handle_jettison([printer], session), /FacilityError_OutOfRange/);
  entities.get(printer).position.x = 100;
  const ready = Object.fromEntries(service.Handle_get_facility_job([printer], session).entries);
  assert.equal(ready.state, 1);
  assert.equal(ready.end_time, job.end_time);
  assert.equal(runtime.getActiveJob(printer).state, 3);
  assert.deepEqual(cans(), [inputCan]);

  const canID = service.Handle_jettison([printer], session);
  const can = inventory.findItemById(canID);
  assert.equal(can.typeID, 23);
  assert.equal(can.ownerID, actor);
  assert.equal(can.locationID, system);
  assert.equal(can.launcherID, ship);
  assert.deepEqual(can.spaceState.position, { x: 275, y: 0, z: 0 });
  assert.equal(can.expiresAtMs - can.createdAtMs, 2 * 60 * 60 * 1000);
  assert.deepEqual(presented, [canID]);
  const contents = inventory.listContainerItems(actor, canID, 0);
  assert.equal(contents.length, 1);
  assert.equal(contents[0].typeID, 98197);
  assert.equal(contents[0].singleton, 1);
  assert.equal(contents[0].chemistryVariant.quantity, 3901.6463);
  const completed = notices.filter(({ name }) => name === "OnRecipeJobCompletedNotice");
  assert.equal(completed.length, 1);
  assert.equal(Object.fromEntries(completed[0].args[0].entries).destination_id, canID);
  assert.equal(Object.fromEntries(completed[0].args[1].entries)[0], contents[0].itemID);
  assert.equal(service.Handle_get_facility_job([printer], session), null);
  assert.throws(() => service.Handle_jettison([printer], session), /JobError_NothingToComplete/);
  assert.deepEqual(cans(), [inputCan, canID].sort());
});
