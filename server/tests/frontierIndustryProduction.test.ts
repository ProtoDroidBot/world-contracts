"use strict";

// Run through run-isolated-tests.js. These fixtures need no generated SDE or
// pre-existing characters and exercise the real item-table transaction path.
const assert = require("node:assert/strict");
const test = require("node:test");
const itemStore = require("../src/services/inventory/itemStore");
const database = require("../src/gameStore");
const space = require("../src/space/runtime");
const config = require("../src/config");
const blueprints = require("../src/services/frontier/industryBlueprints");
const inventory = require("../src/services/frontier/industryRuntime");
const production = require("../src/services/frontier/industryProduction");
const IndustryService = require("../src/services/frontier/industryService");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");

const OWNER = 140000003;
const SYSTEM = 30000004;
const FACILITY = 5000000001;
const SHIP = 5000000002;
const GUEST = 140000004;
const GUEST_SHIP = 5000000003;
const START = 1700000000000;
const RECIPE = blueprints.getBlueprintForFacility(87119, 1026);
const ALTERNATE_RECIPE = blueprints.getBlueprintForFacility(87119, 1027);
const REPAIRER_BLUEPRINT = blueprints.getBlueprintForFacility(87119, 1515);
const CUTTING_LASER_BLUEPRINT = blueprints.getBlueprintForFacility(87119, 1512);

function row(itemID, typeID, locationID, flagID, quantity, extra = {}) {
  return { itemID, typeID, locationID, flagID, quantity, stacksize: quantity,
    ownerID: OWNER, singleton: 0, categoryID: 4, groupID: 0, customInfo: "", ...extra };
}

function fixture(t, runs = 3, outputQuantity = 0) {
  const previous = itemStore.getAllItems();
  t.after(() => { itemStore._writeItemsForTest(previous); });
  const facility = row(FACILITY, 87119, SYSTEM, 0, 1, { singleton: 1, categoryID: 65,
    customInfo: JSON.stringify({ unrelated: "preserved",
      evejsFrontierConstruction: { assemblyStatus: 2, assemblyTypeID: 87119,
        ownerID: OWNER, solarSystemID: SYSTEM, completedAtMs: 1 },
      evejsFrontierIndustry: { version: 1, blueprintID: 1026 } }) });
  const ship = row(SHIP, 95276, SYSTEM, 0, 1, { singleton: 1, categoryID: 6 });
  const guestShip = row(GUEST_SHIP, 95276, SYSTEM, 0, 1, {
    singleton: 1, categoryID: 6, ownerID: GUEST,
  });
  const rows = [facility, ship, guestShip];
  if (runs > 0) rows.push(row(5000000011, 77803, FACILITY, 20000, 45 * runs),
    row(5000000012, 83894, FACILITY, 20000, runs));
  if (outputQuantity) rows.push(row(5000000013, 83895, FACILITY, 20001, outputQuantity));
  assert.equal(itemStore._writeItemsForTest(Object.fromEntries(rows.map(item => [item.itemID, item]))), true);
  const access = { distance: 100 };
  const session = { characterID: OWNER, solarsystemid2: SYSTEM, shipid: SHIP, sendNotification() {} };
  t.mock.method(space, "getEntity", (_session, id) => [FACILITY, SHIP, GUEST_SHIP].includes(id)
    ? { itemID: id, position: { x: id === FACILITY ? 100 : 0, y: 0, z: 0 } } : null);
  t.mock.method(space, "getSceneForSession", () => ({ getCommandTimeEntitySurfaceDistance: () => access.distance }));
  return {
    session, access,
    start: (count: any = 3, nowMs = START) => production.startProduction(session, FACILITY, 1026, RECIPE.content_hash, count, { nowMs }),
    tick: (nowMs: number) => production.advanceProduction(FACILITY, { nowMs }),
    stop: (nowMs = START + 1000) => production.discontinueProduction(session, FACILITY, { nowMs }),
    state: () => production.getProduction(itemStore.findItemById(FACILITY)),
    items: (laneID = 1) => inventory.getFacilityItems(itemStore.findItemById(FACILITY), laneID),
    prepareLane(laneID, count = 1, recipe = RECIPE) {
      ok(inventory.loadBlueprint(session, FACILITY, recipe.blueprint_id, { laneID }));
      const current = itemStore.getAllItems();
      let index = 0;
      for (const slot of Object.values<any>(recipe.inputs)) {
        const itemID = 5000000100 + laneID * 10 + index++;
        current[itemID] = row(itemID, slot.type_id, FACILITY,
          inventory.industryInputFlagForLane(laneID), slot.quantity_per_run * count);
      }
      assert.equal(itemStore._writeItemsForTest(current), true);
    },
    snapshot: () => itemStore.getAllItems(),
  };
}

function ok(result) { assert.equal(result.success, true, result.errorMsg); return result.data; }

function enableOptionalProduction(t) {
  const previous = { clientCompatibilityProfile: config.clientCompatibilityProfile, clientBuild: config.clientBuild };
  Object.assign(config, { clientCompatibilityProfile: "frontier", clientBuild: 3712181 });
  t.after(() => { Object.assign(config, previous); });
}

