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
const KEY = `/3767371:facility:${MINI}`;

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

test("3767371 Industry web reads reacquire owned facilities and never advance a paid job", async t => {
  assert.equal(process.env.EVEJS_TEST_STORE_ISOLATED, "1");
  const config = require("../src/config");
  assert.equal(config.clientBuild, PROFILE.clientBuild);
  const previousToken = process.env.EVEJS_WEB_GATEWAY_TOKEN;
  const previousAdmission = config.frontier3767371RetailChemistryEnabled;
  process.env.EVEJS_WEB_GATEWAY_TOKEN = TOKEN;
  config.frontier3767371RetailChemistryEnabled = false;
  t.after(() => {
    if (previousToken === undefined) delete process.env.EVEJS_WEB_GATEWAY_TOKEN;
    else process.env.EVEJS_WEB_GATEWAY_TOKEN = previousToken;
    config.frontier3767371RetailChemistryEnabled = previousAdmission;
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
    [FOREIGN, 87119, OTHER, 300], [BERTH, 88070, OWNER, 400], [FAR, 87119, OWNER, 6000]];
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
  const call = routes(mountEvejsWebGateway, runtime);

  assert.equal((await call("/status", {}, "wrong-token")).status, 401);
  assert.equal((await call("/industry/detail", detailRequest, "wrong-token")).status, 401);
  const capabilities = (await call("/status")).data.capabilities;
  assert.deepEqual(capabilities.industry, { version: 1, operations: ["industry_discover", "industry"], retailChemistry: false });
  const otherBuild = routes(mountEvejsWebGateway, runtime, { id: "frontier-3712181", clientBuild: 3712181 });
  assert.deepEqual((await otherBuild("/status")).data.capabilities, {});
  assert.equal((await otherBuild("/industry/detail", detailRequest)).status, 503);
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
  assert.equal(offline.details.job_lanes[0].can_use, false);

  config.frontier3767371RetailChemistryEnabled = true;
  const optIn = (await call("/industry/detail", detailRequest)).data;
  assert.equal(optIn.capabilities.industry.retailChemistry, true);
  assert.equal(optIn.facility.mode, "chemistry");
  assert.equal(optIn.details.job_lanes[0].enabled, false);
  assert.equal(optIn.chemistry.lanes[0].enabled, true);
  assert.ok(optIn.chemistry.recipes.some(recipe => recipe.id === "33"));
  assert.deepEqual(store.read("digitalChemistryState", KEY).data, job);

  assert.equal((await call("/industry/detail", { ...context, facilityID: "9007199254740993" })).status, 400);
  assert.equal((await call("/industry/detail", { ...context, facilityID: MINI })).status, 400);
  assert.equal((await call("/industry/detail", { ...context, session: { userid: 4 }, facilityID: String(MINI) })).status, 404);
  assert.equal((await call("/industry/detail", { ...context, facilityID: String(FOREIGN) })).status, 404);
  assert.equal((await call("/industry/detail", { ...context, facilityID: String(BERTH) })).status, 404);
  assert.equal((await call("/industry/detail", { ...context, facilityID: String(FAR) })).data.error, "INDUSTRY_FACILITY_OUT_OF_RANGE");
  assert.equal((await call("/industry/start", detailRequest)).status, 404);
  sceneAvailable = false;
  assert.equal((await call("/industry/discover", context)).status, 503);
  sceneAvailable = true;
  entities.delete(MINI);
  assert.equal((await call("/industry/detail", detailRequest)).status, 404);
  held.stationid = 60000001;
  assert.deepEqual((await call("/industry/discover", context)).data.facilities, []);
  assert.equal((await call("/industry/detail", { ...context, facilityID: String(PRINTER) })).status, 404);
  held._characterControlDisconnected = true;
  assert.equal((await call("/industry/discover", context)).status, 404);
});
