import assert = require("node:assert/strict");
import { spawnSync } from "node:child_process";
import test = require("node:test");

// Run against the generated 3712181 catalog using the isolated game-store runner.
process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const Database = require("better-sqlite3");
const config = require("../src/config");
const database = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const sessions = require("../src/services/chat/sessionRegistry");
const deployment = require("../src/services/frontier/deploymentRuntime");
const relocation = require("../src/services/frontier/smartAssemblyRelocationRuntime");
const { getAssemblyRelocationState } = require("../src/services/frontier/smartAssemblyRelocationState");
const publication = require("../src/services/frontier/structurePublicationRuntime");
const fieldStorage = require("../src/services/frontier/fieldStorageInventoryRuntime");
const berthing = require("../src/services/frontier/berthingRuntime");
const space = require("../src/space/runtime");
const CreationService = require("../src/services/frontier/creationService");
const SmartAssemblyService = require("../src/services/frontier/smartAssemblyService");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const { CREATION_FITTING_FLAG_ID } = require("../src/services/frontier/creationRuntime");

const SYSTEM = 30_000_004;
const FIELD_STORAGE = 87_566;
const REFUGE = 87_160;
const MINI_STORAGE = 88_082;
const STORAGE = 88_083;
const ZERO_ROTATION = [0, 0, 0];
const MOVE_ROTATION = [Math.PI / 2, 0, 0];
const point = (x: number, yOffset = 0) => ({ x, y: 200_000_000_000 + yOffset, z: 300_000_000_000 });
const SOURCE = point(10_000);
const DESTINATION = point(11_500);

function success(result) {
  assert.equal(result.success, true, result.errorMsg);
  return result.data;
}

function ballUpdatesFor(notices, characterID) {
  const payloads: any[] = [];
  function collect(value) {
    if (!value || typeof value !== "object" || Buffer.isBuffer(value)) return;
    if (Array.isArray(value) && typeof value[0] === "number" && typeof value[1]?.[0] === "string") {
      payloads.push(value[1]);
      return;
    }
    for (const child of Object.values(value)) collect(child);
  }
  for (const notice of notices) {
    if (notice.characterID === characterID && notice.name === "DoDestinyUpdate") collect(notice.args[1]);
  }
  return payloads;
}

function relocationNoticesFor(notices, characterID) {
  return notices.filter(notice => notice.characterID === characterID && notice.name === "OnSmartAssemblyRelocationChanged")
    .map(notice => notice.args);
}

function fixture(t: test.TestContext, typeID: number, index: number, { fitThroughRpc = false, registerPilots = false } = {}) {
  const ownerID = 140_972_100 + index * 2;
  const observerID = ownerID + 1;
  const shipID = 299_972_100 + index * 10;
  const observerShipID = shipID + 1;
  const assemblyID = shipID + 2;
  const moduleID = shipID + 3;
  const contentsID = shipID + 4;
  const nestedContentsID = shipID + 5;
  const blockerID = shipID + 6;
  const previousScene = space.scenes.get(SYSTEM);
  const previousProfile = [config.clientBuild, config.clientCompatibilityProfile];
  config.clientBuild = 3712181;
  config.clientCompatibilityProfile = "frontier";
  const notices: any[] = [];
  const construction = {
    assemblyStatus: deployment.ASSEMBLY_STATUS_ONLINE,
    assemblyTypeID: typeID,
    ownerID,
    solarSystemID: SYSTEM,
    createdAtMs: 1,
    completedAtMs: 2,
    constructionCost: { 98212: 30 },
  };
  const fitting = {
    version: 1, templateTypeID: typeID, revision: 6,
    modules: [{ itemID: moduleID, typeID: 95302 }],
    interiorPlacements: [{ itemID: moduleID, partID: 0, x: 0, y: 0, z: 0, rotation: { x: 0, y: 0, z: 0 } }],
    hardpoints: [],
  };
  const customInfo = {
    evejsFrontierConstruction: construction,
    ...(!fitThroughRpc ? { evejsFrontierAssemblyFitting: fitting } : {}),
    evejsFrontierLocationPublication: { published: true, ownerID, typeID, systemID: SYSTEM,
      position: Object.values(SOURCE), updatedAtMs: 3 },
    unrelated: { preserve: true },
  };
  database.ensureTable("characters");
  database.ensureTable("items");
  function seed(itemID, itemType, itemOwner, locationID, flagID, options = {}) {
    const item = inventory.buildInventoryItem({
      itemID, typeID: itemType, ownerID: itemOwner, locationID, flagID, singleton: 1, ...options,
    });
    assert.equal(database.write("items", `/${itemID}`, item).success, true);
  }
  function seedPilot(characterID: number, currentShipID: number, position) {
    assert.equal(database.write("characters", `/${characterID}`, {
      characterID, accountId: characterID, characterName: "Relocation pilot",
      shipID: currentShipID, solarSystemID: SYSTEM, stationID: null,
    }).success, true);
    seed(currentShipID, 97520, characterID, SYSTEM, 0, { spaceState: { systemID: SYSTEM, position } });
  }
  seedPilot(ownerID, shipID, point(9_100));
  seedPilot(observerID, observerShipID, point(9_100, 1_450));
  seed(assemblyID, typeID, ownerID, SYSTEM, 0, {
    itemName: "Relocation fixture", dunRotation: ZERO_ROTATION,
    spaceState: { systemID: SYSTEM, position: SOURCE },
    conditionState: { damage: 13.25, armorDamage: 9.5, shieldCharge: 20 },
    customInfo: JSON.stringify(customInfo),
  });
  // Most fixtures verify preservation of an existing, stored graph.
  const moduleLocationID = fitThroughRpc ? shipID : assemblyID;
  const moduleFlagID = fitThroughRpc ? inventory.ITEM_FLAGS.CARGO_HOLD : CREATION_FITTING_FLAG_ID;
  seed(moduleID, 95302, ownerID, moduleLocationID, moduleFlagID, {
    moduleState: { online: false }, customInfo: '{"moduleMarker":1}',
  });
  seed(contentsID, 98212, ownerID, assemblyID, fieldStorage.FIELD_STORAGE_INVENTORY_FLAG, { singleton: 0, quantity: 17 });
  if (!fitThroughRpc) seed(nestedContentsID, 98212, observerID, moduleID, 0, { singleton: 0, quantity: 7 });
  assert.equal(database.flushAllSync().success, true);
  inventory.resetInventoryStoreForTests();
  success(inventory.setActiveShipForCharacter(ownerID, shipID));
  success(inventory.setActiveShipForCharacter(observerID, observerShipID));

  const ownedSession = (characterID: number, currentShipID: number) => ({
    characterID, charid: characterID, accountID: characterID, clientID: characterID,
    shipid: currentShipID, shipID: currentShipID,
    solarsystemid: SYSTEM, solarsystemid2: SYSTEM, compatibilityProfile: "frontier",
    socket: { destroyed: false },
    sendNotification(name, ...args) { notices.push({ characterID, name, args }); return true; },
    sendSessionChange() { return true; },
  });

  let scene, session, observer;
  function loadScene() {
    if (registerPilots) {
      sessions.unregister(session);
      sessions.unregister(observer);
    }
    inventory.resetInventoryStoreForTests();
    scene = new space._testing.SolarSystemScene(SYSTEM);
    const loadedScene = scene;
    t.mock.method(loadedScene, "getCurrentSimTimeMs", () => loadedScene.simTimeMs);
    space.scenes.set(SYSTEM, scene);
    session = ownedSession(ownerID, shipID);
    observer = ownedSession(observerID, observerShipID);
    function attach(pilot, activeShipID) {
      assert.ok(scene.attachSession(pilot, inventory.findItemById(activeShipID), {
        broadcast: false, initialStateSent: true, initialBallparkVisualsSent: true,
        initialBallparkClockSynced: true, beyonceBound: true, emitSimClockRebase: false,
        spawnAsteroidBeltRats: false,
      }));
      pilot._space.visibleDynamicEntityIDs.add(assemblyID);
    }
    attach(session, shipID);
    attach(observer, observerShipID);
    if (registerPilots) {
      sessions.register(session);
      sessions.register(observer);
    }
    assert.ok(scene.getEntityByID(assemblyID));
  }
  loadScene();

  const sqlite = new Database(database._sqliteDbPath, { readonly: true });
  const lookup = sqlite.prepare("SELECT json FROM items WHERE key = ?");
  t.after(() => {
    sqlite.close();
    if (registerPilots) {
      sessions.unregister(session);
      sessions.unregister(observer);
    }
    if (previousScene) space.scenes.set(SYSTEM, previousScene);
    else space.scenes.delete(SYSTEM);
    [config.clientBuild, config.clientCompatibilityProfile] = previousProfile;
    for (const itemID of [shipID, observerShipID, assemblyID, moduleID, contentsID, nestedContentsID, blockerID]) {
      if (inventory.findItemById(itemID)) success(database.remove("items", `/${itemID}`));
    }
    for (const characterID of [ownerID, observerID]) success(database.remove("characters", `/${characterID}`));
    assert.equal(database.flushAllSync().success, true);
    inventory.resetInventoryStoreForTests();
  });
  return {
    ownerID, observerID, observerShipID, assemblyID, moduleID, contentsID, nestedContentsID,
    fitting, customInfo, notices, loadScene,
    get scene() { return scene; }, get session() { return session; }, get observer() { return observer; },
    current() { return inventory.findItemById(assemblyID); },
    saved(itemID = assemblyID) { return JSON.parse(lookup.get(String(itemID)).json); },
    entity() { return scene.getEntityByID(assemblyID); },
    addBlocker(position = point(10_750)) {
      seed(blockerID, FIELD_STORAGE, ownerID, SYSTEM, 0, { spaceState: { systemID: SYSTEM, position } });
      assert.equal(database.flushAllSync().success, true);
      inventory.resetInventoryStoreForTests();
      success(space.spawnDynamicInventoryEntity(SYSTEM, blockerID, { broadcast: false }));
    },
    removeBlocker() {
      success(space.removeDynamicEntity(SYSTEM, blockerID, { broadcast: false }));
      success(inventory.removeInventoryItem(blockerID, { durable: true }));
    },
  };
}

