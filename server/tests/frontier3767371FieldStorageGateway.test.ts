import assert = require("node:assert/strict");
import test = require("node:test");

const OWNER = 140978201;
const SYSTEM = 30000004;
const SHIP = 299978201;
const STORAGE = SHIP + 1;
const FOREIGN = SHIP + 2;
const OFFLINE = SHIP + 3;
const ACTIVATING = SHIP + 4;
const CARGO = SHIP + 5;
const SHIP_CARGO = SHIP + 6;
const LEGACY_CARGO = SHIP + 7;
const OTHER_CARGO = SHIP + 8;
const TYPE_FIELD_STORAGE = 87566;
const TYPE_SHIP = 82430;

test("3767371 gateway discovers and reauthorizes Field Storage's flag-zero inventory", async t => {
  assert.equal(process.env.EVEJS_TEST_STORE_ISOLATED, "1");
  const config = require("../src/config");
  const store = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const space = require("../src/space/runtime");
  const { getFieldStorageComponent } = require("../src/services/frontier/fieldStorageInventoryRuntime");
  const { mountEvejsWebGateway } = require("../src/_secondary/express/evejsWebGateway");
  const { createEvejsWebGatewayRuntime } = require("../src/_secondary/express/evejsWebGatewayRuntime");
  const InvBrokerService = require("../src/services/inventory/invBrokerService");
  if (config.clientBuild !== 3767371 || inventory.getItemMetadata(TYPE_SHIP)?.categoryID !== 6) {
    return t.skip("The 3767371 build and generated game store are required.");
  }
  assert.deepEqual(getFieldStorageComponent(TYPE_FIELD_STORAGE), { accessRange: 5000, allowUserAdd: true, allowUserTake: true });
  assert.equal(store.ensureTable("items"), true);
  const entities = new Map<number, any>();
  function seed(itemID, typeID, ownerID, locationID, flagID, extra = {}) {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID, ...extra });
    assert.equal(store.write("items", `/${itemID}`, item).success, true);
  }
  for (const [itemID, typeID, owner, x] of [[SHIP, TYPE_SHIP, OWNER, 0], [STORAGE, TYPE_FIELD_STORAGE, OWNER, 2900],
    [FOREIGN, TYPE_FIELD_STORAGE, OWNER + 1, 1000], [OFFLINE, TYPE_FIELD_STORAGE, OWNER, 1000],
    [ACTIVATING, TYPE_FIELD_STORAGE, OWNER, 1000]]) {
    const position = { x, y: 0, z: 0 };
    const spaceState = { solarSystemID: SYSTEM, position, mode: "STOP" };
    const customInfo = itemID === SHIP ? "" : deployment._testing.writeConstructionState(null, {
      assemblyTypeID: typeID, ownerID: owner, solarSystemID: SYSTEM,
      assemblyStatus: itemID === OFFLINE ? deployment.ASSEMBLY_STATUS_OFFLINE : deployment.ASSEMBLY_STATUS_ONLINE,
      activationCompleteAtMs: itemID === ACTIVATING ? Date.now() + 60000 : 0,
    }, false);
    seed(itemID, typeID, owner, SYSTEM, 0, { singleton: 1, spaceState, customInfo });
    entities.set(itemID, { itemID, typeID, position, ownerID: owner, kind: itemID === SHIP ? "ship" : "structure",
      categoryID: itemID === SHIP ? 6 : 22 });
  }
  seed(CARGO, 34, OWNER, STORAGE, 0, { stacksize: 9 });
  seed(SHIP_CARGO, 34, OWNER, SHIP, 5, { stacksize: 7 });
  seed(LEGACY_CARGO, 34, OWNER, STORAGE, 5, { stacksize: 6 });
  seed(OTHER_CARGO, 34, OWNER, STORAGE, 66, { stacksize: 11 });
  assert.equal(store.flushAllSync().success, true);
  inventory.resetInventoryStoreForTests();
  const scene = {
    getEntityByID: id => entities.get(id),
    getShipEntityForSession: () => entities.get(SHIP),
    getVisibleEntitiesForSession: () => [...entities.values()],
    getCommandTimeEntitySurfaceDistance: (from, to) => Math.abs(from.position.x - to.position.x),
  };
  t.mock.method(space, "getSceneForSession", () => scene);
  t.mock.method(space, "ensureScene", () => scene);
  const broker = new InvBrokerService();
  const bound = new Map();
  const token = "field-storage-gateway-test";
  const originalToken = process.env.EVEJS_WEB_GATEWAY_TOKEN;
  process.env.EVEJS_WEB_GATEWAY_TOKEN = token;
  let held;
  const runtime = createEvejsWebGatewayRuntime({ serviceManager: {
    lookup: name => {
      if (name === "charUnboundMgr") return { callMethod(_method, _args, session) {
        held = session;
        Object.assign(session, { characterID: OWNER, shipid: SHIP, solarsystemid2: SYSTEM,
          _space: { shipID: SHIP, systemID: SYSTEM } });
      } };
      return name === "invbroker" ? broker : bound.get(name);
    },
    registerBoundObject: (id, service) => bound.set(id, service),
    unregisterBoundObject: id => bound.delete(id),
  } });
  t.after(() => {
    if (held) held._characterControlDisconnected = true;
    runtime.shutdown();
    if (originalToken === undefined) delete process.env.EVEJS_WEB_GATEWAY_TOKEN;
    else process.env.EVEJS_WEB_GATEWAY_TOKEN = originalToken;
  });
  const { bridgeSessionID } = await runtime.selectCharacter({ args: [OWNER], session: { userid: 7 } });
  const context = { bridgeSessionID, session: { userid: 7 } };
  async function snapshot(profile = { id: "frontier-3767371", clientBuild: 3767371 }) {
    const routes = new Map();
    const add = (route, handler) => routes.set(route, handler);
    mountEvejsWebGateway({ get: add, post: add, all() {}, use() {} }, { gatewayRuntime: runtime, clientBuildProfile: profile });
    let result;
    await routes.get("/_evejs-web/v1/space/snapshot")({ body: context,
      headers: { "x-evejs-web-token": token }, socket: { remoteAddress: "127.0.0.1" } }, {
      status(value) { assert.equal(value, 200); return this; },
      json(value) { result = value; },
    });
    return result.space.entities;
  }
  const rows = await snapshot();
  assert.deepEqual(rows.flatMap(row => row.fieldStorageInventory ?? []), [
    { itemID: String(STORAGE), canAdd: true, canTake: true },
  ]);
  assert.ok(rows.some(row => row.itemID === OFFLINE), "Flight retains ineligible scene objects");
  assert.ok((await snapshot({ id: "frontier-3712181", clientBuild: 3712181 })).every(row => !row.fieldStorageInventory));
  const bind = id => runtime.bindBoundObject({ ...context, service: "invbroker", method: "GetInventoryFromId", args: [id, false] });
  const call = (binding, method, args, kwargs = null) => runtime.callBoundMethod({ ...context, service: "invbroker", method,
    boundHandle: binding.boundHandle, args, kwargs });
  const storage = await bind(STORAGE);
  const ship = await bind(SHIP);
  const contents = await call(storage, "List", [0]);
  assert.deepEqual(contents.result.items.map(row => [row.fields.itemID, row.fields.flagID]), [[CARGO, 0], [LEGACY_CARGO, 5]]);
  const capacity = await call(storage, "GetCapacity", [0]);
  const unitVolume = inventory.getInventoryItemUnitVolume(inventory.findItemById(CARGO));
  assert.ok(unitVolume > 0);
  assert.deepEqual(Object.fromEntries(capacity.result.args.entries), { capacity: 30000, used: unitVolume * 9 + unitVolume * 6 });
  await assert.rejects(call(storage, "List", [5]), { code: "CALL_REFUSED" });
  await assert.rejects(call(await bind(FOREIGN), "List", [0]), { code: "CALL_REFUSED" });
  const entity = entities.get(STORAGE);
  entity.position.x = 5000;
  assert.ok((await snapshot()).some(row => row.fieldStorageInventory?.itemID === String(STORAGE)));
  entity.position.x = 5001;
  assert.ok((await snapshot()).every(row => !row.fieldStorageInventory));
  await assert.rejects(call(storage, "List", [0]), { code: "CALL_REFUSED", message: /5,000 m/ });
  await assert.rejects(call(storage, "GetCapacity", [0]), { code: "CALL_REFUSED", message: /5,000 m/ });
  await assert.rejects(call(ship, "Add", [CARGO, STORAGE], { flag: 5, qty: 2 }), { code: "CALL_REFUSED", message: /5,000 m/ });
  await assert.rejects(call(ship, "Add", [LEGACY_CARGO, STORAGE], { flag: 5, qty: 2 }), { code: "CALL_REFUSED", message: /5,000 m/ });
  await assert.rejects(call(storage, "Add", [SHIP_CARGO, SHIP], { flag: 0, qty: 2 }), { code: "CALL_REFUSED", message: /5,000 m/ });
  assert.equal(inventory.findItemById(CARGO).stacksize, 9);
  assert.equal(inventory.findItemById(SHIP_CARGO).stacksize, 7);
  entity.position.x = 2900;
  const deposit = await call(storage, "Add", [SHIP_CARGO, SHIP], { flag: 0, qty: 2 });
  const deposited = inventory.findItemById(deposit.result);
  assert.deepEqual([deposited.locationID, deposited.flagID, deposited.stacksize], [STORAGE, 0, 2]);
  const withdraw = await call(ship, "Add", [CARGO, STORAGE], { flag: 5, qty: 2 });
  const withdrawn = inventory.findItemById(withdraw.result);
  assert.deepEqual([withdrawn.locationID, withdrawn.flagID, withdrawn.stacksize], [SHIP, 5, 2]);
  const legacyWithdraw = await call(ship, "Add", [LEGACY_CARGO, STORAGE], { flag: 5, qty: 2 });
  const legacyWithdrawn = inventory.findItemById(legacyWithdraw.result);
  assert.deepEqual([legacyWithdrawn.locationID, legacyWithdrawn.flagID, legacyWithdrawn.stacksize], [SHIP, 5, 2]);
  assert.deepEqual([inventory.findItemById(LEGACY_CARGO).flagID, inventory.findItemById(LEGACY_CARGO).stacksize], [5, 4]);
  seed(LEGACY_CARGO, 34, OWNER, STORAGE, 5, { stacksize: Math.ceil(30000 / unitVolume) });
  assert.equal(store.flushAllSync().success, true);
  inventory.resetInventoryStoreForTests();
  await assert.rejects(call(storage, "Add", [SHIP_CARGO, SHIP], { flag: 0, qty: 2 }), { code: "CALL_REFUSED", message: "NoSpaceForThat" });
  assert.equal(inventory.findItemById(SHIP_CARGO).stacksize, 5);
});
