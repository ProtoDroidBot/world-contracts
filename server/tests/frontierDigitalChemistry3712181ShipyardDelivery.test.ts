"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const config = require("../src/config");
const database = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
const { resolveChemistryAccess } = require("../src/services/frontier/digitalChemistry3712181Access");
const { ASSEMBLY_STATUS_OFFLINE, ASSEMBLY_STATUS_ONLINE } = require("../src/services/frontier/deploymentRuntime");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const historical = require("../src/services/frontier/industryStaticData.json");

const SYSTEM = 30000001;
const OWNER = 140971420;
const SHIP = 299971420;
const INPUT_CAN = SHIP + 1;
const OUTPUT_CAN = SHIP + 2;
const MINI_BERTH = SHIP + 3;
const HEAVY_BERTH = SHIP + 4;
const SHELTER = SHIP + 5;
const HEAVY_SHELTER = SHIP + 6;
const PRINTER = SHIP + 7;
const MAUL = 82430;
const BATTLESHIP = 81907;
const MAUL_RECIPE = 1233;
const LINK_RECIPE = 1227;
const { CARGO_HOLD } = inventory.ITEM_FLAGS;

test("3712181 Chemistry Berths preserve paid runs and deliver packaged hulls only to eligible Shelters", t => {
  const priorConfig = {
    frontierLocalShipyardEnabled: config.frontierLocalShipyardEnabled,
    frontierSmartIndustryJobLaneCount: config.frontierSmartIndustryJobLaneCount,
    frontierSmartIndustryJobLaneCountByTypeID: config.frontierSmartIndustryJobLaneCountByTypeID,
  };
  t.after(() => Object.assign(config, priorConfig));
  config.frontierLocalShipyardEnabled = true;
  config.frontierSmartIndustryJobLaneCount = 2;
  config.frontierSmartIndustryJobLaneCountByTypeID = {};
  let now = 1700000000000;
  t.mock.method(Date, "now", () => now);

  for (const table of ["characters", "items"]) database.ensureTable(table);
  assert.equal(database.write("characters", `/${OWNER}`, {
    characterID: OWNER, accountId: OWNER - 140000000, shipID: SHIP, solarSystemID: SYSTEM,
  }).success, true);

  function seed(itemID, typeID, locationID = SYSTEM, flagID = 0, quantity = 1, customInfo = "") {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID: OWNER, locationID, flagID,
      singleton: locationID === SYSTEM ? 1 : 0, quantity, stacksize: quantity, customInfo });
    const result = database.write("items", `/${itemID}`, item);
    assert.equal(result.success, true, result.errorMsg);
  }

  function construction(typeID, assemblyStatus = ASSEMBLY_STATUS_ONLINE) {
    return JSON.stringify({ evejsFrontierConstruction: {
      assemblyTypeID: typeID, assemblyStatus, ownerID: OWNER, solarSystemID: SYSTEM,
    } });
  }

  seed(SHIP, 97520);
  seed(INPUT_CAN, 23);
  seed(OUTPUT_CAN, 23);
  for (const [itemID, typeID] of [[MINI_BERTH, 88069], [HEAVY_BERTH, 88071], [SHELTER, 88093],
    [HEAVY_SHELTER, 88094], [PRINTER, 87119]]) {
    seed(itemID, typeID, SYSTEM, 0, 1, construction(typeID));
  }
  // Two battleships and two cruisers fill the Shelter's existing 120,000 m³ bay.
  seed(SHIP + 8, BATTLESHIP, SHELTER, CARGO_HOLD, 2);
  seed(SHIP + 9, MAUL, SHELTER, CARGO_HOLD, 2);
  let nextItemID = SHIP + 10;
  function seedMaterials(recipeID, count) {
    return Object.fromEntries(historical.blueprints[recipeID].inputs.map(({ typeID, quantity }, index) => {
      const itemID = nextItemID++;
      seed(itemID, typeID, INPUT_CAN, 0, quantity * count);
      return [index, [itemID]];
    }));
  }
  const maulMaterials = seedMaterials(MAUL_RECIPE, 1);
  const linkMaterials = seedMaterials(LINK_RECIPE, 2);
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const entityIDs = [SHIP, INPUT_CAN, OUTPUT_CAN, MINI_BERTH, HEAVY_BERTH, SHELTER, HEAVY_SHELTER, PRINTER];
  const entities = new Map(entityIDs.map((itemID, index) => [itemID, { itemID, position: { x: index * 100, y: 0, z: 0 } }]));
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  t.mock.method(space, "getSceneForSession", () => ({
    getCommandTimeEntitySurfaceDistance: (first, second) => Math.abs(first.position.x - second.position.x),
  }));
  const session = { characterID: OWNER, _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  const service = new DigitalChemistryService();
  const read = unwrapMarshalValue;
  const fullShelter = inventory.listContainerItems(OWNER, SHELTER, CARGO_HOLD);
  assert.equal(fullShelter.reduce((used, item) => used + inventory.getInventoryItemUnitVolume(item) * item.stacksize, 0),
    inventory.getItemMetadata(88093).capacity);
  const changeHeavyShelter = update => {
    const result = inventory.updateInventoryItem(HEAVY_SHELTER, update);
    assert.equal(result.success, true, result.errorMsg);
  };

  assert.throws(() => resolveChemistryAccess(session, PRINTER).validateDestination(SHELTER, CARGO_HOLD, [{ typeID: MAUL }]),
    /DestinationRefused/);
  const paid = read(service.Handle_start([HEAVY_BERTH, MAUL_RECIPE, maulMaterials, 1, 2], session));
  config.frontierLocalShipyardEnabled = false;
  assert.deepEqual(read(service.Handle_list_recipes([MINI_BERTH], session)), []);
  assert.deepEqual(read(service.Handle_list_recipes([HEAVY_BERTH], session)).map(row => row.recipe_id), [MAUL_RECIPE]);
  const [lane] = read(service.Handle_get_job_lanes([HEAVY_BERTH], session));
  assert.deepEqual([lane.lane_id, lane.enabled, lane.occupied, lane.can_use, lane.job.recipe_job_id],
    [2, false, true, false, paid.recipe_job_id]);
  assert.throws(() => service.Handle_preview([MINI_BERTH, LINK_RECIPE, linkMaterials, 1], session), /FacilityOffline/);
  assert.throws(() => service.Handle_start([MINI_BERTH, LINK_RECIPE, linkMaterials, 1], session), /FacilityOffline/);
  assert.throws(() => service.Handle_complete([HEAVY_BERTH, SHELTER, CARGO_HOLD, 2], session), /TimerNotReached/);
  now += historical.blueprints[MAUL_RECIPE].runTime * 1000;

  assert.throws(() => service.Handle_complete([HEAVY_BERTH, SHELTER, CARGO_HOLD, 2], session), /DestinationFull/);
  assert.equal(read(service.Handle_get_facility_job([HEAVY_BERTH, 2], session)).recipe_job_id, paid.recipe_job_id);
  assert.throws(() => service.Handle_complete([HEAVY_BERTH, HEAVY_SHELTER, 0, 2], session), /DestinationRefused/);
  changeHeavyShelter(item => ({ ...item, ownerID: OWNER + 1 }));
  assert.throws(() => service.Handle_complete([HEAVY_BERTH, HEAVY_SHELTER, CARGO_HOLD, 2], session), /DestinationRefused/);
  changeHeavyShelter(item => ({ ...item, ownerID: OWNER, customInfo: construction(88094, ASSEMBLY_STATUS_OFFLINE) }));
  assert.throws(() => service.Handle_complete([HEAVY_BERTH, HEAVY_SHELTER, CARGO_HOLD, 2], session), /DestinationRefused/);
  changeHeavyShelter(item => ({ ...item, customInfo: construction(88094) }));
  entities.get(HEAVY_SHELTER).position.x = 5001;
  assert.throws(() => service.Handle_complete([HEAVY_BERTH, HEAVY_SHELTER, CARGO_HOLD, 2], session), /DestinationOutOfRange/);
  entities.get(HEAVY_SHELTER).position.x = 5000;
  const completed = read(service.Handle_complete([HEAVY_BERTH, HEAVY_SHELTER, CARGO_HOLD, 2], session));
  const maul = inventory.findItemById(completed.minted_item_ids[0]);
  assert.deepEqual([maul.typeID, maul.locationID, maul.flagID, maul.stacksize, maul.singleton],
    [MAUL, HEAVY_SHELTER, CARGO_HOLD, 1, 0]);
  assert.equal(inventory.getInventoryItemUnitVolume(maul), 10_000);
  assert.throws(() => service.Handle_complete([HEAVY_BERTH, HEAVY_SHELTER, CARGO_HOLD, 2], session), /NothingToComplete/);
  assert.deepEqual(read(service.Handle_list_recipes([HEAVY_BERTH], session)), []);

  config.frontierLocalShipyardEnabled = true;
  service.Handle_start([MINI_BERTH, LINK_RECIPE, linkMaterials, 2], session);
  config.frontierLocalShipyardEnabled = false;
  service.Handle_discontinue([MINI_BERTH], session);
  now += historical.blueprints[LINK_RECIPE].runTime * 1000;
  assert.throws(() => service.Handle_complete([MINI_BERTH, HEAVY_SHELTER, CARGO_HOLD], session), /DestinationRefused/);
  const discontinued = read(service.Handle_complete([MINI_BERTH, OUTPUT_CAN, 0], session));
  assert.equal(inventory.findItemById(discontinued.minted_item_ids[0]).typeID, 87698);
  for (const [index, { typeID, quantity }] of historical.blueprints[LINK_RECIPE].inputs.entries()) {
    const refund = inventory.findItemById(discontinued.refunded_item_ids[index]);
    assert.equal(refund.locationID, OUTPUT_CAN);
    assert.equal(refund.typeID, typeID);
    assert.equal(refund.chemistryVariant?.quantity ?? refund.stacksize, quantity);
  }
});
