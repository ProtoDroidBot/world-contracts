import assert = require("node:assert/strict");
import test = require("node:test");

test("3712181 fires a mounted legacy turret through the Creation HUD and consumes its own ammunition", {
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
  const capacitor = activation.data.state.modules.find(({ typeID }) => typeID === 95325);
  assert.equal(creation.setCreationModuleOnlineState(activation.data.item, ownerID, capacitor.itemID, true).success, true);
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
    ...owner, charid: ownerID, shipid: shipID, solarsystemid: systemID,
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
  const aim = { target_id: targetID, repeat: 1000 };

  assert.equal(action("activate_effect", aim).errorMsg, "MODULE_OFFLINE");
  assert.equal(creation.setCreationModuleOnlineState(ship(), ownerID, mount.interiorItemID, true, session).success, true);
  assert.equal(action("activate_effect", aim).errorMsg, "NO_AMMO");
  source.lockedTargets = new Map([[targetID, { targetID, sequence: 1 }]]);

  const ammo = unwrapMarshalValue(reload());
  assert.ok(ammo.server_time);
  assert.equal(equipped(), 4);
  assert.equal(action("activate_effect", aim).errorMsg, "CREATION_MODULE_RELOADING");
  scene.advanceClock(scene.lastWallclockTickAt + 15000);

  source.lockedTargets.clear();
  assert.equal(action("activate_effect", aim).errorMsg, "TARGET_NOT_LOCKED");
  source.lockedTargets.set(targetID, { targetID, sequence: 1 });
  // The legacy Reiver has hull HP and zero shield or armor capacity.
  const hullHealth = () => space.smartTurretInterop.getEntityCurrentHealthLayers(target).structure;
  const hullBeforeShot = hullHealth();
  assert.ok(hullBeforeShot > 0);
  const shot = unwrapMarshalValue(service.Handle_activate_ability([shipID, turretID, "activate_effect"], session, aim));
  assert.ok(shot.server_time);
  assert.equal(shot.targetID, targetID);
  assert.equal(equipped(), 3);
  assert.equal(charges.getCreationModuleChargeState(ownerID, plasmaID).data.quantity, 0);
  assert.equal(action("unload").errorMsg, "MODULE_ALREADY_ACTIVE");
  assert.equal(space.skillShotInterop.getEntityRuntimeModuleItem(source, shipID + 500, items.ITEM_FLAGS.CREATION_FITTING), null);
  assert.ok(hullHealth() < hullBeforeShot, "The Autocannon hit should reduce the target's hull HP");
  assert.ok(fx.some(event => event.sourceID === shipID && event.guid === "effects.ProjectileFired" &&
    event.data.moduleID === turretID && event.data.targetID === targetID && event.data.start === true));
  assert.equal(resolveWeaponFamily(items.findItemById(plasmaID)), "hybridTurret");
  assert.equal(resolveWeaponFamily({ typeID: 81972, groupID: 4805 }), "projectileTurret");

  const stopped = action("deactivate_effect");
  assert.equal(stopped.success, true);
  assert.equal(stopped.data.pending, true);
  scene.tick(scene.lastWallclockTickAt + 10000);
  assert.equal(source.activeModuleEffects.has(turretID), false);
  assert.equal(equipped(), 3);

  const plasmaMount = activation.data.state.hardpoints.find(({ attachedItemID }) => attachedItemID === plasmaID);
  assert.equal(creation.setCreationModuleOnlineState(ship(), ownerID, mount.interiorItemID, false, session).success, true);
  assert.equal(creation.setCreationModuleOnlineState(ship(), ownerID, plasmaMount.interiorItemID, true, session).success, true);
  assert.equal(action("reload", { type_id: 82132, ammo_item_ids: [plasmaAmmoID], ammo_location_id: shipID }, plasmaID).success, true);
  scene.advanceClock(scene.lastWallclockTickAt + 15000);
  source.lockedTargets.set(targetID, { targetID, sequence: 1 });
  const plasmaShot = action("activate_effect", { ...aim, repeat: 0 }, plasmaID);
  assert.equal(plasmaShot.success, true, plasmaShot.errorMsg);
  assert.equal(charges.getCreationModuleChargeState(ownerID, plasmaID).data.quantity, 1);
  assert.equal(equipped(), 3);
  assert.ok(fx.some(event => event.data.moduleID === plasmaID && event.data.start === true));
});
