import assert = require("node:assert/strict");
import test = require("node:test");

const OWNER = 140978251;
const SHIP = 299978251;
const NODE = SHIP + 1;
const LOCAL = SHIP + 2;
const FOREIGN = SHIP + 3;
const REMOTE = SHIP + 4;
const ACTIVATING = SHIP + 5;
const FUEL = SHIP + 6;
const FOREIGN_FUEL = SHIP + 7;
const HANGAR_FUEL = SHIP + 8;
const PRINTER = SHIP + 9;
const PRINTER_MODULE = SHIP + 10;
const PRINTER_CARGO = SHIP + 11;
const FOREIGN_MODULE = SHIP + 12;
const SYSTEM = 30000004;

test("3767371 Smart Assembly web view scopes owned state and physical actions to the selected pilot", async t => {
  assert.equal(process.env.EVEJS_TEST_STORE_ISOLATED, "1");
  const store = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const space = require("../src/space/runtime");
  const { readSuiAssemblyStatusIntent, registerSuiAssemblyStateRunner, registerSuiAssemblyStatesRunner } =
    require("../src/services/frontier/suiAssemblyState");
  const { getSmartAssemblyWebCapability, readSmartAssemblyWeb, actOnSmartAssemblyWeb, actOnSmartAssemblyFittingWeb,
    readSmartAssemblyScene } =
    require("../src/services/frontier/smartAssemblyWeb");
  const capability = getSmartAssemblyWebCapability();
  if (!capability || inventory.getItemMetadata(82430)?.categoryID !== 6) {
    return t.skip("The 3767371 build profile and generated game store are required.");
  }
  assert.ok(capability.operations.includes("assembly_fitting"));
  assert.ok(capability.operations.includes("assembly_fitting_action"));
  assert.equal(store.ensureTable("items"), true);

  const entities = new Map<number, any>();
  function seed(itemID, typeID, ownerID, locationID, flagID, extra = {}) {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID, ...extra });
    assert.equal(store.write("items", `/${itemID}`, item).success, true);
  }
  for (const [id, type, owner, system, coordinates] of [[SHIP, 82430, OWNER, SYSTEM, 0], [NODE, 88092, OWNER, SYSTEM, 100],
    [LOCAL, 88098, OWNER, SYSTEM, 200], [FOREIGN, 88092, OWNER + 1, SYSTEM, 300], [REMOTE, 88092, OWNER, SYSTEM + 1, 0],
    [ACTIVATING, 88092, OWNER, SYSTEM, 400], [PRINTER, 87119, OWNER, SYSTEM, 500]]) {
    const position = { x: coordinates, y: 0, z: 0 };
    const spaceState = { solarSystemID: system, position, mode: "STOP" };
    let customInfo = id === SHIP ? "" : deployment._testing.writeConstructionState(null, {
      assemblyTypeID: type, ownerID: owner, solarSystemID: system,
      assemblyStatus: id === ACTIVATING ? deployment.ASSEMBLY_STATUS_ONLINE : deployment.ASSEMBLY_STATUS_OFFLINE,
      activationCompleteAtMs: id === ACTIVATING ? Date.now() + 10000 : 0,
    }, false);
    if (system === SYSTEM) entities.set(id, { itemID: id, typeID: type, ownerID: owner,
      position, kind: id === SHIP ? "ship" : "structure" });
    if (id === PRINTER) {
      customInfo = JSON.stringify({
        ...JSON.parse(customInfo),
        evejsFrontierAssemblyFitting: {
          version: 1, templateTypeID: type, revision: 1, modules: [{ itemID: PRINTER_MODULE, typeID: 95302 }],
          interiorPlacements: [{ itemID: PRINTER_MODULE, partID: 0, x: -3, y: 2, z: 0, rotation: { x: 0, y: 0, z: 0 } }],
          hardpoints: [],
        },
      });
    }
    seed(id, type, owner, system, 0, { singleton: 1, spaceState, customInfo });
  }
  seed(PRINTER_MODULE, 95302, OWNER, PRINTER, inventory.ITEM_FLAGS.CREATION_FITTING,
    { singleton: 1, moduleState: { online: true } });
  seed(PRINTER_CARGO, 95302, OWNER, SHIP, inventory.ITEM_FLAGS.CARGO_HOLD, { stacksize: 2 });
  seed(FOREIGN_MODULE, 95302, OWNER + 1, SHIP, inventory.ITEM_FLAGS.CARGO_HOLD, { stacksize: 2 });
  seed(FUEL, 88335, OWNER, SHIP, inventory.ITEM_FLAGS.CARGO_HOLD, { stacksize: 9 });
  seed(FOREIGN_FUEL, 88335, OWNER + 1, SHIP, inventory.ITEM_FLAGS.CARGO_HOLD, { stacksize: 9 });
  seed(HANGAR_FUEL, 88335, OWNER, SHIP, inventory.ITEM_FLAGS.HANGAR, { stacksize: 9 });
  assert.equal(store.flushAllSync().success, true);
  inventory.resetInventoryStoreForTests();

  const scene = {
    getEntityByID: (id: number) => entities.get(id),
    getShipEntityForSession: () => entities.get(SHIP),
    getVisibleEntitiesForSession: () => [...entities.values()],
    getCommandTimeEntitySurfaceDistance: (first, second) => Math.abs(first.position.x - second.position.x),
  };
  t.mock.method(space, "getSceneForSession", () => scene);
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  const pilot = { characterID: OWNER, shipid: SHIP, solarsystemid2: SYSTEM, _space: { shipID: SHIP, systemID: SYSTEM },
    stationid: 0, sendNotification() {} };
  const read = (operation: string, id: number | null = null) => readSmartAssemblyWeb(pilot, operation, id);

  const { assemblies } = read("assemblies");
  assert.deepEqual(assemblies.map(row => row.itemID), [NODE, LOCAL, REMOTE, ACTIVATING, PRINTER].map(String));
  assert.deepEqual([...readSmartAssemblyScene(pilot, scene, [...entities.values()])], [NODE, LOCAL, ACTIVATING, PRINTER]);
  assert.throws(() => read("assembly", FOREIGN), { code: "ASSEMBLY_UNAVAILABLE" });
  assert.throws(() => read("assembly_fitting"), { code: "CALL_INVALID" });
  assert.throws(() => read("assembly_fitting", FOREIGN), { code: "ASSEMBLY_UNAVAILABLE" });
  assert.throws(() => read("assembly_fitting", REMOTE), { code: "ASSEMBLY_FITTING_UNAVAILABLE" });
  assert.throws(() => read("assembly_fitting", ACTIVATING), { code: "ASSEMBLY_FITTING_UNAVAILABLE" });
  const fitting = read("assembly_fitting", PRINTER);
  assert.equal(fitting.assemblyID, String(PRINTER));
  assert.equal(fitting.typeID, "87119");
  assert.equal(fitting.revision, 1);
  assert.equal(fitting.relocationRevision, 0);
  assert.equal(fitting.canEdit, true);
  assert.deepEqual(fitting.modules, [{ itemID: String(PRINTER_MODULE), typeID: "95302", name: "Emergency Printer", online: true,
    effectiveOnline: false, canSwitchPower: true, canUnfit: true, unfitDisabledReason: null }]);
  assert.ok(fitting.compatibleModules.some(module => module.typeID === "95302"));
  assert.deepEqual(fitting.cargoModules.map(source => [source.itemID, source.quantity, source.placements]),
    [[String(PRINTER_CARGO), 2, []]]);

  const fittingAction = (action, moduleItemID, revision, extra = {}) => actOnSmartAssemblyFittingWeb(pilot, PRINTER, action,
    { moduleItemID, sourceShipID: SHIP, revision, relocationRevision: 0, ...extra });
  await assert.rejects(fittingAction("module_offline", PRINTER_MODULE, 1, { sourceShipID: SHIP + 1 }),
    { code: "ASSEMBLY_FITTING_UNAVAILABLE" });
  const off = await fittingAction("module_offline", PRINTER_MODULE, 1);
  assert.equal(off.acknowledged, true);
  assert.equal(off.modules[0].online, false);
  assert.equal(inventory.findItemById(PRINTER_MODULE).moduleState.online, false);
  const unfitted = await fittingAction("unfit", PRINTER_MODULE, 1);
  assert.equal(unfitted.revision, 2);
  assert.deepEqual(unfitted.modules, []);
  assert.equal(inventory.findItemById(PRINTER_MODULE).locationID, SHIP);
  const placementID = unfitted.cargoModules.find(source => source.itemID === String(PRINTER_CARGO)).placements[0]?.id;
  assert.ok(placementID);
  await assert.rejects(fittingAction("fit", FOREIGN_MODULE, 2, { placementID }), { code: "ASSEMBLY_FITTING_UNAVAILABLE" });
  await assert.rejects(fittingAction("fit", PRINTER_CARGO, 1, { placementID }), { code: "ASSEMBLY_FITTING_UNAVAILABLE" });
  await assert.rejects(fittingAction("fit", PRINTER_CARGO, 2, { placementID: "missing" }), { code: "ASSEMBLY_FITTING_UNAVAILABLE" });
  const fitted = await fittingAction("fit", PRINTER_CARGO, 2, { placementID });
  assert.equal(fitted.revision, 3);
  assert.equal(fitted.fittedItemID, fitted.modules[0].itemID);
  assert.equal(inventory.findItemById(Number(fitted.fittedItemID)).locationID, PRINTER);
  const on = await fittingAction("module_online", Number(fitted.fittedItemID), 3);
  assert.equal(on.modules[0].online, true);
  assert.equal(on.modules[0].effectiveOnline, false);
  const stopFittingWorker = registerSuiAssemblyStateRunner(async (id, operation) => {
    assert.equal(id, PRINTER);
    entities.get(PRINTER).position.x = 5001;
    return operation();
  });
  try {
    await assert.rejects(fittingAction("module_offline", Number(fitted.fittedItemID), 3), { code: "ASSEMBLY_OUT_OF_RANGE" });
    assert.equal(inventory.findItemById(Number(fitted.fittedItemID)).moduleState.online, true);
  } finally {
    stopFittingWorker();
    entities.get(PRINTER).position.x = 500;
  }
  const nodeFitting = read("assembly_fitting", NODE);
  assert.equal(nodeFitting.revision, 0);
  assert.deepEqual(nodeFitting.modules, []);
  assert.ok(!nodeFitting.compatibleModules.some(module => module.typeID === "95318"));
  assert.equal(read("assembly", ACTIVATING).assembly.state, "Unknown");
  assert.equal(read("assembly", REMOTE).assembly.canReadFuel, true);
  assert.equal(read("assembly", REMOTE).assembly.canRefuel, false);
  assert.equal(read("assembly_fuel", REMOTE).fuel.typeID, null);

  pilot.stationid = 60000001;
  assert.equal(read("assemblies").assemblies.length, 5);
  assert.equal(read("assembly_fuel", NODE).fuel.quantity, 0);
  assert.throws(() => read("assembly_fitting", NODE), { code: "ASSEMBLY_FITTING_UNAVAILABLE" });
  assert.throws(() => read("assembly_refuel_sources", NODE), { code: "ASSEMBLY_ACTION_UNAVAILABLE" });
  pilot.stationid = 0;

  assert.equal(read("assembly", NODE).assembly.canOnline, false);
  await assert.rejects(actOnSmartAssemblyWeb(pilot, NODE, "set_online"), { code: "ASSEMBLY_ACTION_UNAVAILABLE" });
  assert.equal(read("assembly", LOCAL).assembly.canOnline, true);
  assert.equal((await actOnSmartAssemblyWeb(pilot, LOCAL, "set_online")).assembly.state, "Online");
  assert.equal(deployment.readConstructionState(inventory.findItemById(LOCAL)).assemblyStatus, deployment.ASSEMBLY_STATUS_ONLINE);
  assert.equal((await actOnSmartAssemblyWeb(pilot, LOCAL, "set_offline")).assembly.state, "Offline");
  assert.equal(deployment.readConstructionState(inventory.findItemById(LOCAL)).assemblyStatus, deployment.ASSEMBLY_STATUS_OFFLINE);

  assert.deepEqual(read("assembly_refuel_sources", NODE).refuel.items.map(row => [row.itemID, row.quantity]), [[String(FUEL), 9]]);
  await assert.rejects(actOnSmartAssemblyWeb(pilot, NODE, "refuel", { [FUEL]: 2 }, SHIP + 1), { code: "ASSEMBLY_ACTION_UNAVAILABLE" });
  await assert.rejects(actOnSmartAssemblyWeb(pilot, NODE, "refuel", { [FOREIGN_FUEL]: 2 }, SHIP), { code: "CALL_REFUSED" });
  entities.get(NODE).position.x = 5001;
  assert.equal(read("assembly_fuel", NODE).fuel.quantity, 0);
  assert.throws(() => read("assembly_fitting", NODE), { code: "ASSEMBLY_OUT_OF_RANGE" });
  await assert.rejects(actOnSmartAssemblyWeb(pilot, NODE, "refuel", { [FUEL]: 2 }, SHIP), { code: "ASSEMBLY_OUT_OF_RANGE" });
  entities.get(NODE).position.x = 5000;

  let refreshed = false;
  const stopWorker = registerSuiAssemblyStateRunner(async (_id, operation) => {
    refreshed = true;
    return operation();
  });
  try {
    await assert.rejects(actOnSmartAssemblyWeb(pilot, NODE, "refuel", { [FUEL]: 2 }, SHIP, () => {
      if (refreshed) throw Object.assign(new Error("Session ended"), { code: "SESSION_NOT_FOUND" });
    }), { code: "SESSION_NOT_FOUND" });
    assert.equal(inventory.findItemById(FUEL).stacksize, 9);
  } finally { stopWorker(); }

  const deposited = await actOnSmartAssemblyWeb(pilot, NODE, "refuel", { [FUEL]: 2 }, SHIP);
  assert.equal(deposited.acknowledged, true);
  assert.equal(deposited.fuel.typeID, "88335");
  assert.equal(deposited.fuel.quantity, 2);
  assert.equal(inventory.findItemById(FUEL).stacksize, 7);

  let checks = 0;
  await assert.rejects(actOnSmartAssemblyWeb(pilot, NODE, "refuel", { [FUEL]: 1 }, SHIP, () => {
    if (++checks === 3) throw Object.assign(new Error("Session ended"), { code: "SESSION_NOT_FOUND" });
  }), { code: "REQUEST_UNCERTAIN" });
  assert.equal(read("assembly_fuel", NODE).fuel.quantity, 3);
  assert.equal(inventory.findItemById(FUEL).stacksize, 6);

  // EFIA's chain-backed controls use the held pilot's confirmed localnet
  // power path and the same range checks as local physical operations.
  const admin = require("../src/services/frontier/suiAssemblyAdmin");
  t.mock.method(admin, "canUseLocalSuiAssemblyPower", () => true);
  let pending = false;
  t.mock.method(admin, "isLocalSuiAssemblyPowerPending", (id: number) => id === NODE && pending);
  let outcome: "range-lost" | "pending" | "committed" = "range-lost";
  const applied: string[] = [];
  t.mock.method(admin, "executeLocalSuiAssemblyPower", async request => {
    assert.equal(request.session, pilot);
    assert.equal(request.characterID, OWNER);
    assert.equal(request.assemblyID, NODE);
    await Promise.resolve();
    if (outcome === "range-lost") entities.get(NODE).position.x = 5001;
    try { request.assertAccess(); }
    catch (error) { return { success: false, errorMsg: error.code }; }
    if (outcome === "pending") {
      pending = true;
      return { success: false, errorMsg: "TRANSACTION_PENDING" };
    }
    applied.push(request.action);
    deployment.reconcileSponsoredAssemblyState({ transactionUUID: `confirmed-${request.action}`, affected: [{
      assemblyID: NODE, ownerID: OWNER, typeID: 88092, targetStatus: request.action === "online" ? 2 : 1,
    }] });
    return { success: true, data: { gameCommitted: true } };
  });
  assert.equal(read("assembly", NODE).assembly.canOnline, true);
  assert.equal(read("assembly", REMOTE).assembly.canOnline, false);
  await assert.rejects(actOnSmartAssemblyWeb(pilot, NODE, "set_online"), { code: "ASSEMBLY_OUT_OF_RANGE" });
  entities.get(NODE).position.x = 5000;
  outcome = "pending";
  await assert.rejects(actOnSmartAssemblyWeb(pilot, NODE, "set_online"), { code: "ASSEMBLY_POWER_PENDING" });
  assert.equal(read("assembly", NODE).assembly.canOnline, false);
  assert.equal(read("assembly", NODE).assembly.state, "Offline");
  await assert.rejects(actOnSmartAssemblyWeb(pilot, NODE, "set_online"), { code: "ASSEMBLY_POWER_PENDING" });
  pending = false;
  outcome = "committed";
  assert.equal((await actOnSmartAssemblyWeb(pilot, NODE, "set_online")).assembly.state, "Online");
  assert.equal((await actOnSmartAssemblyWeb(pilot, NODE, "set_offline")).assembly.state, "Offline");
  assert.deepEqual(applied, ["online", "offline"]);

  const fuelRuntime = require("../src/services/frontier/networkNodeFuelRuntime");
  const deploymentKey = "first-fuel-localnet";
  const readEmptyChainFuel = () => fuelRuntime.projectSuiNetworkNodeFuel(NODE,
    { typeID: 0, quantity: 0, observedAtMs: Date.now() }, deploymentKey);
  readEmptyChainFuel();
  const powerIntent = { id: "pending-first-online", targetStatus: deployment.ASSEMBLY_STATUS_ONLINE };
  assert.equal(inventory.updateInventoryItem(NODE, item => ({ ...item,
    customInfo: JSON.stringify({
      ...JSON.parse(deployment._testing.writeConstructionState(item, {
        ...deployment.readConstructionState(item), assemblyStatus: deployment.ASSEMBLY_STATUS_ONLINE,
      }, false)),
      evejsSuiAssemblyStatusIntent: powerIntent,
    }),
  })).success, true);
  const awaitingFuel = read("assembly_refuel_sources", NODE);
  assert.equal(awaitingFuel.assembly.state, "Online");
  assert.equal(awaitingFuel.assembly.canRefuel, true);
  assert.equal(awaitingFuel.assembly.canOffline, false);
  assert.equal(awaitingFuel.fuel.quantity, 0);
  assert.equal(awaitingFuel.refuel.items[0]?.quantity, 6);

  // The chain still reports Offline, so a normal state refresh would stop at
  // the pending Online intent before allowing the first deposit.
  const stopRefuelWorker = registerSuiAssemblyStatesRunner(async (ids, operation, options) => {
    assert.deepEqual(ids, [NODE]);
    if (!options?.allowEmptyNetworkNodeRefuel) {
      throw Object.assign(new Error("Assembly state transition is pending"), { code: "ASSEMBLY_STATE_PENDING" });
    }
    readEmptyChainFuel();
    return operation();
  });
  try {
    const firstFuel = await actOnSmartAssemblyWeb(pilot, NODE, "refuel", { [FUEL]: 2 }, SHIP);
    assert.equal(firstFuel.acknowledged, true);
    assert.equal(firstFuel.fuel.quantity, 2);
    inventory.resetInventoryStoreForTests();
    assert.equal(inventory.findItemById(FUEL).stacksize, 4);
    const node = inventory.findItemById(NODE);
    assert.deepEqual(readSuiAssemblyStatusIntent(node), powerIntent);
    const fuelIntent = fuelRuntime.readSuiNetworkNodeFuelIntent(node);
    assert.equal(fuelIntent.typeID, 88335);
    assert.equal(fuelIntent.quantityDelta, 2);
    assert.equal(read("assembly_fuel", NODE).fuel.quantity, 2);
  } finally { stopRefuelWorker(); }
});
