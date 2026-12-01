import assert = require("node:assert/strict");
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import fs = require("node:fs");
import path = require("node:path");
import test = require("node:test");

const BUILD = 3767371;
const OVERLAY = "nebula-recipe-overlay.json";
const EVIDENCE = "nebula-item-evidence.json";
const OVERLAY_ENV = "EVEJS_NEBULA_3767371_RECIPE_OVERLAY";
const PHASE = process.env.EVEJS_TEST_3767371_NEBULA_PHASE;
const REPO = path.resolve(__dirname, "../..");
const START = 1_700_000_000_000;
const OWNER = 140976748;
const SYSTEM = 30000004;
const SHIP = 299976748;
const MINI_PRINTER = SHIP + 1;
const REFINERY = SHIP + 2;
const HEAVY_REFINERY = SHIP + 3;
const BAD_ORE = SHIP + 4;
const CLAY_PIGEON = 27039;
const CATALYTIC_DUST = 10083899;
const FACILITIES = new Map([[87119, MINI_PRINTER], [88063, REFINERY], [88064, HEAVY_REFINERY]]);
const { recipes } = require("../src/services/frontier/data/nebulaStage1Recipes3712181.json");
const dust = recipes.find(recipe => recipe.recipeID === CATALYTIC_DUST);
const clay = recipes.find(recipe => recipe.recipeID === CLAY_PIGEON);

function sha256(bytes: Buffer) {
  return createHash("sha256").update(bytes).digest("hex");
}

function readJSON(file: string) {
  return JSON.parse(fs.readFileSync(file, "utf8"));
}

function catalog() {
  return require("../src/services/frontier/digitalChemistry3767371Catalog").chemistry3767371Catalog;
}

function checkIsolation() {
  assert.equal(process.env.EVEJS_TEST_STORE_ISOLATED, "1");
  const attestation = readJSON(process.env.EVEJS_TEST_STORE_ATTESTATION);
  assert.equal(path.resolve(process.env.EVEJS_GAMESTORE_DATA_DIR), path.resolve(attestation.dataDir));
  const manifest = readJSON(path.join(attestation.storeRoot, "manifest.json"));
  assert.equal(manifest.build, BUILD);
  assert.equal(manifest.nebulaContent.recipeOverlayVersion, 3);
}

function checked(result) {
  assert.equal(result.success, true, result.errorMsg);
  return result.data;
}

const inputQuantities = new Map<number, number>();
for (const recipe of recipes) {
  for (const input of recipe.inputs) {
    inputQuantities.set(input.typeID, Math.max(inputQuantities.get(input.typeID) ?? 0,
      input.quantity * (recipe.maxMultiplier + 1)));
  }
}
const inputIDs = new Map([...inputQuantities.keys()].map((typeID, index) => [typeID, SHIP + 10 + index]));

