"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const database = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
const { ASSEMBLY_STATUS_ONLINE } = require("../src/services/frontier/deploymentRuntime");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const historical = require("../src/services/frontier/industryStaticData.json");
const retail = require("../src/services/frontier/data/chemistry3712181.json");
const optionalInputRecipe = require("../src/services/frontier/data/optionalInputUpgradeRecipe3712181.json");

const SYSTEM = 30000001;
const OWNER = 140971661;
const SHIP = 299971661;
const INPUT_CAN = SHIP + 1;
const OUTPUT_CAN = SHIP + 2;
const ASSEMBLER = SHIP + 3;
const FIELD_PRINTER = { itemID: SHIP + 4, typeID: 87162, equivalent: 95302, count: 100,
  historicalJob: 1497, authoredJob: 32 };
const FIELD_REFINERY = { itemID: SHIP + 5, typeID: 87161, equivalent: 95486, count: 97,
  historicalJob: 1616, authoredJob: 12 };
const OPTIONAL_STOCK = SHIP + 6;
const SHARED_BLUEPRINT = 1100;
const CUTTING_LASER_BLUEPRINT = 1512;
const SILICON_DUST = 77803;

test("3712181 portable Field Printer and Field Refinery run both recipe catalogs through Digital Chemistry", t => {
  let now = 1700000000000;
  t.mock.method(Date, "now", () => now);

  for (const table of ["characters", "items"]) database.ensureTable(table);
  assert.equal(database.write("characters", `/${OWNER}`, {
    characterID: OWNER, accountId: OWNER - 140000000, shipID: SHIP, solarSystemID: SYSTEM,
  }).success, true);

  function seed(itemID, typeID, locationID = SYSTEM, quantity = 1, customInfo = "", flagID = 0) {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID: OWNER, locationID, flagID,
      singleton: locationID === SYSTEM ? 1 : 0, quantity, stacksize: quantity, customInfo });
    const result = database.write("items", `/${itemID}`, item);
    assert.equal(result.success, true, result.errorMsg);
  }

  function seedFacility(itemID, typeID) {
    const metadata = inventory.getItemMetadata(typeID);
    assert.equal(metadata.categoryID, 22);
    assert.equal(metadata.published, false);
    seed(itemID, typeID, SYSTEM, 1, JSON.stringify({ evejsFrontierConstruction: {
      assemblyTypeID: typeID, assemblyStatus: ASSEMBLY_STATUS_ONLINE, ownerID: OWNER, solarSystemID: SYSTEM,
    } }));
  }

  let nextItemID = OPTIONAL_STOCK + 1;
  function seedIngredients(slots, runs) {
    return Object.fromEntries(slots.map(({ typeID, quantity, index }, position) => {
      const itemID = nextItemID++;
      assert.ok(inventory.getItemMetadata(typeID).groupID > 0);
      seed(itemID, typeID, INPUT_CAN, quantity * runs);
      return [index ?? position, [itemID]];
    }));
  }

  seed(SHIP, 97520);
  seed(INPUT_CAN, 23);
  seed(OUTPUT_CAN, 23);
  seed(OPTIONAL_STOCK, SILICON_DUST, SHIP, 4, "", inventory.ITEM_FLAGS.CARGO_HOLD);
  seedFacility(ASSEMBLER, 88068);
  const recipes = [FIELD_PRINTER, FIELD_REFINERY].map(facility => {
    seedFacility(facility.itemID, facility.typeID);
    const assigned = new Map(historical.facilities[facility.equivalent].blueprints.map(row => [row.blueprintID, row]));
    for (const row of historical.facilities[facility.typeID].blueprints) assigned.set(row.blueprintID, row);
    const conversions = [...assigned.values()].map((assignment: any) => {
      const recipeID = assignment.blueprintID;
      const blueprint = historical.blueprints[recipeID];
      const cap = Math.min(assignment.maxInputRuns, assignment.maxOutputRuns);
      const inputs = seedIngredients(blueprint.inputs, recipeID === SHARED_BLUEPRINT ? 18 : cap + 1);
      return { recipeID, blueprint, cap, inputs };
    });
    if (optionalInputRecipe.facilityTypeIDs.includes(facility.typeID)) {
      conversions.push({ recipeID: optionalInputRecipe.recipeID,
        blueprint: { ...optionalInputRecipe, runTime: optionalInputRecipe.duration }, cap: optionalInputRecipe.maxMultiplier,
        inputs: seedIngredients(optionalInputRecipe.inputs, optionalInputRecipe.maxMultiplier + 1) });
    }
    const authored = retail.recipes.find(row => row.recipe_id === facility.authoredJob);
    return { facility, conversions, authored, authoredInputs: seedIngredients(authored.inputs, 1) };
  });
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const entityIDs = [SHIP, INPUT_CAN, OUTPUT_CAN, ASSEMBLER, FIELD_PRINTER.itemID, FIELD_REFINERY.itemID];
  const entities = new Map(entityIDs.map((itemID, index) => [itemID, { itemID, position: { x: index * 100, y: 0, z: 0 } }]));
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  t.mock.method(space, "getSceneForSession", () => ({
    getCommandTimeEntitySurfaceDistance: (first, second) => Math.abs(first.position.x - second.position.x),
  }));
  const session = { characterID: OWNER, _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  const chemistryAccess = require("../src/services/frontier/digitalChemistry3712181Access");
  const resolveChemistryAccess = chemistryAccess.resolveChemistryAccess;
  let enableOptionalModule = false;
  t.mock.method(chemistryAccess, "resolveChemistryAccess", (...args) => {
    const access = resolveChemistryAccess(...args);
    if (enableOptionalModule && args[1] === FIELD_PRINTER.itemID) access.optionalInputModuleIDs = [SHIP + 10_000];
    return access;
  });
  const service = new DigitalChemistryService();
  const read = unwrapMarshalValue;

  function completeJob(facilityID, recipeID, inputs, plan, optionalItemID = null) {
    const args = [facilityID, recipeID, inputs, 1];
    const job = read(optionalItemID === null ? service.Handle_start(args, session)
      : service.Handle_start_with_optional_inputs([...args, optionalItemID], session));
    assert.equal(job.run_seconds, plan.duration);
    now += plan.duration * 1000;
    const delivered = read(service.Handle_complete([facilityID, OUTPUT_CAN, 0], session));
    assert.equal(delivered.state, 4);
    for (const [index, output] of Object.entries<any>(plan.outputs)) {
      const item = inventory.findItemById(delivered.minted_item_ids[index]);
      assert.equal(item.locationID, OUTPUT_CAN);
      assert.equal(item.typeID, output.type_id);
      assert.equal(item.chemistryVariant?.quantity ?? item.stacksize, output.quantity);
      assert.deepEqual(item.chemistryVariant?.properties ?? {}, output.properties);
    }
    return delivered;
  }

  for (const { facility, conversions, authored, authoredInputs } of recipes) {
    const assigned = [...conversions.map(({ recipeID }) => recipeID), ...Object.keys(retail.facilities[facility.equivalent]).map(Number)];
    const listed = read(service.Handle_list_recipes([facility.itemID], session));
    assert.equal(listed.length, facility.count);
    assert.deepEqual(listed.map(row => row.recipe_id).sort((a, b) => a - b), assigned.sort((a, b) => a - b));
    assert.deepEqual(read(service.Handle_get_job_lanes([facility.itemID], session)).map(row => row.lane_id), [1]);
    assert.throws(() => service.Handle_list_recipes([facility.itemID], { ...session, characterID: OWNER + 1 }), /FacilityError_AccessDenied/);
    entities.get(facility.itemID).position.x = 5001;
    assert.throws(() => service.Handle_list_recipes([facility.itemID], session), /FacilityError_OutOfRange/);
    entities.get(facility.itemID).position.x = 5000;

    for (const { recipeID, blueprint, cap, inputs } of conversions) {
      const args = [facility.itemID, recipeID, inputs, 1];
      const plan = read(service.Handle_preview(args, session));
      assert.equal(plan.duration, blueprint.runTime);
      assert.equal(plan.max_multiplier, cap);
      assert.deepEqual(Object.values<any>(plan.inputs).map(({ type_id, consumed }) => [type_id, consumed]),
        blueprint.inputs.map(({ typeID, quantity }) => [typeID, quantity]));
      assert.deepEqual(Object.values<any>(plan.outputs).map(({ type_id, quantity, properties }) => [type_id, quantity, properties]),
        blueprint.outputs.map(({ typeID, quantity }) => [typeID, quantity, retail.defaultProperties[typeID] ?? {}]));
      assert.throws(() => service.Handle_preview([facility.itemID, recipeID, inputs, cap + 1], session), /MultiplierOutOfRange/);
      if (recipeID === SHARED_BLUEPRINT) {
        const atAssembler = read(service.Handle_preview([ASSEMBLER, recipeID, inputs, 1], session));
        assert.deepEqual(atAssembler, { ...plan, max_multiplier: 17 });
      }
      if (recipeID === facility.historicalJob) {
        const [plainSourceID] = inputs[0];
        const plainSource = inventory.findItemById(plainSourceID);
        assert.equal(retail.types.some(type => type.typeID === plainSource.typeID && type.quantityKind != null), false);
        completeJob(facility.itemID, recipeID, inputs, plan);
        const remainder = inventory.findItemById(plainSourceID);
        assert.equal(remainder.stacksize, plainSource.stacksize - blueprint.inputs[0].quantity);
        assert.equal(remainder.chemistryVariant, undefined);
      }
      if (recipeID === CUTTING_LASER_BLUEPRINT) {
        enableOptionalModule = true;
        const optional = read(service.Handle_list_optional_inputs([facility.itemID, recipeID], session));
        const choice = optional.choices.find(row => row.type_id === SILICON_DUST);
        assert.deepEqual(choice.items, [{ item_id: OPTIONAL_STOCK, quantity: 4 }]);
        const enhanced = read(service.Handle_preview_with_optional_inputs([...args, OPTIONAL_STOCK], session));
        assert.equal(enhanced.optional_input.stat.value, 14.3);
        assert.deepEqual(enhanced.outputs[1], plan.outputs[1]);
        const delivered = completeJob(facility.itemID, recipeID, inputs, enhanced, OPTIONAL_STOCK);
        assert.equal(inventory.findItemById(delivered.minted_item_ids[0]).chemistryVariant.optionalProduction, true);
        assert.equal(inventory.findItemById(OPTIONAL_STOCK).stacksize, 2);
        enableOptionalModule = false;
      }
      if (recipeID === optionalInputRecipe.recipeID) {
        assert.equal(service.Handle_list_optional_input_slots([facility.itemID, recipeID], session), null);
        const delivered = completeJob(facility.itemID, recipeID, inputs, plan);
        const module = inventory.findItemById(delivered.minted_item_ids[0]);
        assert.equal(module.categoryID, 7);
        assert.equal(module.singleton, 0);
        assert.equal(module.chemistryVariant, undefined);
      }
    }

    const plan = read(service.Handle_preview([facility.itemID, authored.recipe_id, authoredInputs, 1], session));
    assert.equal(plan.duration, authored.duration);
    assert.equal(Object.keys(plan.outputs).length, authored.outputs.length);
    assert.throws(() => service.Handle_start([facility.itemID, authored.recipe_id, authoredInputs, 1, 2], session), /InvalidJobLane/);
    completeJob(facility.itemID, authored.recipe_id, authoredInputs, plan);
  }
});