test("starting consumes exactly one run; outputs appear only at each deadline and finite runs finish", t => {
  const f = fixture(t);
  ok(f.start());
  assert.deepEqual(f.items(), { inputs: { 77803: 90, 83894: 2 }, outputs: {} });
  assert.equal(f.state().completedRuns, 0);
  assert.equal(f.state().runEndAtMs, START + 3000);
  ok(f.tick(START + 2999));
  assert.deepEqual(f.items().outputs, {});
  ok(f.tick(START + 3000));
  assert.deepEqual(f.items(), { inputs: { 77803: 45, 83894: 1 }, outputs: { 83895: 1 } });
  assert.equal(f.state().completedRuns, 1);
  assert.equal(f.state().state, "RUNNING");
  ok(f.tick(START + 6000));
  assert.deepEqual(f.items(), { inputs: {}, outputs: { 83895: 2 } });
  ok(f.tick(START + 9000));
  assert.deepEqual(f.items(), { inputs: {}, outputs: { 83895: 3 } });
  assert.equal(f.state().completedRuns, 3);
  assert.equal(f.state().state, "STOPPED");
  assert.equal(JSON.parse(itemStore.findItemById(FACILITY).customInfo).unrelated, "preserved");
  const completed = f.snapshot();
  ok(f.tick(START + 12000));
  assert.deepEqual(f.snapshot(), completed, "repeated completion never duplicates products");
});

test("configured job lanes remember independent blueprints and escrow", t => {
  const f = fixture(t, 4);
  f.prepareLane(2, 1, ALTERNATE_RECIPE);
  ok(production.startProduction(f.session, FACILITY, 1026, RECIPE.content_hash, 1,
    { nowMs: START, laneID: 1 }));
  ok(production.startProduction(f.session, FACILITY, 1027, ALTERNATE_RECIPE.content_hash, 1,
    { nowMs: START, laneID: 2 }));
  const facility = itemStore.findItemById(FACILITY);
  const lanes = production.getProductions(facility);
  assert.equal(lanes.find(lane => lane.laneID === 1).production.jobID, 1);
  assert.equal(lanes.find(lane => lane.laneID === 2).production.jobID, 2);
  assert.equal(production.startProduction(f.session, FACILITY, 1027, ALTERNATE_RECIPE.content_hash, 1,
    { nowMs: START, laneID: 2 }).errorMsg, "PRODUCTION_ALREADY_RUNNING");
  assert.deepEqual(f.items(), { inputs: { 77803: 135, 83894: 3 }, outputs: {} });
  assert.deepEqual(f.items(2), { inputs: {}, outputs: {} });
  assert.equal(blueprints.getSelectedBlueprint(facility, 1).blueprint_id, 1026);
  assert.equal(blueprints.getSelectedBlueprint(facility, 2).blueprint_id, 1027);
  const stored = JSON.parse(facility.customInfo).evejsFrontierIndustry;
  assert.deepEqual(stored.production, stored.lanes["1"].production,
    "lane 1 stays mirrored for retail clients and chain snapshots");

  const advanced = ok(production.advanceProduction(FACILITY, { nowMs: START + 3000 }));
  assert.deepEqual(advanced.events.map(event => event.laneID), [1, 2]);
  assert.deepEqual(f.items(), { inputs: { 77803: 135, 83894: 3 }, outputs: { 83895: 1 } });
  assert.deepEqual(f.items(2), { inputs: {}, outputs: { 83897: 1 } });
  assert.equal(production.getProduction(itemStore.findItemById(FACILITY), 1).state, "STOPPED");
  assert.equal(production.getProduction(itemStore.findItemById(FACILITY), 2).state, "STOPPED");
});

test("optional Industry preview is read-only and only the selected lane's first paid run gets the bonus", t => {
  enableOptionalProduction(t);
  const registry = require("../src/services/inventory/itemTypeRegistry");
  registry._setEntriesForTests(require("../src/services/frontier/data/chemistry3712181.json").types);
  t.after(() => registry._setEntriesForTests(null));
  const f = fixture(t, 2);
  const service = new IndustryService();
  f.prepareLane(2, 2, REPAIRER_BLUEPRINT);
  const flag = inventory.industryInputFlagForLane(2);
  const silica = itemStore.listContainerItems(OWNER, FACILITY, flag).find(item => item.typeID === 89259);
  const before = f.snapshot();
  const choices = unwrapMarshalValue(service.Handle_get_optional_inputs([FACILITY, 1515, 2], f.session)).choices;
  assert.deepEqual(choices.find(choice => choice.type_id === 89259).items,
    [{ item_id: silica.itemID, quantity: 2 }]);
  assert.deepEqual(choices.find(choice => choice.type_id === 77801).items, []);
  const args = [FACILITY, 1515, REPAIRER_BLUEPRINT.content_hash, 2, silica.itemID, 2];
  assert.deepEqual(unwrapMarshalValue(service.Handle_preview_with_optional_inputs(args, f.session)), {
    optional_input: { item_id: silica.itemID, type_id: 89259, quantity: 2,
      stat: { name: "Repair amount", base_value: 300, value: 312 } },
  });
  assert.deepEqual(f.snapshot(), before);
  // Stock a second paid run as well as the two optional units quoted above.
  const stock = f.snapshot();
  stock[silica.itemID].quantity += 2;
  stock[silica.itemID].stacksize += 2;
  assert.equal(itemStore._writeItemsForTest(stock), true);
  assert.equal(unwrapMarshalValue(service.Handle_start_with_optional_inputs(args, f.session)).state, "RUNNING");
  assert.equal(f.items(2).inputs[89259], 2, "one start spends required and optional units, not a later run's stock");
  assert.deepEqual(f.items().inputs, { 77803: 90, 83894: 2 });
  const paid = production.getProduction(itemStore.findItemById(FACILITY), 2);
  assert.equal(paid.optionalOutput.properties[114], 312);
  config.clientBuild = 3693609;
  ok(f.tick(paid.runEndAtMs));
  assert.equal(f.items(2).inputs[89259], undefined);
  const successor = production.getProduction(itemStore.findItemById(FACILITY), 2);
  assert.equal(successor.optionalOutput, undefined);
  assert.equal(successor.state, "RUNNING");
  ok(f.tick(successor.runEndAtMs));
  const items = itemStore.listContainerItems(OWNER, FACILITY, inventory.industryOutputFlagForLane(2));
  assert.equal(items.filter(item => !item.singleton && item.typeID === 95316).length, 1);
  const enhanced = items.find(item => item.chemistryVariant?.optionalProduction);
  assert.equal(enhanced.chemistryVariant.properties[114], 312);
  const list = unwrapMarshalValue(service.Handle_get_optional_output_items([FACILITY, 2], f.session));
  assert.deepEqual(list, [{ item_id: enhanced.itemID, type_id: 95316, properties: enhanced.chemistryVariant.properties,
    stat: { name: "Repair amount", value: 312 } }]);
  assert.deepEqual(unwrapMarshalValue(service.Handle_get_optional_output_items([FACILITY, 1], f.session)), []);
  const access = require("../src/services/frontier/industryInventoryAccess");
  const cargoFlag = itemStore.ITEM_FLAGS.CARGO_HOLD;
  t.mock.method(access, "resolveIndustryInventory", () => ({ success: true, data: {
    item: itemStore.findItemById(SHIP), flagID: cargoFlag, capacity: 1000,
  } }));
  const withdraw = (itemID, laneID) => service.Handle_withdraw_optional_output_items(
    [FACILITY, { [itemID]: 1 }, SHIP, cargoFlag, laneID], f.session);
  assert.throws(() => withdraw(enhanced.itemID, 1));
  assert.throws(() => withdraw(items.find(item => !item.singleton).itemID, 2));
  withdraw(enhanced.itemID, 2);
  assert.equal(itemStore.findItemById(enhanced.itemID).locationID, SHIP);
  assert.equal(itemStore.findItemById(enhanced.itemID).chemistryVariant.properties[114], 312);
  assert.deepEqual(f.items(2).outputs, { 95316: 1 });
});

