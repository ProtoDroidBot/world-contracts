import assert = require("node:assert/strict");
import test = require("node:test");

// Run against the generated 3712181 catalog using the isolated game-store runner.
process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const Database = require("better-sqlite3");
const config = require("../src/config");
const database = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const deployment = require("../src/services/frontier/deploymentRuntime");
const relocation = require("../src/services/frontier/smartAssemblyRelocationRuntime");
const publication = require("../src/services/frontier/structurePublicationRuntime");
const fieldStorage = require("../src/services/frontier/fieldStorageInventoryRuntime");
const berthing = require("../src/services/frontier/berthingRuntime");
const space = require("../src/space/runtime");
const SmartAssemblyService = require("../src/services/frontier/smartAssemblyService");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const { CREATION_FITTING_FLAG_ID } = require("../src/services/frontier/creationRuntime");

const SYSTEM = 30_000_004;
const FIELD_STORAGE = 87_566;
const REFUGE = 87_160;
const MINI_STORAGE = 88_082;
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

function fixture(t: test.TestContext, typeID: number, index: number) {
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
    evejsFrontierAssemblyFitting: fitting,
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
  // Store the physical fitting graph directly to exercise preservation independently of the fitting UI.
  seed(moduleID, 95302, ownerID, assemblyID, CREATION_FITTING_FLAG_ID, {
    moduleState: { online: false }, customInfo: '{"moduleMarker":1}',
  });
  seed(contentsID, 98212, ownerID, assemblyID, fieldStorage.FIELD_STORAGE_INVENTORY_FLAG, { singleton: 0, quantity: 17 });
  seed(nestedContentsID, 98212, observerID, moduleID, 0, { singleton: 0, quantity: 7 });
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
    assert.ok(scene.getEntityByID(assemblyID));
  }
  loadScene();

  const sqlite = new Database(database._sqliteDbPath, { readonly: true });
  const lookup = sqlite.prepare("SELECT json FROM items WHERE key = ?");
  t.after(() => {
    sqlite.close();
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
    addBlocker() {
      seed(blockerID, FIELD_STORAGE, ownerID, SYSTEM, 0, { spaceState: { systemID: SYSTEM, position: point(10_750) } });
      assert.equal(database.flushAllSync().success, true);
      inventory.resetInventoryStoreForTests();
      success(space.spawnDynamicInventoryEntity(SYSTEM, blockerID, { broadcast: false }));
    },
  };
}

