import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const database = require("../src/gameStore");
const config = require("../src/config");
const inventory = require("../src/services/inventory/itemStore");
const creation = require("../src/services/frontier/creationRuntime");
const staticData = require("../src/services/frontier/creationStaticData");
const space = require("../src/space/runtime");
const CreationService = require("../src/services/frontier/creationService");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");

const OWNER = 140971670;
const STATION = 64000001;
const SYSTEM = 30000004;
const CAPSULE = 670;
const CAPSULE_GRAPHIC = 27515;
const AUTOHELM = 95767;
const REPEATER = 95679;
const CAPACITOR = 95325;
const HANGAR = inventory.ITEM_FLAGS.HANGAR;
const FITTING = inventory.ITEM_FLAGS.CREATION_FITTING;

test("3712181 capsule uses its stock mesh and one small fit while retaining stock flight resources", t => {
  assert.equal(database.write("characters", String(OWNER), {
    characterID: OWNER, accountId: 1, characterName: "Isolated capsule",
    corporationID: 1000442, solarSystemID: SYSTEM, stationID: STATION,
  }, { transient: true }).success, true);
  t.after(() => {
    for (const item of inventory.listOwnedItems(OWNER)) {
      inventory.removeInventoryItem(item.itemID, { removeContents: true });
    }
    database.remove("characters", String(OWNER));
  });

  const created = inventory.ensureCapsuleForCharacter(OWNER, STATION);
  assert.equal(created.success, true, created.errorMsg);
  assert.equal(created.data.typeID, CAPSULE);
  const capsuleID = created.data.itemID;
  assert.equal(inventory.setActiveShipForCharacter(OWNER, capsuleID).success, true);
  const capsule = () => inventory.findShipItemById(capsuleID);
  assert.equal(creation.readCreationState(capsule()), null);
  assert.equal(staticData.getCreationTemplate(CAPSULE), null);

  const session = {
    characterID: OWNER, charid: OWNER, clientID: OWNER, corporationID: 1000442,
    shipid: capsuleID, shipID: capsuleID, stationid: STATION, solarsystemid: SYSTEM,
    solarsystemid2: SYSTEM, compatibilityProfile: "frontier", clientBuild: 3712181,
  };
  const service = new CreationService();
  const snapshot = () => unwrapMarshalValue(service.Handle_get_creation([capsuleID], session));
  const initial = snapshot();
  assert.equal(initial.type_id, CAPSULE);
  assert.deepEqual(initial.modules, {});
  assert.deepEqual(initial.interior_placements, {});
  assert.deepEqual(initial.hardpoints, []);
  assert.deepEqual(Object.keys(initial.layout.parts), ["0"]);
  const partTypeID = initial.layout.parts[0].type_id;
  assert.equal(partTypeID, CAPSULE);
  assert.equal(inventory.getItemMetadata(partTypeID).graphicID, CAPSULE_GRAPHIC);
  const definition = staticData.getCreationPart(partTypeID);
  assert.deepEqual(definition.cell_origin, [-1, -2, -1]);
  assert.deepEqual(definition.cells, [{ x: 0, y: 0, z: 0 }, { x: 0, y: 1, z: 0 }]);
  assert.deepEqual(definition.hardpoints, {});
  assert.deepEqual(inventory.listContainerItems(OWNER, capsuleID, FITTING), []);
  assert.throws(() => service.Handle_get_creation([capsuleID], { ...session, characterID: OWNER + 1 }));

  function addSource(typeID, locationID = STATION) {
    const result = inventory.grantItemsToCharacterLocation(OWNER, locationID, HANGAR, [
      { itemType: typeID, quantity: 1, options: { singleton: 1 } },
    ]);
    assert.equal(result.success, true, result.errorMsg);
    return result.data.items[0];
  }

  const commit = change => unwrapMarshalValue(service.Handle_commit_management_draft([capsuleID, [change]], session));
  function add(item, rotation = { x: 0, y: 0, z: 0 }) {
    return commit({
      op: "add", itemID: item.itemID, typeID: item.typeID, partID: 0,
      position: { x: 0, y: 0, z: 0 }, rotation,
      sourceLocationID: item.locationID, sourceFlagID: HANGAR,
    });
  }

  const oversized = addSource(CAPACITOR);
  assert.equal(add(oversized)[0]?.severity, "blocker");
  assert.equal(inventory.findItemById(oversized.itemID).flagID, HANGAR);
  const autohelmOccupancy = staticData.getCreationModule(AUTOHELM).occupancy;
  const autohelmRotation = { x: 0, y: 0, z: autohelmOccupancy.length === 2 ? 90 : 0 };
  const remote = addSource(AUTOHELM, STATION + 1);
  assert.equal(add(remote, autohelmRotation)[0]?.params.reason, "CAPSULE_FITTING_INVENTORY_NOT_ACCESSIBLE");
  assert.equal(inventory.findItemById(remote.itemID).locationID, STATION + 1);

  const autohelm = addSource(AUTOHELM);
  assert.deepEqual(add(autohelm, autohelmRotation), []);
  assert.equal(inventory.findItemById(autohelm.itemID).flagID, FITTING);
  const repeater = addSource(REPEATER);
  const repeaterRotation = { x: 270, y: 0, z: 0 };
  assert.equal(add(repeater, repeaterRotation)[0]?.params.reason, "CELL_OCCUPIED");
  assert.equal(inventory.findItemById(repeater.itemID).flagID, HANGAR);

  assert.deepEqual(commit({
    op: "remove", itemID: autohelm.itemID, destLocationID: STATION, destFlagID: HANGAR,
  }), []);
  assert.equal(inventory.findItemById(autohelm.itemID).locationID, STATION);
  assert.equal(inventory.findItemById(autohelm.itemID).flagID, HANGAR);
  assert.deepEqual(add(repeater, repeaterRotation), []);
  assert.equal(inventory.findItemById(repeater.itemID).flagID, FITTING);

  database.flushAllSync();
  inventory.resetInventoryStoreForTests();
  const reloaded = snapshot();
  assert.deepEqual(Object.keys(reloaded.modules), [String(repeater.itemID)]);
  assert.deepEqual(reloaded.interior_placements[repeater.itemID], {
    part_id: 0, position: { x: 0, y: 0, z: 0 }, rotation: repeaterRotation,
  });
  assert.deepEqual(reloaded.hardpoints, []);
  assert.equal(inventory.findItemById(repeater.itemID).locationID, capsuleID);

  const entity = space._testing.buildShipEntityForTesting({ ...session, stationid: null }, capsule(), SYSTEM);
  assert.equal(entity.typeID, CAPSULE);
  assert.equal(entity.radius, 2);
  assert.equal(entity.mass, 50000);
  assert.equal(entity.maxVelocity, 150);
  assert.equal(entity.passiveDerivedState.capacitorCapacity, 125);
  assert.equal(entity.passiveDerivedState.powerOutput, 1);
});

test("the capsule Creation template is limited to the exact 3712181 Frontier profile", t => {
  const priorBuild = config.clientBuild;
  t.after(() => { config.clientBuild = priorBuild; });
  const assembled = { typeID: CAPSULE, singleton: 1 };
  assert.ok(staticData.getCreationTemplateForItem(assembled));
  assert.equal(staticData.getCreationTemplateForItem({ ...assembled, singleton: 0 }), null);

  config.clientBuild = 3693609;
  assert.equal(staticData.getCreationTemplateForItem(assembled), null);
  assert.equal(staticData.getCreationTemplateForComposition(CAPSULE), null);
});
