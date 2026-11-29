import assert = require("node:assert/strict");
import test = require("node:test");
import { runSmartAssemblyServerWorker, type SmartAssemblyRestartScenario } from "./helpers/smartAssemblyRestartServer";

const SYSTEM = 30_000_004;
const OWNER = 140_972_451;
const SHIP = 299_972_451;
const ASSEMBLY = 299_972_452;
const PRINTER = 299_972_453;
const CARGO = 299_972_454;
const FIELD_STORAGE_TYPE = 87566;
const PRINTER_TYPE = 95302;
const SOURCE = { x: 20_000, y: 200_000_080_000, z: 300_000_000_000 };
const DESTINATION = { ...SOURCE, x: SOURCE.x + 1_000 };
const OPERATIONS = [
  { method: "unanchor_assembly", args: [0] },
  { method: "move_assembly", args: [1, Object.values(DESTINATION), [Math.PI / 2, 0, 0]] },
  { method: "anchor_assembly", args: [2] },
] as const;
const PHASE = ["anchored", "unanchored", "unanchored", "anchored"];

function success(result) {
  assert.equal(result.success, true, result.errorMsg ?? JSON.stringify(result.diagnostics));
  return result.data;
}

export async function runSmartAssemblyRestartScenario({ services, mode, payload }: SmartAssemblyRestartScenario) {
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const sessions = require("../src/services/chat/sessionRegistry");
  const space = require("../src/space/runtime");
  const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
  const { getAssemblyRelocationState } = require("../src/services/frontier/smartAssemblyRelocationState");
  const revision = Number(mode);

  if (revision === 0) {
    success(database.write("characters", `/${OWNER}`, { characterID: OWNER, accountId: OWNER,
      characterName: "Assembly crash recovery pilot", shipID: SHIP, solarSystemID: SYSTEM, stationID: null }));
    function seed(itemID, typeID, locationID, flagID, extra = {}) {
      success(database.write("items", `/${itemID}`, inventory.buildInventoryItem({
        itemID, typeID, ownerID: OWNER, locationID, flagID, singleton: 1, ...extra,
      })));
    }
    seed(SHIP, 95276, SYSTEM, 0, { spaceState: { systemID: SYSTEM, position: { ...SOURCE, x: SOURCE.x - 900 } } });
    seed(ASSEMBLY, FIELD_STORAGE_TYPE, SYSTEM, 0, { spaceState: { systemID: SYSTEM, position: SOURCE },
      customInfo: JSON.stringify({ evejsFrontierConstruction: { assemblyStatus: deployment.ASSEMBLY_STATUS_OFFLINE,
        assemblyTypeID: FIELD_STORAGE_TYPE, ownerID: OWNER, solarSystemID: SYSTEM, createdAtMs: 1, completedAtMs: 2 } }) });
    seed(PRINTER, PRINTER_TYPE, SHIP, inventory.ITEM_FLAGS.CARGO_HOLD);
    seed(CARGO, 98212, ASSEMBLY, 0, { singleton: 0, quantity: 17 });
    success(database.flushAllSync());
    inventory.resetInventoryStoreForTests();
    success(space.spawnDynamicInventoryEntity(SYSTEM, ASSEMBLY, { broadcast: false }));
  }

  const notifications: string[] = [];
  const session = { characterID: OWNER, charid: OWNER, accountID: OWNER, clientID: OWNER,
    shipID: SHIP, shipid: SHIP, solarsystemid: SYSTEM, solarsystemid2: SYSTEM,
    compatibilityProfile: "frontier", socket: { destroyed: false },
    sendNotification(name: string) { notifications.push(name); return true; }, sendSessionChange() { return true; } };
  assert.ok(space.attachSession(session, inventory.findItemById(SHIP), {
    broadcast: false, initialStateSent: true, initialBallparkVisualsSent: true,
    initialBallparkClockSynced: true, beyonceBound: true, emitSimClockRebase: false,
    spawnAsteroidBeltRats: false, reconcileUniverseSites: false,
  }));
  sessions.register(session);
  const scene = space.scenes.get(SYSTEM);
  const root = () => inventory.findItemById(ASSEMBLY);
  const call = async (serviceName: string, method: string, args: readonly unknown[]) =>
    unwrapMarshalValue(await services.lookup(serviceName).callMethod(method, [ASSEMBLY, ...args], session));
  const move = ({ method, args }: (typeof OPERATIONS)[number]) => call("smartAssemblyService", method, args);

  if (revision === 0) {
    const snapshot = await call("creation", "get_creation", []);
    const zero = { x: 0, y: 0, z: 0 };
    const change = { op: "add", itemID: PRINTER, typeID: PRINTER_TYPE, partID: 0, position: zero, rotation: zero };
    assert.deepEqual(await call("creation", "commit_management_draft", [[change], snapshot.revision, snapshot.relocation_revision]), []);
    await call("creation", "activate_ability", [PRINTER, "online"]);
    success(await call("creation", "set_local_assembly_fitting_power", [true]));
  }

  const before = await call("smartAssemblyService", "get_assembly_relocation", []);
  const expectedPosition = revision < 2 ? SOURCE : DESTINATION;
  const expectedRotation = revision < 2 ? [0, 0, 0] : [90, 0, 0];
  assert.deepEqual([before.itemID, before.phase, before.revision, before.position, before.rotation],
    [ASSEMBLY, PHASE[revision], revision, expectedPosition, expectedRotation]);
  const beforeScene = scene.getSmartAssemblyScenePose(ASSEMBLY);
  assert.deepEqual([beforeScene.phase, beforeScene.revision, beforeScene.position],
    [PHASE[revision], revision, expectedPosition]);
  if (revision > 0) {
    const accepted = await move(OPERATIONS[revision - 1]);
    assert.deepEqual(accepted, { ...before, replayed: true });
  }
  const fittingFlag = inventory.ITEM_FLAGS.CREATION_FITTING;
  const children = inventory.listContainerItems(null, ASSEMBLY, fittingFlag);
  assert.deepEqual(children.map(row => [row.itemID, row.ownerID, row.flagID, row.moduleState.online]),
    [[PRINTER, OWNER, fittingFlag, true]]);
  assert.deepEqual(inventory.listContainerItems(null, ASSEMBLY, 0).map(row => [row.itemID, row.ownerID, row.stacksize]),
    [[CARGO, OWNER, 17]]);
  assert.equal([...scene.dynamicEntities.values()].filter(entry => entry.itemID === ASSEMBLY).length, 1);
  const fitting = JSON.parse(root().customInfo).evejsFrontierAssemblyFitting;
  assert.equal(fitting.revision, 1);
  if (revision > 0) assert.deepEqual(fitting, payload);

  if (revision < OPERATIONS.length) {
    // Throw after SQLite commits and before projection or the RPC response.
    // The parent then kills this process without letting shutdown flush.
    const realUpdate = inventory.updateInventoryItem;
    const lostResponse = new Error("interrupted after committing the assembly row");
    inventory.updateInventoryItem = (itemID, update, options) => {
      const result = realUpdate(itemID, update, options);
      if (itemID === ASSEMBLY && options?.durable && result.success) throw lostResponse;
      return result;
    };
    notifications.length = 0;
    try {
      await assert.rejects(move(OPERATIONS[revision]), error => error === lostResponse);
    } finally {
      inventory.updateInventoryItem = realUpdate;
    }
    assert.equal(getAssemblyRelocationState(root()).revision, revision + 1);
    assert.deepEqual(scene.getSmartAssemblyScenePose(ASSEMBLY), beforeScene);
    assert.ok(!notifications.includes("OnSmartAssemblyRelocationChanged"));
  } else {
    const restored = await call("creation", "get_creation", []);
    assert.deepEqual([restored.revision, restored.relocation_revision, restored.module_online[PRINTER]], [1, 3, true]);
    assert.equal(deployment.readConstructionState(root()).assemblyStatus, deployment.ASSEMBLY_STATUS_ONLINE);
  }
  return fitting;
}

if (require.main === module) {
  const otherBuild = process.env.EVEJS_CLIENT_BUILD && process.env.EVEJS_CLIENT_BUILD !== "3712181";
  test("a hard restart recovers every committed local relocation without replaying the write", {
    timeout: 360_000, skip: otherBuild ? "Requires build 3712181 runtime and static data" : false,
  }, async () => {
    const processIDs = new Set<number>();
    let fitting: unknown;
    for (let revision = 0; revision <= OPERATIONS.length; revision += 1) {
      const boot = await runSmartAssemblyServerWorker(__filename, String(revision), fitting, { interrupt: revision < OPERATIONS.length });
      assert.ok(!processIDs.has(boot.pid), "each phase should load from a distinct server process");
      processIDs.add(boot.pid);
      fitting = boot.data;
    }
  });
}