function fixture(t, clock) {
  checkIsolation();
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: clock });
  assert.equal(require("../src/config").clientBuild, BUILD);
  const db = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const space = require("../src/space/runtime");
  const { buildDict, buildList, unwrapMarshalValue: read } = require("../src/services/_shared/serviceHelpers");
  const { CARGO_HOLD, HANGAR } = inventory.ITEM_FLAGS;
  const entities = new Map([SHIP, ...FACILITIES.values()].map((itemID, index) => [
    itemID, { itemID, position: { x: index * 100, y: 0, z: 0 } },
  ]));
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  t.mock.method(space, "getSceneForSession", () => ({ getCommandTimeEntitySurfaceDistance: () => 100 }));
  const service = new (require("../src/services/frontier/digitalChemistryService"))();
  const session = { characterID: OWNER, charid: OWNER, shipid: SHIP, solarsystemid2: SYSTEM,
    _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  const persisted = (facility: number) => checked(db.read("digitalChemistryState", `/${BUILD}:facility:${facility}`));
  const inputArgs = (recipe, badOre = false) => buildDict(recipe.inputs.map(({ typeID }, index) =>
    [index, buildList([badOre && index === 0 ? BAD_ORE : inputIDs.get(typeID)])]));
  const destinations = (facility: number, flag = CARGO_HOLD) => [facility, SHIP, flag];
  function seed(itemID, typeID, fields = {}) {
    checked(db.write("items", `/${itemID}`, inventory.buildInventoryItem({
      itemID, typeID, ownerID: OWNER, locationID: SYSTEM, flagID: 0, singleton: 1, ...fields,
    })));
  }
  function seedFixture() {
    for (const table of ["characters", "items"]) assert.equal(db.ensureTable(table), true);
    checked(db.write("characters", `/${OWNER}`, { characterID: OWNER, accountId: 1, shipID: SHIP, solarSystemID: SYSTEM }));
    seed(SHIP, 82430);
    for (const [typeID, itemID] of FACILITIES) {
      seed(itemID, typeID, { customInfo: deployment._testing.writeConstructionState(null, {
        assemblyTypeID: typeID, assemblyStatus: deployment.ASSEMBLY_STATUS_ONLINE,
        ownerID: OWNER, solarSystemID: SYSTEM, completedAtMs: START,
      }) });
    }
    const { defaultProperties } = catalog();
    for (const [typeID, quantity] of inputQuantities) {
      const properties = defaultProperties[typeID];
      seed(inputIDs.get(typeID), typeID, { locationID: SHIP, flagID: CARGO_HOLD,
        ...(properties ? { chemistryVariant: { quantity, properties } } : { singleton: 0, quantity }) });
    }
    seed(BAD_ORE, 83891, { locationID: SHIP, flagID: CARGO_HOLD,
      chemistryVariant: { quantity: 1, properties: { ...defaultProperties[83891], 18: 2 } } });
    checked(db.flushAllSync());
    inventory.resetInventoryStoreForTests();
  }
  const quantity = typeID => {
    const item = inventory.findItemById(inputIDs.get(typeID));
    return item.chemistryVariant?.quantity ?? item.stacksize;
  };
  function close() {
    checked(db.flushAllSync());
    db._closeSqliteForTests();
  }
  return { db, inventory, service, session, read, inputArgs, destinations, persisted,
    CARGO_HOLD, HANGAR, seedFixture, quantity, close };
}

