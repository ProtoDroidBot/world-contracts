import assert from "node:assert/strict";
import test from "node:test";

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3767371";
const config = require("../src/config");
const database = require("../src/gameStore");
const sqliteStore = require("../src/gameStore/sqliteStore");
const inventory = require("../src/services/inventory/itemStore");
const deployment = require("../src/services/frontier/deploymentRuntime");
const space = require("../src/space/runtime");
const Database = require("better-sqlite3");
const { ASSEMBLY_RELOCATION_KEY } = require("../src/services/frontier/smartAssemblyRelocationState");
const { listPersonalAssemblyDestructions } = require("../src/services/frontier/smartAssemblyMapDestructionStore");

const TABLE = "smartAssemblyMapDestructions";
const SYSTEM = 30_000_004;
const OWNER = 140_972_670;
const FIRST_ITEM = 299_972_670;
const STORAGE = 88_082;
const CURRENT = { x: 20_000, y: 210_000_000_000, z: 310_000_000_000 };
const LAST_ANCHOR = { x: 10_000, y: 210_000_000_000, z: 310_000_000_000 };

function fixture(t) {
  const ids: number[] = [];
  t.after(() => {
    for (const id of ids) database.remove("items", `/${id}`);
    database.remove(TABLE, `/${OWNER}`);
    assert.equal(database.flushAllSync().success, true);
    inventory.resetInventoryStoreForTests();
  });
  return (itemID: number, relocation?: Record<string, any>, status = deployment.ASSEMBLY_STATUS_OFFLINE) => {
    ids.push(itemID);
    const item = inventory.buildInventoryItem({
      itemID, typeID: STORAGE, ownerID: OWNER, locationID: SYSTEM, flagID: 0, singleton: 1,
      itemName: "Fixture storage", spaceState: { systemID: SYSTEM, position: CURRENT, mode: "STOP" },
      customInfo: JSON.stringify({
        [deployment.CONSTRUCTION_INFO_KEY]: {
          assemblyStatus: status, assemblyTypeID: STORAGE, ownerID: OWNER, solarSystemID: SYSTEM,
        },
        ...(relocation ? { [ASSEMBLY_RELOCATION_KEY]: relocation } : {}),
      }),
    });
    assert.equal(database.write("items", `/${itemID}`, item).success, true);
    inventory.resetInventoryStoreForTests();
  };
}

test("combat destruction commits its personal map record before removing the scene entity", t => {
  const seed = fixture(t);
  seed(FIRST_ITEM, { phase: "unanchored", revision: 1, lastAnchoredPosition: LAST_ANCHOR });
  const previousScene = space.scenes.get(SYSTEM);
  const scene = new space._testing.SolarSystemScene(SYSTEM);
  space.scenes.set(SYSTEM, scene);
  const sqlite = new Database(database._sqliteDbPath, { readonly: true });
  t.after(() => {
    sqlite.close();
    if (previousScene) space.scenes.set(SYSTEM, previousScene);
    else space.scenes.delete(SYSTEM);
  });
  const readDiskReceipt = () => sqlite.prepare(`SELECT json FROM ${TABLE} WHERE key = ?`).get(String(OWNER));
  const failDisk = t.mock.method(sqliteStore, "applyAtomicChanges", () => { throw new Error("injected disk failure"); });
  try {
    assert.equal(scene.destroyInventoryBackedDynamicEntity(FIRST_ITEM, { broadcast: false }).success, false);
    assert.ok(scene.getEntityByID(FIRST_ITEM));
    assert.ok(inventory.findItemById(FIRST_ITEM));
    assert.equal(readDiskReceipt(), undefined);
  } finally {
    failDisk.mock.restore();
  }

  assert.equal(scene.destroyInventoryBackedDynamicEntity(FIRST_ITEM, { broadcast: false }).success, true);
  assert.equal(scene.getEntityByID(FIRST_ITEM), null);
  assert.equal(inventory.findItemById(FIRST_ITEM), null);
  const now = Date.now();
  const ownerRows = listPersonalAssemblyDestructions(OWNER, SYSTEM, now);
  assert.deepEqual(ownerRows.map(({ itemID, name, position }) => [itemID, name, position]), [
    [FIRST_ITEM, "Fixture storage", LAST_ANCHOR],
  ]);
  assert.deepEqual(JSON.parse(readDiskReceipt().json), ownerRows);
  assert.deepEqual(listPersonalAssemblyDestructions(OWNER + 1, SYSTEM, now), []);
  assert.deepEqual(listPersonalAssemblyDestructions(OWNER, SYSTEM + 1, now), []);
  assert.deepEqual(listPersonalAssemblyDestructions(OWNER, SYSTEM, now + 7 * 24 * 60 * 60 * 1000), []);
});

test("only completed assembly losses create map rows, and both staged builds are supported", t => {
  const seed = fixture(t);
  const [anchored, unanchored, ordinary, unfinished] = [FIRST_ITEM, FIRST_ITEM + 1, FIRST_ITEM + 2, FIRST_ITEM + 3];
  seed(anchored);
  seed(unanchored, { phase: "unanchored", revision: 1 });
  seed(ordinary);
  seed(unfinished, undefined, deployment.ASSEMBLY_STATUS_UNDER_CONSTRUCTION);
  t.mock.property(config, "clientBuild", 3712181);
  assert.equal(inventory.removeInventoryItem(anchored, { destroyAssemblyContents: true }).success, true);
  assert.equal(inventory.removeInventoryItem(unanchored, { destroyAssemblyContents: true }).success, true);
  assert.equal(inventory.removeInventoryItem(ordinary).success, true);
  assert.equal(inventory.removeInventoryItem(unfinished, { destroyAssemblyContents: true }).success, true);
  assert.deepEqual(listPersonalAssemblyDestructions(OWNER, SYSTEM, Date.now())
    .map(({ itemID, position }) => [itemID, position]), [[unanchored, undefined], [anchored, CURRENT]]);
});
