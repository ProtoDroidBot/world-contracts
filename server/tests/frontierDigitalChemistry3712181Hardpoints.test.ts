const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { resolve } = require("node:path");
const test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";
const db = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const registry = require("../src/services/inventory/itemTypeRegistry");
const creation = require("../src/services/frontier/creationRuntime");
const CreationService = require("../src/services/frontier/creationService");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const { CHEMISTRY_CYCLE_CONTROLLER_TYPE_ID } = require("../src/services/frontier/digitalChemistry3712181Hardpoints");
const { resolveEntityEmSignatureMultiplier } = require("../src/services/frontier/scanningRuntime");
const catalog = require("../src/services/frontier/data/chemistry3712181.json");
const { typeID: OVERCLOCKER_TYPE_ID } = require("../src/services/frontier/data/creationOverclocker3712181.json");
const PILOT_FLAG = "EVEJS_FRONTIER_CHEMISTRY_HARDPOINT_PILOT";
const realNow = Date.now;
const clock = { now: realNow() };
test.before(() => test.mock.method(Date, "now", () => clock.now));
test.after(() => test.mock.restoreAll());

function setupFittedEmergencyPrinter(t, owner, ship, attachmentTypeID = CHEMISTRY_CYCLE_CONTROLLER_TYPE_ID) {
  const previousFlag = process.env[PILOT_FLAG];
  process.env[PILOT_FLAG] = "1";
  t.after(() => {
    if (previousFlag === undefined) delete process.env[PILOT_FLAG];
    else process.env[PILOT_FLAG] = previousFlag;
    registry._setEntriesForTests(null);
  });
  const printer = ship + 1, controller = ship + 2;
  const station = 64000001, hangarFlag = inventory.ITEM_FLAGS.HANGAR, cargoFlag = inventory.ITEM_FLAGS.CARGO_HOLD;
  const session = { characterID: owner, charid: owner, shipid: ship, stationid: station, locationid: station,
    sendNotification() {} };
  clock.now = realNow();
  const shipType = { typeID: 95735, categoryID: 6, groupID: 0, name: "Test ship", capacity: 100 };
  const controllerType = registry.resolveItemByTypeID(attachmentTypeID);
  assert.ok(controllerType, "the dev catalog registers a usable hardpoint item type");
  const types = [...catalog.types, shipType, controllerType];
  for (const table of ["creationTemplates", "characters", "items"]) db.ensureTable(table);
  const write = (table, path, value) => assert.equal(db.write(table, path, value).success, true);
  const modules = [{ itemID: printer, typeID: 95302 }];
  const interiorPlacements = [{ itemID: printer, partID: 0, x: 1, y: 6, z: 0 }];
  const generator = attachmentTypeID === OVERCLOCKER_TYPE_ID ? { itemID: ship + 3, typeID: 95318 } : null;
  if (generator) {
    types.push({ typeID: generator.typeID, categoryID: 7, name: "Emergency Power Generator" });
    modules.push(generator);
    interiorPlacements.push({ itemID: generator.itemID, partID: 1, x: 1, y: 0, z: 0 });
  }
  registry._setEntriesForTests(types);
  // The Emergency Printer in the build's 95735 template occupies this placement.
  const parts = { 0: { type_id: 97291, position: [-0.01610000059, 5.489076614, 5.280800343], rotation: [0, 0, 0, 1] },
    1: { type_id: 97304, position: [0, 0, -2.881009817], rotation: [0, 0, 0, 1] } };
  write("creationTemplates", "/templates", [{ typeID: shipType.typeID, parts }]);
  require("../src/services/frontier/creationStaticData").resetCreationStaticDataForTests();
  write("characters", "/" + owner, { characterID: owner, accountId: owner, stationID: station, shipID: ship });
  const customInfo = JSON.stringify({ [creation.CREATION_STATE_KEY]: {
    templateTypeID: shipType.typeID, modules, interiorPlacements,
  } });
  function seed(itemID, typeID, locationID, flagID, options) {
    write("items", "/" + itemID, inventory.buildInventoryItem({ ownerID: owner, itemID, typeID, locationID, flagID, ...options }));
  }
  seed(ship, shipType.typeID, station, hangarFlag, { singleton: 1, customInfo });
  seed(printer, 95302, ship, creation.CREATION_FITTING_FLAG_ID, { singleton: 1, moduleState: { online: false } });
  if (generator) seed(generator.itemID, generator.typeID, ship, creation.CREATION_FITTING_FLAG_ID,
    { singleton: 1, moduleState: { online: true } });
  seed(controller, attachmentTypeID, ship, cargoFlag, { quantity: 2 });
  function order(recipeID, inputOffset, batch) {
    const recipe = catalog.recipes.find(entry => entry.recipe_id === recipeID);
    const input_item_ids = Object.fromEntries(recipe.inputs.map(input => {
      const itemID = ship + inputOffset + input.index;
      seed(itemID, input.typeID, station, hangarFlag, { quantity: input.quantity * 5 });
      return [input.index, [itemID]];
    }));
    return { recipe_id: recipeID, input_item_ids, requested_multiplier: batch };
  }
  const repairOrder = order(80, 10, 3);
  const laserOrder = order(82, 20, 1);
  const optionalItem = ship + 30;
  seed(optionalItem, 89259, ship, cargoFlag, { quantity: 10 });
  repairOrder["optional_input_item_id"] = optionalItem;
  assert.equal(db.flushAllSync().success, true);
  inventory.resetInventoryStoreForTests();

  const chemistryAccess = require("../src/services/frontier/digitalChemistry3712181Access");
  const resolveChemistryAccess = chemistryAccess.resolveChemistryAccess;
  const optionalModule = ship + 40;
  t.mock.method(chemistryAccess, "resolveChemistryAccess", (...args) => {
    const access = resolveChemistryAccess(...args);
    if (args[1] === printer) access.optionalInputModuleIDs = [optionalModule];
    return access;
  });
  const service = new CreationService();
  const edit = (operation, revision, sourceItemID = null) => unwrapMarshalValue(service.Handle_edit_chemistry_hardpoint(
    [ship, printer, "controller", operation, revision, sourceItemID], session));
  const trySetOnline = online => creation.setCreationModuleOnlineState(
    inventory.findItemById(ship), owner, printer, online, session);
  const setOnline = online => {
    const result = trySetOnline(online);
    assert.equal(result.success, true, result.errorMsg);
  };
  const invoke = (action, args = {}) => unwrapMarshalValue(service.Handle_activate_ability(
    [ship, printer, `digital_chemistry_${action}`], session, { type: "dict", entries: Object.entries(args) }));
  const destination = { destination_id: station, destination_flag_id: hangarFlag };
  return { printer, controller, session, clock, shipType, controllerType, repairOrder, laserOrder, optionalItem, optionalModule,
    edit, trySetOnline, setOnline, invoke, destination };
}

