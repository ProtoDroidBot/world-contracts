import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const db = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const ScanningService = require("../src/services/frontier/scanningService");
const scanning = require("../src/services/frontier/scanningRuntime");
const temperature = require("../src/services/frontier/temperatureRuntime");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const { resolveSmartAssemblySignatureInputs } = require("../src/services/frontier/smartAssemblySignatureRuntime");
const smartTurretRuntime = require("../src/services/frontier/smartTurretRuntime");
const productionActivity = require("../src/services/frontier/smartAssemblyProductionActivity");
const { commitSmartAssemblyFittingDraft, setSmartAssemblyModuleOnlineState } =
  require("../src/services/frontier/smartAssemblyFittingRuntime");
const { createDigitalChemistry3712181Runtime, getActiveDigitalChemistryJobForFacility } =
  require("../src/services/frontier/digitalChemistry3712181Runtime");
const { ASSEMBLY_RELOCATION_KEY } = require("../src/services/frontier/smartAssemblyRelocationState");

const SYSTEM_ID = 30000001;
const MINI_PRINTER = 87119;
const REFUGE = 87160;
const EMERGENCY_PRINTER = 95302;
const MINI_TURRET = 92279;
const REIVER = 97520;
const BARE_MASS_KG = 2560.12;
const FITTED_MASS_KG = 40660.48;
const CARGO = inventory.ITEM_FLAGS.CARGO_HOLD;
const STOCK_RECIPE_ID = 32;

function approximatelyEqual(actual, expected) {
  assert.ok(Math.abs(actual - expected) < 1e-7, `expected ${actual} to be near ${expected}`);
}

