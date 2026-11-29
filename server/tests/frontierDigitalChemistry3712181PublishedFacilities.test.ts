"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const database = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
const { chemistry3712181Catalog } = require("../src/services/frontier/digitalChemistry3712181Catalog");
const { isCreationModuleType } = require("../src/services/frontier/creationStaticData");
const { ASSEMBLY_STATUS_ONLINE } = require("../src/services/frontier/deploymentRuntime");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const historical = require("../src/services/frontier/industryStaticData.json");
const retail = require("../src/services/frontier/data/chemistry3712181.json");
const processorRecipe = require("../src/services/frontier/data/exotronicProcessorRecipe3712181.json");
const optionalInputRecipe = require("../src/services/frontier/data/optionalInputUpgradeRecipe3712181.json");
const optionalInputModule = require("../src/services/frontier/data/optionalInputUpgrade3712181.json");

const SYSTEM = 30000001;
const OWNER = 140971520;
const SHIP = 299971520;
const INPUT_CAN = SHIP + 1;
const OUTPUT_CAN = SHIP + 2;
const FACILITIES = [
  { typeID: 87119, count: 148, complete: [1031, 1032, optionalInputRecipe.recipeID] },
  { typeID: 88067, count: 127, complete: [1033, processorRecipe.recipeID, optionalInputRecipe.recipeID] },
  { typeID: 87120, count: 148, complete: [1061] },
  { typeID: 88063, count: 103, complete: [1497] },
  { typeID: 88064, count: 88, complete: [1194] },
];