for (const [typeID, label] of [[FIELD_STORAGE, "Field Storage"], [REFUGE, "Refuge"]] as const) {
  test(`${label} relocates the same durable assembly with its fitting graph and contents`, t => {
    const f = fixture(t, typeID, typeID === FIELD_STORAGE ? 1 : 2, { registerPilots: true });
    const previous = f.current();
    const children = [f.moduleID, f.contentsID, f.nestedContentsID];
    const previousChildren = children.map(id => f.saved(id));
    const ownerEvents = () => relocationNoticesFor(f.notices, f.ownerID);
    const event = (phase: string, revision: number) => ["clientID", [f.assemblyID, phase, revision]];
    function verify(phase, revision, position, rotation) {
      const state = success(relocation.getAssemblyRelocation(f.session, f.assemblyID));
      assert.deepEqual([state.itemID, state.phase, state.revision], [f.assemblyID, phase, revision]);
      assert.deepEqual(state.position, position);
      assert.deepEqual(state.rotation, rotation);
      const saved = f.saved();
      assert.equal(saved.itemID, previous.itemID);
      assert.equal(saved.itemName, previous.itemName);
      assert.equal(saved.ownerID, previous.ownerID);
      assert.equal(saved.typeID, previous.typeID);
      assert.equal(saved.locationID, previous.locationID);
      assert.equal(saved.flagID, previous.flagID);
      assert.deepEqual(saved.conditionState, previous.conditionState);
      assert.deepEqual(saved.spaceState.position, position);
      assert.deepEqual(saved.dunRotation, rotation);
      const customInfo = JSON.parse(saved.customInfo);
      assert.deepEqual(customInfo.evejsFrontierAssemblyFitting, f.fitting);
      assert.deepEqual(customInfo.unrelated, f.customInfo.unrelated);
      assert.deepEqual(children.map(id => f.saved(id)), previousChildren);
      assert.equal(f.entity().itemID, f.assemblyID);
      assert.deepEqual(f.entity().position, position);
      assert.equal([...f.scene.dynamicEntities.values()].filter(entity => entity.itemID === f.assemblyID).length, 1);
    }

    verify("anchored", 0, SOURCE, ZERO_ROTATION);
    assert.equal(publication.isPublished(f.current()), true);
    success(relocation.unanchorAssembly(f.session, f.assemblyID, 0));
    verify("unanchored", 1, SOURCE, ZERO_ROTATION);
    assert.deepEqual(ownerEvents(), [event("unanchored", 1)]);
    assert.equal(publication.isPublished(f.current()), false);
    assert.equal(deployment.readConstructionState(f.current()).assemblyStatus, deployment.ASSEMBLY_STATUS_OFFLINE);
    const storageAccess = { access: { authorized: true, solarSystemID: SYSTEM, inRange: true } };
    if (typeID === FIELD_STORAGE) {
      assert.ok(fieldStorage.validateFieldStorageInventory(f.ownerID, f.assemblyID, storageAccess).errorMsg);
    }

    f.loadScene();
    verify("unanchored", 1, SOURCE, ZERO_ROTATION);
    const service = new SmartAssemblyService();
    const reconnected = unwrapMarshalValue(service.Handle_get_assembly_relocation([f.assemblyID], f.session));
    assert.deepEqual([reconnected.itemID, reconnected.phase, reconnected.revision, reconnected.position],
      [f.assemblyID, "unanchored", 1, SOURCE]);
    assert.deepEqual(ownerEvents(), [event("unanchored", 1)], "scene reload needs no prior notification history");
    assert.equal(success(relocation.unanchorAssembly(f.session, f.assemblyID, 0)).replayed, true);
    assert.deepEqual(ownerEvents(), [event("unanchored", 1), event("unanchored", 1)]);
    assert.deepEqual(relocationNoticesFor(f.notices, f.observerID), []);
    const beforePreview = f.saved();
    success(relocation.previewAssemblyMove(f.session, f.assemblyID, DESTINATION, MOVE_ROTATION));
    assert.deepEqual(f.saved(), beforePreview, "preview must not persist a pose or change revision");

    f.notices.length = 0;
    success(relocation.moveAssembly(f.session, f.assemblyID, 1, DESTINATION, MOVE_ROTATION));
    verify("unanchored", 2, DESTINATION, [90, 0, 0]);
    assert.deepEqual(ownerEvents(), [event("unanchored", 2)]);
    for (const pilotID of [f.ownerID, f.observerID]) {
      assert.ok(ballUpdatesFor(f.notices, pilotID).some(payload => payload[0] === "RemoveBalls" &&
        (payload[1][0].items || payload[1][0]).includes(f.assemblyID)), `pilot ${pilotID} lost the old assembly ball`);
    }
    const replacement = f.scene.pendingNativeBallReplacements.get(f.assemblyID);
    const replacementMs = Math.max(f.entity().visibilitySuppressedUntilMs,
      ...[...replacement.viewers.values()].map(viewer => viewer.releaseAtMs));
    f.scene.simTimeMs = replacementMs;
    f.scene.processPendingNativeBallReplacements(replacementMs);
    for (const pilot of [f.session, f.observer]) {
      f.scene.syncDynamicVisibilityForSession(pilot, replacementMs);
    }
    f.scene.flushDirectDestinyNotificationBatchIfIdle();
    for (const pilotID of [f.ownerID, f.observerID]) {
      const additions = ballUpdatesFor(f.notices, pilotID).filter(payload => payload[0] === "AddBalls2" &&
        payload[1][0][1].items.some(row => Number(row[0]) === f.assemblyID));
      assert.equal(additions.length, 1, `pilot ${pilotID} received the original ID at the new pose once`);
      const [, data] = additions[0][1][0][1].items.find(row => Number(row[0]) === f.assemblyID);
      const fields = unwrapMarshalValue(data);
      assert.deepEqual([Number(fields.itemID), fields.typeID, fields.ownerID, fields.assembly_status],
        [f.assemblyID, typeID, f.ownerID, deployment.ASSEMBLY_STATUS_OFFLINE]);
      assert.equal(Object.hasOwn(fields, "assemblyRelocationPhase"), false);
      assert.equal(Object.hasOwn(fields, "assemblyRelocationRevision"), false);
    }
    f.loadScene();
    verify("unanchored", 2, DESTINATION, [90, 0, 0]);
    assert.equal(success(relocation.moveAssembly(f.session, f.assemblyID, 1, DESTINATION, MOVE_ROTATION)).replayed, true);
    assert.equal(relocation.moveAssembly(f.session, f.assemblyID, 1, point(11_400), MOVE_ROTATION).errorMsg,
      "ASSEMBLY_RELOCATION_STALE");

    success(relocation.anchorAssembly(f.session, f.assemblyID, 2));
    verify("anchored", 3, DESTINATION, [90, 0, 0]);
    assert.deepEqual(ownerEvents(), [event("unanchored", 2), event("unanchored", 2), event("anchored", 3)]);
    assert.deepEqual(deployment.readConstructionState(f.current()), deployment.readConstructionState(previous));
    assert.equal(publication.isPublished(f.current()), false);
    if (typeID === FIELD_STORAGE) {
      assert.equal(fieldStorage.validateFieldStorageInventory(f.ownerID, f.assemblyID, storageAccess).item?.itemID, f.assemblyID);
      const restart = spawnSync(process.execPath, ["--require", require.resolve("./helpers/isolatedGameStore"), "-e", `
        const assert = require("node:assert/strict");
        const Service = require("./server/src/services/frontier/smartAssemblyService");
        const { unwrapMarshalValue } = require("./server/src/services/_shared/serviceHelpers");
        const { itemID, ownerID, position } = JSON.parse(process.argv[1]);
        const state = unwrapMarshalValue(new Service().Handle_get_assembly_relocation([itemID], { characterID: ownerID }));
        assert.deepEqual([state.itemID, state.phase, state.revision, state.position], [itemID, "anchored", 3, position]);
      `, JSON.stringify({ itemID: f.assemblyID, ownerID: f.ownerID, position: DESTINATION })],
      { encoding: "utf8", timeout: 20_000 });
      assert.ifError(restart.error);
      assert.equal(restart.status, 0, restart.stderr || restart.stdout);
    }
    f.loadScene();
    verify("anchored", 3, DESTINATION, [90, 0, 0]);
    assert.equal(success(relocation.anchorAssembly(f.session, f.assemblyID, 2)).replayed, true);
    assert.deepEqual(ownerEvents(), [event("unanchored", 2), event("unanchored", 2), event("anchored", 3), event("anchored", 3)]);
    assert.deepEqual(relocationNoticesFor(f.notices, f.observerID), []);
  });
}