test("a fitted Cycle Controller changes preview and the paid duration survives a server restart", t => {
  const owner = 140971851, ship = 299971851;
  const { printer, controller, session, clock, shipType, controllerType, repairOrder, laserOrder, optionalItem, optionalModule,
    edit, trySetOnline, setOnline, invoke, destination } = setupFittedEmergencyPrinter(t, owner, ship);
  const isStaleQuote = error => error.machoErrorResponse?.payload.header[1][0] === "DigitalChemistryPlanError_HardpointPreviewRequired";

  setOnline(true);
  const base = invoke("preview", repairOrder);
  assert.equal(base.plan.duration, 960);
  assert.equal(base.hardpoint, undefined);
  assert.equal(edit("install", 0, controller).success, false);
  setOnline(false);
  const installed = edit("install", 0, controller);
  assert.equal(installed.success, true, JSON.stringify(installed));
  assert.equal(inventory.findItemById(controller).stacksize, 1);
  const [part] = inventory.listContainerItems(owner, printer);
  assert.equal(part.typeID, CHEMISTRY_CYCLE_CONTROLLER_TYPE_ID);
  assert.equal(part.singleton, 1);
  assert.equal(edit("remove", 0).success, false, "the committed install invalidates earlier fitting revisions");
  setOnline(true);
  const preview = invoke("preview", repairOrder);
  assert.deepEqual(preview.plan, { ...base.plan, duration: 864 });
  assert.equal(preview.hardpoint.base_run_seconds, 320);
  assert.equal(preview.hardpoint.run_seconds, 288);
  assert.equal(invoke("preview", laserOrder).plan.duration, 54);
  assert.throws(() => invoke("start", { ...repairOrder, ...destination }), isStaleQuote);
  assert.throws(() => invoke("start", { ...repairOrder, ...destination, requested_multiplier: 2,
    hardpoint_quote: preview.hardpoint.quote }), isStaleQuote);
  const slots = { ...repairOrder, optional_input_item_id: null,
    optional_input_slots: [{ module_item_id: optionalModule, item_id: optionalItem, quantity: 6 }] };
  const pluralPreview = invoke("preview", slots);
  assert.equal(pluralPreview.plan.duration, preview.plan.duration);
  assert.equal(pluralPreview.plan.optional_inputs[0].quantity, 6);
  assert.throws(() => invoke("start", { ...slots, ...destination,
    hardpoint_quote: preview.hardpoint.quote }), isStaleQuote);
  assert.equal(inventory.findItemById(repairOrder.input_item_ids[0][0]).stacksize, 5);
  assert.equal(inventory.findItemById(optionalItem).stacksize, 10);

  const paid = invoke("start", { ...repairOrder, ...destination, hardpoint_quote: preview.hardpoint.quote });
  assert.equal(paid.run_seconds, 288);
  assert.deepEqual(paid.frozen_plan, preview.plan);
  assert.equal(paid.end_time - paid.start_time, 8_640_000_000n);
  assert.equal(paid.chemistryHardpoint, undefined);
  assert.equal(inventory.findItemById(optionalItem).stacksize, 4);
  assert.equal(trySetOnline(false).errorMsg, "CHEMISTRY_HARDPOINT_JOB_ACTIVE");
  assert.equal(edit("remove", 1).success, false, "a paid job blocks controller removal");

  const restart = spawnSync(process.execPath, ["--require", require.resolve("./helpers/isolatedGameStore"), "-e", `
    const assert = require("node:assert/strict");
    const { ship, printer, session, destination, shipType, startedAt, jobID, partID, optionalItem, flag, controllerType,
      laserOrder } =
      JSON.parse(process.argv[1]);
    assert.equal(process.env[flag], "0");
    session.sendNotification = () => {};
    const db = require("./server/src/gameStore");
    const itemStore = require("./server/src/services/inventory/itemStore");
    const registry = require("./server/src/services/inventory/itemTypeRegistry");
    const catalog = require("./server/src/services/frontier/data/chemistry3712181.json");
    const creation = require("./server/src/services/frontier/creationRuntime");
    const CreationService = require("./server/src/services/frontier/creationService");
    const { unwrapMarshalValue } = require("./server/src/services/_shared/serviceHelpers");
    const { createDigitalChemistry3712181Runtime } = require("./server/src/services/frontier/digitalChemistry3712181Runtime");
    registry._setEntriesForTests([...catalog.types, shipType, controllerType]);
    let now = startedAt + 289_000;
    const runtime = createDigitalChemistry3712181Runtime({ now: () => now, timers: false });
    const facility = runtime.forFacility(session, printer, ship);
    assert.equal(facility.previewFitted(82, laserOrder.input_item_ids, 1).plan.duration, 60);
    const saved = facility.getFacilityJob();
    assert.equal(saved.recipe_job_id, jobID);
    assert.equal(saved.run_seconds, 288);
    assert.equal(saved.frozen_plan.duration, 864);
    const durable = db.read("digitalChemistryState", "/3712181:facility:" + printer).data;
    assert.equal(durable.chemistryHardpoint.typeID, controllerType.typeID);
    assert.equal(durable.chemistryHardpoint.durationFactorBps, 9000);
    assert.equal(durable.chemistryHardpoint.runSeconds, 288);
    const stopped = facility.discontinue();
    assert.equal(stopped.runs_produced, 2, "run two began after the adjusted 288-second boundary");
    assert.equal(BigInt(stopped.end_time) - BigInt(stopped.start_time), 5_760_000_000n);
    now = startedAt + 576_000;
    const result = facility.complete(destination.destination_id, destination.destination_flag_id);
    assert.equal(result.state, 4);
    assert.equal(result.runs_produced, 2);
    assert.equal(itemStore.findItemById(result.minted_item_ids[0]).chemistryVariant.quantity, 2);
    assert.equal(itemStore.findItemById(result.refunded_item_ids.optional).stacksize, 2);
    assert.equal(itemStore.findItemById(optionalItem).stacksize, 4);
    assert.equal(facility.getFacilityJob(), null);
    assert.equal(itemStore.findItemById(partID).locationID, printer);
    assert.equal(creation.setCreationModuleOnlineState(itemStore.findItemById(ship), session.characterID,
      printer, false, session).success, true);
    const service = new CreationService();
    const removed = unwrapMarshalValue(service.Handle_edit_chemistry_hardpoint(
      [ship, printer, "controller", "remove", 1, null], session));
    assert.equal(removed.success, true, JSON.stringify(removed));
    const returned = itemStore.findItemById(partID);
    assert.equal(returned.locationID, ship);
    assert.equal(returned.flagID, itemStore.ITEM_FLAGS.CARGO_HOLD);
    db._closeSqliteForTests();
    db._shutdownPersistenceWorkerForTests();
  `, JSON.stringify({ ship, printer, session, destination, shipType, startedAt: clock.now, jobID: paid.recipe_job_id,
    partID: part.itemID, optionalItem, flag: PILOT_FLAG, controllerType, laserOrder })], {
    cwd: resolve(__dirname, "../.."), env: { ...process.env, [PILOT_FLAG]: "0" }, encoding: "utf8",
  });
  assert.equal(restart.status, 0, restart.stderr || restart.stdout || restart.error?.message);
});

