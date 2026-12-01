"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const MINI_PRINTER_TYPE = 87119;
const PRINTER_TYPE = 88067;
const HEAT_FRAME_RECIPE = 31;
const CARBON_TYPE = 96700;
const HEAT_FRAME_TYPE = 98176;
const SUPPLY_RECIPES = [31, 65, 69, 156, 198];
const RUN_PRINTER_FIXTURE = process.env.EVEJS_TEST_3767371_RETAIL_CHEMISTRY_FIXTURE === "1";

if (!RUN_PRINTER_FIXTURE) test("3767371 retains retail Chemistry and composes compatible local assignments", () => {
  const { chemistry3767371Catalog: target } = require("../src/services/frontier/digitalChemistry3767371Catalog");
  const retail = require("../src/services/frontier/data/chemistry3767371.json");
  assert.equal(retail.build, 3767371);
  assert.equal(retail.recipes.length, 207);
  assert.equal(Object.keys(retail.facilities).length, 9);
  for (const [typeID, assignments] of Object.entries<Record<string, number>>(retail.facilities)) {
    for (const [recipeID, cap] of Object.entries(assignments)) assert.equal(target.facilities[typeID][recipeID], cap);
  }
  for (const typeID of [MINI_PRINTER_TYPE, PRINTER_TYPE]) {
    for (const recipeID of SUPPLY_RECIPES) assert.ok(target.facilities[typeID][recipeID] > 0);
    for (const recipeID of [258, 260, 10098323]) assert.equal(target.facilities[typeID][recipeID], undefined);
  }
  assert.deepEqual(target.recipes.slice(0, retail.recipes.length), retail.recipes);
  assert.equal(target.facilities[MINI_PRINTER_TYPE][33], 5);
  assert.equal(target.facilities[MINI_PRINTER_TYPE][143], 5);
  assert.equal(target.facilities[88070][10098323], 1);
  assert.equal(target.facilities[88069][10084216], 1);
  assert.ok(target.facilities[88071][1234] > 0);
  const recipe1010 = target.recipes.find(recipe => recipe.recipe_id === 1010);
  assert.equal(recipe1010.transforms.find(transform => transform.propertyID === 142).fixedValue,
    retail.defaultProperties[82128][142]);
});

if (!RUN_PRINTER_FIXTURE) test("3767371 printer jobs use exact-build variants, preserve paid runs, and refund unused continuous inputs", {
  skip: process.env.EVEJS_TEST_3767371_RETAIL_CHEMISTRY !== "1",
}, () => {
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    EVEJS_TEST_3767371_RETAIL_CHEMISTRY_FIXTURE: "1",
    EVEJS_CLIENT_BUILD_PROFILE: "frontier-3767371",
    EVEJS_FRONTIER_3767371_RETAIL_CHEMISTRY_ENABLED: "false",
  };
  delete env.NODE_TEST_CONTEXT;
  const result = spawnSync(process.execPath, ["--require", require.resolve("./helpers/isolatedGameStore"), __filename], {
    env, encoding: "utf8", timeout: 90_000,
  });
  if (result.error) throw result.error;
  assert.equal(result.status, 0, `${result.stdout}\n${result.stderr}`);
});

