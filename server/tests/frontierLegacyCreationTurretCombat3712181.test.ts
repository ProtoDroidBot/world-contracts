import assert = require("node:assert/strict");
import test = require("node:test");
import { fitTestModuleOnConvertedShip } from "./helpers/legacyCreationModuleFixture";

test("3712181 fires a mounted legacy turret only along the Skillshot aim direction", {
  skip: process.env.EVEJS_CLIENT_BUILD !== "3712181",
}, t => {
  const database = require("../src/gameStore");
  const items = require("../src/services/inventory/itemStore");
  const creation = require("../src/services/frontier/creationRuntime");
  const charges = require("../src/services/frontier/creationChargeRuntime");
  const { activateLegacyShipCreation } = require("../src/services/frontier/reflexCreationMigration");
  const { dispatchCreationAbility } = require("../src/services/frontier/creationAbilityRuntime");
  const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
  const CreationService = require("../src/services/frontier/creationService");
  const SkillShotService = require("../src/services/frontier/skillShotService");
  const { SkillShotRuntime, SKILL_SHOT_EFFECT_GUID } = require("../src/services/frontier/skillShotRuntime");
  const space = require("../src/space/runtime");
  const { resolveWeaponFamily } = require("../src/space/combat/weaponDogma");
  const { HANGAR, CARGO_HOLD } = items.ITEM_FLAGS;
  const stationID = 64000001;
  const systemID = 30000004;
  const ownerID = 140973241;
  const shipID = 299883241;
  const targetID = shipID + 50;
  const turretID = shipID + 1;
  const plasmaID = shipID + 2;
  const cargoAmmoID = shipID + 3;
  const plasmaAmmoID = shipID + 4;
  const owner = { characterID: ownerID, shipID, stationID, solarSystemID: systemID };

  database.ensureTable("items");
  assert.equal(database.write("characters", String(ownerID), owner).success, true);
  assert.equal(database.write("characters", String(ownerID + 1), {
    ...owner, characterID: ownerID + 1, shipID: targetID,
  }).success, true);
  const seed = (itemID: number, typeID: number, locationID: number, flagID: number, state = {}) => {
    const row = items.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID, singleton: 1, ...state });
    assert.equal(database.write("items", String(itemID), row).success, true);
  };
  seed(shipID, 87846, stationID, HANGAR, { conditionState: { charge: 0.1 } });
  seed(turretID, 92402, shipID, 27);
  seed(plasmaID, 92403, shipID, 28);
  seed(cargoAmmoID, 82126, shipID, CARGO_HOLD, { singleton: 0, quantity: 4, stacksize: 4 });
  seed(plasmaAmmoID, 82132, shipID, CARGO_HOLD, { singleton: 0, quantity: 2, stacksize: 2 });
  seed(targetID, 87848, stationID, HANGAR, { ownerID: ownerID + 1 });
  items.resetInventoryStoreForTests();
  const activation = activateLegacyShipCreation(ownerID, shipID);
  assert.equal(activation.success, true, activation.errorMsg);
  const mount = activation.data.state.hardpoints.find(({ attachedItemID }) => attachedItemID === turretID);
  assert.ok(mount);
  const { typeID: processorTypeID } = require("../src/services/frontier/data/exotronicProcessor3712181.json");
  fitTestModuleOnConvertedShip({ characterID: ownerID, shipid: shipID, stationid: stationID }, processorTypeID);
  const generator = activation.data.state.modules.find(({ typeID }) => typeID === 95318);
  assert.equal(creation.setCreationModuleOnlineState(items.findShipItemById(shipID), ownerID, generator.itemID, true).success, true);
  const capacitor = activation.data.state.modules.find(({ typeID }) => typeID === 95325);
  assert.equal(creation.setCreationModuleOnlineState(items.findShipItemById(shipID), ownerID, capacitor.itemID, true).success, true);
  assert.equal(items.updateShipItem(shipID, item => ({
    ...item, conditionState: { ...item.conditionState, charge: 0.8 },
  })).success, true);
  const service = new CreationService();

  const scene = new space._testing.SolarSystemScene(systemID);
  const previous = space.scenes.get(systemID);
  space.scenes.set(systemID, scene);
  t.after(() => {
    if (previous) space.scenes.set(systemID, previous);
    else space.scenes.delete(systemID);
  });
  const session = {
    ...owner, stationID: null, charid: ownerID, shipid: shipID, solarsystemid: systemID,
    compatibilityProfile: "frontier", clientBuild: 3712181,
    _space: { systemID, shipID }, socket: { destroyed: false }, sendNotification() {},
  };
  const ship = () => items.findShipItemById(shipID);
  const source = space._testing.buildShipEntityForTesting(session, ship(), systemID);
  const target = space._testing.buildShipEntityForTesting({
    characterID: ownerID + 1, shipid: targetID,
  }, items.findShipItemById(targetID), systemID);
  source.session = session;
  // The system's star is at the origin. Keep the firing line clear of it.
  source.position = { x: 2e12, y: 2e12, z: 2e12 };
  target.position = { ...source.position, x: source.position.x + 10000 };
  scene.sessions.set(ownerID, session);
  scene.dynamicEntities.set(shipID, source);
  scene.dynamicEntities.set(targetID, target);
  const fx: Array<{ sourceID: number; guid: string; data: any }> = [];
  t.mock.method(scene, "broadcastSpecialFx", (sourceID, guid, data) => { fx.push({ sourceID, guid, data }); });
  t.mock.method(Math, "random", () => 0.3);

  const action = (ability: string, kwargs: object = {}, moduleItemID = turretID) => dispatchCreationAbility({
    ability, kwargs, session, moduleItemID,
    creationContext: { item: ship(), characterID: ownerID, state: creation.readCreationState(ship()) },
  });
  const equipped = () => charges.getCreationModuleChargeState(ownerID, turretID).data.quantity;
  const reload = () => service.Handle_activate_ability([shipID, turretID, "reload"], session,
    { type_id: 82126, ammo_item_ids: [cargoAmmoID], ammo_location_id: shipID });
  const events: Array<{ due: number; callback: () => void; cancelled: boolean }> = [];
  const aimed = new SkillShotRuntime({
    now: () => scene.getCurrentSimTimeMs(),
    schedule(callback, delay) {
      const event = { callback, due: scene.getCurrentSimTimeMs() + delay, cancelled: false };
      events.push(event);
      return event;
    },
    clearTimer(event) { event.cancelled = true; },
  });
  const advance = (elapsed: number) => {
    scene.advanceClock(scene.lastWallclockTickAt + elapsed);
    for (const event of events) {
      if (event.cancelled || event.due > scene.getCurrentSimTimeMs()) continue;
      event.cancelled = true;
      event.callback();
    }
  };
  const skillShot = new SkillShotService({ runtime: aimed });
  const fire = (direction: number[], moduleItemID = turretID) => aimed.beginFire(session, [[moduleItemID, direction]]);
  const locked = { target_id: targetID, repeat: 1000 };

  assert.equal(action("activate_effect", locked).errorMsg, "SKILL_SHOT_AIM_REQUIRED");
  assert.equal(fire([1, 0, 0]).errorMsg, "MODULE_OFFLINE");
  assert.equal(creation.setCreationModuleOnlineState(ship(), ownerID, mount.interiorItemID, true, session).success, true);
  assert.equal(fire([1, 0, 0]).success, false);
  source.lockedTargets = new Map([[targetID, { targetID, sequence: 1 }]]);

  const ammo = unwrapMarshalValue(reload());
  assert.ok(ammo.server_time);
  assert.equal(equipped(), 4);
  assert.equal(fire([1, 0, 0]).success, false);
  advance(15000);

  // The legacy Reiver has hull HP and zero shield or armor capacity.
  const hullHealth = () => space.smartTurretInterop.getEntityCurrentHealthLayers(target).structure;
  const hullBeforeShot = hullHealth();
  assert.ok(hullBeforeShot > 0);
  assert.equal(action("activate_effect", locked).errorMsg, "SKILL_SHOT_AIM_REQUIRED");
  assert.equal(skillShot.Handle_BeginFire([[[turretID, [0, 0, 0]]]], session), null);
  assert.equal(equipped(), 4);
  assert.ok(skillShot.Handle_BeginFire([[[turretID, [0, 1, 0]]]], session));
  advance(500);
  assert.equal(equipped(), 3);
  assert.equal(hullHealth(), hullBeforeShot, "a lock cannot turn a missed aim into a hit");
  assert.equal(fire([1, 0, 0]).success, false, "the next shot must wait for the authored cycle");
  advance(15000);

  source.lockedTargets.clear();
  assert.ok(skillShot.Handle_BeginFire([[[turretID, [1, 0, 0]]]], session));
  advance(500);
  assert.equal(equipped(), 2);
  assert.equal(charges.getCreationModuleChargeState(ownerID, plasmaID).data.quantity, 0);
  assert.equal(space.skillShotInterop.getEntityRuntimeModuleItem(source, shipID + 500, items.ITEM_FLAGS.CREATION_FITTING), null);
  assert.ok(hullHealth() < hullBeforeShot, "The Autocannon hit should reduce the target's hull HP");
  assert.ok(fx.some(event => event.sourceID === shipID && event.guid === SKILL_SHOT_EFFECT_GUID &&
    event.data.moduleID === turretID && event.data.targetID === targetID && event.data.start === true));
  assert.equal(resolveWeaponFamily(items.findItemById(plasmaID)), "hybridTurret");
  assert.equal(resolveWeaponFamily({ typeID: 81972, groupID: 4805 }), "projectileTurret");

  assert.equal(source.activeModuleEffects.has(turretID), false);

  const plasmaMount = activation.data.state.hardpoints.find(({ attachedItemID }) => attachedItemID === plasmaID);
  assert.equal(creation.setCreationModuleOnlineState(ship(), ownerID, mount.interiorItemID, false, session).success, true);
  const plasmaPower = creation.setCreationModuleOnlineState(ship(), ownerID, plasmaMount.interiorItemID, true, session);
  assert.equal(plasmaPower.errorMsg, "CREATION_POWER_GRID_BUDGET_EXCEEDED");
  assert.equal(plasmaPower.data.powerOutput, 15);
  assert.ok(plasmaPower.data.powerLoad >= 255);
  assert.equal(fire([1, 0, 0], plasmaID).errorMsg, "MODULE_OFFLINE");
  assert.equal(charges.getCreationModuleChargeState(ownerID, plasmaID).data.quantity, 0);
  assert.equal(items.findItemById(plasmaAmmoID).stacksize, 2);
  assert.equal(equipped(), 2);
  assert.equal(fx.some(event => event.data.moduleID === plasmaID && event.data.start === true), false);
});
