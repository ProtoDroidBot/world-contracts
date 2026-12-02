const assert = require("node:assert/strict");
const test = require("node:test");

async function createChemistryWebFixture(t, characterID: number, shipID: number) {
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
  const systemID = 30000004, printerID = shipID + 1, printerType = 87119;
  const jobKey = `/3767371:facility:${printerID}`;
  const entities = new Map([[shipID, 82430], [printerID, printerType]].map(([itemID, typeID], index) => [itemID, {
    itemID, typeID, ownerID: characterID, position: { x: index * 100, y: 0, z: 0 },
    kind: itemID === shipID ? "ship" : "structure", entityInteractionScopeInvalid: false,
  }]));
  const scene = {
    getShipEntityForSession: () => entities.get(shipID),
    getVisibleEntitiesForSession: () => [...entities.values()].filter(entity => !entity.entityInteractionScopeInvalid),
    getCommandTimeEntitySurfaceDistance: (from, to) => Math.abs(from.position.x - to.position.x),
  };
  t.mock.method(space, "getSceneForSession", () => scene);
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));

  for (const table of ["characters", "items"]) assert.equal(store.ensureTable(table), true);
  const pilot = store.write("characters", `/${characterID}`, { characterID, accountId: 3, shipID, solarSystemID: systemID });
  assert.equal(pilot.success, true, pilot.errorMsg);
  function saveItem(values) {
    const item = inventory.buildInventoryItem({ ownerID: characterID, locationID: systemID, flagID: 0, singleton: 1, ...values });
    const saved = store.write("items", `/${item.itemID}`, item);
    assert.equal(saved.success, true, saved.errorMsg);
  }
  for (const { itemID, typeID, position } of entities.values()) {
    saveItem({ itemID, typeID, spaceState: { solarSystemID: systemID, position, mode: "STOP" },
      ...(itemID === printerID ? { customInfo: deployment._testing.writeConstructionState(null, {
        assemblyTypeID: typeID, ownerID: characterID, solarSystemID: systemID,
        assemblyStatus: deployment.ASSEMBLY_STATUS_ONLINE,
      }, false) } : {}) });
  }
  function saveFieldStorage(itemID: number, x: number, ownerID = characterID, visible = true) {
    const typeID = 87566;
    const position = { x, y: 0, z: 0 };
    entities.set(itemID, { itemID, typeID, ownerID, position, kind: "structure", entityInteractionScopeInvalid: !visible });
    saveItem({ itemID, typeID, ownerID, spaceState: { solarSystemID: systemID, position, mode: "STOP" },
      customInfo: deployment._testing.writeConstructionState(null, {
        assemblyTypeID: typeID, ownerID, solarSystemID: systemID, assemblyStatus: deployment.ASSEMBLY_STATUS_ONLINE,
      }, false),
    });
  }
  function saveCargo(...items: Record<string, unknown>[]) {
    for (const item of items) {
      saveItem({ locationID: shipID, flagID: inventory.ITEM_FLAGS.CARGO_HOLD, ...item });
    }
    assert.equal(store.flushAllSync().success, true);
    inventory.resetInventoryStoreForTests();
  }
  saveCargo();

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

  return { call, saveCargo, saveFieldStorage, inventory, store, jobKey, printerID, held, deployment };
}

test("3767371 Chemistry web previews and starts a paid job against reviewed ship cargo", async t => {
  const characterID = 140976734, shipID = 299976760;
  const { call, saveCargo, inventory, store, jobKey } = await createChemistryWebFixture(t, characterID, shipID);
  const { defaultProperties } = require("../src/services/frontier/data/chemistry3767371.json");
  const stackID = shipID + 2, foreignStackID = shipID + 3, carbonType = 96700;
  const carbon = { typeID: carbonType, chemistryVariant: { quantity: 8440.125, properties: defaultProperties[carbonType] } };
  saveCargo({ ...carbon, itemID: stackID }, { ...carbon, itemID: foreignStackID, ownerID: characterID + 1 });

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
  assert.equal(started.data.chemistry.lanes[0].job.optionalInputs, undefined);
  assert.equal(inventory.findItemById(stackID).chemistryVariant.quantity, 1.125);
  assert.equal(String(store.read("digitalChemistryState", jobKey).data.recipe_job_id), started.data.startedJobID);
});