test("optional Industry Cutting Laser keeps its Recycled Mining Lens byproduct standard", t => {
  enableOptionalProduction(t);
  const registry = require("../src/services/inventory/itemTypeRegistry");
  registry._setEntriesForTests(require("../src/services/frontier/data/chemistry3712181.json").types);
  t.after(() => registry._setEntriesForTests(null));
  const f = fixture(t, 0);
  const service = new IndustryService();
  const recipe = CUTTING_LASER_BLUEPRINT;
  f.prepareLane(1, 1, recipe);
  f.prepareLane(2, 1, recipe);
  const list = unwrapMarshalValue(service.Handle_get_optional_blueprints([FACILITY, 2], f.session));
  assert.deepEqual(list.map(b => [b.blueprint_id, b.primary_type_id]).sort(), [[1512, 95317], [1515, 95316]]);
  const legacy = unwrapMarshalValue(service.Handle_get_optional_pilot_blueprint([FACILITY, 2], f.session));
  assert.equal(legacy.blueprint_id, 1515);
  assert.equal(legacy.primary_type_id, undefined);

  const inputFlag = inventory.industryInputFlagForLane(2);
  const inputRows = itemStore.listContainerItems(OWNER, FACILITY, inputFlag);
  const silicon = inputRows.find(item => item.typeID === 77803);
  const cinderwrack = inputRows.find(item => item.typeID === 95345);
  const stock = f.snapshot();
  for (const [itemID, extra] of [[silicon.itemID, 2], [cinderwrack.itemID, 1]]) {
    stock[itemID].quantity += extra;
    stock[itemID].stacksize += extra;
  }
  assert.equal(itemStore._writeItemsForTest(stock), true);
  const args = id => [FACILITY, recipe.blueprint_id, recipe.content_hash, 1, id, 2];
  const siliconPreview = unwrapMarshalValue(service.Handle_preview_with_optional_inputs(args(silicon.itemID), f.session));
  assert.deepEqual(siliconPreview.optional_input.stat, { name: "Mining amount", base_value: 13, value: 14.3 });
  const cinderwrackPreview = unwrapMarshalValue(service.Handle_preview_with_optional_inputs(args(cinderwrack.itemID), f.session));
  assert.deepEqual(cinderwrackPreview.optional_input.stat, { name: "Mining amount", base_value: 13, value: 15.6 });

  assert.equal(unwrapMarshalValue(service.Handle_start_with_optional_inputs(args(silicon.itemID), f.session)).state, "RUNNING");
  assert.deepEqual(f.items(2).inputs, { 95345: 1 });
  const standardArgs = [FACILITY, recipe.blueprint_id, recipe.content_hash, 1, 1];
  assert.equal(unwrapMarshalValue(service.Handle_start_production(standardArgs, f.session)).state, "RUNNING");
  const finishTime = Math.max(...[1, 2].map(lane => production.getProduction(itemStore.findItemById(FACILITY), lane).runEndAtMs));
  ok(f.tick(finishTime));
  assert.deepEqual(f.items(1).outputs, { 83463: 1, 95317: 1 });
  assert.deepEqual(f.items(2).outputs, { 83463: 1, 95317: 1 });

  const standardRows = itemStore.listContainerItems(OWNER, FACILITY, inventory.industryOutputFlagForLane(1));
  assert.ok(standardRows.every(item => item.singleton === 0 && !item.chemistryVariant));
  const optionalRows = itemStore.listContainerItems(OWNER, FACILITY, inventory.industryOutputFlagForLane(2));
  const lens = optionalRows.find(item => item.typeID === 83463);
  const laser = optionalRows.find(item => item.typeID === 95317);
  assert.deepEqual([lens.singleton, lens.stacksize, lens.chemistryVariant], [0, 1, undefined]);
  assert.equal(laser.chemistryVariant.properties[183], 14.3);
  assert.deepEqual(unwrapMarshalValue(service.Handle_get_optional_output_items([FACILITY, 2], f.session)), [
    { item_id: laser.itemID, type_id: 95317, properties: laser.chemistryVariant.properties,
      stat: { name: "Mining amount", value: 14.3 } },
  ]);
});

