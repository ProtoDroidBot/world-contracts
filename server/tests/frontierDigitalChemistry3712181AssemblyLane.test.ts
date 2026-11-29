import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const db = require("../src/gameStore");
const { createTableRepository } = require("../src/gameStore/tableRepository");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const industry = require("../src/services/frontier/industryRuntime");
const { CREATION_FITTING_FLAG_ID } = require("../src/services/frontier/creationRuntime");
const { commitSmartAssemblyFittingDraft, setSmartAssemblyModuleOnlineState } =
  require("../src/services/frontier/smartAssemblyFittingRuntime");
const { createDigitalChemistry3712181Runtime } = require("../src/services/frontier/digitalChemistry3712181Runtime");
const { registerSuiAssemblyStatesRunner } = require("../src/services/frontier/suiAssemblyState");

const MINI_PRINTER = 87119;
const EMERGENCY_PRINTER = 95302;
const SYSTEM = 30000001;
const OWNER = 140971801;
const SHIP = 299971810;
const FACILITY = SHIP + 1;
const MODULE = SHIP + 2;
const CAN = SHIP + 3;
const MATERIAL = SHIP + 4;
const FEEDSTOCK = SHIP + 5;
const FITTING = "evejsFrontierAssemblyFitting";

function fixture(t) {
  const session = { characterID: OWNER, shipid: SHIP, solarsystemid2: SYSTEM,
    _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  for (const table of ["items", "characters"]) db.ensureTable(table);
  function seed(itemID, typeID, locationID, flagID = 0, extra = {}) {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID: OWNER, locationID, flagID,
      singleton: 1, ...extra });
    assert.equal(db.write("items", `/${itemID}`, item).success, true);
  }
  assert.equal(db.write("characters", `/${OWNER}`, {
    characterID: OWNER, accountId: OWNER - 140000000, shipID: SHIP, solarSystemID: SYSTEM,
  }).success, true);
  seed(SHIP, 97520, SYSTEM);
  seed(FACILITY, MINI_PRINTER, SYSTEM, 0, {
    spaceState: { position: { x: 100, y: 0, z: 0 }, systemID: SYSTEM, mode: "STOP" },
    customInfo: JSON.stringify({
      evejsFrontierConstruction: { assemblyStatus: 2, assemblyTypeID: MINI_PRINTER,
        ownerID: OWNER, solarSystemID: SYSTEM },
      [FITTING]: { version: 1, templateTypeID: MINI_PRINTER, revision: 1,
        modules: [{ itemID: MODULE, typeID: EMERGENCY_PRINTER }],
        interiorPlacements: [{ itemID: MODULE, partID: 0, x: -3, y: 2, z: 0, rotation: { x: 0, y: 0, z: 0 } }],
        hardpoints: [] },
    }),
  });
  seed(MODULE, EMERGENCY_PRINTER, FACILITY, CREATION_FITTING_FLAG_ID, { moduleState: { online: false } });
  seed(CAN, 23, SYSTEM);
  seed(MATERIAL, 88335, CAN, 0, { singleton: 0, quantity: 600, stacksize: 600 });
  seed(FEEDSTOCK, 83839, CAN, 0, { singleton: 0, quantity: 318, stacksize: 318 });
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const entities = new Map([SHIP, FACILITY, CAN].map((itemID, index) => [itemID,
    { itemID, ownerID: OWNER, pilotCharacterID: itemID === SHIP ? OWNER : 0,
      kind: itemID === SHIP ? "ship" : itemID === FACILITY ? "deployable" : "container",
      position: { x: index * 100, y: 0, z: 0 }, systemID: SYSTEM }]));
  t.mock.method(space, "getEntity", (_session, id) => entities.get(id));
  t.mock.method(space, "getSceneForSession", () => ({ systemID: SYSTEM,
    getEntityByID: id => entities.get(id),
    getCommandTimeEntitySurfaceDistance: (left, right) => Math.abs(left.position.x - right.position.x) }));
  let base = 2;
  let now = Date.now();
  t.mock.method(industry, "configuredLaneCountForType", () => base);
  const makeRuntime = () => createDigitalChemistry3712181Runtime({ now: () => now, timers: false,
    onInventoryChanged() {}, onCompleted() {} });
  let runtime = makeRuntime();
  return {
    host: (lane = 1) => runtime.forFacility(session, FACILITY, null, lane),
    module: (lane = 1) => runtime.forFacility(session, MODULE, { assemblyID: FACILITY }, lane),
    async setModule(online) {
      const result = await setSmartAssemblyModuleOnlineState(session, FACILITY, MODULE, online);
      assert.equal(result.success, true, result.errorMsg);
    },
    setBase: count => { base = count; },
    advance: milliseconds => { now += milliseconds; },
    reload() {
      db.flushAllSync();
      inventory.resetInventoryStoreForTests();
      runtime = makeRuntime();
    },
    setRoot(online) {
      const result = inventory.updateInventoryItem(FACILITY, item => {
        const info = JSON.parse(item.customInfo);
        info.evejsFrontierConstruction.assemblyStatus = online ? 2 : 1;
        return { ...item, customInfo: JSON.stringify(info) };
      });
      assert.equal(result.success, true, result.errorMsg);
    },
    remove: () => commitSmartAssemblyFittingDraft(session, FACILITY, [{ op: "remove", itemID: MODULE }], 1),
  };
}

