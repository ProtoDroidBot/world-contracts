import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const database = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const creation = require("../src/services/frontier/creationRuntime");
const { getCreationModule, getCreationTemplate } = require("../src/services/frontier/creationStaticData");
const { getTypeDogmaAttributes } = require("../src/services/fitting/liveFittingState");
const { getAuthoredSmartAssemblyLayout } = require("../src/services/frontier/smartAssemblyLayouts");
const { chemistry3712181Catalog } = require("../src/services/frontier/digitalChemistry3712181Catalog");
const { executeChatCommand } = require("../src/services/chat/chatCommands");
const CreationService = require("../src/services/frontier/creationService");
const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
const { ASSEMBLY_STATUS_OFFLINE, ASSEMBLY_STATUS_ONLINE } = require("../src/services/frontier/deploymentRuntime");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const historical = require("../src/services/frontier/industryStaticData.json");
const retail = require("../src/services/frontier/data/chemistry3712181.json");

const OWNER = 140971522, SHIP = 299971522, SYSTEM = 30000001, REIVER = 97520;
const CARGO = inventory.ITEM_FLAGS.CARGO_HOLD, FITTING = inventory.ITEM_FLAGS.CREATION_FITTING;
const ZERO = { x: 0, y: 0, z: 0 };
const MODULES = [
  { typeID: 190000002, sourceTypeID: 97517, assemblyTypeID: 87120, name: "Heavy Printer", recipeID: 1060, count: 21,
    authoredRecipeID: 52,
    position: { x: -3, y: 5, z: 1 }, rotation: ZERO },
  { typeID: 190000003, sourceTypeID: 97518, assemblyTypeID: 88064, name: "Heavy Processor", recipeID: 1212, count: 23,
    authoredRecipeID: 13,
    position: { x: -3, y: 7, z: 1 }, rotation: { ...ZERO, x: 90 } },
];