function fixture(t: test.TestContext, shipID: number, assemblyTypeID = MINI_PRINTER) {
  const ownerID = shipID - 159000000;
  const assemblyID = shipID + 1;
  const moduleID = shipID + 2;
  const refugeID = shipID + 3;
  const magnetID = shipID + 4;
  const windingID = shipID + 5;
  const cargoModuleID = shipID + 6;
  let now = 1_760_000_000_000;
  t.mock.method(Date, "now", () => now);

  for (const table of ["items", "characters"]) db.ensureTable(table);
  const write = (table, id, value) => assert.equal(db.write(table, "/" + id, value).success, true);
  const seed = (itemID, typeID, locationID, flagID = 0, extra = {}) => write("items", itemID,
    inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID, singleton: 1, ...extra }));
  const seedAssembly = (itemID, typeID, x, assemblyStatus) => seed(itemID, typeID, SYSTEM_ID, 0, {
    spaceState: { systemID: SYSTEM_ID, mode: "STOP", position: { x, y: 0, z: 0 } },
    customInfo: JSON.stringify({ evejsFrontierConstruction: {
      assemblyStatus, assemblyTypeID: typeID, ownerID, solarSystemID: SYSTEM_ID,
    } }),
  });
  write("characters", ownerID, { characterID: ownerID, accountId: ownerID, shipID, solarSystemID: SYSTEM_ID });
  seed(shipID, REIVER, SYSTEM_ID);
  seedAssembly(assemblyID, assemblyTypeID, 100, 1);
  seedAssembly(refugeID, REFUGE, 500, 2);
  seed(moduleID, EMERGENCY_PRINTER, shipID, CARGO);
  seed(cargoModuleID, EMERGENCY_PRINTER, assemblyID, CARGO);
  seed(magnetID, 98212, shipID, CARGO, { singleton: 0, quantity: 600 });
  seed(windingID, 98211, shipID, CARGO, { singleton: 0, quantity: 600 });
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const session = { characterID: ownerID, charid: ownerID, shipid: shipID, solarsystemid2: SYSTEM_ID,
    _space: { shipID, systemID: SYSTEM_ID }, sendNotification() {} };
  const pilot = { itemID: shipID, typeID: REIVER, kind: "ship", ownerID, pilotCharacterID: ownerID,
    systemID: SYSTEM_ID, position: { x: 0, y: 0, z: 0 }, sensorStrength: 10, session };
  const buildEntity = id => space.buildRuntimeSpaceEntityFromItemRecord(inventory.findItemById(id), SYSTEM_ID, now);
  const assembly = buildEntity(assemblyID);
  const refuge = buildEntity(refugeID);
  assert.equal(assembly.kind, "deployable");
  assert.equal(refuge.kind, "deployable");
  const entities = new Map([[shipID, pilot], [assemblyID, assembly], [refugeID, refuge]]);
  const scene = {
    systemID: SYSTEM_ID,
    getEntityByID: id => entities.get(id),
    getDynamicEntities: () => [...entities.values()],
    getCurrentSimTimeMs: () => now,
    updateResolvedScanningContactsForSession(_session, resolvedIDs) {
      assert.deepEqual(resolvedIDs, []);
    },
    getCommandTimeEntitySurfaceDistance: (a, b) => Math.abs(a.position.x - b.position.x),
  };
  t.mock.method(space, "getEntity", (_session, id) => entities.get(id));
  t.mock.method(space, "getSceneForSession", () => scene);

  function updateInfo(itemID, update) {
    const result = inventory.updateInventoryItem(itemID, item => {
      const info = JSON.parse(item.customInfo);
      update(info);
      return { ...item, customInfo: JSON.stringify(info) };
    });
    assert.equal(result.success, true, result.errorMsg);
    now += 1;
  }
  return {
    assembly, assemblyID, moduleID, refuge, refugeID, scene, session, shipID, updateInfo,
    now: () => now,
    advanceTo: at => { assert.ok(at >= now); now = at; },
    inputs: () => resolveSmartAssemblySignatureInputs(assembly, now),
    signature: (entity = assembly) => scanning.resolveTargetSignatureInputs(entity, now, now),
    setPower(itemID, online) {
      updateInfo(itemID, info => { info.evejsFrontierConstruction.assemblyStatus = online ? 2 : 1; });
    },
    async fit() {
      const draft = await commitSmartAssemblyFittingDraft(session, assemblyID, [
        { op: "add", itemID: moduleID, typeID: EMERGENCY_PRINTER, partID: 0,
          position: { x: -3, y: 0, z: 0 }, rotation: { x: 0, y: 0, z: 0 } },
      ], 0);
      assert.equal(draft.success, true, draft.errorMsg || draft.diagnostics?.[0]?.params.reason);
      now += 1;
    },
    async setModulePower(online) {
      const result = await setSmartAssemblyModuleOnlineState(session, assemblyID, moduleID, online);
      assert.equal(result.success, true, result.errorMsg);
      now += 1;
    },
    async remove() {
      const draft = await commitSmartAssemblyFittingDraft(session, assemblyID, [{ op: "remove", itemID: moduleID }], 1);
      assert.equal(draft.success, true, draft.errorMsg || draft.diagnostics?.[0]?.params.reason);
      now += 1;
    },
    startChemistry: async fitted => {
      const jobs = createDigitalChemistry3712181Runtime({ now: () => now, timers: false });
      const work = jobs.forFacility(session, fitted ? moduleID : assemblyID, fitted ? { assemblyID } : null);
      const startMs = now;
      const job = await work.start(STOCK_RECIPE_ID, { 0: [magnetID], 1: [windingID] }, 1, shipID, CARGO);
      now += 1;
      return startMs + Number(job.end_time - job.start_time) / 10_000;
    },
  };
}

