import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const db = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const registry = require("../src/services/inventory/itemTypeRegistry");
const space = require("../src/space/runtime");
const CreationService = require("../src/services/frontier/creationService");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const { readSmartAssemblyResourcePreview } = require("../src/services/frontier/smartAssemblyResourcePreview");
const { registerSuiAssemblyStateRunner } = require("../src/services/frontier/suiAssemblyState");

const PILOT = "EVEJS_FRONTIER_SMART_NETWORK_RESOURCE_PILOT";
const OWNER = 140983801;
const SYSTEM = 30000004;
const SHIP = 299983801;
const NODE = SHIP + 10;
const MINI_PRINTER = SHIP + 11;
const GENERATOR = SHIP + 20;
const PROCESSOR = SHIP + 21;
const INPUT = SHIP + 22;

function balance(powerOutput: number, powerLoad: number, cpuOutput: number, cpuLoad: number) {
  return { status: "available", power_output_mw: powerOutput, power_load_mw: powerLoad,
    cpu_output_tf: cpuOutput, cpu_load_tf: cpuLoad };
}

test("the 3712181 fitting pilot reports qualified ratings and live state without changing admission", async t => {
  const previousFlag = process.env[PILOT];
  delete process.env[PILOT];
  t.after(() => previousFlag === undefined ? delete process.env[PILOT] : process.env[PILOT] = previousFlag);
  registry._setEntriesForTests([
    { typeID: 95276, categoryID: 6, name: "Ship", capacity: 1000 },
    { typeID: 88092, categoryID: 22, name: "Network Node" },
    { typeID: 87119, categoryID: 22, name: "Mini Printer" },
    { typeID: 95318, categoryID: 7, name: "Power Generator" },
    { typeID: 190000004, categoryID: 7, name: "Exotronic Processor" },
    { typeID: 190000005, categoryID: 7, name: "Optional Input Module" },
  ]);
  t.after(() => registry._setEntriesForTests(null));

  db.ensureTable("characters");
  db.ensureTable("items");
  assert.equal(db.write("characters", `/${OWNER}`, {
    characterID: OWNER, accountId: OWNER, solarSystemID: SYSTEM, shipID: SHIP,
  }).success, true);

  const entities = new Map();
  function seed(itemID, typeID, locationID, flagID, fields = {}) {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID: OWNER, locationID, flagID, singleton: 1, ...fields });
    assert.equal(db.write("items", `/${itemID}`, item).success, true);
  }
  function anchor(itemID, typeID, x, kind) {
    const spaceState = { systemID: SYSTEM, position: { x, y: 0, z: 0 }, mode: "STOP" };
    entities.set(itemID, { itemID, typeID, ownerID: OWNER, kind, ...spaceState });
    const customInfo = kind === "deployable" ? JSON.stringify({ evejsFrontierConstruction: {
      assemblyTypeID: typeID, assemblyStatus: 1, ownerID: OWNER, solarSystemID: SYSTEM,
    }, ...(itemID === MINI_PRINTER ? { evejsFrontierEnergy: { networkNodeID: NODE, autoConnect: true } } : {}) }) : undefined;
    seed(itemID, typeID, SYSTEM, 0, { spaceState, customInfo });
  }
  anchor(SHIP, 95276, 0, "ship");
  anchor(NODE, 88092, 200, "deployable");
  anchor(MINI_PRINTER, 87119, 300, "deployable");
  const cargo = inventory.ITEM_FLAGS.CARGO_HOLD;
  seed(GENERATOR, 95318, SHIP, cargo);
  seed(PROCESSOR, 190000004, SHIP, cargo);
  seed(INPUT, 190000005, SHIP, cargo);
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();

  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  t.mock.method(space, "getSceneForSession", () => ({
    systemID: SYSTEM, getEntityByID: itemID => entities.get(itemID), getCommandTimeEntitySurfaceDistance: () => 100,
  }));
  const session = { characterID: OWNER, shipid: SHIP, solarsystemid2: SYSTEM,
    _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  const service = new CreationService();
  const get = itemID => unwrapMarshalValue(service.Handle_get_creation([itemID], session));
  const fit = async (itemID, changes, revision) => unwrapMarshalValue(
    await service.Handle_commit_management_draft([itemID, changes, revision], session),
  );
  const add = (itemID, typeID, x) => ({ op: "add", itemID, typeID, partID: 0,
    position: { x, y: 0, z: 0 }, rotation: { x: 0, y: 0, z: 0 } });
  const online = (itemID, moduleID) => service.Handle_activate_ability([itemID, moduleID, "online"], session);
  function setHost(itemID, assemblyStatus, fuelQuantity?: number) {
    assert.equal(inventory.updateInventoryItem(itemID, item => {
      const info = JSON.parse(item.customInfo);
      info.evejsFrontierConstruction.assemblyStatus = assemblyStatus;
      if (fuelQuantity !== undefined) info.evejsFrontierNetworkNodeFuel = {
        typeID: 88335, quantity: fuelQuantity, burnUpdatedAtMs: Date.now(),
      };
      return { ...item, customInfo: JSON.stringify(info) };
    }).success, true);
  }

  assert.equal(get(NODE).resource_preview, undefined);
  assert.equal(get(NODE).module_definitions[95318], undefined);
  assert.equal((await fit(NODE, [add(GENERATOR, 95318, 3)], 0))[0].params.reason, "ASSEMBLY_MODULE_SOURCE_INVALID");

  process.env[PILOT] = "1";
  assert.equal(get(NODE).resource_preview.cpu_output_tf, 0);
  assert.deepEqual(await fit(NODE, [add(GENERATOR, 95318, 3)], 0), []);
  assert.deepEqual(get(NODE).resource_preview, { ...balance(15, 0, 0, 0), mode: "fitted", live: balance(0, 0, 0, 0) });
  assert.deepEqual(await fit(NODE, [add(PROCESSOR, 190000004, 5)], 1), []);
  assert.deepEqual(await fit(MINI_PRINTER, [add(INPUT, 190000005, 0)], 0), []);
  assert.deepEqual(get(MINI_PRINTER).resource_preview,
    { ...balance(0, 1, 0, 5), mode: "fitted", live: balance(0, 0, 0, 0),
      network: { status: "offline", node_id: NODE, power_draw_mw: 0, cpu_draw_tf: 0, powered_modules: 0, suspended_modules: 0 } });
  assert.throws(() => service.Handle_get_creation([NODE], { ...session, characterID: OWNER + 1 }));

  setHost(NODE, 2, 100);
  assert.deepEqual(get(NODE).resource_preview.live, balance(0, 0, 20, 0));
  await online(NODE, GENERATOR);
  assert.deepEqual(get(NODE).resource_preview.live, balance(15, 0, 20, 0));
  const unregister = registerSuiAssemblyStateRunner(async (_id, operation) => operation());
  try {
    assert.deepEqual(get(NODE).resource_preview.live, { status: "unavailable" });
  } finally { unregister(); }

  setHost(MINI_PRINTER, 2);
  await online(MINI_PRINTER, INPUT);
  assert.deepEqual(get(MINI_PRINTER).resource_preview.live, balance(0, 1, 0, 5));
  assert.deepEqual(get(MINI_PRINTER).resource_preview.network,
    { status: "available", node_id: NODE, power_draw_mw: 1, cpu_draw_tf: 5, powered_modules: 1, suspended_modules: 0 });
  assert.equal(inventory.updateInventoryItem(GENERATOR, item => ({
    ...item, moduleState: { ...item.moduleState, damage: 1 },
  })).success, true);
  assert.deepEqual(get(NODE).resource_preview.live, balance(0, 0, 20, 0));
  assert.deepEqual(get(MINI_PRINTER).resource_preview.live, balance(0, 0, 0, 0));
  assert.equal(get(MINI_PRINTER).resource_preview.network.suspended_modules, 1);
  setHost(NODE, 2, 0);
  assert.deepEqual(get(NODE).resource_preview.live, balance(0, 0, 0, 0));
  assert.equal(get(NODE).resource_preview.power_output_mw, 15);

  delete process.env[PILOT];
  setHost(NODE, 1, 0);
  assert.ok(get(NODE).module_definitions[95318]);
  assert.deepEqual(await fit(NODE, [{ op: "remove", itemID: GENERATOR }], 2), []);
  assert.equal(inventory.findItemById(GENERATOR).locationID, SHIP);

  process.env[PILOT] = "1";
  seed(GENERATOR + 9, 95318, NODE, inventory.ITEM_FLAGS.CREATION_FITTING);
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();
  assert.deepEqual(readSmartAssemblyResourcePreview(inventory.findItemById(NODE)), { status: "unavailable" });
});
