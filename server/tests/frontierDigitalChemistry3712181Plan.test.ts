import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const catalog = require("../src/services/frontier/data/chemistry3712181.json");
const { preparePlan, getChemistryMaterialFacts, defaultProperties, matchingTraits,
  recipesAtFacility, floorToRealUnits, roundDiscrete } = require("../src/services/frontier/digitalChemistry3712181Plan");

test("Stillness rounds discrete ties to even and floors continuous yield with its grid tolerance", () => {
  assert.deepEqual([0.5, 1.5, 2.5, 3.5, 2.5 - 1e-12, 2.5 + 1e-12].map(roundDiscrete), [0, 2, 2, 4, 2, 3]);
  assert.deepEqual([0.9999999995, 0.999999998, 0.3333333333, 0.0000999995].map(floorToRealUnits),
    [1, 0.9999, 0.3333, 0.0001]);
});

test("native previews for altered ore and fractional continuous runs use the requested multiplier", () => {
  const ore = request(12, { 0: [97937, 9] }, 4.9);
  ore.items[100].chemistryVariant.properties[111] = 0.14;
  const refined = preparePlan(catalog, ore.args).plan;
  assert.equal(refined.multiplier, 4);
  assert.equal(refined.max_multiplier, 9);
  assert.equal(refined.duration, 12);
  assert.equal(refined.inputs[0].remainder, 5);
  assert.equal(refined.outputs[0].yield, 0.9511493743474424);
  assert.equal(refined.outputs[0].quantity, 5120.9882);
  const continuous = preparePlan(catalog, request(61, { 0: [96717, 0.464] }, 0.5).args).plan;
  assert.equal(continuous.max_multiplier, 4);
  assert.equal(continuous.duration, 5);
  assert.equal(continuous.inputs[0].consumed, 0.058);
  assert.equal(continuous.outputs[0].quantity, 0.0522);
  const fine = preparePlan(catalog, request(61, { 0: [96717, 0.116] }, 0.00025 / 0.116).args);
  assert.equal(fine.plan.inputs[0].consumed, 0.00025);
  assert.equal(fine.consumptions[0].quantity, 0.0002);
});

function request(recipeID, stock, multiplier = 1) {
  const inputs = {}, items = {};
  for (const [slot, [typeID, quantity]] of Object.entries<any>(stock)) {
    const itemID = 100 + Number(slot);
    inputs[slot] = [itemID];
    items[itemID] = { itemID, typeID, stacksize: 1, singleton: 1, locationID: 500, flagID: 5,
      chemistryVariant: { quantity, properties: defaultProperties(catalog, typeID) } };
  }
  const facilityTypeID = Number(Object.keys(catalog.facilities).find(key => recipeID in catalog.facilities[key]));
  return { items, args: { facilityTypeID, recipeID, inputs, multiplier, resolveItem: id => ({ item: items[id] }) } };
}

const referenceFile = process.env.EVEJS_CHEMISTRY_REFERENCE_PLANS;
test("all assigned plans match the supplied 3712181 client reference plans", { skip: !referenceFile }, () => {
  const { valid, errors } = JSON.parse(require("node:fs").readFileSync(referenceFile, "utf8"));
  const assigned = [...new Set(Object.values(catalog.facilities).flatMap(Object.keys))].sort();
  assert.deepEqual(Object.keys(valid).sort(), assigned);
  assert.deepEqual(errors, {});
  function compare(actual, expected, field) {
    if (typeof expected === "number") {
      assert.ok(Number.isFinite(actual) && Math.abs(actual - expected) <= 1e-10 * Math.max(1, Math.abs(expected)),
        `${field}: expected ${expected}, got ${actual}`);
    } else if (expected === null || typeof expected !== "object" || Array.isArray(expected)) {
      assert.deepEqual(actual, expected, field);
    } else {
      assert.deepEqual(Object.keys(actual).sort(), Object.keys(expected).sort(), field);
      for (const key of Object.keys(expected)) compare(actual[key], expected[key], field + "." + key);
    }
  }
  for (const [id, reference] of Object.entries<any>(valid)) {
    const { plan } = preparePlan(catalog, request(Number(id), reference.slots).args);
    // The server additionally freezes input properties for later refunds.
    const inputs = Object.fromEntries(Object.entries<any>(plan.inputs)
      .map(([slot, { consumed, remainder }]) => [slot, { consumed, remainder }]));
    compare({ ...plan, inputs }, reference.plan, "recipe " + id);
  }
});

