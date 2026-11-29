const assert = require("node:assert/strict");
const test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";
const db = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const registry = require("../src/services/inventory/itemTypeRegistry");
const creation = require("../src/services/frontier/creationRuntime");
const { buildCreationModules } = require("../src/services/frontier/creationCompatibility");
const CreationService = require("../src/services/frontier/creationService");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const { chemistry3712181Catalog } = require("../src/services/frontier/digitalChemistry3712181Catalog");
const historical = require("../src/services/frontier/industryStaticData.json");

test("a fitted Stillness processor advertises, previews, starts and withdraws through creation.activate_ability", t => {
  const owner = 140971801, ship = 299971801, printer = ship + 1, processor = ship + 2, ore = ship + 3;
  const modifier = ship + 4;
  const station = 64000001, flag = inventory.ITEM_FLAGS.HANGAR;
  const session = { characterID: owner, charid: owner, shipid: ship, stationid: station, locationid: station, sendNotification() {} };
  let now = Date.now();
  t.mock.method(Date, "now", () => now);
  const catalog = require("../src/services/frontier/data/chemistry3712181.json");
  assert.equal(inventory.getItemMetadata(97937).quantityKind, "discrete");
  assert.equal(inventory.getItemMetadata(96711).quantityKind, "continuous");
  assert.equal(inventory.getInventoryItemUnitVolume({ typeID: 96711, singleton: 0 }),
    1 / catalog.defaultProperties[96711][4]);
  for (const name of ["creationTemplates", "characters", "items"]) db.ensureTable(name);
  const write = (table, path, value) => assert.equal(db.write(table, path, value).success, true);
  // The two fitted facilities and their positions are from the target's 95735 template.
  const layout = { 0: { type_id: 97291, position: [-0.01610000059, 5.489076614, 5.280800343], rotation: [0, 0, 0, 1] },
    1: { type_id: 97304, position: [0, 0, -2.881009817], rotation: [0, 0, 0, 1] } };
  write("creationTemplates", "/templates", [{ typeID: 95735, parts: layout }]);
  require("../src/services/frontier/creationStaticData").resetCreationStaticDataForTests();
  registry._setEntriesForTests([...catalog.types, { typeID: 95735, categoryID: 6, groupID: 0, name: "Test ship", capacity: 100 }]);
  t.after(() => registry._setEntriesForTests(null));
  write("characters", "/" + owner, { characterID: owner, accountId: owner, stationID: station, shipID: ship });
  const modules = [{ itemID: printer, typeID: 95302 }, { itemID: processor, typeID: 95486 }];
  const customInfo = JSON.stringify({ [creation.CREATION_STATE_KEY]: { templateTypeID: 95735, modules, interiorPlacements: [
    { itemID: printer, partID: 0, x: 1, y: 6, z: 0 }, { itemID: processor, partID: 1, x: 0, y: 0, z: 0 },
  ] } });
  function seed(itemID, typeID, locationID, flagID, options) {
    write("items", "/" + itemID, inventory.buildInventoryItem({ ownerID: owner, itemID, typeID, locationID, flagID, ...options }));
  }
  seed(ship, 95735, station, flag, { singleton: 1, customInfo });
  for (const module of modules) seed(module.itemID, module.typeID, ship, creation.CREATION_FITTING_FLAG_ID,
    { singleton: 1, moduleState: { online: true } });
  seed(ore, 97937, station, flag, { singleton: 0, quantity: 2 });
  seed(modifier, 89259, ship, inventory.ITEM_FLAGS.CARGO_HOLD, { quantity: 6 });
  const repairInputs = Object.fromEntries(catalog.recipes.find(recipe => recipe.recipe_id === 80).inputs.map(input => {
    const itemID = ship + 5 + input.index;
    seed(itemID, input.typeID, station, flag, { quantity: input.quantity });
    return [input.index, [itemID]];
  }));
  let nextItemID = ship + 20;
  const historicalOrders = [1502, 1185, 1515].map(recipeID => {
    const blueprint = historical.blueprints[recipeID];
    const inputs = Object.fromEntries(blueprint.inputs.map(({ typeID, quantity }, slot) => {
      const itemID = nextItemID++;
      seed(itemID, typeID, station, flag, { quantity: quantity * 6 });
      return [slot, [itemID]];
    }));
    return { blueprint, order: { recipe_id: recipeID, input_item_ids: inputs, requested_multiplier: 1 } };
  });
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const service = new CreationService();
  const snapshot = unwrapMarshalValue(service.Handle_get_creation([ship], session));
  assert.equal(snapshot.layout.parts[0].type_id, 97291);
  assert.equal(snapshot.interior_placements[printer].position.y, 6);
  const adapterAbilities = new Set([
    "industry_get_optional_pilot_blueprint",
    "industry_get_optional_blueprints",
    "industry_get_optional_inputs",
    "industry_preview_with_optional_inputs",
    "industry_get_optional_output_items",
    "industry_withdraw_optional_output_items",
    "digital_chemistry_list_optional_inputs",
    "digital_chemistry_list_optional_input_slots",
  ]);
  const fitted = creation.readCreationState(inventory.findShipItemById(ship));
  const printerAbilities = fitted.modules.find(module => module.itemID === printer).abilities;
  for (const ability of adapterAbilities) assert.ok(printerAbilities.includes(ability), ability);
  const nativeAbilities = snapshot.modules[printer].abilities;
  assert.deepEqual(nativeAbilities, printerAbilities.filter(ability => !adapterAbilities.has(ability)));
  for (const ability of ["online", "industry_start_production", "digital_chemistry_list_recipes"]) {
    assert.ok(nativeAbilities.includes(ability), ability);
  }
  assert.deepEqual(unwrapMarshalValue(buildCreationModules(fitted, null))[printer].abilities, nativeAbilities);
  const earlierWire = unwrapMarshalValue(buildCreationModules(fitted, {
    clientBuild: 3693609, compatibilityProfile: "frontier",
  }));
  assert.deepEqual(earlierWire[printer].abilities, printerAbilities);
  const abilities = ["list_recipes", "list_optional_inputs", "list_optional_input_slots", "preview", "start", "list_jobs",
    "discontinue", "complete", "jettison"];
  for (const type of [95302, 95486, 97517, 97518]) {
    assert.deepEqual(creation.getCreationModuleAbilities(type).filter(a => a.startsWith("digital_chemistry_")).sort(),
      abilities.map(a => "digital_chemistry_" + a).sort());
  }
  assert.ok(snapshot.modules[processor].abilities.includes("digital_chemistry_preview"));
  assert.ok(!creation.getCreationModuleAbilities(95315).includes("digital_chemistry_preview"));
  const invoke = (name, kwargs = {}, actor = session) => unwrapMarshalValue(service.Handle_activate_ability(
    [ship, processor, "digital_chemistry_" + name], actor, { type: "dict", entries: Object.entries(kwargs) }));
  const order = { recipe_id: 12, input_item_ids: { type: "dict", entries: [[0, { type: "list", items: [ore] }]] }, requested_multiplier: 1 };
  const destination = { destination_id: station, destination_flag_id: flag };
  assert.equal(invoke("list_recipes").recipes.length, 93);
  assert.equal(invoke("list_jobs").job, null);
  assert.throws(() => invoke("start", { ...order, ...destination }, { ...session, shipid: ship + 99 }),
    e => e.machoErrorResponse?.payload.header[1][0] === "DigitalChemistryFacilityError_AccessDenied");
  const preview = invoke("preview", order).plan;
  assert.equal(preview.outputs[0].quantity, 1345.9999);
  const started = invoke("start", { ...order, ...destination });
  assert.equal(started.recipe_id, 12);
  assert.equal(typeof started.start_time, "bigint");
  assert.equal(invoke("list_jobs").job.recipe_job_id, started.recipe_job_id);
  assert.throws(() => invoke("complete", destination),
    e => e.machoErrorResponse?.payload.header[1][0] === "DigitalChemistryJobError_TimerNotReached");
  now += preview.duration * 1000;
  const ready = invoke("list_jobs").job;
  assert.equal(ready.recipe_job_id, started.recipe_job_id);
  assert.equal(ready.state, 1);
  assert.equal(ready.end_time, started.end_time);
  const completed = invoke("complete", destination).completed;
  assert.equal(completed.state, 4);
  const stock = inventory.findItemById(completed.minted_item_ids[0]);
  assert.deepEqual([stock.ownerID, stock.locationID, stock.flagID], [owner, station, flag]);
  assert.equal(stock.chemistryVariant.quantity, 1345.9999);
  assert.equal(invoke("list_jobs").job, null);

  const invokePrinter = (name, kwargs = {}) => unwrapMarshalValue(service.Handle_activate_ability(
    [ship, printer, "digital_chemistry_" + name], session, { type: "dict", entries: Object.entries(kwargs) }));
  assert.equal(invokePrinter("list_optional_input_slots", { recipe_id: 80 }).optional_input_slots, null);
  assert.equal(invokePrinter("list_optional_inputs", { recipe_id: 80 }).optional_inputs, null);
  const chemistryAccess = require("../src/services/frontier/digitalChemistry3712181Access");
  const resolveChemistryAccess = chemistryAccess.resolveChemistryAccess;
  const moduleID = ship + 400;
  t.mock.method(chemistryAccess, "resolveChemistryAccess", (...args) => {
    const access = resolveChemistryAccess(...args);
    if (args[1] === printer) access.optionalInputModuleIDs = [moduleID];
    return access;
  });
  const { slots, items } = invokePrinter("list_optional_input_slots", { recipe_id: 80 }).optional_input_slots;
  assert.deepEqual(slots, [{ module_item_id: moduleID }]);
  assert.deepEqual(items.find(item => item.item_id === modifier),
    { item_id: modifier, type_id: 89259, quantity: 6, quantity_kind: "discrete" });
  assert.equal(invoke("list_optional_inputs", { recipe_id: 12 }).optional_inputs, null);
  const repairOrder = { recipe_id: 80, input_item_ids: repairInputs, requested_multiplier: 1,
    optional_input_slots: [{ module_item_id: moduleID, item_id: modifier, quantity: 2 }] };
  const modified = invokePrinter("preview", repairOrder).plan;
  assert.equal(modified.optional_stats[0].base_value, 300);
  assert.ok(modified.optional_stats[0].value > 300);
  const paid = invokePrinter("start", { ...repairOrder, ...destination });
  assert.deepEqual(paid.frozen_plan, modified);
  assert.equal(inventory.findItemById(modifier).stacksize, 4);
  assert.equal(inventory.findItemById(modifier).singleton, 0);
  now += modified.duration * 1000;
  const repaired = invokePrinter("complete", destination).completed;
  assert.equal(inventory.findItemById(repaired.minted_item_ids[0]).chemistryVariant.optionalProduction, true);
  const legacyOptional = invokePrinter("list_optional_inputs", { recipe_id: 1515 }).optional_inputs;
  assert.deepEqual(legacyOptional.choices.find(choice => choice.type_id === 89259).items, [{ item_id: modifier, quantity: 4 }]);
  const legacyRepair = invokePrinter("preview", { ...historicalOrders[2].order, optional_input_item_id: modifier }).plan;
  assert.deepEqual(legacyRepair.optional_input.stat, { name: "Repair amount", base_value: 300, value: 312 });
  assert.equal(legacyRepair.outputs[0].type_id, 95316);

  for (const [index, typeID] of [95302, 95486].entries()) {
    const target = index === 0 ? invokePrinter : invoke;
    const legacyAssignments = historical.facilities[typeID].blueprints;
    const legacyCaps = Object.fromEntries(legacyAssignments.map(row => [row.blueprintID, Math.min(row.maxInputRuns, row.maxOutputRuns)]));
    const nativeCaps = catalog.facilities[typeID];
    assert.deepEqual(chemistry3712181Catalog.facilities[typeID], { ...nativeCaps, ...legacyCaps });
    const listed = target("list_recipes").recipes;
    assert.equal(listed.length, index === 0 ? 89 : 93);
    assert.deepEqual(listed.map(row => row.recipe_id).sort((a, b) => a - b),
      [...Object.keys(nativeCaps), ...Object.keys(legacyCaps)].map(Number).sort((a, b) => a - b));
    for (const recipe of catalog.recipes.filter(row => Object.hasOwn(nativeCaps, row.recipe_id))) {
      assert.deepEqual(chemistry3712181Catalog.recipes.find(row => row.recipe_id === recipe.recipe_id), recipe);
    }
    for (const { blueprintID } of legacyAssignments) {
      const original = historical.blueprints[blueprintID];
      const recipe = chemistry3712181Catalog.recipes.find(row => row.recipe_id === blueprintID);
      assert.equal(recipe.duration, original.runTime);
      assert.deepEqual(recipe.inputs, original.inputs.map((slot, index) => ({ ...slot, index })));
      assert.deepEqual(recipe.outputs, original.outputs.map((slot, index) => ({ ...slot, index })));
    }

    const { blueprint, order } = historicalOrders[index];
    const plan = target("preview", order).plan;
    assert.equal(plan.max_multiplier, 5);
    assert.equal(plan.duration, blueprint.runTime);
    const job = target("start", { ...order, ...destination });
    assert.deepEqual(job.frozen_plan, plan);
    for (const [slot, { quantity }] of blueprint.inputs.entries()) {
      const remaining = inventory.findItemById(order.input_item_ids[slot][0]);
      assert.equal(remaining.chemistryVariant.quantity, quantity * 5);
    }
    now += blueprint.runTime * 1000;
    const delivered = target("complete", destination).completed;
    assert.equal(delivered.state, 4);
    for (const [slot, { typeID, quantity }] of blueprint.outputs.entries()) {
      const item = inventory.findItemById(delivered.minted_item_ids[slot]);
      assert.deepEqual([item.typeID, item.ownerID, item.locationID, item.flagID], [typeID, owner, station, flag]);
      assert.deepEqual(item.chemistryVariant, { quantity, properties: catalog.defaultProperties[typeID] });
    }
  }
});
