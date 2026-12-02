import assert from "node:assert/strict";
import test from "node:test";
import {
  CONSTRUCTION_MATERIAL_TYPE_ID,
  installMiniStorageFixture,
  MINI_STORAGE_TYPE_ID as TYPE,
} from "./helpers/miniStorageFixture";

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";
const database = require("../src/gameStore");
const sqliteStore = require("../src/gameStore/sqliteStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const { createReleasedAssemblyRetirementRunner, reconcileSuiAssemblies } = require("../src/services/frontier/suiAssemblySync");
const { getDestroyedReleasedAssembly } = require("../src/services/frontier/smartAssemblyRetirementStore");
const { ASSEMBLY_RELOCATION_KEY } = require("../src/services/frontier/smartAssemblyRelocationState");
const Database = require("better-sqlite3");

const SYSTEM = 30_000_004;
const OWNER = 140_972_555;
const ROOT = 299_972_555;
const MODULE = ROOT + 1;
const CARGO = ROOT + 2;
const POSITION = { x: 20_000, y: 210_000_000_000, z: 310_000_000_000 };
const DEPLOYMENT = "retirement fixture World deployment";
const PACKAGE = "0x55";
const TABLE = "smartAssemblyRetirements";

test("combat destruction commits with its retirement receipt and retries preserve chain custody", async t => {
  installMiniStorageFixture(t);
  const previousScene = space.scenes.get(SYSTEM);
  function seed(itemID, typeID, locationID, flagID, extra = {}) {
    const row = inventory.buildInventoryItem({ itemID, typeID, ownerID: OWNER, locationID, flagID, singleton: 1, ...extra });
    assert.equal(database.write("items", `/${itemID}`, row).success, true);
  }
  seed(ROOT, TYPE, SYSTEM, 0, { spaceState: { systemID: SYSTEM, position: POSITION },
    customInfo: JSON.stringify({
      evejsFrontierConstruction: { assemblyStatus: 1, assemblyTypeID: TYPE, ownerID: OWNER, solarSystemID: SYSTEM,
        constructionCost: { [CONSTRUCTION_MATERIAL_TYPE_ID]: 30 } },
      [ASSEMBLY_RELOCATION_KEY]: { phase: "unanchored", revision: 3, chainRevision: 1, chainDeploymentKey: DEPLOYMENT },
    }) });
  seed(MODULE, 95302, ROOT, inventory.ITEM_FLAGS.CREATION_FITTING);
  seed(CARGO, CONSTRUCTION_MATERIAL_TYPE_ID, MODULE, 0, { singleton: 0, quantity: 17 });
  assert.equal(database.flushAllSync().success, true);
  inventory.resetInventoryStoreForTests();
  const scene = new space._testing.SolarSystemScene(SYSTEM);
  space.scenes.set(SYSTEM, scene);
  const sqlite = new Database(database._sqliteDbPath, { readonly: true });
  const saved = (table, itemID) => sqlite.prepare(`SELECT json FROM ${table} WHERE key = ?`).get(String(itemID))?.json;
  t.after(() => {
    sqlite.close();
    if (previousScene) space.scenes.set(SYSTEM, previousScene);
    else space.scenes.delete(SYSTEM);
    for (const ID of [ROOT, MODULE, CARGO]) database.remove("items", `/${ID}`);
    database.remove(TABLE, `/${ROOT}`);
    assert.equal(database.flushAllSync().success, true);
    inventory.resetInventoryStoreForTests();
  });

  assert.equal(scene.getEntityByID(ROOT)?.kind, "deployable");
  const failDisk = t.mock.method(sqliteStore, "applyAtomicChanges", () => { throw new Error("injected disk failure"); });
  try {
    assert.equal(scene.destroyInventoryBackedDynamicEntity(ROOT, { broadcast: false }).success, false);
  } finally { failDisk.mock.restore(); }
  assert.ok(scene.getEntityByID(ROOT));
  assert.deepEqual([ROOT, MODULE, CARGO].map(id => Boolean(saved("items", id))), [true, true, true]);
  assert.equal(saved(TABLE, ROOT), undefined);

  assert.equal(scene.destroyInventoryBackedDynamicEntity(ROOT, { broadcast: false }).success, true);
  assert.equal(scene.getEntityByID(ROOT), null);
  assert.deepEqual([ROOT, MODULE, CARGO].map(id => saved("items", id)), [undefined, undefined, undefined]);
  const persistedReceipt = JSON.parse(saved(TABLE, ROOT));
  assert.deepEqual([persistedReceipt.itemID, persistedReceipt.ownerID, persistedReceipt.typeID, persistedReceipt.solarSystemID,
    persistedReceipt.relocationRevision, persistedReceipt.chainRevision, persistedReceipt.deploymentKey],
  [ROOT, OWNER, TYPE, SYSTEM, 3, 1, DEPLOYMENT]);

  const tracked = { itemId: String(ROOT), ownerId: OWNER, typeId: TYPE, solarSystemId: SYSTEM, kind: "storage_unit" };
  let custodyClear = false;
  let deploymentKey = "changed World deployment";
  let awaitingRecovery = false;
  let terminal = false;
  let submissions = 0;
  let inspections = 0;
  let failMirrorRemoval = true;
  let mirrorBackup: string;
  const context = {
    state: { assemblies: { [ROOT]: tracked }, relocationReleased: { [ROOT]: "release operation" } },
    assertCurrent: async () => {},
    save() {
      if (failMirrorRemoval && !this.state.assemblies[ROOT]) throw new Error("injected mirror checkpoint failure");
      mirrorBackup = JSON.stringify(this.state);
    },
    relocationRetirements: createReleasedAssemblyRetirementRunner({ packageID: PACKAGE,
      currentRelocationDeploymentKey: () => deploymentKey,
      storageSingletons: { async assertRetirementCustodyClear() {
        if (!custodyClear) throw new Error("Modular storage still contains singleton assets");
      } },
    }),
    chain: {
      async retireReleasedAssembly(assembly, revision, packageID, assertStillDestroyed) {
        inspections += 1;
        assert.deepEqual([assembly, revision, packageID], [tracked, 1, PACKAGE]);
        assertStillDestroyed();
        if (!terminal) {
          submissions += 1;
          terminal = true;
          awaitingRecovery = true;
          throw new Error("lost chain response after the retirement committed");
        }
        return "retired";
      },
      async removeAssembly() { assert.fail("released assemblies must never use ordinary retirement"); },
      async readAssembly() { assert.fail("released assemblies must never use ordinary mirroring"); },
    },
    executor: { async recover() { awaitingRecovery = false; }, hasPending: () => awaitingRecovery },
    contents: { async syncGateLinks(assemblies) { assert.deepEqual(assemblies, []); } },
  };
  const run = () => reconcileSuiAssemblies({ assemblies: [], errors: [] }, context, new Set());
  await assert.rejects(run(), /does not match the tracked World/);
  deploymentKey = DEPLOYMENT;
  await assert.rejects(run(), /contains singleton assets/);
  assert.equal(submissions, 0);
  assert.equal(inspections, 0);
  assert.equal(getDestroyedReleasedAssembly(ROOT).outcome, undefined);
  await assert.rejects((async () => { custodyClear = true; await run(); })(), /lost chain response/);
  assert.equal(context.state.relocationReleased[ROOT], "release operation");
  assert.equal(getDestroyedReleasedAssembly(ROOT).outcome, undefined);

  context.state = JSON.parse(mirrorBackup);
  await assert.rejects(run(), /injected mirror checkpoint failure/);
  assert.equal(getDestroyedReleasedAssembly(ROOT).outcome, "retired");
  assert.equal(JSON.parse(saved(TABLE, ROOT)).outcome, "retired");
  assert.ok(context.state.assemblies[ROOT]);
  failMirrorRemoval = false;
  context.state = JSON.parse(mirrorBackup);
  await run();
  await run();
  assert.deepEqual([submissions, inspections], [1, 2]);
  assert.equal(context.state.assemblies[ROOT], undefined);
  assert.equal(context.state.relocationReleased[ROOT], undefined);
  assert.equal(getDestroyedReleasedAssembly(ROOT).outcome, "retired");
});