test("3767371 Chemistry web reads and consumes required materials across nearby sources", async t => {
  const characterID = 140976758, shipID = 299976790;
  const { call, saveCargo, saveFieldStorage, inventory, store, jobKey } = await createChemistryWebFixture(t, characterID, shipID);
  const { defaultProperties } = require("../src/services/frontier/data/chemistry3767371.json");
  const [nearby, far, hidden, foreign, cargoStack, nearbyStack, farStack, hiddenStack, foreignStack] =
    [2, 3, 4, 5, 6, 7, 8, 9, 10].map(offset => shipID + offset);
  saveFieldStorage(nearby, 200);
  saveFieldStorage(far, 6000);
  saveFieldStorage(hidden, 300, characterID, false);
  saveFieldStorage(foreign, 400, characterID + 1);
  const storedStacks = [nearbyStack, farStack, hiddenStack, foreignStack];
  const carbonType = 96700;
  const carbon = (itemID, quantity) => ({ itemID, typeID: carbonType,
    chemistryVariant: { quantity, properties: defaultProperties[carbonType] },
  });
  saveCargo(carbon(cargoStack, 4000.125), ...[nearby, far, hidden, foreign].map((locationID, i) =>
    ({ ...carbon(storedStacks[i], 5000), locationID, flagID: 0 })));

  const stackIDs = [cargoStack, ...storedStacks];
  const snapshot = () => stackIDs.map(itemID => structuredClone(inventory.findItemById(itemID)));
  const before = snapshot();
  assert.equal((await call("mode", { mode: "chemistry" })).status, 200);
  const detail = await call("detail", {});
  assert.equal(detail.status, 200, detail.data?.message);
  const candidates = detail.data.chemistry.inputItems;
  assert.ok(Array.isArray(candidates));
  assert.deepEqual(candidates.map(row => row.itemID).sort(), [cargoStack, nearbyStack].map(String));
  const cargo = candidates.find(row => row.itemID === String(cargoStack));
  const storage = candidates.find(row => row.itemID === String(nearbyStack));
  assert.deepEqual([cargo, storage].map(({ typeID, quantity, quantityKind }) => [typeID, quantity, quantityKind]), [
    [String(carbonType), 4000.125, "continuous"], [String(carbonType), 5000, "continuous"],
  ]);
  assert.ok(cargo.sourceName?.trim());
  assert.ok(storage.sourceName?.trim());
  assert.notEqual(cargo.sourceName, storage.sourceName);
  assert.deepEqual(snapshot(), before);
  assert.equal(store.read("digitalChemistryState", jobKey).success, false);

  const args = { laneID: 1, recipeID: "31", requestedMultiplier: 2 };
  const previewInput = (...ids: number[]) => call("recipe-preview", { ...args, inputItems: { 0: ids.map(String) } });
  for (const unavailable of [farStack, hiddenStack, foreignStack]) {
    assert.equal((await previewInput(cargoStack, unavailable)).status, 409);
  }
  const preview = await previewInput(cargoStack, nearbyStack);
  assert.equal(preview.status, 200, preview.data?.message);
  assert.equal(preview.data.preview.inputs[0].consumed, 8440);
  assert.deepEqual(snapshot(), before);

  const moved = inventory.updateInventoryItem(nearbyStack,
    item => ({ ...item, locationID: shipID, flagID: inventory.ITEM_FLAGS.CARGO_HOLD }), { durable: true });
  assert.equal(moved.success, true, moved.errorMsg);
  const movedSnapshot = snapshot();
  const stale = await call("recipe-start", { previewID: preview.data.previewID });
  assert.equal(stale.status, 409, stale.data?.message);
  assert.equal(stale.data.error, "INDUSTRY_RECIPE_REVIEW_REQUIRED");
  assert.deepEqual(snapshot(), movedSnapshot);
  assert.equal(store.read("digitalChemistryState", jobKey).success, false);

  const restored = inventory.updateInventoryItem(nearbyStack, item => ({ ...item, locationID: nearby, flagID: 0 }), { durable: true });
  assert.equal(restored.success, true, restored.errorMsg);
  const reviewed = await previewInput(cargoStack, nearbyStack);
  assert.equal(reviewed.status, 200, reviewed.data?.message);
  const started = await call("recipe-start", { previewID: reviewed.data.previewID });
  assert.equal(started.status, 200, started.data?.message);
  assert.equal(started.data.chemistry.lanes[0].job.recipe_job_id, started.data.startedJobID);
  const after = snapshot();
  assert.deepEqual(after.slice(0, 2).map(row => row.locationID), [shipID, nearby]);
  const remaining = after.slice(0, 2).map(row => row.chemistryVariant.quantity);
  assert.ok(remaining[0] < 4000.125);
  assert.ok(remaining[1] < 5000);
  assert.ok(Math.abs(remaining[0] + remaining[1] - 560.125) < 1e-6);
  assert.deepEqual(after.slice(2), before.slice(2));
});

