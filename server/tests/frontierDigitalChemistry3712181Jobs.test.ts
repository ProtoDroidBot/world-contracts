"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";
const database = require("../src/gameStore");
const { createTableRepository } = require("../src/gameStore/tableRepository");
const inventory = require("../src/services/inventory/itemStore");
const registry = require("../src/services/inventory/itemTypeRegistry");
const { createDigitalChemistry3712181Runtime } = require("../src/services/frontier/digitalChemistry3712181Runtime");
const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
const { registerSuiAssemblyStatesRunner } = require("../src/services/frontier/suiAssemblyState");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const catalog = require("../src/services/frontier/data/chemistry3712181.json");

test("3712181 assembly jobs debit variant stocks atomically, survive reopen, and withdraw only once", async () => {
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

  let at = 1700000000000, capacity = 1e12, laneCount = 1;
  let optionalInputModuleIDs: number[] = [];
  const completed = [], ready = [];
  const options = { repo, inventory, catalog, now: () => at, timers: false,
    resolveAccess(session, facilityID) {
      assert.equal(facilityID, install);
      return { characterID: session.characterID, facilityID, facilityTypeID: 87119, locationID: ship, shipID: ship, laneCount,
        optionalInputModuleIDs,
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
  const service = new DigitalChemistryService(second);
  const occupied = inventory.listContainerItems(actor, ship, 5).reduce((volume, item) =>
    volume + inventory.getInventoryItemUnitVolume(item) * (item.singleton ? 1 : item.stacksize), 0);
  capacity = occupied + 1.25;
  let cargoWarning;
  assert.throws(() => service.Handle_complete([install, ship, 5], session), error => {
    const [reason, details] = error.machoErrorResponse.payload.header[1];
    assert.equal(reason, "DigitalChemistryJobError_DestinationFull");
    assert.deepEqual(Object.fromEntries(error.machoErrorResponse.payload.header[2].entries).dict, details);
    cargoWarning = Object.fromEntries(details.entries);
    assert.equal(cargoWarning.free, 1.25);
    return true;
  });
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
  const deliveredVolume = [produced.itemID, ...Object.values(withdrawn.refunded_item_ids)].reduce<number>((volume, id) =>
    volume + inventory.getInventoryItemUnitVolume(inventory.findItemById(id)), 0);
  assert.ok(Math.abs(cargoWarning.required - deliveredVolume) < 1e-6);
  assert.equal(reopened.getFacilityJob(), null);
  assert.throws(() => reopened.complete(ship, 5), /NothingToComplete/);
  assert.deepEqual(completed, [job.recipe_job_id]);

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

  // A plain native call still occupies the original lane-1 row. Other lanes
  // independently debit the same live stock and share the durable job sequence.
  laneCount = 3;
  const laneMaterial = 299971224, laneFeedstock = 299971225;
  seed(laneMaterial, 88335, 600, ship);
  seed(laneFeedstock, 83839, 318, ship);
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();
  const laneInputs = { 0: [laneMaterial], 1: [laneFeedstock] };
  const lane1 = Object.fromEntries(service.Handle_start([install, 52, laneInputs, 1], session).entries);
  const lane2 = Object.fromEntries(service.Handle_start([install, 52, laneInputs, 2, 2], session).entries);
  assert.equal(lane2.recipe_job_id, lane1.recipe_job_id + 1);
  assert.equal(repo.read("digitalChemistryState", `/3712181:facility:${install}`).data.recipe_job_id, lane1.recipe_job_id);
  assert.equal(repo.read("digitalChemistryState", `/3712181:facility:${install}:lane:2`).data.recipe_job_id, lane2.recipe_job_id);
  assert.throws(() => service.Handle_start([install, 52, laneInputs, 1, 3], session));
  assert.throws(() => service.Handle_get_facility_job([install, 2.5], session), /InvalidJobLane/);
  assert.throws(() => service.Handle_get_facility_job([install, true], session), /InvalidJobLane/);
  assert.throws(() => open(second, { ...session, characterID: actor + 1 }).start(52, laneInputs, 1), /FacilityBusy/);
  assert.equal(second.forFacility(session, install, ship).getJobLanes().filter(lane => lane.enabled).length, 1);

  const listLanes = () => service.Handle_get_job_lanes([install], session).items.map(entry => Object.fromEntries(entry.entries));
  const readJob = lane => Object.fromEntries(service.Handle_get_facility_job([install, lane], session).entries);
  assert.deepEqual(listLanes().map(lane => [lane.lane_id, lane.occupied]), [[1, true], [2, true], [3, false]]);
  assert.equal(readJob(1).recipe_job_id, lane1.recipe_job_id);
  assert.equal(readJob(2).recipe_job_id, lane2.recipe_job_id);
  at += 16000;
  assert.equal(readJob(1).state, 1);
  assert.equal(readJob(1).end_time, lane1.end_time);
  assert.equal(Object.fromEntries(listLanes()[0].job.entries).state, 1);
  assert.equal(readJob(2).state, 1);
  assert.deepEqual(second.getActiveJob(install), { laneID: 1, jobID: lane1.recipe_job_id, state: 3 });
  assert.equal(Object.fromEntries(service.Handle_complete([install, ship, 5], session).entries).state, 4);

  laneCount = 1;
  const restarted = createDigitalChemistry3712181Runtime(options);
  const resumed = restarted.forFacility(session, install, null, 2);
  assert.deepEqual(listLanes().map(lane => [lane.lane_id, lane.enabled, lane.occupied]), [[1, true, false], [2, false, true]]);
  assert.deepEqual(restarted.getActiveJob(install), { laneID: 2, jobID: lane2.recipe_job_id, state: 1 });
  assert.equal(resumed.discontinue().state, 2);
  at += 16000;
  const readyLane2 = readJob(2);
  assert.equal(readyLane2.recipe_job_id, lane2.recipe_job_id);
  assert.equal(readyLane2.state, 2);
  assert.equal(readyLane2.end_time, lane2.end_time);
  assert.equal(Object.fromEntries(listLanes()[1].job.entries).state, 2);
  assert.deepEqual(restarted.getActiveJob(install), { laneID: 2, jobID: lane2.recipe_job_id, state: 3 });
  assert.equal(Object.fromEntries(service.Handle_complete([install, ship, 5, 2], session).entries).state, 4);
  assert.equal(restarted.getActiveJob(install), null);
  assert.deepEqual(listLanes().map(lane => lane.lane_id), [1]);
  assert.throws(() => service.Handle_start([install, 52, laneInputs, 1, 2], session), /InvalidJobLane/);
  assert.throws(() => service.Handle_complete([install, ship, 5, 2], session), /NothingToComplete/);

  laneCount = 2;
  const silica = 299971226, nickel = 299971227, elsewhere = 299971228;
  seed(silica, 89259, 9, ship);
  seed(nickel, 77801, 5, ship);
  seed(elsewhere, 77801, 10, ship + 999);
  const repairInputs = Object.fromEntries(catalog.recipes.find(recipe => recipe.recipe_id === 80).inputs.map(input => {
    const itemID = 299971230 + input.index;
    seed(itemID, input.typeID, input.quantity * 4, ship);
    return [input.index, [itemID]];
  }));
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const call = (method, args) => unwrapMarshalValue(service["Handle_" + method]([install, ...args], session));
  assert.equal(call("list_optional_input_slots", [80, 2]), null);
  assert.equal(call("list_optional_inputs", [80, 2]), null);
  assert.throws(() => call("start_with_optional_inputs", [80, repairInputs, 1, silica, 2]), /SlotMismatch/);
  const firstOptionalModule = 299971240, secondOptionalModule = 299971241;
  optionalInputModuleIDs = [firstOptionalModule, secondOptionalModule];
  const listed = call("list_optional_inputs", [80, 2]);
  assert.deepEqual(listed.choices.map(choice => [choice.type_id, choice.items]), [
    [89259, [{ item_id: silica, quantity: 9 }]], [77801, [{ item_id: nickel, quantity: 5 }]],
  ]);
  assert.equal(call("list_optional_inputs", [52, 2]), null);
  const base = call("preview", [80, repairInputs, 3]);
  assert.deepEqual(call("preview_with_optional_inputs", [80, repairInputs, 3, null]), base);
  const modified = call("preview_with_optional_inputs", [80, repairInputs, 3, silica, 2]);
  assert.deepEqual(modified.optional_input, { item_id: silica, type_id: 89259, quantity: 6,
    stat: { name: "Repair amount", base_value: 300, value: 312 } });
  assert.equal(modified.outputs[0].properties[114], 312);
  assert.equal(modified.outputs[0].quantity, base.outputs[0].quantity);
  assert.equal(modified.max_multiplier, base.max_multiplier);
  assert.equal(modified.duration, base.duration);
  const alternate = call("preview_with_optional_inputs", [80, repairInputs, 1, nickel]);
  assert.equal(alternate.optional_input.stat.value, 324);
  assert.throws(() => call("start_with_optional_inputs", [80, repairInputs, 2, nickel, 2]), /NotEnoughMaterial/);
  assert.throws(() => call("start_with_optional_inputs", [80, repairInputs, 1, elsewhere, 2]), /AccessDenied/);
  assert.throws(() => call("start_with_optional_inputs", [80, repairInputs, 1, repairInputs[0][0], 2]), /DuplicateItem/);
  assert.equal(call("get_facility_job", [2]), null);
  assert.equal(inventory.findItemById(repairInputs[0][0]).stacksize, 4);
  assert.equal(inventory.findItemById(nickel).stacksize, 5);

  optionalInputModuleIDs = [];
  const standard = call("start", [80, repairInputs, 1]);
  assert.equal(standard.frozen_plan.optional_input, undefined);
  assert.equal(inventory.findItemById(silica).stacksize, 9);
  at += standard.run_seconds * 1000;
  const standardDelivery = call("complete", [ship, 5]);
  assert.equal(inventory.findItemById(standardDelivery.minted_item_ids[0]).chemistryVariant.optionalProduction, undefined);

  optionalInputModuleIDs = [firstOptionalModule, secondOptionalModule];
  const enhanced = call("start_with_optional_inputs", [80, repairInputs, 3, silica, 2]);
  assert.deepEqual(enhanced.frozen_plan.optional_input, modified.optional_input);
  assert.equal(enhanced.optionalProduction, undefined);
  assert.equal(inventory.findItemById(silica).stacksize, 3);
  assert.equal(inventory.findItemById(silica).singleton, 0);
  const reopenedOptional = createDigitalChemistry3712181Runtime(options).forFacility(session, install, null, 2);
  assert.equal(reopenedOptional.getFacilityJob().recipe_job_id, enhanced.recipe_job_id);
  assert.equal(reopenedOptional.discontinue().runs_produced, 1);
  at += enhanced.run_seconds * 1000;
  const enhancedDelivery = reopenedOptional.complete(ship, 5);
  const changedOutput = inventory.findItemById(enhancedDelivery.minted_item_ids[0]).chemistryVariant;
  assert.equal(changedOutput.quantity, 1);
  assert.equal(changedOutput.properties[114], 312);
  assert.equal(changedOutput.optionalProduction, true);
  const refund = inventory.findItemById(enhancedDelivery.refunded_item_ids.optional);
  assert.deepEqual([refund.typeID, refund.stacksize, refund.singleton], [89259, 4, 0]);
  assert.throws(() => reopenedOptional.complete(ship, 5), /NothingToComplete/);

  const extraCinderwrack = 299971238;
  seed(extraCinderwrack, 95345, 2, ship);
  const laserInputs = Object.fromEntries(catalog.recipes.find(recipe => recipe.recipe_id === 82).inputs.map(input => {
    const itemID = 299971234 + input.index;
    seed(itemID, input.typeID, input.quantity, ship);
    return [input.index, [itemID]];
  }));
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();
  const laserJob = call("start_with_optional_inputs", [82, laserInputs, 1, extraCinderwrack, 2]);
  assert.equal(inventory.findItemById(extraCinderwrack).stacksize, 1);
  assert.equal(laserJob.frozen_plan.optional_input.quantity, 1);
  at += laserJob.run_seconds * 1000;
  const laserDelivery = call("complete", [ship, 5, 2]);
  const laser = inventory.findItemById(laserDelivery.minted_item_ids[0]);
  const lens = inventory.findItemById(laserDelivery.minted_item_ids[1]);
  assert.equal(laser.typeID, 95317);
  assert.equal(laser.chemistryVariant.properties[183], 15.6);
  assert.equal(laser.chemistryVariant.optionalProduction, true);
  assert.equal(lens.typeID, 83463);
  assert.deepEqual(lens.chemistryVariant, { quantity: 1, properties: laserJob.frozen_plan.outputs[1].properties });

  const variantID = 299971242, variantType = 96713;
  const variantProperties = { ...catalog.defaultProperties[variantType], 4: 8200 };
  stock.write("items", "/" + variantID, inventory.buildInventoryItem({
    itemID: variantID, typeID: variantType, ownerID: actor, locationID: ship, flagID: 5, singleton: 1,
    chemistryVariant: { quantity: 1.1234, properties: variantProperties },
  }));
  const batchInputs = Object.fromEntries(catalog.recipes.find(recipe => recipe.recipe_id === 80).inputs.map(input => {
    const itemID = 299971243 + input.index;
    seed(itemID, input.typeID, input.quantity * 2 + 3, ship);
    return [input.index, [itemID]];
  }));
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();
  const sharedStack = batchInputs[3][0];
  const slots = [
    { module_item_id: firstOptionalModule, item_id: sharedStack, quantity: 2 },
    { module_item_id: secondOptionalModule, item_id: variantID, quantity: 0.5002 },
  ];
  const configured = call("list_optional_input_slots", [80, 2]);
  assert.deepEqual(configured.slots, slots.map(({ module_item_id }) => ({ module_item_id })));
  assert.deepEqual(configured.items.find(row => row.item_id === variantID),
    { item_id: variantID, type_id: variantType, quantity: 1.1234, quantity_kind: "continuous" });
  const batchArgs = [80, batchInputs, 2];
  const unmodified = call("preview", [...batchArgs, 2]);
  assert.deepEqual(call("preview_with_optional_input_slots", [...batchArgs, [], 2]), unmodified);
  const enhancedBatch = call("preview_with_optional_input_slots", [...batchArgs, slots, 2]);
  assert.deepEqual(enhancedBatch.optional_inputs, [
    { ...slots[0], type_id: 98214, quantity_kind: "discrete" },
    { ...slots[1], type_id: variantType, quantity_kind: "continuous" },
  ]);
  assert.ok(enhancedBatch.optional_stats[0].value > 300);
  assert.equal(enhancedBatch.outputs[0].properties[114], enhancedBatch.optional_stats[0].value);
  assert.throws(() => call("start_with_optional_input_slots", [...batchArgs, [{ ...slots[0], quantity: 4 }], 2]), /NotEnoughMaterial/);
  assert.throws(() => call("start_with_optional_input_slots", [...batchArgs, [slots[0], slots[0]], 2]), /SlotMismatch/);
  assert.throws(() => call("start_with_optional_input_slots", [...batchArgs, [{ ...slots[1], quantity: 0.12345 }], 2]), /NotEnoughMaterial/);
  optionalInputModuleIDs = [firstOptionalModule];
  assert.throws(() => call("start_with_optional_input_slots", [...batchArgs, slots, 2]), /SlotMismatch/);
  assert.equal(inventory.findItemById(sharedStack).stacksize, 3421);
  assert.equal(inventory.findItemById(variantID).chemistryVariant.quantity, 1.1234);
  optionalInputModuleIDs = [firstOptionalModule, secondOptionalModule];
  const queuedBatch = second.forFacility(session, install, null, 2);
  const unregisterStatesRunner = registerSuiAssemblyStatesRunner(async (ids, operation) => {
    assert.deepEqual(ids, [install]);
    optionalInputModuleIDs = [firstOptionalModule];
    return operation();
  });
  try {
    await assert.rejects(queuedBatch.startWithOptionalInputSlots(80, batchInputs, 2, slots),
      { code: "DigitalChemistryInputError_SlotMismatch" });
    assert.equal(queuedBatch.getFacilityJob(), null);
    assert.equal(inventory.findItemById(sharedStack).stacksize, 3421);
    assert.equal(inventory.findItemById(variantID).chemistryVariant.quantity, 1.1234);
  } finally {
    unregisterStatesRunner();
    optionalInputModuleIDs = [firstOptionalModule, secondOptionalModule];
  }
  const paidBatch = call("start_with_optional_input_slots", [...batchArgs, slots, 2]);
  assert.deepEqual(paidBatch.frozen_plan, enhancedBatch);
  assert.equal(inventory.findItemById(sharedStack).chemistryVariant.quantity, 1);
  assert.equal(inventory.findItemById(variantID).chemistryVariant.quantity, 0.6232);
  optionalInputModuleIDs = [];
  const resumedBatch = createDigitalChemistry3712181Runtime(options).forFacility(session, install, null, 2);
  assert.deepEqual(resumedBatch.getFacilityJob().frozen_plan, enhancedBatch);
  assert.equal(resumedBatch.discontinue().runs_produced, 1);
  at += paidBatch.run_seconds * 1000;
  const deliveredBatch = resumedBatch.complete(ship, 5);
  assert.deepEqual(inventory.findItemById(deliveredBatch.refunded_item_ids[`optional:${variantID}`]).chemistryVariant,
    { quantity: 0.2501, properties: variantProperties });
  const sharedRefund = inventory.findItemById(deliveredBatch.refunded_item_ids[`optional:${sharedStack}`]);
  assert.deepEqual([sharedRefund.typeID, sharedRefund.stacksize, sharedRefund.singleton], [98214, 1, 0]);
  const enhancedItem = inventory.findItemById(deliveredBatch.minted_item_ids[0]);
  assert.equal(enhancedItem.chemistryVariant.optionalProduction, true);
  assert.equal(enhancedItem.chemistryVariant.properties[114], enhancedBatch.optional_stats[0].value);

  const silicaSingleton = 299971247;
  seed(silicaSingleton, 89259, 1, ship, 1);
  const nextLaserInputs = Object.fromEntries(catalog.recipes.find(recipe => recipe.recipe_id === 82).inputs.map(input => {
    const itemID = 299971248 + input.index;
    seed(itemID, input.typeID, input.quantity, ship);
    return [input.index, [itemID]];
  }));
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();
  optionalInputModuleIDs = [firstOptionalModule];
  assert.deepEqual(call("list_optional_input_slots", [82, 2]).items.find(row => row.item_id === silicaSingleton),
    { item_id: silicaSingleton, type_id: 89259, quantity: 1, quantity_kind: "discrete" });
  const laserArgs = [82, nextLaserInputs, 1];
  const laserSlots = [{ module_item_id: firstOptionalModule, item_id: silicaSingleton, quantity: 1 }];
  const standardLaser = call("preview", [...laserArgs, 2]);
  const optionalLaser = call("preview_with_optional_input_slots", [...laserArgs, laserSlots, 2]);
  assert.ok(optionalLaser.optional_stats[0].value > 13);
  assert.deepEqual(optionalLaser.outputs[1], standardLaser.outputs[1]);
  const paidLaser = call("start_with_optional_input_slots", [...laserArgs, laserSlots, 2]);
  assert.equal(inventory.findItemById(silicaSingleton), null);
  assert.deepEqual(paidLaser.frozen_plan, optionalLaser);
  at += paidLaser.run_seconds * 1000;
  const deliveredLaser = call("complete", [ship, 5, 2]);
  assert.equal(inventory.findItemById(deliveredLaser.minted_item_ids[0]).chemistryVariant.properties[183],
    optionalLaser.optional_stats[0].value);
  assert.equal(inventory.findItemById(deliveredLaser.minted_item_ids[1]).chemistryVariant.optionalProduction, undefined);
});

test("paid retail standard and Emergency module jobs deliver their frozen outputs after catalog expansion", t => {
  const creation = require("../src/services/frontier/creationRuntime");
  const owner = 140971368, ship = 299971368, station = 64000001;
  const flag = inventory.ITEM_FLAGS.HANGAR;
  const orders = [
    { itemID: ship + 1, typeID: 97517, recipeID: 80 },
    { itemID: ship + 2, typeID: 97518, recipeID: 12 },
    { itemID: ship + 3, typeID: 95302, recipeID: 80 },
    { itemID: ship + 4, typeID: 95486, recipeID: 12 },
  ];
  const session = { characterID: owner, shipid: ship, stationid: station, locationid: station, sendNotification() {} };
  const shipTypeID = 95735;
  registry._setEntriesForTests([...catalog.types, { typeID: shipTypeID, categoryID: 6, name: "Test ship", capacity: 100 }]);
  t.after(() => registry._setEntriesForTests(null));
  for (const table of ["characters", "items"]) database.ensureTable(table);
  const write = (table, id, value) => assert.equal(database.write(table, "/" + id, value).success, true);
  write("characters", owner, { characterID: owner, accountId: owner, stationID: station, shipID: ship });
  function seed(itemID, typeID, options) {
    write("items", itemID, inventory.buildInventoryItem({ ownerID: owner, itemID, typeID, locationID: station, flagID: flag, ...options }));
  }
  seed(ship, shipTypeID, { singleton: 1, customInfo: JSON.stringify({
    [creation.CREATION_STATE_KEY]: { templateTypeID: shipTypeID, modules: orders.map(({ itemID, typeID }) => ({ itemID, typeID })) },
  }) });
  let nextItemID = ship + 5;
  const staged = orders.map(({ itemID, typeID, recipeID }) => {
    seed(itemID, typeID, { locationID: ship, flagID: creation.CREATION_FITTING_FLAG_ID, singleton: 1, moduleState: { online: true } });
    const recipe = catalog.recipes.find(row => row.recipe_id === recipeID);
    const inputs = Object.fromEntries(recipe.inputs.map(input => {
      const materialID = nextItemID++;
      seed(materialID, input.typeID, { quantity: input.quantity });
      return [input.index, [materialID]];
    }));
    return { itemID, typeID, recipeID, inputs };
  });
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  let at = 1700000000000;
  const options = { now: () => at, timers: false, onExpired() {} };
  const retail = createDigitalChemistry3712181Runtime({ ...options, catalog });
  const paid = staged.map(({ itemID, typeID, recipeID, inputs }) => {
    const facility = retail.forFacility(session, itemID, ship);
    assert.equal(facility.listRecipes().length, Object.keys(catalog.facilities[typeID]).length);
    const job = facility.start(recipeID, inputs, 1, station, flag);
    assert.equal(job.state, 1);
    for (const materialID of Object.values(inputs).flat()) assert.equal(inventory.findItemById(materialID), null);
    return { job, typeID };
  });
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const expanded = createDigitalChemistry3712181Runtime(options);
  const reopened = paid.map(({ job, typeID }) => {
    const facility = expanded.forFacility(session, job.facility_id, ship);
    assert.ok(facility.listRecipes().length > Object.keys(catalog.facilities[typeID]).length);
    assert.deepEqual(facility.getFacilityJob(), job);
    return { job, facility };
  });
  at += Math.max(...paid.map(({ job }) => job.run_seconds)) * 1000;
  for (const { job, facility } of reopened) {
    const completed = facility.complete(station, flag);
    assert.equal(completed.recipe_job_id, job.recipe_job_id);
    assert.equal(completed.state, 4);
    assert.deepEqual(Object.keys(completed.minted_item_ids), Object.keys(job.frozen_plan.outputs));
    for (const [slot, output] of Object.entries<any>(job.frozen_plan.outputs)) {
      const item = inventory.findItemById(completed.minted_item_ids[slot]);
      assert.deepEqual([item.typeID, item.ownerID, item.locationID, item.flagID], [output.type_id, owner, station, flag]);
      assert.deepEqual(item.chemistryVariant, { quantity: output.quantity, properties: output.properties });
    }
    assert.deepEqual(completed.refunded_item_ids, {});
    assert.throws(() => facility.complete(station, flag), /NothingToComplete/);
  }
});

test("paid deployed Heavy Chemistry jobs survive adding the fitted Heavy recipes", t => {
  const space = require("../src/space/runtime");
  const { ASSEMBLY_STATUS_ONLINE } = require("../src/services/frontier/deploymentRuntime");
  const { chemistry3712181Catalog: expandedCatalog } = require("../src/services/frontier/digitalChemistry3712181Catalog");
  const owner = 140971369, ship = 299971390, container = ship + 1, system = 30000001;
  const orders = [
    { itemID: ship + 2, typeID: 87120, fittedTypeID: 190000002, recipeID: 1060, plainTypeID: 88782 },
    { itemID: ship + 3, typeID: 88064, fittedTypeID: 190000003, recipeID: 1616, plainTypeID: 95829 },
  ];
  const previousCatalog = { ...expandedCatalog, facilities: { ...expandedCatalog.facilities } };
  for (const { fittedTypeID, recipeID } of orders) {
    assert.ok(Object.hasOwn(expandedCatalog.facilities[fittedTypeID], recipeID));
    previousCatalog.facilities[fittedTypeID] = {};
  }

  for (const table of ["characters", "items"]) database.ensureTable(table);
  assert.equal(database.write("characters", "/" + owner, {
    characterID: owner, accountId: owner, shipID: ship, solarSystemID: system,
  }).success, true);
  let nextMaterialID = ship + 4;
  function seed(itemID, typeID, locationID, extra = {}) {
    const item = inventory.buildInventoryItem({ itemID, typeID, locationID, flagID: 0, singleton: 1, ownerID: owner, ...extra });
    assert.equal(database.write("items", "/" + itemID, item).success, true);
  }
  const entities = new Map();
  function anchor(itemID, typeID, kind, x, customInfo = "") {
    const position = { x, y: 0, z: 0 };
    entities.set(itemID, { itemID, typeID, ownerID: owner, systemID: system, kind, position });
    seed(itemID, typeID, system, { customInfo, spaceState: { systemID: system, position, mode: "STOP" } });
  }
  anchor(ship, 97520, "ship", 0);
  anchor(container, 23, "container", 500);
  const staged = orders.map(({ itemID, typeID, recipeID, plainTypeID }) => {
    anchor(itemID, typeID, "deployable", 600, JSON.stringify({ evejsFrontierConstruction: {
      assemblyTypeID: typeID, assemblyStatus: ASSEMBLY_STATUS_ONLINE, ownerID: owner, solarSystemID: system,
    } }));
    const recipe = previousCatalog.recipes.find(row => row.recipe_id === recipeID);
    const plainSlot = recipe.inputs.find(input => input.typeID === plainTypeID);
    const inputs = Object.fromEntries(recipe.inputs.map(({ index, typeID, quantity }) => {
      const materialID = nextMaterialID++;
      seed(materialID, typeID, container, { singleton: 0, quantity: 2 * quantity });
      return [index, [materialID]];
    }));
    return { itemID, recipeID, plainSlot, inputs };
  });
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  t.mock.method(space, "getSceneForSession", () => ({
    systemID: system, getEntityByID: itemID => entities.get(itemID),
    getCommandTimeEntitySurfaceDistance: (first, second) => Math.abs(first.position.x - second.position.x),
  }));
  const session = { characterID: owner, shipid: ship, solarsystemid2: system,
    _space: { shipID: ship, systemID: system }, sendNotification() {} };
  let at = 1700000000000;
  const options = { now: () => at, timers: false, onExpired() {} };
  const previous = createDigitalChemistry3712181Runtime({ ...options, catalog: previousCatalog });
  const paid = staged.map(({ itemID, recipeID, plainSlot, inputs }) => {
    const facility = previous.forFacility(session, itemID);
    const job = facility.start(recipeID, inputs, 1, container, 0);
    const remainder = inventory.findItemById(inputs[plainSlot.index][0]);
    assert.deepEqual([remainder.stacksize, remainder.singleton, remainder.chemistryVariant], [plainSlot.quantity, 0, undefined]);
    return { job, recipes: facility.listRecipes() };
  });
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const expanded = createDigitalChemistry3712181Runtime(options);
  for (const { job, recipes } of paid) {
    const facility = expanded.forFacility(session, job.facility_id);
    assert.deepEqual(facility.getFacilityJob(), job);
    assert.deepEqual(facility.listRecipes(), recipes);
  }
  at += Math.max(...paid.map(({ job }) => job.run_seconds)) * 1000;
  for (const { job } of paid) {
    const facility = expanded.forFacility(session, job.facility_id);
    const completed = facility.complete(container, 0);
    assert.equal(completed.recipe_job_id, job.recipe_job_id);
    assert.equal(completed.state, 4);
    assert.deepEqual(Object.keys(completed.minted_item_ids), Object.keys(job.frozen_plan.outputs));
    for (const [slot, output] of Object.entries<any>(job.frozen_plan.outputs)) {
      const item = inventory.findItemById(completed.minted_item_ids[slot]);
      assert.deepEqual([item.typeID, item.ownerID, item.locationID, item.flagID], [output.type_id, owner, container, 0]);
      assert.deepEqual(item.chemistryVariant, { quantity: output.quantity, properties: output.properties });
    }
    assert.throws(() => facility.complete(container, 0), /NothingToComplete/);
  }
});

test("3712181 restart re-arms each persisted chemistry lane timer independently", async () => {
  const at = 1700000000000;
  const end = (116444736000000000n + BigInt(at) * 10000n).toString();
  const facilityID = 299971229;
  const legacyKey = `3712181:facility:${facilityID}`;
  const lane2Key = `${legacyKey}:lane:2`;
  const jobs = {
    [legacyKey]: { recipe_job_id: 31, facility_id: facilityID, state: 1, end_time: end },
    [lane2Key]: { recipe_job_id: 32, facility_id: facilityID, state: 2, end_time: end },
  };
  const repo = {
    ensureTable: () => ({ success: true }),
    read: (_table, path) => ({ success: true, data: path === "/" ? jobs : jobs[path.slice(1)] }),
    prepareAtomicRowWrite: (_table, key, data) => ({ key, data }),
    commitAtomicRowWrites: rows => {
      for (const { key, data } of rows) jobs[key] = data;
      return { success: true };
    },
  };
  const notices = [];
  await new Promise<void>((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error("Both chemistry lane timers must expire")), 2000);
    createDigitalChemistry3712181Runtime({ repo, inventory: {}, now: () => at, onExpired(job) {
      notices.push(job.recipe_job_id);
      if (notices.length === 2) { clearTimeout(timeout); resolve(); }
    } });
  });
  assert.deepEqual(notices.sort(), [31, 32]);
  assert.equal(jobs[legacyKey].state, 3);
  assert.equal(jobs[lane2Key].state, 3);
});
