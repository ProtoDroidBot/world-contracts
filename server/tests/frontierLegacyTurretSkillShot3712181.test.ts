import assert = require("node:assert/strict");
import test = require("node:test");

const TARGET = process.env.EVEJS_CLIENT_BUILD === "3712181";
const AIM = [1, 0, 0];
const REFLEX = 87847;
const SYSTEM = 30000004;

test("3712181 assigns every legacy turret its authored Skillshot effect", { skip: !TARGET }, () => {
  const { LEGACY_CREATION_TURRET_TYPE_IDS } = require("../src/services/frontier/legacyCreationBoxes3712181");
  const { getLegacyTurretSkillShotProfile } = require("../src/services/frontier/legacyTurretSkillShot3712181");
  const counts = {};
  for (const typeID of LEGACY_CREATION_TURRET_TYPE_IDS) {
    const profile = getLegacyTurretSkillShotProfile(typeID);
    assert.ok(profile, `missing legacy Skillshot profile for ${typeID}`);
    counts[profile.activationEffectID] = (counts[profile.activationEffectID] ?? 0) + 1;
    assert.equal(profile.mode, [67, 6995].includes(profile.activationEffectID) ? "held_beam" : "single_shot");
  }
  assert.deepEqual(counts, { 10: 20, 34: 117, 67: 7, 6995: 15, 8037: 1 });
  assert.equal(getLegacyTurretSkillShotProfile(95317), null, "a native held beam retains its profile");
  assert.equal(getLegacyTurretSkillShotProfile(91205), null, "a low-slot box cannot fire");
});

