"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const database = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const CreationService = require("../src/services/frontier/creationService");
const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
const { chemistry3712181Catalog } = require("../src/services/frontier/digitalChemistry3712181Catalog");
const { ASSEMBLY_STATUS_OFFLINE, ASSEMBLY_STATUS_ONLINE } = require("../src/services/frontier/deploymentRuntime");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const historical = require("../src/services/frontier/industryStaticData.json");
const retail = require("../src/services/frontier/data/chemistry3712181.json");

const SYSTEM = 30000001;
const OWNER = 140971518;
const SHIP = 299971518;
const CAN = SHIP + 1;
const CARGO = inventory.ITEM_FLAGS.CARGO_HOLD;
const FITTING = inventory.ITEM_FLAGS.CREATION_FITTING;
const TARGETS = [
  { moduleType: 97517, standardType: 88067, heavyType: 87120, count: 101,
    recipeID: 1033, standardCap: 24, heavyCap: 116, heavyOnlyRecipeID: 1061 },
  { moduleType: 97518, standardType: 88063, heavyType: 88064, count: 65,
    recipeID: 1194, standardCap: 200, heavyCap: 998, heavyOnlyRecipeID: 1212 },
];

test("3712181 fitted Printer and Refinery use their standard production recipes even on Heavy hosts", async t => {
  let now = 1700000000000;
  t.mock.method(Date, "now", () => now);

  for (const table of ["characters", "items"]) database.ensureTable(table);
  assert.equal(database.write("characters", `/${OWNER}`, {
    characterID: OWNER, accountId: OWNER - 140000000, shipID: SHIP, solarSystemID: SYSTEM,
  }).success, true);

  function construction(typeID, assemblyStatus) {
    return JSON.stringify({ evejsFrontierConstruction: {
      assemblyTypeID: typeID, assemblyStatus, ownerID: OWNER, solarSystemID: SYSTEM,
    } });
  }

  function seed(itemID, typeID, locationID = SYSTEM, flagID = 0, stock = {}) {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID: OWNER, locationID, flagID, singleton: 1, ...stock });
    const result = database.write("items", `/${itemID}`, item);
    assert.equal(result.success, true, result.errorMsg);
  }

  seed(SHIP, 97520);
  seed(CAN, 23);
  let nextItemID = CAN + 1;
  const fixtures = TARGETS.map(target => {
    const hostID = nextItemID++;
    const moduleID = nextItemID++;
    const position = { x: 600, y: 0, z: 0 };
    assert.equal(inventory.getItemMetadata(target.moduleType).categoryID, 7);
    seed(hostID, target.heavyType, SYSTEM, 0, {
      customInfo: construction(target.heavyType, ASSEMBLY_STATUS_OFFLINE),
      spaceState: { systemID: SYSTEM, position, mode: "STOP" },
    });
    seed(moduleID, target.moduleType, SHIP, CARGO, { singleton: 0, quantity: 1 });
    const blueprint = historical.blueprints[target.recipeID];
    const inputs = Object.fromEntries(blueprint.inputs.map(({ typeID, quantity }, index) => {
      const stockID = nextItemID++;
      seed(stockID, typeID, CAN, 0, { singleton: 0, quantity: quantity * (target.heavyCap + 1) });
      return [index, [stockID]];
    }));
    return { ...target, hostID, moduleID, blueprint, inputs };
  });
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const parentEntities = fixtures.map(({ hostID, heavyType }) => ({ itemID: hostID, typeID: heavyType, kind: "deployable", x: 600 }));
  const entities = new Map([{ itemID: SHIP, typeID: 97520, kind: "ship", x: 0 },
    { itemID: CAN, typeID: 23, kind: "container", x: 500 }, ...parentEntities].map(({ x, ...entity }) =>
    [entity.itemID, { ...entity, ownerID: OWNER, systemID: SYSTEM, position: { x, y: 0, z: 0 } }]));
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  t.mock.method(space, "getSceneForSession", () => ({
    systemID: SYSTEM,
    getEntityByID: itemID => entities.get(itemID),
    getCommandTimeEntitySurfaceDistance: (first, second) => Math.abs(first.position.x - second.position.x),
  }));
  const session = { characterID: OWNER, shipid: SHIP, solarsystemid2: SYSTEM,
    _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  const service = new CreationService();
  const stock = new DigitalChemistryService();
  const call = async (method, args, kwargs = {}) => unwrapMarshalValue(await service[`Handle_${method}`](
    args, session, { type: "dict", entries: Object.entries(kwargs) },
  ));
  const destination = { destination_id: CAN, destination_flag_id: 0 };

  for (const { moduleType, standardType, heavyType, count, recipeID, standardCap, heavyCap,
    heavyOnlyRecipeID, hostID, moduleID, blueprint, inputs } of fixtures) {
    const zero = { x: 0, y: 0, z: 0 };
    assert.deepEqual(await call("commit_management_draft", [hostID, [{ op: "add", itemID: moduleID,
      typeID: moduleType, partID: 0, position: zero, rotation: zero }], 0]), []);
    const fitted = inventory.findItemById(moduleID);
    assert.deepEqual([fitted.typeID, fitted.locationID, fitted.flagID], [moduleType, hostID, FITTING]);
    await call("activate_ability", [hostID, moduleID, "online"]);
    assert.equal(inventory.findItemById(moduleID).moduleState.online, true);
    assert.equal(inventory.updateInventoryItem(hostID, item => ({ ...item, customInfo: JSON.stringify({
      ...JSON.parse(item.customInfo), ...JSON.parse(construction(heavyType, ASSEMBLY_STATUS_ONLINE)),
    }) })).success, true);
    const invoke = (action, kwargs = {}) => call("activate_ability", [hostID, moduleID, `digital_chemistry_${action}`], kwargs);

    const inherited = Object.fromEntries(historical.facilities[standardType].blueprints.map(row =>
      [row.blueprintID, Math.min(row.maxInputRuns, row.maxOutputRuns)]));
    const authored = retail.facilities[moduleType];
    assert.equal(historical.facilities[moduleType], undefined);
    assert.deepEqual(chemistry3712181Catalog.facilities[moduleType], { ...authored, ...inherited });
    const { recipes } = await invoke("list_recipes");
    assert.equal(recipes.length, count);
    assert.deepEqual(recipes.map(row => row.recipe_id).sort((a, b) => a - b),
      [...Object.keys(authored), ...Object.keys(inherited)].map(Number).sort((a, b) => a - b));
    for (const row of retail.recipes.filter(candidate => Object.hasOwn(authored, candidate.recipe_id))) {
      assert.deepEqual(chemistry3712181Catalog.recipes.find(candidate => candidate.recipe_id === row.recipe_id), row);
    }
    assert.equal(chemistry3712181Catalog.recipes.filter(row => row.recipe_id === recipeID).length, 1);
    assert.ok(unwrapMarshalValue(stock.Handle_list_recipes([hostID], session)).some(row => row.recipe_id === heavyOnlyRecipeID));
    const order = { recipe_id: recipeID, input_item_ids: inputs, requested_multiplier: 1 };
    await assert.rejects(invoke("start", { ...order, recipe_id: heavyOnlyRecipeID, ...destination }), /RecipeNotAtFacility/);
    assert.equal((await invoke("list_jobs")).job, null);

    const { plan } = await invoke("preview", order);
    const heavyPlan = unwrapMarshalValue(stock.Handle_preview([hostID, recipeID, inputs, 1], session));
    assert.equal(heavyPlan.max_multiplier, heavyCap);
    assert.deepEqual(plan, { ...heavyPlan, max_multiplier: standardCap });
    assert.equal(plan.duration, blueprint.runTime);
    assert.deepEqual(Object.values<any>(plan.inputs).map(({ type_id, consumed }) => [type_id, consumed]),
      blueprint.inputs.map(({ typeID, quantity }) => [typeID, quantity]));
    assert.deepEqual(Object.values<any>(plan.outputs).map(({ type_id, quantity, properties }) => [type_id, quantity, properties]),
      blueprint.outputs.map(({ typeID, quantity }) => [typeID, quantity, retail.defaultProperties[typeID] ?? {}]));
    const paid = await invoke("start", { ...order, ...destination });
    assert.deepEqual([paid.facility_id, paid.location_id, paid.run_seconds], [moduleID, hostID, blueprint.runTime]);
    for (const [index, { quantity }] of blueprint.inputs.entries()) {
      const material = inventory.findItemById(inputs[index][0]);
      assert.equal(material.chemistryVariant?.quantity ?? material.stacksize, quantity * heavyCap);
    }
    assert.equal((await invoke("list_jobs")).job.recipe_job_id, paid.recipe_job_id);
    assert.equal(unwrapMarshalValue(stock.Handle_get_facility_job([hostID], session)), null);
    now += plan.duration * 1000;
    const { completed } = await invoke("complete", destination);
    assert.equal(completed.state, 4);
    for (const [index, output] of Object.entries<any>(plan.outputs)) {
      const item = inventory.findItemById(completed.minted_item_ids[index]);
      assert.deepEqual([item.locationID, item.typeID], [CAN, output.type_id]);
      assert.equal(item.chemistryVariant?.quantity ?? item.stacksize, output.quantity);
      assert.deepEqual(item.chemistryVariant?.properties ?? {}, output.properties);
    }
    assert.equal((await invoke("list_jobs")).job, null);
  }
});