test("one run of each assigned recipe resolves its authored slots, yields and transforms", () => {
  const materials = catalog.types.filter(type => type.quantityKind === "continuous").map(type => ({
    id: type.typeID, traits: new Set(matchingTraits(catalog, type.typeID, defaultProperties(catalog, type.typeID))),
  }));
  const assignments = new Set<number>();
  for (const facility of Object.keys(catalog.facilities)) {
    for (const recipe of recipesAtFacility(catalog, facility)) assignments.add(recipe.recipe_id);
  }
  assert.equal(assignments.size, 205);
  for (const recipe of catalog.recipes.filter(r => assignments.has(r.recipe_id))) {
    const stock = {};
    for (const input of recipe.inputs) {
      const required = recipe.inputTraits.filter(t => t.inputIndex === input.index);
      const typeID = input.typeID ?? materials.find(m => required.every(t => m.traits.has(t.traitID)))?.id;
      assert.ok(typeID, `recipe ${recipe.recipe_id} slot ${input.index} has an available ingredient`);
      stock[input.index] = [typeID, input.quantity];
    }
    const result = preparePlan(catalog, request(recipe.recipe_id, stock).args);
    assert.equal(result.plan.duration, recipe.duration);
    assert.equal(result.consumptions.length, recipe.inputs.length);
    for (const [slot, output] of Object.entries<any>(result.plan.outputs)) {
      const authored = recipe.outputs.find(row => row.index === Number(slot));
      assert.equal(output.type_id, authored.typeID);
      assert.deepEqual(Object.keys(output.properties).sort(), Object.keys(catalog.propertyRanges[authored.typeID] || {}).sort());
      assert.ok(output.quantity > 0);
    }
  }
});

test("all Berth recipes keep the saved Industry materials, outputs, durations and limits", () => {
  const { chemistry3712181Catalog } = require("../src/services/frontier/digitalChemistry3712181Catalog");
  const { getStoredBlueprintForFacility } = require("../src/services/frontier/industryBlueprints");
  const distinctRecipes = new Set<number>();

  for (const [facilityTypeID, expected] of [[88069, 7], [88070, 18], [88071, 2]]) {
    const recipes = recipesAtFacility(chemistry3712181Catalog, facilityTypeID);
    assert.equal(recipes.length, expected);
    for (const recipe of recipes) {
      const recipeID = recipe.recipe_id;
      distinctRecipes.add(recipeID);
      const blueprint = getStoredBlueprintForFacility(facilityTypeID, recipeID);
      assert.ok(blueprint, `legacy recipe ${recipeID} at ${facilityTypeID}`);
      const limits = Object.values<{ quantity_per_run: number; max_storable_quantity: number }>({ ...blueprint.inputs, ...blueprint.outputs });
      const cap = Math.min(...limits.map(slot => slot.max_storable_quantity / slot.quantity_per_run));
      const inputs = Object.fromEntries(recipe.inputs.map(({ index }) => [index, [index + 1]]));
      const items = recipe.inputs.map(({ typeID, quantity }, index) => ({
        itemID: index + 1, typeID, stacksize: quantity * (cap + 1), singleton: 0,
      }));
      const { plan } = preparePlan(chemistry3712181Catalog, { recipeID, facilityTypeID, inputs, multiplier: 1,
        resolveItem: id => ({ item: items[id - 1] }) });
      assert.equal(plan.duration, blueprint.run_time);
      assert.equal(plan.max_multiplier, cap);
      assert.deepEqual(Object.fromEntries(Object.values<{ type_id: number; consumed: number }>(plan.inputs)
        .map(slot => [slot.type_id, slot.consumed])), Object.fromEntries(Object.entries<{ quantity_per_run: number }>(blueprint.inputs)
        .map(([typeID, slot]) => [typeID, slot.quantity_per_run])));
      assert.deepEqual(Object.fromEntries(Object.values<{ type_id: number; quantity: number }>(plan.outputs)
        .map(slot => [slot.type_id, slot.quantity])), Object.fromEntries(Object.entries<{ quantity_per_run: number }>(blueprint.outputs)
        .map(([typeID, slot]) => [typeID, slot.quantity_per_run])));
    }
  }
  assert.equal(distinctRecipes.size, 26);
  assert.equal(chemistry3712181Catalog.facilities[88070][1233], chemistry3712181Catalog.facilities[88071][1233]);
});

