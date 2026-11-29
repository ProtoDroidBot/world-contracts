import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const db = require("../src/gameStore");
const { OPTIONAL_INPUT_UPGRADE_3712181: upgrade } = require("../src/services/frontier/optionalInputUpgrade3712181");
const HULL_TYPE = 95735;
const PART_TYPE = 97291;
const GENERATOR_TYPE = 190999001;
const PRINTER_TYPE = 95302;
const ASSEMBLY_TYPE = 87119;
const SYSTEM = 30000004;

function seedStaticFixture() {
  const rows = {
    creationTemplates: { templates: [{ typeID: HULL_TYPE, parts: {
      0: { type_id: PART_TYPE, position: [0, 0, 0], rotation: [0, 0, 0, 1] },
    }, interior_modules: [] }] },
    creationParts: { parts: [{ typeID: PART_TYPE, cells: Array.from({ length: 600 }, (_, cell) => ({
      x: cell % 30, y: Math.floor(cell / 30) % 5, z: Math.floor(cell / 150),
    })) }] },
    creationModules: { modules: [
      { typeID: GENERATOR_TYPE, behavior: "generic", occupancy: { length: 1, width: 1, height: 1 }, placement: {} },
      { typeID: PRINTER_TYPE, behavior: "industry", occupancy: { length: 3, width: 1, height: 3 }, placement: {} },
    ] },
    typeDogma: { typesByTypeID: {
      [HULL_TYPE]: { typeID: HULL_TYPE, attributes: { 48: 15 }, effectEntries: [] },
      [GENERATOR_TYPE]: { typeID: GENERATOR_TYPE, attributes: { 11: 1.6, 30: 0, 50: 0 },
        effectEntries: [{ effectID: 16, isDefault: 0 }, { effectID: 3782, isDefault: 0 }] },
      [PRINTER_TYPE]: { typeID: PRINTER_TYPE, attributes: { 30: 0.1, 50: 0 },
        effectEntries: [{ effectID: 16, isDefault: 0 }] },
    } },
  };
  for (const [table, value] of Object.entries(rows)) {
    db.ensureTable(table);
    for (const [key, data] of Object.entries(value)) assert.equal(db.write(table, `/${key}`, data).success, true);
  }
  db.flushAllSync();
}

seedStaticFixture();

const inventory = require("../src/services/inventory/itemStore");
const registry = require("../src/services/inventory/itemTypeRegistry");
const space = require("../src/space/runtime");
const creation = require("../src/services/frontier/creationRuntime");
const CreationService = require("../src/services/frontier/creationService");
const assemblyFitting = require("../src/services/frontier/smartAssemblyFittingRuntime");
const { resolveChemistryAccess } = require("../src/services/frontier/digitalChemistry3712181Access");
const CARGO = inventory.ITEM_FLAGS.CARGO_HOLD;

function budgetNotification(pattern) {
  return error => {
    const args = error?.machoErrorResponse?.payload?.header?.[1];
    return args?.[0] === "CustomNotify" && pattern.test(args[1]?.entries.find(([key]) => key === "notify")?.[1]);
  };
}

function add(id, typeID, x, shipID) {
  return { op: "add", itemID: id, typeID, partID: 0, position: { x, y: 0, z: 0 },
    rotation: { x: 0, y: 0, z: 0 }, sourceLocationID: shipID, sourceFlagID: CARGO };
}

