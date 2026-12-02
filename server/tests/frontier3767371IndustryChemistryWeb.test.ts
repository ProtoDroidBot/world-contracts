const assert = require("node:assert/strict");
const test = require("node:test");

test("3767371 Chemistry web previews and starts a paid job against reviewed ship cargo", async t => {
  assert.equal(process.env.EVEJS_TEST_STORE_ISOLATED, "1");
  const config = require("../src/config");
  assert.equal(config.clientBuild, 3767371);
  const previousAdmission = config.frontier3767371RetailChemistryEnabled;
  const previousToken = process.env.EVEJS_WEB_GATEWAY_TOKEN;
  const token = "industry-chemistry-web-fixture";
  config.frontier3767371RetailChemistryEnabled = false;
  process.env.EVEJS_WEB_GATEWAY_TOKEN = token;
  t.after(() => {
    config.frontier3767371RetailChemistryEnabled = previousAdmission;
    if (previousToken === undefined) delete process.env.EVEJS_WEB_GATEWAY_TOKEN;
    else process.env.EVEJS_WEB_GATEWAY_TOKEN = previousToken;
  });

  const store = require("../src/gameStore");
  const space = require("../src/space/runtime");
  const inventory = require("../src/services/inventory/itemStore");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const { createEvejsWebGatewayRuntime } = require("../src/_secondary/express/evejsWebGatewayRuntime");
  const { mountEvejsWebGateway } = require("../src/_secondary/express/evejsWebGateway");
  const { defaultProperties } = require("../src/services/frontier/data/chemistry3767371.json");
  const characterID = 140976734, systemID = 30000004, shipID = 299976760;
  const printerID = shipID + 1, stackID = shipID + 2, foreignStackID = shipID + 3;
  const carbonType = 96700, printerType = 87119;
  const jobKey = `/3767371:facility:${printerID}`;
  const entities = new Map([[shipID, 82430], [printerID, printerType]].map(([itemID, typeID], index) => [itemID, {
    itemID, typeID, ownerID: characterID, position: { x: index * 100, y: 0, z: 0 },
    kind: itemID === shipID ? "ship" : "structure",
  }]));
  const scene = {
    getShipEntityForSession: () => entities.get(shipID),
    getVisibleEntitiesForSession: () => [...entities.values()],
    getCommandTimeEntitySurfaceDistance: () => 100,
  };
  t.mock.method(space, "getSceneForSession", () => scene);
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));

  for (const table of ["characters", "items"]) assert.equal(store.ensureTable(table), true);
  const pilot = store.write("characters", `/${characterID}`, { characterID, accountId: 3, shipID, solarSystemID: systemID });
  assert.equal(pilot.success, true, pilot.errorMsg);
  const saveItem = values => {
    const item = inventory.buildInventoryItem({ ownerID: characterID, locationID: systemID, flagID: 0, singleton: 1, ...values });
    const saved = store.write("items", `/${item.itemID}`, item);
    assert.equal(saved.success, true, saved.errorMsg);
  };
  for (const { itemID, typeID, position } of entities.values()) {
    saveItem({ itemID, typeID, spaceState: { solarSystemID: systemID, position },
      ...(itemID === printerID ? { customInfo: deployment._testing.writeConstructionState(null, {
        assemblyTypeID: typeID, ownerID: characterID, solarSystemID: systemID,
        assemblyStatus: deployment.ASSEMBLY_STATUS_ONLINE,
      }, false) } : {}) });
  }
  for (const itemID of [stackID, foreignStackID]) {
    saveItem({ itemID, typeID: carbonType, ownerID: itemID === stackID ? characterID : characterID + 1,
      locationID: shipID, flagID: inventory.ITEM_FLAGS.CARGO_HOLD,
      chemistryVariant: { quantity: 8440.125, properties: defaultProperties[carbonType] },
    });
  }
  assert.equal(store.flushAllSync().success, true);
  inventory.resetInventoryStoreForTests();

  let held;
  const runtime = createEvejsWebGatewayRuntime({ serviceManager: { lookup: () => ({
    callMethod(_method, _args, session) {
      held = session;
      Object.assign(held, { characterID, _space: { shipID, systemID } });
    },
  }) } });
  t.after(() => { if (held) held._characterControlDisconnected = true; runtime.shutdown(); });
  const { bridgeSessionID } = await runtime.selectCharacter({ args: [characterID], session: { userid: 3 } });
  const handlers = new Map();
  mountEvejsWebGateway({
    get() {}, post(route, handler) { handlers.set(route, handler); }, all() {}, use() {},
  }, { gatewayRuntime: runtime, clientBuildProfile: { id: "frontier-3767371", clientBuild: 3767371 } });
  async function call(route, fields, gatewayToken = token) {
    const response: Record<string, any> = {};
    await handlers.get(`/_evejs-web/v1/industry/${route}`)({ headers: { "x-evejs-web-token": gatewayToken },
      body: { bridgeSessionID, session: { userid: 3 }, facilityID: String(printerID), ...fields },
      socket: { remoteAddress: "127.0.0.1" },
    }, { status(value) { response.status = value; return this; }, json(value) { response.data = value; } });
    return response;
  }

  const args = { laneID: 1, recipeID: "31", requestedMultiplier: 2, inputItems: { 0: [String(stackID)] } };
  assert.equal((await call("recipe-preview", args, "wrong-token")).status, 401);
  assert.equal((await call("recipe-preview", args)).status, 409, "a Legacy printer cannot preview Chemistry");
  assert.equal((await call("mode", { mode: "chemistry" })).status, 200);
  assert.equal((await call("recipe-preview", { ...args, inputItems: { 0: [String(foreignStackID)] } })).status, 409);
  assert.equal((await call("recipe-preview", { ...args, inputItems: { 0: [stackID] } })).status, 400);
  const preview = await call("recipe-preview", args);
  assert.equal(preview.status, 200, preview.data?.message);
  assert.match(preview.data.previewID, /^[a-f0-9]{32}$/);
  assert.equal(preview.data.preview.recipe_id, "31");
  assert.equal(preview.data.preview.inputs[0].consumed, 8440);
  assert.equal(preview.data.preview.outputs[0].type_id, "98176");
  assert.equal(inventory.findItemById(stackID).chemistryVariant.quantity, 8440.125);
  assert.equal(store.read("digitalChemistryState", jobKey).success, false);

  const changed = inventory.updateInventoryItem(stackID, item => ({ ...item,
    chemistryVariant: { ...item.chemistryVariant, quantity: 8441.125 } }), { durable: true });
  assert.equal(changed.success, true, changed.errorMsg);
  const stale = await call("recipe-start", { previewID: preview.data.previewID });
  assert.equal(stale.status, 409);
  assert.equal(stale.data.error, "INDUSTRY_RECIPE_REVIEW_REQUIRED");
  assert.equal(inventory.findItemById(stackID).chemistryVariant.quantity, 8441.125);
  assert.equal(store.read("digitalChemistryState", jobKey).success, false);

  const reviewed = await call("recipe-preview", args);
  assert.equal(reviewed.status, 200, reviewed.data?.message);
  const start = { previewID: reviewed.data.previewID };
  const [started, replay] = await Promise.all([call("recipe-start", start), call("recipe-start", start)]);
  assert.equal(started.status, 200, started.data?.message);
  assert.equal(replay.status, 409);
  assert.equal(started.data.acknowledged, true);
  assert.equal(started.data.chemistry.lanes[0].job.recipe_job_id, started.data.startedJobID);
  assert.equal(started.data.chemistry.lanes[0].job.state, "RUNNING");
  assert.equal(inventory.findItemById(stackID).chemistryVariant.quantity, 1.125);
  assert.equal(String(store.read("digitalChemistryState", jobKey).data.recipe_job_id), started.data.startedJobID);
});
