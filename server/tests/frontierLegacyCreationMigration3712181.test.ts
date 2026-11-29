import assert = require("node:assert/strict");
import test = require("node:test");

test("Reflex fitting migrates legacy boxes in place and rejects incompatible stage or fitting", {
  skip: process.env.EVEJS_CLIENT_BUILD !== "3712181",
}, () => {
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const creation = require("../src/services/frontier/creationRuntime");
  const { getCreationModule, getCreationModuleForTemplate } = require("../src/services/frontier/creationStaticData");
  const { saveCreationPreset } = require("../src/services/frontier/creationPresetRuntime");
  const CreationService = require("../src/services/frontier/creationService");
  const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
  const { REFLEX_CREATION_CANDIDATE_REVISION } = require("../src/services/frontier/reflexCreationCandidate");
  const { LEGACY_CREATION_BOX_REVISION } = require("../src/services/frontier/legacyCreationBoxes3712181");

  const ownerID = 140971847;
  const stationID = 64000001;
  const shipID = 299878470;
  const turretID = shipID + 1;
  const repairerID = shipID + 2;
  const extraTurretID = shipID + 3;
  const { HANGAR, CREATION_FITTING } = inventory.ITEM_FLAGS;
  const session = { characterID: ownerID, shipid: shipID, stationid: stationID };
  const service = new CreationService();
  const preview = () => unwrapMarshalValue(service.Handle_preview_reflex_conversion([shipID], session));
  const activate = (revision?: number) => unwrapMarshalValue(service.Handle_activate_reflex_fitting(
    [shipID, REFLEX_CREATION_CANDIDATE_REVISION, revision], session,
  ));

  assert.equal(database.write("characters", String(ownerID), {
    characterID: ownerID, stationID, shipID, solarSystemID: 30000004,
  }).success, true);
  database.ensureTable("items");
  const seed = (itemID: number, typeID: number, locationID: number, flagID: number, state = {}) => {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID, singleton: 1, ...state });
    assert.equal(database.write("items", `/${itemID}`, item).success, true);
  };
  seed(shipID, 87847, stationID, HANGAR, { conditionState: { charge: 0.1 } });
  seed(turretID, 92402, shipID, 27, { moduleState: { online: false, damage: 0.125 } });
  seed(repairerID, 95316, shipID, 19);
  seed(extraTurretID, 92403, shipID, 28);
  inventory.resetInventoryStoreForTests();

  const box = getCreationModuleForTemplate(92402, 87847);
  assert.equal(box.typeID, 92402);
  assert.deepEqual(box.occupancy, getCreationModule(95325).occupancy);
  assert.equal(box.capability, undefined);
  assert.equal(getCreationModule(92402), null);
  assert.equal(getCreationModuleForTemplate(92402, 97520), null);

  assert.equal(activate().errorMsg, "REFLEX_LEGACY_BOX_REVISION_MISMATCH");
  const invalid = activate(LEGACY_CREATION_BOX_REVISION);
  assert.equal(invalid.errorMsg, "REFLEX_MIGRATION_LAYOUT_INVALID");
  assert.ok(invalid.blockers.some(({ params }) => params.reason === "LEGACY_BOX_FITTING_LIMIT" && params.family === "turret"));
  assert.equal(inventory.findItemById(turretID).flagID, 27);
  assert.equal(creation.readCreationState(inventory.findShipItemById(shipID)), null);

  assert.equal(inventory.removeInventoryItem(extraTurretID).success, true);
  const projected = preview();
  assert.equal(projected.success, true);
  assert.deepEqual(projected.data.blockers, []);
  assert.deepEqual(projected.data.layout.diagnostics, []);
  assert.deepEqual(projected.data.layout.reusedModules.map(({ itemID }) => itemID), [repairerID, turretID]);

  const activated = activate(LEGACY_CREATION_BOX_REVISION);
  assert.equal(activated.success, true, activated.errorMsg);
  const converted = inventory.findShipItemById(shipID);
  const stockCount = inventory.listContainerItems(ownerID, shipID, CREATION_FITTING).length;
  const fitted = inventory.findItemById(turretID);
  assert.equal(fitted.typeID, 92402);
  assert.equal(fitted.flagID, CREATION_FITTING);
  assert.equal(fitted.moduleState.online, false);
  assert.equal(fitted.moduleState.damage, 0.125);
  assert.equal(inventory.findItemById(repairerID).flagID, CREATION_FITTING);
  const placement = creation.readCreationState(converted).interiorPlacements.find(({ itemID }) => itemID === turretID);
  assert.ok(placement);
  assert.equal(saveCreationPreset(converted, ownerID, "Legacy box layout").success, true);
  assert.equal(activate().errorMsg, "REFLEX_LEGACY_BOX_REVISION_MISMATCH");
  assert.equal(activate(LEGACY_CREATION_BOX_REVISION).success, true);
  assert.equal(inventory.listContainerItems(ownerID, shipID, CREATION_FITTING).length, stockCount);

  const commit = (change) => unwrapMarshalValue(service.Handle_commit_management_draft([shipID, [change]], session));
  assert.deepEqual(commit({ op: "remove", itemID: turretID }), []);
  assert.equal(inventory.findItemById(turretID).flagID, inventory.ITEM_FLAGS.CARGO_HOLD);
  assert.deepEqual(commit({
    op: "add", itemID: turretID, typeID: 92402, partID: placement.partID,
    position: { x: placement.x, y: placement.y, z: placement.z }, rotation: placement.rotation,
  }), []);
  assert.equal(inventory.findItemById(turretID).flagID, CREATION_FITTING);
});
