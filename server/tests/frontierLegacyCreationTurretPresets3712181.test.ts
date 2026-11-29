import assert = require("node:assert/strict");
import test = require("node:test");

test("3712181 previews and applies a saved revision-one turret fit without rewriting the preset", {
  skip: process.env.EVEJS_CLIENT_BUILD !== "3712181",
}, () => {
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const creation = require("../src/services/frontier/creationRuntime");
  const presets = require("../src/services/frontier/creationPresetRuntime");
  const presetStore = require("../src/services/frontier/creationPresetStore");
  const { getCreationModule, getCreationModuleForTemplate } = require("../src/services/frontier/creationStaticData");
  const {
    getLegacyShipCreationCandidate,
    LEGACY_SHIP_CREATION_REVISION_KEY,
  } = require("../src/services/frontier/reflexCreationCandidate");
  const { planLegacyCreationBoxPlacements } = require("../src/services/frontier/legacyCreationPlacement3712181");

  const ownerID = 140972863;
  const shipID = 299878510;
  const hullTypeID = 87847;
  const turretID = shipID + 100;
  const turretTypeID = 92402;
  const stationID = 64000001;
  const { HANGAR, CREATION_FITTING } = inventory.ITEM_FLAGS;
  const { template, parts, revision } = getLegacyShipCreationCandidate(hullTypeID);
  const plan = creation.buildCreationSeedPlan(template);
  const stock = plan.map((entry, index) => ({ itemID: shipID + index + 1, typeID: entry.typeID }));
  const state = creation.buildSeededCreationState(template, shipID, plan, stock);
  // Reconstruct the old definition as it was fingerprinted by revision 1.
  const capacitor = getCreationModule(95325);
  const oldModule = (typeID: number) => typeID === turretTypeID ? {
    _key: typeID, typeID, graphicID: 35839,
    occupancy: capacitor.occupancy, placement: capacitor.placement, system: capacitor.system,
  } : getCreationModuleForTemplate(typeID, hullTypeID);
  const packed = planLegacyCreationBoxPlacements(template, parts,
    [{ itemID: turretID, typeID: turretTypeID, flagID: 27 }], oldModule);
  assert.deepEqual(packed.blockers, []);
  const [{ part_id: partID, position: [x, y, z], rotation: [rx, ry, rz] }] = packed.placements;
  const oldState = {
    ...state,
    modules: [...state.modules, { itemID: turretID, typeID: turretTypeID }],
    interiorPlacements: [...state.interiorPlacements, { itemID: turretID, partID, x, y, z,
      rotation: { x: rx, y: ry, z: rz } }],
  };
  const previous = presets.buildCanonicalComposition(oldState, template);
  assert.equal(previous.success, true);

  assert.equal(database.write("characters", String(ownerID), {
    characterID: ownerID, stationID, shipID, solarSystemID: 30000004,
  }).success, true);
  database.ensureTable("items");
  const seed = (itemID: number, typeID: number, locationID: number, flagID: number, state = {}) => {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID, singleton: 1, ...state });
    assert.equal(database.write("items", `/${itemID}`, item).success, true);
  };
  seed(shipID, hullTypeID, stationID, HANGAR, {
    customInfo: creation.customInfoWithCreationState({ customInfo: JSON.stringify({
      [LEGACY_SHIP_CREATION_REVISION_KEY]: revision,
    }) }, oldState),
  });
  for (const { itemID, typeID } of stock) seed(itemID, typeID, shipID, CREATION_FITTING);
  seed(turretID, turretTypeID, shipID, CREATION_FITTING, { moduleState: { online: false, damage: 0.125 } });
  inventory.resetInventoryStoreForTests();

  const saveOldRecord = (composition) => ({
    name: "Revision one turret",
    creationTypeID: hullTypeID,
    sdeBuild: "3712181",
    sdeFingerprint: presets._buildSdeFingerprintForTests(hullTypeID, composition, oldModule),
    compositionHash: presets.hashValue(composition),
    composition,
  });
  const saved = presetStore.createCreationPreset(ownerID, saveOldRecord(previous.data));
  assert.equal(saved.success, true, saved.errorMsg);
  const { presetID } = saved.data;
  const ship = () => inventory.findShipItemById(shipID);
  const summary = presets.listCreationPresets(ownerID).find(row => row.presetID === presetID).summary;
  assert.equal(summary.sdeCompatible, true);
  assert.equal(summary.interiorModuleCount, previous.data.interiorModules.length - 1);

  const preview = presets.previewCreationPreset(ship(), ownerID, presetID);
  assert.equal(preview.success, true, JSON.stringify(preview.diagnostics));
  assert.deepEqual(preview.data.additions, []);
  assert.deepEqual(preview.data.removals, []);
  const projectedMount = preview.data.desiredState.hardpoints.find(row => row.attachedItemID === turretID);
  assert.equal(inventory.findItemById(projectedMount.interiorItemID).typeID, 95303);
  assert.equal(creation.readCreationState(ship()).interiorPlacements.some(row => row.itemID === turretID), true);

  const applied = presets.applyCreationPreset(ship(), ownerID, presetID, preview.data.previewToken);
  assert.equal(applied.success, true, JSON.stringify(applied.diagnostics));
  const currentState = creation.readCreationState(ship());
  assert.equal(currentState.hardpoints.find(row => row.attachedItemID === turretID).interiorItemID, projectedMount.interiorItemID);
  assert.equal(currentState.interiorPlacements.some(row => row.itemID === turretID), false);
  assert.equal(inventory.findItemById(turretID).moduleState.damage, 0.125);
  assert.deepEqual(presetStore.getCreationPreset(ownerID, presetID), saved.data);

  const buildPlan = (record) => presets._buildPresetPlanForTests(ship(), ownerID, record);
  assert.equal(buildPlan({ ...saved.data, compositionHash: "corrupt" }).diagnostics[0].params.reason,
    "PRESET_COMPOSITION_CORRUPT");
  assert.equal(buildPlan({ ...saved.data, sdeFingerprint: "stale" }).diagnostics[0].params.reason,
    "PRESET_SDE_STALE");
  const full = { ...previous.data, hardpoints: previous.data.hardpoints.map(row => row.locatorSet === "weapons"
    ? { ...row, attachedExteriorTypeID: 95317 } : row) };
  assert.equal(buildPlan({ ...saved.data, ...saveOldRecord(full) }).diagnostics[0].params.reason,
    "PRESET_LEGACY_TURRET_HARDPOINT_UNAVAILABLE");
});