test("Cycle Controller EM buildup requires fitted, powered Chemistry work on the parent Creation", t => {
  const owner = 140971891, ship = 299971891;
  const { printer, controller, session, clock, shipType, repairOrder, laserOrder, edit, trySetOnline, setOnline, invoke, destination }
    = setupFittedEmergencyPrinter(t, owner, ship);
  const entity = { kind: "ship", itemID: ship, ownerID: owner, typeID: shipType.typeID, categoryID: 6,
    passiveDerivedState: { attributes: { 6094: 100 } } };
  // Use a distinct scene clock to prove that production uses server wall time.
  const sample = () => resolveEntityEmSignatureMultiplier(entity, 1_000, clock.now);
  const expectSignature = (expected, message) => assert.ok(Math.abs(sample() - expected) < 0.000001, message);
  const setShipPoweredOff = poweredOff => assert.equal(creation.setCreationPowerState(
    inventory.findItemById(ship), owner, poweredOff, session).success, true);

  setOnline(true);
  invoke("start", { ...laserOrder, ...destination });
  clock.now += 10_000;
  expectSignature(1, "an online printer without a controller does not increase signature");
  setOnline(false);
  setOnline(true);
  clock.now += 50_000;
  invoke("complete", destination);
  setOnline(false);
  assert.equal(edit("install", 0, controller).success, true);
  setOnline(true);
  clock.now += 10_000;
  expectSignature(1, "an idle controller does not increase signature");

  const preview = invoke("preview", repairOrder);
  invoke("start", { ...repairOrder, ...destination, hardpoint_quote: preview.hardpoint.quote });
  const startedAt = clock.now;
  clock.now += 2_000;
  expectSignature(1.01, "the first observation measures work since the committed job start");
  clock.now += 8_000;
  expectSignature(1.05, "the controller adds 0.5 raw EM units per second");

  assert.equal(trySetOnline(false).errorMsg, "CHEMISTRY_HARDPOINT_JOB_ACTIVE");
  assert.equal(inventory.findItemById(printer).moduleState.online, true);
  clock.now += 2_000;
  expectSignature(1.06, "a rejected power toggle leaves the fitted job and its ramp intact");

  setShipPoweredOff(true);
  clock.now += 10_000;
  expectSignature(1, "an unpowered ship clears the controller contribution");
  setShipPoweredOff(false);
  clock.now += 2_000;
  expectSignature(1.01, "the parent does not accumulate signature while powered off");

  process.env[PILOT_FLAG] = "0";
  expectSignature(1, "disabling the pilot suppresses the running controller's contribution");
  setOnline(false);
  setOnline(true);
  process.env[PILOT_FLAG] = "1";

  const { job: stopping } = invoke("discontinue");
  assert.equal(stopping.runs_produced, 1);
  clock.now = startedAt + 287_000;
  assert.equal(trySetOnline(false).errorMsg, "CHEMISTRY_HARDPOINT_JOB_ACTIVE", "the final paid run still has work to do");
  expectSignature(1.3, "the last paid run keeps working and the contribution caps at 30 raw units");
  clock.now += 1_000;
  expectSignature(1, "the ramp ends at the job deadline without requiring a job refresh");
  assert.equal(db.read("digitalChemistryState", `/3712181:facility:${printer}`).data.state, stopping.state,
    "passive scanning does not advance or save the job");
  setOnline(false);
  assert.equal(inventory.findItemById(printer).moduleState.online, false);
  setOnline(true);
  assert.ok(invoke("list_jobs").job, "the output is still awaiting withdrawal");
  clock.now += 30_000;
  expectSignature(1, "ready output does not build or retain the signature bonus");
  invoke("complete", destination);
});