test("missing or stale optional stock leaves Industry base start available", t => {
  enableOptionalProduction(t);
  const f = fixture(t);
  f.prepareLane(2, 1, REPAIRER_BLUEPRINT);
  const silica = itemStore.listContainerItems(OWNER, FACILITY, inventory.industryInputFlagForLane(2))
    .find(item => item.typeID === 89259);
  const args = [f.session, FACILITY, 1515, REPAIRER_BLUEPRINT.content_hash, 1];
  const options = { nowMs: START, laneID: 2 };
  const before = f.snapshot();
  assert.equal(production.startProduction(...args, { ...options, optionalInputs: silica.itemID }).errorMsg,
    "INSUFFICIENT_OPTIONAL_INPUT");
  assert.equal(production.startProduction(...args, { ...options, optionalInputs: 5000000011 }).errorMsg,
    "INVALID_OPTIONAL_INPUT");
  assert.deepEqual(f.snapshot(), before);
  assert.deepEqual(ok(production.previewProduction(...args, options)), { optional_input: null });
  ok(production.startProduction(...args, options));
  ok(f.tick(START + 75000));
  const [base] = itemStore.listContainerItems(OWNER, FACILITY, inventory.industryOutputFlagForLane(2));
  assert.equal(base.typeID, 95316);
  assert.equal(base.singleton, 0);
  assert.equal(base.chemistryVariant, undefined);
});

test("portable Industry assemblies stay on lane 1 while non-portable facilities use the configured count", t => {
  const f = fixture(t, 1);
  assert.equal(production.getFacilityLaneCount(itemStore.findItemById(FACILITY)),
    production.configuredLaneCount());
  ok(itemStore.updateInventoryItem(FACILITY, item => {
    const info = JSON.parse(item.customInfo);
    info.evejsFrontierConstruction.assemblyTypeID = 87161;
    info.evejsFrontierIndustry.blueprintID = 1184;
    return { ...item, typeID: 87161, customInfo: JSON.stringify(info) };
  }));
  const portable = itemStore.findItemById(FACILITY);
  assert.equal(production.getFacilityLaneCount(portable), 1);
  assert.deepEqual(production.getJobLanes(portable, f.session)
    .filter(lane => lane.enabled).map(lane => lane.laneID), [1]);
  const recipe = blueprints.getBlueprintForFacility(87161, 1184);
  assert.ok(recipe);
  assert.equal(production.startProduction(f.session, FACILITY, 1184, recipe.content_hash, 1,
    { nowMs: START, laneID: 2 }).errorMsg, "INVALID_JOB_LANE");
  assert.equal(production.setLaneAccessPolicy(f.session, FACILITY, 2,
    { mode: "public" }).errorMsg, "INVALID_JOB_LANE");
});

test("per-type lane counts override the global fallback without bypassing single-lane facilities", t => {
  const previous = config.frontierSmartIndustryJobLaneCountByTypeID;
  t.after(() => { config.frontierSmartIndustryJobLaneCountByTypeID = previous; });
  config.frontierSmartIndustryJobLaneCountByTypeID = {
    87119: 2,
    87161: 9,
  };
  assert.equal(production.configuredLaneCountForType(87119), 2);
  assert.equal(production.getFacilityLaneCount({ typeID: 87119 }), 2);
  assert.equal(production.configuredLaneCountForType(88063), production.configuredLaneCount(),
    "an unconfigured compatible type falls back to the global count");
  assert.equal(production.getFacilityLaneCount({ typeID: 87161 }), 1,
    "portable facilities remain hard-capped at lane 1");
});

test("per-type lane config validates compatible type IDs and bounded integer counts", () => {
  const definition = config.getConfigDefinitions().find(entry =>
    entry.key === "frontierSmartIndustryJobLaneCountByTypeID");
  assert.ok(definition);
  assert.deepEqual(definition.validateValue({ 87119: 2, 88063: 8 }), {
    87119: 2,
    88063: 8,
  });
  assert.throws(() => definition.validateValue({ 87119: 0 }),
    /must be an integer from 1 through 16/);
  assert.throws(() => definition.validateValue({ 34: 2 }),
    /is not a compatible Smart Industry facility/);
});

test("owners configure each lane access independently and authorized characters can use only that lane", t => {
  const f = fixture(t, 3);
  f.prepareLane(2, 1);
  ok(production.setLaneAccessPolicy(f.session, FACILITY, 2, new Map<string, any>([
    ["mode", "allowlist"],
    ["character_ids", { type: "list", items: [GUEST] }],
  ])));
  ok(production.setLaneAccessPolicy(f.session, FACILITY, 3, { mode: "public" }));
  const latest = itemStore.findItemById(FACILITY);
  const guestSession = { characterID: GUEST, solarsystemid2: SYSTEM, shipid: GUEST_SHIP,
    sendNotification() {} };
  assert.equal(production.canUseLane(latest, guestSession, 1), false);
  assert.equal(production.canUseLane(latest, guestSession, 2), true);
  assert.equal(production.canUseLane(latest, guestSession, 3), true);
  assert.equal(production.getLaneAccessPolicy(latest, 2).mode, "allowlist");
  assert.deepEqual(production.getLaneAccessPolicy(latest, 2).characterIDs, [GUEST]);

  const denied = production.startProduction(guestSession, FACILITY, 1026, RECIPE.content_hash, 1,
    { nowMs: START, laneID: 1 });
  assert.equal(denied.errorMsg, "JOB_LANE_ACCESS_DENIED");
  ok(production.startProduction(guestSession, FACILITY, 1026, RECIPE.content_hash, 1,
    { nowMs: START, laneID: 2 }));
  assert.equal(production.getProduction(itemStore.findItemById(FACILITY), 2).state, "RUNNING");
  ok(inventory.loadBlueprint(f.session, FACILITY, 1027, { laneID: 3 }));
  assert.equal(blueprints.getSelectedBlueprint(itemStore.findItemById(FACILITY), 3).blueprint_id,
    1027, "another lane may select its own recipe while lane 2 is running");

  const unavailableLane = production.configuredLaneCount() + 1;
  assert.equal(production.startProduction(f.session, FACILITY, 1026, RECIPE.content_hash, 1,
    { nowMs: START, laneID: unavailableLane }).errorMsg, "INVALID_JOB_LANE");
});

