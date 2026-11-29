import assert = require("node:assert/strict");
import test = require("node:test");
import { runSmartAssemblyServerWorker } from "./helpers/smartAssemblyRestartServer";

const SYSTEM = 30_000_004;
const PRINTER = 95302;
const GENERATOR = 95318;
const ENGINE = 95320;
const FUEL_BAY = 95324;
const THRUSTER = 95326;
const vector = (x = 0, y = 0, z = 0) => ({ x, y, z });
const zero = vector();
const targets = [
  { name: "Field Storage", typeID: 87566, ownerID: 140_972_401, shipID: 299_972_401,
    assemblyID: 299_972_402, printerID: 299_972_403, source: vector(10_000, 200_000_000_000, 300_000_000_000) },
  { name: "Refuge", typeID: 87160, ownerID: 140_972_402, shipID: 299_972_421,
    assemblyID: 299_972_422, printerID: 299_972_423, source: vector(10_000, 200_000_040_000, 300_000_000_000) },
] as const;
const field = targets[0];
const generatorID = field.printerID + 1;
const engineID = generatorID + 1;
const bayID = engineID + 1;
const thrusterID = bayID + 1;
const fuelID = thrusterID + 1;
const offset = (point, x: number) => ({ ...point, x: point.x + x });
const yaw = 90;

type Target = (typeof targets)[number];
type Cargo = ReturnType<typeof import("./helpers/smartAssemblyRestartFieldStorage").seedFieldStorageRestartCargo>;
type Evidence = { fit: any; children: any[]; presetID: string; fingerprint: string; compositionHash: string };
type Baseline = { cargo: Cargo; jobID: number; fits: Evidence[] };

function success(result) {
  assert.equal(result.success, true, result.errorMsg ?? JSON.stringify(result.diagnostics));
  return result.data;
}

