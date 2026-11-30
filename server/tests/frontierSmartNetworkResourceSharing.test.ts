import assert = require("node:assert/strict");
import test = require("node:test");
import { spawnSync } from "node:child_process";
import { resolve } from "node:path";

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
db.ensureTable("spaceComponentsByType");
const components = db.read("spaceComponentsByType", "/types").data;
if (!components) {
  assert.equal(db.write("spaceComponentsByType", "/types", [88092, 87119].map(typeID => ({
    typeID, smartDeployable: { createOnChain: 1 },
  }))).success, true);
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
const { getCreationResourceNodeBinding, reconcileNetworkNodeEnergy } =
  require("../src/services/frontier/networkNodeEnergyRuntime");
const { registerSuiAssemblyStateRunner } = require("../src/services/frontier/suiAssemblyState");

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
const POWER_OUTPUT_ATTRIBUTE = 11;

test("Creation fitting shares a fueled Network Node's Power Grid and CPU between linked Mini Printers", async t => {
  const previousFlag = process.env[PILOT];
  process.env[PILOT] = "1";
  t.after(() => previousFlag === undefined ? delete process.env[PILOT] : process.env[PILOT] = previousFlag);
  const typeEntries = [
    { typeID: 95276, categoryID: 6, name: "Ship", capacity: 1000 },
    { typeID: 88092, categoryID: 22, name: "Network Node" },
    { typeID: 87119, categoryID: 22, name: "Mini Printer" },
    { typeID: GENERATOR_TYPE, categoryID: 7, name: "Power Generator" },
    { typeID: PROCESSOR_TYPE, categoryID: 7, name: "Exotronic Processor" },
    { typeID: INPUT_TYPE, categoryID: 7, name: "Optional Input Module" },
  ];
  registry._setEntriesForTests(typeEntries);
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
  const sendNotification = t.mock.fn();
  const session = { characterID: OWNER, shipid: SHIP, solarsystemid2: SYSTEM,
    _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification };
  const service = new CreationService();
  const call = async (method: string, args) => unwrapMarshalValue(await service[`Handle_${method}`](args, session));
  const add = (itemID: number, typeID: number, x: number) => ({ op: "add", itemID, typeID, partID: 0,
    position: { x, y: 0, z: 0 }, rotation: { x: 0, y: 0, z: 0 } });
  const fit = async (id: number, changes, revision = 0) => {
    assert.deepEqual(await call("commit_management_draft", [id, changes, revision]), []);
  };
  const online = (id: number, moduleID: number) => call("activate_ability", [id, moduleID, "online"]);
  const offline = (id: number, moduleID: number) => call("activate_ability", [id, moduleID, "offline"]);
  const attempt = (id: number, moduleID: number, requestedOnline = true) =>
    setSmartAssemblyModuleOnlineState(session, id, moduleID, requestedOnline);
  const moduleState = (id: number) => inventory.findItemById(id).moduleState;
  const effectiveInputs = (id: number) => readSmartAssemblyOptionalInputModuleIDs(inventory.findItemById(id));
  function updateInfo(id: number, apply) {
    assert.equal(inventory.updateInventoryItem(id, item => {
      const info = JSON.parse(item.customInfo || "{}");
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
    updateInfo(id, info => {
      const revision = (info.evejsFrontierEnergy?.revision ?? 0) + 1;
      info.evejsFrontierEnergy = { networkNodeID, autoConnect: true, revision };
    });
  }
  function setRecipientX(id: number, x: number) {
    assert.equal(inventory.updateInventoryItem(id, item => ({
      ...item, spaceState: { ...item.spaceState, position: { ...item.spaceState.position, x } },
    })).success, true);
  }
  async function shortage(id: number, moduleID: number, powerAvailable: number, cpuAvailable: number) {
    const result = await attempt(id, moduleID);
    assert.equal(result.errorMsg, "SMART_NETWORK_RESOURCE_BUDGET_EXCEEDED");
    assert.deepEqual([result.data.powerRequired, result.data.cpuRequired, result.data.powerAvailable, result.data.cpuAvailable],
      [1, 5, powerAvailable, cpuAvailable]);
    assert.equal(moduleState(moduleID).online, false);
    assert.equal(moduleState(moduleID).smartNetworkResourceClaim, undefined);
  }
  async function replay(id: number, moduleID: number, requestedOnline: boolean) {
    const revision = inventory.getItemMutationVersion();
    const notifications = sendNotification.mock.callCount();
    assert.equal((await attempt(id, moduleID, requestedOnline)).success, true);
    assert.equal(inventory.getItemMutationVersion(), revision);
    assert.equal(sendNotification.mock.callCount(), notifications);
  }
  async function overlapClaims(leftID: number, rightID: number) {
    const commit = db.commitAtomicRowWrites;
    let dispatchingPeer = false;
    let peer: Promise<Awaited<ReturnType<typeof attempt>>>;
    const commitMock = t.mock.method(db, "commitAtomicRowWrites", rows => {
      // Dispatch the other recipient's request after admission and before the
      // first claim reaches SQLite, while both still see the last free slot.
      if (!dispatchingPeer) {
        dispatchingPeer = true;
        peer = Promise.resolve(attempt(RIGHT, rightID));
      }
      return commit(rows);
    });
    try {
      const left = await attempt(LEFT, leftID);
      assert.ok(peer, "the first claim must reach the durable write");
      return [left, await peer];
    } finally {
      commitMock.mock.restore();
    }
  }
  async function contend(leftID: number, rightID: number, powerAvailable: number, cpuAvailable: number) {
    const [left, right] = await overlapClaims(leftID, rightID);
    assert.equal(left.success, true);
    assert.equal(right.success, false);
    assert.ok(effectiveInputs(LEFT).includes(leftID));
    await shortage(RIGHT, rightID, powerAvailable, cpuAvailable);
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

  await t.test("two recipients contend for the final MW", async () => {
    updateInfo(GENERATOR, info => { info.evejsDynamicItem = { attributes: { [POWER_OUTPUT_ATTRIBUTE]: 1 } }; });
    await contend(LEFT_INPUTS[0], RIGHT_INPUTS[0], 0, 15);
    await offline(LEFT, LEFT_INPUTS[0]);
    await online(RIGHT, RIGHT_INPUTS[0]);
    await offline(RIGHT, RIGHT_INPUTS[0]);
    updateInfo(GENERATOR, info => { delete info.evejsDynamicItem; });
  });

  for (const id of LEFT_INPUTS.slice(0, 2)) await online(LEFT, id);
  await online(RIGHT, RIGHT_INPUTS[0]);
  await t.test("admission waits for a complete fit on an online peer", async () => {
    const savedFit = JSON.parse(inventory.findItemById(RIGHT).customInfo).evejsFrontierAssemblyFitting;
    updateInfo(RIGHT, info => {
      info.evejsFrontierAssemblyFitting = { ...savedFit, modules: savedFit.modules.slice(1) };
    });
    assert.equal((await attempt(LEFT, LEFT_INPUTS[2])).errorMsg, "SMART_NETWORK_RESOURCE_STATE_UNAVAILABLE");
    assert.equal(moduleState(LEFT_INPUTS[2]).smartNetworkResourceClaim, undefined);
    assert.deepEqual(effectiveInputs(RIGHT), []);
    updateInfo(RIGHT, info => { info.evejsFrontierAssemblyFitting = savedFit; });
    assert.deepEqual(effectiveInputs(RIGHT), [RIGHT_INPUTS[0]]);
  });
  await t.test("two recipients contend for the final 5 tf", async () => {
    await contend(LEFT_INPUTS[2], RIGHT_INPUTS[1], 11, 0);
    await replay(RIGHT, RIGHT_INPUTS[0], true);
  });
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

  await t.test("a fresh server rebuilds durable claims and replays both transitions", () => {
    const restart = spawnSync(process.execPath, ["--require", require.resolve("./helpers/isolatedGameStore"), "-e", `
      const assert = require("node:assert/strict");
      const inventory = require("./server/src/services/inventory/itemStore");
      const registry = require("./server/src/services/inventory/itemTypeRegistry");
      const space = require("./server/src/space/runtime");
      const { readSmartAssemblyOptionalInputModuleIDs, setSmartAssemblyModuleOnlineState } =
        require("./server/src/services/frontier/smartAssemblyFittingRuntime");
      const { typeEntries, sceneItems, session, left, right, offlined, admitted } = JSON.parse(process.argv[1]);
      registry._setEntriesForTests(typeEntries);
      const entities = new Map(sceneItems);
      space.getEntity = (_session, id) => entities.get(id);
      space.getSceneForSession = () => ({ getCommandTimeEntitySurfaceDistance: () => 100 });
      let notifications = 0;
      session.sendNotification = () => { notifications++; };
      async function verify() {
        for (const [host, powered] of [left, right]) {
          assert.deepEqual(readSmartAssemblyOptionalInputModuleIDs(inventory.findItemById(host)), powered);
        }
        assert.equal(inventory.findItemById(offlined).moduleState.smartNetworkResourceClaim, undefined);
        const revision = inventory.getItemMutationVersion();
        assert.equal((await setSmartAssemblyModuleOnlineState(session, left[0], offlined, false)).success, true);
        assert.equal((await setSmartAssemblyModuleOnlineState(session, right[0], admitted, true)).success, true);
        assert.equal(inventory.getItemMutationVersion(), revision);
        assert.equal(notifications, 0);
      }
      verify().then(() => process.exit(0), error => { console.error(error); process.exit(1); });
    `, JSON.stringify({
      typeEntries, sceneItems: [...entities], session,
      left: [LEFT, LEFT_INPUTS.slice(1)], right: [RIGHT, RIGHT_INPUTS.slice(0, 2)],
      offlined: LEFT_INPUTS[0], admitted: RIGHT_INPUTS[1],
    })], { cwd: resolve(__dirname, "../.."), encoding: "utf8", timeout: 20_000 });
    assert.equal(restart.status, 0, restart.error?.message || restart.stderr || restart.stdout);
  });
  assert.deepEqual(effectiveInputs(LEFT), LEFT_INPUTS.slice(1));
  assert.deepEqual(effectiveInputs(RIGHT), RIGHT_INPUTS.slice(0, 2));
  await shortage(RIGHT, RIGHT_INPUTS[2], 11, 0);

  setHost(NODE, ASSEMBLY_STATUS_ONLINE, 0);
  assert.deepEqual(effectiveInputs(LEFT), []);
  assert.deepEqual(effectiveInputs(RIGHT), []);
  await replay(RIGHT, RIGHT_INPUTS[0], true);
  assert.deepEqual(effectiveInputs(RIGHT), []);
  assert.equal((await attempt(RIGHT, RIGHT_INPUTS[2])).errorMsg, "SMART_NETWORK_RESOURCE_NODE_OFFLINE");
  setHost(NODE, ASSEMBLY_STATUS_ONLINE, 100);
  assert.deepEqual(effectiveInputs(LEFT), LEFT_INPUTS.slice(1));
  assert.deepEqual(effectiveInputs(RIGHT), RIGHT_INPUTS.slice(0, 2));

  await t.test("delinking and returning to the same Node requires a fresh claim", async () => {
    const oldBinding = getCreationResourceNodeBinding(RIGHT);
    setHost(RIGHT, ASSEMBLY_STATUS_OFFLINE);
    const originalX = inventory.findItemById(RIGHT).spaceState.position.x;
    setRecipientX(RIGHT, 100_000);
    reconcileNetworkNodeEnergy();
    assert.equal(getCreationResourceNodeBinding(RIGHT), null);
    assert.deepEqual(effectiveInputs(RIGHT), []);
    await offline(RIGHT, RIGHT_INPUTS[1]);
    assert.equal(moduleState(RIGHT_INPUTS[1]).smartNetworkResourceClaim, undefined);
    await replay(RIGHT, RIGHT_INPUTS[1], false);

    setRecipientX(RIGHT, originalX);
    setHost(RIGHT, ASSEMBLY_STATUS_ONLINE);
    assert.equal((await attempt(RIGHT, RIGHT_INPUTS[2])).errorMsg, "SMART_NETWORK_RESOURCE_LINK_REQUIRED");
    reconcileNetworkNodeEnergy();
    const newBinding = getCreationResourceNodeBinding(RIGHT);
    assert.ok(newBinding.bindingRevision > oldBinding.bindingRevision);
    assert.equal(newBinding.networkNodeID, oldBinding.networkNodeID);
    assert.deepEqual(effectiveInputs(RIGHT), []);
    await online(LEFT, LEFT_INPUTS[0]);
    await online(RIGHT, RIGHT_INPUTS[0]);
    assert.equal(moduleState(RIGHT_INPUTS[0]).smartNetworkResourceClaim.bindingKey, newBinding.bindingKey);
    assert.deepEqual(effectiveInputs(RIGHT), [RIGHT_INPUTS[0]]);
  });
  bind(RIGHT, OTHER_NODE);
  assert.deepEqual(effectiveInputs(RIGHT), []);
  await online(RIGHT, RIGHT_INPUTS[0]);
  assert.deepEqual(effectiveInputs(LEFT), LEFT_INPUTS);
  assert.deepEqual(effectiveInputs(RIGHT), [RIGHT_INPUTS[0]]);
  await online(RIGHT, RIGHT_INPUTS[1]);
  assert.deepEqual(effectiveInputs(RIGHT), RIGHT_INPUTS.slice(0, 2));

  await t.test("claims for two different Nodes can commit independently", async () => {
    await offline(LEFT, LEFT_INPUTS[0]);
    await offline(RIGHT, RIGHT_INPUTS[0]);
    assert.deepEqual((await overlapClaims(LEFT_INPUTS[0], RIGHT_INPUTS[0])).map(result => result.success), [true, true]);
    assert.deepEqual(effectiveInputs(LEFT), LEFT_INPUTS);
    assert.deepEqual(effectiveInputs(RIGHT), RIGHT_INPUTS.slice(0, 2));
  });

  setHost(RIGHT, ASSEMBLY_STATUS_OFFLINE);
  await fit(RIGHT, [{ op: "remove", itemID: RIGHT_INPUTS[0] }], 1);
  const removed = inventory.findItemById(RIGHT_INPUTS[0]);
  assert.deepEqual([removed.locationID, removed.moduleState.online], [SHIP, false]);
  await fit(RIGHT, [add(RIGHT_INPUTS[0], INPUT_TYPE, 0)], 2);
  setHost(RIGHT, ASSEMBLY_STATUS_ONLINE);
  assert.deepEqual(effectiveInputs(RIGHT), [RIGHT_INPUTS[1]]);
  await online(RIGHT, RIGHT_INPUTS[0]);
  assert.deepEqual(effectiveInputs(RIGHT), RIGHT_INPUTS.slice(0, 2));

  await t.test("a queued Sui release is fenced when the binding changes", async t => {
    let trackedNodeID = OTHER_NODE;
    const sync = require("../src/services/frontier/suiAssemblySync");
    t.mock.method(sync, "getTrackedSuiAssemblyNetworkNodeID", id => Number(id) === RIGHT ? trackedNodeID : null);
    let resume: () => void;
    const unregister = registerSuiAssemblyStateRunner((id, operation) => new Promise(resolve => {
      assert.equal(id, RIGHT);
      resume = () => resolve(operation());
    }));
    const originalState = moduleState(RIGHT_INPUTS[0]);
    try {
      assert.equal(getCreationResourceNodeBinding(RIGHT).networkNodeID, OTHER_NODE);
      const queued = attempt(RIGHT, RIGHT_INPUTS[0], false);
      assert.ok(resume, "the request must wait in the assembly worker");
      trackedNodeID = NODE;
      bind(RIGHT, NODE);
      assert.equal(getCreationResourceNodeBinding(RIGHT).networkNodeID, NODE);
      resume();
      assert.equal((await queued).errorMsg, "SMART_NETWORK_RESOURCE_STATE_UNAVAILABLE");
      assert.deepEqual(moduleState(RIGHT_INPUTS[0]), originalState);
    } finally {
      unregister();
    }
    await offline(RIGHT, RIGHT_INPUTS[0]);
    assert.equal(moduleState(RIGHT_INPUTS[0]).smartNetworkResourceClaim, undefined);
  });
});