test("a paid run on a non-legacy lane blocks Smart Assembly removal with empty escrow", t => {
  const f = fixture(t, 0);
  f.prepareLane(2, 1);
  ok(production.startProduction(f.session, FACILITY, 1026, RECIPE.content_hash, 1,
    { nowMs: START, laneID: 2 }));
  assert.deepEqual(f.items(), { inputs: {}, outputs: {} });
  ok(itemStore.updateInventoryItem(FACILITY, item => {
    const info = JSON.parse(item.customInfo);
    info.evejsFrontierConstruction.assemblyStatus = 1;
    return { ...item, customInfo: JSON.stringify(info) };
  }));
  const { MAX_ACCOUNT_ROLE } = require("../src/services/account/accountRoleProfiles");
  const { adminRemoveAssembly } = require("../src/services/frontier/deploymentRuntime");
  const result = adminRemoveAssembly({ ...f.session, accountRole: MAX_ACCOUNT_ROLE }, FACILITY);
  assert.equal(result.success, false);
  assert.equal(result.errorMsg, "ASSEMBLY_OCCUPIED");
  assert.equal(production.getProduction(itemStore.findItemById(FACILITY), 2).state, "RUNNING");
});

test("a paid Chemistry lane awaiting withdrawal blocks owner and admin dismantling", t => {
  const f = fixture(t, 0);
  ok(itemStore.updateInventoryItem(FACILITY, item => {
    const info = JSON.parse(item.customInfo);
    info.evejsFrontierConstruction.assemblyStatus = 1;
    return { ...item, customInfo: JSON.stringify(info) };
  }));
  const chemistry = require("../src/services/frontier/digitalChemistry3712181Runtime");
  t.mock.method(chemistry, "getActiveDigitalChemistryJobForFacility", item => {
    assert.equal(item.itemID, FACILITY);
    return { laneID: 2, jobID: 42, state: 3 };
  });
  const { MAX_ACCOUNT_ROLE } = require("../src/services/account/accountRoleProfiles");
  const { adminRemoveAssembly, dismantleAssembly } = require("../src/services/frontier/deploymentRuntime");
  assert.equal(dismantleAssembly(f.session, FACILITY).errorMsg, "ASSEMBLY_OCCUPIED");
  assert.equal(adminRemoveAssembly({ ...f.session, accountRole: MAX_ACCOUNT_ROLE }, FACILITY).errorMsg, "ASSEMBLY_OCCUPIED");
  assert.ok(itemStore.findItemById(FACILITY));
});

test("the dApp start endpoint commits real escrow, notifies the game and tracks background production", async t => {
  const f = fixture(t);
  const { createSmartIndustryApi } = require("../src/_secondary/express/smartIndustryEndpoints");
  const { createIndustryProductionWorker } = require("../src/services/frontier/industryProductionWorker");
  const { publishIndustryProductionResult } = require("../src/services/frontier/industryNotifications");
  const notices = [];
  const inventoryChanges = [];
  const publish = (result, session) => publishIndustryProductionResult(result, session, {
    sessionRegistry: { getSessions: () => [f.session] }, itemStore, runtime: inventory,
    emitItemsChangedForSession: (...args) => inventoryChanges.push(args),
    publishGatewayNotice: (...args) => notices.push(args),
  });
  let nowMs = START;
  const worker = createIndustryProductionWorker({ now: () => nowMs, publishResult: publish });
  t.after(() => worker.stop());
  const api = createSmartIndustryApi({
    auth: { authenticate: () => ({ success: true, data: { characterID: OWNER, walletAddress: "0x1", session: f.session } }) },
    startProduction: (session, id, blueprintID, hash, runs) => production.startProduction(session, id, blueprintID, hash, runs, { nowMs }),
    settleProduction: worker.settle, trackProduction: worker.track, publishProduction: publish,
    readChain: async request => ({ ...request, status: "disabled" }),
    flushChain: async request => ({ ...request, status: "pending" }),
  });
  const initial = ok(await api.status("token", String(FACILITY)));
  assert.equal(initial.blueprintHash, RECIPE.content_hash);
  const body = { blueprintID: initial.facility.snapshot.blueprint_id, blueprintHash: initial.blueprintHash,
    runs: "2", expectedJobID: null };
  f.access.distance = 6000;
  const untouched = f.snapshot();
  assert.equal((await api.start("token", String(FACILITY), body)).errorMsg, "FACILITY_OUT_OF_RANGE");
  assert.deepEqual(f.snapshot(), untouched);
  f.access.distance = 100;
  const started = ok(await api.start("token", String(FACILITY), body));
  assert.equal(started.gameCommitted, true);
  assert.equal(started.startedJobID, "1");
  assert.equal(started.production.state, "RUNNING");
  assert.equal(started.production.requested_runs, "2");
  assert.deepEqual(f.items(), { inputs: { 77803: 90, 83894: 2 }, outputs: {} });
  assert.ok(inventoryChanges.length >= 2);
  assert.ok(inventoryChanges.every(change => change[0] === f.session));
  assert.deepEqual(notices.map(notice => notice[0]), [
    "eve_public.industry.api.InputItemsChangeNotice", "eve_public.industry.api.ProductionStartedNotice",
  ]);
  assert.ok(notices.every(notice => notice[2].character === OWNER));
  const committed = f.snapshot();
  assert.equal((await api.start("token", String(FACILITY), body)).errorMsg, "PRODUCTION_CHANGED");
  assert.deepEqual(f.snapshot(), committed);
  // The endpoint tracked the facility: no RPC or worker startup scan is needed.
  nowMs = START + 6000;
  worker.tick();
  assert.equal(f.state().state, "STOPPED");
  assert.equal(f.state().completedRuns, 2);
  assert.deepEqual(f.items(), { inputs: { 77803: 45, 83894: 1 }, outputs: { 83895: 2 } });
  assert.ok(notices.some(notice => notice[0] === "eve_public.industry.api.ProductionStoppedNotice"));
  assert.equal((await api.start("token", String(FACILITY), body)).errorMsg, "PRODUCTION_CHANGED");
});

