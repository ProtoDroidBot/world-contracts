const test = require("node:test");
const assert = require("node:assert/strict");
const database = require("../src/gameStore");
const registry = require("../src/services/inventory/itemTypeRegistry");
const itemStore = require("../src/services/inventory/itemStore");
const runtime = require("../src/space/runtime");
const destiny = require("../src/space/destiny");
const { encodeEntityBall, isFreeBallInteractive } = require("../src/space/destiny/stream/ballEncoding");
const { marshalEncode, marshalDecodeExact } = require("../src/network/tcp/utils/marshal");

const OWNER = 990369041;
const SYSTEM = 39999041;

function fixture(t) {
  registry._setEntriesForTests([
    { typeID: 670, groupID: 29, categoryID: 6, name: "Capsule", radius: 2, volume: 1 },
    { typeID: 97520, groupID: 5128, categoryID: 6, name: "Reiver", radius: 30, volume: 1000 },
    { typeID: 70001, groupID: 53, categoryID: 7, name: "Test fitted module", volume: 1 },
  ]);
  assert.equal(database.write("characters", String(OWNER), { characterID: OWNER, accountId: 1,
    characterName: "Unboarded hull test", corporationID: 1000442, solarSystemID: SYSTEM,
    stationID: null }, { transient: true }).success, true);
  const create = typeID => {
    const result = itemStore.createSpaceItemForCharacter(OWNER, SYSTEM, typeID,
      { position: { x: typeID === 670 ? 0 : 100, y: 0, z: 0 } });
    assert.equal(result.success, true, result.errorMsg);
    return result.data;
  };
  const capsule = create(670), hull = create(97520);
  assert.equal(itemStore.setActiveShipForCharacter(OWNER, capsule.itemID).success, true);
  const fitted = itemStore.grantItemToCharacterLocation(OWNER, hull.itemID, 27, 70001, 1, { singleton: 1 });
  assert.equal(fitted.success, true, fitted.errorMsg);
  const session: Record<string, any> = { characterID: OWNER, charid: OWNER, clientID: OWNER,
    corporationID: 1000442, solarsystemid: SYSTEM, solarsystemid2: SYSTEM,
    shipid: capsule.itemID, shipID: capsule.itemID, socket: { destroyed: false },
    compatibilityProfile: "frontier", sendNotification() { return true; } };
  t.after(() => {
    for (const item of itemStore.listOwnedItems(OWNER)) itemStore.removeInventoryItem(item.itemID, { removeContents: true });
    database.remove("characters", String(OWNER));
    registry._setEntriesForTests();
  });
  const build = item => runtime.buildRuntimeSpaceEntityFromItemRecord(item, SYSTEM, 1000);
  return { capsule, hull, session, build, create };
}

function slimFields(entity) {
  const wire = marshalDecodeExact(marshalEncode(destiny.buildSlimItemDict(entity), { compatibilityProfile: "frontier" }),
    { compatibilityProfile: "frontier" });
  return new Map(wire.entries);
}

function isInteractiveOnNativeWire(entity) {
  return Boolean(encodeEntityBall(entity, { compatibilityProfile: "frontier", clientBuild: 3693609 })[37] & 0x08);
}

test("owned unboarded inventory hulls have no pilot or session while ownership and fitted modules remain intact", t => {
  const f = fixture(t);
  const before = structuredClone(itemStore.findItemById(f.hull.itemID));
  const entity = f.build(f.hull);
  assert.equal(entity.ownerID, OWNER);
  assert.equal(entity.inventoryCharacterID, OWNER);
  assert.equal(entity.pilotCharacterID, 0);
  assert.equal(entity.characterID, 0);
  assert.equal(entity.session, null);
  assert.equal(entity.npcCharacterID, undefined);
  assert.equal(entity.nativeNpc, false);
  assert.deepEqual(entity.modules, [[70001, 27]], "inventory access survives independently of pilot occupancy");
  const slim = slimFields(entity);
  assert.equal(slim.get("ownerID"), OWNER);
  assert.equal(slim.get("charID"), 0);
  // Exact369 CelestialChecker.OfferPilotMenu requires IsInteractive(), while
  // _OfferBoardShipConditions refuses an interactive ball. Owner identity
  // remains public; the native occupancy bit suppresses the Pilot submenu.
  assert.equal(isFreeBallInteractive(entity), false);
  assert.equal(isInteractiveOnNativeWire(entity), false);
  assert.deepEqual(itemStore.findItemById(f.hull.itemID), before, "entity projection never changes the owned hull");
  assert.equal(require("../src/services/character/characterState").getCharacterRecord(OWNER).shipID, f.capsule.itemID);
  assert.equal(f.session.shipid, f.capsule.itemID, "construction or hydration must not board the new hull");
});

