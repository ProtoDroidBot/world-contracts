import assert = require("node:assert/strict");
import test = require("node:test");

const OWNER = 140978351;
const STATION = 60000004;
const SHIP = 299978351;
const OTHER_SHIP = SHIP + 1;
const FOREIGN_SHIP = SHIP + 2;
const CAPSULE = SHIP + 3;
const EXTERIOR = SHIP + 4;
const FOREIGN_EXTERIOR = SHIP + 5;
const HANGAR_EXTERIOR = SHIP + 6;
const AUTOHELM = SHIP + 7;
const TOKEN = "creation-gateway-test";

test("EFIA fits and powers the held pilot’s active Creation through the authenticated gateway", async t => {
  assert.equal(process.env.EVEJS_TEST_STORE_ISOLATED, "1");
  const store = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const creation = require("../src/services/frontier/creationRuntime");
  const { getCreationWebCapability } = require("../src/services/frontier/creationWeb");
  const { mountEvejsWebGateway } = require("../src/_secondary/express/evejsWebGateway");
  const { createEvejsWebGatewayRuntime } = require("../src/_secondary/express/evejsWebGatewayRuntime");
  const capability = getCreationWebCapability();
  if (!capability || inventory.getItemMetadata(95276)?.categoryID !== 6) {
    return t.skip("The 3767371 build profile and generated game store are required.");
  }

  const oldToken = process.env.EVEJS_WEB_GATEWAY_TOKEN;
  process.env.EVEJS_WEB_GATEWAY_TOKEN = TOKEN;
  t.after(() => {
    if (oldToken === undefined) delete process.env.EVEJS_WEB_GATEWAY_TOKEN;
    else process.env.EVEJS_WEB_GATEWAY_TOKEN = oldToken;
  });
  const { CARGO_HOLD, HANGAR, CREATION_FITTING } = inventory.ITEM_FLAGS;
  const seed = (itemID, typeID, ownerID, locationID, flagID, fields = {}) => {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID, ...fields });
    assert.equal(store.write("items", `/${itemID}`, item).success, true);
  };
  assert.equal(store.ensureTable("items"), true);
  assert.equal(store.write("characters", String(OWNER), {
    characterID: OWNER, accountId: 3, characterName: "EFIA Creation tester", corporationID: 1000442,
    solarSystemID: 30000004, stationID: STATION,
  }, { transient: true }).success, true);
  seed(SHIP, 95276, OWNER, STATION, HANGAR, { singleton: 1 });
  seed(OTHER_SHIP, 95735, OWNER, STATION, HANGAR, { singleton: 1 });
  seed(FOREIGN_SHIP, 95276, OWNER + 1, STATION, HANGAR, { singleton: 1 });
  seed(CAPSULE, 670, OWNER, STATION, HANGAR, { singleton: 1 });
  seed(EXTERIOR, 95317, OWNER, SHIP, CARGO_HOLD, { stacksize: 2 });
  seed(FOREIGN_EXTERIOR, 95317, OWNER + 1, SHIP, CARGO_HOLD, { stacksize: 1 });
  seed(HANGAR_EXTERIOR, 95317, OWNER, STATION, HANGAR, { stacksize: 1 });
  seed(AUTOHELM, 95767, OWNER, CAPSULE, CARGO_HOLD, { stacksize: 1 });
  assert.equal(store.flushAllSync().success, true);
  inventory.resetInventoryStoreForTests();
  const initialized = creation.ensureCreationState(inventory.findShipItemById(SHIP), OWNER);
  assert.equal(initialized.success, true, initialized.errorMsg);
  const invalidStockFit = creation.ensureCreationState(inventory.findShipItemById(OTHER_SHIP), OWNER);
  assert.equal(invalidStockFit.success, true, invalidStockFit.errorMsg);

  let held;
  const runtime = createEvejsWebGatewayRuntime({ serviceManager: { lookup: () => ({
    callMethod(_method, _args, session) {
      held = session;
      Object.assign(held, { characterID: OWNER, shipid: SHIP, stationid: STATION });
    },
  }) } });
  t.after(() => {
    if (held) held._characterControlDisconnected = true;
    runtime.shutdown();
  });
  const selected = await runtime.selectCharacter({ args: [OWNER], session: { userid: 3 } });
  const context = { bridgeSessionID: selected.bridgeSessionID, session: { userid: 3 } };
  const routes = new Map();
  const add = (route, handler) => routes.set(route, handler);
  mountEvejsWebGateway({ get: add, post: add, all() {}, use() {} }, {
    gatewayRuntime: runtime, clientBuildProfile: { clientBuild: 3767371, id: "frontier-3767371" },
  });
  async function call(route, body = {}, token = TOKEN) {
    const response: { status?: number; data?: any } = {};
    await routes.get(`/_evejs-web/v1${route}`)({ body, headers: { "x-evejs-web-token": token },
      socket: { remoteAddress: "127.0.0.1" } }, {
      status(value) { response.status = value; return this; },
      json(value) { response.data = value; },
    });
    return response;
  }
  const read = async id => (await call("/creations/fitting", { ...context, creationID: String(id) })).data;
  const act = (fitting, action, fields = {}) => call("/creations/fitting-action", {
    ...context, creationID: fitting.creationID, revision: fitting.revision, action, ...fields,
  });

  assert.deepEqual((await call("/status")).data.capabilities.creations, capability);
  assert.equal((await call("/creations/list", context, "wrong-token")).status, 401);
  assert.equal((await call("/creations/list", { ...context, session: { userid: 4 } })).status, 404);
  assert.equal((await call("/creations/list", { ...context, characterID: OWNER })).status, 400);
  const listed = await call("/creations/list", context);
  assert.equal(listed.status, 200);
  assert.deepEqual(listed.data.creations.map(row => row.itemID),
    [SHIP, OTHER_SHIP, CAPSULE].map(String));
  assert.equal((await read(FOREIGN_SHIP)).error, "CREATION_UNAVAILABLE");
  const inactive = (await read(OTHER_SHIP)).fitting;
  assert.equal(inactive.canEdit, false);
  assert.equal((await act(inactive, "set_offline")).data.error, "CREATION_FITTING_UNAVAILABLE");

  const { fitting } = await read(SHIP);
  assert.equal(fitting.canEdit, true);
  assert.equal(fitting.power.output, 0);
  assert.deepEqual(fitting.cargoModules.map(row => row.itemID), [String(EXTERIOR)]);
  const [candidate] = fitting.cargoModules;
  assert.equal(candidate.quantity, 2);
  assert.match(candidate.placements[0].label, /hardpoint/i);
  assert.equal((await act(fitting, "fit", {
    moduleItemID: String(EXTERIOR), placementID: "b".repeat(64),
  })).data.error, "CREATION_FITTING_CHANGED");
  const installed = (await act(fitting, "fit", {
    moduleItemID: String(EXTERIOR), placementID: candidate.placements[0].id,
  })).data;
  assert.equal(installed.acknowledged, true, installed.message);
  assert.equal(inventory.findItemById(Number(installed.fittedItemID)).flagID, CREATION_FITTING);
  assert.equal((await act(fitting, "set_offline")).data.error, "CREATION_FITTING_CHANGED");
  const exterior = installed.fitting.modules.find(row => row.itemID === installed.fittedItemID);
  assert.equal(exterior.online, null);
  assert.equal((await act(installed.fitting, "module_online", {
    moduleItemID: exterior.itemID,
  })).data.error, "CREATION_FITTING_UNAVAILABLE");
  const generator = installed.fitting.modules.find(row => row.typeID === "95318");
  assert.equal(generator.online, false);
  const on = (await act(installed.fitting, "module_online", { moduleItemID: generator.itemID })).data.fitting;
  assert.equal(on.modules.find(row => row.itemID === generator.itemID).effectiveOnline, true);
  assert.equal(on.power.output, 15);
  const off = (await act(on, "set_offline")).data.fitting;
  assert.equal(off.poweredOff, true);
  assert.equal(off.power.output, 0);
  assert.equal(off.modules.find(row => row.itemID === generator.itemID).online, true);
  const detached = (await act(off, "unfit", { moduleItemID: exterior.itemID })).data.fitting;
  assert.equal(detached.modules.some(row => row.itemID === exterior.itemID), false);

  held.shipid = CAPSULE;
  const capsule = (await read(CAPSULE)).fitting;
  assert.equal(capsule.canEdit, true);
  assert.equal(creation.readCreationState(inventory.findShipItemById(CAPSULE)), null);
  const [autohelm] = capsule.cargoModules;
  assert.equal(autohelm.itemID, String(AUTOHELM));
  const fittedCapsule = (await act(capsule, "fit", { moduleItemID: String(AUTOHELM),
    placementID: autohelm.placements[0].id })).data;
  assert.equal(fittedCapsule.acknowledged, true, fittedCapsule.message);
  assert.equal(fittedCapsule.fitting.modules.length, 1);
  assert.ok(creation.readCreationState(inventory.findShipItemById(CAPSULE)));

  held.shipid = OTHER_SHIP;
  const invalid = (await read(OTHER_SHIP)).fitting;
  assert.equal(invalid.canEdit, true);
  assert.match(invalid.editDisabledReason, /hull grid/i);
  assert.deepEqual(invalid.cargoModules, []);
  assert.equal((await act(invalid, "set_offline")).data.fitting.poweredOff, true);
});