async function verifyLegacyIndustryRecovery(t, facilityTypeID, blueprintID) {
  const previous = {
    clientCompatibilityProfile: config.clientCompatibilityProfile, clientBuild: config.clientBuild,
    frontierLocalShipyardEnabled: config.frontierLocalShipyardEnabled,
  };
  Object.assign(config, { clientCompatibilityProfile: "frontier", clientBuild: 3502403,
    frontierLocalShipyardEnabled: true });
  t.after(() => { Object.assign(config, previous); });

  const blueprint = blueprints.getBlueprintForFacility(facilityTypeID, blueprintID);
  const f = fixture(t, 0);
  const seeded = f.snapshot();
  const facility = seeded[FACILITY];
  facility.typeID = facilityTypeID;
  facility.categoryID = 22;
  const info = JSON.parse(facility.customInfo);
  info.evejsFrontierConstruction.assemblyTypeID = facilityTypeID;
  info.evejsFrontierIndustry.blueprintID = blueprintID;
  facility.customInfo = JSON.stringify(info);
  const inputs: Record<string, number> = {};
  const outputs: Record<string, number> = {};
  for (const [index, slot] of Object.values<any>(blueprint.inputs).entries()) {
    const itemID = 5000000011 + index;
    inputs[slot.type_id] = slot.quantity_per_run;
    seeded[itemID] = row(itemID, slot.type_id, FACILITY, inventory.INDUSTRY_INPUT_FLAG, slot.quantity_per_run * 2);
  }
  for (const slot of Object.values<any>(blueprint.outputs)) outputs[slot.type_id] = slot.quantity_per_run;
  assert.equal(itemStore._writeItemsForTest(seeded), true);
  ok(production.startProduction(f.session, FACILITY, blueprintID, blueprint.content_hash, null, { nowMs: START }));
  assert.deepEqual(f.items(), { inputs, outputs: {} });

  config.clientBuild = 3712181;
  const { createSmartIndustryApi } = require("../src/_secondary/express/smartIndustryEndpoints");
  const api = createSmartIndustryApi({
    auth: { authenticate: () => ({ success: true, data: { characterID: OWNER, walletAddress: "0x1", session: f.session } }) },
    readChain: async request => ({ ...request, status: "disabled" }),
    settleProduction: () => f.tick(START + 2 * blueprint.run_time * 1000),
  });
  const active = ok(await api.status("token", String(FACILITY)));
  assert.equal(active.blueprintHash, blueprint.content_hash);
  assert.equal(active.production.state, "RUNNING");
  assert.deepEqual(ok(await api.blueprints("token", String(FACILITY))).blueprints, []);
  assert.ok(blueprints.getBlueprintForFacility(91978, 1475), "Nursery still admits its historical blueprint");
  assert.ok(blueprints.getBlueprintForFacility(87119, 1026), "Mini Printer still admits its historical blueprint");
  assert.equal(blueprints.getBlueprintForFacility(facilityTypeID, blueprintID), null);
  assert.deepEqual(blueprints.getStoredBlueprintForFacility(facilityTypeID, blueprintID), blueprint);

  ok(f.tick(START + 2 * blueprint.run_time * 1000));
  assert.equal(f.state().completedRuns, 1);
  assert.equal(f.state().state, "STOPPED");
  assert.equal(ok(await api.status("token", String(FACILITY))).production.state, "STOPPED");
  assert.deepEqual(f.items(), { inputs, outputs });
  const settled = f.snapshot();
  assert.equal(production.previewProduction(f.session, FACILITY, blueprintID, blueprint.content_hash, 1).errorMsg,
    "BLUEPRINT_NOT_LOADED");
  assert.equal(inventory.loadBlueprint(f.session, FACILITY, blueprintID).errorMsg, "BLUEPRINT_NOT_FOUND");
  assert.equal((await inventory.depositInputItems(f.session, FACILITY, { 5000000011: 1 })).errorMsg, "BLUEPRINT_NOT_LOADED");
  const restart = await api.start("token", String(FACILITY), {
    blueprintID: String(blueprintID), blueprintHash: blueprint.content_hash,
    runs: "1", expectedJobID: active.production.job_id,
  });
  assert.equal(restart.errorMsg, "BLUEPRINT_NOT_LOADED");
  assert.deepEqual(f.snapshot(), settled);

  const storage = require("../src/services/frontier/smartStorageUnitRuntime");
  t.mock.method(storage, "getShipCargoCapacity", () => 1_000_000);
  const findItem = itemStore.findItemById;
  t.mock.method(itemStore, "findItemById", itemID => {
    const item = findItem(itemID);
    return Number(itemID) === SHIP && item ? { ...item, categoryID: 6 } : item;
  });
  const cargo = itemStore.ITEM_FLAGS.CARGO_HOLD;
  ok(await inventory.withdrawItems(f.session, FACILITY, inputs, SHIP, cargo, "inputs"));
  ok(await inventory.withdrawItems(f.session, FACILITY, outputs, SHIP, cargo, "outputs"));
  assert.deepEqual(f.items(), { inputs: {}, outputs: {} });
  const recovered = itemStore.listContainerItems(OWNER, SHIP, cargo);
  assert.deepEqual(Object.fromEntries(recovered.map(item => [item.typeID, item.stacksize])), { ...inputs, ...outputs });
}