test("3712181 published printers and refineries run the historical and authored Chemistry catalogs", t => {
  let now = 1700000000000;
  t.mock.method(Date, "now", () => now);

  for (const table of ["characters", "items"]) database.ensureTable(table);
  assert.equal(database.write("characters", `/${OWNER}`, {
    characterID: OWNER, accountId: OWNER - 140000000, shipID: SHIP, solarSystemID: SYSTEM,
  }).success, true);

  function seed(itemID, typeID, locationID = SYSTEM, quantity = 1, customInfo = "") {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID: OWNER, locationID, flagID: 0,
      singleton: locationID === SYSTEM ? 1 : 0, quantity, stacksize: quantity, customInfo });
    const result = database.write("items", `/${itemID}`, item);
    assert.equal(result.success, true, result.errorMsg);
  }

  seed(SHIP, 97520);
  seed(INPUT_CAN, 23);
  seed(OUTPUT_CAN, 23);
  let nextItemID = OUTPUT_CAN + 1;
  const fixtures = FACILITIES.map(facility => {
    const itemID = nextItemID++;
    const metadata = inventory.getItemMetadata(facility.typeID);
    assert.equal(metadata.categoryID, 22);
    assert.equal(metadata.published, true);
    seed(itemID, facility.typeID, SYSTEM, 1, JSON.stringify({ evejsFrontierConstruction: {
      assemblyTypeID: facility.typeID, assemblyStatus: ASSEMBLY_STATUS_ONLINE, ownerID: OWNER,
      solarSystemID: SYSTEM,
    } }));
    const conversions = historical.facilities[facility.typeID].blueprints.map(assignment => {
      const { blueprintID, maxInputRuns, maxOutputRuns } = assignment;
      const blueprint = historical.blueprints[blueprintID];
      const cap = Math.min(maxInputRuns, maxOutputRuns);
      return { blueprintID, blueprint, cap };
    });
    if (facility.typeID === processorRecipe.facilityTypeID) {
      conversions.push({ blueprintID: processorRecipe.recipeID,
        blueprint: { ...processorRecipe, runTime: processorRecipe.duration }, cap: processorRecipe.maxMultiplier });
    }
    if (optionalInputRecipe.facilityTypeIDs.includes(facility.typeID)) {
      conversions.push({ blueprintID: optionalInputRecipe.recipeID,
        blueprint: { ...optionalInputRecipe, runTime: optionalInputRecipe.duration }, cap: optionalInputRecipe.maxMultiplier });
    }
    const production = conversions.map(({ blueprintID, blueprint, cap }) => {
      const inputs = Object.fromEntries(blueprint.inputs.map(({ typeID, quantity }, index) => {
        const materialID = nextItemID++;
        assert.ok(inventory.getItemMetadata(typeID).groupID > 0);
        seed(materialID, typeID, INPUT_CAN, quantity * (cap + 1));
        return [index, [materialID]];
      }));
      return { blueprintID, blueprint, cap, inputs };
    });
    return { ...facility, itemID, conversions: production };
  });
  assert.equal(fixtures.reduce((total, fixture) => total + fixture.conversions.length, 0), 183);
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const entityIDs = [SHIP, INPUT_CAN, OUTPUT_CAN, ...fixtures.map(fixture => fixture.itemID)];
  const entities = new Map(entityIDs.map((itemID, index) => [itemID, { itemID, position: { x: index * 100, y: 0, z: 0 } }]));
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  t.mock.method(space, "getSceneForSession", () => ({
    getCommandTimeEntitySurfaceDistance: (first, second) => Math.abs(first.position.x - second.position.x),
  }));
  const session = { characterID: OWNER, _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  const service = new DigitalChemistryService();
  const read = unwrapMarshalValue;
  const shared = new Map<number, { duration: number; outputs: unknown }>();

  for (const { typeID, itemID, count, complete, conversions } of fixtures) {
    const stock = retail.facilities[typeID];
    const expected = [...Object.keys(stock).map(Number), ...conversions.map(row => row.blueprintID)];
    const listed = read(service.Handle_list_recipes([itemID], session));
    assert.equal(listed.length, count);
    assert.deepEqual(listed.map(row => row.recipe_id).sort((a, b) => a - b), expected.sort((a, b) => a - b));
    for (const recipe of retail.recipes.filter(row => Object.hasOwn(stock, row.recipe_id))) {
      assert.deepEqual(chemistry3712181Catalog.recipes.find(row => row.recipe_id === recipe.recipe_id), recipe);
      assert.equal(chemistry3712181Catalog.facilities[typeID][recipe.recipe_id], stock[recipe.recipe_id]);
      assert.equal(listed.find(row => row.recipe_id === recipe.recipe_id).name, recipe.name);
    }

    for (const { blueprintID, blueprint, cap, inputs } of conversions) {
      const args = [itemID, blueprintID, inputs, 1];
      const plan = read(service.Handle_preview(args, session));
      const makesOptionalInputModule = blueprintID === optionalInputRecipe.recipeID;
      assert.equal(plan.duration, blueprint.runTime, `recipe ${blueprintID} at ${typeID}`);
      assert.equal(plan.max_multiplier, cap, `recipe ${blueprintID} at ${typeID}`);
      assert.deepEqual(Object.values<any>(plan.inputs).map(({ type_id, consumed }) => [type_id, consumed]),
        blueprint.inputs.map(({ typeID, quantity }) => [typeID, quantity]));
      assert.deepEqual(Object.values<any>(plan.outputs).map(({ type_id, quantity, properties }) => [type_id, quantity, properties]),
        blueprint.outputs.map(({ typeID, quantity }) => [typeID, quantity, retail.defaultProperties[typeID] ?? {}]));
      assert.throws(() => service.Handle_preview([itemID, blueprintID, inputs, cap + 1], session), /MultiplierOutOfRange/);
      const definition = { duration: plan.duration, outputs: plan.outputs };
      if (shared.has(blueprintID)) assert.deepEqual(definition, shared.get(blueprintID));
      else shared.set(blueprintID, definition);

      if (!complete.includes(blueprintID)) continue;
      if (makesOptionalInputModule) {
        assert.deepEqual(listed.find(row => row.recipe_id === blueprintID), {
          recipe_id: optionalInputRecipe.recipeID, name: optionalInputModule.name,
        });
        assert.equal(service.Handle_list_optional_input_slots([itemID, blueprintID], session), null);
      }
      const job = read(service.Handle_start(args, session));
      assert.equal(job.run_seconds, plan.duration);
      if (makesOptionalInputModule) {
        assert.deepEqual(job.frozen_plan, plan);
        assert.equal(job.frozen_plan.optional_inputs, undefined);
        for (const [index, ingredient] of blueprint.inputs.entries()) {
          const remainder = inventory.findItemById(inputs[index][0]);
          assert.equal(remainder.chemistryVariant?.quantity ?? remainder.stacksize, ingredient.quantity * cap);
        }
      }
      if (blueprintID === 1031 || blueprintID === 1032) {
        for (const [sliceID] of Object.values<number[]>(inputs)) {
          const slice = inventory.findItemById(sliceID);
          assert.equal(slice.stacksize, cap);
          assert.equal(slice.chemistryVariant, undefined);
        }
      }
      now += plan.duration * 1000;
      const delivered = read(service.Handle_complete([itemID, OUTPUT_CAN, 0], session));
      for (const [index, output] of Object.entries<any>(plan.outputs)) {
        const item = inventory.findItemById(delivered.minted_item_ids[index]);
        assert.equal(item.locationID, OUTPUT_CAN);
        assert.equal(item.typeID, output.type_id);
        assert.equal(item.chemistryVariant?.quantity ?? item.stacksize, output.quantity);
        assert.deepEqual(item.chemistryVariant?.properties ?? {}, output.properties);
        if (makesOptionalInputModule) {
          assert.equal(item.typeID, optionalInputModule.typeID);
          assert.equal(item.categoryID, 7);
          assert.equal(item.singleton, 0);
          assert.equal(item.chemistryVariant, undefined);
          assert.ok(isCreationModuleType(item.typeID));
        }
      }
    }
  }

  assert.equal(shared.size, 140);
  assert.equal(chemistry3712181Catalog.recipes.filter(row => row.recipe_id === 1033).length, 1);
  assert.deepEqual([88067, 87120, 88063].map(typeID => chemistry3712181Catalog.facilities[typeID][1033]), [24, 116, 24]);
  assert.equal(chemistry3712181Catalog.recipes.filter(row => row.recipe_id === 1497).length, 1);
  assert.deepEqual([87162, 88063].map(typeID => chemistry3712181Catalog.facilities[typeID][1497]), [50, 45]);
});