function fixture(typeID: number, chargeTypeID: number, slot: number, timeDilation = 1, quantity = 3, useRealResources = false) {
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const { SkillShotRuntime } = require("../src/services/frontier/skillShotRuntime");
  const { getLegacyTurretSkillShotProfile } = require("../src/services/frontier/legacyTurretSkillShot3712181");
  const { buildWeaponModuleSnapshot } = require("../src/space/combat/weaponDogma");
  const { skillShotInterop } = require("../src/space/runtime");
  const profile = getLegacyTurretSkillShotProfile(typeID);
  const shipID = 299878900 + slot * 10;
  const ownerID = 140971900 + slot;
  const moduleID = shipID + 1;
  const chargeID = shipID + 2;
  const highSlot = 27;
  const entity = (itemID, kind, x, y = 0) => ({
    itemID, kind, bubbleID: 1, systemID: SYSTEM, position: { x, y, z: 0 },
    radius: 20, velocity: { x: 0, y: 0, z: 0 }, signatureRadius: 1000, structureHP: 10000,
  });
  const notices = [];
  const session = {
    characterID: ownerID, shipid: shipID, clientBuild: 3712181, compatibilityProfile: "frontier",
    _space: { shipID, systemID: SYSTEM, simFileTime: 134000000000000000n },
    sendNotification(name, idType, payload) { notices.push({ name, idType, payload }); },
  };
  const source = { ...entity(shipID, "ship", 0), session, ownerID, typeID: REFLEX,
    capacitorCapacity: 1000, capacitorChargeRatio: 1 };
  const target = entity(shipID + 3, profile.mining ? "asteroid" : "ship", 1500);
  const arcTarget = entity(shipID + 4, "ship", 2200, 600);
  const candidates = [source, target, arcTarget];

  database.ensureTable("items");
  function seed(itemID, typeID, locationID, flagID, extra = {}) {
    const item = inventory.buildInventoryItem({
      itemID, typeID, ownerID, locationID, flagID, singleton: 1, moduleState: { online: true }, ...extra,
    });
    assert.equal(database.write("items", `/${itemID}`, item).success, true);
  }
  seed(shipID, REFLEX, SYSTEM, 0, { conditionState: { charge: 1 } });
  seed(moduleID, typeID, shipID, highSlot);
  if (chargeTypeID) seed(chargeID, chargeTypeID, shipID, highSlot, { singleton: 0, quantity });
  inventory.resetInventoryStoreForTests();

  const capDebits = [], ammoDebits = [], crystalDebits = [], damage = [], effects = [], mining = [];
  const start = 1_800_000_000_000;
  let now = start;
  const schedule = new Map<number, { when: number; callback: () => void }>();
  let nextTimer = 0;
  const scene = {
    getCurrentSimTimeMs: () => start + (now - start) * timeDilation,
    broadcastSpecialFx(id, guid, options) { effects.push({ id, guid, options }); },
  };
  const interop = {
    getEntityRuntimeModuleItem: (_source, requestedID) =>
      requestedID === moduleID ? inventory.findItemById(moduleID) : null,
    getEntityRuntimeLoadedCharge: () => chargeTypeID ? inventory.findItemById(chargeID) : null,
    isEffectivelyOnlineModule: () => true,
    buildWeaponSnapshotForEntity: (_source, moduleItem, chargeItem, { shipItem }) =>
      buildWeaponModuleSnapshot({ shipItem, moduleItem, chargeItem }),
    getEntityCapacitorAmount: () => 1000,
    consumeEntityCapacitor: (_source, amount) => { capDebits.push(amount); return true; },
    consumeLegacyTurretResources: (entity, moduleItem, chargeItem, amount, when) => {
      if (useRealResources) return skillShotInterop.consumeLegacyTurretResources(entity, moduleItem, chargeItem, amount, when);
      const result = inventory.consumeInventoryItemQuantity(chargeItem.itemID, 1);
      if (result.success) {
        capDebits.push(amount);
        ammoDebits.push([moduleItem.itemID, chargeItem.itemID]);
      }
      return result;
    },
    applyCrystalVolatilityDamage: (_scene, _source, moduleItem, chargeItem) => {
      crystalDebits.push([moduleItem.itemID, chargeItem.itemID]); return { success: true };
    },
    applySkillShotUtilityHit: (args) => {
      if (!profile.mining) return { matched: false };
      mining.push([args.targetEntity.itemID, args.chargeItem?.typeID ?? null]); return { matched: true, success: true };
    },
    applyWeaponDamageToTarget: (_scene, _source, target, shotDamage) => {
      const applied = Object.values<number>(shotDamage).reduce((sum, value) => sum + value, 0);
      damage.push({ targetID: target.itemID, applied });
      return { damageResult: { applied } };
    },
    getAppliedDamageAmount: result => result?.applied ?? 0,
  };
  const runtime = new SkillShotRuntime({
    getSpaceRuntime: () => ({ skillShotInterop: interop, getSceneForSession: () => scene, getEntity: () => source }),
    collision: {
      getSceneCollisionCandidates: () => candidates,
      canEntitiesCollide: (left, right) => left !== right,
      getEntityCollisionRadius: row => row.radius,
      findSweptEntityCollision: (_a, candidate, start, end) =>
        candidate.position.y === 0 && candidate.position.x >= start.x && candidate.position.x <= end.x
          ? { fraction: (candidate.position.x - start.x) / (end.x - start.x) } : null,
    },
    now: () => now,
    schedule(callback, delay) { const id = ++nextTimer; schedule.set(id, { when: now + delay, callback }); return id; },
    clearTimer(id) { schedule.delete(id); },
  });
  function advance(ms) {
    const limit = now + ms;
    for (;;) {
      const next = [...schedule].filter(([, entry]) => entry.when <= limit)
        .sort(([, left], [, right]) => left.when - right.when)[0];
      if (!next) break;
      schedule.delete(next[0]);
      now = next[1].when;
      next[1].callback();
    }
    now = limit;
  }
  return {
    advance, ammoDebits, arcTarget, capDebits, chargeID, crystalDebits, damage, database,
    effects, inventory, mining, moduleID, notices, runtime, session, shipID, source, target,
    addObstruction(x) { const obstruction = entity(shipID + 5, "ship", x); candidates.push(obstruction); return obstruction; },
    now: () => now,
    fire: () => runtime.beginFire(session, [[moduleID, AIM]]),
  };
}

test("3712181 ammoless legacy mining pays at the authored cycle and requires held heartbeat", { skip: !TARGET }, () => {
  const f = fixture(73196, 0, 1);
  const began = f.runtime.beginHeldBeam(f.session, [[f.moduleID, AIM]]);
  assert.equal(began.success, true, began.errorMsg);
  assert.equal(began.data.tFirstCycleMs, f.now() + 10000);
  for (let interval = 0; interval < 2; interval += 1) {
    f.advance(4000);
    assert.equal(f.mining.length, 0);
    assert.equal(f.runtime.heldBeamAimUpdate(f.session, [[f.moduleID, AIM]]).data.updated, 1);
  }
  f.advance(2000);
  assert.deepEqual(f.mining, [[f.target.itemID, null]]);
  assert.equal(f.capDebits.length, 1);
  assert.deepEqual(f.ammoDebits, []);
  assert.deepEqual(f.damage, []);
  f.advance(3000);
  assert.equal(f.runtime.isModuleFiring(f.session, f.moduleID), false);
  assert.equal(f.effects.at(-1).options.active, false);
  f.advance(10000);
  assert.equal(f.mining.length, 1);
});

test("3712181 uses authored Vorton application and chain behind an aimed impact", { skip: !TARGET }, () => {
  const f = fixture(79157, 79173, 2);
  const fired = f.fire();
  assert.equal(fired.success, true, fired.errorMsg);
  assert.deepEqual(f.damage.map(hit => hit.targetID), [f.target.itemID, f.arcTarget.itemID]);
  assert.ok(f.damage.every(hit => hit.applied > 0));
  assert.equal(f.ammoDebits.length, 1);
  assert.equal(f.capDebits[0], 135);
  assert.equal(f.effects[0].guid, "effects.SkillShotWeapon");
});