test("relocation rejects unauthorized, occupied, stale, out-of-range, and obstructed requests", t => {
  const f = fixture(t, REFUGE, 3);
  assert.equal(relocation.unanchorAssembly(f.observer, f.assemblyID, 0).errorMsg, "ASSEMBLY_ACCESS_DENIED");
  assert.equal(relocation.moveAssembly(f.session, f.assemblyID, 0, DESTINATION, MOVE_ROTATION).errorMsg,
    "ASSEMBLY_RELOCATION_NOT_UNANCHORED");
  const observerShip = inventory.findItemById(f.observerShipID);
  success(inventory.updateInventoryItem(observerShip.itemID, item => ({ ...item,
    customInfo: berthing._testing.writeBerthHostIDToCustomInfo(item.customInfo, f.assemblyID),
  })));
  assert.equal(relocation.unanchorAssembly(f.session, f.assemblyID, 0).errorMsg, "ASSEMBLY_OCCUPIED");
  success(inventory.updateInventoryItem(observerShip.itemID, observerShip));
  success(relocation.unanchorAssembly(f.session, f.assemblyID, 0));

  assert.equal(relocation.moveAssembly(f.session, f.assemblyID, 0, DESTINATION, MOVE_ROTATION).errorMsg,
    "ASSEMBLY_RELOCATION_STALE");
  assert.equal(relocation.moveAssembly(f.session, f.assemblyID, 1, point(Infinity), MOVE_ROTATION).errorMsg,
    "ASSEMBLY_RELOCATION_INVALID_POSE");
  assert.equal(relocation.moveAssembly(f.session, f.assemblyID, 1, point(19_000), MOVE_ROTATION).errorMsg,
    "ASSEMBLY_RELOCATION_OUT_OF_RANGE");
  assert.equal(relocation.moveAssembly(f.session, f.assemblyID, 1, point(20_000_000), MOVE_ROTATION).errorMsg,
    "ASSEMBLY_RELOCATION_NOT_IN_GRID");
  success(relocation.previewAssemblyMove(f.session, f.assemblyID, DESTINATION, MOVE_ROTATION));
  f.addBlocker();
  assert.equal(relocation.moveAssembly(f.session, f.assemblyID, 1, DESTINATION, MOVE_ROTATION).errorMsg,
    "ASSEMBLY_PLACEMENT_OCCUPIED", "commit must recheck the swept path after preview");
  assert.deepEqual(f.saved().spaceState.position, SOURCE);
  assert.deepEqual(f.entity().position, SOURCE);
  assert.equal(success(relocation.getAssemblyRelocation(f.session, f.assemblyID)).revision, 1);
  success(relocation.anchorAssembly(f.session, f.assemblyID, 1));
  assert.equal(publication.isPublished(f.current()), false, "reanchoring at the old pose must not revive its publication");
});

