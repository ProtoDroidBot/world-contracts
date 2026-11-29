import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const database = require("../src/gameStore");
const { createTableRepository } = require("../src/gameStore/tableRepository");
const inventory = require("../src/services/inventory/itemStore");
const deployment = require("../src/services/frontier/deploymentRuntime");
const { CREATION_FITTING_FLAG_ID } = require("../src/services/frontier/creationRuntime");
const { MAX_ACCOUNT_ROLE } = require("../src/services/account/accountRoleProfiles");
const space = require("../src/space/runtime");

const SYSTEM_ID = 30000001;
const MINI_PRINTER = 87119;
const EMERGENCY_PRINTER = 95302;

function fixture(index: number, moduleCustomInfo = {}) {
  const characterID = 140971600 + index;
  const assemblyID = 299971600 + index * 10;
  const moduleID = assemblyID + 1;
  const materialID = assemblyID + 2;
  const position = { x: 1200, y: 0, z: 0 };
  const session = { characterID, solarsystemid2: SYSTEM_ID, accountRole: MAX_ACCOUNT_ROLE,
    sendNotification() {} };
  const stock = createTableRepository("service:inventory", { strict: true });
  const characters = createTableRepository("service:character", { strict: true });
  assert.equal(stock.ensureTable("items"), true);
  assert.equal(characters.ensureTable("characters"), true);
  assert.equal(characters.write("characters", `/${characterID}`, {
    characterID, accountId: characterID, solarSystemID: SYSTEM_ID,
  }).success, true);

  function seed(itemID, typeID, locationID, flagID, options = {}) {
    const item = inventory.buildInventoryItem({
      itemID, typeID, ownerID: characterID, locationID, flagID, singleton: 1, ...options,
    });
    assert.equal(stock.write("items", `/${itemID}`, item).success, true);
  }

  seed(assemblyID, MINI_PRINTER, SYSTEM_ID, 0, {
    spaceState: { position, systemID: SYSTEM_ID },
    customInfo: JSON.stringify({
      evejsFrontierConstruction: {
        assemblyStatus: deployment.ASSEMBLY_STATUS_OFFLINE,
        assemblyTypeID: MINI_PRINTER, completedAtMs: 1,
        ownerID: characterID, solarSystemID: SYSTEM_ID,
      },
      evejsFrontierAssemblyFitting: {
        version: 1, templateTypeID: MINI_PRINTER, revision: 3,
        modules: [{ itemID: moduleID, typeID: EMERGENCY_PRINTER }],
        interiorPlacements: [{ itemID: moduleID, partID: 0, x: -3, y: 0, z: 0, rotation: { x: 0, y: 0, z: 0 } }],
        hardpoints: [],
      },
    }),
  });
  seed(moduleID, EMERGENCY_PRINTER, assemblyID, CREATION_FITTING_FLAG_ID, {
    customInfo: JSON.stringify(moduleCustomInfo),
  });
  seed(materialID, 98212, moduleID, 0, { singleton: 0, quantity: 4, stacksize: 4 });
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();
  return { session, assemblyID, moduleID, materialID };
}

test("dismantling a Mini Printer recovers its fitted singleton and keeps nested cargo with it", t => {
  const { session, assemblyID, moduleID, materialID } = fixture(1);
  t.mock.method(space, "removeDynamicEntity", () => ({ success: true }));
  t.mock.method(space, "spawnDynamicInventoryEntity", () => ({ success: true }));

  const entity = { creationLayoutRevision: 99 };
  deployment.hydrateConstructionEntityFromInventoryItem(entity, inventory.findItemById(assemblyID));
  assert.equal(entity.creationLayoutRevision, 3);
  assert.equal(deployment.adminRemoveAssembly(session, assemblyID).errorMsg, "ASSEMBLY_NOT_EMPTY");

  const result = deployment.dismantleAssembly(session, assemblyID);
  assert.equal(result.success, true, result.errorMsg);
  assert.equal(inventory.findItemById(assemblyID), null);
  const recovered = result.data.containers.flatMap(container => inventory.listContainerItems(null, container.itemID, 0));
  assert.deepEqual(recovered.filter(item => item.typeID === EMERGENCY_PRINTER).map(item => item.itemID), [moduleID]);
  assert.equal(inventory.findItemById(materialID).locationID, moduleID);
  assert.equal(inventory.findItemById(materialID).stacksize, 4);
  assert.equal(deployment.dismantleAssembly(session, assemblyID).errorMsg, "ASSEMBLY_NOT_FOUND");
});

function verifyOccupied({ session, assemblyID, moduleID, materialID }: ReturnType<typeof fixture>) {
  assert.equal(deployment.dismantleAssembly(session, assemblyID).errorMsg, "ASSEMBLY_OCCUPIED");
  assert.equal(deployment.adminRemoveAssembly(session, assemblyID).errorMsg, "ASSEMBLY_OCCUPIED");
  assert.equal(inventory.findItemById(moduleID).locationID, assemblyID);
  assert.equal(inventory.findItemById(materialID).locationID, moduleID);
}

test("active Industry on a fitted module blocks either assembly removal", () => {
  verifyOccupied(fixture(2, { evejsFrontierIndustry: { production: {
    version: 1, jobID: 24, state: "RUNNING", requestedRuns: 1, completedRuns: 0,
    runStartedAtMs: 1000, runEndAtMs: 2000, stopReason: null,
  } } }));
});

test("a fitted module's paid Digital Chemistry job blocks either removal before withdrawal", () => {
  const fitted = fixture(3);
  const repo = createTableRepository("service:frontier-economy", { strict: true });
  assert.equal(repo.ensureTable("digitalChemistryState"), true);
  const row = repo.write("digitalChemistryState", `/3712181:facility:${fitted.moduleID}`, {
    recipe_job_id: 25, facility_id: fitted.moduleID, character_id: fitted.session.characterID,
    location_id: fitted.assemblyID, state: 3,
  });
  assert.equal(row.success, true, row.errorMsg);
  verifyOccupied(fitted);
});