test("online assemblies emit idle EM and Gravity follows the installed fit", async t => {
  const f = fixture(t, 299972100);
  assert.equal(f.refuge.passiveDerivedState.attributes[6094], 0);
  assert.ok(f.signature(f.refuge).emSignatureMultiplier > 0, "an unfitted online Refuge has an EM floor");
  f.setPower(f.refugeID, false);
  assert.equal(f.signature(f.refuge).emSignatureMultiplier, 0);
  f.setPower(f.refugeID, true);
  assert.ok(f.signature(f.refuge).emSignatureMultiplier > 0);

  const physicsMass = f.assembly.mass;
  approximatelyEqual(f.signature().mass, BARE_MASS_KG);
  await f.fit();
  approximatelyEqual(f.signature().mass, FITTED_MASS_KG);
  assert.equal(f.assembly.mass, physicsMass, "Gravity changes without changing scene collision mass");
  f.setPower(f.assemblyID, true);
  await f.setModulePower(true);
  approximatelyEqual(f.signature().mass, FITTED_MASS_KG);
  assert.ok(f.signature().emSignatureMultiplier > 0);
  assert.equal(f.signature().thermalSignatureMultiplier, 0, "powered, idle equipment emits no Thermal");

  f.setPower(f.assemblyID, false);
  f.updateInfo(f.assemblyID, info => {
    info[ASSEMBLY_RELOCATION_KEY] = { phase: "unanchored", revision: 1 };
  });
  approximatelyEqual(f.signature().mass, FITTED_MASS_KG);
  f.updateInfo(f.assemblyID, info => { delete info[ASSEMBLY_RELOCATION_KEY]; });
  await f.remove();
  approximatelyEqual(f.signature().mass, BARE_MASS_KG);
});

test("paid Industry and stock and fitted Chemistry lanes heat the assembly until their deadlines", async t => {
  const f = fixture(t, 299972200);
  await f.fit();
  f.setPower(f.assemblyID, true);
  await f.setModulePower(true);
  const idleEm = f.signature().emSignatureMultiplier;
  assert.ok(idleEm > 0);
  assert.equal(f.inputs().continuousHeat, 0);

  // A 3712181 facility can still have a paid Industry run from before conversion to Chemistry.
  const legacyEnd = f.now() + 20_000;
  f.updateInfo(f.assemblyID, info => {
    info.evejsFrontierIndustry = { version: 1, blueprintID: 1026, production: {
      version: 1, jobID: 1, state: "RUNNING", requestedRuns: 1, completedRuns: 0,
      runStartedAtMs: f.now(), runEndAtMs: legacyEnd, stopReason: null,
    } };
  });
  const industryHeat = f.inputs().continuousHeat;
  assert.ok(industryHeat > 0);
  const stockEnd = await f.startChemistry(false);
  const stockAndIndustryHeat = f.inputs().continuousHeat;
  assert.ok(stockAndIndustryHeat > industryHeat);
  f.advanceTo(f.now() + 1000);
  const fittedEnd = await f.startChemistry(true);
  const allHeat = f.inputs().continuousHeat;
  assert.ok(allHeat > stockAndIndustryHeat);
  assert.ok(legacyEnd < stockEnd && stockEnd < fittedEnd);

  temperature.advanceSmartAssemblyTemperature(f.scene, f.assembly, f.now(), f.inputs());
  f.advanceTo(legacyEnd);
  const bothChemistryHeat = f.inputs().continuousHeat;
  assert.ok(bothChemistryHeat > 0 && bothChemistryHeat < allHeat);
  temperature.advanceSmartAssemblyTemperature(f.scene, f.assembly, f.now(), f.inputs());

  const scanner = new ScanningService({
    spaceRuntime: space,
    performDirectionalScan: options => scanning.performDirectionalScan({
      ...options, resolutionConfig: { renderResolvedObjects: false },
    }),
  });
  const scannedChannels = () => {
    const response = scanner.Handle_directional_scan([], f.session, { scan_angle: 15, scan_direction: [1, 0, 0] });
    assert.equal(response.name, "util.KeyVal");
    const row = unwrapMarshalValue(response).updated_scans.find(entry => entry[2] === f.assemblyID);
    assert.ok(row, "the built-in directional scan reports the assembly");
    return new Map<number, number>(row[6].map(([type, strength]) => [type, strength]));
  };
  const working = scannedChannels();
  assert.ok(working.get(scanning.SIGNATURE_TYPE_ELECTROMAGNETIC) > 0);
  assert.ok(working.get(scanning.SIGNATURE_TYPE_GRAVIMETRIC) > 0);
  assert.ok(working.get(scanning.SIGNATURE_TYPE_THERMAL) > 0);

  f.advanceTo(stockEnd);
  const fittedHeat = f.inputs().continuousHeat;
  assert.ok(fittedHeat > 0 && fittedHeat < bothChemistryHeat);
  f.advanceTo(fittedEnd);
  assert.equal(f.inputs().continuousHeat, 0, "the scanner observes exact expiry even before job settlement");
  assert.equal(f.signature().thermalSignatureMultiplier, 0);
  approximatelyEqual(f.signature().emSignatureMultiplier, idleEm);
  assert.equal(scannedChannels().get(scanning.SIGNATURE_TYPE_THERMAL), 0);
  assert.equal(getActiveDigitalChemistryJobForFacility(inventory.findItemById(f.moduleID)).state, 1,
    "observing the deadline did not settle the persisted Chemistry job");
});

