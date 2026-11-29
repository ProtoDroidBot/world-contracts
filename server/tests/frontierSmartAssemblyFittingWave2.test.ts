import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const db = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const industry = require("../src/services/frontier/industryRuntime");
const CreationService = require("../src/services/frontier/creationService");
const { createDigitalChemistry3712181Runtime } = require("../src/services/frontier/digitalChemistry3712181Runtime");
const { createFrontierEconomyRuntime } = require("../src/services/frontier/frontierEconomyRuntime");
const { getFieldStorageComponent, validateFieldStorageInventory } = require("../src/services/frontier/fieldStorageInventoryRuntime");
const { registerSuiAssemblyStateRunner, registerSuiAssemblyStatesRunner } = require("../src/services/frontier/suiAssemblyState");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const { chemistry3712181Catalog: catalog } = require("../src/services/frontier/digitalChemistry3712181Catalog");

const OWNER = 140975000;
const SHIP = 299975000;
const SYSTEM = 30000001;
const CARGO = inventory.ITEM_FLAGS.CARGO_HOLD;
const FITTING = inventory.ITEM_FLAGS.CREATION_FITTING;
const FIELD_STORAGE = 87566;
const RELAY = 90184;
const SCANNER_RECIPE = 87;
const TARGETS = [
  { name: "Printer", typeID: 88067, moduleType: 97517, graphicID: 28049, stockRecipe: 52, fittedRecipe: SCANNER_RECIPE },
  { name: "Heavy Printer", typeID: 87120, moduleType: 97517, heavyModuleType: 190000002,
    graphicID: 28048, stockRecipe: 52, fittedRecipe: SCANNER_RECIPE },
  { name: "Refinery", typeID: 88063, moduleType: 97518, graphicID: 28052, stockRecipe: 13, fittedRecipe: 13 },
  { name: "Heavy Refinery", typeID: 88064, moduleType: 97518, heavyModuleType: 190000003,
    graphicID: 28051, stockRecipe: 13, fittedRecipe: 13 },
  { name: "Field Storage", typeID: FIELD_STORAGE, moduleType: 95302, graphicID: 27959, fittedRecipe: SCANNER_RECIPE },
  { name: "Relay", typeID: RELAY, moduleType: 95302, graphicID: 28941, fittedRecipe: SCANNER_RECIPE },
] as const;

function refresh() {
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();
}

function diagnosticsReason(result) {
  return (result.diagnostics ?? result)[0]?.params.reason;
}

function recipeIDs(recipes): number[] {
  return recipes.map(recipe => recipe.recipe_id).sort((a, b) => a - b);
}

function expectedRecipeIDs(typeID: number): number[] {
  return Object.keys(catalog.facilities[typeID]).map(Number).sort((a, b) => a - b);
}