test("a newly obstructed pose refuses anchoring until the player clears it", t => {
  const f = fixture(t, FIELD_STORAGE, 11, { registerPilots: true });
  const childIDs = [f.moduleID, f.contentsID, f.nestedContentsID];
  const savedChildren = childIDs.map(id => f.saved(id));
  success(relocation.unanchorAssembly(f.session, f.assemblyID, 0));
  success(relocation.moveAssembly(f.session, f.assemblyID, 1, DESTINATION, MOVE_ROTATION));
  const released = f.saved();
  f.addBlocker(DESTINATION);
  f.notices.length = 0;
  const anchor = () => relocation.anchorAssembly(f.session, f.assemblyID, 2);
  assert.equal(anchor().errorMsg, "ASSEMBLY_PLACEMENT_OCCUPIED");
  assert.deepEqual(f.saved(), released);
  assert.deepEqual(f.entity().position, DESTINATION);
  assert.deepEqual(relocationNoticesFor(f.notices, f.ownerID), []);

  f.loadScene();
  assert.equal(anchor().errorMsg, "ASSEMBLY_PLACEMENT_OCCUPIED", "the obstruction survives scene reload");
  f.removeBlocker();
  const restored = success(anchor());
  assert.deepEqual([restored.itemID, restored.phase, restored.revision, restored.position],
    [f.assemblyID, "anchored", 3, DESTINATION]);
  assert.deepEqual(childIDs.map(id => f.saved(id)), savedChildren);
});

test("a fitting draft staged before a same-pose relocation cannot remove the fitted module afterward", async t => {
  const f = fixture(t, FIELD_STORAGE, 9, { fitThroughRpc: true });
  const service = new CreationService();
  const snapshot = () => unwrapMarshalValue(service.Handle_get_creation([f.assemblyID], f.session));
  const commit = async (change, fittingRevision, ...relocationRevision) => unwrapMarshalValue(
    await service.Handle_commit_management_draft([f.assemblyID, [change], fittingRevision, ...relocationRevision], f.session),
  );
  const reason = result => (result.diagnostics ?? result)[0]?.params.reason;
  const cargoFlag = inventory.ITEM_FLAGS.CARGO_HOLD;
  const indexedItems = (locationID, flagID) => inventory.listContainerItems(f.ownerID, locationID, flagID)
    .map(item => item.itemID);

  success(unwrapMarshalValue(await service.Handle_set_local_assembly_fitting_power([f.assemblyID, false], f.session)));
  const empty = snapshot();
  assert.deepEqual([empty.revision, empty.relocation_revision], [0, 0]);
  const zero = { x: 0, y: 0, z: 0 };
  const install = { op: "add", itemID: f.moduleID, typeID: 95302, partID: 0, position: zero, rotation: zero };
  assert.equal(reason(await commit(install, empty.revision, "0")), "ASSEMBLY_RELOCATION_STALE");
  assert.deepEqual(await commit(install, empty.revision), [], "older clients can fit at relocation revision zero");
  const opened = snapshot();
  assert.deepEqual([opened.revision, opened.relocation_revision], [1, 0]);
  assert.ok(opened.modules[f.moduleID]);
  const stagedRemoval = { op: "remove", itemID: f.moduleID };
  const preset = success(unwrapMarshalValue(service.Handle_save_assembly_preset([f.assemblyID, "Storage fit"], f.session)));
  const previewPreset = async () => success(unwrapMarshalValue(
    await service.Handle_preview_assembly_preset([f.assemblyID, preset.presetID], f.session),
  ));
  const applyPreset = async (token: string) => unwrapMarshalValue(
    await service.Handle_apply_assembly_preset([f.assemblyID, preset.presetID, token], f.session),
  );
  const priorPreset = await previewPreset();

  success(relocation.unanchorAssembly(f.session, f.assemblyID, opened.relocation_revision));
  assert.equal(reason(await commit(stagedRemoval, opened.revision, opened.relocation_revision)), "ASSEMBLY_NOT_ANCHORED");
  success(relocation.moveAssembly(f.session, f.assemblyID, 1, DESTINATION, MOVE_ROTATION));
  success(relocation.moveAssembly(f.session, f.assemblyID, 2, SOURCE, ZERO_ROTATION));
  const anchored = success(relocation.anchorAssembly(f.session, f.assemblyID, 3));
  assert.deepEqual([anchored.phase, anchored.revision, anchored.position, anchored.rotation],
    ["anchored", 4, SOURCE, ZERO_ROTATION]);

  const assemblyAfterAnchor = f.saved();
  const moduleAfterAnchor = f.saved(f.moduleID);
  assert.deepEqual(indexedItems(f.assemblyID, CREATION_FITTING_FLAG_ID), [f.moduleID]);
  assert.deepEqual(indexedItems(f.session.shipid, cargoFlag), []);
  assert.equal(reason(await commit(stagedRemoval, opened.revision, opened.relocation_revision)), "ASSEMBLY_RELOCATION_STALE");
  assert.equal(reason(await commit(stagedRemoval, opened.revision)), "ASSEMBLY_RELOCATION_STALE");
  assert.equal(reason(await applyPreset(priorPreset.previewToken)), "PRESET_PREVIEW_STALE");
  for (const malformed of [null, "4", 4.5, -1]) {
    assert.equal(reason(await commit(stagedRemoval, opened.revision, malformed)), "ASSEMBLY_RELOCATION_STALE");
  }
  assert.deepEqual(f.saved(), assemblyAfterAnchor);
  assert.deepEqual(f.saved(f.moduleID), moduleAfterAnchor);
  assert.deepEqual(indexedItems(f.assemblyID, CREATION_FITTING_FLAG_ID), [f.moduleID]);
  assert.deepEqual(indexedItems(f.session.shipid, cargoFlag), []);

  const refreshed = snapshot();
  assert.deepEqual([refreshed.revision, refreshed.relocation_revision], [opened.revision, anchored.revision]);
  assert.equal(reason(await commit(stagedRemoval, refreshed.revision - 1, refreshed.relocation_revision)), "ASSEMBLY_LAYOUT_STALE");

  let savedDuringCommit;
  const applyInventoryMoves = inventory.moveItemsToLocationsAndUpdateItem;
  const race = t.mock.method(inventory, "moveItemsToLocationsAndUpdateItem", (moves, itemID, updateRoot, options) => {
    if (itemID === f.assemblyID) {
      const released = success(relocation.unanchorAssembly(f.session, f.assemblyID, refreshed.relocation_revision));
      success(relocation.anchorAssembly(f.session, f.assemblyID, released.revision));
      savedDuringCommit = f.saved();
    }
    return applyInventoryMoves(moves, itemID, updateRoot, options);
  });
  assert.equal(reason(await commit(stagedRemoval, refreshed.revision, refreshed.relocation_revision)), "ASSEMBLY_RELOCATION_STALE");
  race.mock.restore();
  assert.ok(savedDuringCommit, "relocation occurred after the draft passed its initial revision check");
  assert.deepEqual(f.saved(), savedDuringCommit);
  assert.deepEqual(f.saved(f.moduleID), moduleAfterAnchor);
  assert.deepEqual(indexedItems(f.assemblyID, CREATION_FITTING_FLAG_ID), [f.moduleID]);
  assert.deepEqual(indexedItems(f.session.shipid, cargoFlag), []);

  const afterRace = snapshot();
  assert.deepEqual([afterRace.revision, afterRace.relocation_revision], [opened.revision, anchored.revision + 2]);
  assert.deepEqual(await commit(stagedRemoval, afterRace.revision, afterRace.relocation_revision), []);
  const removed = snapshot();
  assert.deepEqual([removed.revision, removed.relocation_revision], [2, afterRace.relocation_revision]);
  assert.deepEqual(indexedItems(f.assemblyID, CREATION_FITTING_FLAG_ID), []);
  assert.deepEqual(indexedItems(f.session.shipid, cargoFlag), [f.moduleID]);
  const returned = f.saved(f.moduleID);
  assert.deepEqual([returned.locationID, returned.flagID], [f.session.shipid, cargoFlag]);

  const freshPreset = await previewPreset();
  assert.equal(success(await applyPreset(freshPreset.previewToken)).revision, 3);
  const restored = snapshot();
  assert.equal(restored.relocation_revision, afterRace.relocation_revision);
  assert.deepEqual(restored.interior_placements[f.moduleID].position, zero);
  assert.deepEqual(indexedItems(f.assemblyID, CREATION_FITTING_FLAG_ID), [f.moduleID]);
  assert.deepEqual(indexedItems(f.session.shipid, cargoFlag), []);
});