test("turret tracking and firing add independent scan contributions on scene time", t => {
  const f = fixture(t, 299972300, MINI_TURRET);
  f.setPower(f.assemblyID, true);
  let simNowMs = f.now() - 10_000;
  let tracking = false;
  let firingUntilMs = 0;
  let productionHeat = 0;
  t.mock.method(smartTurretRuntime, "readSmartTurretSignatureActivity", (entity, at) => {
    assert.equal(entity, f.assembly);
    assert.equal(at, simNowMs);
    return { tracking, firing: at < firingUntilMs };
  });
  t.mock.method(productionActivity, "readSmartAssemblyProductionActivity", (_assembly, _fit, online) => ({
    continuousHeat: online ? productionHeat : 0,
    activeModuleIDs: new Set<number>(),
  }));
  const inputs = () => resolveSmartAssemblySignatureInputs(f.assembly, f.now(), simNowMs);
  const scan = () => scanning.resolveTargetSignatureInputs(f.assembly, simNowMs, f.now());

  const idle = scan();
  assert.ok(idle.emSignatureMultiplier > 0);
  assert.equal(idle.thermalSignatureMultiplier, 0);

  tracking = true;
  assert.equal(inputs().continuousHeat, 10);
  approximatelyEqual(scan().emSignatureMultiplier, idle.emSignatureMultiplier + 0.1);
  assert.ok(scan().thermalSignatureMultiplier > 0);
  firingUntilMs = simNowMs + 2_000;
  assert.equal(inputs().continuousHeat, 30);

  tracking = false;
  productionHeat = 10;
  assert.equal(inputs().continuousHeat, 30, "an existing firing cycle and production remain active");
  approximatelyEqual(scan().emSignatureMultiplier, idle.emSignatureMultiplier);
  simNowMs = firingUntilMs;
  assert.equal(inputs().continuousHeat, 10);
  assert.ok(scan().thermalSignatureMultiplier > 0);
  productionHeat = 0;
  assert.equal(scan().thermalSignatureMultiplier, 0);

  tracking = true;
  f.updateInfo(f.assemblyID, info => {
    info[ASSEMBLY_RELOCATION_KEY] = { phase: "unanchored", revision: 1 };
  });
  assert.equal(scan().thermalSignatureMultiplier, 0);
  approximatelyEqual(scan().emSignatureMultiplier, idle.emSignatureMultiplier);
});

test("the shared target projection preserves the ship signature inputs", () => {
  const ship = { kind: "ship", typeID: REIVER, mass: 10_200_000,
    passiveDerivedState: { attributes: { 6094: 150, 5765: 590 } } };
  assert.deepEqual(scanning.resolveTargetSignatureInputs(ship, 1000), {
    mass: ship.mass, emSignatureMultiplier: 1.5, thermalSignatureMultiplier: 2,
  });
});