test("a fitted Cycle Controller holds printer power during a saved legacy Industry cycle", t => {
  const owner = 140971941, ship = 299971941;
  const { printer, controller, clock, edit, trySetOnline, setOnline } = setupFittedEmergencyPrinter(t, owner, ship);
  assert.equal(edit("install", 0, controller).success, true);
  setOnline(true);

  // Paid legacy cycles remain recoverable after new work moves to Chemistry.
  const { INDUSTRY_INFO_KEY, parseCustomInfo } = require("../src/services/frontier/industryBlueprints");
  const startedAt = clock.now;
  const endAt = startedAt + 30_000;
  function saveProduction(state) {
    const production = { version: 1, jobID: 1, state, requestedRuns: 2, completedRuns: 0,
      runStartedAtMs: startedAt, runEndAtMs: endAt, stopReason: null };
    assert.equal(inventory.updateInventoryItem(printer, item => ({ ...item,
      customInfo: JSON.stringify({ ...parseCustomInfo(item.customInfo),
        [INDUSTRY_INFO_KEY]: { lanes: { 1: { production } }, production } }),
    })).success, true);
  }
  saveProduction("RUNNING");
  assert.equal(trySetOnline(false).errorMsg, "CHEMISTRY_HARDPOINT_JOB_ACTIVE");
  saveProduction("DISCONTINUING");
  clock.now = endAt - 1;
  assert.equal(trySetOnline(false).errorMsg, "CHEMISTRY_HARDPOINT_JOB_ACTIVE");
  clock.now = endAt;
  setOnline(false);
});

