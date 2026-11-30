import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const db = require("../src/gameStore");
// The Processor's item attributes are authored in the runtime, while its
// passive Dogma effect comes from the full 3712181 reference seed.
db.ensureTable("typeDogma");
const processorEffect = 12859;
const effectTypes = db.read("typeDogma", "/effectTypesByID").data ?? {};
if (!effectTypes[processorEffect]) {
  assert.equal(db.write("typeDogma", "/effectTypesByID", { ...effectTypes, [processorEffect]: {
    effectID: processorEffect, effectCategoryID: 0, effectName: "cpuOutputAddBonusEffect",
    modifierInfo: [{ domain: "shipID", func: "ItemModifier", modifiedAttributeID: 48, modifyingAttributeID: 6135, operation: 2 }],
  } }).success, true);
  db.flushAllSync();
}
const inventory = require("../src/services/inventory/itemStore");
const registry = require("../src/services/inventory/itemTypeRegistry");
const space = require("../src/space/runtime");
const CreationService = require("../src/services/frontier/creationService");
const { ASSEMBLY_STATUS_OFFLINE, ASSEMBLY_STATUS_ONLINE } = require("../src/services/frontier/deploymentRuntime");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const { readSmartAssemblyOptionalInputModuleIDs, setSmartAssemblyModuleOnlineState } =
  require("../src/services/frontier/smartAssemblyFittingRuntime");

const PILOT = "EVEJS_FRONTIER_SMART_NETWORK_RESOURCE_PILOT";
const SYSTEM = 30000004;
const OWNER = 140983901;
const SHIP = 299983901;
const NODE = SHIP + 10;
const OTHER_NODE = SHIP + 11;
const LEFT = SHIP + 12;
const RIGHT = SHIP + 13;
const GENERATOR = SHIP + 20;
const PROCESSOR = SHIP + 21;
const OTHER_GENERATOR = SHIP + 22;
const OTHER_PROCESSOR = SHIP + 23;
const LEFT_INPUTS = [SHIP + 30, SHIP + 31, SHIP + 32];
const RIGHT_INPUTS = [SHIP + 33, SHIP + 34, SHIP + 35];
const GENERATOR_TYPE = 95318;
const PROCESSOR_TYPE = 190000004;
const INPUT_TYPE = 190000005;