test("3712181 Assembler finishes its paid Industry run and preserves escrow after the Chemistry cutover", t =>
  verifyLegacyIndustryRecovery(t, 88068, 1011));

test("3712181 Heavy Berth finishes its paid Industry run and preserves escrow after the Chemistry cutover", t =>
  verifyLegacyIndustryRecovery(t, 88071, 1233));

test("a delayed tick and a freshly loaded runtime recover multiple runs from persisted deadlines", t => {
  const f = fixture(t);
  ok(f.start());
  const modulePath = require.resolve("../src/services/frontier/industryProduction");
  delete require.cache[modulePath];
  const recovered = require(modulePath);
  ok(recovered.advanceProduction(FACILITY, { nowMs: START + 12000 }));
  assert.equal(f.state().completedRuns, 3);
  assert.equal(f.state().state, "STOPPED");
  assert.deepEqual(f.items(), { inputs: {}, outputs: { 83895: 3 } });
  ok(recovered.advanceProduction(FACILITY, { nowMs: START + 12000 }));
  assert.deepEqual(f.items().outputs, { 83895: 3 });
});

test("the background worker resumes a real persisted job and completes it without another client RPC", t => {
  const f = fixture(t);
  ok(f.start());
  const { createIndustryProductionWorker } = require("../src/services/frontier/industryProductionWorker");
  let nowMs = START;
  let callback;
  const worker = createIndustryProductionWorker({ now: () => nowMs,
    setInterval: tick => { callback = tick; return { unref() {} }; },
    clearInterval() {}, publishResult() {} });
  t.after(() => worker.stop());
  worker.start();
  for (const offset of [3000, 6000, 9000]) {
    nowMs = START + offset;
    callback();
  }
  assert.equal(f.state().state, "STOPPED");
  assert.equal(f.state().completedRuns, 3);
  assert.deepEqual(f.items(), { inputs: {}, outputs: { 83895: 3 } });
});

test("discontinue finishes the paid run and leaves later-run materials untouched", t => {
  const f = fixture(t);
  ok(f.start());
  ok(f.stop());
  assert.equal(f.state().state, "DISCONTINUING");
  assert.deepEqual(f.items().outputs, {});
  ok(f.tick(START + 30000));
  assert.equal(f.state().state, "STOPPED");
  assert.equal(f.state().completedRuns, 1);
  assert.deepEqual(f.items(), { inputs: { 77803: 90, 83894: 2 }, outputs: { 83895: 1 } });
});

test("continuous production stops on missing inputs; finite run count never overproduces", t => {
  const f = fixture(t, 2);
  ok(f.start(null));
  ok(f.tick(START + 15000));
  assert.equal(f.state().requestedRuns, null);
  assert.equal(f.state().completedRuns, 2);
  assert.equal(f.state().state, "STOPPED");
  assert.deepEqual(f.items(), { inputs: {}, outputs: { 83895: 2 } });
});

test("output capacity stops the next run before consuming its inputs", t => {
  const f = fixture(t, 3, RECIPE.outputs[83895].max_storable_quantity - 1);
  ok(f.start());
  ok(f.tick(START + 10000));
  assert.equal(f.state().completedRuns, 1);
  assert.equal(f.state().state, "STOPPED");
  assert.deepEqual(f.items(), { inputs: { 77803: 90, 83894: 2 },
    outputs: { 83895: RECIPE.outputs[83895].max_storable_quantity } });
});

test("rejected starts and duplicate starts preserve inventory and the existing job", t => {
  const f = fixture(t);
  const before = f.snapshot();
  for (const runs of [0, -1, 1.5, NaN, Infinity, true, {}, Number.MAX_SAFE_INTEGER + 1]) {
    assert.equal(f.start(runs).success, false, String(runs));
    assert.deepEqual(f.snapshot(), before);
  }
  assert.equal(production.startProduction(f.session, FACILITY, 1026, "incorrect", 1, { nowMs: START }).success, false);
  f.session.characterID++;
  assert.equal(f.start().success, false);
  f.session.characterID--;
  f.access.distance = 6000;
  assert.equal(f.start().success, false);
  f.access.distance = 100;
  assert.deepEqual(f.snapshot(), before);
  ok(f.start());
  const running = f.snapshot();
  assert.equal(f.start().success, false);
  assert.deepEqual(f.snapshot(), running);
  assert.equal(inventory.loadBlueprint(f.session, FACILITY, 1027).success, false);
});

test("input shortage rejects without consuming any input", t => {
  const f = fixture(t, 0);
  const empty = f.snapshot();
  assert.equal(f.start().success, false);
  assert.deepEqual(f.snapshot(), empty);
});

test("initially full output rejects without consuming any input", t => {
  const f = fixture(t, 3, RECIPE.outputs[83895].max_storable_quantity);
  const full = f.snapshot();
  assert.equal(f.start().success, false);
  assert.deepEqual(f.snapshot(), full);
});

test("one run consumes split input stacks exactly and stops despite surplus materials", t => {
  const f = fixture(t, 3);
  const items = f.snapshot();
  items[5000000011].quantity = items[5000000011].stacksize = 20;
  items[5990000021] = row(5990000021, 77803, FACILITY, 20000, 115);
  assert.equal(itemStore._writeItemsForTest(items), true);
  ok(f.start(1));
  assert.equal(itemStore.findItemById(5000000011), null);
  assert.equal(itemStore.findItemById(5990000021).stacksize, 90);
  ok(f.tick(START + 3000));
  assert.equal(f.state().completedRuns, 1);
  assert.equal(f.state().state, "STOPPED");
  assert.deepEqual(f.items(), { inputs: { 77803: 90, 83894: 2 }, outputs: { 83895: 1 } });
  ok(f.start(1, START + 4000));
  assert.equal(f.state().jobID, 2);
  ok(f.tick(START + 7000));
  assert.deepEqual(f.items(), { inputs: { 77803: 45, 83894: 1 }, outputs: { 83895: 2 } });
});