test("real target previews match the client for refining, derived module attributes and trait-gated manufacturing", () => {
  // Reference values from the packaged 3712181 neotype.recipeplan using these exact inputs.
  const refined = preparePlan(catalog, request(12, { 0: [97937, 1] }).args).plan;
  assert.equal(refined.outputs[0].quantity, 1345.9999);
  assert.equal(refined.outputs[0].yield, 0.9999999592080752);
  assert.equal(refined.outputs[0].properties[4], 3592.3695360123465);
  assert.equal(Object.keys(refined.outputs).length, 7);
  const derived = preparePlan(catalog, request(80, { 0: [98175, 1], 1: [98176, 8], 2: [98177, 1], 3: [98214, 1709] }).args).plan;
  assert.equal(derived.outputs[0].properties[142], 64104.3);
  assert.ok(Math.abs(derived.outputs[0].properties[114] - 323.80119284760815) < 1e-10);
  const sparse = preparePlan(catalog, request(112, { 0: [98199, 1], 2: [96713, 17.94] }).args).plan;
  assert.deepEqual(Object.keys(sparse.inputs), ["0", "2"]);
  assert.equal(sparse.outputs[0].properties[212], 97.01264);
  const repairer = preparePlan(catalog, request(248, { 0: [98190, 1], 1: [98176, 6], 2: [98177, 1], 3: [98214, 1400] }).args).plan;
  assert.deepEqual(repairer.outputs[0], { type_id: 98295, properties: { 142: 47297.7378405 }, quantity: 1, yield: 1 });
});

test("Cutting Laser modifiers affect mining amount and preserve the Recycled Mining Lens", () => {
  const { items, args } = request(82, { 0: [98189, 1], 1: [98214, 83], 2: [98198, 1], 3: [95345, 17] });
  const standard = preparePlan(catalog, args);
  assert.equal(standard.plan.optional_input, undefined);
  assert.equal(standard.plan.outputs[0].properties[183], 14.254861);
  assert.equal(standard.plan.outputs[1].type_id, 83463);
  const choices = [
    { typeID: 77803, itemID: 200, quantity: 2, amount: 14.3 },
    { typeID: 95345, itemID: 201, quantity: 1, amount: 15.6 },
  ];
  for (const { typeID, itemID, quantity, amount } of choices) {
    items[itemID] = { itemID, typeID, stacksize: quantity, singleton: 0, locationID: 500, flagID: 5 };
    const modified = preparePlan(catalog, { ...args, optionalInputItemID: itemID });
    assert.deepEqual(modified.plan, {
      ...standard.plan,
      outputs: { ...standard.plan.outputs, 0: { ...standard.plan.outputs[0],
        properties: { ...standard.plan.outputs[0].properties, 183: amount } } },
      optional_input: { item_id: itemID, type_id: typeID, quantity,
        stat: { name: "Mining amount", base_value: 13, value: amount } },
    });
    assert.deepEqual(modified.consumptions, [...standard.consumptions, { itemID, typeID, quantity,
      plainStack: true, expected: { locationID: 500, flagID: 5 } }]);
  }
  assert.throws(() => preparePlan(catalog, { ...args, optionalInputItemID: 103 }),
    { code: "DigitalChemistryInputError_DuplicateItem" });
});

test("converted Mini and Field Printer recipes retain optional Cutting Laser and Hull Repairer bonuses", () => {
  const { chemistry3712181Catalog } = require("../src/services/frontier/digitalChemistry3712181Catalog");
  const cases = [
    { recipeID: 1512, materialTypeID: 95345, quantity: 1, statProperty: 183, bonus: 15.6 },
    { recipeID: 1515, materialTypeID: 77801, quantity: 4, statProperty: 114, bonus: 324 },
  ];
  for (const { recipeID, materialTypeID, quantity, statProperty, bonus } of cases) {
    const recipe = chemistry3712181Catalog.recipes.find(row => row.recipe_id === recipeID);
    const stock = Object.fromEntries(recipe.inputs.map(slot => [slot.index, [slot.typeID, slot.quantity]]));
    const inputs = Object.fromEntries(Object.keys(stock).map(key => [key, [100 + Number(key)]]));
    const items = Object.entries<[number, number]>(stock).map(([key, [typeID, quantity]]) =>
      ({ itemID: 100 + Number(key), typeID, stacksize: quantity, singleton: 0 }));
    const optionalItemID = 200;
    items.push({ itemID: optionalItemID, typeID: materialTypeID, stacksize: quantity, singleton: 0 });
    for (const facilityTypeID of [87119, 87162]) {
      const { plan, consumptions } = preparePlan(chemistry3712181Catalog, { recipeID, facilityTypeID, inputs,
        multiplier: 1, optionalInputItemID: optionalItemID, resolveItem: id => ({ item: items.find(row => row.itemID === id) }) });
      assert.equal(plan.outputs[0].properties[statProperty], bonus);
      assert.equal(plan.optional_input.quantity, quantity);
      assert.equal(consumptions.find(row => row.itemID === optionalItemID).plainStack, true);
      if (recipeID === 1512) assert.equal(plan.outputs[1].type_id, 83463);
    }
  }
});

