"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const database = require("../src/gameStore");
const config = require("../src/config");
const reference = require("../src/services/_shared/referenceData");
const registry = require("../src/services/inventory/itemTypeRegistry");
const readRows = reference.readStaticRows;
const OWNER = 990369061, OTHER = 990369062, SYSTEM = 30000004;
test.mock.method(reference, "readStaticRows", table => {
  if (table === reference.TABLE.CREATION_TEMPLATES) return [{ typeID: 97520,
    parts: { 0: { type_id: 79001, position: [0, 0, 0], rotation: [0, 0, 0, 1] } },
    interior_modules: [{ type_id: 70001, part_id: 0, position: [0, 0, 0], rotation: [0, 0, 0], hardpoints: [] }] }];
  if (table === reference.TABLE.CREATION_MODULES) return [{ typeID: 70001, behavior: "generic" }];
  if (table === reference.TABLE.CREATION_PARTS) return [{ typeID: 79001 }];
  return readRows(table);
});
const inventory = require("../src/services/inventory/itemStore");
const characterState = require("../src/services/character/characterState");
const creation = require("../src/services/frontier/creationRuntime");
const staticCreation = require("../src/services/frontier/creationStaticData");
const runtime = require("../src/space/runtime");
const { getEntityCollisionRadius } = require("../src/space/destiny/simulation/collisions");
const transitions = require("../src/space/transitions");
const worldData = require("../src/space/worldData");
const CreationService = require("../src/services/frontier/creationService");

function fixture(t, clientBuild = 3693609) {
  const beforeConfig = [config.clientBuild, config.clientCompatibilityProfile];
  config.clientBuild = clientBuild; config.clientCompatibilityProfile = "frontier";
  registry._setEntriesForTests([
    { typeID: 670, groupID: 29, categoryID: 6, name: "Capsule", volume: 1, radius: 2 },
    { typeID: 97520, groupID: 5128, categoryID: 6, name: "Reiver", volume: 1000, radius: 30 },
    { typeID: 70001, groupID: 5000, categoryID: 66, name: "Interior", volume: 1 },
    { typeID: 98214, groupID: 18, categoryID: 4, name: "Construction material", volume: 0.01 },
  ]);
  staticCreation.resetCreationStaticDataForTests();
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 1700000000000 });
  for (const id of [OWNER, OTHER]) assert.equal(database.write("characters", String(id), {
    characterID: id, accountId: 1, characterName: `Boarding ${id}`, corporationID: 1000442,
    solarSystemID: SYSTEM, stationID: null,
  }, { transient: true }).success, true);
  function create(typeID, ownerID = OWNER, x = 100) {
    // Keep the fixture outside the real system's star when using generated data.
    const position = { x, y: 200_000_000_000, z: 300_000_000_000 };
    const result = inventory.createSpaceItemForCharacter(ownerID, SYSTEM, typeID, { position });
    assert.equal(result.success, true, result.errorMsg); return result.data;
  }
  const capsule = create(670, OWNER, 0), hull = create(97520), second = create(97520, OWNER, 200), third = create(97520, OWNER, 300);
  const cargo = inventory.grantItemToCharacterLocation(OWNER, capsule.itemID, 5, 98214, 17, { singleton: 0 });
  assert.equal(cargo.success, true, cargo.errorMsg);
  assert.equal(inventory.setActiveShipForCharacter(OWNER, capsule.itemID).success, true);
  const notices = [], changes = [];
  const session: Record<string, any> = { characterID: OWNER, charid: OWNER, accountID: 1,
    clientID: OWNER, corporationID: 1000442, shipid: capsule.itemID, shipID: capsule.itemID,
    solarsystemid: SYSTEM, solarsystemid2: SYSTEM, compatibilityProfile: "frontier",
    socket: { destroyed: false, destroy() { this.destroyed = true; } },
    sendNotification(...args) { notices.push(args); return true; },
    sendSessionChange(...args) { changes.push(args); return true; },
  };
  const previousScene = runtime.scenes.get(SYSTEM);
  const scene = new runtime._testing.SolarSystemScene(SYSTEM);
  runtime.scenes.set(SYSTEM, scene);
  const oldEntity = scene.attachSession(session, capsule, { broadcast: false, initialStateSent: true,
    initialBallparkVisualsSent: true, initialBallparkClockSynced: true, beyonceBound: true,
    emitSimClockRebase: false, spawnAsteroidBeltRats: false });
  assert.ok(oldEntity);
  session._space.visibleDynamicEntityIDs = new Set([hull.itemID, second.itemID, third.itemID]);
  t.after(() => {
    if (previousScene) runtime.scenes.set(SYSTEM, previousScene); else runtime.scenes.delete(SYSTEM);
    for (const owner of [OWNER, OTHER]) {
      for (const item of inventory.listOwnedItems(owner)) inventory.removeInventoryItem(item.itemID, { removeContents: true });
      database.remove("characters", String(owner));
    }
    staticCreation.resetCreationStaticDataForTests(); registry._setEntriesForTests();
    [config.clientBuild, config.clientCompatibilityProfile] = beforeConfig;
  });
  return { capsule, hull, second, third, session, scene, oldEntity, notices, changes, create, service: new CreationService() };
}