// Called through IPC by the test helper in two independent boots of server/index.
export async function runSmartAssemblyRestartScenario({ services, mode, payload }) {
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const space = require("../src/space/runtime");
  const sessions = require("../src/services/chat/sessionRegistry");
  const { getShipFuelCharge, UNSTABLE_FUEL_TYPE_ID } = require("../src/services/frontier/fuelTankRuntime");
  const { CREATION_FITTING_FLAG_ID } = require("../src/services/frontier/creationRuntime");
  const { listEligibleCloneAssemblies } = require("../src/services/frontier/locationSelectionMgrService");
  const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
  const { fieldStorageRestartScenario, seedFieldStorageRestartCargo }: typeof import("./helpers/smartAssemblyRestartFieldStorage") =
    require("./helpers/smartAssemblyRestartFieldStorage");
  const { verifyRefugeOccupiedBerth, verifyRefugeRestartService }: typeof import("./helpers/smartAssemblyRestartRefuge") =
    require("./helpers/smartAssemblyRestartRefuge");
  const cargoFlag = inventory.ITEM_FLAGS.CARGO_HOLD;
  const { ASSEMBLY_STATUS_OFFLINE, ASSEMBLY_STATUS_ONLINE } = deployment;
  const install = mode === "relocate";
  const baseline = payload as Baseline;

  function seed(target: Target, itemID, typeID, locationID, flagID, extra = {}) {
    success(database.write("items", `/${itemID}`, inventory.buildInventoryItem({
      itemID, typeID, ownerID: target.ownerID, locationID, flagID, singleton: 1, ...extra,
    })));
  }

  function seedTargets() {
    for (const target of targets) {
      const { assemblyID, typeID, ownerID, shipID, printerID, source, name } = target;
      success(database.write("characters", `/${ownerID}`, {
        characterID: ownerID, accountId: ownerID, characterName: `${name} restart pilot`,
        shipID, solarSystemID: SYSTEM, stationID: null,
      }));
      seed(target, shipID, 95276, SYSTEM, 0, { spaceState: { systemID: SYSTEM, position: offset(source, -900) } });
      seed(target, assemblyID, typeID, SYSTEM, 0, {
        itemName: `${name} restart fixture`, dunRotation: [0, 0, 0],
        spaceState: { systemID: SYSTEM, position: source },
        customInfo: JSON.stringify({ evejsFrontierConstruction: {
          assemblyStatus: ASSEMBLY_STATUS_OFFLINE, assemblyTypeID: typeID, ownerID, solarSystemID: SYSTEM,
          createdAtMs: 1, completedAtMs: 2,
        } }),
      });
      seed(target, printerID, PRINTER, shipID, cargoFlag);
    }
    for (const [itemID, typeID] of [[generatorID, GENERATOR], [engineID, ENGINE], [bayID, FUEL_BAY], [thrusterID, THRUSTER]]) {
      seed(field, itemID, typeID, field.shipID, cargoFlag);
    }
    seed(field, fuelID, UNSTABLE_FUEL_TYPE_ID, field.shipID, cargoFlag, { singleton: 0, quantity: 20 });
    const cargo = seedFieldStorageRestartCargo(field);
    success(database.flushAllSync());
    inventory.resetInventoryStoreForTests();
    // The first boot already preloaded this system before the fixtures existed.
    for (const target of targets) success(space.spawnDynamicInventoryEntity(SYSTEM, target.assemblyID, { broadcast: false }));
    return cargo;
  }

  function connect(target: Target) {
    const { ownerID, shipID } = target;
    const session = { characterID: ownerID, charid: ownerID, accountID: ownerID, clientID: ownerID,
      shipID, shipid: shipID, solarsystemid: SYSTEM, solarsystemid2: SYSTEM,
      compatibilityProfile: "frontier", socket: { destroyed: false },
      sendNotification() { return true; }, sendSessionChange() { return true; } };
    assert.ok(space.attachSession(session, inventory.findItemById(shipID), {
      broadcast: false, initialStateSent: true, initialBallparkVisualsSent: true,
      initialBallparkClockSynced: true, beyonceBound: true, emitSimClockRebase: false,
      spawnAsteroidBeltRats: false, reconcileUniverseSites: false,
    }));
    sessions.register(session);
    return session;
  }

  function view(target: Target) {
    const item = inventory.findItemById(target.assemblyID);
    const fit = JSON.parse(item.customInfo).evejsFrontierAssemblyFitting;
    const children = inventory.listContainerItems(null, target.assemblyID, CREATION_FITTING_FLAG_ID)
      .sort((a, b) => a.itemID - b.itemID)
      .map(row => ({ itemID: row.itemID, typeID: row.typeID, ownerID: row.ownerID, locationID: row.locationID,
        flagID: row.flagID, singleton: row.singleton, stacksize: row.stacksize, online: row.moduleState?.online ?? false }));
    return { fit, children };
  }

  const cargo = install ? seedTargets() : baseline.cargo;
  let jobID = install ? 0 : baseline.jobID;
  const evidence: Evidence[] = [];
  let outputID: number | null = null;
  for (const [index, target] of targets.entries()) {
    const { name, assemblyID, printerID, ownerID, shipID, source } = target;
    const destination = offset(source, 1500);
    const session = connect(target);
    const scene = space.scenes.get(SYSTEM);
    const call = async (serviceName: string, method: string, args: unknown[]) =>
      unwrapMarshalValue(await services.lookup(serviceName).callMethod(method, args, session));
    const fitting = (method: string, ...args: unknown[]) => call("creation", method, [assemblyID, ...args]);
    const relocate = (method: string, ...args: unknown[]) => call("smartAssemblyService", method, [assemblyID, ...args]);
    const refuge = { serviceManager: services, session, assemblyID };
    const storage = target === field ? fieldStorageRestartScenario(services, session, assemblyID, printerID, cargo) : null;
    const root = () => inventory.findItemById(assemblyID);
    const read = () => relocate("get_assembly_relocation");
    const cloneLocation = () => listEligibleCloneAssemblies(ownerID).find(entry => entry.locationID === assemblyID);
    const shipTo = point => success(scene.teleportDynamicEntityToPoint(shipID, point, {
      direction: vector(1, 0, 0), refreshOwnerSession: true,
    }));
    const power = async (on: boolean) => success(await fitting("set_local_assembly_fitting_power", on));
    const presetList = async () => success(await fitting("list_assembly_presets")).presets;
    const move = (itemID, typeID, position = zero, rotation = zero) => ({
      op: "add", itemID, typeID, partID: 0, position, rotation,
    });

    let initial: Evidence;
    if (install) {
      const empty = await fitting("get_creation");
      assert.deepEqual([empty.revision, empty.relocation_revision, Object.keys(empty.modules)], [0, 0, []]);
      const additions = [move(printerID, PRINTER)];
      if (storage) additions.push(move(generatorID, GENERATOR, vector(0, -1, -4)),
        move(engineID, ENGINE, vector(1, -3, 5), vector(0, yaw, 0)), move(bayID, FUEL_BAY, vector(1, 0, 4)));
      assert.deepEqual(await fitting("commit_management_draft", additions, empty.revision, empty.relocation_revision), []);
      if (storage) {
        const draft = { op: "attach", interiorItemID: engineID, hardpointIndex: 0, attachedItemID: thrusterID, typeID: THRUSTER };
        assert.deepEqual(await fitting("commit_management_draft", [draft], 1, 0), []);
        assert.equal((await relocate("load_assembly_fuel", 0, fuelID, 10)).mobility.fuelQuantity, 10);
        await fitting("activate_ability", generatorID, "online");
        await fitting("activate_ability", engineID, "online");
      }
      await fitting("activate_ability", printerID, "online");
      const preset = success(await fitting("save_assembly_preset", `${name} restart fit`));
      initial = { ...view(target), presetID: preset.presetID, fingerprint: preset.sdeFingerprint,
        compositionHash: preset.compositionHash };
      const installed = initial.children.find(row => row.itemID === printerID);
      assert.deepEqual(installed, { itemID: printerID, typeID: PRINTER, ownerID, locationID: assemblyID,
        flagID: CREATION_FITTING_FLAG_ID, singleton: 1, stacksize: 1, online: true });
      assert.equal(initial.children.length, storage ? 5 : 1);
      assert.ok(initial.fingerprint);
      await power(true);
      if (storage) jobID = await storage.start();
      else {
        await verifyRefugeRestartService({ ...refuge, expect: "online" });
        assert.deepEqual(cloneLocation()?.item.spaceState.position, source);
        await verifyRefugeOccupiedBerth(refuge);
        shipTo(offset(source, -900));
      }

      const released = await relocate("unanchor_assembly", 0);
      assert.deepEqual([released.itemID, released.phase, released.revision], [assemblyID, "unanchored", 1]);
      assert.deepEqual(view(target), { fit: initial.fit, children: initial.children });
      if (storage) await storage.assertSuspended(jobID);
      else {
        await verifyRefugeRestartService({ ...refuge, expect: "released" });
        assert.equal(cloneLocation(), undefined);
      }

      assert.deepEqual((await relocate("preview_assembly_move", Object.values(destination), [Math.PI / 2, 0, 0])).position, destination);
      assert.equal((await relocate("move_assembly", 1, Object.values(destination), [Math.PI / 2, 0, 0])).revision, 2);
      assert.deepEqual(view(target), { fit: initial.fit, children: initial.children });
      assert.equal((await relocate("anchor_assembly", 2)).revision, 3);
    } else initial = baseline.fits[index];

    const anchored = await read();
    assert.deepEqual([anchored.itemID, anchored.phase, anchored.revision, anchored.position, anchored.rotation],
      [assemblyID, "anchored", 3, destination, [yaw, 0, 0]]);
    const entity = scene.getEntityByID(assemblyID);
    assert.deepEqual([entity.itemID, entity.ownerID, entity.position], [assemblyID, ownerID, destination]);
    assert.equal([...scene.dynamicEntities.values()].filter(entry => entry.itemID === assemblyID).length, 1);
    assert.deepEqual(view(target), { fit: initial.fit, children: initial.children });
    const snapshot = await fitting("get_creation");
    assert.deepEqual([snapshot.revision, snapshot.relocation_revision, snapshot.layout_fingerprint],
      [initial.fit.revision, 3, initial.fingerprint]);
    assert.deepEqual(snapshot.interior_placements[printerID].position, zero);
    const saved = (await presetList()).find(preset => preset.presetID === initial.presetID);
    assert.deepEqual([saved.sdeFingerprint, saved.compositionHash, saved.summary.sdeCompatible],
      [initial.fingerprint, initial.compositionHash, true]);
    assert.equal(deployment.readConstructionState(root()).assemblyStatus, ASSEMBLY_STATUS_ONLINE);
    if (storage) {
      assert.equal(getShipFuelCharge(root()), 10);
      assert.equal(anchored.mobility.ready, true);
      await storage.assertRestored(jobID);
      if (!install) outputID = await storage.collect(jobID);
    } else {
      assert.equal(snapshot.onboard_cargo, null);
      const recipes = await fitting("activate_ability", printerID, "digital_chemistry_list_recipes");
      assert.ok(recipes.recipes.some(recipe => recipe.recipe_id === 87));
      assert.deepEqual(cloneLocation()?.item.spaceState.position, destination);
      shipTo(offset(source, -4300));
      await verifyRefugeRestartService({ ...refuge, expect: "out-of-range" });
      shipTo(offset(source, -900));
      await verifyRefugeRestartService({ ...refuge, expect: "online" });
      if (!install) await verifyRefugeOccupiedBerth(refuge);
    }
    if (!install) {
      await power(false);
      const preview = success(await fitting("preview_assembly_preset", initial.presetID));
      const applied = success(await fitting("apply_assembly_preset", initial.presetID, preview.previewToken));
      assert.equal(applied.revision, initial.fit.revision);
      assert.deepEqual(view(target), { fit: initial.fit, children: initial.children });
      await power(true);
    }
    evidence.push(initial);
  }
  return { cargo, jobID, fits: evidence, outputID };
}

if (require.main === module) {
  const otherBuild = process.env.EVEJS_CLIENT_BUILD && process.env.EVEJS_CLIENT_BUILD !== "3712181";
  test("Creation editor fits and stock services survive a full 3712181 server restart after relocation", {
    timeout: 180_000, skip: otherBuild ? "Requires build 3712181 runtime and static data" : false,
  }, async () => {
    const first = await runSmartAssemblyServerWorker<Baseline>(__filename, "relocate");
    const second = await runSmartAssemblyServerWorker<Baseline & { outputID: number }>(__filename, "restore", first.data);
    assert.notEqual(second.pid, first.pid);
    assert.equal(second.data.jobID, first.data.jobID);
    assert.ok(second.data.outputID > 0);
  });
}
