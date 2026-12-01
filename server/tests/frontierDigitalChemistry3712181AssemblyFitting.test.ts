import assert = require("node:assert/strict");
import test = require("node:test");

const target3767371 = process.env.EVEJS_CLIENT_BUILD_PROFILE === "frontier-3767371";
const build = target3767371 ? 3767371 : 3712181;
process.env.EVEJS_CLIENT_BUILD_PROFILE = `frontier-${build}`;
if (target3767371) process.env.EVEJS_FRONTIER_3767371_RETAIL_CHEMISTRY_ENABLED = "true";

const db = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const creation = require("../src/services/frontier/creationRuntime");
const CreationService = require("../src/services/frontier/creationService");
const {
  getConfiguredDigitalChemistryRuntime,
  getActiveDigitalChemistryJobForFacility,
} = require("../src/services/frontier/digitalChemistry3712181Runtime");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const { registerSuiAssemblyStateRunner, registerSuiAssemblyStatesRunner } = require("../src/services/frontier/suiAssemblyState");
const space = require("../src/space/runtime");
const catalog = require(`../src/services/frontier/data/chemistry${build}.json`);
const historical = require("../src/services/frontier/industryStaticData.json");

test("an assembly-fitted Emergency Printer runs its native recipes through Creation abilities", async t => {
  const ownerID = 140971401, systemID = 30000001, shipID = 299971401;
  const assemblyID = shipID + 1, printerID = shipID + 2, magnetID = shipID + 3, windingID = shipID + 4;
  const canID = shipID + 5, canMagnetID = shipID + 6, canWindingID = shipID + 7;
  const assemblyTypeID = 87119, printerTypeID = 95302;
  const cargoFlag = inventory.ITEM_FLAGS.CARGO_HOLD;
  const session = { characterID: ownerID, charid: ownerID, shipid: shipID, solarsystemid2: systemID,
    _space: { shipID, systemID }, sendNotification() {} };
  let now = Date.now();
  t.mock.method(Date, "now", () => now);

  for (const table of ["characters", "items"]) db.ensureTable(table);
  const write = (table, id, value) => assert.equal(db.write(table, "/" + id, value).success, true);
  const seed = (itemID, typeID, locationID, flagID, extra = {}) => write("items", itemID,
    inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID, singleton: 1, ...extra }));
  write("characters", ownerID, { characterID: ownerID, accountId: ownerID, solarSystemID: systemID, shipID });
  seed(shipID, 97520, systemID, 0);
  seed(assemblyID, assemblyTypeID, systemID, 0, {
    spaceState: { systemID, position: { x: 100, y: 0, z: 0 } },
    customInfo: JSON.stringify({ evejsFrontierConstruction: {
      assemblyStatus: 1, assemblyTypeID, ownerID, solarSystemID: systemID,
    } }),
  });
  seed(printerID, printerTypeID, shipID, cargoFlag, { singleton: 0, quantity: 1 });
  seed(magnetID, 98212, shipID, cargoFlag, { singleton: 0, quantity: 300 });
  seed(windingID, 98211, shipID, cargoFlag, { singleton: 0, quantity: 300 });
  seed(canID, 23, systemID, 0);
  seed(canMagnetID, 98212, canID, 0, { singleton: 0, quantity: 300 });
  seed(canWindingID, 98211, canID, 0, { singleton: 0, quantity: 300 });
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const pilot = { itemID: shipID, kind: "ship", ownerID, pilotCharacterID: ownerID, session, systemID,
    position: { x: 0, y: 0, z: 0 } };
  const assembly = { itemID: assemblyID, typeID: assemblyTypeID, kind: "deployable", ownerID, systemID,
    position: { x: 100, y: 0, z: 0 } };
  const can = { itemID: canID, typeID: 23, kind: "container", ownerID, systemID,
    position: { x: 500, y: 0, z: 0 } };
  const entities = new Map<number, typeof pilot | typeof assembly>([[shipID, pilot], [assemblyID, assembly], [canID, can]]);
  const scene = { systemID, getEntityByID: (id) => entities.get(id),
    getCommandTimeEntitySurfaceDistance: (a, b) => Math.abs(a.position.x - b.position.x) };
  t.mock.method(space, "getEntity", (_session, id) => entities.get(id));
  t.mock.method(space, "getSceneForSession", () => scene);
  t.mock.method(space, "getSimulationTimeMsForSession", () => now);

  const service = new CreationService();
  const snapshot = () => unwrapMarshalValue(service.Handle_get_creation([assemblyID], session));
  const commit = async (change, revision) => unwrapMarshalValue(await service.Handle_commit_management_draft(
    [assemblyID, [change], revision], session));
  assert.equal(snapshot().revision, 0);
  assert.equal(require("../src/services/frontier/digitalChemistry3712181Access")
    .readSmartAssemblyChemistryCargoBay(inventory.findItemById(assemblyID)), null);
  assert.deepEqual(await commit({ op: "add", itemID: printerID, typeID: printerTypeID, partID: 0,
    position: { x: -3, y: 0, z: 0 }, rotation: { x: 0, y: 0, z: 0 },
    sourceLocationID: shipID, sourceFlagID: cargoFlag }, 0), []);
  const fitted = inventory.listContainerItems(ownerID, assemblyID, creation.CREATION_FITTING_FLAG_ID)[0];
  assert.equal(fitted.typeID, printerTypeID);
  assert.ok(snapshot().modules[fitted.itemID].abilities.includes("digital_chemistry_preview"));

  const facility = (actor = session) => getConfiguredDigitalChemistryRuntime().forFacility(actor, fitted.itemID, { assemblyID });
  assert.throws(() => facility(), /DigitalChemistryFacilityError_FacilityOffline/);
  const updateAssemblyStatus = status => assert.equal(inventory.updateInventoryItem(assemblyID, item => ({
    ...item, customInfo: JSON.stringify({ ...JSON.parse(item.customInfo), evejsFrontierConstruction: {
      assemblyStatus: status, assemblyTypeID, ownerID, solarSystemID: systemID,
    } }),
  })).success, true);
  updateAssemblyStatus(2);
  assert.throws(() => facility(), /DigitalChemistryFacilityError_FacilityOffline/);
  await service.Handle_activate_ability([assemblyID, fitted.itemID, "online"], session, {});
  assert.throws(() => facility({ ...session, characterID: ownerID + 1 }), /DigitalChemistryFacilityError_AccessDenied/);
  assembly.position.x = 5001;
  assert.throws(() => facility(), /DigitalChemistryFacilityError_OutOfRange/);
  assembly.position.x = 5000;

  const invoke = async (name, kwargs = {}) => unwrapMarshalValue(await service.Handle_activate_ability(
    [assemblyID, fitted.itemID, "digital_chemistry_" + name], session, { type: "dict", entries: Object.entries(kwargs) }));
  const order = { recipe_id: 32, input_item_ids: { 0: [magnetID], 1: [windingID] }, requested_multiplier: 1 };
  const destination = { destination_id: shipID, destination_flag_id: cargoFlag };
  assert.equal((await invoke("list_recipes")).recipes.length, 89);
  assert.equal((await invoke("list_jobs")).job, null);
  await assert.rejects(invoke("preview", order), /DigitalChemistryInputError_OutOfRange/);
  const canOrder = { ...order, input_item_ids: { 0: [canMagnetID], 1: [canWindingID] } };
  await assert.rejects(invoke("preview", canOrder), /DigitalChemistryInputError_OutOfRange/);
  can.position.x = 6500;
  assert.equal((await invoke("preview", canOrder)).plan.duration, 157);
  assembly.position.x = 2500;
  const preview = (await invoke("preview", order)).plan;
  assert.equal(preview.duration, 157);
  assert.equal(preview.outputs[0].type_id, 98177);

  const releaseStateRunner = registerSuiAssemblyStateRunner(async (targetID, run) => {
    assert.equal(targetID, assemblyID);
    assembly.position.x = 5001;
    return run();
  });
  try {
    await assert.rejects(invoke("start", { ...order, ...destination }), /DigitalChemistryFacilityError_OutOfRange/);
    assert.equal(inventory.findItemById(magnetID).stacksize, 300);
  } finally {
    releaseStateRunner();
    assembly.position.x = 2500;
  }

  const started = await invoke("start", { ...order, ...destination });
  assert.deepEqual([started.facility_id, started.location_id, started.destination_id], [fitted.itemID, assemblyID, shipID]);
  assert.equal((await invoke("list_jobs")).job.recipe_job_id, started.recipe_job_id);
  assert.equal(getActiveDigitalChemistryJobForFacility(fitted).jobID, started.recipe_job_id);
  await assert.rejects(invoke("complete", destination), /DigitalChemistryJobError_TimerNotReached/);
  now += preview.duration * 1000;
  assert.equal((await invoke("list_jobs")).job.recipe_job_id, started.recipe_job_id);
  assert.equal(getActiveDigitalChemistryJobForFacility(fitted).state, 3);
  const fittedRevision = snapshot().revision;
  updateAssemblyStatus(1);
  const removal = await commit({ op: "remove", itemID: fitted.itemID }, fittedRevision);
  assert.equal(removal[0].params.reason, "INDUSTRY_JOB_ACTIVE");
  assert.equal(snapshot().revision, fittedRevision);
  assert.equal(inventory.findItemById(fitted.itemID).locationID, assemblyID);
  updateAssemblyStatus(2);

  const completed = (await invoke("complete", destination)).completed;
  assert.equal(completed.state, 4);
  assert.deepEqual(Object.keys(completed.minted_item_ids), ["0"]);
  const output = inventory.findItemById(completed.minted_item_ids[0]);
  assert.deepEqual([output.ownerID, output.locationID, output.flagID, output.typeID], [ownerID, shipID, cargoFlag, 98177]);
  assert.equal(output.chemistryVariant.quantity, 1);
  assert.equal((await invoke("list_jobs")).job, null);
  assert.equal(getActiveDigitalChemistryJobForFacility(fitted), null);
  await assert.rejects(invoke("complete", destination), /DigitalChemistryJobError_NothingToComplete/);

  const convertedID = 1502;
  const convertedSource = historical.blueprints[convertedID];
  const convertedInputs = Object.fromEntries(convertedSource.inputs.map(({ typeID, quantity }, slot) => {
    const itemID = shipID + 50 + slot;
    seed(itemID, typeID, shipID, cargoFlag, { singleton: 0, quantity: quantity * 6 });
    return [slot, [itemID]];
  }));
  inventory.resetInventoryStoreForTests();
  const convertedOrder = { recipe_id: convertedID, input_item_ids: convertedInputs, requested_multiplier: 1 };
  const convertedPlan = (await invoke("preview", convertedOrder)).plan;
  assert.equal(convertedPlan.max_multiplier, 5);
  assert.equal(convertedPlan.duration, convertedSource.runTime);
  const convertedJob = await invoke("start", { ...convertedOrder, ...destination });
  assert.deepEqual([convertedJob.facility_id, convertedJob.location_id], [fitted.itemID, assemblyID]);
  now += convertedSource.runTime * 1000;
  const convertedDelivery = (await invoke("complete", destination)).completed;
  const printedCircuits = inventory.findItemById(convertedDelivery.minted_item_ids[0]);
  assert.deepEqual([printedCircuits.typeID, printedCircuits.locationID, printedCircuits.flagID], [84180, shipID, cargoFlag]);
  assert.deepEqual(printedCircuits.chemistryVariant, { quantity: 1, properties: catalog.defaultProperties[84180] });

  await t.test("a fitted controller raises only the working assembly's EM signature", async subtest => {
    const flag = "EVEJS_FRONTIER_CHEMISTRY_HARDPOINT_PILOT";
    const previousFlag = process.env[flag];
    process.env[flag] = "1";
    subtest.after(() => {
      if (previousFlag === undefined) delete process.env[flag];
      else process.env[flag] = previousFlag;
    });
    const { CHEMISTRY_CYCLE_CONTROLLER_TYPE_ID } = require("../src/services/frontier/digitalChemistry3712181Hardpoints");
    const { resolveEntityEmSignatureMultiplier } = require("../src/services/frontier/scanningRuntime");
    const { readConstructionState, _testing } = require("../src/services/frontier/deploymentRuntime");
    const controllerID = shipID + 20;
    const controllerMagnet = shipID + 21, controllerWinding = shipID + 22;
    seed(controllerID, CHEMISTRY_CYCLE_CONTROLLER_TYPE_ID, shipID, cargoFlag);
    seed(controllerMagnet, 98212, shipID, cargoFlag, { singleton: 0, quantity: 600 });
    seed(controllerWinding, 98211, shipID, cargoFlag, { singleton: 0, quantity: 600 });
    inventory.resetInventoryStoreForTests();
    const workOrder = { ...order, input_item_ids: { 0: [controllerMagnet], 1: [controllerWinding] } };
    const setAssemblyStatus = status => assert.equal(inventory.updateInventoryItem(assemblyID, item => ({
      ...item,
      customInfo: _testing.writeConstructionState(item, { ...readConstructionState(item), assemblyStatus: status }, false),
    })).success, true);
    const setModulePower = async online => await service.Handle_activate_ability(
      [assemblyID, fitted.itemID, online ? "online" : "offline"], session, {});
    const editController = async (operation, revision, source = null) => unwrapMarshalValue(
      await service.Handle_edit_chemistry_hardpoint([assemblyID, fitted.itemID, "controller", operation, revision, source], session));
    const target = { ...assembly, categoryID: 22, passiveDerivedState: { attributes: { 6094: 100 } } };
    const emSignature = () => resolveEntityEmSignatureMultiplier(target, 1_000, now);

    await setModulePower(false);
    setAssemblyStatus(1);
    const installed = await editController("install", 0, controllerID);
    assert.equal(installed.success, true, JSON.stringify(installed));
    setAssemblyStatus(2);
    await setModulePower(true);
    assert.equal(emSignature(), 1);

    const stockFacility = () => getConfiguredDigitalChemistryRuntime().forFacility(session, assemblyID);
    const stockJob = await stockFacility().start(workOrder.recipe_id, workOrder.input_item_ids,
      1, destination.destination_id, destination.destination_flag_id);
    now += 5_000;
    assert.equal(emSignature(), 1, "a built-in assembly job does not activate the fitted controller");
    await setModulePower(false);
    await setModulePower(true);
    now += Number(stockJob.end_time - stockJob.start_time) / 10000 - 5_000;
    await stockFacility().complete(destination.destination_id, destination.destination_flag_id);

    const paid = await invoke("start", { ...workOrder, ...destination });
    assert.equal(paid.run_seconds, preview.duration, "the ship-only duration pilot does not change assembly job timing");
    const startedAt = now;
    now += 5_000;
    assert.equal(emSignature(), 1.025);

    await assert.rejects(setModulePower(false),
      (error: any) => error.machoErrorResponse?.payload.header[1][0] === "CreationError_ModuleBusy");
    assert.equal(inventory.findItemById(fitted.itemID).moduleState.online, true);
    now += 4_000;
    assert.equal(emSignature(), 1.045, "a rejected module power toggle leaves the running ramp intact");

    setAssemblyStatus(1);
    now += 20_000;
    setAssemblyStatus(2);
    now += 2_000;
    assert.equal(emSignature(), 1.01, "assembly power cycling skips the offline interval without a scan during it");

    const { ASSEMBLY_RELOCATION_KEY } = require("../src/services/frontier/smartAssemblyRelocationState");
    assert.equal(inventory.updateInventoryItem(assemblyID, item => ({
      ...item,
      customInfo: JSON.stringify({ ...JSON.parse(item.customInfo),
        [ASSEMBLY_RELOCATION_KEY]: { phase: "anchored", revision: 1, workPausedAtMs: now } }),
    })).success, true);
    const pauseMs = 7_000;
    now += pauseMs;
    assert.equal(emSignature(), 1, "a paused work clock clears the ramp even with both power flags online");
    setAssemblyStatus(2);
    now += 2_000;
    assert.equal(emSignature(), 1.01, "the resumed work clock begins a new ramp");

    now = startedAt + preview.duration * 1000 + pauseMs;
    assert.equal(emSignature(), 1, "an expired fitted job has no active signature bonus");
    await setModulePower(false);
    assert.equal(inventory.findItemById(fitted.itemID).moduleState.online, false);
    await setModulePower(true);
    assert.equal((await invoke("complete", destination)).completed.state, 4);
    await setModulePower(false);
    setAssemblyStatus(1);
    assert.equal((await editController("remove", 1)).success, true);
    setAssemblyStatus(2);
    await setModulePower(true);
  });

  const storage = require("../src/services/frontier/smartStorageUnitRuntime");
  await t.test("fallback SSU reads, input debits and output deposits share the host refresh", {
    skip: !storage.getStorageComponent(77917) && `requires the ${build} space-component catalog`,
  }, async subtest => {
    const storageID = shipID + 10;
    const storageFlag = storage.SMART_STORAGE_FLAG;
    seed(storageID, 77917, systemID, 0, { customInfo: JSON.stringify({ evejsFrontierConstruction: {
      assemblyStatus: 2, assemblyTypeID: 77917, ownerID, solarSystemID: systemID,
    } }) });
    const storageInputs = [98211, 98214, 98210, 98376].map((typeID, index) => {
      const itemID = storageID + index + 1;
      seed(itemID, typeID, storageID, storageFlag, { singleton: 0, quantity: 100 });
      return itemID;
    });
    inventory.resetInventoryStoreForTests();
    const ssu = { ...can, itemID: storageID, typeID: 77917, kind: "deployable",
      position: { x: -500, y: 0, z: 0 } };
    entities.set(storageID, ssu);
    const getStorage = async () => unwrapMarshalValue(
      await service.Handle_get_assembly_fitted_chemistry_storage_inventory([assemblyID, fitted.itemID, storageID], session));
    await assert.rejects(getStorage(), /DigitalChemistryInputError_OutOfRange/);
    ssu.position.x = 4500;
    const batches = [];
    subtest.after(registerSuiAssemblyStatesRunner(async (ids, operation) => {
      batches.push(ids);
      return operation();
    }));
    subtest.after(require("../src/services/frontier/suiStorageSingletonState")
      .registerSuiStorageSingletonAvailability((id, characterID) => id === storageID && characterID === ownerID));
    assert.deepEqual((await getStorage()).items.map(item => item.itemID), storageInputs);
    const ssuDestination = { destination_id: storageID, destination_flag_id: storageFlag };
    const ssuOrder = { recipe_id: 87, requested_multiplier: 1,
      input_item_ids: Object.fromEntries(storageInputs.map((id, index) => [index, [id]])), ...ssuDestination };
    const ssuJob = await invoke("start", ssuOrder);
    assert.ok(inventory.findItemById(storageInputs[0]).stacksize < 100);
    now += Number(ssuJob.end_time - ssuJob.start_time) / 10000;
    const finished = (await invoke("complete", ssuDestination)).completed;
    const storedOutput = inventory.findItemById(finished.minted_item_ids[0]);
    assert.deepEqual([storedOutput.locationID, storedOutput.flagID, storedOutput.typeID], [storageID, storageFlag, 95322]);
    assert.deepEqual(batches, [[assemblyID, storageID], [assemblyID, storageID], [assemblyID, storageID]]);
  });

  const reference = require("../src/services/_shared/referenceData");
  const originalRead = reference.readStaticRows;
  t.mock.method(reference, "readStaticRows", table => table === reference.TABLE.SPACE_COMPONENTS_BY_TYPE
    ? [{ typeID: assemblyTypeID, smartDeployable: { createOnChain: 1 },
      cargoBay: { allowUserTake: 1, allowUserAdd: 1, hidden: 0 } }]
    : originalRead(table));
  const registry = require("../src/services/inventory/itemTypeRegistry");
  registry._setEntriesForTests([...catalog.types.filter(row => row.typeID !== assemblyTypeID),
    { ...inventory.getItemMetadata(assemblyTypeID), capacity: 1000 }, inventory.getItemMetadata(97520)]);
  t.after(() => registry._setEntriesForTests());
  inventory.resetInventoryStoreForTests();
  const onboard = require("../src/services/frontier/digitalChemistry3712181Access")
    .readSmartAssemblyChemistryCargoBay(inventory.findItemById(assemblyID));
  assert.deepEqual(onboard, { location_id: assemblyID, flag_id: cargoFlag, capacity: 1000, allow_take: true, allow_add: true });
  assert.deepEqual(inventory.listContainerItems(ownerID, assemblyID, cargoFlag), []);
  can.position.x = 4500;
  await assert.rejects(invoke("preview", canOrder), /DigitalChemistryInputError_AccessDenied/);
  const onboardMagnet = shipID + 8, onboardWinding = shipID + 9;
  seed(onboardMagnet, 98212, assemblyID, cargoFlag, { singleton: 0, quantity: 300 });
  seed(onboardWinding, 98211, assemblyID, cargoFlag, { singleton: 0, quantity: 300 });
  inventory.resetInventoryStoreForTests();
  const onboardOrder = { ...order, input_item_ids: { 0: [onboardMagnet], 1: [onboardWinding] } };
  const before = inventory.findItemById(onboardMagnet).stacksize;
  await assert.rejects(invoke("start", { ...onboardOrder, ...destination }), /DigitalChemistryJobError_DestinationRefused/);
  assert.equal(inventory.findItemById(onboardMagnet).stacksize, before);
  const onboardDestination = { destination_id: assemblyID, destination_flag_id: cargoFlag };
  await invoke("start", { ...onboardOrder, ...onboardDestination });
  assert.notEqual(inventory.findItemById(onboardMagnet)?.stacksize, before);
  now += preview.duration * 1000;
  await assert.rejects(invoke("complete", destination), /DigitalChemistryJobError_DestinationRefused/);
  const onboardJob = (await invoke("complete", onboardDestination)).completed;
  assert.equal(inventory.findItemById(onboardJob.minted_item_ids[0]).locationID, assemblyID);
});