if (PHASE === "disabled") {
  test("the default 3767371 catalog excludes all Nebula recipes", () => {
    checkIsolation();
    const target = catalog();
    for (const recipe of recipes) {
      assert.equal(target.recipes.some(row => row.recipe_id === recipe.recipeID), false);
      assert.equal(Object.values<Record<string, number>>(target.facilities)
        .some(row => Object.hasOwn(row, recipe.recipeID)), false);
    }
    assert.ok(target.facilities[87119][31]);
  });
} else if (PHASE === "tampered") {
  test("a candidate with a mismatched item fingerprint is rejected", () => {
    checkIsolation();
    assert.throws(catalog, /Invalid Nebula 3767371 recipe overlay.*item type fingerprint/);
  });
} else if (PHASE === "start") {
  test("the Stage 1 candidate exposes and plans four Nebula recipes", async t => {
    const f = fixture(t, START);
    f.seedFixture();
    const { categoryID, groupID, name, published } = f.inventory.getItemMetadata(CLAY_PIGEON);
    assert.deepEqual({ categoryID, groupID, name, published },
      { categoryID: 9, groupID: 356, name: "Clay Pigeon Blueprint", published: false });
    for (const [typeID, itemID] of FACILITIES) {
      const offered = f.read(f.service.Handle_list_recipes([itemID], f.session));
      for (const recipe of recipes) {
        const assigned = (recipe.facilityTypeIDs ?? [recipe.facilityTypeID]).includes(typeID);
        assert.equal(offered.some(row => row.recipe_id === recipe.recipeID && row.name === recipe.name), assigned);
      }
    }
    assert.equal(catalog().facilities[97518][CATALYTIC_DUST], 15);
    for (const recipe of recipes) {
      const facility = FACILITIES.get(recipe.facilityTypeID ?? recipe.facilityTypeIDs[0]);
      const preview = f.read(f.service.Handle_preview([facility, recipe.recipeID, f.inputArgs(recipe), 1], f.session));
      assert.equal(preview.duration, recipe.duration);
      assert.equal(preview.max_multiplier, recipe.maxMultiplier);
      assert.deepEqual(Object.values<any>(preview.inputs).map(row => [row.type_id, row.consumed]),
        recipe.inputs.map(({ typeID, quantity }) => [typeID, quantity]));
      const [{ typeID, quantity }] = recipe.outputs;
      const properties = Object.fromEntries((recipe.transforms ?? []).map(({ propertyID, fixedValue }) =>
        [propertyID, fixedValue]));
      assert.deepEqual(preview.outputs[0], { type_id: typeID, quantity, properties, yield: 1 });
    }
    assert.throws(() => f.service.Handle_preview([REFINERY, CATALYTIC_DUST, f.inputArgs(dust, true), 1], f.session),
      /DigitalChemistryInputError_SlotMismatch/);
    await assert.rejects(async () =>
      f.service.Handle_start([REFINERY, CATALYTIC_DUST, f.inputArgs(dust), 16], f.session), /MultiplierOutOfRange/);
    for (const [facility, recipe] of [[MINI_PRINTER, clay], [REFINERY, dust]] as const) {
      const job = f.read(await f.service.Handle_start([facility, recipe.recipeID, f.inputArgs(recipe), 1], f.session));
      assert.equal(job.state, 1);
      assert.equal(job.end_time - job.start_time, BigInt(recipe.duration) * 10_000_000n);
      assert.equal(f.persisted(facility).recipe_job_id, job.recipe_job_id);
      assert.equal(f.db.read("digitalChemistryState", `/3712181:facility:${facility}`).success, false);
      for (const { typeID, quantity } of recipe.inputs) {
        assert.equal(f.quantity(typeID), inputQuantities.get(typeID) - quantity);
      }
    }
    f.close();
  });
} else if (PHASE === "restart") {
  test("a new process resumes Stage 1 debits and delivers both jobs once", async t => {
    const f = fixture(t, START + 1_000);
    for (const [facility, recipe, wait] of [[REFINERY, dust, 29_000], [MINI_PRINTER, clay, 90_000]] as const) {
      const job = f.persisted(facility);
      assert.equal(f.read(f.service.Handle_get_facility_job([facility], f.session)).recipe_job_id, job.recipe_job_id);
      await assert.rejects(async () =>
        f.service.Handle_start([facility, recipe.recipeID, f.inputArgs(recipe), 1], f.session), /FacilityOffline/);
      await assert.rejects(async () => f.service.Handle_complete(f.destinations(facility), f.session), /TimerNotReached/);
      t.mock.timers.tick(wait);
      await assert.rejects(async () => f.service.Handle_complete(f.destinations(facility, f.HANGAR), f.session),
        /DestinationRefused/);
      const completed = f.read(await f.service.Handle_complete(f.destinations(facility), f.session));
      assert.equal(completed.recipe_job_id, job.recipe_job_id);
      assert.equal(completed.state, 4);
      const output = f.inventory.findItemById(completed.minted_item_ids[0]);
      assert.deepEqual([output.ownerID, output.locationID, output.flagID, output.typeID,
        output.chemistryVariant?.quantity ?? output.stacksize],
      [OWNER, SHIP, f.CARGO_HOLD, recipe.outputs[0].typeID, recipe.outputs[0].quantity]);
      if (recipe === dust) {
        assert.deepEqual(output.chemistryVariant.properties,
          Object.fromEntries(dust.transforms.map(({ propertyID, fixedValue }) => [propertyID, fixedValue])));
      } else {
        assert.equal(output.chemistryVariant, undefined);
      }
      await assert.rejects(async () => f.service.Handle_complete(f.destinations(facility), f.session), /NothingToComplete/);
      assert.deepEqual(f.inventory.listContainerItems(OWNER, SHIP, f.CARGO_HOLD)
        .filter(item => item.typeID === output.typeID).map(item => item.itemID), [output.itemID]);
      for (const { typeID, quantity } of recipe.inputs) {
        assert.equal(f.quantity(typeID), inputQuantities.get(typeID) - quantity);
      }
    }
    f.close();
  });
} else {
  test("3767371 Nebula Stage 1 works on a disposable candidate store", {
    skip: process.env.EVEJS_TEST_3767371_NEBULA_STAGE1 !== "1",
  }, async t => {
    const baselineRoot = path.resolve(process.env.EVEJS_TEST_3767371_NEBULA_STORE ??
      path.join(REPO, "_local/nebula-content-conversion/3767371-stage1/store"));
    const { createIsolatedGameStore } = require("./helpers/isolatedGameStore");
    const store = await createIsolatedGameStore({ baselineRoot });
    t.after(() => store.cleanup());
    const sourceManifest = fs.readFileSync(path.join(baselineRoot, "manifest.json"));
    const sourceOverlay = fs.readFileSync(path.join(baselineRoot, OVERLAY));
    const manifest = JSON.parse(sourceManifest.toString("utf8"));
    const overlay = JSON.parse(sourceOverlay.toString("utf8"));
    const evidence = fs.readFileSync(path.join(baselineRoot, EVIDENCE));
    const itemTypesPath = path.join(store.dataDir, "itemTypes/data.json");
    const itemTypes = fs.readFileSync(itemTypesPath);
    assert.equal(overlay.storeManifestSHA256, sha256(sourceManifest));
    assert.equal(manifest.nebulaContent.itemEvidence.sha256, sha256(evidence));
    assert.equal(overlay.itemTypesSHA256, sha256(itemTypes));
    manifest.outputDataDir = store.dataDir;
    const rebasedManifest = Buffer.from(JSON.stringify(manifest));
    const overlayPath = path.join(store.storeRoot, OVERLAY);
    fs.writeFileSync(path.join(store.storeRoot, "manifest.json"), rebasedManifest);
    fs.writeFileSync(path.join(store.storeRoot, EVIDENCE), evidence);
    overlay.storeManifestSHA256 = sha256(rebasedManifest);
    fs.writeFileSync(overlayPath, JSON.stringify(overlay));

    for (const phase of ["disabled", "tampered", "start", "restart"]) {
      if (phase === "tampered") fs.appendFileSync(itemTypesPath, "\n");
      if (phase === "start") fs.writeFileSync(itemTypesPath, itemTypes);
      const env: NodeJS.ProcessEnv = {
        ...process.env, ...store.env,
        EVEJS_CLIENT_BUILD_PROFILE: "frontier-3767371",
        EVEJS_CLIENT_BUILD: String(BUILD),
        EVEJS_FRONTIER_3767371_RETAIL_CHEMISTRY_ENABLED: phase === "restart" ? "false" : "true",
        EVEJS_TEST_3767371_NEBULA_PHASE: phase,
        [OVERLAY_ENV]: phase === "disabled" ? "" : overlayPath,
      };
      delete env.EVEJS_NEBULA_3712181_RECIPE_OVERLAY;
      delete env.NODE_TEST_CONTEXT;
      const result = spawnSync(process.execPath, ["--require", require.resolve("./helpers/isolatedGameStore"), __filename], {
        env, encoding: "utf8", timeout: 90_000,
      });
      if (result.error) throw result.error;
      assert.equal(result.status, 0, `${phase} failed\n${result.stdout}\n${result.stderr}`);
    }
    assert.deepEqual(fs.readFileSync(path.join(baselineRoot, "manifest.json")), sourceManifest);
    assert.deepEqual(fs.readFileSync(path.join(baselineRoot, OVERLAY)), sourceOverlay);
  });
}