test("a fitted Field Storage spends fuel only for committed thrust and anchors at its settled pose", async t => {
  const f = fixture(t, FIELD_STORAGE, 20, { fitThroughRpc: true, registerPilots: true });
  const creation = new CreationService();
  const assembly = new SmartAssemblyService();
  const { setSmartAssemblyModuleOnlineState } = require("../src/services/frontier/smartAssemblyFittingRuntime");
  const { UNSTABLE_FUEL_TYPE_ID } = require("../src/services/frontier/fuelTankRuntime");
  const read = () => unwrapMarshalValue(assembly.Handle_get_assembly_relocation([f.assemblyID], f.session));
  const shipID = f.session._space.shipID;
  const cargo = inventory.ITEM_FLAGS.CARGO_HOLD;
  const field = (x, y, z) => ({ x, y, z });
  const granted = [];
  t.after(() => {
    for (const itemID of granted) {
      if (inventory.findItemById(itemID)) success(database.remove("items", `/${itemID}`));
    }
    assert.equal(database.flushAllSync().success, true);
    inventory.resetInventoryStoreForTests();
  });
  function grant(typeID: number, quantity = 1) {
    const item = success(inventory.grantItemToCharacterLocation(f.ownerID, shipID, cargo, typeID, quantity,
      { singleton: quantity === 1 ? 1 : 0 })).items[0];
    granted.push(item.itemID);
    return item.itemID;
  }
  const generator = grant(95318);
  const engine = grant(95320);
  const bay = grant(95324);
  const thruster = grant(95326);
  const fuel = grant(UNSTABLE_FUEL_TYPE_ID, 500);

  success(unwrapMarshalValue(await creation.Handle_set_local_assembly_fitting_power([f.assemblyID, false], f.session)));
  const add = (itemID, typeID, position, rotation = field(0, 0, 0)) => ({
    op: "add", itemID, typeID, partID: 0, position, rotation,
  });
  const commit = async (changes, revision) => assert.deepEqual(unwrapMarshalValue(
    await creation.Handle_commit_management_draft([f.assemblyID, changes, revision, 0], f.session),
  ), []);
  await commit([
    add(generator, 95318, field(0, -1, -4)),
    add(engine, 95320, field(1, -3, 5), field(0, 90, 0)),
    add(bay, 95324, field(1, 0, 4)),
  ], 0);
  await commit([{ op: "attach", interiorItemID: engine, hardpointIndex: 0, attachedItemID: thruster, typeID: 95326 }], 1);
  success(await setSmartAssemblyModuleOnlineState(f.session, f.assemblyID, generator, true));
  success(await setSmartAssemblyModuleOnlineState(f.session, f.assemblyID, engine, true));

  assert.deepEqual([read().mobility.fuelCapacity, read().mobility.ready], [500, false]);
  assert.ok(read().mobility.fuelSources.some(row => row.itemID === fuel && row.quantity === 500));
  assert.equal(relocation.loadAssemblyFuel(f.observer, f.assemblyID, 0, fuel, 1).errorMsg, "ASSEMBLY_ACCESS_DENIED");
  assert.equal(relocation.loadAssemblyFuel(f.session, f.assemblyID, 0, fuel, 501).errorMsg, "ASSEMBLY_PROPULSION_FUEL_BAY_FULL");
  unwrapMarshalValue(assembly.Handle_load_assembly_fuel([f.assemblyID, 0, fuel, 2], f.session));
  assert.equal(f.saved().conditionState.fuelCharge, 2);
  assert.equal(inventory.findItemById(fuel).stacksize, 498);
  assert.equal(read().mobility.ready, true);

  success(relocation.unanchorAssembly(f.session, f.assemblyID, 0));
  assert.equal(relocation.driveAssembly(f.observer, f.assemblyID, 1, [1, 0, 0], 1).errorMsg, "ASSEMBLY_ACCESS_DENIED");
  assert.equal(relocation.driveAssembly(f.session, f.assemblyID, 0, [1, 0, 0], 1).errorMsg, "ASSEMBLY_RELOCATION_STALE");
  assert.equal(relocation.driveAssembly(f.session, f.assemblyID, 1, [0, 0, 0], 1).errorMsg, "ASSEMBLY_PROPULSION_INVALID_INPUT");

  const tick = () => f.scene.tick(f.scene.lastWallclockTickAt + 100);
  const drive = () => unwrapMarshalValue(assembly.Handle_drive_assembly([f.assemblyID, 1, [1, 0, 0], 1], f.session));
  assert.equal(drive().mobility.throttle, 1);
  assert.equal(relocation.anchorAssembly(f.session, f.assemblyID, 1).errorMsg, "ASSEMBLY_RELOCATION_IN_MOTION");
  const update = inventory.updateInventoryItem;
  let rejectedWork = false;
  const failWork = t.mock.method(inventory, "updateInventoryItem", (id, updater, options) => {
    if (id === f.assemblyID && options?.durable && !rejectedWork) {
      rejectedWork = true;
      return { success: false, errorMsg: "WRITE_ERROR" };
    }
    return update(id, updater, options);
  });
  tick();
  failWork.mock.restore();
  assert.equal(rejectedWork, true);
  assert.deepEqual(f.entity().position, SOURCE);
  assert.equal(f.saved().conditionState.fuelCharge, 2);
  assert.equal(read().mobility.throttle, 0);

  drive();
  for (let frame = 0; frame < 10; frame += 1) tick();
  const moving = f.saved();
  assert.ok(moving.spaceState.position.x > SOURCE.x);
  assert.ok(moving.spaceState.velocity.x > 0);
  assert.ok(moving.conditionState.fuelCharge < 2);
  assert.equal(read().position.x, moving.spaceState.position.x);
  assert.equal(inventory.findItemById(fuel).stacksize, 498);
  unwrapMarshalValue(assembly.Handle_stop_assembly([f.assemblyID, 1], f.session));
  assert.equal(relocation.anchorAssembly(f.session, f.assemblyID, 1).errorMsg, "ASSEMBLY_RELOCATION_IN_MOTION");
  for (let frame = 0; frame < 500 && read().speed > 0.1; frame += 1) tick();
  const settled = read();
  assert.ok(settled.position.x >= moving.spaceState.position.x);
  assert.ok(settled.speed <= 0.1);
  assert.equal(f.saved().conditionState.fuelCharge, moving.conditionState.fuelCharge);
  const anchored = success(relocation.anchorAssembly(f.session, f.assemblyID, 1));
  assert.deepEqual([anchored.phase, anchored.position, anchored.speed], ["anchored", settled.position, 0]);
  f.loadScene();
  assert.deepEqual(read().position, settled.position);
  assert.equal(read().mobility.fuelQuantity, moving.conditionState.fuelCharge);
  assert.equal(inventory.findItemById(thruster).locationID, f.assemblyID);

  const { readSmartAssemblyPropulsion } = require("../src/services/frontier/smartAssemblyPropulsionRuntime");
  const { calculateFueledCapacitorRecharge } = require("../src/services/frontier/fuelTankRuntime");
  const profile = readSmartAssemblyPropulsion(f.current());
  const oneFrameFuel = calculateFueledCapacitorRecharge({ ...profile, deltaSeconds: 0.1,
    fuelQueue: f.current().conditionState.fuelQueue, powerFuelProfile: "creation" }).consumedFuel;
  success(inventory.updateInventoryItem(f.assemblyID, item => ({ ...item, conditionState: {
    ...item.conditionState, fuelCharge: oneFrameFuel, fuelTypeID: UNSTABLE_FUEL_TYPE_ID,
    fuelQueue: [{ fuelTypeID: UNSTABLE_FUEL_TYPE_ID, quantity: oneFrameFuel }],
  } }), { durable: true }));
  const lastRelease = success(relocation.unanchorAssembly(f.session, f.assemblyID, anchored.revision));
  success(relocation.driveAssembly(f.session, f.assemblyID, lastRelease.revision, [1, 0, 0], 1));
  tick();
  assert.equal(read().mobility.fuelQuantity, 0);
  tick();
  assert.equal(read().mobility.throttle, 0);
  assert.equal(relocation.driveAssembly(f.session, f.assemblyID, lastRelease.revision, [1, 0, 0], 1).errorMsg,
    "ASSEMBLY_PROPULSION_FUEL_REQUIRED");
  for (let frame = 0; frame < 500 && read().speed > 0.1; frame += 1) tick();
  assert.equal(success(relocation.anchorAssembly(f.session, f.assemblyID, lastRelease.revision)).mobility.fuelQuantity, 0);
});

