import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const db = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const CreationService = require("../src/services/frontier/creationService");
const deployment = require("../src/services/frontier/deploymentRuntime");
const berthing = require("../src/services/frontier/berthingRuntime");
const { validateRefugeFittingAccess } = require("../src/services/frontier/refugeFittingRuntime");
const { listEligibleCloneAssemblies } = require("../src/services/frontier/locationSelectionMgrService");
const { validateNetworkNodeFuelInventory, NETWORK_NODE_FUEL_BAY_FLAG } = require("../src/services/frontier/networkNodeFuelRuntime");
const { getStorageComponent, validateStorageUnit, SMART_STORAGE_FLAG } = require("../src/services/frontier/smartStorageUnitRuntime");
const { registerSuiAssemblyStatesRunner } = require("../src/services/frontier/suiAssemblyState");
const { registerSuiStorageSingletonAvailability } = require("../src/services/frontier/suiStorageSingletonState");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const catalog = require("../src/services/frontier/data/chemistry3712181.json");

const OWNER = 140975300;
const VISITOR = OWNER + 1;
const SHIP = 299975300;
const SYSTEM = 30000001;
const CARGO = inventory.ITEM_FLAGS.CARGO_HOLD;
const FITTING = inventory.ITEM_FLAGS.CREATION_FITTING;
const REFUGE = 87160;
const NEST = 91871;
const NETWORK_NODE = 88092;
const EMERGENCY_PRINTER = 95302;
const SCANNER_RECIPE = 87;
const TARGETS = [
  { name: "Mini Storage", typeID: 88082, graphicID: 27959, capacity: 20_000 },
  { name: "Storage", typeID: 88083, graphicID: 28063, capacity: 200_000 },
  { name: "Heavy Storage", typeID: 77917, graphicID: 26307, capacity: 25_000_000 },
  { name: "Refuge", typeID: REFUGE, graphicID: 28046 },
  { name: "Nest", typeID: NEST, graphicID: 29353 },
  { name: "Network Node", typeID: NETWORK_NODE, graphicID: 28034 },
] as const;

function refresh() {
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();
}