test("3712181 Heavy modules fit ships and Heavy assemblies and run the matching historical recipes", async t => {
  const template = getCreationTemplate(REIVER);
  if (!template && !process.env.EVEJS_STATIC_JSONL_ROOT) return t.skip("The exact 3712181 Reiver template is required.");
  assert.ok(template);
  let now = 1700000000000;
  t.mock.method(Date, "now", () => now);
  for (const table of ["characters", "items"]) database.ensureTable(table);
  const write = (table, itemID, row) => assert.equal(database.write(table, "/" + itemID, row).success, true);
  write("characters", OWNER, { characterID: OWNER, accountId: OWNER, shipID: SHIP, solarSystemID: SYSTEM });

  let nextID = SHIP + 1;
  const seedPlan = creation.buildCreationSeedPlan(template);
  const modules = seedPlan.map(({ typeID }) => ({ itemID: nextID++, typeID }));
  const state = creation.buildSeededCreationState(template, SHIP, seedPlan, modules);
  const entities = new Map();
  function seed(typeID, itemID, locationID, flagID, extra = {}) {
    write("items", itemID, inventory.buildInventoryItem({ typeID, itemID, ownerID: OWNER, locationID, flagID, singleton: 1, ...extra }));
  }
  function anchor(typeID, itemID, kind, x, customInfo) {
    const position = { x, y: 0, z: 0 };
    entities.set(itemID, { itemID, typeID, ownerID: OWNER, systemID: SYSTEM, kind, position });
    seed(typeID, itemID, SYSTEM, 0, { customInfo, spaceState: { systemID: SYSTEM, position, mode: "STOP" } });
  }
  anchor(REIVER, SHIP, "ship", 0, creation.customInfoWithCreationState({}, state));
  for (const { typeID, itemID } of modules) seed(typeID, itemID, SHIP, FITTING);
  const canID = nextID++;
  anchor(23, canID, "container", 500, "");
  const fixtures = MODULES.map(module => {
    const { assemblyTypeID, recipeID } = module;
    const hostID = nextID++;
    anchor(assemblyTypeID, hostID, "deployable", 600, JSON.stringify({ evejsFrontierConstruction: {
      assemblyTypeID, assemblyStatus: ASSEMBLY_STATUS_OFFLINE, ownerID: OWNER, solarSystemID: SYSTEM,
    } }));
    const caps = Object.fromEntries(historical.facilities[assemblyTypeID].blueprints.map(row =>
      [row.blueprintID, Math.min(row.maxInputRuns, row.maxOutputRuns)]));
    const blueprint = historical.blueprints[recipeID];
    function ingredients() {
      return Object.fromEntries(blueprint.inputs.map(({ typeID, quantity }, slot) => {
        const itemID = nextID++;
        seed(typeID, itemID, canID, 0, { singleton: 0, quantity: quantity * (caps[recipeID] + 1) });
        return [slot, [itemID]];
      }));
    }
    return { ...module, hostID, caps, blueprint, fittedInputs: ingredients(), stockInputs: ingredients() };
  });
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const session = { characterID: OWNER, shipid: SHIP, solarsystemid2: SYSTEM,
    _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  t.mock.method(space, "getSceneForSession", () => ({
    systemID: SYSTEM, getEntityByID: itemID => entities.get(itemID),
    getCommandTimeEntitySurfaceDistance: (a, b) => Math.abs(a.position.x - b.position.x),
    refreshSessionShipDerivedState() {},
  }));
  const service = new CreationService();
  const stock = new DigitalChemistryService();
  const destination = { destination_id: canID, destination_flag_id: 0 };
  const call = async (method, args, kwargs = {}) =>
    unwrapMarshalValue(await service["Handle_" + method](args, session, { type: "dict", entries: Object.entries(kwargs) }));
  const powerState = () => {
    const context = creation.getCreationDogmaContext(inventory.findShipItemById(SHIP), OWNER);
    assert.equal(context.success, true);
    return space._testing.calculateCreationPowerStateForTesting(context.data);
  };
  const baseline = powerState();
  assert.ok(baseline.powerOutput > 0);
  function setHostStatus(host, status) {
    assert.equal(inventory.updateInventoryItem(host, item => {
      const info = JSON.parse(item.customInfo);
      info.evejsFrontierConstruction.assemblyStatus = status;
      return { ...item, customInfo: JSON.stringify(info) };
    }).success, true);
  }

  for (const [index, module] of fixtures.entries()) await t.test(module.name, async () => {
    const { typeID, sourceTypeID, assemblyTypeID, recipeID, count, authoredRecipeID, hostID: host,
      position, rotation, caps, blueprint, fittedInputs, stockInputs } = module;
    const wrongHost = fixtures[1 - index].hostID;
    assert.equal(getAuthoredSmartAssemblyLayout(assemblyTypeID, { compatibilityProfile: "frontier", clientBuild: 3693609 }), null);
    const itemType = inventory.getItemMetadata(typeID);
    const stockType = inventory.getItemMetadata(sourceTypeID);
    assert.equal(itemType.categoryID, 7);
    assert.equal(itemType.name, module.name);
    assert.equal(itemType.mass, stockType.mass);
    assert.equal(itemType.volume, stockType.volume);
    assert.deepEqual(getCreationModule(typeID).occupancy, getCreationModule(sourceTypeID).occupancy);
    assert.equal(getTypeDogmaAttributes(sourceTypeID)[30], 0.1);
    assert.deepEqual(chemistry3712181Catalog.facilities[typeID], caps);
    assert.deepEqual(Object.fromEntries(Object.keys(caps).map(id => [id, chemistry3712181Catalog.facilities[assemblyTypeID][id]])), caps);
    assert.equal(chemistry3712181Catalog.facilities[sourceTypeID][recipeID], undefined);

    const grant = executeChatCommand(session, `/createitem ${typeID}`, null, { silent: true });
    const moduleID = grant.message;
    assert.equal(grant.handled, true);
    assert.ok(Number.isSafeInteger(moduleID), String(moduleID));
    function assertLocation(locationID, flagID) {
      const item = inventory.findItemById(moduleID);
      assert.deepEqual([item.typeID, item.ownerID, item.locationID, item.flagID], [typeID, OWNER, locationID, flagID]);
    }
    assertLocation(SHIP, CARGO);

    const add = { op: "add", itemID: moduleID, typeID, sourceLocationID: SHIP, sourceFlagID: CARGO };
    const remove = { op: "remove", itemID: moduleID, destLocationID: SHIP, destFlagID: CARGO };
    const activate = (creationID, action, kwargs = {}) => call("activate_ability", [creationID, moduleID, action], kwargs);
    assert.deepEqual(await call("commit_management_draft", [SHIP, [{ ...add, partID: 2, position, rotation }]]), []);
    assertLocation(SHIP, FITTING);
    await activate(SHIP, "online");
    const powered = powerState();
    assert.equal(powered.powerOutput, baseline.powerOutput);
    assert.ok(Math.abs(powered.powerLoad - baseline.powerLoad - 0.5) < 1e-9);
    const expectedIDs = Object.keys(caps).map(Number);
    const list = async hostID => (await activate(hostID, "digital_chemistry_list_recipes")).recipes
      .map(row => row.recipe_id).sort((left, right) => left - right);
    assert.equal(expectedIDs.length, count);
    assert.deepEqual(await list(SHIP), expectedIDs);
    const order = { recipe_id: recipeID, input_item_ids: fittedInputs, requested_multiplier: 1 };
    const shipPreview = (await activate(SHIP, "digital_chemistry_preview", order)).plan;
    assert.equal(shipPreview.max_multiplier, caps[recipeID]);
    await activate(SHIP, "offline");
    assert.equal(powerState().powerLoad, baseline.powerLoad);
    assert.deepEqual(await call("commit_management_draft", [SHIP, [remove]]), []);
    assertLocation(SHIP, CARGO);

    const assemblyAdd = { ...add, partID: 0, position: ZERO, rotation: ZERO };
    const refused = await call("commit_management_draft", [wrongHost, [assemblyAdd], index]);
    assert.equal(refused[0].params.reason, "ASSEMBLY_MODULE_SOURCE_INVALID");
    assert.deepEqual(await call("commit_management_draft", [host, [assemblyAdd], 0]), []);
    assertLocation(host, FITTING);
    const snapshot = await call("get_creation", [host]);
    assert.ok(snapshot.modules[moduleID].abilities.includes("digital_chemistry_list_recipes"));
    assert.ok(!snapshot.modules[moduleID].abilities.some(ability => ability.startsWith("industry_")));
    await activate(host, "online");
    await assert.rejects(activate(host, "digital_chemistry_list_recipes"), /DigitalChemistryFacilityError_FacilityOffline/);
    setHostStatus(host, ASSEMBLY_STATUS_ONLINE);
    assert.deepEqual(await list(host), expectedIDs);
    assert.equal((await activate(host, "digital_chemistry_list_jobs")).job, null);
    const deployedIDs = unwrapMarshalValue(stock.Handle_list_recipes([host], session)).map(row => row.recipe_id).sort((left, right) => left - right);
    assert.deepEqual(deployedIDs, [...expectedIDs, ...Object.keys(retail.facilities[assemblyTypeID]).map(Number)].sort((left, right) => left - right));
    assert.ok(deployedIDs.includes(authoredRecipeID));
    await assert.rejects(activate(host, "digital_chemistry_start", { ...order, recipe_id: authoredRecipeID }), /RecipeNotAtFacility/);

    const plan = (await activate(host, "digital_chemistry_preview", order)).plan;
    assert.deepEqual(plan, shipPreview);
    assert.equal(plan.duration, blueprint.runTime);
    assert.deepEqual(Object.values<any>(plan.inputs).map(({ type_id, consumed }) => [type_id, consumed]),
      blueprint.inputs.map(({ typeID, quantity }) => [typeID, quantity]));
    assert.deepEqual(Object.values<any>(plan.outputs).map(({ type_id, quantity, properties }) => [type_id, quantity, properties]),
      blueprint.outputs.map(({ typeID, quantity }) => [typeID, quantity, retail.defaultProperties[typeID] ?? {}]));

    const stockJob = unwrapMarshalValue(stock.Handle_start([host, recipeID, stockInputs, 1], session));
    const fittedJob = await activate(host, "digital_chemistry_start", { ...order, ...destination });
    assert.deepEqual([fittedJob.facility_id, fittedJob.location_id], [moduleID, host]);
    assert.equal(stockJob.facility_id, host);
    assert.notEqual(fittedJob.recipe_job_id, stockJob.recipe_job_id);
    assert.equal((await activate(host, "digital_chemistry_list_jobs")).job.recipe_job_id, fittedJob.recipe_job_id);
    assert.equal(unwrapMarshalValue(stock.Handle_get_facility_job([host], session)).recipe_job_id, stockJob.recipe_job_id);
    for (const materials of [fittedInputs, stockInputs]) {
      for (const [slot, { quantity }] of blueprint.inputs.entries()) {
        const item = inventory.findItemById(materials[slot][0]);
        assert.equal(item.chemistryVariant?.quantity ?? item.stacksize, quantity * caps[recipeID]);
        if (item.typeID === 88782) assert.equal(item.chemistryVariant, undefined);
      }
    }

    now += blueprint.runTime * 1000;
    const { completed } = await activate(host, "digital_chemistry_complete", destination);
    const settledStock = unwrapMarshalValue(stock.Handle_complete([host, canID, 0], session));
    assert.equal(completed.state, 4);
    assert.equal(settledStock.state, 4);
    for (const [slot, output] of Object.entries<any>(plan.outputs)) {
      const fitted = inventory.findItemById(completed.minted_item_ids[slot]);
      const deployed = inventory.findItemById(settledStock.minted_item_ids[slot]);
      assert.notEqual(fitted.itemID, deployed.itemID);
      for (const item of [fitted, deployed]) {
        assert.deepEqual([item.locationID, item.typeID], [canID, output.type_id]);
        assert.equal(item.chemistryVariant?.quantity ?? item.stacksize, output.quantity);
        assert.deepEqual(item.chemistryVariant?.properties ?? {}, output.properties);
      }
    }
    assert.equal((await activate(host, "digital_chemistry_list_jobs")).job, null);
    assert.equal(unwrapMarshalValue(stock.Handle_get_facility_job([host], session)), null);
    setHostStatus(host, ASSEMBLY_STATUS_OFFLINE);
  });
});