test("an overclocked Chemistry job consumes its quoted duration in supplied generator work", t => {
  const owner = 140971981, ship = 299971981;
  const { printer, controller: attachment, session, clock, repairOrder, edit, setOnline, invoke, destination } =
    setupFittedEmergencyPrinter(t, owner, ship, OVERCLOCKER_TYPE_ID);
  const { createDigitalChemistry3712181Runtime, hasPoweredOverclockedChemistryWork } =
    require("../src/services/frontier/digitalChemistry3712181Runtime");
  const liveStartMs = 10_000;
  let suppliedMs = 9_900;
  let powered = false;
  t.mock.method(creation, "getCreationOverclockerPowerState", () => ({ powered, overclockerModuleIDs: [printer] }));
  t.mock.method(creation, "getCreationOverclockerWorkMs", (_ship, _moduleID, includeLive) =>
    includeLive ? liveStartMs : suppliedMs);
  const installed = edit("install", 0, attachment);
  assert.equal(installed.success, true, JSON.stringify(installed));
  assert.equal(inventory.listContainerItems(owner, printer)[0].typeID, OVERCLOCKER_TYPE_ID);
  setOnline(true);
  const order = { ...repairOrder, requested_multiplier: 2 };
  const needsPower = (error: any) => error.machoErrorResponse?.payload.header[1][0] ===
    "DigitalChemistryFacilityError_OverclockerPowerRequired";
  assert.throws(() => invoke("preview", order), needsPower);
  powered = true;
  const preview = invoke("preview", order);
  assert.equal(preview.plan.duration, 160);
  assert.equal(preview.hardpoint.type_id, OVERCLOCKER_TYPE_ID);
  assert.equal(preview.hardpoint.name, "Overclocker");
  assert.equal(preview.hardpoint.base_run_seconds, 320);
  assert.equal(preview.hardpoint.run_seconds, 80);
  assert.equal(preview.hardpoint.power_grid_mw, 5);
  const start = () => invoke("start", { ...order, ...destination, hardpoint_quote: preview.hardpoint.quote });
  powered = false;
  assert.throws(start, needsPower, "losing power after preview cannot debit the quoted inputs");
  assert.equal(inventory.findItemById(order.input_item_ids[0][0]).stacksize, 5);
  powered = true;
  const job = start();
  assert.equal(job.run_seconds, 80);
  assert.deepEqual(job.frozen_plan, preview.plan);
  const saved = db.read("digitalChemistryState", `/3712181:facility:${printer}`).data;
  assert.equal(saved.chemistryHardpoint.kind, "overclocker");
  assert.deepEqual(saved.overclockerWork, { shipID: ship, startedPoweredMs: liveStartMs });
  assert.equal(edit("remove", 1).success, false);
  assert.equal(hasPoweredOverclockedChemistryWork(printer, clock.now), true);

  suppliedMs = liveStartMs + 40_000;
  clock.now += 40_000;
  powered = false;
  clock.now += 300_000;
  assert.equal(hasPoweredOverclockedChemistryWork(printer, clock.now), false);
  const reopened = createDigitalChemistry3712181Runtime({ now: () => clock.now, timers: false });
  const facility = reopened.forFacility(session, printer, ship);
  assert.equal(facility.getFacilityJob().run_seconds, 80);
  assert.throws(() => facility.complete(destination.destination_id, destination.destination_flag_id),
    { code: "DigitalChemistryJobError_TimerNotReached" });

  process.env[PILOT_FLAG] = "0";
  powered = true;
  suppliedMs += 119_999;
  clock.now += 119_999;
  assert.equal(reopened.hasPoweredOverclockedWork(printer, clock.now), true);
  assert.throws(() => facility.complete(destination.destination_id, destination.destination_flag_id),
    { code: "DigitalChemistryJobError_TimerNotReached" });
  suppliedMs += 1;
  clock.now += 1;
  assert.equal(reopened.hasPoweredOverclockedWork(printer, clock.now), false);
  const result = facility.complete(destination.destination_id, destination.destination_flag_id);
  assert.equal(result.state, 4);
  assert.equal(inventory.findItemById(result.minted_item_ids[0]).chemistryVariant.quantity, 2);
});
