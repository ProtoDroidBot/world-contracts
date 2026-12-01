"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const BUILD = 3767371;
const SYSTEM = 30000004;
const OWNER = 140976731;
const SHIP = 299976731;
const BERTH = SHIP + 1;
const MINI_BERTH = SHIP + 2;
const FOREIGN_STACK = SHIP + 3;
const UNRELATED_STACK = SHIP + 4;
const FILLER = SHIP + 5;
const RECIPE = 10098323;
const RASP = 98323;
const START = 1_700_000_000_000;
const DURATION_MS = 1_800_000;
const COST = { 98176: 12, 98210: 240, 98214: 1200, 98376: 40, 98381: 4 };
const INPUT_TYPES = Object.keys(COST).map(Number);
const MATERIAL_IDS = INPUT_TYPES.map((_type, index) => SHIP + 10 + index);
const VARIANT_PROPERTIES = { 140: 9.9, 141: 11.970162, 142: 249.75 };
const PHASE = process.env.EVEJS_TEST_RASP_BERTH_PHASE;

function checked(result) {
  assert.equal(result.success, true, result.errorMsg);
  return result.data;
}

function checkSeed() {
  assert.equal(process.env.EVEJS_TEST_STORE_ISOLATED, "1");
  const attestation = JSON.parse(fs.readFileSync(process.env.EVEJS_TEST_STORE_ATTESTATION, "utf8"));
  assert.equal(path.resolve(process.env.EVEJS_GAMESTORE_DATA_DIR), path.resolve(attestation.dataDir));
  const seed = JSON.parse(fs.readFileSync(path.join(attestation.baselineRoot, "manifest.json"), "utf8"));
  assert.equal(seed.build, BUILD);
}

function loadFixture(t, clock, optIn) {
  checkSeed();
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: clock });
  const config = require("../src/config");
  assert.equal(config.clientBuild, BUILD);
  assert.equal(config.clientCompatibilityProfile, "frontier");
  config.frontierLocalShipyardEnabled = optIn;
  config.frontierSmartIndustryJobLaneCount = 2;

  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const space = require("../src/space/runtime");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
  const InvBroker = require("../src/services/inventory/invBrokerService");
  const { unwrapMarshalValue, buildDict, buildList } = require("../src/services/_shared/serviceHelpers");
  const { CARGO_HOLD, HANGAR } = inventory.ITEM_FLAGS;
  assert.equal(inventory.getItemMetadata(RASP).published, true);

  const entities = new Map([SHIP, BERTH, MINI_BERTH].map((itemID, index) => [
    itemID, { itemID, position: { x: index * 100, y: 0, z: 0 } },
  ]));
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  t.mock.method(space, "getSceneForSession", () => ({
    getCommandTimeEntitySurfaceDistance: (first, second) => Math.abs(first.position.x - second.position.x),
  }));

  const notices: string[] = [];
  const session = {
    characterID: OWNER, charid: OWNER, shipid: SHIP, solarsystemid: SYSTEM, solarsystemid2: SYSTEM,
    _space: { shipID: SHIP, systemID: SYSTEM },
    compatibilityProfile: "frontier", clientBuild: BUILD,
    sendNotification(name) { notices.push(name); },
  };
  function seed(itemID, typeID, fields: Record<string, unknown> = {}) {
    const item = inventory.buildInventoryItem({
      itemID, typeID, ownerID: OWNER, locationID: SYSTEM, flagID: 0, singleton: 1, ...fields,
    });
    checked(database.write("items", `/${itemID}`, item));
  }
  function initialize() {
    for (const table of ["characters", "items"]) assert.equal(database.ensureTable(table), true);
    checked(database.write("characters", `/${OWNER}`, {
      characterID: OWNER, accountId: 1, shipID: SHIP, solarSystemID: SYSTEM,
    }));
    seed(SHIP, 82430);
    for (const [itemID, typeID] of [[BERTH, 88070], [MINI_BERTH, 88069]]) {
      seed(itemID, typeID, { customInfo: deployment._testing.writeConstructionState(null, {
        assemblyTypeID: typeID, assemblyStatus: deployment.ASSEMBLY_STATUS_ONLINE,
        ownerID: OWNER, solarSystemID: SYSTEM, completedAtMs: START,
      }) });
    }
    for (const [index, typeID] of INPUT_TYPES.entries()) {
      const quantity = COST[typeID] * 2;
      seed(MATERIAL_IDS[index], typeID, {
        locationID: SHIP, flagID: CARGO_HOLD, singleton: 0, quantity,
        ...(typeID === 98381 ? { singleton: 1, chemistryVariant: { quantity, properties: VARIANT_PROPERTIES } } : {}),
      });
    }
    seed(FOREIGN_STACK, 98176, { ownerID: OWNER + 1, locationID: SHIP, flagID: CARGO_HOLD,
      singleton: 0, quantity: 12 });
    seed(UNRELATED_STACK, 82430, { locationID: SHIP, flagID: CARGO_HOLD, singleton: 0, quantity: 1 });
    checked(database.flushAllSync());
    inventory.resetInventoryStoreForTests();
  }
  function inputArgs(ids = MATERIAL_IDS) {
    return buildDict(ids.map((id, index) => [index, buildList([id])]));
  }
  function persistedJob() {
    return checked(database.read("digitalChemistryState", `/3767371:facility:${BERTH}`));
  }
  function assertOccupied() {
    assert.deepEqual(deployment.dismantleAssembly(session, BERTH, { requireUnderConstruction: true }),
      { success: false, errorMsg: "ASSEMBLY_OCCUPIED" });
  }
  function assertRemainders(multiplier) {
    for (const [index, typeID] of INPUT_TYPES.entries()) {
      const item = inventory.findItemById(MATERIAL_IDS[index]);
      assert.equal(item.typeID, typeID);
      assert.equal(item.chemistryVariant?.quantity ?? item.stacksize, COST[typeID] * multiplier);
      if (typeID === 98381) assert.deepEqual(item.chemistryVariant?.properties, VARIANT_PROPERTIES);
      else assert.equal(item.singleton, 0);
    }
  }
  function variantDetails(ids) {
    return unwrapMarshalValue(new InvBroker().Handle_GetVariantDetails([buildList(ids)], session));
  }
  return {
    database, inventory, deployment, initialize, session, config, inputArgs, persistedJob, assertOccupied,
    assertRemainders, variantDetails, DigitalChemistryService, notices, read: unwrapMarshalValue, CARGO_HOLD, HANGAR,
  };
}