test("the six Wave 2 Smart Assemblies support exact-type fits and ship-equivalent jobs", async t => {
  if (!getFieldStorageComponent(FIELD_STORAGE) && !process.env.EVEJS_STATIC_JSONL_ROOT) {
    return t.skip("The exact 3712181 static catalog is required for the native storage and Relay fixtures.");
  }
  assert.ok(getFieldStorageComponent(FIELD_STORAGE));

  db.ensureTable("characters");
  db.ensureTable("items");
  assert.equal(db.write("characters", "/" + OWNER, {
    characterID: OWNER, accountId: OWNER, shipID: SHIP, solarSystemID: SYSTEM, balance: 0, suiWalletAddress: "0x1234",
  }).success, true);
  let nextID = SHIP + 1;
  let now = Date.now();
  t.mock.method(Date, "now", () => now);
  t.mock.method(industry, "configuredLaneCountForType", () => 2);
  const entities = new Map();
  const session = { characterID: OWNER, shipid: SHIP, solarsystemid2: SYSTEM,
    _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  t.mock.method(space, "getEntity", (_session, itemID) => entities.get(itemID));
  t.mock.method(space, "getSceneForSession", () => ({
    systemID: SYSTEM, getEntityByID: (itemID: number) => entities.get(itemID),
    getCommandTimeEntitySurfaceDistance: (a, b) => Math.abs(a.position.x - b.position.x),
  }));
  const service = new CreationService();
  const call = async (method: string, args, kwargs = {}, actor = session) =>
    unwrapMarshalValue(await service["Handle_" + method](args, actor, { type: "dict", entries: Object.entries(kwargs) }));
  const stockRuntime = createDigitalChemistry3712181Runtime({ now: () => now, timers: false,
    onInventoryChanged() {}, onCompleted() {} });

  function seed(typeID: number, locationID: number, flagID: number, extra = {}, itemID = nextID++) {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID: OWNER, locationID, flagID, singleton: 1, ...extra });
    assert.equal(db.write("items", "/" + itemID, item).success, true);
    return itemID;
  }

  function anchor(typeID: number, kind: string, x: number, extra = {}, itemID = nextID++) {
    const position = { x, y: 0, z: 0 };
    entities.set(itemID, { itemID, typeID, ownerID: OWNER, systemID: SYSTEM, kind, position });
    return seed(typeID, SYSTEM, 0, { ...extra, spaceState: { systemID: SYSTEM, position, mode: "STOP" } }, itemID);
  }

  function assembly(typeID: number, x: number) {
    const customInfo = JSON.stringify({ evejsFrontierConstruction: {
      assemblyStatus: typeID === FIELD_STORAGE ? 2 : 1, assemblyTypeID: typeID, ownerID: OWNER, solarSystemID: SYSTEM,
    } });
    return anchor(typeID, "deployable", x, { customInfo });
  }

  function setStatus(itemID: number, status: number) {
    const result = inventory.updateInventoryItem(itemID, row => {
      const info = JSON.parse(row.customInfo);
      info.evejsFrontierConstruction.assemblyStatus = status;
      return { ...row, customInfo: JSON.stringify(info) };
    });
    assert.equal(result.success, true);
  }

  function ingredients(recipeID: number, locationID: number, flagID: number) {
    const recipe = catalog.recipes.find(row => row.recipe_id === recipeID);
    return Object.fromEntries(recipe.inputs.map(({ index, typeID, quantity }) => {
      const stock = Math.ceil(quantity) * 2;
      return [index, [seed(typeID, locationID, flagID, { singleton: 0, quantity: stock, stacksize: stock })]];
    }));
  }

  anchor(97520, "ship", 0, {}, SHIP);
  const commonCan = anchor(23, "container", 500);
  const relayCan = anchor(23, "container", 5500);
  const rejectedModule = seed(95316, SHIP, CARGO);
  const fitted = TARGETS.map((target, index) => ({
    ...target,
    assemblyID: assembly(target.typeID, target.typeID === RELAY ? 3000 : 600 + index * 50),
    moduleID: seed(target.moduleType, SHIP, CARGO),
  }));
  const field = fitted.find(row => row.typeID === FIELD_STORAGE)!;
  const relay = fitted.find(row => row.typeID === RELAY)!;
  const otherPrinter = assembly(fitted[0].typeID, 500);
  const otherPrinterModule = seed(fitted[0].moduleType, SHIP, CARGO);
  const feralData = seed(72244, relay.assemblyID, CARGO, { singleton: 0, quantity: 3 });
  const exit = { destination_id: commonCan, destination_flag_id: 0 };
  const position = { x: 0, y: 0, z: 0 };
  const add = (itemID: number, typeID: number, rotation = position) =>
    ({ op: "add", itemID, typeID, partID: 0, position, rotation });
  refresh();

  const presets = new Map<number, string>();
  await t.test("fit and save exact-type presets for all six assemblies", async () => {
    for (const target of fitted) {
      const { assemblyID, typeID, moduleID, moduleType, graphicID } = target;
      const draft = (change) => call("commit_management_draft", [assemblyID, [change], 0]);
      const rotation = typeID === RELAY ? { ...position, z: 90 } : position;
      const before = await call("get_creation", [assemblyID]);
      assert.deepEqual([before.item_id, before.type_id, before.revision], [assemblyID, typeID, 0]);
      assert.equal(before.part_definitions[graphicID].preview_model.graphic_id, graphicID);
      const allowed = "heavyModuleType" in target ? [moduleType, target.heavyModuleType] : [moduleType];
      assert.deepEqual(Object.keys(before.module_definitions), allowed.map(String));
      if (typeID === FIELD_STORAGE) {
        assert.equal(before.assembly_status, 2);
        assert.equal((await call("set_field_storage_fitting_power", [relay.assemblyID, true])).success, false);
        assert.equal((await call("set_field_storage_fitting_power", [assemblyID, false], {},
          { ...session, characterID: OWNER + 1 })).success, false);
        assert.equal(diagnosticsReason(await draft(add(moduleID, moduleType))), "ASSEMBLY_NOT_OFFLINE");
        assert.equal((await call("set_field_storage_fitting_power", [assemblyID, false])).success, true);
        assert.equal((await call("get_creation", [assemblyID])).assembly_status, 1);
      }
      assert.equal(diagnosticsReason(await draft(add(rejectedModule, 95316))), "ASSEMBLY_MODULE_SOURCE_INVALID");
      assert.deepEqual(await draft(add(moduleID, moduleType, rotation)), []);
      const after = await call("get_creation", [assemblyID]);
      assert.equal(after.revision, 1);
      assert.deepEqual(after.interior_placements[moduleID].position, position);
      assert.deepEqual(after.interior_placements[moduleID].rotation, rotation);
      assert.ok(after.modules[moduleID].abilities.includes("digital_chemistry_start"));
      assert.deepEqual([inventory.findItemById(moduleID).locationID, inventory.findItemById(moduleID).flagID],
        [assemblyID, FITTING]);
      const saved = await call("save_assembly_preset", [assemblyID, target.name + " layout"]);
      assert.equal(saved.success, true);
      presets.set(assemblyID, saved.data.presetID);
    }
    for (let index = 0; index < fitted.length; index += 2) {
      const [, right] = fitted.slice(index, index + 2);
      const result = await call("preview_assembly_preset", [right.assemblyID, presets.get(fitted[index].assemblyID)]);
      assert.equal(diagnosticsReason(result), "PRESET_NOT_FOUND");
    }
    const presetID = presets.get(fitted[0].assemblyID);
    const sameType = await call("preview_assembly_preset", [otherPrinter, presetID]);
    assert.equal(sameType.success, true);
    assert.equal((await call("apply_assembly_preset", [otherPrinter, presetID, sameType.data.previewToken])).success, true);
    assert.equal(inventory.findItemById(otherPrinterModule).locationID, otherPrinter);
    const moved = { op: "move", itemID: otherPrinterModule, partID: 0, position: { ...position, x: 1 }, rotation: position };
    assert.deepEqual(await call("commit_management_draft", [otherPrinter, [moved], 1]), []);
    assert.deepEqual((await call("get_creation", [otherPrinter])).interior_placements[otherPrinterModule].position,
      moved.position);
    assert.deepEqual(await call("commit_management_draft", [otherPrinter, [{ op: "remove", itemID: otherPrinterModule }], 2]), []);
    assert.equal(inventory.findItemById(otherPrinterModule).locationID, SHIP);
    assert.equal(inventory.findItemById(SHIP).locationID, SYSTEM);
  });

  async function invoke(target: (typeof fitted)[number], action: string, kwargs = {}) {
    return call("activate_ability", [target.assemblyID, target.moduleID, "digital_chemistry_" + action], kwargs);
  }

  async function power(target: (typeof fitted)[number]) {
    await call("activate_ability", [target.assemblyID, target.moduleID, "online"]);
    assert.equal(inventory.findItemById(target.moduleID).moduleState.online, true);
    await assert.rejects(invoke(target, "list_recipes"), /DigitalChemistryFacilityError_FacilityOffline/);
    if (target.typeID === FIELD_STORAGE) {
      assert.equal((await call("set_field_storage_fitting_power", [target.assemblyID, true])).success, true);
      assert.equal((await call("get_creation", [target.assemblyID])).assembly_status, 2);
    } else {
      setStatus(target.assemblyID, 2);
    }
  }

  function order(recipeID: number, input_item_ids, destination = exit) {
    return { recipe_id: recipeID, input_item_ids, requested_multiplier: 1, ...destination };
  }

  for (const target of fitted) {
    if (!("stockRecipe" in target)) continue;
    await t.test(target.name + " runs separate stock and fitted jobs", async () => {
      const stockInputs = ingredients(target.stockRecipe, commonCan, 0);
      const fittedInputs = ingredients(target.fittedRecipe, commonCan, 0);
      refresh();
      await power(target);
      const stock = stockRuntime.forFacility(session, target.assemblyID);
      const abilities = await invoke(target, "list_recipes");
      assert.deepEqual(recipeIDs(stock.listRecipes()), expectedRecipeIDs(target.typeID));
      assert.deepEqual(recipeIDs(abilities.recipes), expectedRecipeIDs(target.moduleType));
      assert.deepEqual(stock.getJobLanes().map(lane => lane.lane_id), [1, 2]);
      assert.deepEqual(stockRuntime.forFacility(session, target.moduleID, { assemblyID: target.assemblyID })
        .getJobLanes().map(lane => lane.lane_id), [1]);

      const baseJob = await stock.start(target.stockRecipe, stockInputs, 1, commonCan, 0);
      const moduleJob = await invoke(target, "start", order(target.fittedRecipe, fittedInputs));
      assert.deepEqual([baseJob.facility_id, moduleJob.facility_id, moduleJob.location_id],
        [target.assemblyID, target.moduleID, target.assemblyID]);
      assert.equal(stock.getFacilityJob().recipe_job_id, baseJob.recipe_job_id);
      assert.equal((await invoke(target, "list_jobs")).job.recipe_job_id, moduleJob.recipe_job_id);
      const baseTime = Number(baseJob.end_time - baseJob.start_time);
      const moduleTime = Number(moduleJob.end_time - moduleJob.start_time);
      now += Math.max(baseTime, moduleTime) / 10_000;
      const finished = await stock.complete(commonCan, 0);
      const { completed } = await invoke(target, "complete", exit);
      for (const settled of [finished, completed]) {
        assert.equal(settled.state, 4);
        assert.ok(Object.values(settled.minted_item_ids).length > 0);
        for (const itemID of Object.values(settled.minted_item_ids)) {
          assert.equal(inventory.findItemById(itemID).locationID, commonCan);
        }
      }
      assert.equal(stock.getFacilityJob(), null);
      assert.equal((await invoke(target, "list_jobs")).job, null);
    });
  }

  await t.test("Field Storage uses its real flag-zero cargo even when empty", async local => {
    const unexpectedRefresh = () => assert.fail("local Field Storage should not refresh Sui state");
    local.after(registerSuiAssemblyStateRunner(unexpectedRefresh));
    local.after(registerSuiAssemblyStatesRunner(unexpectedRefresh));
    const external = ingredients(SCANNER_RECIPE, commonCan, 0);
    const wrongFlag = ingredients(SCANNER_RECIPE, field.assemblyID, CARGO);
    refresh();
    await power(field);
    const native = validateFieldStorageInventory(OWNER, field.assemblyID, {
      access: { authorized: true, solarSystemID: SYSTEM, inRange: true },
    });
    assert.deepEqual([native.capacity, native.flagID], [30000, 0]);
    assert.deepEqual((await call("get_creation", [field.assemblyID])).onboard_cargo, {
      location_id: field.assemblyID, flag_id: native.flagID, capacity: native.capacity,
      allow_take: true, allow_add: true, inventory_kind: "field_storage",
    });
    const destination = { destination_id: field.assemblyID, destination_flag_id: 0 };
    assert.deepEqual(inventory.listContainerItems(OWNER, field.assemblyID, 0), []);
    for (const items of [external, wrongFlag]) {
      await assert.rejects(invoke(field, "preview", order(SCANNER_RECIPE, items, destination)), /InputError_AccessDenied/);
    }
    const onboard = ingredients(SCANNER_RECIPE, field.assemblyID, 0);
    refresh();
    await assert.rejects(invoke(field, "start", order(SCANNER_RECIPE, onboard, exit)), /JobError_DestinationRefused/);
    assert.equal(inventory.findItemById(onboard[0][0]).stacksize, 64);
    const job = await invoke(field, "start", order(SCANNER_RECIPE, onboard, destination));
    const remainder = inventory.findItemById(onboard[0][0]);
    assert.deepEqual([remainder.locationID, remainder.flagID, remainder.chemistryVariant.quantity], [field.assemblyID, 0, 32]);
    now += Number(job.end_time - job.start_time) / 10_000;
    await assert.rejects(invoke(field, "complete", { ...destination, destination_flag_id: CARGO }), /JobError_DestinationRefused/);
    const { completed } = await invoke(field, "complete", destination);
    const output = inventory.findItemById(completed.minted_item_ids[0]);
    assert.deepEqual([output.locationID, output.flagID, output.typeID], [field.assemblyID, 0, 95322]);
  });

  await t.test("Relay uses assembly-centered fallback and retains its hidden transaction hold", async () => {
    const hiddenInputs = ingredients(SCANNER_RECIPE, relay.assemblyID, CARGO);
    const nearbyInputs = ingredients(SCANNER_RECIPE, relayCan, 0);
    refresh();
    await power(relay);
    assert.equal((await call("get_creation", [relay.assemblyID])).onboard_cargo, null);
    const destination = { destination_id: relayCan, destination_flag_id: 0 };
    await assert.rejects(invoke(relay, "preview", order(SCANNER_RECIPE, hiddenInputs, destination)), /InputError_AccessDenied/);
    entities.get(relayCan).position.x += 1;
    await assert.rejects(invoke(relay, "preview", order(SCANNER_RECIPE, nearbyInputs, destination)), /InputError_OutOfRange/);
    entities.get(relayCan).position.x -= 1;
    const job = await invoke(relay, "start", order(SCANNER_RECIPE, nearbyInputs, destination));
    now += Number(job.end_time - job.start_time) / 10_000;
    await assert.rejects(invoke(relay, "complete", { destination_id: relay.assemblyID, destination_flag_id: CARGO }),
      /JobError_DestinationRefused/);
    const { completed } = await invoke(relay, "complete", destination);
    const output = inventory.findItemById(completed.minted_item_ids[0]);
    assert.deepEqual([output.locationID, output.flagID, output.typeID], [relayCan, 0, 95322]);
    assert.equal(inventory.findItemById(hiddenInputs[0][0]).stacksize, 64);
    const economy = createFrontierEconomyRuntime({ onInventoryChanged() {} });
    const identity = { session, characterID: OWNER, userID: OWNER, currentSystemID: SYSTEM };
    assert.equal(economy.sellFeralData(identity, relay.assemblyID, feralData, 1), true);
    assert.equal(inventory.findItemById(feralData).stacksize, 2);
  });
});