test("only the actual active persisted ship retains an offline pilot identity", t => {
  const f = fixture(t);
  const active = f.build({ ...f.capsule, spaceState: { ...f.capsule.spaceState, offlinePersistent: true } });
  assert.equal(active.pilotCharacterID, OWNER);
  assert.equal(active.characterID, 0);
  assert.equal(active.session, null);
  assert.equal(active.offlinePersistent, true);
  assert.equal(isInteractiveOnNativeWire(active), true);
  const inactive = f.build({ ...f.hull, spaceState: { ...f.hull.spaceState, offlinePersistent: true } });
  assert.equal(inactive.pilotCharacterID, 0, "a stale offlinePersistent flag does not occupy a second owned hull");
  assert.equal(inactive.session, null);
  assert.equal(isInteractiveOnNativeWire(inactive), false);
});

test("cold scene restoration preserves every unboarded owned hull without requiring offlinePersistent", t => {
  const f = fixture(t);
  const secondHull = f.create(97520);
  const fitted = itemStore.grantItemToCharacterLocation(OWNER, secondHull.itemID, 27, 70001, 1, { singleton: 1 });
  assert.equal(fitted.success, true, fitted.errorMsg);
  const before = structuredClone(itemStore.listOwnedItems(OWNER));
  assert.equal(f.hull.spaceState.offlinePersistent, false);
  assert.equal(secondHull.spaceState.offlinePersistent, false);

  for (let restart = 0; restart < 2; restart += 1) {
    const scene = new runtime._testing.SolarSystemScene(SYSTEM);
    assert.equal(scene.getEntityByID(f.capsule.itemID), null,
      "the active player's nonpersistent hull still waits for login attachment");
    for (const item of [f.hull, secondHull]) {
      const entity = scene.getEntityByID(item.itemID);
      assert.ok(entity, `owned hull ${item.itemID} must restore on restart ${restart}`);
      assert.equal(entity.ownerID, OWNER);
      assert.equal(entity.inventoryCharacterID, OWNER);
      assert.equal(entity.pilotCharacterID, 0);
      assert.equal(entity.characterID, 0);
      assert.equal(entity.session, null);
      assert.deepEqual(entity.position, item.spaceState.position);
      assert.deepEqual(entity.modules, [[70001, 27]]);
      assert.equal(isInteractiveOnNativeWire(entity), false);
      assert.equal([...scene.dynamicEntities.values()].filter(value => value.itemID === item.itemID).length, 1);
    }
    assert.equal(scene.dynamicEntities.size, 2);
    assert.deepEqual(itemStore.listOwnedItems(OWNER), before,
      "scene reload reads the existing IDs, fittings and positions without rebuilding or changing inventory");
  }
});

test("explicit runtime boarding transfers the sole pilot and retains private inventory ownership", t => {
  const f = fixture(t);
  const previous = runtime._testing.buildShipEntityForTesting(f.session, f.capsule, SYSTEM);
  const target = f.build(f.hull);
  const scene = new runtime._testing.SolarSystemScene(SYSTEM);
  scene.dynamicEntities.set(previous.itemID, previous);
  scene.dynamicEntities.set(target.itemID, target);
  runtime._testing.clearSessionStateFromShipEntityForTesting(previous);
  const boarded = scene.attachSessionToExistingEntity(f.session, f.hull, target,
    { broadcast: false, emitSimClockRebase: false, spawnAsteroidBeltRats: false, skipLegacyStationNormalization: true });
  assert.equal(boarded, target);
  assert.equal(target.session, f.session);
  assert.equal(target.characterID, OWNER);
  assert.equal(target.pilotCharacterID, OWNER);
  assert.equal(target.inventoryCharacterID, OWNER);
  assert.equal(target.ownerID, OWNER);
  assert.equal(slimFields(target).get("charID"), OWNER);
  assert.equal(isInteractiveOnNativeWire(target), true);
  assert.equal(previous.session, null);
  assert.equal(previous.characterID, 0);
  assert.equal(previous.pilotCharacterID, 0);
  assert.equal(slimFields(previous).get("charID"), 0);
  assert.equal(isInteractiveOnNativeWire(previous), false);
  assert.equal(previous.ownerID, OWNER);
});

test("authored native NPC pilot presentation does not inherit the inventory-owner policy", () => {
  const npc = runtime._testing.buildRuntimeShipEntityForTesting({ itemID: 9988400999999, typeID: 670,
    categoryID: 6, ownerID: 500001, characterID: 0, pilotCharacterID: 0,
    nativeNpc: true, npcCharacterID: 1500000041, spaceState: { position: { x: 0, y: 0, z: 0 } } }, SYSTEM);
  // Native NPC metadata is attached by its own spawn controller after the core
  // entity factory; the ship slim serializer must still honor that identity.
  npc.npcCharacterID = 1500000041;
  assert.equal(npc.characterID, 0);
  assert.equal(npc.pilotCharacterID, 0);
  assert.equal(npc.session, null);
  assert.equal(slimFields(npc).get("charID"), 1500000041);
});
