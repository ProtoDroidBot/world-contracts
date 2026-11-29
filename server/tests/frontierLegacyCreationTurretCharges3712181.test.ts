import assert = require("node:assert/strict");
import test = require("node:test");

const TARGET = process.env.EVEJS_CLIENT_BUILD === "3712181";
const AUTOCANNON = 92402, PLASMA = 92403, HOWITZER = 92511;
const PYRO = 82126, SLUG = 82128, PLASMA_SMALL = 82130, PLASMA_MEDIUM = 82132, HOWITZER_MEDIUM = 82140;
const RECEIVER = 95303, REFLEX = 87847, STATION = 64000001, SYSTEM = 30000004;
const BASE_TIME = 134000000000000000n;

function fixture(t, typeID: number, sequence: number) {
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const creation = require("../src/services/frontier/creationRuntime");
  const charge = require("../src/services/frontier/creationChargeRuntime");
  const CreationService = require("../src/services/frontier/creationService");
  const { buildDict, unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
  const { getLegacyShipCreationCandidate, LEGACY_SHIP_CREATION_REVISION_KEY } =
    require("../src/services/frontier/reflexCreationCandidate");
  const space = require("../src/space/runtime");
  const { HANGAR, CARGO_HOLD, CREATION_FITTING } = inventory.ITEM_FLAGS;
  const ownerID = 140973301 + sequence;
  const shipID = 299878600 + 100 * sequence;
  const turretID = shipID + 1;
  const { template, revision } = getLegacyShipCreationCandidate(REFLEX);
  const plan = creation.buildCreationSeedPlan(template);
  const stock = plan.map((entry, index) => ({ itemID: shipID + 5 + index, typeID: entry.typeID }));
  const state = creation.buildSeededCreationState(template, shipID, plan, stock);
  const receiverID = stock.find(row => row.typeID === RECEIVER).itemID;
  state.hardpoints.find(row => row.interiorItemID === receiverID).attachedItemID = turretID;
  state.modules.push({ itemID: turretID, typeID });
  assert.equal(database.write("characters", String(ownerID), {
    characterID: ownerID, stationID: STATION, shipID, solarSystemID: SYSTEM,
  }).success, true);
  database.ensureTable("items");
  function seed(itemID, itemTypeID, locationID, flagID, extra = {}) {
    const item = inventory.buildInventoryItem({
      itemID, typeID: itemTypeID, ownerID, locationID, flagID, singleton: 1, ...extra,
    });
    assert.equal(database.write("items", `/${itemID}`, item).success, true);
  }
  seed(shipID, REFLEX, STATION, HANGAR, { customInfo: creation.customInfoWithCreationState({
    customInfo: JSON.stringify({ [LEGACY_SHIP_CREATION_REVISION_KEY]: revision }),
  }, state) });
  for (const stockItem of stock) {
    seed(stockItem.itemID, stockItem.typeID, shipID, CREATION_FITTING, { moduleState: { online: true } });
  }
  seed(turretID, typeID, shipID, CREATION_FITTING, { moduleState: { online: true, damage: 0.125 } });
  inventory.resetInventoryStoreForTests();
  let itemSequence = 60;
  function ammo(chargeTypeID, quantity, extra = {}) {
    const itemID = shipID + itemSequence++;
    seed(itemID, chargeTypeID, shipID, CARGO_HOLD, { singleton: 0, quantity, ...extra });
    inventory.resetInventoryStoreForTests();
    return itemID;
  }
  let now = Date.now();
  const notes = [];
  const session = {
    characterID: ownerID, shipid: shipID, stationid: STATION, clientBuild: 3712181,
    compatibilityProfile: "frontier",
    _space: { systemID: SYSTEM, shipID, simFileTime: BASE_TIME },
    sendNotification(name) { notes.push(name); },
  };
  const activeModuleEffects = new Map();
  const previousScene = space.scenes.get(SYSTEM);
  space.scenes.set(SYSTEM, Object.assign(Object.create(space._testing.SolarSystemScene.prototype), {
    dynamicEntities: new Map([[shipID, { itemID: shipID, activeModuleEffects }]]),
    getCurrentSimTimeMs: () => now,
  }));
  t.after(() => previousScene ? space.scenes.set(SYSTEM, previousScene) : space.scenes.delete(SYSTEM));
  const service = new CreationService();
  const options = (chargeTypeID, ids) => ({
    type_id: chargeTypeID, ammo_item_ids: ids, ammo_location_id: shipID,
  });
  const rpcReload = (chargeTypeID, ...ids) => unwrapMarshalValue(service.Handle_activate_ability(
    [shipID, turretID, "reload"], session, buildDict([
      ["type_id", chargeTypeID], ["ammo_item_ids", { type: "set", items: ids }], ["ammo_location_id", shipID],
    ]),
  ));
  const context = (kwargs = {}) => ({
    session, characterID: ownerID, creationState: state, creationTemplate: template,
    creationItem: inventory.findShipItemById(shipID), moduleEntry: { typeID }, moduleItemID: turretID, kwargs,
  });
  const loaded = () => charge.getCreationModuleChargeState(ownerID, turretID).data;
  const item = (itemID) => inventory.findItemById(itemID);
  return {
    activeModuleEffects, ammo, charge, context, creation, inventory, item, loaded, notes,
    options, rpcReload, session, shipID, state, turretID, receiverID, now: () => now,
    expireReload: () => { now = charge.getCreationLegacyTurretReadyAtMs(item(turretID)) + 1; },
  };
}

test("3712181 loads, tops up, swaps, and unloads real legacy turret ammo", { skip: !TARGET }, t => {
  const f = fixture(t, AUTOCANNON, 0);
  const firstID = f.ammo(PYRO, 7);
  const first = f.rpcReload(PYRO, firstID);
  assert.equal(first.qty, 7);
  assert.equal(first.type_id, PYRO);
  assert.equal(first.server_time, BASE_TIME + 60_000_000n);
  assert.equal(f.charge.getCreationLegacyTurretReadyAtMs(f.item(f.turretID)), f.now() + 6000);
  assert.equal(f.loaded().item.itemID, firstID);
  assert.equal(f.loaded().item.locationID, f.turretID);
  assert.equal(f.loaded().item.flagID, f.charge.CREATION_MODULE_CHARGE_FLAG_ID);
  assert.ok(f.notes.includes("OnItemChange"));
  assert.ok(f.notes.includes("OnCreationChanged"));
  assert.equal(f.charge.unloadCreationModule(f.context()).errorMsg, "CREATION_MODULE_RELOADING");

  f.expireReload();
  const extraID = f.ammo(PYRO, 100);
  const slugID = f.ammo(SLUG, 19);
  f.activeModuleEffects.set(f.turretID, { moduleID: f.turretID });
  const topUp = () => f.charge.reloadCreationModule(f.context(f.options(PYRO, [extraID])));
  assert.equal(topUp().errorMsg, "MODULE_ALREADY_ACTIVE");
  assert.equal(f.charge.unloadCreationModule(f.context()).errorMsg, "MODULE_ALREADY_ACTIVE");
  assert.equal(f.loaded().quantity, 7);
  f.activeModuleEffects.clear();
  assert.equal(topUp().data.qty, 80);
  assert.equal(f.loaded().item.itemID, firstID);
  assert.equal(f.item(extraID).stacksize, 27);
  assert.equal(f.item(f.turretID).moduleState.damage, 0.125);

  f.expireReload();
  assert.equal(f.rpcReload(SLUG, slugID).qty, 19);
  assert.equal(f.loaded().item.itemID, slugID);
  assert.equal(f.item(firstID).locationID, f.shipID);
  assert.equal(f.item(firstID).stacksize, 80);

  f.expireReload();
  const surplusID = f.ammo(PYRO, 100_000);
  assert.equal(f.charge.unloadCreationModule(f.context()).errorMsg, "CREATION_CARGO_CAPACITY_EXCEEDED");
  assert.equal(f.loaded().item.itemID, slugID);
  assert.equal(f.inventory.removeInventoryItem(surplusID).success, true);
  assert.equal(f.charge.unloadCreationModule(f.context()).success, true);
  assert.equal(f.loaded().item, null);
  assert.equal(f.item(slugID).locationID, f.shipID);
  assert.equal(f.item(slugID).stacksize, 19);
});

test("3712181 legacy turrets enforce charge size, group, ownership, and saved mount", { skip: !TARGET }, t => {
  const plasma = fixture(t, PLASMA, 1);
  const load = (f, chargeTypeID, itemID) => f.charge.reloadCreationModule(f.context(f.options(chargeTypeID, [itemID])));
  const smallID = plasma.ammo(PLASMA_SMALL, 9);
  const wrongGroupID = plasma.ammo(HOWITZER_MEDIUM, 8);
  const foreignID = plasma.ammo(PLASMA_MEDIUM, 7, { ownerID: 140971999 });
  assert.equal(load(plasma, PLASMA_SMALL, smallID).errorMsg, "CREATION_CHARGE_INCOMPATIBLE");
  assert.equal(load(plasma, HOWITZER_MEDIUM, wrongGroupID).errorMsg, "CREATION_CHARGE_INCOMPATIBLE");
  assert.equal(load(plasma, PLASMA_MEDIUM, foreignID).errorMsg, "CREATION_CHARGE_SOURCE_INVALID");
  const mediumID = plasma.ammo(PLASMA_MEDIUM, 65);
  assert.equal(plasma.charge.reloadCreationModule({
    ...plasma.context(plasma.options(PLASMA_MEDIUM, [mediumID])),
    session: { ...plasma.session, clientBuild: 3693609 },
  }).errorMsg, "CREATION_MODULE_NOT_AVAILABLE");
  assert.equal(load(plasma, PLASMA_MEDIUM, mediumID).data.qty, 60);
  assert.equal(plasma.item(mediumID).stacksize, 5);
  plasma.expireReload();

  const detached = { ...plasma.state,
    hardpoints: plasma.state.hardpoints.map(point => point.attachedItemID === plasma.turretID
      ? { ...point, attachedItemID: null } : point),
  };
  const mutation = plasma.inventory.updateShipItem(plasma.shipID, ship => ({
    ...ship, customInfo: plasma.creation.customInfoWithCreationState(ship, detached),
  }));
  assert.equal(mutation.success, true);
  assert.equal(plasma.charge.unloadCreationModule(plasma.context()).errorMsg, "CREATION_MODULE_NOT_AVAILABLE");
  assert.equal(plasma.loaded().quantity, 60);
});

test("3712181 loads the authored Howitzer magazine size", { skip: !TARGET }, t => {
  const howitzer = fixture(t, HOWITZER, 2);
  const projectileID = howitzer.ammo(HOWITZER_MEDIUM, 16);
  const loaded = howitzer.charge.reloadCreationModule(howitzer.context(
    howitzer.options(HOWITZER_MEDIUM, [projectileID]),
  ));
  assert.equal(loaded.data.qty, 15);
  assert.equal(howitzer.item(projectileID).stacksize, 1);
});