test("Sui-backed assemblies require an opted-in relocation deployment", t => {
  const f = fixture(t, MINI_STORAGE, 4);
  assert.equal(relocation.unanchorAssembly(f.session, f.assemblyID, 0).errorMsg,
    "ASSEMBLY_RELOCATION_UNSUPPORTED_TYPE");
});

test("chain relocation notifies only the owner and recovers an already released type after opt-out", t => {
  const f = fixture(t, MINI_STORAGE, 10, { registerPilots: true });
  const sui = require("../src/services/frontier/suiAssemblySync");
  let enabledForNewReleases = true;
  let callPackage: string | null = null;
  const releasePackage = `0x${"a".padStart(64, "0")}`;
  const anchorPackage = `0x${"b".padStart(64, "0")}`;
  t.mock.method(sui, "isSuiAssemblyRelocationSupported", (typeID: number) => enabledForNewReleases && typeID === MINI_STORAGE);
  t.mock.method(sui, "getSuiAssemblyRelocationDeploymentKey", (typeID: number) => typeID === MINI_STORAGE ? "fixture-world" : null);
  t.mock.method(sui, "getSuiAssemblyRelocationCallPackageID", (typeID: number) => typeID === MINI_STORAGE ? callPackage : null);
  t.mock.method(sui, "validateSuiAssemblyRelocationDestination", () => ({ success: true }));
  const requestSync = t.mock.method(sui, "requestSuiAssemblyRelocationSync", () => {});
  const ownerEvents = () => relocationNoticesFor(f.notices, f.ownerID);
  const event = (phase: string, revision: number) => ["clientID", [f.assemblyID, phase, revision]];
  assert.equal(relocation.unanchorAssembly(f.session, f.assemblyID, 0).errorMsg, "ASSEMBLY_RELOCATION_CHAIN_UNAVAILABLE");
  assert.equal(getAssemblyRelocationState(f.saved()).revision, 0);
  callPackage = "0xA";
  const release = success(relocation.unanchorAssembly(f.session, f.assemblyID, 0));
  assert.deepEqual([release.phase, release.revision], ["unanchoring", 1]);
  const pendingRelease = getAssemblyRelocationState(f.saved());
  assert.equal(pendingRelease.pendingChain.callPackageID, releasePackage);
  callPackage = anchorPackage;
  assert.equal(getAssemblyRelocationState(f.saved()).pendingChain.callPackageID, releasePackage);
  assert.deepEqual(ownerEvents(), [event("unanchoring", 1)]);

  const update = inventory.updateInventoryItem;
  const failWrite = t.mock.method(inventory, "updateInventoryItem", (itemID, updater, options) => (
    itemID === f.assemblyID && options?.durable ? { success: false, errorMsg: "WRITE_ERROR" } : update(itemID, updater, options)
  ));
  const releaseOperationID = pendingRelease.pendingChain.operationID;
  const confirmation = () => relocation.completeSuiAssemblyRelocation(f.assemblyID, releaseOperationID, { chainRevision: 1 });
  assert.equal(confirmation().errorMsg, "ASSEMBLY_RELOCATION_PERSIST_FAILED");
  assert.deepEqual(ownerEvents(), [event("unanchoring", 1)]);
  assert.deepEqual(getAssemblyRelocationState(f.saved()), pendingRelease);
  failWrite.mock.restore();

  success(confirmation());
  assert.deepEqual(ownerEvents(), [event("unanchoring", 1), event("unanchored", 2)]);
  enabledForNewReleases = false;
  assert.ok(relocation.getAssemblyRelocationProtocol(f.session).relocatable_type_ids.includes(MINI_STORAGE));
  assert.ok(!relocation.getAssemblyRelocationProtocol(f.observer).relocatable_type_ids.includes(MINI_STORAGE));
  success(relocation.moveAssembly(f.session, f.assemblyID, 2, DESTINATION, MOVE_ROTATION));
  success(relocation.anchorAssembly(f.session, f.assemblyID, 3));
  const pendingAnchor = getAssemblyRelocationState(f.saved());
  assert.deepEqual([pendingAnchor.phase, pendingAnchor.revision, pendingAnchor.chainDeploymentKey], ["anchoring", 4, "fixture-world"]);
  assert.equal(pendingAnchor.pendingChain.callPackageID, anchorPackage);
  assert.equal(requestSync.mock.callCount(), 2);

  f.loadScene();
  assert.equal(getAssemblyRelocationState(f.saved()).pendingChain.callPackageID, anchorPackage);
  success(relocation.completeSuiAssemblyRelocation(
    f.assemblyID, pendingAnchor.pendingChain.operationID, { chainRevision: 2 },
  ));
  assert.deepEqual(ownerEvents(), [event("unanchoring", 1), event("unanchored", 2), event("unanchored", 3),
    event("anchoring", 4), event("anchored", 5)]);
  assert.deepEqual(relocationNoticesFor(f.notices, f.observerID), []);
  const service = new SmartAssemblyService();
  const reconnected = unwrapMarshalValue(service.Handle_get_assembly_relocation([f.assemblyID], f.session));
  assert.deepEqual([reconnected.itemID, reconnected.phase, reconnected.revision, reconnected.position],
    [f.assemblyID, "anchored", 5, DESTINATION]);
  assert.deepEqual(f.entity().position, DESTINATION);
  assert.equal(relocation.unanchorAssembly(f.session, f.assemblyID, 5).errorMsg, "ASSEMBLY_RELOCATION_UNSUPPORTED_TYPE");
  assert.equal([...f.scene.dynamicEntities.values()].filter(entity => entity.itemID === f.assemblyID).length, 1);
});