function assertCreationError(fn, reason) {
  assert.throws(fn, error => {
    const header = error.machoErrorResponse && error.machoErrorResponse.payload.header;
    return header && header[0].value === "frontier.creation.common.errors.CreationError" && header[1][0] === reason;
  });
}

function hullOwnershipAndFittings(item) {
  // Reattaching the session can wake the scene and advance ordinary physics
  // and thermal state. Boarding must preserve the durable hull identity and
  // authored fittings independently of that simulation catch-up.
  const { spaceState, conditionState, ...identity } = item;
  return identity;
}

function assertNativeCreationBoarding(t, clientBuild) {
  const f = fixture(t, clientBuild), target = f.scene.getEntityByID(f.hull.itemID), other = f.scene.getEntityByID(f.second.itemID);
  assert.equal(target.pilotCharacterID, 0); assert.equal(other.pilotCharacterID, 0);
  const modulesBefore = structuredClone(inventory.listContainerItems(OWNER, f.hull.itemID));
  assert.ok(modulesBefore.length > 0);
  const cargoBefore = structuredClone(inventory.listContainerItems(OWNER, f.capsule.itemID));
  const otherHullsBefore = structuredClone([f.second, f.third].map(item => ({
    hull: hullOwnershipAndFittings(inventory.findItemById(item.itemID)),
    contents: inventory.listContainerItems(OWNER, item.itemID),
  })));
  assert.equal(f.service.Handle_take_command([f.hull.itemID], f.session), true);
  assert.equal(characterState.getCharacterRecord(OWNER).shipID, f.hull.itemID);
  assert.equal(f.session.shipid, f.hull.itemID); assert.equal(f.session.shipID, f.hull.itemID);
  assert.equal(f.session._space.shipID, f.hull.itemID);
  assert.ok(f.changes.some(([delta]) => delta.shipid && delta.shipid[1] === f.hull.itemID), "native session receives shipid handoff");
  assert.equal(target.session, f.session); assert.equal(target.pilotCharacterID, OWNER); assert.equal(target.characterID, OWNER);
  assert.equal(target.ownerID, OWNER); assert.equal(target.inventoryCharacterID, OWNER);
  assert.equal(f.oldEntity.session, null); assert.equal(f.oldEntity.pilotCharacterID, 0); assert.equal(f.oldEntity.characterID, 0);
  assert.equal(f.scene.getEntityByID(f.capsule.itemID), f.oldEntity, "abandoned capsule remains in space");
  assert.equal(inventory.findItemById(f.capsule.itemID).ownerID, OWNER);
  assert.equal(inventory.findItemById(f.capsule.itemID).locationID, SYSTEM);
  assert.deepEqual(inventory.listContainerItems(OWNER, f.capsule.itemID), cargoBefore, "no capsule contents are deleted or transferred");
  for (const item of [f.second, f.third]) {
    const entity = f.scene.getEntityByID(item.itemID);
    assert.equal(entity.pilotCharacterID, 0); assert.equal(entity.session, null);
  }
  assert.deepEqual([f.second, f.third].map(item => ({
    hull: hullOwnershipAndFittings(inventory.findItemById(item.itemID)),
    contents: inventory.listContainerItems(OWNER, item.itemID),
  })), otherHullsBefore);
  assert.equal([...f.scene.dynamicEntities.values()].filter(entity => entity.pilotCharacterID === OWNER).length, 1);
  assert.deepEqual(inventory.listContainerItems(OWNER, f.hull.itemID), modulesBefore);
  assert.equal(creation.readCreationState(inventory.findItemById(f.hull.itemID)).modules.length, modulesBefore.length);
}

