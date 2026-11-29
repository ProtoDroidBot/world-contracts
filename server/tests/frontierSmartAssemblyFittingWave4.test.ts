import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const db = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const transitions = require("../src/space/transitions");
const CreationService = require("../src/services/frontier/creationService");
const deployment = require("../src/services/frontier/deploymentRuntime");
const { readSmartAssemblyFittedHullBonus } = require("../src/services/frontier/smartAssemblyFittingRuntime");
const turretRuntime = require("../src/services/frontier/smartTurretRuntime");
const { getTurretComponent, validateTurretInventory, SMART_TURRET_INVENTORY_FLAG } =
  require("../src/services/frontier/smartTurretInventoryRuntime");
const { registerSuiAssemblyStatesRunner } = require("../src/services/frontier/suiAssemblyState");
const { evaluateDefaultSuiTurretPriority } = require("../src/services/frontier/suiTurretPriority");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const damage = require("../src/space/combat/damage");
const { resolveTurretShot } = require("../src/space/combat/laserTurrets");

const OWNER = 140975400;
const OWNER_TRIBE = 100;
const SHIP = 299975400;
const SYSTEM = 30000004;
const DESTINATION = 30000005;
const CARGO = inventory.ITEM_FLAGS.CARGO_HOLD;
const FITTING = inventory.ITEM_FLAGS.CREATION_FITTING;
const BRACE = 95759;
const TARGETS = [
  { name: "Mini Gate", typeID: 88086, graphicID: 28064, hullHP: 1_000_000, role: "gate" },
  { name: "Heavy Gate", typeID: 84955, graphicID: 26510, hullHP: 3_500_000, role: "gate" },
  { name: "Mini Catapult", typeID: 95627, graphicID: 28064, hullHP: 1_000_000, role: "catapult" },
  { name: "Heavy Catapult", typeID: 95677, graphicID: 26510, hullHP: 3_500_000, role: "catapult" },
  { name: "Mini Turret", typeID: 92279, graphicID: 28243, hullHP: 10_000, role: "turret", weapon: 92402, ammo: 82126, capacity: 600 },
  { name: "Turret", typeID: 92401, graphicID: 28244, hullHP: 15_000, role: "turret", weapon: 92403, ammo: 82132, capacity: 600 },
  { name: "Heavy Turret", typeID: 92404, graphicID: 28245, hullHP: 25_000, role: "turret", weapon: 92511, ammo: 82140, capacity: 300 },
] as const;

function reason(result) {
  return (result.diagnostics ?? result)[0]?.params.reason;
}

