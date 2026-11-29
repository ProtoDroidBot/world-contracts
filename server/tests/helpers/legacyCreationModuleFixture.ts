import assert = require("node:assert/strict");

export function fitTestModuleOnConvertedShip(session, typeID: number) {
  const inventory = require("../../src/services/inventory/itemStore");
  const creation = require("../../src/services/frontier/creationRuntime");
  const CreationService = require("../../src/services/frontier/creationService");
  const { unwrapMarshalValue } = require("../../src/services/_shared/serviceHelpers");
  const { getLegacyShipCreationCandidate } = require("../../src/services/frontier/reflexCreationCandidate");
  const { getCreationModuleForTemplate } = require("../../src/services/frontier/creationStaticData");
  const { planLegacyCreationBoxPlacements } = require("../../src/services/frontier/legacyCreationPlacement3712181");
  const { characterID, shipid, stationid } = session;
  const { HANGAR } = inventory.ITEM_FLAGS;
  const ship = inventory.findShipItemById(shipid);
  const state = creation.readCreationState(ship);
  const candidate = getLegacyShipCreationCandidate(ship.typeID);
  const grant = inventory.grantItemToCharacterLocation(characterID, stationid, HANGAR, typeID, 1, { singleton: 1 });
  assert.equal(grant.success, true, grant.errorMsg);
  const [module] = grant.data.items;
  const stockLayout = {
    ...candidate.template,
    interior_modules: state.interiorPlacements.map(placement => ({
      type_id: inventory.findItemById(placement.itemID).typeID, part_id: placement.partID,
      position: [placement.x, placement.y, placement.z],
      rotation: [placement.rotation.x, placement.rotation.y, placement.rotation.z],
    })),
  };
  const { placements, blockers } = planLegacyCreationBoxPlacements(stockLayout, candidate.parts, [module],
    id => getCreationModuleForTemplate(id, ship.typeID));
  assert.deepEqual(blockers, []);
  const [placement] = placements;
  const [x, y, z] = placement.position;
  const [rotationX, rotationY, rotationZ] = placement.rotation;
  assert.deepEqual(unwrapMarshalValue(new CreationService().Handle_commit_management_draft([shipid, [{
    op: "add", itemID: module.itemID, typeID, partID: placement.part_id, x, y, z, rotationX, rotationY, rotationZ,
    sourceLocationID: stationid, sourceFlagID: HANGAR,
  }]], session)), []);
}