function fixture(t, ownerID: number, shipID: number) {
  const assemblyID = shipID + 10;
  registry._setEntriesForTests([
    { typeID: HULL_TYPE, categoryID: 6, name: "Fixture Creation", capacity: 1000 },
    { typeID: GENERATOR_TYPE, categoryID: 7, name: "Power Generator" },
    { typeID: PRINTER_TYPE, categoryID: 7, name: "Emergency Printer" },
    { typeID: ASSEMBLY_TYPE, categoryID: 22, name: "Mini Printer" },
    { ...upgrade, categoryID: 7 },
  ]);
  t.after(() => registry._setEntriesForTests(null));
  for (const table of ["items", "characters"]) db.ensureTable(table);
  const write = (table, id, row) => assert.equal(db.write(table, `/${id}`, row).success, true);
  write("characters", ownerID, { characterID: ownerID, accountId: ownerID, solarSystemID: SYSTEM, shipID });
  function seed(itemID, typeID, locationID, flagID, attributes = {}) {
    write("items", itemID, inventory.buildInventoryItem({ itemID, ownerID, typeID, locationID, flagID, ...attributes }));
  }
  const shipState = { position: { x: 0, y: 0, z: 0 }, systemID: SYSTEM, mode: "STOP" };
  const assemblyState = { ...shipState, position: { x: 100, y: 0, z: 0 } };
  seed(shipID, HULL_TYPE, SYSTEM, 0, { singleton: 1, spaceState: shipState });
  seed(assemblyID, ASSEMBLY_TYPE, SYSTEM, 0, { singleton: 1, spaceState: assemblyState,
    customInfo: JSON.stringify({ evejsFrontierConstruction: {
      assemblyStatus: 1, assemblyTypeID: ASSEMBLY_TYPE, ownerID, solarSystemID: SYSTEM,
    } }) });
  function read(id) { return inventory.findItemById(id); }
  function save() { db.flushAllSync(); inventory.resetInventoryStoreForTests(); }
  const session = { characterID: ownerID, shipid: shipID, solarsystemid2: SYSTEM,
    _space: { shipID, systemID: SYSTEM }, sendNotification() {} };
  t.mock.method(space, "getEntity", (_session, id) => id === shipID ? { itemID: shipID, kind: "ship", ...shipState }
    : id === assemblyID ? { itemID: assemblyID, kind: "deployable", ...assemblyState } : null);
  t.mock.method(space, "getSceneForSession", () => ({ getCommandTimeEntitySurfaceDistance: () => 100 }));
  function setAssemblyStatus(assemblyStatus) {
    assert.equal(inventory.updateInventoryItem(assemblyID, item => {
      const info = JSON.parse(item.customInfo);
      info.evejsFrontierConstruction.assemblyStatus = assemblyStatus;
      return { ...item, customInfo: JSON.stringify(info) };
    }).success, true);
  }
  return { assemblyID, seed, read, save, session, setAssemblyStatus };
}

test("a Creation Optional Input Module needs both CPU and native generator headroom after fitting", t => {
  const ownerID = 140982101, shipID = 299982101;
  const [generatorID, printerID, firstID, secondID, cargoID] = [1, 2, 3, 4, 5].map(offset => shipID + offset);
  const f = fixture(t, ownerID, shipID);
  const fit = [[generatorID, GENERATOR_TYPE, 0], [printerID, PRINTER_TYPE, 8],
    [firstID, upgrade.typeID, 16], [secondID, upgrade.typeID, 17]];
  for (const [id, typeID] of fit) f.seed(id, typeID, shipID, CARGO, { singleton: 0, quantity: 1 });
  f.seed(cargoID, upgrade.typeID, shipID, CARGO, { singleton: 1, moduleState: { online: true } });
  f.save();
  const fitted = creation.commitCreationDraft(f.read(shipID), ownerID,
    fit.map(([id, typeID, x]) => add(id, typeID, x, shipID)), f.session);
  assert.equal(fitted.success, true, JSON.stringify(fitted.diagnostics));
  const toggle = (id, online = true) => creation.setCreationModuleOnlineState(f.read(shipID), ownerID, id, online, f.session);
  const readIDs = () => creation.readCreationOptionalInputModuleIDs(f.read(shipID), ownerID);
  assert.equal(f.read(firstID).flagID, creation.CREATION_FITTING_FLAG_ID);
  assert.equal(f.read(firstID).moduleState.online, false);
  assert.deepEqual(readIDs(), []);
  assert.equal(toggle(firstID).errorMsg, "CREATION_POWER_GRID_BUDGET_EXCEEDED");
  assert.throws(() => new CreationService().Handle_activate_ability([shipID, firstID, "online"], f.session, {}),
    budgetNotification(/1 MW more Power Grid.*Power Generator/));
  assert.equal(f.read(firstID).moduleState.online, false);
  assert.equal(toggle(generatorID).success, true);
  assert.equal(toggle(printerID).success, true);
  assert.equal(toggle(firstID).success, true);
  assert.equal(creation.getCreationDogmaContext(f.read(shipID), ownerID).data.cpuState.cpuLoad, 5);
  assert.deepEqual(resolveChemistryAccess(f.session, printerID, shipID).optionalInputModuleIDs, [firstID]);
  assert.equal(toggle(secondID).errorMsg, "CREATION_POWER_GRID_BUDGET_EXCEEDED");
  assert.equal(f.read(secondID).moduleState.online, false);
  assert.deepEqual(readIDs(), [firstID]);
  assert.equal(creation.setCreationPowerState(f.read(shipID), ownerID, true, f.session).success, true);
  assert.deepEqual(readIDs(), []);
  assert.equal(creation.setCreationPowerState(f.read(shipID), ownerID, false, f.session).success, true);
  assert.equal(toggle(firstID, false).success, true);
  assert.equal(toggle(secondID).success, true);
  assert.deepEqual(readIDs(), [secondID]);
});