if (PHASE === "start") {
  test("native Berth RPC starts a durable 3767371 RASP job", async t => {
    const f = loadFixture(t, START, true);
    f.initialize();
    const DeploymentMgr = require("../src/services/frontier/deploymentMgrService");
    const deploymentMgr = new DeploymentMgr();
    const buildCatalog = () => f.read(deploymentMgr.Handle_get_local_smart_assembly_build_catalog([], f.session));
    const berthBuild = {
      type_id: 88070, construction_site_type_id: 91706,
      construction_cost: { 89088: 1, 89089: 20 }, build_enabled: true,
    };
    const readBerthBuild = () => buildCatalog().find(row => row.type_id === 88070);
    assert.deepEqual(readBerthBuild(), berthBuild);
    const berthDefinition = f.deployment.getBuildDefinition(88070);
    assert.equal(berthDefinition.createOnChain, true);
    assert.equal(berthDefinition.durationSeconds, 1440);
    assert.equal(deploymentMgr.Handle_get_local_smart_assembly_build_catalog([], {}), null);
    const originalClaimsPolicy = f.config.frontierClaimsPolicy;
    f.config.frontierClaimsPolicy = { buildingPackRequirements: { 88070: 11 } };
    assert.deepEqual(readBerthBuild(), { ...berthBuild, build_enabled: false });
    f.config.frontierClaimsPolicy = { buildingPackRequirements: { 88070: 11 }, packEntitlements: { [OWNER]: [11] } };
    assert.deepEqual(readBerthBuild(), berthBuild);
    f.config.frontierClaimsPolicy = originalClaimsPolicy;
    f.config.frontierLocalShipyardEnabled = false;
    assert.deepEqual(readBerthBuild(), berthBuild);
    f.config.frontierLocalShipyardEnabled = true;

    const service = new f.DigitalChemistryService();
    const args = [BERTH, RECIPE, f.inputArgs(), 1];
    assert.ok(f.read(service.Handle_list_recipes([BERTH], f.session)).some(row =>
      row.recipe_id === RECIPE && row.name === "RASP"));
    assert.ok(f.read(service.Handle_list_recipes([MINI_BERTH], f.session)).some(row =>
      row.recipe_id === 10084216));
    assert.equal(service.Handle_get_facility_job([BERTH, 2], f.session), null);
    await assert.rejects(async () => service.Handle_get_facility_job([BERTH, 3], f.session), /InvalidJobLane/);
    await assert.rejects(async () => service.Handle_preview([BERTH, 12, f.inputArgs(), 1], f.session), /RecipeNot/);
    await assert.rejects(async () => service.Handle_start([BERTH, RECIPE, f.inputArgs(), 2], f.session), /MultiplierOutOfRange/);
    await assert.rejects(async () => service.Handle_start([BERTH, RECIPE,
      f.inputArgs([FOREIGN_STACK, ...MATERIAL_IDS.slice(1)]), 1], f.session), /AccessDenied/);
    assert.equal(service.Handle_get_facility_job([BERTH], f.session), null);
    f.assertRemainders(2);

    const preview = f.read(service.Handle_preview(args, f.session));
    assert.equal(preview.max_multiplier, 1);
    assert.deepEqual(Object.fromEntries(Object.values<any>(preview.inputs).map(slot => [slot.type_id, slot.consumed])), COST);
    assert.deepEqual(preview.outputs[0], { type_id: RASP, properties: {}, quantity: 1, yield: 1 });
    const before = f.variantDetails([...MATERIAL_IDS, FOREIGN_STACK, UNRELATED_STACK, MATERIAL_IDS[0]]);
    assert.deepEqual(Object.keys(before).map(Number), MATERIAL_IDS);
    assert.equal(before[MATERIAL_IDS[0]].properties[142], 3376);
    const variantID = MATERIAL_IDS[INPUT_TYPES.indexOf(98381)];
    assert.deepEqual(before[variantID].properties, VARIANT_PROPERTIES);
    assert.equal(before[variantID].quantity_kind, "discrete");

    const job = f.read(await service.Handle_start(args, f.session));
    assert.equal(job.state, 1);
    assert.equal(job.recipe_id, RECIPE);
    assert.equal(job.run_seconds, 1800);
    assert.equal(job.end_time - job.start_time, BigInt(DURATION_MS) * 10_000n);
    assert.equal(checked(f.database.read("digitalChemistryState", "/3767371:sequence")).nextID, job.recipe_job_id + 1);
    assert.equal(f.database.read("digitalChemistryState", `/3712181:facility:${BERTH}`).success, false);
    await assert.rejects(async () => service.Handle_start(args, f.session), /FacilityBusy/);
    f.assertRemainders(1);
    const remaining = f.variantDetails(MATERIAL_IDS);
    for (const [index, typeID] of INPUT_TYPES.entries()) {
      const id = MATERIAL_IDS[index];
      assert.equal(remaining[id].quantity, COST[typeID]);
      assert.equal(remaining[id].variant_id, before[id].variant_id);
    }
    f.assertOccupied();
    assert.equal(f.persistedJob().recipe_job_id, job.recipe_job_id);
    const stopping = f.read(service.Handle_discontinue([BERTH], f.session));
    assert.equal(stopping.state, 2);
    assert.equal(stopping.runs_produced, 1);
    assert.equal(stopping.end_time, job.end_time);
    checked(f.database.flushAllSync());
    f.database._closeSqliteForTests();
  });
} else if (PHASE === "restart") {
  test("a fresh process recovers the paid 3767371 RASP job and delivers it once", async t => {
    const f = loadFixture(t, START + 1_000, false);
    const job = f.persistedJob();
    f.assertRemainders(1);
    const service = new f.DigitalChemistryService();
    const destination = [BERTH, SHIP, f.CARGO_HOLD];
    assert.equal(f.read(service.Handle_get_facility_job([BERTH], f.session)).recipe_job_id, job.recipe_job_id);
    assert.deepEqual(f.read(service.Handle_list_recipes([BERTH], f.session)), [{ recipe_id: RECIPE, name: "RASP" }]);
    const [lane] = f.read(service.Handle_get_job_lanes([BERTH], f.session));
    assert.deepEqual([lane.lane_id, lane.enabled, lane.occupied, lane.job.recipe_job_id], [1, false, true, job.recipe_job_id]);
    await assert.rejects(async () => service.Handle_start([BERTH, RECIPE, f.inputArgs(), 1], f.session), /FacilityOffline/);
    await assert.rejects(async () => service.Handle_complete(destination, f.session), /TimerNotReached/);
    f.assertOccupied();
    assert.equal(job.state, 2);
    assert.equal(job.runs_produced, 1);
    t.mock.timers.tick(DURATION_MS - 1_000);
    assert.equal(f.persistedJob().state, 3);
    f.assertOccupied();

    await assert.rejects(async () => service.Handle_complete([BERTH, SHIP, f.HANGAR], f.session), /DestinationRefused/);
    const full = f.inventory.buildInventoryItem({ itemID: FILLER, typeID: 34, ownerID: OWNER,
      locationID: SHIP, flagID: f.CARGO_HOLD, singleton: 0, quantity: 2_000_000 });
    checked(f.database.write("items", `/${FILLER}`, full));
    f.inventory.resetInventoryStoreForTests();
    await assert.rejects(async () => service.Handle_complete(destination, f.session), /DestinationFull/);
    assert.equal(f.persistedJob().state, 3);
    assert.equal(f.inventory.listContainerItems(OWNER, SHIP, f.CARGO_HOLD).filter(item => item.typeID === RASP).length, 0);
    checked(f.inventory.removeInventoryItem(FILLER));
    const completed = f.read(await service.Handle_complete(destination, f.session));
    assert.equal(completed.recipe_job_id, job.recipe_job_id);
    assert.equal(completed.state, 4);
    assert.deepEqual(completed.refunded_item_ids, {});
    const hull = f.inventory.findItemById(completed.minted_item_ids[0]);
    assert.deepEqual([hull.typeID, hull.ownerID, hull.locationID, hull.flagID, hull.stacksize, hull.singleton],
      [RASP, OWNER, SHIP, f.CARGO_HOLD, 1, 0]);
    assert.equal(hull.chemistryVariant, undefined);
    assert.equal(f.inventory.getInventoryItemUnitVolume(hull), 1000);
    assert.equal(f.notices.filter(name => name === "OnRecipeJobCompletedNotice").length, 1);
    await assert.rejects(async () => service.Handle_complete(destination, f.session), /NothingToComplete/);
    assert.deepEqual(f.inventory.listContainerItems(OWNER, SHIP, f.CARGO_HOLD)
      .filter(item => item.typeID === RASP).map(item => item.itemID), [hull.itemID]);
    assert.equal(service.Handle_get_facility_job([BERTH], f.session), null);
    assert.deepEqual(f.read(service.Handle_list_recipes([BERTH], f.session)), []);
    assert.equal(f.persistedJob().minted_item_ids[0], hull.itemID);
    assert.deepEqual(f.deployment.dismantleAssembly(f.session, BERTH, { requireUnderConstruction: true }),
      { success: false, errorMsg: "CONSTRUCTION_ALREADY_COMPLETE" });
    f.assertRemainders(1);
    checked(f.database.flushAllSync());
    f.database._closeSqliteForTests();
  });
} else {
  test("3767371 RASP Berth starts, restarts, and delivers using an isolated exact-build seed", {
    skip: process.env.EVEJS_TEST_3767371_RASP_BERTH !== "1",
  }, () => {
    checkSeed();
    const helper = require.resolve("./helpers/isolatedGameStore");
    for (const phase of ["start", "restart"]) {
      const env: NodeJS.ProcessEnv = {
        ...process.env, EVEJS_CLIENT_BUILD_PROFILE: "frontier-3767371",
        EVEJS_TEST_RASP_BERTH_PHASE: phase,
      };
      delete env.NODE_TEST_CONTEXT;
      const result = spawnSync(process.execPath, ["--require", helper, __filename], {
        env,
        encoding: "utf8",
        timeout: 90_000,
      });
      if (result.error) throw result.error;
      assert.equal(result.status, 0, `${phase} failed\n${result.stdout}\n${result.stderr}`);
    }
  });
}