test("fitted Chemistry slots use actual variant properties and accept valid material on neutral recipes", () => {
  const { items, args } = request(80, { 0: [98175, 1], 1: [98176, 8], 2: [98177, 1], 3: [98214, 1709] });
  const typeID = 96713;
  for (const [itemID, density] of [[200, 4600], [201, 7200]]) {
    items[itemID] = { itemID, typeID, singleton: 1, locationID: 500, flagID: 5,
      chemistryVariant: { quantity: 1, properties: { ...defaultProperties(catalog, typeID), 4: density } } };
  }
  const moduleID = 400;
  const selection = item_id => ({ module_item_id: moduleID, item_id, quantity: 0.125 });
  const optionalInputModuleIDs = [moduleID];
  const plans = [200, 201].map(itemID => preparePlan(catalog, { ...args, optionalInputModuleIDs,
    optionalInputSlots: [selection(itemID)] }).plan);
  assert.ok(plans[0].optional_stats[0].value > 300);
  assert.ok(plans[1].optional_stats[0].value > plans[0].optional_stats[0].value);

  const neutral = request(52, { 0: [88335, 200], 1: [83839, 106] });
  neutral.items[200] = items[200];
  const standard = preparePlan(catalog, neutral.args).plan;
  const selected = preparePlan(catalog, { ...neutral.args, optionalInputModuleIDs,
    optionalInputSlots: [selection(200)] });
  assert.deepEqual(selected.plan.outputs, standard.outputs);
  assert.deepEqual(selected.plan.optional_stats, []);
  assert.equal(selected.plan.optional_inputs[0].quantity, 0.125);
  assert.equal(selected.optionalProduction.outputIndex, null);
});

test("a multi-stack slot apportions real material to four places and rejects duplicate and incompatible material", () => {
  const { args, items } = request(112, { 0: [98199, 1], 2: [96713, 15] });
  items[103] = { ...items[102], itemID: 103, chemistryVariant: { ...items[102].chemistryVariant, quantity: 7 } };
  args.inputs[2].push(103);
  const result = preparePlan(catalog, args);
  assert.deepEqual(result.consumptions.filter(row => row.slotIndex === 2).map(row => row.quantity), [12.2318, 5.7082]);
  assert.throws(() => preparePlan(catalog, { ...args, inputs: { 0: [100], 2: [102, 102] } }), { code: "DigitalChemistryInputError_DuplicateItem" });
  items[103].typeID = 98214;
  assert.throws(() => preparePlan(catalog, args), { code: "DigitalChemistryInputError_MixedTypes" });
  assert.throws(() => preparePlan(catalog, { ...args, inputs: { 0: [100], 2: [103] } }), { code: "DigitalChemistryInputError_SlotMismatch" });
});

test("preview enforces the authored facility limit and returns independent legacy material defaults", () => {
  const { args } = request(12, { 0: [97937, 1000] });
  const maximum = catalog.facilities[97518][12];
  assert.equal(preparePlan(catalog, { ...args, facilityTypeID: 97518, multiplier: null }).plan.multiplier, maximum);
  assert.throws(() => preparePlan(catalog, { ...args, facilityTypeID: 97518, multiplier: maximum + 1 }), { code: "DigitalChemistryPlanError_MultiplierOutOfRange" });
  assert.throws(() => preparePlan(catalog, { ...args, facilityTypeID: 87119 }), { code: "DigitalChemistryFacilityError_RecipeNotAtFacility" });
  const facts = getChemistryMaterialFacts(catalog, { typeID: 97937, stacksize: 7, singleton: 0 });
  assert.equal(facts.quantity, 7);
  const [key] = Object.keys(facts.properties);
  facts.properties[key] = -1;
  assert.notEqual(catalog.defaultProperties[97937][key], -1);
  assert.equal(getChemistryMaterialFacts(catalog, { typeID: 1, stacksize: 7 }), null);
});