test("a powered Emergency Printer lends one capped host lane and keeps its own recipe surface", async t => {
  const f = fixture(t);
  const order = { 0: [MATERIAL], 1: [FEEDSTOCK] };
  const lanes = () => f.host().getJobLanes().map(lane => lane.lane_id);
  assert.deepEqual(lanes(), [1, 2]);
  assert.throws(() => f.host(3).start(52, order, 1), /InvalidJobLane/);
  await f.setModule(true);
  assert.deepEqual(lanes(), [1, 2, 3]);
  assert.equal(f.host().listRecipes().length, 148);
  assert.equal(f.module().listRecipes().length, 89);
  assert.deepEqual(f.module().getJobLanes().map(lane => lane.lane_id), [1]);
  f.setBase(16);
  assert.equal(lanes().length, 16);
  f.setBase(2);

  const releaseStockLane = registerSuiAssemblyStatesRunner(() => {
    assert.fail("an ordinary local lane should not refresh the root on chain");
  });
  try {
    assert.throws(() => f.host(1).start(52, order, 1, 0, 0), /DestinationNotFound/);
  } finally {
    releaseStockLane();
  }

  const release = registerSuiAssemblyStatesRunner(async (ids, operation) => {
    assert.deepEqual(ids, [FACILITY]);
    const poweredDown = inventory.updateInventoryItem(MODULE, item => ({
      ...item, moduleState: { ...item.moduleState, online: false },
    }));
    assert.equal(poweredDown.success, true, poweredDown.errorMsg);
    return operation();
  });
  try {
    await assert.rejects(f.host(3).start(52, order, 1), /InvalidJobLane/);
    assert.equal(inventory.findItemById(MATERIAL).stacksize, 600);
  } finally {
    release();
  }

  await f.setModule(true);
  const job = await f.host(3).start(52, order, 1);
  assert.equal(job.facility_id, FACILITY);
  assert.equal(job.location_id, FACILITY);
  assert.equal(Object.hasOwn(job, "extraLaneModuleID"), false);
  const repo = createTableRepository("service:frontier-economy", { strict: true });
  assert.equal(repo.read("digitalChemistryState", `/3712181:facility:${FACILITY}:lane:3`).data.extraLaneModuleID, MODULE);

  f.reload();
  assert.equal(f.host(3).getFacilityJob().recipe_job_id, job.recipe_job_id);
  assert.equal(JSON.parse(inventory.findItemById(FACILITY).customInfo)[FITTING].interiorPlacements[0].y, 2);
  await f.setModule(false);
  const disabled = f.host().getJobLanes().find(lane => lane.lane_id === 3);
  assert.equal(disabled.enabled, false);
  assert.equal(disabled.occupied, true);
  assert.equal(disabled.job.recipe_job_id, job.recipe_job_id);
  assert.throws(() => f.host(3).start(52, order, 1), /InvalidJobLane/);

  f.setRoot(false);
  const rejected = await f.remove();
  assert.equal(rejected.diagnostics[0].params.reason, "ASSEMBLY_CHEMISTRY_LANE_JOB_ACTIVE");
  f.advance(16_000);
  f.setRoot(true);
  assert.equal(f.host(3).getFacilityJob().state, 3);
  f.setBase(3);
  f.setRoot(false);
  assert.equal((await f.remove()).diagnostics[0].params.reason, "ASSEMBLY_CHEMISTRY_LANE_JOB_ACTIVE");
  f.setBase(2);
  f.setRoot(true);
  const paid = await f.host(3).complete(CAN, 0);
  assert.equal(paid.state, 4);
  assert.throws(() => f.host(3).complete(CAN, 0), /NothingToComplete/);
  assert.deepEqual(lanes(), [1, 2]);
  f.setRoot(false);
  assert.equal((await f.remove()).success, true);
  assert.equal(inventory.findItemById(MODULE).locationID, SHIP);
});