test("Wave 3 fitting preserves storage partitions, native hangars, and the Network Node", async t => {
  if (!getStorageComponent(88082) && !process.env.EVEJS_STATIC_JSONL_ROOT) {
    return t.skip("The exact 3712181 static catalog is required for the storage and hangar fixtures.");
  }
  assert.ok(getStorageComponent(88082));
  let now = Date.now();
  t.mock.method(Date, "now", () => now);
  db.ensureTable("characters");
  db.ensureTable("items");
  assert.equal(db.write("characters", "/" + OWNER, {
    characterID: OWNER, accountId: OWNER, shipID: SHIP, solarSystemID: SYSTEM,
  }).success, true);

  let nextID = SHIP + 1;
  const entities = new Map();
  const session = { characterID: OWNER, shipid: SHIP, solarsystemid2: SYSTEM,
    _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  t.mock.method(space, "getEntity", (_session, id) => entities.get(id));
  t.mock.method(space, "getSceneForSession", () => ({
    systemID: SYSTEM, getEntityByID: (itemID: number) => entities.get(itemID),
    getCommandTimeEntitySurfaceDistance: (a, b) => Math.abs(a.position.x - b.position.x),
  }));
  t.after(() => berthing._testing.clearContracts());
  const service = new CreationService();
  const call = async (method: string, args, kwargs = {}, actor = session) =>
    unwrapMarshalValue(await service["Handle_" + method](args, actor, { type: "dict", entries: Object.entries(kwargs) }));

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
    const customInfo = JSON.stringify({
      evejsFrontierConstruction: { assemblyStatus: typeID === REFUGE ? 2 : 1, assemblyTypeID: typeID,
        ownerID: OWNER, solarSystemID: SYSTEM },
      ...(typeID === NETWORK_NODE ? { evejsFrontierNetworkNodeFuel: { typeID: 88335, quantity: 100, burnUpdatedAtMs: now } } : {}),
    });
    return anchor(typeID, "deployable", x, { customInfo });
  }

  function powerNative(itemID: number) {
    const result = inventory.updateInventoryItem(itemID, row => {
      const info = JSON.parse(row.customInfo);
      info.evejsFrontierConstruction.assemblyStatus = 2;
      return { ...row, customInfo: JSON.stringify(info) };
    });
    assert.equal(result.success, true);
  }

  function ingredients(locationID: number, flagID: number, ownerID = OWNER) {
    const recipe = catalog.recipes.find(row => row.recipe_id === SCANNER_RECIPE);
    return Object.fromEntries(recipe.inputs.map(({ index, typeID, quantity }) => {
      const stock = quantity * 2;
      return [index, [seed(typeID, locationID, flagID, { ownerID, singleton: 0, quantity: stock, stacksize: stock })]];
    }));
  }

  anchor(95276, "ship", 0, {}, SHIP);
  const nearCan = anchor(23, "container", 600);
  const farCan = anchor(23, "container", 5500);
  const shellID = anchor(91969, "ship", 0);
  const targets = TARGETS.map((target, index) => ({ ...target,
    assemblyID: assembly(target.typeID, "capacity" in target ? 800 + index * 50 : 3000 + (index - 3) * 100),
    moduleID: seed(EMERGENCY_PRINTER, SHIP, CARGO),
  }));
  const refuge = targets.find(row => row.typeID === REFUGE)!;
  const nest = targets.find(row => row.typeID === NEST)!;
  const node = targets.find(row => row.typeID === NETWORK_NODE)!;
  const otherMini = assembly(88082, 950);
  const otherModule = seed(EMERGENCY_PRINTER, SHIP, CARGO);
  const refusedType = seed(95316, SHIP, CARGO);
  refresh();

  const batches: number[][] = [];
  let rejectChainFor: number | null = null;
  t.after(registerSuiAssemblyStatesRunner(async (ids, operation) => {
    assert.ok(!ids.includes(refuge.assemblyID), "local Refuge must never refresh Sui state");
    batches.push([...ids]);
    if (rejectChainFor && ids.includes(rejectChainFor)) {
      throw Object.assign(new Error("unavailable authoritative storage"), { code: "ASSEMBLY_STATE_UNAVAILABLE" });
    }
    return operation();
  }));
  t.after(registerSuiStorageSingletonAvailability((storageID, characterID) =>
    characterID === OWNER && targets.some(row => "capacity" in row && row.assemblyID === storageID)));

  const position = { x: 0, y: 0, z: 0 };
  const add = (itemID: number, typeID: number) => ({ op: "add", itemID, typeID, partID: 0, position, rotation: position });
  const reason = result => (result.diagnostics ?? result)[0]?.params.reason;
  const snapshot = (itemID: number) => call("get_creation", [itemID]);
  const presets = new Map<number, string>();
  await t.test("all six preserve exact target composition and preset scope", async () => {
    const wrongTarget = await call("set_local_assembly_fitting_power", [nest.assemblyID, false]);
    assert.equal(wrongTarget.success, false);
    const denied = await call("set_local_assembly_fitting_power", [refuge.assemblyID, false], {},
      { ...session, characterID: VISITOR });
    assert.equal(denied.success, false);
    for (const { name, typeID, assemblyID, moduleID, graphicID } of targets) {
      const before = await snapshot(assemblyID);
      assert.deepEqual([before.item_id, before.type_id, before.revision], [assemblyID, typeID, 0]);
      assert.equal(before.part_definitions[graphicID].preview_model.graphic_id, graphicID);
      assert.deepEqual(Object.keys(before.module_definitions), [String(EMERGENCY_PRINTER)]);
      const draft = change => call("commit_management_draft", [assemblyID, [change], 0]);
      if (typeID === REFUGE) {
        assert.equal(validateRefugeFittingAccess(session, assemblyID).success, true);
        assert.equal(reason(await draft(add(moduleID, EMERGENCY_PRINTER))), "ASSEMBLY_NOT_OFFLINE");
        assert.equal((await call("set_local_assembly_fitting_power", [assemblyID, false])).success, true);
      }
      assert.equal(reason(await draft(add(refusedType, 95316))), "ASSEMBLY_MODULE_SOURCE_INVALID");
      assert.deepEqual(await draft(add(moduleID, EMERGENCY_PRINTER)), []);
      const after = await snapshot(assemblyID);
      assert.equal(after.revision, 1);
      assert.deepEqual(after.interior_placements[moduleID].position, position);
      assert.equal(inventory.findItemById(moduleID).flagID, FITTING);
      const saved = await call("save_assembly_preset", [assemblyID, name + " layout"]);
      assert.equal(saved.success, true);
      presets.set(assemblyID, saved.data.presetID);
    }
    const miniPreset = presets.get(targets[0].assemblyID);
    for (const target of targets.slice(1)) {
      assert.equal(reason(await call("preview_assembly_preset", [target.assemblyID, miniPreset])), "PRESET_NOT_FOUND");
    }
    const sameType = await call("preview_assembly_preset", [otherMini, miniPreset]);
    assert.equal(sameType.success, true);
    assert.equal((await call("apply_assembly_preset", [otherMini, miniPreset, sameType.data.previewToken])).success, true);
    assert.equal(inventory.findItemById(otherModule).locationID, otherMini);
    const moved = { op: "move", itemID: otherModule, partID: 0, position: { ...position, x: 1 }, rotation: position };
    assert.deepEqual(await call("commit_management_draft", [otherMini, [moved], 1]), []);
    assert.deepEqual((await snapshot(otherMini)).interior_placements[otherModule].position, moved.position);
    assert.deepEqual(await call("commit_management_draft", [otherMini, [{ op: "remove", itemID: otherModule }], 2]), []);
    assert.equal(inventory.findItemById(otherModule).locationID, SHIP);
  });

  function invoke(target: (typeof targets)[number], action: string, kwargs = {}) {
    return call("activate_ability", [target.assemblyID, target.moduleID, "digital_chemistry_" + action], kwargs);
  }
  function order(input_item_ids, destination) {
    return { recipe_id: SCANNER_RECIPE, input_item_ids, requested_multiplier: 1, ...destination };
  }
  function advance(job) {
    now += Number(job.end_time - job.start_time) / 10_000;
  }
  function assertOutput(completed, destinationID, flagID) {
    const output = inventory.findItemById(completed.minted_item_ids[0]);
    assert.deepEqual([output.typeID, output.locationID, output.flagID, output.ownerID],
      [95322, destinationID, flagID, OWNER]);
    assert.equal(output.chemistryVariant.quantity, 1);
  }

  for (const target of targets) {
    if (!("capacity" in target)) continue;
    const { assemblyID, moduleID, capacity } = target;
    await t.test(target.name + " uses only the owner partition for fitted recipes", async () => {
      const external = ingredients(nearCan, 0), guests = ingredients(assemblyID, SMART_STORAGE_FLAG, VISITOR);
      refresh();
      await call("activate_ability", [assemblyID, moduleID, "online"]);
      powerNative(assemblyID);
      const access = { authorized: true, inRange: true, solarSystemID: SYSTEM };
      assert.equal(validateStorageUnit(OWNER, assemblyID, { access, requireOnline: true }).capacity, capacity);
      assert.deepEqual((await snapshot(assemblyID)).onboard_cargo, {
        location_id: assemblyID, flag_id: SMART_STORAGE_FLAG, capacity,
        allow_take: true, allow_add: true, inventory_kind: "smart_storage",
      });

      const readOwn = () => call("get_assembly_fitted_chemistry_storage_inventory", [assemblyID, moduleID, assemblyID]);
      assert.deepEqual((await readOwn()).items, []);
      const destination = { destination_id: assemblyID, destination_flag_id: SMART_STORAGE_FLAG };
      const outside = { destination_id: nearCan, destination_flag_id: 0 };
      for (const rows of [external, guests]) {
        await assert.rejects(invoke(target, "preview", order(rows, destination)), /InputError_AccessDenied/);
      }

      const inputs = ingredients(assemblyID, SMART_STORAGE_FLAG);
      refresh();
      const viewed = await readOwn();
      assert.equal(viewed.capacity, capacity);
      assert.deepEqual(viewed.items.map(item => item.itemID).sort(), Object.values(inputs).flat().sort());
      await assert.rejects(invoke(target, "start", order(inputs, outside)), /JobError_DestinationRefused/);
      rejectChainFor = assemblyID;
      try {
        await assert.rejects(invoke(target, "start", order(inputs, destination)), /FacilityError_FacilityOffline/);
      } finally {
        rejectChainFor = null;
      }
      assert.equal(inventory.findItemById(inputs[0][0]).stacksize, 64);
      const begin = batches.length;
      const job = await invoke(target, "start", order(inputs, destination));
      assert.equal(inventory.findItemById(inputs[0][0]).stacksize, 32);
      assert.equal(inventory.findItemById(guests[0][0]).stacksize, 64);
      advance(job);
      await assert.rejects(invoke(target, "complete", outside), /JobError_DestinationRefused/);
      if (target.typeID === 88082) {
        const filler = seed(95322, assemblyID, SMART_STORAGE_FLAG, { singleton: 0, quantity: 4999 });
        refresh();
        await assert.rejects(invoke(target, "complete", destination), /JobError_DestinationRefused/);
        assert.equal(inventory.removeInventoryItem(filler).success, true);
      }
      const { completed } = await invoke(target, "complete", destination);
      assertOutput(completed, assemblyID, SMART_STORAGE_FLAG);
      assert.deepEqual(batches.slice(begin), Array.from({ length: target.typeID === 88082 ? 4 : 3 }, () => [assemblyID]));
    });
  }

  for (const target of [refuge, nest, node]) {
    await t.test(target.name + " keeps its service inventory separate from fitted recipes", async () => {
      const { assemblyID, moduleID, typeID } = target;
      const serviceFlag = typeID === NETWORK_NODE ? NETWORK_NODE_FUEL_BAY_FLAG : inventory.ITEM_FLAGS.HANGAR;
      const excluded = ingredients(assemblyID, serviceFlag);
      const accessible = ingredients(farCan, 0);
      refresh();
      await call("activate_ability", [assemblyID, moduleID, "online"]);
      if (typeID === REFUGE) {
        assert.equal((await call("set_local_assembly_fitting_power", [assemblyID, true])).success, true);
      } else {
        powerNative(assemblyID);
      }
      assert.equal((await snapshot(assemblyID)).onboard_cargo, null);
      const destination = { destination_id: farCan, destination_flag_id: 0 };
      await assert.rejects(invoke(target, "preview", order(excluded, destination)), /InputError_AccessDenied/);
      const job = await invoke(target, "start", order(accessible, destination));
      advance(job);
      const { completed } = await invoke(target, "complete", destination);
      assertOutput(completed, farCan, 0);
    });
  }

  await t.test("Refuge ship services, Nest Shell acceptance, and Node fuel/build paths remain available", async () => {
    const movement = { getEntity: (_session, id) => entities.get(id),
      teleportSessionShipToPoint: (_session, _position) => ({ success: true }) };
    assert.equal(validateRefugeFittingAccess(session, refuge.assemblyID).success, true);
    const atRefuge = { spaceRuntime: movement };
    assert.equal(berthing.berth(session, refuge.assemblyID, atRefuge).success, true);
    assert.equal(berthing.readBerthHostIDFromCustomInfo(inventory.findItemById(SHIP).customInfo), refuge.assemblyID);
    assert.equal(reason(await call("set_local_assembly_fitting_power", [refuge.assemblyID, false])), "ASSEMBLY_OCCUPIED");
    assert.equal(berthing.undockBerth(session, refuge.assemblyID, atRefuge).success, true);
    assert.equal(berthing.readBerthHostIDFromCustomInfo(inventory.findItemById(SHIP).customInfo), 0);

    const nestHangar = berthing.getSmartHangarDefinition(NEST);
    assert.equal(berthing.smartHangarAcceptsShip(nestHangar, inventory.findItemById(SHIP)), false);
    assert.equal(berthing.smartHangarAcceptsShip(nestHangar, inventory.findItemById(shellID)), true);
    const shellSession = { ...session, shipid: shellID, _space: { ...session._space, shipID: shellID } };
    const atNest = { spaceRuntime: movement, getActiveShipItem: () => inventory.findItemById(shellID) };
    const shellEligibility = berthing._testing.validateBerthingRequest(shellSession, nest.assemblyID, atNest);
    assert.equal(shellEligibility.success, true, shellEligibility.errorMsg);

    const fuel = validateNetworkNodeFuelInventory(OWNER, node.assemblyID, {
      access: { authorized: true, inRange: true, solarSystemID: SYSTEM },
    });
    assert.deepEqual([fuel.flagID, fuel.fuelState.typeID, fuel.fuelState.quantity], [NETWORK_NODE_FUEL_BAY_FLAG, 88335, 100]);
    const build = deployment.previewDeployablePlacement(session, 88082, { x: 30_000, y: 0, z: 0 }, [0, 0, 0]);
    assert.equal(build.success, true, build.errorMsg);
    assert.deepEqual([build.data.buildAnchor, build.data.buildAnchorItemID, build.data.deploymentDistance],
      ["network-node", node.assemblyID, 26_800]);
    const beyond = deployment.previewDeployablePlacement(session, 88082, { x: 84_000, y: 0, z: 0 }, [0, 0, 0]);
    assert.equal(beyond.errorMsg, "DEPLOYMENT_TOO_FAR");
    assert.equal(beyond.data.maxDeploymentDistance, 80_000);
    assert.ok(listEligibleCloneAssemblies(OWNER).some(location => location.locationID === refuge.assemblyID));
    assert.equal(listEligibleCloneAssemblies(OWNER).some(location => location.locationID === node.assemblyID), false);
  });
});