if (RUN_PRINTER_FIXTURE) test("target printer job lifecycle", async t => {
  assert.equal(process.env.EVEJS_TEST_STORE_ISOLATED, "1");
  const attestation = JSON.parse(fs.readFileSync(process.env.EVEJS_TEST_STORE_ATTESTATION, "utf8"));
  assert.equal(path.resolve(process.env.EVEJS_GAMESTORE_DATA_DIR), path.resolve(attestation.dataDir));
  const seed = JSON.parse(fs.readFileSync(path.join(attestation.baselineRoot, "manifest.json"), "utf8"));
  assert.equal(seed.build, 3767371);
  const config = require("../src/config");
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const space = require("../src/space/runtime");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
  const InvBroker = require("../src/services/inventory/invBrokerService");
  const { buildDict, buildList, unwrapMarshalValue: read } = require("../src/services/_shared/serviceHelpers");
  const { CARGO_HOLD, HANGAR } = inventory.ITEM_FLAGS;
  assert.equal(config.clientBuild, 3767371);
  assert.equal(config.frontier3767371RetailChemistryEnabled, false);

  const characterID = 140976732;
  const shipID = 299976741;
  const miniPrinter = shipID + 1, printer = shipID + 2, refinery = shipID + 3, input = shipID + 4;
  const systemID = 30000004;
  const clock = 1_700_000_000_000;
  const session = { characterID, charid: characterID, shipid: shipID, solarsystemid: systemID, solarsystemid2: systemID,
    _space: { shipID, systemID }, sendNotification() {} };
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: clock });
  const entities = new Map([shipID, miniPrinter, printer, refinery].map((itemID, index) => [
    itemID, { itemID, position: { x: index * 100, y: 0, z: 0 } },
  ]));
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  t.mock.method(space, "getSceneForSession", () => ({ getCommandTimeEntitySurfaceDistance: () => 100 }));

  function checked(result) {
    assert.equal(result.success, true, result.errorMsg);
    return result.data;
  }
  for (const table of ["characters", "items"]) assert.equal(database.ensureTable(table), true);
  checked(database.write("characters", `/${characterID}`, { characterID, accountId: 1, shipID, solarSystemID: systemID }));
  function item(itemID, typeID, fields: Record<string, unknown> = {}) {
    return inventory.buildInventoryItem({ itemID, typeID, ownerID: characterID, locationID: systemID, flagID: 0, singleton: 1, ...fields });
  }
  checked(database.write("items", `/${shipID}`, item(shipID, 82430)));
  for (const [itemID, typeID] of [[miniPrinter, MINI_PRINTER_TYPE], [printer, PRINTER_TYPE], [refinery, 88063]]) {
    checked(database.write("items", `/${itemID}`, item(itemID, typeID, {
      customInfo: deployment._testing.writeConstructionState(null, { assemblyTypeID: typeID,
        assemblyStatus: deployment.ASSEMBLY_STATUS_ONLINE, ownerID: characterID, solarSystemID: systemID, completedAtMs: clock }),
    })));
  }
  const { defaultProperties } = require("../src/services/frontier/data/chemistry3767371.json");
  const carbonProperties = defaultProperties[CARBON_TYPE];
  checked(database.write("items", `/${input}`, item(input, CARBON_TYPE, { locationID: shipID, flagID: CARGO_HOLD,
    chemistryVariant: { quantity: 8440.125, properties: carbonProperties } })));
  checked(database.flushAllSync());
  inventory.resetInventoryStoreForTests();

  const service = new DigitalChemistryService();
  const industry = require("../src/services/frontier/industryBlueprints");
  const args = [miniPrinter, HEAT_FRAME_RECIPE, buildDict([[0, buildList([input])]]), 2];
  assert.ok(industry.getBlueprintForFacility(MINI_PRINTER_TYPE, 1010));
  assert.deepEqual(read(service.Handle_list_recipes([miniPrinter], session)), []);
  await assert.rejects(async () => service.Handle_start(args, session), /FacilityOffline/);
  config.frontier3767371RetailChemistryEnabled = true;
  config.frontierSmartIndustryJobLaneCount = 2;
  assert.equal(industry.getBlueprintForFacility(MINI_PRINTER_TYPE, 1010), null);
  assert.ok(industry.getStoredBlueprintForFacility(MINI_PRINTER_TYPE, 1010));
  const { chemistry3767371Catalog: target } = require("../src/services/frontier/digitalChemistry3767371Catalog");
  for (const [itemID, typeID] of [[miniPrinter, MINI_PRINTER_TYPE], [printer, PRINTER_TYPE], [refinery, 88063]]) {
    const recipes = read(service.Handle_list_recipes([itemID], session));
    assert.deepEqual(recipes.map(recipe => recipe.recipe_id).sort((a, b) => a - b),
      Object.keys(target.facilities[typeID]).map(Number).sort((a, b) => a - b));
  }
  assert.equal(service.Handle_get_facility_job([printer, 2], session), null);
  assert.throws(() => service.Handle_get_facility_job([printer, 3], session), /InvalidJobLane/);
  assert.throws(() => service.Handle_preview([miniPrinter, 258, ...args.slice(2)], session), /RecipeNotFound/);

  const preview = read(service.Handle_preview(args, session));
  assert.equal(preview.duration, 74);
  assert.equal(preview.inputs[0].consumed, 8440);
  assert.equal(preview.outputs[0].type_id, HEAT_FRAME_TYPE);
  assert.equal(preview.outputs[0].properties[142], 3376);
  const job = read(await service.Handle_start(args, session));
  assert.equal(job.multiplier, 2);
  assert.equal(inventory.findItemById(input).chemistryVariant.quantity, 0.125);
  const saved = checked(database.read("digitalChemistryState", `/3767371:facility:${miniPrinter}`));
  assert.deepEqual(saved.settlementTypes, {
    [CARBON_TYPE]: { neotype: true, quantityKind: "continuous" },
    [HEAT_FRAME_TYPE]: { neotype: true, quantityKind: "discrete" },
  });
  assert.equal(database.read("digitalChemistryState", `/3712181:facility:${miniPrinter}`).success, false);
  assert.deepEqual(deployment.dismantleAssembly(session, miniPrinter, { requireUnderConstruction: true }),
    { success: false, errorMsg: "ASSEMBLY_OCCUPIED" });

  config.frontier3767371RetailChemistryEnabled = false;
  assert.deepEqual(read(service.Handle_list_recipes([miniPrinter], session)).map(recipe => recipe.recipe_id), [HEAT_FRAME_RECIPE]);
  const [lane] = read(service.Handle_get_job_lanes([miniPrinter], session));
  assert.equal(lane.enabled, false);
  assert.equal(lane.job.recipe_job_id, job.recipe_job_id);
  const stopping = read(service.Handle_discontinue([miniPrinter], session));
  assert.equal(stopping.runs_produced, 1);
  t.mock.timers.tick(37_000);
  await assert.rejects(async () => service.Handle_complete([miniPrinter, shipID, HANGAR], session), /DestinationRefused/);
  const completed = read(await service.Handle_complete([miniPrinter, shipID, CARGO_HOLD], session));
  const frameID = completed.minted_item_ids[0], refundID = completed.refunded_item_ids[0];
  const details = read(new InvBroker().Handle_GetVariantDetails([buildList([input, frameID, refundID])], session));
  assert.equal(details[frameID].type_id, HEAT_FRAME_TYPE);
  assert.equal(details[frameID].quantity, 1);
  assert.equal(details[frameID].properties[142], 3376);
  assert.equal(details[refundID].type_id, CARBON_TYPE);
  assert.equal(details[refundID].quantity_kind, "continuous");
  assert.equal(details[refundID].quantity, 4220);
  assert.equal(details[refundID].variant_id, details[input].variant_id);
  await assert.rejects(async () => service.Handle_complete([miniPrinter, shipID, CARGO_HOLD], session), /NothingToComplete/);
  checked(database.flushAllSync());
  database._closeSqliteForTests();
});
