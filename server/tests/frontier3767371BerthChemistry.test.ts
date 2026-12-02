import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

const BUILD = 3767371;
const SYSTEM = 30000004;
const OWNER = 140976741;
const CAPSULE = 299976900;
const FIELD_STORAGE = CAPSULE + 1;
const BATTLESHIP_HAULER = FIELD_STORAGE + 1;
const RUNNER = 10084216;
const START = 1_700_000_000_000;
const LORHA = 82426;
const MAUL = 82430;
const CHUMAQ = 81611;
const GRUS = 81906;
const CARUDA = 81907;
const BATTLESHIP_DELIVERY = { volume: 50_000, haulerTypeID: CHUMAQ, haulerID: BATTLESHIP_HAULER };
const FLEGEL_DELIVERY = { typeID: 82431, volume: 10_000, haulerTypeID: CHUMAQ };
const MAUL_DELIVERY = { typeID: MAUL, volume: 10_000, haulerTypeID: CHUMAQ };
const BERTH_TIERS = [
  { facilityTypeID: 88069, expectedCount: 9, deliveries: {
    [RUNNER]: { typeID: 84216, volume: 500, haulerTypeID: MAUL },
    10084213: { typeID: 84213, volume: 500, haulerTypeID: MAUL },
    10077799: { typeID: 77799, volume: 20_500, haulerTypeID: MAUL },
  } },
  { facilityTypeID: 88070, expectedCount: 21, deliveries: {
    10081810: { typeID: 81810, volume: 2500, haulerTypeID: LORHA },
    10082427: { typeID: 82427, volume: 5000, haulerTypeID: LORHA },
    10082431: FLEGEL_DELIVERY,
    1233: MAUL_DELIVERY,
  } },
  { facilityTypeID: 88071, expectedCount: 6, deliveries: {
    10081906: { ...BATTLESHIP_DELIVERY, typeID: GRUS },
    10081907: { ...BATTLESHIP_DELIVERY, typeID: CARUDA },
    10082431: FLEGEL_DELIVERY,
    10082483: { typeID: 82483, volume: 15_000, haulerTypeID: MAUL },
    1233: MAUL_DELIVERY,
    1234: { typeID: CHUMAQ, volume: 15_000, haulerTypeID: CHUMAQ },
  } },
];
const DELIVERY_RECIPE_IDS = new Set(BERTH_TIERS.flatMap(({ deliveries }) => Object.keys(deliveries).map(Number)));