test("3712181 held Energy Lances spool on consecutive hits and reset on aim loss or release", { skip: !TARGET }, () => {
  const f = fixture(81656, 81658, 3, 1, 6);
  const aim = [[f.moduleID, AIM]];
  const first = f.runtime.beginHeldBeam(f.session, aim);
  assert.equal(first.success, true, first.errorMsg);
  f.advance(0);
  f.advance(3001);
  assert.equal(f.damage.length, 2);
  assert.ok(f.damage[1].applied > f.damage[0].applied);
  assert.equal(f.runtime.heldBeamAimUpdate(f.session, [[f.moduleID, [0, 1, 0]]]).data.updated, 1);
  assert.equal(f.runtime.heldBeamAimUpdate(f.session, aim).data.updated, 1);
  f.advance(3000);
  assert.equal(f.damage[2].applied, f.damage[0].applied);
  assert.equal(f.runtime.endHeldBeam(f.session, f.moduleID).data.ended, true);
  assert.equal(f.runtime.beginHeldBeam(f.session, aim).errorMsg, "MODULE_REACTIVATING");
  f.advance(3000);
  assert.equal(f.runtime.beginHeldBeam(f.session, aim).success, true);
  f.advance(0);
  assert.equal(f.damage[3].applied, f.damage[0].applied);
});

test("3712181 conventional aimed fire strikes the first ship on the ray and commits resources together", { skip: !TARGET }, t => {
  const f = fixture(92402, 82126, 4, 1, 3, true);
  const blocker = f.addObstruction(700);

  const beforeCommit = f.database.commitAtomicRowWrites;
  const rejectedCommit = t.mock.method(f.database, "commitAtomicRowWrites", () =>
    ({ success: false, errorMsg: "INJECTED_ATOMIC_FAILURE" }));
  try {
    f.fire();
    assert.equal(rejectedCommit.mock.callCount(), 1);
    assert.equal(f.inventory.findItemById(f.chargeID).stacksize, 3);
    assert.equal(f.inventory.findShipItemById(f.shipID).conditionState.charge, 1);
    assert.equal(f.source.capacitorChargeRatio, 1);
    assert.deepEqual(f.damage, []);
    assert.deepEqual(f.effects, []);
    assert.deepEqual(f.notices.map(note => note.name), ["OnSkillShotFailed"]);
  } finally {
    rejectedCommit.mock.restore();
  }
  assert.equal(f.database.commitAtomicRowWrites, beforeCommit);

  assert.equal(f.fire().success, true);
  assert.deepEqual(f.damage.map(hit => hit.targetID), [blocker.itemID]);
  assert.equal(f.effects[0].options.graphicInfo.resolvedTargetBallID, blocker.itemID);
  assert.equal(f.inventory.findItemById(f.chargeID).stacksize, 2);
  assert.equal(f.inventory.findShipItemById(f.shipID).conditionState.charge, 0.9997);
  const chargeRow = f.notices.find(note => note.name === "OnItemChange").payload[0].fields;
  assert.deepEqual(chargeRow.itemID, [f.shipID, 27, 82126]);
  assert.equal(chargeRow.stacksize, 2);
  const chargeNotice = f.notices.find(note => note.name === "OnModuleAttributeChanges" &&
    Array.isArray(note.payload[0]?.items[0]?.[2]));
  const change = chargeNotice.payload[0].items[0];
  assert.deepEqual(change[2], chargeRow.itemID);
  assert.equal(change[5], 2);
  assert.equal(change[6], 3);
});

test("3712181 Threader requires authored Mining Gel and follows scene simulation time", { skip: !TARGET }, () => {
  const f = fixture(88425, 88426, 5, 0.1, 1);
  const aim = [[f.moduleID, AIM]];
  const began = f.runtime.beginHeldBeam(f.session, aim);
  assert.equal(began.success, true, began.errorMsg);
  // 24 wall seconds are 2.4 simulation seconds. No resources or yield are due.
  for (let interval = 0; interval < 6; interval += 1) {
    f.advance(4000);
    f.runtime.heldBeamAimUpdate(f.session, aim);
  }
  assert.deepEqual(f.capDebits, []);
  assert.deepEqual(f.mining, []);
  f.advance(4000);
  f.runtime.heldBeamAimUpdate(f.session, aim);
  f.advance(2100);
  assert.deepEqual(f.mining, [[f.target.itemID, 88426]]);
  assert.deepEqual(f.crystalDebits, [[f.moduleID, f.chargeID]]);
  assert.deepEqual(f.ammoDebits, []);
});
