import assert = require("node:assert/strict");
import test = require("node:test");
import { fitTestModuleOnConvertedShip } from "./helpers/legacyCreationModuleFixture";

test("Reflex mounts legacy turrets on Weapon Receivers, including existing box fits", {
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

  const turret = getCreationModuleForTemplate(92402, 87847);
  assert.equal(turret.typeID, 92402);
  assert.deepEqual(turret.placement, { compatible_hardpoints: ["weapon"] });
  assert.equal(turret.occupancy, undefined);
  assert.deepEqual(getCreationModuleForTemplate(91205, 87847).occupancy, getCreationModule(95325).occupancy);
  assert.equal(getCreationModule(92402), null);
  assert.equal(getCreationModuleForTemplate(92402, 97520), null);

  assert.equal(activate().errorMsg, "REFLEX_LEGACY_BOX_REVISION_MISMATCH");
  assert.equal(activate(1).errorMsg, "REFLEX_LEGACY_BOX_REVISION_MISMATCH");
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
  assert.deepEqual(projected.data.layout.reusedModules.map(({ itemID }) => itemID), [repairerID]);
  assert.deepEqual(projected.data.layout.reusedTurrets.map(({ itemID }) => itemID), [turretID]);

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
  const state = creation.readCreationState(converted);
  const mount = state.hardpoints.find(({ attachedItemID }) => attachedItemID === turretID);
  assert.equal(inventory.findItemById(mount.interiorItemID).typeID, 95303);
  assert.equal(state.interiorPlacements.some(({ itemID }) => itemID === turretID), false);
  assert.equal(saveCreationPreset(converted, ownerID, "Legacy turret layout").success, true);
  assert.equal(activate().errorMsg, "REFLEX_LEGACY_BOX_REVISION_MISMATCH");
  assert.equal(activate(LEGACY_CREATION_BOX_REVISION).success, true);
  assert.equal(inventory.listContainerItems(ownerID, shipID, CREATION_FITTING).length, stockCount);

  const receiverIDs = new Set(state.modules.filter(({ typeID }) => typeID === 95303).map(({ itemID }) => itemID));
  const oldState = { ...state,
    hardpoints: state.hardpoints.map(point => point.attachedItemID === turretID ? { ...point, attachedItemID: null } : point),
    interiorPlacements: [...state.interiorPlacements,
      { itemID: turretID, partID: 0, x: 0, y: 0, z: 0, rotation: { x: 0, y: 0, z: 0 } }],
  };
  const writeLayout = (layout) => assert.equal(inventory.updateShipItem(shipID, row => ({ ...row,
    customInfo: creation.customInfoWithCreationState(row, layout),
  })).success, true);
  writeLayout({ ...oldState,
    modules: oldState.modules.filter(({ itemID }) => !receiverIDs.has(itemID)),
    interiorPlacements: oldState.interiorPlacements.filter(({ itemID }) => !receiverIDs.has(itemID)),
    hardpoints: oldState.hardpoints.filter(({ interiorItemID }) => !receiverIDs.has(interiorItemID)),
  });
  const withoutReceiver = inventory.findShipItemById(shipID);
  assert.ok(activate(LEGACY_CREATION_BOX_REVISION).blockers.some(({ code }) => code === "LEGACY_TURRET_HARDPOINT_UNAVAILABLE"));
  assert.deepEqual(inventory.findShipItemById(shipID), withoutReceiver);

  writeLayout(oldState);
  assert.equal(activate(1).errorMsg, "REFLEX_LEGACY_BOX_REVISION_MISMATCH");
  const upgraded = activate(LEGACY_CREATION_BOX_REVISION);
  assert.equal(upgraded.success, true, upgraded.errorMsg);
  const upgradedState = creation.readCreationState(inventory.findShipItemById(shipID));
  const upgradedMount = upgradedState.hardpoints.find(({ attachedItemID }) => attachedItemID === turretID);
  assert.ok(receiverIDs.has(upgradedMount.interiorItemID));
  assert.equal(upgradedState.interiorPlacements.some(({ itemID }) => itemID === turretID), false);
  assert.equal(inventory.listContainerItems(ownerID, shipID, CREATION_FITTING).length, stockCount);
  assert.equal(inventory.findItemById(turretID).moduleState.damage, 0.125);

  const commit = (change) => unwrapMarshalValue(service.Handle_commit_management_draft([shipID, [change]], session));
  assert.deepEqual(commit({ op: "detach", attachedItemID: turretID }), []);
  assert.equal(inventory.findItemById(turretID).flagID, inventory.ITEM_FLAGS.CARGO_HOLD);
  assert.deepEqual(commit({
    op: "attach", attachedItemID: turretID, typeID: 92402,
    interiorItemID: upgradedMount.interiorItemID, hardpointIndex: upgradedMount.hardpointIndex,
  }), []);
  assert.equal(inventory.findItemById(turretID).flagID, CREATION_FITTING);

  const effective = () => creation.getCreationDogmaContext(inventory.findShipItemById(shipID), ownerID)
    .data.moduleItems.find(({ itemID }) => itemID === turretID).moduleState.online;
  assert.equal(effective(), false);
  const ship = () => inventory.findShipItemById(shipID);
  const generator = upgradedState.modules.find(({ typeID }) => typeID === 95318);
  assert.equal(creation.setCreationModuleOnlineState(ship(), ownerID, generator.itemID, true, session).success, true);
  assert.equal(creation.setCreationModuleOnlineState(ship(), ownerID, upgradedMount.interiorItemID, true, session).errorMsg,
    "CREATION_CPU_BUDGET_EXCEEDED");
  const { typeID: processorTypeID } = require("../src/services/frontier/data/exotronicProcessor3712181.json");
  fitTestModuleOnConvertedShip(session, processorTypeID);
  assert.equal(creation.setCreationModuleOnlineState(
    inventory.findShipItemById(shipID), ownerID, upgradedMount.interiorItemID, true, session,
  ).success, true);
  assert.equal(effective(), true);
});