test("assembly upgrades charge a cumulative budget and authorize real deployed and fitted Chemistry access", async t => {
  const ownerID = 140982201, shipID = 299982201;
  const f = fixture(t, ownerID, shipID);
  const [printerID, firstID, secondID, thirdID] = [1, 2, 3, 4].map(offset => shipID + offset);
  const fit = [[printerID, PRINTER_TYPE, -3], [firstID, upgrade.typeID, 0],
    [secondID, upgrade.typeID, 1], [thirdID, upgrade.typeID, 2]];
  for (const [id, typeID] of fit) f.seed(id, typeID, shipID, CARGO, { singleton: 0, quantity: 1 });
  f.save();
  const toggle = (id, online = true) => assemblyFitting.setSmartAssemblyModuleOnlineState(f.session, f.assemblyID, id, online);
  const result = await assemblyFitting.commitSmartAssemblyFittingDraft(f.session, f.assemblyID,
    fit.map(([id, typeID, x]) => add(id, typeID, x, shipID)), 0);
  assert.equal(result.success, true, JSON.stringify(result.diagnostics));
  f.setAssemblyStatus(2);
  const deployed = () => resolveChemistryAccess(f.session, f.assemblyID).optionalInputModuleIDs;
  assert.deepEqual(deployed(), []);
  assert.equal((await toggle(printerID)).success, true);
  assert.equal((await toggle(firstID)).success, true);
  assert.equal((await toggle(secondID)).success, true);
  assert.equal((await toggle(thirdID)).errorMsg, "ASSEMBLY_FITTING_RESOURCE_BUDGET_EXCEEDED");
  await assert.rejects(async () => new CreationService().Handle_activate_ability([f.assemblyID, thirdID, "online"], f.session, {}),
    budgetNotification(/15 tf CPU.*3 MW Power Grid.*Switch off/));
  assert.equal(f.read(thirdID).moduleState.online, false);
  assert.deepEqual(deployed(), [firstID, secondID]);
  assert.deepEqual(resolveChemistryAccess(f.session, printerID, { assemblyID: f.assemblyID }).optionalInputModuleIDs,
    [firstID, secondID]);
  assert.throws(() => resolveChemistryAccess({ ...f.session, characterID: ownerID + 1 }, f.assemblyID), /AccessDenied/);
  assert.equal((await toggle(firstID, false)).success, true);
  assert.equal((await toggle(thirdID)).success, true);
  assert.deepEqual(deployed(), [secondID, thirdID]);
  f.setAssemblyStatus(1);
  const removed = await assemblyFitting.commitSmartAssemblyFittingDraft(f.session, f.assemblyID,
    [{ op: "remove", itemID: thirdID, destLocationID: shipID, destFlagID: CARGO }], 1);
  assert.equal(removed.success, true, JSON.stringify(removed.diagnostics));
  assert.equal(f.read(thirdID).flagID, CARGO);
  f.setAssemblyStatus(2);
  assert.deepEqual(deployed(), [secondID]);
});
