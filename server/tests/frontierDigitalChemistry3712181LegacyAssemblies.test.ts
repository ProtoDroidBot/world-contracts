"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const database = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
const { getActiveDigitalChemistryJobForFacility } = require("../src/services/frontier/digitalChemistry3712181Runtime");
const { ASSEMBLY_STATUS_OFFLINE, ASSEMBLY_STATUS_ONLINE } = require("../src/services/frontier/deploymentRuntime");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const historical = require("../src/services/frontier/industryStaticData.json");
const retailChemistry = require("../src/services/frontier/data/chemistry3712181.json");

const SYSTEM = 30000001;
const OWNER = 140971380;
const SHIP = 299971380;
const INPUT_CAN = SHIP + 1;
const OUTPUT_CAN = SHIP + 2;
const ASSEMBLER = { itemID: SHIP + 3, typeID: 88068, expectedRecipes: 117, complete: [1102, 1115] };
const NURSERY = { itemID: SHIP + 4, typeID: 91978, expectedRecipes: 3, complete: [1475] };

function historicalRecipeIDs(facilityTypeID: number): number[] {
  return historical.facilities[facilityTypeID].blueprints.map(row => row.blueprintID).sort((a, b) => a - b);
}

test("3712181 Assembler and Nursery run converted blueprints through Digital Chemistry", t => {
  let now = 1700000000000;
  t.mock.method(Date, "now", () => now);

  for (const table of ["characters", "items"]) database.ensureTable(table);
  const pilot = database.write("characters", `/${OWNER}`, {
    characterID: OWNER, accountId: OWNER - 140000000, shipID: SHIP, solarSystemID: SYSTEM,
  });
  assert.equal(pilot.success, true, pilot.errorMsg);

  function seed(itemID, typeID, locationID = SYSTEM, quantity = 1, customInfo = "") {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID: OWNER, locationID, flagID: 0,
      singleton: locationID === SYSTEM ? 1 : 0, quantity, stacksize: quantity, customInfo });
    const result = database.write("items", `/${itemID}`, item);
    assert.equal(result.success, true, result.errorMsg);
  }

  function construction(typeID, assemblyStatus) {
    return JSON.stringify({ evejsFrontierConstruction: {
      assemblyTypeID: typeID, assemblyStatus, ownerID: OWNER, solarSystemID: SYSTEM,
    } });
  }

  seed(SHIP, 97520);
  seed(INPUT_CAN, 23);
  seed(OUTPUT_CAN, 23);
  const recipes = new Map();
  let nextItemID = SHIP + 5;
  for (const facility of [ASSEMBLER, NURSERY]) {
    const metadata = inventory.getItemMetadata(facility.typeID);
    assert.equal(metadata.categoryID, 22);
    assert.equal(metadata.published, false);
    seed(facility.itemID, facility.typeID, SYSTEM, 1, construction(facility.typeID, ASSEMBLY_STATUS_ONLINE));
    for (const assignment of historical.facilities[facility.typeID].blueprints) {
      const blueprint = historical.blueprints[assignment.blueprintID];
      const cap = Math.min(assignment.maxInputRuns, assignment.maxOutputRuns);
      assert.ok(blueprint.outputs.every(({ typeID }) => inventory.getItemMetadata(typeID).groupID > 0));
      const materials = blueprint.inputs.map(({ typeID, quantity }) => {
        const itemID = nextItemID++;
        const stock = quantity * (cap + 1);
        assert.ok(inventory.getItemMetadata(typeID).groupID > 0);
        seed(itemID, typeID, INPUT_CAN, stock);
        return { itemID, typeID, quantity, stock };
      });
      recipes.set(assignment.blueprintID, { blueprint, cap, materials });
    }
  }
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const entities = new Map([SHIP, INPUT_CAN, OUTPUT_CAN, ASSEMBLER.itemID, NURSERY.itemID].map((itemID, index) =>
    [itemID, { itemID, position: { x: index * 100, y: 0, z: 0 } }]));
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  t.mock.method(space, "getSceneForSession", () => ({
    getCommandTimeEntitySurfaceDistance: (first, second) => Math.abs(first.position.x - second.position.x),
  }));
  const session = { characterID: OWNER, _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  const service = new DigitalChemistryService();
  for (const facility of [ASSEMBLER, NURSERY]) {
    const recipesAtFacility = unwrapMarshalValue(service.Handle_list_recipes([facility.itemID], session));
    assert.equal(recipesAtFacility.length, facility.expectedRecipes);
    assert.deepEqual(recipesAtFacility.map(row => row.recipe_id).sort((a, b) => a - b), historicalRecipeIDs(facility.typeID));
  }
  assert.throws(() => service.Handle_list_recipes([ASSEMBLER.itemID], { ...session, characterID: OWNER + 1 }), /FacilityError_AccessDenied/);

  const offline = inventory.updateInventoryItem(NURSERY.itemID, item => ({
    ...item, customInfo: construction(NURSERY.typeID, ASSEMBLY_STATUS_OFFLINE),
  }));
  assert.equal(offline.success, true, offline.errorMsg);
  assert.throws(() => service.Handle_list_recipes([NURSERY.itemID], session), /FacilityError_FacilityOffline/);
  const online = inventory.updateInventoryItem(NURSERY.itemID, item => ({
    ...item, customInfo: construction(NURSERY.typeID, ASSEMBLY_STATUS_ONLINE),
  }));
  assert.equal(online.success, true, online.errorMsg);

  for (const [facility, otherFacility] of [[ASSEMBLER, NURSERY], [NURSERY, ASSEMBLER]]) {
    for (const blueprintID of historicalRecipeIDs(facility.typeID)) {
      const { blueprint, cap, materials } = recipes.get(blueprintID);
      const inputs = Object.fromEntries(materials.map(({ itemID }, index) => [index, [itemID]]));
      const args = [facility.itemID, blueprintID, inputs, 1];
      const preview = unwrapMarshalValue(service.Handle_preview(args, session));
      assert.equal(preview.max_multiplier, cap);
      assert.equal(preview.duration, blueprint.runTime);
      assert.deepEqual(Object.values<{ type_id: number; consumed: number }>(preview.inputs)
        .map(({ type_id, consumed }) => [type_id, consumed]),
        blueprint.inputs.map(({ typeID, quantity }) => [typeID, quantity]));
      assert.deepEqual(Object.values<{ type_id: number; quantity: number; properties: object }>(preview.outputs)
        .map(({ type_id, quantity, properties }) => [type_id, quantity, properties]),
        blueprint.outputs.map(({ typeID, quantity }) => [typeID, quantity, retailChemistry.defaultProperties[typeID] || {}]));
      assert.throws(() => service.Handle_preview([facility.itemID, blueprintID, inputs, cap + 1], session), /MultiplierOutOfRange/);
      assert.throws(() => service.Handle_start([otherFacility.itemID, blueprintID, inputs, 1], session), /RecipeNotAtFacility/);
      assert.ok(materials.every(({ itemID, stock }) => inventory.findItemById(itemID).stacksize === stock));

      if (!facility.complete.includes(blueprintID)) continue;
      const job = unwrapMarshalValue(service.Handle_start(args, session));
      assert.equal(job.facility_id, facility.itemID);
      assert.equal(job.run_seconds, blueprint.runTime);
      assert.equal(job.end_time - job.start_time, BigInt(blueprint.runTime) * 10000000n);
      assert.equal(getActiveDigitalChemistryJobForFacility(inventory.findItemById(facility.itemID))?.jobID, job.recipe_job_id);
      for (const material of materials) {
        const item = inventory.findItemById(material.itemID);
        assert.equal(item.chemistryVariant?.quantity ?? item.stacksize, material.stock - material.quantity);
      }
      assert.throws(() => service.Handle_complete([facility.itemID, OUTPUT_CAN, 0], session), /TimerNotReached/);
      now += blueprint.runTime * 1000;
      const completed = unwrapMarshalValue(service.Handle_complete([facility.itemID, OUTPUT_CAN, 0], session));
      assert.equal(completed.state, 4);
      for (const [index, output] of blueprint.outputs.entries()) {
        const item = inventory.findItemById(completed.minted_item_ids[index]);
        assert.equal(item.typeID, output.typeID);
        assert.equal(item.flagID, 0);
        assert.equal(item.locationID, OUTPUT_CAN);
        const properties = retailChemistry.defaultProperties[output.typeID];
        if (properties) {
          assert.equal(item.singleton, 1);
          assert.equal(item.chemistryVariant.quantity, output.quantity);
          assert.deepEqual(item.chemistryVariant.properties, properties);
        } else {
          assert.equal(item.stacksize, output.quantity);
          assert.equal(item.singleton, 0);
          assert.equal(item.chemistryVariant, undefined);
        }
      }
      assert.equal(getActiveDigitalChemistryJobForFacility(inventory.findItemById(facility.itemID)), null);
      assert.throws(() => service.Handle_complete([facility.itemID, OUTPUT_CAN, 0], session), /NothingToComplete/);
    }
  }
});