for (const clientBuild of [3693609, 3712181]) {
  test(`${clientBuild} native take_command hands off the ship and preserves capsule cargo`, t => {
    assertNativeCreationBoarding(t, clientBuild);
  });
}

test("3712181 Reiver boarding preserves both ships' positions beside a nonphysical marker", t => {
  const targetPosition = { x: 100_000_000_000, y: 200_000_000_000, z: 300_000_000_000 };
  const shipSeparation = 90;
  const capsulePosition = { ...targetPosition, x: targetPosition.x - shipSeparation };
  const anchorPosition = { ...targetPosition, z: targetPosition.z - 101_500 };
  t.mock.method(worldData, "getStationsForSystem", () => [{
    stationID: 64000001,
    solarSystemID: SYSTEM,
    stationTypeID: 85226,
    stationName: "Keep",
    position: anchorPosition,
    radius: 33_811,
  }]);
  t.mock.method(worldData, "getCelestialsForSystem", () => [{
    itemID: 412000001,
    solarSystemID: SYSTEM,
    typeID: 88163,
    kind: "lagrangePoint",
    itemName: "P1 L1",
    position: anchorPosition,
    radius: 105_000,
  }]);

  const f = fixture(t, 3712181);
  const target = f.scene.getEntityByID(f.hull.itemID);
  for (const [entity, position] of [[target, targetPosition], [f.oldEntity, capsulePosition]]) {
    const ship = inventory.findShipItemById(entity.itemID);
    const moved = inventory.moveShipToSpace(entity.itemID, SYSTEM, {
      ...ship.spaceState,
      position,
      targetPoint: position,
    });
    assert.equal(moved.success, true, moved.errorMsg);
    entity.position = { ...position };
    entity.targetPoint = { ...position };
    f.scene.reconcileEntityPublicGrid(entity);
    f.scene.reconcileEntityBubble(entity);
  }
  assert.ok(target.radius + f.oldEntity.radius < shipSeparation);

  assert.equal(f.service.Handle_take_command([f.hull.itemID], f.session), true);
  assert.equal(f.scene.getShipEntityForSession(f.session), target);
  assert.deepEqual(target.position, targetPosition);
  assert.deepEqual(inventory.findShipItemById(f.hull.itemID).spaceState.position, targetPosition);
  assert.equal(f.oldEntity.session, null);
  assert.deepEqual(f.oldEntity.position, capsulePosition);
});

test("3712181 Reiver boarding sends the pilot the position that clears a solid overlap", t => {
  const f = fixture(t, 3712181);
  const target = f.scene.getEntityByID(f.hull.itemID);
  const targetRadius = getEntityCollisionRadius(target);
  const obstacleRadius = 50;
  assert.ok(targetRadius > 0);
  const obstaclePosition = {
    ...target.position,
    x: target.position.x + obstacleRadius + targetRadius / 2,
  };
  assert.equal(f.scene.addStaticEntity({
    kind: "station",
    itemID: 912000001,
    position: obstaclePosition,
    radius: obstacleRadius,
  }), true);

  assert.equal(f.service.Handle_take_command([f.hull.itemID], f.session), true);
  assert.equal(f.scene.getShipEntityForSession(f.session), target);
  const { x, y, z } = target.position;
  assert.ok(Math.hypot(x - obstaclePosition.x, y - obstaclePosition.y, z - obstaclePosition.z) >=
    obstacleRadius + targetRadius);
  assert.deepEqual(inventory.findShipItemById(f.hull.itemID).spaceState.position, target.position);

  const correction = f.notices.filter(([name]) => name === "DoDestinyUpdate")
    .flatMap(([, , payload]) => payload[0].items.map(([, action]) => action))
    .find(([name, args]) => name === "SetBallPosition" && Number(args[0]) === f.hull.itemID);
  assert.ok(correction, "the boarding pilot received a position correction");
  assert.deepEqual(correction[1].slice(1).map(coordinate => coordinate.value), [x, y, z]);
});