test("Wave 4 fitting preserves stock gates, catapults and Smart Turrets", async t => {
  if (!getTurretComponent(92279) && !process.env.EVEJS_STATIC_JSONL_ROOT) {
    return t.skip("The exact 3712181 static catalog is required for travel and turret fixtures.");
  }
  assert.ok(getTurretComponent(92279));

  db.ensureTable("characters");
  db.ensureTable("items");
  assert.equal(db.write("characters", "/" + OWNER, {
    characterID: OWNER, accountId: OWNER, shipID: SHIP, solarSystemID: SYSTEM, suiTribeId: OWNER_TRIBE,
  }).success, true);
  let nextID = SHIP + 1;
  const entities = new Map();
  const session = { characterID: OWNER, shipid: SHIP, solarsystemid2: SYSTEM,
    _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  const scene = {
    systemID: SYSTEM,
    getEntityByID: (id: number) => entities.get(id),
    getCommandTimeEntitySurfaceDistance: (a, b) => Math.abs(a.position.x - b.position.x),
  };
  t.mock.method(space, "getEntity", (_session, id) => entities.get(id));
  t.mock.method(space, "getSceneForSession", () => scene);
  const jumps: Array<{ system: number; options: any }> = [];
  t.mock.method(transitions, "jumpSessionToSolarSystem", (_session, solarSystemID, options) => {
    jumps.push({ system: solarSystemID, options });
    return { success: true, data: { solarSystemID } };
  });
  t.after(() => deployment._testing.clearPendingAssemblyTransitions());
  const queued: number[][] = [];
  t.after(registerSuiAssemblyStatesRunner(async (ids, operation) => {
    queued.push([...ids]);
    return operation();
  }));
  const rpc = new CreationService();
  const call = async (method: string, args) => unwrapMarshalValue(await rpc["Handle_" + method](args, session));
  const snapshot = (id: number) => call("get_creation", [id]);
  const zeros = { x: 0, y: 0, z: 0 };

  function seed(typeID: number, locationID: number, flagID: number, extra = {}, itemID = nextID++) {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID: OWNER, locationID, flagID, singleton: 1, ...extra });
    assert.equal(db.write("items", "/" + itemID, item).success, true);
    return itemID;
  }

  function anchor(typeID: number, kind: string, positionX: number, systemID: number, extra = {}, itemID = nextID++) {
    const position = { x: positionX, y: 0, z: 0 };
    entities.set(itemID, { itemID, typeID, ownerID: OWNER, systemID, kind, position, radius: 30 });
    return seed(typeID, systemID, 0, { ...extra, spaceState: { systemID, position, mode: "STOP" } }, itemID);
  }

  function assembly(typeID: number, x: number, systemID = SYSTEM) {
    const customInfo = JSON.stringify({ evejsFrontierConstruction: {
      assemblyStatus: 1, assemblyTypeID: typeID, ownerID: OWNER, solarSystemID: systemID,
    } });
    const id = anchor(typeID, "deployable", x, systemID, { customInfo });
    const { hullHP, role } = TARGETS.find(target => target.typeID === typeID)!;
    Object.assign(entities.get(id), { structureHP: hullHP, armorHP: hullHP,
      shieldCapacity: role === "turret" ? hullHP : 2 * hullHP,
      conditionState: { damage: 0.2, armorDamage: 0.1, shieldCharge: 0.75 },
      passiveDerivedState: { attributes: { 9: hullHP } } });
    return id;
  }

  function powerNative(id: number, online: boolean) {
    const result = inventory.updateInventoryItem(id, row => {
      const info = JSON.parse(row.customInfo);
      info.evejsFrontierConstruction.assemblyStatus = online ? 2 : 1;
      return { ...row, customInfo: JSON.stringify(info) };
    });
    assert.equal(result.success, true);
    deployment.hydrateConstructionEntityFromInventoryItem(entities.get(id), result.data);
  }

  anchor(97520, "ship", 0, SYSTEM, {}, SHIP);
  const targets = TARGETS.map((target, index) => {
    const id = assembly(target.typeID, 600 + index * 100);
    return { ...target, id, braceID: seed(BRACE, SHIP, CARGO, { singleton: 0, quantity: 1 }),
      partnerID: target.role === "gate" ? assembly(target.typeID, 1500, DESTINATION) : 0,
      ammoID: target.role === "turret" ? seed(target.ammo, id, SMART_TURRET_INVENTORY_FLAG, { singleton: 0, quantity: 12 }) : 0 };
  });
  const otherMiniTurret = assembly(92279, 1500);
  const spareBrace = seed(BRACE, SHIP, CARGO, { singleton: 0, quantity: 1 });
  const rejected = seed(95302, SHIP, CARGO);
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const add = (itemID: number, typeID: number) => ({ op: "add", itemID, typeID, partID: 0, position: zeros, rotation: zeros });
  const move = (itemID: number) => ({ op: "move", itemID, partID: 0, position: { ...zeros, x: 1 }, rotation: zeros });
  function checkHull(id: number, bonus: number) {
    const item = inventory.findItemById(id), entity = entities.get(id);
    const { hullHP, role } = TARGETS.find(target => target.typeID === item.typeID)!;
    assert.equal(readSmartAssemblyFittedHullBonus(item), bonus);
    deployment.hydrateConstructionEntityFromInventoryItem(entity, item);
    deployment.hydrateConstructionEntityFromInventoryItem(entity, item);
    assert.deepEqual(damage.getEntityMaxHealthLayers(entity),
      { shield: role === "turret" ? hullHP : hullHP * 2, armor: hullHP, structure: hullHP + bonus });
    assert.deepEqual(entity.conditionState, { damage: 0.2, armorDamage: 0.1, shieldCharge: 0.75 });
    assert.equal(entity.passiveDerivedState.attributes[9], hullHP + bonus);
  }

  const presets = new Map<number, string>();
  const profiles = new Map<number, any>();
  await t.test("all seven hosts fit a passive brace and keep presets scoped to the exact type", async () => {
    for (const target of targets) {
      const initial = await snapshot(target.id);
      assert.deepEqual([initial.item_id, initial.type_id, initial.revision], [target.id, target.typeID, 0]);
      assert.equal(initial.part_definitions[target.graphicID].preview_model.graphic_id, target.graphicID);
      assert.deepEqual(Object.keys(initial.module_definitions), [String(BRACE)]);
      checkHull(target.id, 0);
      if (target.role === "turret") {
        const profile = turretRuntime._testing.getWeaponProfile(entities.get(target.id));
        assert.deepEqual([profile?.weaponTypeID, profile?.chargeTypeID], [target.weapon, target.ammo]);
        profiles.set(target.id, profile);
      }
      assert.equal(reason(await call("commit_management_draft", [target.id, [add(rejected, 95302)], 0])),
        "ASSEMBLY_MODULE_SOURCE_INVALID");
      assert.deepEqual(await call("commit_management_draft", [target.id, [add(target.braceID, BRACE)], 0]), []);
      const saved = await snapshot(target.id);
      assert.equal(saved.revision, 1);
      assert.deepEqual(saved.interior_placements[target.braceID].position, zeros);
      assert.deepEqual(saved.modules[target.braceID].abilities, []);
      checkHull(target.id, 375);
      assert.deepEqual([inventory.findItemById(target.braceID).flagID, inventory.findItemById(target.braceID).locationID],
        [FITTING, target.id]);
      const result = await call("save_assembly_preset", [target.id, target.name + " brace"]);
      assert.equal(result.success, true);
      presets.set(target.id, result.data.presetID);
    }

    for (const [left, right] of [[0, 2], [1, 3], [4, 5], [5, 6]]) {
      const source = targets[left], target = targets[right];
      assert.notEqual((await snapshot(source.id)).layout_fingerprint, (await snapshot(target.id)).layout_fingerprint);
      assert.equal(reason(await call("preview_assembly_preset", [target.id, presets.get(source.id)])), "PRESET_NOT_FOUND");
    }
    const preset = presets.get(targets[4].id);
    const preview = await call("preview_assembly_preset", [otherMiniTurret, preset]);
    assert.equal(preview.success, true);
    assert.equal((await call("apply_assembly_preset", [otherMiniTurret, preset, preview.data.previewToken])).success, true);
    checkHull(otherMiniTurret, 375);
    const requestedMove = move(spareBrace);
    assert.deepEqual(await call("commit_management_draft", [otherMiniTurret, [requestedMove], 1]), []);
    assert.deepEqual((await snapshot(otherMiniTurret)).interior_placements[spareBrace].position, requestedMove.position);
    assert.deepEqual(await call("commit_management_draft", [otherMiniTurret, [{ op: "remove", itemID: spareBrace }], 2]), []);
    assert.equal(inventory.findItemById(spareBrace).locationID, SHIP);
    checkHull(otherMiniTurret, 0);
    assert.ok(queued.length > 0);
  });

  for (const target of targets) {
    if (target.role === "gate") {
      await t.test(target.name + " still links, jumps, and unlinks with a brace fitted", async () => {
        const { id, partnerID, braceID } = target;
        const linked = deployment.linkSmartGates(session, id, partnerID);
        assert.equal(linked.success, true, linked.errorMsg);
        assert.deepEqual(await call("commit_management_draft", [id, [move(braceID)], 1]), []);
        checkHull(id, 375);
        assert.equal(deployment.getSmartGateLinkStatus(OWNER, id).data.destination.itemID, partnerID);
        assert.equal(deployment.getSmartGateLinkStatus(OWNER, partnerID).data.destination.itemID, id);
        assert.equal(deployment.beginGateJumpTransition(session, id).errorMsg, "SMART_GATE_OFFLINE");
        powerNative(id, true);
        powerNative(partnerID, true);
        assert.equal(reason(await call("commit_management_draft", [id, [move(braceID)], 2])), "ASSEMBLY_NOT_OFFLINE");
        checkHull(id, 375);
        const prepared = deployment.beginGateJumpTransition(session, id);
        assert.equal(prepared.success, true, prepared.errorMsg);
        const committed = deployment.commitGateJumpTransition(session, id, prepared.data.transactionUUID,
          Buffer.alloc(65, 1).toString("base64"));
        assert.equal(committed.success, true, committed.errorMsg);
        assert.deepEqual([jumps.at(-1).system, jumps.at(-1).options.spawnStateOverride.anchorID],
          [DESTINATION, partnerID]);
        assert.equal(jumps.at(-1).options.stargateJumpCloak, true);
        assert.equal(deployment.unlinkSmartGate(session, id).errorMsg, "SMART_GATE_MUST_BE_OFFLINE");
        powerNative(id, false);
        powerNative(partnerID, false);
        assert.equal(deployment.unlinkSmartGate(session, id).success, true);
        assert.equal((await snapshot(id)).modules[braceID].type_id, BRACE);
      });
    }
    if (target.role === "catapult") {
      await t.test(target.name + " still selects a system and launches without a destination gate", async () => {
        const { id, braceID } = target;
        const available = deployment.getAvailableCatapultSystems(session, id);
        assert.equal(available.success, true, available.errorMsg);
        assert.ok(available.data.systems.includes(DESTINATION));
        assert.equal(deployment.setCatapultDestination(session, id, SYSTEM).errorMsg, "SMART_CATAPULT_SAME_SYSTEM");
        const selected = deployment.setCatapultDestination(session, id, DESTINATION);
        assert.equal(selected.success, true, selected.errorMsg);
        assert.equal(deployment.readConstructionState(inventory.findItemById(id)).destinationGateID, 0);
        assert.equal(deployment.jumpWithCatapult(session, id).errorMsg, "SMART_CATAPULT_OFFLINE");
        powerNative(id, true);
        const launched = deployment.jumpWithCatapult(session, id);
        assert.equal(launched.success, true, launched.errorMsg);
        assert.deepEqual(jumps.at(-1), { system: DESTINATION, options: { stargateJumpCloak: true } });
        assert.equal(deployment.clearCatapultDestination(session, id).errorMsg, "SMART_CATAPULT_MUST_BE_OFFLINE");
        powerNative(id, false);
        assert.equal(deployment.clearCatapultDestination(session, id).success, true);
        assert.equal((await snapshot(id)).modules[braceID].type_id, BRACE);
      });
    }
    if (target.role === "turret") {
      await t.test(target.name + " keeps separate ammo capacity, targeting, and stock shot damage", async () => {
        const { id, capacity, ammoID, weapon, ammo } = target;
        powerNative(id, true);
        const access = { authorized: true, solarSystemID: SYSTEM, inRange: true };
        assert.deepEqual([validateTurretInventory(OWNER, id, { access, requireOnline: true }).capacity,
          validateTurretInventory(OWNER, id, { access }).flagID], [capacity, SMART_TURRET_INVENTORY_FLAG]);
        assert.equal(validateTurretInventory(OWNER + 1, id, { access }).errorMsg, "ACCESS_DENIED");
        assert.equal(validateTurretInventory(OWNER, id, { access: { ...access, inRange: false } }).errorMsg, "ASSEMBLY_OUT_OF_RANGE");
        const cargo = inventory.listContainerItems(OWNER, id, SMART_TURRET_INVENTORY_FLAG);
        assert.deepEqual(cargo.map(item => [item.itemID, item.typeID, item.stacksize]), [[ammoID, ammo, 12]]);
        const entity = entities.get(id);
        assert.deepEqual(turretRuntime._testing.getWeaponProfile(entity), profiles.get(id));
        entity.lockedTargets = new Map();
        const hostile = { itemID: nextID++, ownerID: OWNER + 1, pilotCharacterID: OWNER + 1, suiTribeId: 200,
          kind: "ship", typeID: 97520, groupID: 5128, position: { ...entity.position, x: entity.position.x + 100 },
          radius: 20, signatureRadius: 100, structureHP: 100_000 };
        const ownerShip = { ...hostile, itemID: SHIP, ownerID: OWNER, pilotCharacterID: OWNER, suiTribeId: OWNER_TRIBE };
        const targetScene = { dynamicEntities: new Map([[hostile.itemID, hostile], [ownerShip.itemID, ownerShip]]),
          getEntityByID: (itemID: number) => itemID === hostile.itemID ? hostile : ownerShip,
          clearOutgoingTargetLocks: turret => turret.lockedTargets.clear(),
          finalizeTargetLock(turret, ship) {
            turret.lockedTargets.set(ship.itemID, { targetID: ship.itemID });
            return { success: true };
          },
          broadcastSpecialFx() {},
        };
        const applied = [];
        const interop = {
          ...damage,
          resolveTurretShot: shot => resolveTurretShot({ ...shot, randomValue: 0.005 }),
          applyWeaponDamageToTarget(_scene, _attacker, recipient, rawDamage) {
            const damageResult = damage.applyDamageToEntity(recipient, rawDamage);
            applied.push(damageResult);
            return { damageResult };
          },
          getAppliedDamageAmount: result => result ? result.data.beforeLayers.structure - result.data.afterLayers.structure : 0,
          noteKillmailDamage() {}, notifyWeaponDamageMessages() {}, getCombatMessageHitQuality() { return 1; },
        };
        const opts = { interop, priorityResolver: {
          resolve: async ({ candidates }) => evaluateDefaultSuiTurretPriority(candidates, OWNER, OWNER_TRIBE),
        } };
        const now = 10_000;
        const tick = (time: number) => turretRuntime._testing.tickTurret(targetScene, entity, time, opts);
        assert.equal(tick(now), true);
        await new Promise(resolve => setImmediate(resolve));
        tick(now + 1);
        assert.equal(applied.length, 0);
        tick(now + 1 + turretRuntime._testing.SMART_TURRET_LOCK_DELAY_MS);
        assert.equal(entity.activeSmartTurretWeaponTypeID, weapon);
        assert.equal(entity.lockedTargets.has(hostile.itemID), true);
        assert.equal(entity.lockedTargets.has(ownerShip.itemID), false);
        assert.equal(applied.length, 1);
        assert.ok(applied[0].data.afterLayers.structure < applied[0].data.beforeLayers.structure);
      });
    }
  }
});