test("a changed authored recipe completes the original paid products and stops", t => {
  const f = fixture(t);
  ok(f.start());
  const changed = structuredClone(RECIPE);
  changed.outputs[83895].quantity_per_run = 2;
  changed.content_hash = blueprints.getBlueprintContentHash(changed);
  t.mock.method(blueprints, "getSelectedBlueprint", () => changed);
  ok(f.tick(START + 3000));
  assert.equal(f.state().state, "STOPPED");
  assert.equal(f.state().stopReason, "BLUEPRINT_CHANGED");
  assert.deepEqual(f.items(), { inputs: { 77803: 90, 83894: 2 }, outputs: { 83895: 1 } });
});

test("corrupt active progress cannot produce an extra run or change its blueprint", t => {
  const f = fixture(t);
  ok(f.start(1));
  ok(itemStore.updateInventoryItem(FACILITY, item => {
    const info = JSON.parse(item.customInfo);
    info.evejsFrontierIndustry.production.completedRuns = 1;
    return { ...item, customInfo: JSON.stringify(info) };
  }));
  const corrupt = f.snapshot();
  assert.equal(f.tick(START + 3000).success, false);
  assert.equal(inventory.loadBlueprint(f.session, FACILITY, 1027).success, false);
  assert.deepEqual(f.snapshot(), corrupt);
});

test("chain snapshots reflect consumption, production progress, discontinuation, and finished items", t => {
  const f = fixture(t);
  const { buildSuiIndustrySnapshot } = require("../src/services/frontier/suiIndustrySnapshot");
  const snapshot = () => {
    const result = buildSuiIndustrySnapshot(f.snapshot());
    assert.deepEqual(result.errors, []);
    return result.facilities[0];
  };
  assert.equal(snapshot().production, null);
  ok(f.start());
  assert.deepEqual(snapshot().production, { job_id: "1", state: "RUNNING", requested_runs: "3",
    completed_runs: "0", run_started_at_ms: String(START), run_end_at_ms: String(START + 3000), stop_reason: null });
  assert.deepEqual(snapshot().snapshot.inputs, [{ type_id: "77803", quantity: "90" }, { type_id: "83894", quantity: "2" }]);
  ok(f.tick(START + 3000));
  assert.equal(snapshot().production.completed_runs, "1");
  assert.deepEqual(snapshot().snapshot.outputs, [{ type_id: "83895", quantity: "1" }]);
  ok(f.stop(START + 4000));
  assert.equal(snapshot().production.state, "DISCONTINUING");
  ok(f.tick(START + 6000));
  assert.equal(snapshot().production.state, "STOPPED");
  assert.equal(snapshot().production.completed_runs, "2");
  assert.equal(snapshot().production.stop_reason, "DISCONTINUED");
  assert.deepEqual(snapshot().snapshot.outputs, [{ type_id: "83895", quantity: "2" }]);
});

test("offline facilities reject starts and stop after an already paid run", t => {
  const f = fixture(t);
  const status = value => ok(itemStore.updateInventoryItem(FACILITY, item => {
    const info = JSON.parse(item.customInfo); info.evejsFrontierConstruction.assemblyStatus = value;
    return { ...item, customInfo: JSON.stringify(info) };
  }));
  status(1);
  const offline = f.snapshot();
  assert.equal(f.start().success, false);
  assert.deepEqual(f.snapshot(), offline);
  status(2);
  ok(f.start());
  status(1);
  ok(f.tick(START + 12000));
  assert.equal(f.state().state, "STOPPED");
  assert.equal(f.state().completedRuns, 1);
  assert.deepEqual(f.items(), { inputs: { 77803: 90, 83894: 2 }, outputs: { 83895: 1 } });
});

test("an offline facility with an unfinished paid run cannot be removed even when escrow is empty", t => {
  const f = fixture(t, 1);
  ok(f.start(1));
  assert.deepEqual(f.items(), { inputs: {}, outputs: {} });
  ok(itemStore.updateInventoryItem(FACILITY, item => {
    const info = JSON.parse(item.customInfo); info.evejsFrontierConstruction.assemblyStatus = 1;
    return { ...item, customInfo: JSON.stringify(info) };
  }));
  const { MAX_ACCOUNT_ROLE } = require("../src/services/account/accountRoleProfiles");
  const { adminRemoveAssembly } = require("../src/services/frontier/deploymentRuntime");
  const before = f.snapshot();
  const result = adminRemoveAssembly({ ...f.session, accountRole: MAX_ACCOUNT_ROLE }, FACILITY);
  assert.equal(result.success, false);
  assert.equal(result.errorMsg, "ASSEMBLY_OCCUPIED");
  assert.deepEqual(f.snapshot(), before);
});

test("a failed item-table write rolls back consumption and completion and can retry once", t => {
  const f = fixture(t);
  const original = database.write;
  const fail = () => t.mock.method(database, "write", (table, ...args) => table === "items"
    ? { success: false, errorMsg: "TEST_WRITE_FAILURE" } : original(table, ...args));
  const before = f.snapshot();
  let mock = fail();
  assert.equal(f.start().success, false);
  assert.deepEqual(f.snapshot(), before);
  mock.mock.restore();
  ok(f.start());
  const running = f.snapshot();
  mock = fail();
  assert.equal(f.tick(START + 3000).success, false);
  assert.deepEqual(f.snapshot(), running);
  mock.mock.restore();
  ok(f.tick(START + 3000));
  assert.deepEqual(f.items(), { inputs: { 77803: 45, 83894: 1 }, outputs: { 83895: 1 } });
});
