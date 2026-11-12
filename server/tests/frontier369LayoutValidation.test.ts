"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const config = require("../src/config");
const validation = require("../src/services/frontier/creationLayoutValidation");
const target = { clientBuild: 3693609, compatibilityProfile: "frontier" };

test("exact369 occupancy boxes rotate around X then Y then Z without planar reflection or recentering", () => {
  const cells = validation.moduleCells369({ occupancy: { length: 2, width: 3, height: 2 } });
  assert.equal(cells.length, 12);
  assert.deepEqual(validation.rotate369Cells([{ x: 1, y: 2, z: 3 }], { x: 90, y: 90, z: 90 }), [[3, 2, -1]]);
  assert.deepEqual(validation.rotate369Cells([{ x: 1, y: 2, z: 3 }], { x: 180, y: 0, z: 0 }), [[1, -2, -3]]);
  assert.equal(validation.rotate369Cells(cells, { x: 45, y: 0, z: 0 }), null);
  assert.equal(validation.moduleCells369({ occupancy: { length: 2, width: 0, height: 2 } }), null);
});

test("historical profiles retain graphic-based planar occupancy and reflection rules", () => {
  const definition = { placement: { occupancy: { cells: [{ x: 0, y: 0 }, { x: 1, y: 0 }] } } };
  const template = { typeID: 95276, parts: { 1: { graphic_id: 123 } } };
  const state = { templateTypeID: 95276, modules: [{ itemID: 1, typeID: 2 }],
    interiorPlacements: [{ itemID: 1, partID: 1, x: 0, y: 0, z: 0, rotation: { x: 180, y: 0, z: 0 } }], hardpoints: [] };
  const options = { clientBuild: 3640684, compatibilityProfile: "frontier", getModule: () => definition,
    getPart: id => id === 123 ? { cells: [{ x: 0, y: 0 }, { x: 1, y: 0 }] } : null };
  assert.deepEqual(validation.validateCreationLayout(state, template, options), []);
  assert.deepEqual(validation.transformCreationCellOffsets(definition.placement.occupancy.cells,
    { x: 180, y: 0, z: 0 }), [[1, 0, 0], [0, 0, 0]]);
});

test("all four real369 authored module layouts validate; bounds, overlap, missing parts and invalid rotations stay blocked", {
  skip: process.env.EVEJS_TEST_3693609_CREATION_CATALOG !== "1",
}, t => {
  const staticData = require("../src/services/frontier/creationStaticData");
  const old = [config.clientBuild, config.clientCompatibilityProfile];
  config.clientBuild = 3693609; config.clientCompatibilityProfile = "frontier";
  t.after(() => { [config.clientBuild, config.clientCompatibilityProfile] = old; });
  const reports = [];
  for (const typeID of [97520, 95276, 98269, 98324]) {
    const template = staticData.getCreationTemplate(typeID);
    assert.ok(template);
    const state = validation.buildCreationValidationStateFromTemplate(template);
    assert.deepEqual(validation.validateCreationLayout(state, template, target), [], `authored ${typeID} must validate`);
    const invalid = structuredClone(state);
    invalid.interiorPlacements[0].z += 10000;
    assert.ok(validation.validateCreationLayout(invalid, template, target).some(row => row.params.reason === "CELL_OUTSIDE_PART"));
    const overlap = structuredClone(state);
    const cargoIDs = new Set(state.modules.filter(module => module.typeID === 95315).map(module => module.itemID));
    const cargoPlacements = overlap.interiorPlacements.filter(placement => cargoIDs.has(placement.itemID));
    assert.ok(cargoPlacements.length >= 2);
    Object.assign(cargoPlacements[1], { ...cargoPlacements[0], itemID: cargoPlacements[1].itemID });
    assert.ok(validation.validateCreationLayout(overlap, template, target).some(row => row.params.reason === "CELL_OCCUPIED"));
    const noPart = structuredClone(state);
    delete noPart.interiorPlacements[0].partID;
    assert.ok(validation.validateCreationLayout(noPart, template, target).some(row => row.code === "invalid_part"));
    const rotated = structuredClone(state);
    rotated.interiorPlacements[0].rotation.x = 45;
    assert.ok(validation.validateCreationLayout(rotated, template, target).some(row => row.params.reason === "UNSUPPORTED_GRID_TRANSFORM"));
    reports.push({ typeID, modules: state.modules.length, placements: state.interiorPlacements.length,
      hardpoints: state.hardpoints.length, authoredLayoutValid: true, outsideBoundsRejected: true,
      overlapRejected: true, missingPartRejected: true, invalidRotationRejected: true });
  }
  if (process.env.EVEJS_TEST_3693609_LAYOUT_REPORT) require("node:fs").writeFileSync(
    process.env.EVEJS_TEST_3693609_LAYOUT_REPORT, JSON.stringify({ build: 3693609, nativeSource:
      "_local/frontier-evidence/3693609-creation-layout-source.txt", liveStateMutated: false, layouts: reports }, null, 2) + "\n");
});