test("failed durable relocation transitions preserve the previous phase until an exact retry commits", t => {
  const f = fixture(t, FIELD_STORAGE, 6, { registerPilots: true });
  const originalUpdate = inventory.updateInventoryItem;
  const childIDs = [f.moduleID, f.contentsID, f.nestedContentsID];
  const savedChildren = childIDs.map(id => f.saved(id));
  let failWrite = false;
  let durableWrites = 0;
  t.mock.method(inventory, "updateInventoryItem", (itemID, updater, options) => {
    if (itemID === f.assemblyID && options?.durable) {
      durableWrites += 1;
      if (failWrite) return { success: false, errorMsg: "WRITE_ERROR" };
    }
    return originalUpdate(itemID, updater, options);
  });
  const transitions = [
    { invoke: () => relocation.unanchorAssembly(f.session, f.assemblyID, 0), phase: "unanchored", position: SOURCE },
    { invoke: () => relocation.moveAssembly(f.session, f.assemblyID, 1, DESTINATION, MOVE_ROTATION),
      phase: "unanchored", position: DESTINATION },
    { invoke: () => relocation.anchorAssembly(f.session, f.assemblyID, 2), phase: "anchored", position: DESTINATION },
  ];
  const read = () => success(relocation.getAssemblyRelocation(f.session, f.assemblyID));
  for (const [revision, { invoke, phase, position }] of transitions.entries()) {
    const previous = read();
    const originalItem = f.saved();
    const originalWrites = durableWrites;
    failWrite = true;
    f.notices.length = 0;
    assert.equal(invoke().errorMsg, "ASSEMBLY_RELOCATION_PERSIST_FAILED");
    assert.equal(durableWrites, originalWrites + 1);
    assert.deepEqual(f.saved(), originalItem);
    assert.deepEqual(read(), previous);
    assert.deepEqual(f.entity().position, previous.position);
    assert.equal(publication.isPublished(f.current()), revision === 0);
    for (const pilotID of [f.ownerID, f.observerID]) {
      assert.deepEqual(ballUpdatesFor(f.notices, pilotID), []);
      assert.deepEqual(relocationNoticesFor(f.notices, pilotID), []);
    }

    f.loadScene();
    assert.deepEqual(read(), previous);
    failWrite = false;
    const committed = success(invoke());
    assert.deepEqual([committed.itemID, committed.phase, committed.revision, committed.position],
      [f.assemblyID, phase, revision + 1, position]);
    const saved = f.saved();
    const replay = success(invoke());
    assert.deepEqual(replay, { ...committed, replayed: true });
    assert.equal(durableWrites, originalWrites + 2, "exact replay does not perform a third write");
    assert.deepEqual(f.saved(), saved);
    assert.deepEqual(childIDs.map(id => f.saved(id)), savedChildren);
  }
  const containedIDs = (itemID: number) => inventory.listContainerItems(null, itemID)
    .map(row => row.itemID).sort((a, b) => a - b);
  assert.deepEqual(containedIDs(f.assemblyID), [f.moduleID, f.contentsID]);
  assert.deepEqual(containedIDs(f.moduleID), [f.nestedContentsID]);
  assert.deepEqual(inventory.listOwnedItems(f.ownerID).filter(row => row.typeID === FIELD_STORAGE)
    .map(row => row.itemID), [f.assemblyID]);
  assert.equal([...f.scene.dynamicEntities.values()].filter(entity => entity.itemID === f.assemblyID).length, 1);
});

test("an exact move retry repairs a failed scene broadcast without another durable move", t => {
  const f = fixture(t, FIELD_STORAGE, 8, { registerPilots: true });
  success(relocation.unanchorAssembly(f.session, f.assemblyID, 0));
  const releasedBall = f.scene.pendingNativeBallReplacements.get(f.assemblyID);
  const broadcast = f.scene.broadcastAddBalls.bind(f.scene);
  const savedWhenNotified = [];
  const send = f.session.sendNotification;
  t.mock.method(f.session, "sendNotification", (name, ...args) => {
    if (name === "OnSmartAssemblyRelocationChanged") {
      const state = getAssemblyRelocationState(f.saved());
      savedWhenNotified.push([state.phase, state.revision]);
    }
    return send(name, ...args);
  });
  const disconnectedNotices = [];
  const disconnected = { ...f.session, socket: { destroyed: true },
    sendNotification: (...args) => disconnectedNotices.push(args) };
  sessions.register(disconnected);
  t.after(() => sessions.unregister(disconnected));
  f.notices.length = 0;
  const replacements: any[] = [];
  t.mock.method(f.scene, "broadcastAddBalls", (entities, excludedSession, options) => {
    replacements.push({ ids: entities.map(entity => entity.itemID), position: { ...entities[0].position },
      replaceExisting: options?.replaceExisting });
    if (replacements.length === 1) throw new Error("test relocation broadcast failed");
    return broadcast(entities, excludedSession, options);
  });

  const moved = success(relocation.moveAssembly(f.session, f.assemblyID, 1, DESTINATION, MOVE_ROTATION));
  assert.deepEqual([moved.itemID, moved.revision, moved.position], [f.assemblyID, 2, DESTINATION]);
  assert.equal(replacements.length, 1);
  assert.equal(f.scene.pendingNativeBallReplacements.get(f.assemblyID), releasedBall);
  const saved = f.saved();
  assert.deepEqual(saved.spaceState.position, DESTINATION);
  const event = ["clientID", [f.assemblyID, "unanchored", 2]];
  assert.deepEqual(relocationNoticesFor(f.notices, f.ownerID), [event]);
  assert.deepEqual(savedWhenNotified, [["unanchored", 2]]);

  const retry = success(relocation.moveAssembly(f.session, f.assemblyID, 1, DESTINATION, MOVE_ROTATION));
  assert.deepEqual([retry.itemID, retry.revision, retry.replayed], [f.assemblyID, 2, true]);
  const expectedReplacement = { ids: [f.assemblyID], position: DESTINATION, replaceExisting: true };
  assert.deepEqual(replacements, [expectedReplacement, expectedReplacement]);
  assert.equal(f.scene.pendingNativeBallReplacements.get(f.assemblyID).entity, f.entity());
  assert.deepEqual(f.saved(), saved);
  assert.deepEqual(relocationNoticesFor(f.notices, f.ownerID), [event, event]);
  assert.deepEqual(savedWhenNotified, [["unanchored", 2], ["unanchored", 2]]);
  assert.deepEqual(relocationNoticesFor(f.notices, f.observerID), []);
  assert.deepEqual(disconnectedNotices, []);
});