for (const [typeID, label] of [[FIELD_STORAGE, "Field Storage"], [REFUGE, "Refuge"]] as const) {
  test(`${label} relocates the same durable assembly with its fitting graph and contents`, t => {
    const f = fixture(t, typeID, typeID === FIELD_STORAGE ? 1 : 2);
    const previous = f.current();
    const children = [f.moduleID, f.contentsID, f.nestedContentsID];
    const previousChildren = children.map(id => f.saved(id));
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
    assert.equal(publication.isPublished(f.current()), false);
    assert.equal(deployment.readConstructionState(f.current()).assemblyStatus, deployment.ASSEMBLY_STATUS_OFFLINE);
    const storageAccess = { access: { authorized: true, solarSystemID: SYSTEM, inRange: true } };
    if (typeID === FIELD_STORAGE) {
      assert.ok(fieldStorage.validateFieldStorageInventory(f.ownerID, f.assemblyID, storageAccess).errorMsg);
    }

    f.loadScene();
    verify("unanchored", 1, SOURCE, ZERO_ROTATION);
    assert.equal(success(relocation.unanchorAssembly(f.session, f.assemblyID, 0)).replayed, true);
    const beforePreview = f.saved();
    success(relocation.previewAssemblyMove(f.session, f.assemblyID, DESTINATION, MOVE_ROTATION));
    assert.deepEqual(f.saved(), beforePreview, "preview must not persist a pose or change revision");

    f.notices.length = 0;
    success(relocation.moveAssembly(f.session, f.assemblyID, 1, DESTINATION, MOVE_ROTATION));
    verify("unanchored", 2, DESTINATION, [90, 0, 0]);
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
    }
    f.loadScene();
    verify("unanchored", 2, DESTINATION, [90, 0, 0]);
    assert.equal(success(relocation.moveAssembly(f.session, f.assemblyID, 1, DESTINATION, MOVE_ROTATION)).replayed, true);
    assert.equal(relocation.moveAssembly(f.session, f.assemblyID, 1, point(11_400), MOVE_ROTATION).errorMsg,
      "ASSEMBLY_RELOCATION_STALE");

    success(relocation.anchorAssembly(f.session, f.assemblyID, 2));
    verify("anchored", 3, DESTINATION, [90, 0, 0]);
    assert.deepEqual(deployment.readConstructionState(f.current()), deployment.readConstructionState(previous));
    assert.equal(publication.isPublished(f.current()), false);
    if (typeID === FIELD_STORAGE) {
      assert.equal(fieldStorage.validateFieldStorageInventory(f.ownerID, f.assemblyID, storageAccess).item?.itemID, f.assemblyID);
    }
    f.loadScene();
    verify("anchored", 3, DESTINATION, [90, 0, 0]);
    assert.equal(success(relocation.anchorAssembly(f.session, f.assemblyID, 2)).replayed, true);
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

test("Sui-backed assemblies require an opted-in relocation deployment", t => {
  const f = fixture(t, MINI_STORAGE, 4);
  assert.equal(relocation.unanchorAssembly(f.session, f.assemblyID, 0).errorMsg,
    "ASSEMBLY_RELOCATION_UNSUPPORTED_TYPE");
});

test("a failed durable move leaves the saved revision and both scene views at the original pose", t => {
  const f = fixture(t, FIELD_STORAGE, 6);
  success(relocation.unanchorAssembly(f.session, f.assemblyID, 0));
  const originalItem = f.saved();
  const originalUpdate = inventory.updateInventoryItem;
  t.mock.method(inventory, "updateInventoryItem", (itemID, updater, options) => (
    itemID === f.assemblyID && options?.durable
      ? { success: false, errorMsg: "WRITE_ERROR" }
      : originalUpdate(itemID, updater, options)
  ));
  f.notices.length = 0;
  assert.equal(relocation.moveAssembly(f.session, f.assemblyID, 1, DESTINATION, MOVE_ROTATION).errorMsg,
    "ASSEMBLY_RELOCATION_PERSIST_FAILED");
  assert.deepEqual(f.saved(), originalItem);
  assert.equal(success(relocation.getAssemblyRelocation(f.session, f.assemblyID)).revision, 1);
  assert.deepEqual(f.entity().position, SOURCE);
  assert.deepEqual(ballUpdatesFor(f.notices, f.ownerID), []);
  assert.deepEqual(ballUpdatesFor(f.notices, f.observerID), []);
});

test("an exact move retry repairs a failed scene broadcast without another durable move", t => {
  const f = fixture(t, FIELD_STORAGE, 8);
  success(relocation.unanchorAssembly(f.session, f.assemblyID, 0));
  const broadcast = f.scene.broadcastAddBalls.bind(f.scene);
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
  assert.equal(f.scene.pendingNativeBallReplacements.has(f.assemblyID), false);
  const saved = f.saved();
  assert.deepEqual(saved.spaceState.position, DESTINATION);

  const retry = success(relocation.moveAssembly(f.session, f.assemblyID, 1, DESTINATION, MOVE_ROTATION));
  assert.deepEqual([retry.itemID, retry.revision, retry.replayed], [f.assemblyID, 2, true]);
  const expectedReplacement = { ids: [f.assemblyID], position: DESTINATION, replaceExisting: true };
  assert.deepEqual(replacements, [expectedReplacement, expectedReplacement]);
  assert.equal(f.scene.pendingNativeBallReplacements.get(f.assemblyID).entity, f.entity());
  assert.deepEqual(f.saved(), saved);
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