test("Creation fitting shares a fueled Network Node's Power Grid and CPU between linked Mini Printers", async t => {
  const previousFlag = process.env[PILOT];
  process.env[PILOT] = "1";
  t.after(() => previousFlag === undefined ? delete process.env[PILOT] : process.env[PILOT] = previousFlag);
  registry._setEntriesForTests([
    { typeID: 95276, categoryID: 6, name: "Ship", capacity: 1000 },
    { typeID: 88092, categoryID: 22, name: "Network Node" },
    { typeID: 87119, categoryID: 22, name: "Mini Printer" },
    { typeID: GENERATOR_TYPE, categoryID: 7, name: "Power Generator" },
    { typeID: PROCESSOR_TYPE, categoryID: 7, name: "Exotronic Processor" },
    { typeID: INPUT_TYPE, categoryID: 7, name: "Optional Input Module" },
  ]);
  t.after(() => registry._setEntriesForTests(null));

  for (const table of ["characters", "items"]) db.ensureTable(table);
  assert.equal(db.write("characters", `/${OWNER}`, {
    characterID: OWNER, accountId: OWNER, solarSystemID: SYSTEM, shipID: SHIP,
  }).success, true);

  const entities = new Map();
  function seed(itemID: number, typeID: number, locationID: number, flagID: number, fields = {}) {
    assert.equal(db.write("items", `/${itemID}`, inventory.buildInventoryItem({
      itemID, typeID, ownerID: OWNER, locationID, flagID, singleton: 1, ...fields,
    })).success, true);
  }
  function anchor(itemID: number, typeID: number, x: number, kind: "ship" | "deployable", networkNodeID?: number) {
    const spaceState = { systemID: SYSTEM, position: { x, y: 0, z: 0 }, mode: "STOP" };
    entities.set(itemID, { itemID, typeID, ownerID: OWNER, kind, ...spaceState });
    const customInfo = kind === "deployable" ? JSON.stringify({
      evejsFrontierConstruction: {
        assemblyTypeID: typeID, assemblyStatus: ASSEMBLY_STATUS_OFFLINE, ownerID: OWNER, solarSystemID: SYSTEM,
      },
      evejsFrontierEnergy: networkNodeID ? { networkNodeID, autoConnect: true } : undefined,
    }) : undefined;
    seed(itemID, typeID, SYSTEM, 0, { spaceState, customInfo });
  }
  anchor(SHIP, 95276, 0, "ship");
  anchor(NODE, 88092, 200, "deployable");
  anchor(OTHER_NODE, 88092, 600, "deployable");
  anchor(LEFT, 87119, 300, "deployable", NODE);
  anchor(RIGHT, 87119, 400, "deployable");
  for (const [id, typeID] of [
    [GENERATOR, GENERATOR_TYPE], [PROCESSOR, PROCESSOR_TYPE],
    [OTHER_GENERATOR, GENERATOR_TYPE], [OTHER_PROCESSOR, PROCESSOR_TYPE],
    ...[...LEFT_INPUTS, ...RIGHT_INPUTS].map(id => [id, INPUT_TYPE]),
  ]) {
    seed(id, typeID, SHIP, inventory.ITEM_FLAGS.CARGO_HOLD);
  }
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();

  t.mock.method(space, "getEntity", (_session, id) => entities.get(id));
  t.mock.method(space, "getSceneForSession", () => ({
    systemID: SYSTEM, getEntityByID: id => entities.get(id), getCommandTimeEntitySurfaceDistance: () => 100,
  }));
  const session = { characterID: OWNER, shipid: SHIP, solarsystemid2: SYSTEM,
    _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  const service = new CreationService();
  const call = async (method: string, args) => unwrapMarshalValue(await service[`Handle_${method}`](args, session));
  const add = (itemID: number, typeID: number, x: number) => ({ op: "add", itemID, typeID, partID: 0,
    position: { x, y: 0, z: 0 }, rotation: { x: 0, y: 0, z: 0 } });
  const fit = async (id: number, changes, revision = 0) => {
    assert.deepEqual(await call("commit_management_draft", [id, changes, revision]), []);
  };
  const online = (id: number, moduleID: number) => call("activate_ability", [id, moduleID, "online"]);
  const offline = (id: number, moduleID: number) => call("activate_ability", [id, moduleID, "offline"]);
  const attempt = (id: number, moduleID: number) => setSmartAssemblyModuleOnlineState(session, id, moduleID, true);
  const effectiveInputs = (id: number) => readSmartAssemblyOptionalInputModuleIDs(inventory.findItemById(id));
  function updateInfo(id: number, apply) {
    assert.equal(inventory.updateInventoryItem(id, item => {
      const info = JSON.parse(item.customInfo);
      apply(info);
      return { ...item, customInfo: JSON.stringify(info) };
    }).success, true);
  }
  function setHost(id: number, assemblyStatus: number, fuelQuantity?: number) {
    updateInfo(id, info => {
      info.evejsFrontierConstruction.assemblyStatus = assemblyStatus;
      if (fuelQuantity !== undefined) info.evejsFrontierNetworkNodeFuel = {
        typeID: 88335, quantity: fuelQuantity, burnUpdatedAtMs: Date.now(),
      };
    });
  }
  function bind(id: number, networkNodeID: number) {
    updateInfo(id, info => { info.evejsFrontierEnergy = { networkNodeID, autoConnect: true }; });
  }
  async function shortage(id: number, moduleID: number, powerAvailable: number, cpuAvailable: number) {
    const result = await attempt(id, moduleID);
    assert.equal(result.errorMsg, "SMART_NETWORK_RESOURCE_BUDGET_EXCEEDED");
    assert.deepEqual([result.data.powerRequired, result.data.cpuRequired, result.data.powerAvailable, result.data.cpuAvailable],
      [1, 5, powerAvailable, cpuAvailable]);
    assert.equal(inventory.findItemById(moduleID).moduleState.online, false);
  }

  await fit(NODE, [add(GENERATOR, GENERATOR_TYPE, 3)]);
  await fit(OTHER_NODE, [add(OTHER_GENERATOR, GENERATOR_TYPE, 3), add(OTHER_PROCESSOR, PROCESSOR_TYPE, 5)]);
  await fit(LEFT, LEFT_INPUTS.map((id, index) => add(id, INPUT_TYPE, index)));
  await fit(RIGHT, RIGHT_INPUTS.map((id, index) => add(id, INPUT_TYPE, index)));
  assert.equal((await attempt(LEFT, LEFT_INPUTS[0])).errorMsg, "SMART_NETWORK_RESOURCE_HOST_OFFLINE");
  setHost(LEFT, ASSEMBLY_STATUS_ONLINE);
  setHost(RIGHT, ASSEMBLY_STATUS_ONLINE);
  setHost(OTHER_NODE, ASSEMBLY_STATUS_ONLINE, 100);
  await online(OTHER_NODE, OTHER_GENERATOR);
  assert.equal((await attempt(RIGHT, RIGHT_INPUTS[0])).errorMsg, "SMART_NETWORK_RESOURCE_LINK_REQUIRED");
  bind(RIGHT, NODE);
  assert.equal((await attempt(RIGHT, RIGHT_INPUTS[0])).errorMsg, "SMART_NETWORK_RESOURCE_NODE_OFFLINE");

  setHost(NODE, ASSEMBLY_STATUS_ONLINE, 100);
  await online(NODE, GENERATOR);
  await shortage(LEFT, LEFT_INPUTS[0], 15, 0);
  setHost(NODE, ASSEMBLY_STATUS_OFFLINE);
  await fit(NODE, [add(PROCESSOR, PROCESSOR_TYPE, 5)], 1);
  setHost(NODE, ASSEMBLY_STATUS_ONLINE, 100);
  await offline(NODE, GENERATOR);
  await shortage(LEFT, LEFT_INPUTS[0], 0, 20);
  await online(NODE, GENERATOR);

  for (const id of LEFT_INPUTS) await online(LEFT, id);
  await online(RIGHT, RIGHT_INPUTS[0]);
  await online(RIGHT, RIGHT_INPUTS[0]);
  assert.deepEqual(effectiveInputs(LEFT), LEFT_INPUTS);
  assert.deepEqual(effectiveInputs(RIGHT), [RIGHT_INPUTS[0]]);
  await shortage(RIGHT, RIGHT_INPUTS[1], 11, 0);
  await assert.rejects(online(RIGHT, RIGHT_INPUTS[1]), (error: any) => {
    const [reason, details] = error.machoErrorResponse.payload.header[1];
    assert.equal(reason, "CustomNotify");
    assert.match(unwrapMarshalValue(details).notify, /5 tf of CPU more from the linked Network Node/);
    return true;
  });
  await offline(LEFT, LEFT_INPUTS[0]);
  await online(RIGHT, RIGHT_INPUTS[1]);

  db.flushAllSync();
  inventory.resetInventoryStoreForTests();
  assert.deepEqual(effectiveInputs(LEFT), LEFT_INPUTS.slice(1));
  assert.deepEqual(effectiveInputs(RIGHT), RIGHT_INPUTS.slice(0, 2));
  await shortage(RIGHT, RIGHT_INPUTS[2], 11, 0);

  setHost(NODE, ASSEMBLY_STATUS_ONLINE, 0);
  assert.deepEqual(effectiveInputs(LEFT), []);
  assert.deepEqual(effectiveInputs(RIGHT), []);
  assert.equal((await attempt(RIGHT, RIGHT_INPUTS[2])).errorMsg, "SMART_NETWORK_RESOURCE_NODE_OFFLINE");
  setHost(NODE, ASSEMBLY_STATUS_ONLINE, 100);
  assert.deepEqual(effectiveInputs(LEFT), LEFT_INPUTS.slice(1));
  assert.deepEqual(effectiveInputs(RIGHT), RIGHT_INPUTS.slice(0, 2));

  bind(RIGHT, SHIP);
  assert.deepEqual(effectiveInputs(RIGHT), []);
  assert.equal((await attempt(RIGHT, RIGHT_INPUTS[2])).errorMsg, "SMART_NETWORK_RESOURCE_LINK_REQUIRED");
  bind(RIGHT, OTHER_NODE);
  assert.deepEqual(effectiveInputs(RIGHT), []);
  await online(LEFT, LEFT_INPUTS[0]);
  await online(RIGHT, RIGHT_INPUTS[0]);
  assert.deepEqual(effectiveInputs(LEFT), LEFT_INPUTS);
  assert.deepEqual(effectiveInputs(RIGHT), [RIGHT_INPUTS[0]]);
  await offline(RIGHT, RIGHT_INPUTS[1]);
  await online(RIGHT, RIGHT_INPUTS[1]);
  assert.deepEqual(effectiveInputs(RIGHT), RIGHT_INPUTS.slice(0, 2));

  setHost(RIGHT, ASSEMBLY_STATUS_OFFLINE);
  await fit(RIGHT, [{ op: "remove", itemID: RIGHT_INPUTS[0] }], 1);
  const removed = inventory.findItemById(RIGHT_INPUTS[0]);
  assert.deepEqual([removed.locationID, removed.moduleState.online], [SHIP, false]);
  await fit(RIGHT, [add(RIGHT_INPUTS[0], INPUT_TYPE, 0)], 2);
  setHost(RIGHT, ASSEMBLY_STATUS_ONLINE);
  assert.deepEqual(effectiveInputs(RIGHT), [RIGHT_INPUTS[1]]);
  await online(RIGHT, RIGHT_INPUTS[0]);
  assert.deepEqual(effectiveInputs(RIGHT), RIGHT_INPUTS.slice(0, 2));
});