for (const { behavior, destroyed, reuseLiveCapsule } of [
  { behavior: "manual eject clears the surviving hull", destroyed: false, reuseLiveCapsule: false },
  { behavior: "destruction eject stays at the destroyed hull", destroyed: true, reuseLiveCapsule: false },
  { behavior: "manual eject relocates an existing capsule to the departing hull", destroyed: false, reuseLiveCapsule: true },
]) {
  test(`3712181 ${behavior}`, t => {
    const f = fixture(t, 3712181);
    assert.equal(f.service.Handle_take_command([f.hull.itemID], f.session), true);
    const hull = f.scene.getShipEntityForSession(f.session);
    const departurePosition = { ...hull.position };
    if (reuseLiveCapsule) {
      const stalePosition = { ...departurePosition, x: departurePosition.x + 6000 };
      const capsule = f.scene.getEntityByID(f.capsule.itemID);
      assert.equal(capsule.session, null);
      capsule.position = { ...stalePosition };
      capsule.targetPoint = { ...stalePosition };
      capsule.airNpeOwnerCharacterID = OWNER;
      capsule.airNpeInstanceID = 912000003;
      f.scene.reconcileEntityPublicGrid(capsule);
      f.scene.reconcileEntityBubble(capsule);
      const savedCapsule = inventory.findShipItemById(capsule.itemID);
      assert.equal(inventory.moveShipToSpace(capsule.itemID, SYSTEM, {
        ...savedCapsule.spaceState,
        position: stalePosition,
        targetPoint: stalePosition,
      }).success, true);
    } else {
      assert.equal(f.scene.removeDynamicEntity(f.capsule.itemID, { broadcast: false }).success, true);
    }
    assert.equal(f.scene.addStaticEntity(runtime._testing.buildStaticCelestialEntityForTesting({
      itemID: 912000002,
      typeID: 88163,
      kind: "lagrangePoint",
      radius: 105_000,
      position: departurePosition,
    })), true);

    const result = destroyed
      ? transitions.ejectSessionForShipDestruction(f.session, {
          sendAbandonedShipSlimToVictim: false,
          refreshAbandonedShipViewForVictim: false,
          syncAllSessionsVisibilityAfterSwap: false,
          sendEjectSpecialFx: false,
          beforeSameSceneShipSwapNotificationPlanFlush({ scene, abandonedShipEntity }) {
            assert.equal(scene.getEntityByID(hull.itemID), abandonedShipEntity);
            return scene.removeDynamicEntity(hull.itemID, { broadcast: false });
          },
        })
      : transitions.ejectSession(f.session);
    assert.equal(result.success, true, result.errorMsg);

    const capsule = f.scene.getShipEntityForSession(f.session);
    assert.equal(capsule.itemID, f.capsule.itemID);
    assert.equal(capsule.airNpeInstanceID, undefined);
    assert.deepEqual(inventory.findShipItemById(capsule.itemID).spaceState.position, capsule.position);
    if (destroyed) {
      assert.deepEqual(capsule.position, departurePosition);
      assert.equal(f.scene.getEntityByID(hull.itemID), null);
    } else {
      const separation = Math.hypot(
        capsule.position.x - departurePosition.x,
        capsule.position.y - departurePosition.y,
        capsule.position.z - departurePosition.z,
      );
      assert.ok(separation >= hull.radius + capsule.radius);
      assert.ok(separation < hull.radius + capsule.radius + 10,
        `capsule should spawn next to the departing hull, got ${separation} m`);
      assert.equal(f.scene.getEntityByID(hull.itemID), hull);
    }
  });
}

test("exact369 take_command rejects unknown, foreign and non-Creation ships before invoking a transition", t => {
  const f = fixture(t), foreign = f.create(97520, OTHER);
  const call = t.mock.method(transitions, "boardSpaceShip", () => { throw new Error("must not transition"); });
  const before = structuredClone(inventory.getAllItems());
  for (const id of [0, 9988400999999, foreign.itemID, f.capsule.itemID]) {
    assertCreationError(() => f.service.Handle_take_command([id], f.session), "CreationError_UnknownCreation");
  }
  assert.equal(call.mock.callCount(), 0); assert.deepEqual(inventory.getAllItems(), before);
  assert.equal(characterState.getCharacterRecord(OWNER).shipID, f.capsule.itemID);
});

