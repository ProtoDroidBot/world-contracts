const assert = require("node:assert/strict");
const test = require("node:test");

const PROFILE = { id: "frontier-3767371", clientBuild: 3767371 };
const TOKEN = "industry-web-fixture";
const OWNER = 140976733;
const OTHER = OWNER + 1;
const SYSTEM = 30000004;
const SHIP = 299976751;
const MINI = SHIP + 1;
const PRINTER = SHIP + 2;
const FOREIGN = SHIP + 3;
const BERTH = SHIP + 4;
const FAR = SHIP + 5;
const REFINERY = SHIP + 7;
const FOREIGN_REFINERY = SHIP + 8;
const KEY = `/3767371:facility:${MINI}`;
const BERTH_KEY = `/3767371:facility:${BERTH}`;

function write(store, table, key, data) {
  const result = store.write(table, key, data);
  assert.equal(result.success, true, result.errorMsg);
}

function routes(mount, runtime, profile = PROFILE) {
  const handlers = new Map();
  mount({
    get(route, handler) { handlers.set(route, handler); },
    post(route, handler) { handlers.set(route, handler); },
    all() {}, use() {},
  }, { gatewayRuntime: runtime, clientBuildProfile: profile });
  return async (route: string, body: object = {}, token = TOKEN) => {
    const response: Record<string, any> = {};
    const handler = handlers.get(`/_evejs-web/v1${route}`);
    if (!handler) return { status: 404 };
    await handler({ headers: { "x-evejs-web-token": token }, body, socket: { remoteAddress: "127.0.0.1" } }, {
      status(value) { response.status = value; return this; },
      json(value) { response.data = value; },
    });
    return response;
  };
}