test("3767371 Chemistry web offers optional inputs only while a fitted upgrade is powered", async t => {
  const characterID = 140976746, shipID = 299976770;
  const { call, saveCargo, saveFieldStorage, inventory, store, jobKey, printerID, held, deployment } =
    await createChemistryWebFixture(t, characterID, shipID);
  const fittings = require("../src/services/frontier/smartAssemblyFittingRuntime");
  const { OPTIONAL_INPUT_UPGRADE_3712181: upgrade } = require("../src/services/frontier/optionalInputUpgrade3712181");
  const { defaultProperties } = require("../src/services/frontier/data/chemistry3767371.json");
  const [moduleID, cinderwrackID, siliconID, carbonID, foreignID, storageID, storedSiliconID] =
    [2, 3, 4, 5, 6, 7, 8].map(offset => shipID + offset);
  const siliconType = 77803, carbonType = 96700;
  saveFieldStorage(storageID, 200);
  saveCargo(
    { itemID: moduleID, typeID: upgrade.typeID, singleton: 0, quantity: 1 },
    { itemID: cinderwrackID, typeID: 95345, singleton: 0, quantity: 2 },
    { itemID: siliconID, typeID: siliconType, singleton: 0, quantity: 5 },
    { itemID: carbonID, typeID: carbonType, chemistryVariant: { quantity: 5.125, properties: defaultProperties[carbonType] } },
    { itemID: foreignID, typeID: siliconType, singleton: 0, quantity: 5, ownerID: characterID + 1 },
    { itemID: storedSiliconID, typeID: siliconType, singleton: 0, quantity: 5, locationID: storageID, flagID: 0 },
  );
  assert.equal((await call("mode", { mode: "chemistry" })).status, 200);

  const args = { laneID: 1, recipeID: "1512", requestedMultiplier: 1,
    inputItems: { 0: [String(cinderwrackID)], 1: [String(siliconID)] } };
  const selection = { moduleItemID: String(moduleID), itemID: String(siliconID), quantity: 2 };
  const enhancedArgs = { ...args, optionalInputs: [selection] };
  const detailsWithoutSlots = async () => {
    const detail = await call("detail", {});
    assert.equal(detail.status, 200, detail.data?.message);
    assert.deepEqual(detail.data.chemistry.optionalInputSlots, []);
    assert.deepEqual(detail.data.chemistry.optionalInputItems, []);
  };
  await detailsWithoutSlots();
  assert.equal((await call("recipe-preview", enhancedArgs)).status, 409, "an upgrade in cargo cannot supply a slot");

  function setAssemblyStatus(assemblyStatus) {
    const changed = inventory.updateInventoryItem(printerID, item => ({ ...item,
      customInfo: deployment._testing.writeConstructionState(item, { ...deployment.readConstructionState(item), assemblyStatus }, false),
    }), { durable: true });
    assert.equal(changed.success, true, changed.errorMsg);
  }
  setAssemblyStatus(deployment.ASSEMBLY_STATUS_OFFLINE);
  const fitted = await fittings.commitSmartAssemblyFittingDraft(held, printerID, [{ op: "add", itemID: moduleID,
    typeID: upgrade.typeID, partID: 0, position: { x: 0, y: 0, z: 0 }, rotation: { x: 0, y: 0, z: 0, w: 1 } }], 0);
  assert.equal(fitted.success, true, JSON.stringify(fitted.diagnostics));
  setAssemblyStatus(deployment.ASSEMBLY_STATUS_ONLINE);
  await detailsWithoutSlots();
  assert.equal((await call("recipe-preview", enhancedArgs)).status, 409, "an offline module cannot supply a slot");

  async function toggleModule(online: boolean) {
    const result = await fittings.setSmartAssemblyModuleOnlineState(held, printerID, moduleID, online);
    assert.equal(result.success, true, result.errorMsg);
  }
  await toggleModule(true);
  const detail = await call("detail", {});
  assert.equal(detail.status, 200, detail.data?.message);
  assert.deepEqual(detail.data.chemistry.optionalInputSlots, [{ moduleItemID: String(moduleID) }]);
  const candidates = detail.data.chemistry.optionalInputItems;
  assert.deepEqual(candidates.find(item => item.itemID === String(siliconID)), {
    itemID: String(siliconID), typeID: String(siliconType), quantity: 5, quantityKind: "discrete",
  });
  assert.deepEqual(candidates.find(item => item.itemID === String(carbonID)), {
    itemID: String(carbonID), typeID: String(carbonType), quantity: 5.125, quantityKind: "continuous",
  });
  assert.equal(candidates.some(item => item.itemID === String(foreignID)), false);
  assert.equal(candidates.some(item => item.itemID === String(storedSiliconID)), false);
  const requiredCandidates = detail.data.chemistry.inputItems;
  assert.ok(Array.isArray(requiredCandidates));
  const storedSilicon = requiredCandidates.find(item => item.itemID === String(storedSiliconID));
  assert.equal(storedSilicon?.quantity, 5);
  assert.equal(storedSilicon?.quantityKind, "discrete");
  const storedSelection = { ...selection, itemID: String(storedSiliconID) };
  assert.equal((await call("recipe-preview", { ...args, optionalInputs: [storedSelection] })).status, 409);
  const foreignSelection = { ...selection, itemID: String(foreignID) };
  assert.equal((await call("recipe-preview", { ...args, optionalInputs: [foreignSelection] })).status, 409);
  assert.equal((await call("recipe-preview", { ...args, optionalInputs: [{ ...selection, itemID: siliconID }] })).status, 400);
  assert.equal((await call("recipe-preview", { ...args, optionalInputs: [{ ...selection, quantity: 4 }] })).status, 409,
    "combined required and optional debits cannot overdraw one stack");

  const preview = await call("recipe-preview", enhancedArgs);
  assert.equal(preview.status, 200, preview.data?.message);
  assert.deepEqual(preview.data.preview.optional_inputs, [{ module_item_id: String(moduleID), item_id: String(siliconID),
    type_id: String(siliconType), quantity: 2, quantity_kind: "discrete" }]);
  const stats = [{ name: "Mining amount", base_value: 13, value: 14.499334 }];
  assert.deepEqual(preview.data.preview.optional_stats, stats);

  const quantity = itemID => {
    const item = inventory.findItemById(itemID);
    return item.chemistryVariant?.quantity ?? item.stacksize;
  };

  await toggleModule(false);
  const stale = await call("recipe-start", { previewID: preview.data.previewID });
  assert.equal(stale.status, 409, stale.data?.message);
  assert.equal(quantity(cinderwrackID), 2);
  assert.equal(quantity(siliconID), 5);
  assert.equal(store.read("digitalChemistryState", jobKey).success, false);

  await toggleModule(true);
  const reviewed = await call("recipe-preview", enhancedArgs);
  assert.equal(reviewed.status, 200, reviewed.data?.message);
  const started = await call("recipe-start", { previewID: reviewed.data.previewID });
  assert.equal(started.status, 200, started.data?.message);
  assert.equal(quantity(cinderwrackID), 1);
  assert.equal(quantity(siliconID), 1);
  const paidSelections = [{ ...selection, typeID: String(siliconType) }];
  assert.deepEqual(started.data.chemistry.lanes[0].job.optionalInputs, paidSelections);
  assert.equal(store.read("digitalChemistryState", jobKey).data.frozen_plan.outputs[0].properties[183], 14.499334);

  await toggleModule(false);
  const afterPayment = await call("detail", {});
  assert.equal(afterPayment.status, 200, afterPayment.data?.message);
  assert.deepEqual(afterPayment.data.chemistry.optionalInputSlots, []);
  assert.deepEqual(afterPayment.data.chemistry.lanes[0].job.optionalInputs, paidSelections);
  assert.deepEqual(afterPayment.data.chemistry.lanes[0].job.optionalStats, stats);
});