test("exact369 take_command retains real range, occupancy, scene and system guards with thrown native errors", t => {
  const f = fixture(t), target = f.scene.getEntityByID(f.hull.itemID), before = structuredClone(inventory.getAllItems());
  const board = transitions.boardSpaceShip, results = [];
  t.mock.method(transitions, "boardSpaceShip", (...args) => { const result = board(...args); results.push(result); return result; });
  const deny = () => {
    assertCreationError(() => f.service.Handle_take_command([f.hull.itemID], f.session), "CreationError_AccessDenied");
    assert.equal(f.session.shipid, f.capsule.itemID);
    assert.equal(characterState.getCharacterRecord(OWNER).shipID, f.capsule.itemID);
    assert.deepEqual(inventory.getAllItems(), before); assert.equal(f.changes.length, 0);
  };
  const oldPosition = { ...target.position };
  target.position = { ...f.oldEntity.position, y: f.oldEntity.position.y + 7000 };
  f.scene.reconcileEntityPublicGrid(target); f.scene.reconcileEntityBubble(target);
  assert.equal(f.scene.canSessionSeeDynamicEntity(f.session, target), true, "range test remains on the visible grid");
  deny(); assert.equal(results.at(-1).errorMsg, "TOO_FAR_AWAY");
  target.position = oldPosition;
  f.scene.reconcileEntityPublicGrid(target); f.scene.reconcileEntityBubble(target);
  target.pilotCharacterID = OTHER; deny(); target.pilotCharacterID = 0;
  target.session = { characterID: OTHER }; deny(); target.session = null;
  f.scene.dynamicEntities.delete(f.hull.itemID); deny(); f.scene.dynamicEntities.set(f.hull.itemID, target);
  const oldSpace = f.session._space; f.session._space = null; deny(); f.session._space = oldSpace;
  // A visible runtime projection never overrides the canonical item's system.
  const moved = inventory.updateInventoryItem(f.hull.itemID, item => ({ ...item, locationID: SYSTEM + 1 }));
  assert.equal(moved.success, true);
  assertCreationError(() => f.service.Handle_take_command([f.hull.itemID], f.session), "CreationError_AccessDenied");
  assert.equal(f.session.shipid, f.capsule.itemID);
});

test("a failed boarding transition never returns a success acknowledgement to the native session manager", t => {
  const f = fixture(t), before = structuredClone(inventory.getAllItems());
  const stub = t.mock.method(transitions, "boardSpaceShip", () => ({ success: false, errorMsg: "BOARD_IN_PROGRESS" }));
  assertCreationError(() => f.service.Handle_take_command([f.hull.itemID], f.session), "CreationError_AccessDenied");
  stub.mock.restore();
  const failed = t.mock.method(transitions, "boardSpaceShip", () => ({ success: false, errorMsg: "BOARD_EGO_VISIBILITY_HANDOFF_FAILED" }));
  assertCreationError(() => f.service.Handle_take_command([f.hull.itemID], f.session), "CreationError_Generic");
  failed.mock.restore();
  t.mock.method(transitions, "boardSpaceShip", () => { throw new Error("injected transition exception"); });
  assertCreationError(() => f.service.Handle_take_command([f.hull.itemID], f.session), "CreationError_Generic");
  assert.deepEqual(inventory.getAllItems(), before);
  assert.equal(f.session.shipid, f.capsule.itemID); assert.equal(f.changes.length, 0);
});

test("historical profiles preserve their existing take_command result without invoking new boarding behavior", t => {
  const f = fixture(t), call = t.mock.method(transitions, "boardSpaceShip", () => { throw new Error("legacy changed"); });
  for (const [build, profile] of [[3640684, "frontier"], [3693609, "legacy"]]) {
    config.clientBuild = build; config.clientCompatibilityProfile = profile;
    assert.equal(f.service.Handle_take_command([f.hull.itemID], f.session), true);
    assert.equal(f.service.Handle_take_command([0], f.session), false);
    assert.equal(f.session.shipid, f.capsule.itemID);
  }
  assert.equal(call.mock.callCount(), 0);
});