test("exact phase retries repair release and anchor projection after the save succeeds", t => {
  const f = fixture(t, FIELD_STORAGE, 12, { registerPilots: true });
  const phases = [
    { previous: "anchored", next: "unanchored", invoke: () => relocation.unanchorAssembly(f.session, f.assemblyID, 0) },
    { previous: "unanchored", next: "anchored", invoke: () => relocation.anchorAssembly(f.session, f.assemblyID, 1) },
  ];
  const project = f.scene.applySmartAssemblyRelocation.bind(f.scene);
  for (const [revision, { previous, next, invoke }] of phases.entries()) {
    const failedProjection = t.mock.method(f.scene, "applySmartAssemblyRelocation", () => {
      throw new Error(`test ${next} scene projection failed after the durable write`);
    });
    const committed = success(invoke());
    const saved = f.saved();
    assert.deepEqual([committed.phase, committed.revision], [next, revision + 1]);
    const durable = getAssemblyRelocationState(saved);
    assert.deepEqual([durable.phase, durable.revision], [next, revision + 1]);
    const stale = f.scene.getSmartAssemblyScenePose(f.assemblyID);
    assert.deepEqual([stale.phase, stale.revision], [previous, revision]);
    failedProjection.mock.restore();

    const replay = success(invoke());
    assert.deepEqual(replay, { ...committed, replayed: true });
    assert.deepEqual(f.saved(), saved);
    const repaired = f.scene.getSmartAssemblyScenePose(f.assemblyID);
    assert.deepEqual([repaired.phase, repaired.revision, repaired.position], [next, revision + 1, SOURCE]);
  }
  assert.equal([...f.scene.dynamicEntities.values()].filter(entity => entity.itemID === f.assemblyID).length, 1);
});

test("an active job stays on its fitted child through relocation", t => {
  const f = fixture(t, REFUGE, 7);
  const industryProduction = require("../src/services/frontier/industryProduction");
  const production = { version: 1, jobID: 24, state: "RUNNING", requestedRuns: 1, completedRuns: 0,
    runStartedAtMs: 1_000, runEndAtMs: 2_000, stopReason: null };
  const module = success(inventory.updateInventoryItem(f.moduleID, item => ({ ...item,
    customInfo: JSON.stringify({ ...JSON.parse(item.customInfo), evejsFrontierIndustry: { production } }),
  })));
  assert.equal(industryProduction.hasActiveProduction(module), true);
  success(relocation.unanchorAssembly(f.session, f.assemblyID, 0));
  success(relocation.moveAssembly(f.session, f.assemblyID, 1, DESTINATION, MOVE_ROTATION));
  const state = success(relocation.anchorAssembly(f.session, f.assemblyID, 2));
  assert.deepEqual([state.phase, state.revision, state.position], ["anchored", 3, DESTINATION]);
  const movedModule = inventory.findItemById(f.moduleID);
  assert.equal(movedModule.locationID, f.assemblyID);
  assert.deepEqual(JSON.parse(movedModule.customInfo).evejsFrontierIndustry.production, production);
});

test("the assembly RPC handles the complete relocation with marshaled coordinates", t => {
  const f = fixture(t, FIELD_STORAGE, 5);
  const service = new SmartAssemblyService();
  const protocol = unwrapMarshalValue(service.Handle_get_assembly_relocation_protocol());
  assert.equal(protocol.version, 1);
  assert.equal(protocol.position_frame, "world");
  assert.equal(protocol.input_rotation_units, "radians");
  assert.equal(protocol.output_rotation_units, "degrees");
  function invoke(method: string, ...args) {
    return unwrapMarshalValue(service[`Handle_${method}`]([f.assemblyID, ...args], f.session));
  }
  const position = { type: "tuple", items: Object.values(DESTINATION) };
  const rotation = { type: "tuple", items: MOVE_ROTATION };
  assert.equal(invoke("get_assembly_relocation").phase, "anchored");
  assert.equal(invoke("unanchor_assembly", 0).revision, 1);
  assert.deepEqual(invoke("preview_assembly_move", position, rotation).position, DESTINATION);
  assert.deepEqual(invoke("move_assembly", 1, position, rotation).rotation, [90, 0, 0]);
  const anchored = invoke("anchor_assembly", 2);
  assert.deepEqual([anchored.itemID, anchored.phase, anchored.revision], [f.assemblyID, "anchored", 3]);
  assert.deepEqual(f.saved().spaceState.position, DESTINATION);
});

test("assembly menu capabilities follow completed item and activation state for both actions", t => {
  const f = fixture(t, FIELD_STORAGE, 31);
  const service = new SmartAssemblyService();
  const itemID = f.assemblyID;
  const capabilities = (session = f.session, id = itemID) =>
    unwrapMarshalValue(service.Handle_get_assembly_action_capabilities([id], session));
  const available = { itemID, canRelocate: true, canFit: true, relocationPhase: "anchored", relocationRevision: 0 };
  const blocked = { itemID, canRelocate: false, canFit: false, relocationPhase: null, relocationRevision: null };
  const update = fields => success(inventory.updateInventoryItem(itemID, item => {
    const info = JSON.parse(item.customInfo);
    Object.assign(info.evejsFrontierConstruction, fields);
    return { ...item, customInfo: JSON.stringify(info) };
  }));

  assert.deepEqual(capabilities(), available);
  assert.deepEqual(capabilities(f.observer), blocked);
  assert.deepEqual(capabilities(f.session, 0), { ...blocked, itemID: null });
  update({ assemblyStatus: deployment.ASSEMBLY_STATUS_UNDER_CONSTRUCTION });
  assert.deepEqual(capabilities(), blocked);
  assert.equal(relocation.getAssemblyRelocation(f.session, itemID).success, false);
  update({ assemblyStatus: deployment.ASSEMBLY_STATUS_OFFLINE, activationCompleteAtMs: Date.now() + 60_000 });
  assert.deepEqual(capabilities(), blocked);
  assert.equal(relocation.getAssemblyRelocation(f.session, itemID).errorMsg, "ASSEMBLY_ACTIVATING");
  update({ activationCompleteAtMs: 0 });
  assert.deepEqual(capabilities(), available);
  success(relocation.unanchorAssembly(f.session, itemID, 0));
  assert.deepEqual(capabilities(), { ...available, canFit: false, relocationPhase: "unanchored", relocationRevision: 1 });
});

test("completed Storage relocation depends on World support regardless of item age", t => {
  const f = fixture(t, STORAGE, 32);
  const service = new SmartAssemblyService();
  const capabilities = () => unwrapMarshalValue(
    service.Handle_get_assembly_action_capabilities([f.assemblyID], f.session));
  assert.equal(capabilities().canRelocate, false);
  assert.equal(capabilities().canFit, true);
  t.mock.method(require("../src/services/frontier/suiAssemblySync"), "isSuiAssemblyRelocationSupported",
    typeID => typeID === STORAGE);
  const legacy = capabilities();
  assert.equal(legacy.canRelocate, true);
  success(inventory.updateInventoryItem(f.assemblyID, item => {
    const info = JSON.parse(item.customInfo);
    info.evejsFrontierConstruction.createdAtMs = Date.now();
    return { ...item, customInfo: JSON.stringify(info) };
  }));
  assert.deepEqual(capabilities(), legacy);
});