test("3767371 Industry web discovers authorized facilities and commits Legacy production through its held pilot", async t => {
  assert.equal(process.env.EVEJS_TEST_STORE_ISOLATED, "1");
  const config = require("../src/config");
  assert.equal(config.clientBuild, PROFILE.clientBuild);
  const previousToken = process.env.EVEJS_WEB_GATEWAY_TOKEN;
  const previousAdmission = config.frontier3767371RetailChemistryEnabled;
  const previousShipyardAdmission = config.frontierLocalShipyardEnabled;
  process.env.EVEJS_WEB_GATEWAY_TOKEN = TOKEN;
  config.frontier3767371RetailChemistryEnabled = false;
  config.frontierLocalShipyardEnabled = false;
  t.after(() => {
    if (previousToken === undefined) delete process.env.EVEJS_WEB_GATEWAY_TOKEN;
    else process.env.EVEJS_WEB_GATEWAY_TOKEN = previousToken;
    config.frontier3767371RetailChemistryEnabled = previousAdmission;
    config.frontierLocalShipyardEnabled = previousShipyardAdmission;
  });

  const store = require("../src/gameStore");
  const space = require("../src/space/runtime");
  const inventory = require("../src/services/inventory/itemStore");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const { createEvejsWebGatewayRuntime } = require("../src/_secondary/express/evejsWebGatewayRuntime");
  const { mountEvejsWebGateway } = require("../src/_secondary/express/evejsWebGateway");
  const { industryInputFlagForLane } = require("../src/services/frontier/industryRuntime");
  for (const table of ["items", "digitalChemistryState"]) assert.equal(store.ensureTable(table), true);

  const rows = [[SHIP, 82430, OWNER, 0], [MINI, 87119, OWNER, 100], [PRINTER, 88067, OWNER, 200],
    [FOREIGN, 87119, OTHER, 300], [BERTH, 88070, OWNER, 400], [FAR, 87119, OWNER, 6000],
    [REFINERY, 87120, OWNER, 500], [FOREIGN_REFINERY, 87120, OTHER, 600]];
  const entities = new Map(rows.map(([itemID, typeID, ownerID, x]) => [itemID, {
    itemID, typeID, ownerID, position: { x, y: 0, z: 0 }, kind: itemID === SHIP ? "ship" : "structure",
  }]));
  for (const [itemID, typeID, ownerID] of rows) {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID: SYSTEM, flagID: 0, singleton: 1,
      spaceState: { solarSystemID: SYSTEM, position: entities.get(itemID).position },
    });
    if (itemID !== SHIP) {
      item.customInfo = deployment._testing.writeConstructionState(item, {
        assemblyTypeID: typeID, ownerID, solarSystemID: SYSTEM,
        assemblyStatus: itemID === PRINTER ? deployment.ASSEMBLY_STATUS_OFFLINE : deployment.ASSEMBLY_STATUS_ONLINE,
      }, false);
    }
    if (itemID === MINI) {
      const customInfo = JSON.parse(item.customInfo);
      customInfo.evejsFrontierIndustry = { blueprintID: 1026 };
      item.customInfo = JSON.stringify(customInfo);
    }
    write(store, "items", `/${itemID}`, item);
  }
  write(store, "items", `/${FAR + 1}`, inventory.buildInventoryItem({
    itemID: FAR + 1, typeID: 96700, ownerID: OWNER, locationID: MINI, flagID: industryInputFlagForLane(1), stacksize: 17,
  }));
  const job = {
    recipe_job_id: 341, recipe_id: 31, character_id: OWNER, facility_id: MINI, state: 1,
    start_time: "133444736000000000", end_time: "133444737000000000",
    frozen_plan: { inputs: { 0: { type_id: 96700, consumed: 5 } }, outputs: { 0: { type_id: 98176, quantity: 1 } } },
  };
  write(store, "digitalChemistryState", KEY, job);
  assert.equal(store.flushAllSync().success, true);
  inventory.resetInventoryStoreForTests();

  let sceneAvailable = true;
  const scene = {
    getShipEntityForSession: () => entities.get(SHIP),
    getVisibleEntitiesForSession: () => [...entities.values()],
    getCommandTimeEntitySurfaceDistance: (first, second) => Math.abs(first.position.x - second.position.x),
  };
  t.mock.method(space, "getSceneForSession", () => sceneAvailable ? scene : null);
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  let held;
  const runtime = createEvejsWebGatewayRuntime({ serviceManager: { lookup: () => ({
    callMethod(_method, _args, session) {
      held = session;
      Object.assign(held, { characterID: OWNER, _space: { shipID: SHIP, systemID: SYSTEM } });
    },
  }) } });
  t.after(() => { if (held) held._characterControlDisconnected = true; runtime.shutdown(); });
  const selected = await runtime.selectCharacter({ args: [OWNER], session: { userid: 3 } });
  const context = { bridgeSessionID: selected.bridgeSessionID, session: { userid: 3 } };
  const detailRequest = { ...context, facilityID: String(MINI) };
  const berthRequest = { ...context, facilityID: String(BERTH) };
  const refineryRequest = { ...context, facilityID: String(REFINERY) };
  const modeRequest = { ...detailRequest, mode: "chemistry" };
  const call = routes(mountEvejsWebGateway, runtime);

  assert.equal((await call("/status", {}, "wrong-token")).status, 401);
  assert.equal((await call("/industry/detail", detailRequest, "wrong-token")).status, 401);
  assert.equal((await call("/industry/mode", modeRequest, "wrong-token")).status, 401);
  const capabilities = (await call("/status")).data.capabilities;
  assert.deepEqual(capabilities.industry, { version: 1, operations: ["industry_discover", "industry", "industry_set_mode",
    "industry_start_production", "industry_preview_recipe", "industry_start_recipe"], retailChemistry: false });
  const otherBuild = routes(mountEvejsWebGateway, runtime, { id: "frontier-3712181", clientBuild: 3712181 });
  assert.deepEqual((await otherBuild("/status")).data.capabilities, {});
  assert.equal((await otherBuild("/industry/detail", detailRequest)).status, 503);
  assert.equal((await otherBuild("/industry/mode", modeRequest)).status, 503);
  delete process.env.EVEJS_WEB_GATEWAY_TOKEN;
  assert.deepEqual((await call("/status")).data.capabilities, {});
  assert.equal((await call("/industry/discover", context)).status, 503);
  process.env.EVEJS_WEB_GATEWAY_TOKEN = TOKEN;

  const { facilities } = (await call("/industry/discover", context)).data;
  assert.deepEqual(facilities.map(({ itemID, availability }) => [itemID, availability]), [
    [String(MINI), "online"], [String(PRINTER), "offline"],
  ]);
  const snapshot = (await call("/space/snapshot", context)).data;
  assert.deepEqual(snapshot.capabilities, capabilities);
  assert.deepEqual(snapshot.space.entities.filter(row => row.industryFacility).map(row => row.industryFacilityID),
    [String(MINI), String(PRINTER)]);
  const detail = (await call("/industry/detail", detailRequest)).data;
  assert.deepEqual(detail.facility, facilities[0]);
  assert.deepEqual(detail.blueprints, []);
  assert.equal(detail.details.job_lanes[0].blueprint.blueprint_id, "1026");
  assert.match(detail.details.job_lanes[0].blueprint.content_hash, /^[a-f0-9]+$/);
  assert.equal(detail.details.job_lanes[0].items.inputs[96700], 17);
  assert.equal(detail.chemistry.admissionEnabled, false);
  assert.deepEqual(detail.chemistry.lanes[0], { lane_id: 1, enabled: false, occupied: true, can_use: false,
    job: { recipe_job_id: "341", recipe_id: "31", state: "RUNNING", start_time: job.start_time, end_time: job.end_time,
      completed_time: null, discontinued_time: null, inputs: [{ index: 0, typeID: "96700", quantity: 5 }],
      outputs: [{ index: 0, typeID: "98176", quantity: 1 }] },
  });
  assert.deepEqual(detail.chemistry.recipes.map(recipe => recipe.id), ["31"]);
  const offline = (await call("/industry/detail", { ...context, facilityID: String(PRINTER) })).data;
  assert.equal(offline.facility.availability, "offline");
  assert.deepEqual(offline.facility.supportedModes, ["chemistry"]);
  assert.equal(offline.details.job_lanes[0].can_use, false);

  const blueprint = detail.details.job_lanes[0].blueprint;
  const startRequest = { ...detailRequest, laneID: 1, blueprintID: blueprint.blueprint_id,
    blueprintHash: blueprint.content_hash, runs: 1, expectedJobID: null };
  const start = (changes = {}) => call("/industry/start", { ...startRequest, ...changes });
  assert.equal((await call("/industry/start", startRequest, "wrong-token")).status, 401);
  assert.equal((await otherBuild("/industry/start", startRequest)).status, 503);
  assert.equal((await start({ session: { userid: 4 } })).status, 404);
  assert.equal((await start({ facilityID: String(FOREIGN) })).status, 404);
  assert.equal((await start({ facilityID: String(FAR) })).data.error, "INDUSTRY_FACILITY_OUT_OF_RANGE");
  assert.equal((await start({ facilityID: String(PRINTER) })).data.error, "FACILITY_OFFLINE");
  assert.equal((await start({ runs: "1" })).status, 400);
  assert.equal((await start({ optionalInputs: {} })).status, 400);
  assert.equal((await start({ laneID: 900 })).data.error, "INVALID_JOB_LANE");
  assert.equal((await start({ blueprintHash: "0".repeat(64) })).data.error, "INVALID_BLUEPRINT_HASH");
  assert.equal((await start({ expectedJobID: "42" })).data.error, "INDUSTRY_PRODUCTION_CHANGED");
  assert.equal((await start()).data.error, "INSUFFICIENT_INPUTS");

  config.frontier3767371RetailChemistryEnabled = true;
  const optIn = (await call("/industry/detail", detailRequest)).data;
  assert.equal(optIn.capabilities.industry.retailChemistry, true);
  assert.equal(optIn.facility.mode, "chemistry");
  assert.equal(optIn.details.job_lanes[0].enabled, false);
  assert.equal(optIn.chemistry.lanes[0].enabled, true);
  assert.ok(optIn.chemistry.recipes.some(recipe => recipe.id === "33"));
  const retailFacilities = (await call("/industry/discover", context)).data.facilities;
  assert.deepEqual(retailFacilities.map(row => row.itemID), [String(MINI), String(PRINTER), String(REFINERY)]);
  assert.deepEqual((await call("/space/snapshot", context)).data.space.entities.filter(row => row.industryFacility)
    .map(row => row.industryFacilityID), [String(MINI), String(PRINTER), String(REFINERY)]);
  const refinery = await call("/industry/detail", refineryRequest);
  assert.equal(refinery.status, 200);
  assert.equal(refinery.data.facility.mode, "chemistry");
  assert.deepEqual(refinery.data.facility.supportedModes, []);
  assert.equal(refinery.data.chemistry.admissionEnabled, true);
  assert.equal(refinery.data.chemistry.lanes[0].can_use, true);
  assert.ok(refinery.data.chemistry.recipes.some(recipe => recipe.id === "30"));
  assert.equal((await call("/industry/detail", berthRequest)).status, 404);
  assert.equal((await call("/industry/detail", { ...context, facilityID: String(FOREIGN_REFINERY) })).status, 404);
  const refineryCustomInfo = inventory.findItemById(REFINERY).customInfo;
  const refineryMode = await call("/industry/mode", { ...refineryRequest, mode: "chemistry" });
  assert.equal(refineryMode.status, 409);
  assert.equal(refineryMode.data.error, "INDUSTRY_MODE_UNAVAILABLE");
  assert.equal(inventory.findItemById(REFINERY).customInfo, refineryCustomInfo);
  assert.deepEqual(store.read("digitalChemistryState", KEY).data, job);
  config.frontier3767371RetailChemistryEnabled = false;

  assert.equal((await call("/industry/mode", { ...modeRequest, mode: "legacy" })).status, 400);
  assert.equal((await call("/industry/mode", { ...modeRequest, session: { userid: 4 } })).status, 404);
  assert.equal((await call("/industry/mode", { ...modeRequest, facilityID: String(FOREIGN) })).status, 404);
  assert.equal((await call("/industry/mode", { ...modeRequest, facilityID: String(BERTH) })).status, 404);
  assert.equal((await call("/industry/mode", { ...modeRequest, facilityID: String(FAR) })).data.error, "INDUSTRY_FACILITY_OUT_OF_RANGE");

  const printerModeRequest = { ...modeRequest, facilityID: String(PRINTER) };
  const printerMode = await call("/industry/mode", printerModeRequest);
  assert.equal(printerMode.status, 200);
  assert.equal(printerMode.data.facility.mode, "chemistry");
  assert.equal(printerMode.data.facility.availability, "offline");
  assert.deepEqual(printerMode.data.facility.supportedModes, []);
  assert.equal(printerMode.data.chemistry.admissionEnabled, true);
  assert.deepEqual((await call("/industry/mode", printerModeRequest)).data, printerMode.data);
  inventory.resetInventoryStoreForTests();
  const rediscovered = (await call("/industry/discover", context)).data.facilities;
  assert.deepEqual(rediscovered.map(({ itemID, mode }) => [itemID, mode]), [
    [String(MINI), "legacy"], [String(PRINTER), "chemistry"],
  ]);

  for (const [index, slot] of Object.values<any>(blueprint.inputs).entries()) {
    const itemID = FOREIGN_REFINERY + 1 + index;
    write(store, "items", `/${itemID}`, inventory.buildInventoryItem({
      itemID, typeID: Number(slot.type_id), ownerID: OWNER, locationID: MINI, flagID: industryInputFlagForLane(1),
      stacksize: slot.quantity_per_run,
    }));
  }
  inventory.resetInventoryStoreForTests();
  const started = await start();
  assert.equal(started.status, 200, JSON.stringify(started.data));
  assert.equal(started.data.facility.mode, "legacy");
  assert.equal(started.data.startedJobID, "1");
  assert.deepEqual(started.data.details.job_lanes[0].items.inputs, { "96700": 17 });
  const production = started.data.details.job_lanes[0].production;
  assert.equal(production.job_id, started.data.startedJobID);
  assert.equal(production.state, "RUNNING");
  assert.equal(production.requested_runs, 1);
  assert.equal((await start()).data.error, "INDUSTRY_PRODUCTION_CHANGED");
  assert.equal((await start({ expectedJobID: started.data.startedJobID })).data.error, "PRODUCTION_ALREADY_RUNNING");

  const busy = await call("/industry/mode", modeRequest);
  assert.equal(busy.status, 409);
  assert.equal(busy.data.error, "INDUSTRY_MODE_UNAVAILABLE");
  assert.equal((await call("/industry/detail", detailRequest)).data.details.job_lanes[0].production.state, "RUNNING");
  const { settleIndustryProduction } = require("../src/services/frontier/industryProductionWorker");
  const settled = settleIndustryProduction(MINI, held, { nowMs: production.end_time });
  assert.equal(settled.success, true, settled.errorMsg);
  const switched = await call("/industry/mode", modeRequest);
  assert.equal(switched.status, 200);
  assert.equal(switched.data.facility.mode, "chemistry");
  assert.equal(switched.data.details.job_lanes[0].production.state, "STOPPED");
  assert.equal(switched.data.details.job_lanes[0].production.completed_runs, 1);
  assert.equal(switched.data.details.job_lanes[0].items.inputs[96700], 17);
  assert.equal((await start({ expectedJobID: started.data.startedJobID })).data.error, "INDUSTRY_PRODUCTION_UNAVAILABLE");
  assert.deepEqual(store.read("digitalChemistryState", KEY).data, job);
  const savedFacility = inventory.findItemById(MINI);
  const blueprints = require("../src/services/frontier/industryBlueprints");
  assert.equal(blueprints.getSelectedBlueprint(savedFacility)?.blueprint_id, 1026);
  assert.equal(blueprints.getSelectedBlueprint(savedFacility, 1, { admitNewWork: true }), null);
  const { createDigitalChemistry3767371Runtime } = require("../src/services/frontier/digitalChemistry3712181Runtime");
  const chemistryRuntime = createDigitalChemistry3767371Runtime({ initializeTable: false });
  assert.ok(chemistryRuntime.forFacility(held, MINI).listRecipes().some(recipe => recipe.recipe_id === 33));

  assert.equal((await call("/industry/detail", { ...context, facilityID: "9007199254740993" })).status, 400);
  assert.equal((await call("/industry/detail", { ...context, facilityID: MINI })).status, 400);
  assert.equal((await call("/industry/detail", { ...context, session: { userid: 4 }, facilityID: String(MINI) })).status, 404);
  assert.equal((await call("/industry/detail", { ...context, facilityID: String(FOREIGN) })).status, 404);
  assert.equal((await call("/industry/detail", berthRequest)).status, 404);
  assert.equal((await call("/industry/detail", { ...context, facilityID: String(FAR) })).data.error, "INDUSTRY_FACILITY_OUT_OF_RANGE");
  assert.equal((await call("/industry/start", detailRequest)).status, 400);

  config.frontierLocalShipyardEnabled = true;
  assert.equal((await call("/industry/detail", refineryRequest)).status, 404);
  const shipyard = await call("/industry/detail", berthRequest);
  assert.equal(shipyard.status, 200);
  assert.equal(shipyard.data.capabilities.industry.retailChemistry, false);
  assert.equal(shipyard.data.facility.mode, "chemistry");
  assert.deepEqual(shipyard.data.facility.supportedModes, []);
  assert.equal(shipyard.data.chemistry.admissionEnabled, true);
  assert.equal(shipyard.data.chemistry.lanes[0].can_use, true);
  assert.ok(shipyard.data.chemistry.recipes.some(recipe => recipe.id === "10098323" && recipe.name === "RASP"));
  const berthCustomInfo = inventory.findItemById(BERTH).customInfo;
  const rejectedMode = await call("/industry/mode", { ...berthRequest, mode: "chemistry" });
  assert.equal(rejectedMode.status, 409);
  assert.equal(rejectedMode.data.error, "INDUSTRY_MODE_UNAVAILABLE");
  assert.equal(inventory.findItemById(BERTH).customInfo, berthCustomInfo);

  const paidJob = {
    ...job, recipe_job_id: 342, recipe_id: 10098323, facility_id: BERTH, state: 3, completed_time: job.end_time,
    frozen_plan: { inputs: { 0: { type_id: 98176, consumed: 12 } }, outputs: { 0: { type_id: 98323, quantity: 1 } } },
  };
  write(store, "digitalChemistryState", BERTH_KEY, paidJob);
  write(store, "digitalChemistryState", `/3767371:facility:${REFINERY}`, {
    ...job, recipe_job_id: 343, recipe_id: 30, character_id: OTHER, facility_id: REFINERY,
  });
  config.frontierLocalShipyardEnabled = false;
  assert.equal((await call("/industry/detail", refineryRequest)).status, 404);
  const jobFacilities = (await call("/industry/discover", context)).data.facilities;
  assert.deepEqual(jobFacilities.map(row => row.itemID), [String(MINI), String(PRINTER), String(BERTH)]);
  assert.deepEqual((await call("/space/snapshot", context)).data.space.entities.filter(row => row.industryFacility)
    .map(row => row.industryFacilityID), [String(MINI), String(PRINTER), String(BERTH)]);
  const paid = (await call("/industry/detail", berthRequest)).data;
  assert.equal(paid.chemistry.admissionEnabled, false);
  assert.deepEqual(paid.chemistry.lanes[0], { lane_id: 1, enabled: false, occupied: true, can_use: false,
    job: { recipe_job_id: "342", recipe_id: "10098323", state: "AWAITING_COLLECTION", start_time: paidJob.start_time,
      end_time: paidJob.end_time, completed_time: paidJob.completed_time, discontinued_time: null,
      inputs: [{ index: 0, typeID: "98176", quantity: 12 }], outputs: [{ index: 0, typeID: "98323", quantity: 1 }] },
  });
  assert.deepEqual(paid.chemistry.recipes.map(recipe => recipe.id), ["10098323"]);
  assert.deepEqual(store.read("digitalChemistryState", BERTH_KEY).data, paidJob);

  sceneAvailable = false;
  assert.equal((await call("/industry/discover", context)).status, 503);
  sceneAvailable = true;
  entities.delete(MINI);
  assert.equal((await call("/industry/detail", detailRequest)).status, 404);
  assert.equal((await call("/industry/mode", modeRequest)).status, 404);
  held.stationid = 60000001;
  assert.deepEqual((await call("/industry/discover", context)).data.facilities, []);
  assert.equal((await call("/industry/detail", { ...context, facilityID: String(PRINTER) })).status, 404);
  held._characterControlDisconnected = true;
  assert.equal((await call("/industry/discover", context)).status, 404);
});
