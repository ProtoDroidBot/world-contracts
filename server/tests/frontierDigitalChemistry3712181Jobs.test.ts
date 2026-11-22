"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const database = require("../src/gameStore");
const { createTableRepository } = require("../src/gameStore/tableRepository");
const inventory = require("../src/services/inventory/itemStore");
const registry = require("../src/services/inventory/itemTypeRegistry");
const { createDigitalChemistry3712181Runtime } = require("../src/services/frontier/digitalChemistry3712181Runtime");
const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
const catalog = require("../src/services/frontier/data/chemistry3712181.json");

test("3712181 assembly jobs debit variant stocks atomically, survive reopen, and withdraw only once", () => {
  const actor = 140971218, ship = 299971218, install = 299971219;
  const material = 299971220, feedstock = 299971221, blendedMaterial = 299971222;
  const characters = createTableRepository("service:character", { strict: true });
  const stock = createTableRepository("service:inventory", { strict: true });
  const repo = createTableRepository("service:frontier-economy", { strict: true });
  registry._setEntriesForTests([...catalog.types, { typeID: 990001, name: "Test cargo ship", categoryID: 6, groupID: 25, volume: 100, capacity: 1e12 }]);
  characters.ensureTable("characters");
  stock.ensureTable("items");
  characters.write("characters", "/" + actor, { characterID: actor, accountId: 971218, shipID: ship });
  function seed(itemID, typeID, quantity, locationID, singleton = 0) {
    stock.write("items", "/" + itemID, inventory.buildInventoryItem({ itemID, typeID, quantity, stacksize: quantity,
      singleton, ownerID: actor, locationID, flagID: 5 }));
  }
  seed(ship, 990001, 1, 30000001, 1);
  seed(material, 88335, 1800, ship);
  seed(feedstock, 83839, 954, ship);
  const repairFeedstock = 299971223;
  seed(repairFeedstock, 96707, 1000, ship);
  const baseProperties = catalog.defaultProperties[88335];
  const otherProperties = { ...baseProperties, 208: baseProperties[208] + 0.3 };
  stock.write("items", "/" + blendedMaterial, inventory.buildInventoryItem({
    itemID: blendedMaterial, typeID: 88335, ownerID: actor, locationID: ship, flagID: 5, singleton: 1,
    chemistryVariant: { quantity: 500, properties: otherProperties },
  }));
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  let at = 1700000000000, capacity = 1e12;
  const completed = [], ready = [];
  const options = { repo, inventory, catalog, now: () => at, timers: false,
    resolveAccess(session, facilityID) {
      assert.equal(facilityID, install);
      return { characterID: session.characterID, facilityID, facilityTypeID: 87119, locationID: ship,
        canReadItem: item => item.ownerID === session.characterID && item.locationID === ship && item.flagID === 5,
        sourceLocationIDs: [ship], sourceFlagIDs: [5], accessibleLocationIDs: [ship], getDestinationCapacity: () => capacity,
        validateDestination(id, flag) { if (id !== ship || flag !== 5) throw new Error("DigitalChemistryJobError_DestinationRefused"); } };
    }, onExpired: job => ready.push(job.recipe_job_id),
    onCompleted: (_session, job) => completed.push(job.recipe_job_id) };
  const notices = [];
  const session = { characterID: actor, sendNotification(name, _idType, args) { notices.push({ name, args }); } };
  const open = (rt, pilot = session) => rt.forFacility(pilot, install);
  const first = createDigitalChemistry3712181Runtime(options);
  const facility = open(first);
  const inputs = { 0: [material], 1: [feedstock] };
  const plan = facility.preview(52, inputs, 3);
  assert.equal(plan.duration, 48);
  assert.equal(plan.outputs[0].quantity, 11704.9389);
  assert.equal(facility.listRecipes().length, 81);
  assert.throws(() => facility.start(52, inputs, 3, ship, 0), /DestinationRefused/);
  assert.equal(inventory.findItemById(material).stacksize, 1800);
  const job = facility.start(52, inputs, 3);
  assert.equal(job.state, 1);
  assert.equal(job.facility_id, install);
  assert.equal(job.run_seconds, 16);
  assert.deepEqual(notices.map(n => n.name), ["OnItemsChanged", "OnItemsChanged"]);
  assert.deepEqual(notices.map(n => n.args[0].items.length), [1, 1]);
  assert.ok(notices[0].args[1].entries.some(([, oldValue]) => oldValue === 1800));
  assert.ok(notices[1].args[1].entries.some(([, oldValue]) => oldValue === 954));
  assert.equal(inventory.findItemById(material).chemistryVariant.quantity, 1200);
  assert.equal(inventory.findItemById(feedstock).chemistryVariant.quantity, 636);
  assert.throws(() => facility.complete(ship, 5), /TimerNotReached/);
  assert.throws(() => facility.start(52, inputs, 1), /FacilityBusy/);
  assert.throws(() => open(first, { ...session, characterID: actor + 1 }).getFacilityJob(), /FacilityBusy/);

  at += 2000;
  const stopping = facility.discontinue();
  assert.equal(stopping.state, 2);
  assert.equal(stopping.runs_produced, 1);
  assert.equal(BigInt(stopping.end_time) - BigInt(stopping.start_time), 160000000n);
  at += 14000;
  const second = createDigitalChemistry3712181Runtime(options), reopened = open(second);
  assert.equal(reopened.getFacilityJob().state, 3);
  assert.deepEqual(ready, [job.recipe_job_id]);
  capacity = 0;
  assert.throws(() => reopened.complete(ship, 5), /CARGO/);
  assert.equal(reopened.getFacilityJob().state, 3);
  assert.deepEqual(completed, []);
  capacity = 1e12;
  const withdrawn = reopened.complete(ship, 5);
  assert.equal(withdrawn.state, 4);
  const produced = inventory.findItemById(withdrawn.minted_item_ids[0]);
  assert.equal(produced.typeID, 98197);
  assert.equal(produced.singleton, 1);
  assert.equal(produced.chemistryVariant.quantity, 3901.6463);
  assert.deepEqual(produced.chemistryVariant.properties, plan.outputs[0].properties);
  assert.equal(inventory.findItemById(withdrawn.refunded_item_ids[0]).chemistryVariant.quantity, 400);
  assert.equal(inventory.findItemById(withdrawn.refunded_item_ids[1]).chemistryVariant.quantity, 212);
  assert.equal(reopened.getFacilityJob(), null);
  assert.throws(() => reopened.complete(ship, 5), /NothingToComplete/);
  assert.deepEqual(completed, [job.recipe_job_id]);

  const service = new DigitalChemistryService(second);
  const args = [install, 52, { type: "dict", entries: [[0, { type: "list", items: [material] }], [1, { type: "list", items: [feedstock] }]] }, 1];
  const started = service.Handle_start(args, session);
  const fields = Object.fromEntries(started.entries);
  assert.equal(fields.recipe_job_id, job.recipe_job_id + 1);
  assert.equal(typeof fields.start_time, "bigint");
  assert.equal(Object.fromEntries(service.Handle_get_facility_job([install], session).entries).state, 1);
  at += 16000;
  const delivery = Object.fromEntries(service.Handle_complete([install, ship, 5], session).entries);
  assert.equal(delivery.state, 4);
  assert.deepEqual(Object.fromEntries(delivery.refunded_item_ids.entries), {});
  assert.equal(service.Handle_get_facility_job([install], session), null);

  const mixedInputs = { 0: [material, blendedMaterial], 1: [feedstock] };
  const mixed = reopened.start(52, mixedInputs, 5);
  assert.equal(inventory.findItemById(material).chemistryVariant.quantity, 333);
  assert.equal(inventory.findItemById(blendedMaterial).chemistryVariant.quantity, 167);
  assert.deepEqual(inventory.findItemById(blendedMaterial).chemistryVariant.properties, otherProperties);
  at += 17000;
  assert.equal(reopened.discontinue().runs_produced, 2);
  at += 15000;
  const mixedDelivery = reopened.complete(ship, 5);
  assert.deepEqual(Object.keys(mixedDelivery.refunded_item_ids), ["0", "1"]);
  const blendedRefund = inventory.findItemById(mixedDelivery.refunded_item_ids[0]).chemistryVariant;
  assert.equal(blendedRefund.quantity, 600);
  assert.deepEqual(blendedRefund.properties, mixed.frozen_plan.inputs[0].properties);
  assert.ok(Math.abs(blendedRefund.properties[208] - (baseProperties[208] + 0.1)) < 1e-12);
  assert.equal(inventory.findItemById(mixedDelivery.refunded_item_ids[1]).chemistryVariant.quantity, 318);

  const repairChargeJob = reopened.start(249, { 0: [repairFeedstock] }, 1);
  at += repairChargeJob.run_seconds * 1000;
  const repairCharge = inventory.findItemById(reopened.complete(ship, 5).minted_item_ids[0]);
  assert.equal(repairCharge.typeID, 98325);
  assert.equal(repairCharge.singleton, 0);
  assert.equal(repairCharge.stacksize, 100);
  const { getChemistryMaterialFacts } = require("../src/services/frontier/digitalChemistry3712181Plan");
  assert.deepEqual(getChemistryMaterialFacts(catalog, repairCharge).properties, { 142: 1 });
});