// Run with the isolated test runner, a 3767371 seed as EVEJS_TEST_STORE_BASELINE_ROOT,
// and EVEJS_TEST_3767371_BERTH_CHEMISTRY=1.
test("3767371 Berths start every recipe and deliver the qualified legacy hulls and control hulls once", {
  skip: process.env.EVEJS_TEST_3767371_BERTH_CHEMISTRY !== "1",
}, async t => {
  process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3767371";
  assert.equal(process.env.EVEJS_TEST_STORE_ISOLATED, "1");
  const attestation = JSON.parse(fs.readFileSync(process.env.EVEJS_TEST_STORE_ATTESTATION, "utf8"));
  assert.equal(path.resolve(process.env.EVEJS_GAMESTORE_DATA_DIR), path.resolve(attestation.dataDir));
  const seed = JSON.parse(fs.readFileSync(path.join(attestation.baselineRoot, "manifest.json"), "utf8"));
  assert.equal(seed.build, BUILD);

  const config = require("../src/config");
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const space = require("../src/space/runtime");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const { FIELD_STORAGE_INVENTORY_FLAG } = require("../src/services/frontier/fieldStorageInventoryRuntime");
  const { chemistry3767371Catalog: catalog } = require("../src/services/frontier/digitalChemistry3767371Catalog");
  const { recipesAtFacility } = require("../src/services/frontier/digitalChemistry3712181Plan");
  const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
  const InvBroker = require("../src/services/inventory/invBrokerService");
  const { buildDict, buildList, unwrapMarshalValue: read } = require("../src/services/_shared/serviceHelpers");
  const { CARGO_HOLD, HANGAR } = inventory.ITEM_FLAGS;

  assert.equal(config.clientBuild, BUILD);
  config.frontierLocalShipyardEnabled = true;
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: START });
  const entities = new Map([
    [CAPSULE, { itemID: CAPSULE, position: { x: 0, y: 0, z: 0 } }],
    [FIELD_STORAGE, { itemID: FIELD_STORAGE, position: { x: 100, y: 0, z: 0 } }],
    [BATTLESHIP_HAULER, { itemID: BATTLESHIP_HAULER, position: { x: 0, y: 0, z: 0 } }],
  ]);
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  t.mock.method(space, "getSceneForSession", () => ({
    getCommandTimeEntitySurfaceDistance: (first, second) => Math.abs(first.position.x - second.position.x),
  }));
  const session = {
    characterID: OWNER, shipid: CAPSULE, _space: { shipID: CAPSULE, systemID: SYSTEM },
    clientBuild: BUILD, compatibilityProfile: "frontier", sendNotification() {},
  };

  function checked(result) {
    assert.equal(result.success, true, result.errorMsg);
  }
  function seedItem(itemID, typeID, fields: Record<string, unknown> = {}) {
    checked(database.write("items", `/${itemID}`, inventory.buildInventoryItem({
      itemID, typeID, ownerID: OWNER, locationID: SYSTEM, flagID: 0, singleton: 1, ...fields,
    })));
  }
  function seedAssembly(itemID, typeID) {
    seedItem(itemID, typeID, { customInfo: deployment._testing.writeConstructionState(null, {
      assemblyTypeID: typeID, assemblyStatus: deployment.ASSEMBLY_STATUS_ONLINE,
      ownerID: OWNER, solarSystemID: SYSTEM, completedAtMs: START,
    }) });
    entities.set(itemID, { itemID, position: { x: 200, y: 0, z: 0 } });
  }
  function inputArgs(itemIDs: number[]) {
    return buildDict(itemIDs.map((itemID, index) => [index, buildList([itemID])]));
  }

  for (const table of ["characters", "items"]) assert.equal(database.ensureTable(table), true);
  checked(database.write("characters", `/${OWNER}`, { characterID: OWNER, accountId: 1, shipID: CAPSULE, solarSystemID: SYSTEM }));
  seedItem(CAPSULE, 670);
  seedAssembly(FIELD_STORAGE, 87566);
  seedItem(BATTLESHIP_HAULER, CHUMAQ);
  let nextID = BATTLESHIP_HAULER + 1;
  const foreignMaterial = nextID++, wrongBayMaterial = nextID++;
  seedItem(foreignMaterial, 78418, { ownerID: OWNER + 1, locationID: CAPSULE, flagID: CARGO_HOLD, singleton: 0, quantity: 11 });
  seedItem(wrongBayMaterial, 78418, { locationID: CAPSULE, flagID: HANGAR, singleton: 0, quantity: 11 });

  const tiers = BERTH_TIERS.map(({ facilityTypeID, expectedCount, deliveries }) => {
    const recipes = recipesAtFacility(catalog, facilityTypeID);
    assert.equal(recipes.length, expectedCount);
    assert.deepEqual(recipes.map(recipe => recipe.recipe_id).filter(id => DELIVERY_RECIPE_IDS.has(id)).sort(),
      Object.keys(deliveries).map(Number).sort(), `packaged hull recipes for facility type ${facilityTypeID}`);
    return { facilityTypeID, cases: recipes.map((recipe, recipeIndex) => {
      const facilityID = nextID++;
      seedAssembly(facilityID, facilityTypeID);
      const delivery = deliveries[recipe.recipe_id];
      let haulerID = delivery?.haulerID ?? null;
      if (delivery && haulerID === null) {
        haulerID = nextID++;
        seedItem(haulerID, delivery.haulerTypeID);
        entities.set(haulerID, { itemID: haulerID, position: { x: 0, y: 0, z: 0 } });
      }
      const stock = recipe.inputs.map(({ index, typeID, quantity }) => {
        const itemID = nextID++;
        const fromFieldStorage = recipe.recipe_id !== RUNNER && index === 0;
        const locationID = fromFieldStorage ? FIELD_STORAGE : CAPSULE;
        const flagID = fromFieldStorage && recipeIndex % 2 === 0 ? FIELD_STORAGE_INVENTORY_FLAG : CARGO_HOLD;
        const stocked = recipe.recipe_id === RUNNER ? [11, 60, 200][index] : quantity * 2;
        seedItem(itemID, typeID, { locationID, flagID, singleton: 0, quantity: stocked });
        return { itemID, locationID, flagID, stocked };
      });
      return { facilityID, recipe, stock, delivery, haulerID };
    }) };
  });
  checked(database.flushAllSync());
  inventory.resetInventoryStoreForTests();
  assert.equal(inventory.findItemById(CAPSULE).capacity, 0);
  const service = new DigitalChemistryService();
  const inventoryService = new InvBroker();
  const variantDetails = itemIDs => read(inventoryService.Handle_GetVariantDetails([buildList(itemIDs)], session));

  await t.test("each packaged hull recipe is rejected outside its assigned Berth tiers", async () => {
    const deliveryCases = new Map<number, { itemID: number }[]>(tiers.flatMap(({ cases }) => cases
      .filter(({ delivery }) => delivery)
      .map(({ recipe, stock }) => [recipe.recipe_id, stock] as const)));
    for (const { cases } of tiers) {
      const facilityID = cases[0].facilityID;
      const assignedRecipes = new Set(cases.map(({ recipe }) => recipe.recipe_id));
      for (const [recipeID, stock] of deliveryCases) {
        if (assignedRecipes.has(recipeID)) continue;
        const itemIDs = stock.map(({ itemID }) => itemID);
        await assert.rejects(async () => service.Handle_start([facilityID, recipeID, inputArgs(itemIDs), 1], session),
          /DigitalChemistryFacilityError_RecipeNotAtFacility/);
        assert.equal(service.Handle_get_facility_job([facilityID], session), null);
      }
    }
  });

  for (const { facilityTypeID, cases } of tiers) {
    await t.test(`Berth type ${facilityTypeID}`, async () => {
      const recipes = read(service.Handle_list_recipes([cases[0].facilityID], session));
      assert.deepEqual(recipes, cases.map(({ recipe }) => ({ recipe_id: recipe.recipe_id, name: recipe.name })));
      for (const { facilityID, recipe, stock, delivery, haulerID } of cases) {
        const recipeID = recipe.recipe_id;
        const itemIDs = stock.map(({ itemID }) => itemID);
        const args = [facilityID, recipeID, inputArgs(itemIDs), 1];
        const before = variantDetails(itemIDs);
        if (recipeID === RUNNER) {
          for (const deniedID of [foreignMaterial, wrongBayMaterial]) {
            const denied = [facilityID, recipeID, inputArgs([deniedID, ...itemIDs.slice(1)]), 1];
            await assert.rejects(async () => service.Handle_start(denied, session), /DigitalChemistryInputError_AccessDenied/);
          }
          assert.equal(service.Handle_get_facility_job([facilityID], session), null);
        }
        const preview = read(service.Handle_preview(args, session));
        assert.equal(preview.duration, recipe.duration);
        for (const { index, typeID, quantity } of recipe.inputs) {
          const { itemID, stocked } = stock[index];
          const input = preview.inputs[index];
          assert.deepEqual([before[itemID].type_id, before[itemID].quantity], [typeID, stocked]);
          assert.deepEqual([input.type_id, input.consumed, input.remainder], [typeID, quantity, stocked - quantity]);
        }
        for (const { index, typeID, quantity } of recipe.outputs) {
          assert.deepEqual([preview.outputs[index].type_id, preview.outputs[index].quantity], [typeID, quantity]);
        }
        const job = read(await service.Handle_start(args, session));
        assert.equal(job.recipe_id, recipeID);
        assert.deepEqual(job.frozen_plan, preview);
        assert.equal(read(service.Handle_get_facility_job([facilityID], session)).recipe_job_id, job.recipe_job_id);
        const after = variantDetails(itemIDs);
        for (const { index, quantity } of recipe.inputs) {
          const { itemID, locationID, flagID, stocked } = stock[index];
          const remainder = inventory.findItemById(itemID);
          assert.deepEqual([remainder.locationID, remainder.flagID, remainder.singleton, remainder.stacksize],
            [locationID, flagID, 0, stocked - quantity]);
          assert.deepEqual([after[itemID].variant_id, after[itemID].quantity], [before[itemID].variant_id, stocked - quantity]);
        }
        if (delivery) {
          const deliverySession = { ...session, shipid: haulerID, _space: { ...session._space, shipID: haulerID } };
          const destination = [facilityID, haulerID, CARGO_HOLD];
          const collect = async () => service.Handle_complete(destination, deliverySession);
          const cargoItemIDs = () => inventory.listContainerItems(OWNER, haulerID, CARGO_HOLD).map(item => item.itemID);
          const existingCargo = cargoItemIDs();
          await assert.rejects(collect, /TimerNotReached/);
          t.mock.timers.tick(recipe.duration * 1000);
          if (recipeID === RUNNER) {
            await assert.rejects(async () => service.Handle_complete([facilityID, CAPSULE, CARGO_HOLD], session), /DestinationRefused/);
            assert.equal(read(service.Handle_get_facility_job([facilityID], session)).recipe_job_id, job.recipe_job_id);
          }
          const completed = read(await collect());
          assert.equal(completed.recipe_job_id, job.recipe_job_id);
          assert.equal(completed.state, 4);
          assert.deepEqual(Object.keys(completed.minted_item_ids), ["0"]);
          const hull = inventory.findItemById(completed.minted_item_ids[0]);
          assert.deepEqual([hull.typeID, hull.ownerID, hull.locationID, hull.flagID, hull.stacksize, hull.singleton],
            [delivery.typeID, OWNER, haulerID, CARGO_HOLD, 1, 0]);
          assert.equal(hull.chemistryVariant, undefined);
          assert.equal(inventory.getInventoryItemUnitVolume(hull), delivery.volume);
          assert.equal(service.Handle_get_facility_job([facilityID], deliverySession), null);
          await assert.rejects(collect, /NothingToComplete/);
          assert.deepEqual(cargoItemIDs().sort(), [...existingCargo, hull.itemID].sort());
        }
      }
    });
  }
  await t.test("stock Chumaq cargo holds both packaged battleships", () => {
    const haulerSession = { ...session, shipid: BATTLESHIP_HAULER,
      _space: { ...session._space, shipID: BATTLESHIP_HAULER }, currentBoundObjectID: null };
    haulerSession.currentBoundObjectID = inventoryService._extractBoundObjectId(
      inventoryService.Handle_GetInventoryFromId([BATTLESHIP_HAULER], haulerSession, {}),
    );
    assert.ok(haulerSession.currentBoundObjectID);
    assert.deepEqual(inventory.listContainerItems(OWNER, BATTLESHIP_HAULER, CARGO_HOLD)
      .map(item => item.typeID).sort(), [GRUS, CARUDA]);
    assert.deepEqual(read(inventoryService.Handle_GetCapacity([CARGO_HOLD], haulerSession)), {
      capacity: 312_000, used: 100_000,
    });
  });
  checked(database.flushAllSync());
  database._closeSqliteForTests();
});
