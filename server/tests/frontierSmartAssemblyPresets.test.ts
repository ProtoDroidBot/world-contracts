import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const db = require("../src/gameStore");
const sqliteStore = require("../src/gameStore/sqliteStore");
const inventory = require("../src/services/inventory/itemStore");
const CreationService = require("../src/services/frontier/creationService");
const {
  createCreationPreset, getCreationPreset, listCreationPresets, SMART_ASSEMBLY_PRESET_SCOPE,
} = require("../src/services/frontier/creationPresetStore");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const { registerSuiAssemblyStateRunner } = require("../src/services/frontier/suiAssemblyState");
const space = require("../src/space/runtime");

// The pre-mesh Mini Printer saved the LF-normalized SHA-256 of the whole catalog.
const LEGACY_MINI_PRINTER_FINGERPRINT = "2e647f4d6c0538360ea9d9d22f681fde30e6f22d1487b5fc74b17bbe2d8d1cca";

test("assembly presets are scoped, persistent and apply once through the atomic fitting path", async t => {
  const ownerID = 140971827, systemID = 30000004, shipID = 299971827;
  const firstAssemblyID = shipID + 1, secondAssemblyID = shipID + 2, sourceID = shipID + 3;
  const CARGO = inventory.ITEM_FLAGS.CARGO_HOLD;
  const rotation = { x: 0, y: 0, z: 0 };
  const transform = { position: { x: 200, y: 0, z: 0 }, systemID, mode: "STOP" };
  const assemblyInfo = { evejsFrontierConstruction: { assemblyStatus: 1, assemblyTypeID: 87119, ownerID, solarSystemID: systemID },
    evejsSuiAssembly: { objectID: "fixture-chain-identity" } };

  db.ensureTable("items");
  db.ensureTable("characters");
  assert.equal(db.write("characters", `/${ownerID}`, { characterID: ownerID, accountId: ownerID, shipID }).success, true);
  const seed = (itemID, typeID, locationID, flagID, extra = {}) => {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID, singleton: 1, ...extra });
    assert.equal(db.write("items", `/${itemID}`, item).success, true);
  };
  seed(shipID, 97520, systemID, 0, { spaceState: { ...transform, position: { x: 0, y: 0, z: 0 } } });
  for (const assemblyID of [firstAssemblyID, secondAssemblyID]) {
    seed(assemblyID, 87119, systemID, 0, { spaceState: transform, customInfo: JSON.stringify(assemblyInfo) });
  }
  seed(sourceID, 95302, shipID, CARGO, { singleton: 0, quantity: 2 });
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const notifications = [];
  const session = { characterID: ownerID, shipid: shipID, solarsystemid2: systemID, _space: { systemID, shipID },
    sendNotification(name, route, args) { notifications.push({ name, route, args }); } };
  t.mock.method(space, "getEntity", (_session, id) => id === shipID
    ? { itemID: shipID, kind: "ship", systemID, position: { x: 0, y: 0, z: 0 } }
    : [firstAssemblyID, secondAssemblyID].includes(id) ? { itemID: id, kind: "deployable", systemID, position: transform.position } : null);
  t.mock.method(space, "getSceneForSession", () => ({ getCommandTimeEntitySurfaceDistance: () => 200 }));

  const service = new CreationService();
  const call = async (method, args, actor = session) => unwrapMarshalValue(await service[`Handle_${method}`](args, actor));
  const reason = result => result.diagnostics[0]?.params.reason;
  const assemblyScope = { scope: SMART_ASSEMBLY_PRESET_SCOPE, creationTypeID: 87119 };
  const legacyShip = createCreationPreset(ownerID, {
    name: "Legacy ship", creationTypeID: 97520, composition: { interiorModules: [], hardpoints: [] },
  }).data;
  const placement = { partID: 0, position: { x: -3, y: 2, z: 0 }, rotation };
  assert.deepEqual(await call("commit_management_draft", [firstAssemblyID,
    [{ op: "add", itemID: sourceID, typeID: 95302, ...placement }], 0]), []);
  const saved = await call("save_assembly_preset", [firstAssemblyID, "Printer fit", "Built on the first printer"]);
  assert.equal(saved.success, true);
  assert.deepEqual(saved.data.summary, { moduleCount: 1, cellCount: 9, sdeCompatible: true, schemaCompatible: true });
  const presetID = saved.data.presetID;
  const presetPath = `/owners/${ownerID}/presets/${presetID}`;
  const savedRecord = getCreationPreset(ownerID, presetID, assemblyScope);
  assert.equal(db.write("creationPresets", presetPath, {
    ...savedRecord, sdeFingerprint: LEGACY_MINI_PRINTER_FINGERPRINT,
  }).success, true);
  const empty = await call("save_assembly_preset", [secondAssemblyID, "Empty printer"]);
  const emptyID = empty.data.presetID;

  assert.deepEqual(listCreationPresets(ownerID).map(preset => preset.presetID), [legacyShip.presetID]);
  assert.equal(getCreationPreset(ownerID, presetID), null);
  assert.equal(getCreationPreset(ownerID, legacyShip.presetID, assemblyScope), null);
  assert.equal(reason(await call("delete_assembly_preset", [firstAssemblyID, legacyShip.presetID])), "PRESET_NOT_FOUND");
  assert.equal(reason(await call("list_assembly_presets", [firstAssemblyID], { ...session, characterID: ownerID + 1 })),
    "ASSEMBLY_ACCESS_DENIED");
  assert.equal(db.flushTablesSync(["creationPresets"]).success, true);
  db._closeSqliteForTests();
  sqliteStore.init(db._sqliteDbPath);
  const diskPreset = sqliteStore.loadTableObject("creationPresets").owners[String(ownerID)].presets[presetID];
  assert.equal(diskPreset.sdeFingerprint, LEGACY_MINI_PRINTER_FINGERPRINT);
  assert.deepEqual(diskPreset.composition, saved.data.composition);
  const listed = await call("list_assembly_presets", [secondAssemblyID]);
  assert.deepEqual(new Set(listed.data.presets.map(preset => preset.presetID)), new Set([presetID, emptyID]));
  assert.equal(listed.data.presets.find(preset => preset.presetID === presetID).summary.sdeCompatible, true);
  assert.deepEqual(getCreationPreset(ownerID, presetID, assemblyScope).composition, {
    interiorModules: [{ nodeID: "m1", typeID: 95302, partID: 0, x: -3, y: 2, z: 0,
      rotationX: 0, rotationY: 0, rotationZ: 0 }], hardpoints: [],
  });

  const cargo = () => inventory.listContainerItems(ownerID, shipID, CARGO).find(item => item.typeID === 95302);
  const preview = async () => call("preview_assembly_preset", [secondAssemblyID, presetID]);
  const apply = async token => call("apply_assembly_preset", [secondAssemblyID, presetID, token]);
  const persisted = getCreationPreset(ownerID, presetID, assemblyScope);
  assert.equal(db.write("creationPresets", presetPath, { ...persisted, sdeFingerprint: "0".repeat(64) }).success, true);
  assert.equal(reason(await preview()), "PRESET_SDE_STALE");
  assert.equal(db.write("creationPresets", presetPath, persisted).success, true);
  const firstPreview = await preview();
  assert.equal(firstPreview.success, true);
  assert.deepEqual(firstPreview.data.additions, [{ typeID: 95302, quantity: 1 }]);
  assert.deepEqual(firstPreview.data.moduleChanges.map(change =>
    [change.action, change.sourceItemID, unwrapMarshalValue(change.after.position)]),
    [["added", cargo().itemID, placement.position]]);
  assert.equal(reason(await call("apply_assembly_preset", [firstAssemblyID, presetID, firstPreview.data.previewToken])),
    "PRESET_PREVIEW_TOKEN_INVALID");

  const renamed = await call("rename_assembly_preset", [secondAssemblyID, presetID, "Renamed printer fit"]);
  assert.equal(renamed.data.revision, 2);
  assert.equal(renamed.data.description, saved.data.description);
  assert.equal(reason(await apply(firstPreview.data.previewToken)), "PRESET_REVISION_CHANGED");

  const waiting = await preview();
  const candidateID = cargo().itemID;
  const detachedLocationID = shipID + 50;
  const unregister = registerSuiAssemblyStateRunner(async (_assemblyID, operation) => {
    assert.equal(inventory.moveItemToLocation(candidateID, detachedLocationID, CARGO).success, true);
    return operation();
  });
  try {
    assert.equal(reason(await apply(waiting.data.previewToken)), "PRESET_PREVIEW_STALE");
  } finally {
    unregister();
  }
  const missing = await preview();
  assert.equal(reason(missing), "PRESET_COMPONENTS_MISSING");
  assert.deepEqual(missing.data.missing, [{ typeID: 95302, quantity: 1 }]);
  assert.equal(missing.data.previewToken, undefined);
  assert.equal(inventory.moveItemToLocation(candidateID, shipID, CARGO).success, true);

  const finalPreview = await preview();
  const applied = await apply(finalPreview.data.previewToken);
  assert.equal(applied.success, true);
  assert.equal(applied.data.revision, 1);
  assert.equal(inventory.findItemById(candidateID).locationID, secondAssemblyID);
  assert.equal(inventory.findItemById(candidateID).flagID, inventory.ITEM_FLAGS.CREATION_FITTING);
  const appliedSnapshot = await call("get_creation", [secondAssemblyID]);
  assert.equal(appliedSnapshot.interior_placements[candidateID].part_id, placement.partID);
  assert.deepEqual(appliedSnapshot.interior_placements[candidateID].position, placement.position);
  assert.equal(reason(await apply(finalPreview.data.previewToken)), "PRESET_PREVIEW_TOKEN_INVALID");
  assert.deepEqual(inventory.findItemById(secondAssemblyID).spaceState.position, transform.position);
  assert.deepEqual(JSON.parse(inventory.findItemById(secondAssemblyID).customInfo).evejsSuiAssembly,
    assemblyInfo.evejsSuiAssembly);
  assert.equal(notifications.filter(notice => notice.name === "OnSmartAssemblyFittingChanged" &&
    notice.args[0] === secondAssemblyID).length, 1);

  const unchangedPreview = await preview();
  assert.deepEqual(unchangedPreview.data.moduleChanges, []);
  assert.deepEqual(await call("commit_management_draft", [secondAssemblyID,
    [{ op: "move", itemID: candidateID, ...placement, position: { x: 0, y: 0, z: 0 } }], 1]), []);
  assert.equal(reason(await apply(unchangedPreview.data.previewToken)), "PRESET_PREVIEW_STALE");
  const restore = await preview();
  assert.deepEqual(restore.data.moduleChanges.map(change => [change.action, change.fields]), [["modified", ["position"]]]);
  assert.equal((await apply(restore.data.previewToken)).success, true);

  const storage = require("../src/services/frontier/smartStorageUnitRuntime");
  const capacity = t.mock.method(storage, "getShipCargoCapacity", () => 0);
  assert.equal(reason(await call("preview_assembly_preset", [secondAssemblyID, emptyID])), "CARGO_FULL");
  capacity.mock.restore();
  const removal = await call("preview_assembly_preset", [secondAssemblyID, emptyID]);
  assert.deepEqual(removal.data.removals, [{ typeID: 95302, quantity: 1 }]);
  assert.equal((await call("apply_assembly_preset", [secondAssemblyID, emptyID, removal.data.previewToken])).success, true);
  assert.equal(inventory.findItemById(candidateID).locationID, shipID);
  assert.equal((await call("delete_assembly_preset", [secondAssemblyID, emptyID])).success, true);
  assert.equal(reason(await call("preview_assembly_preset", [secondAssemblyID, emptyID])), "PRESET_NOT_FOUND");
});
