import assert = require("node:assert/strict");
import test = require("node:test");

import { planLegacyCreationBoxPlacements } from "../src/services/frontier/legacyCreationPlacement3712181";

const { validateCreationTemplateLayout } = require("../src/services/frontier/creationLayoutValidation");
const candidate = require("../src/services/frontier/data/reflexCreation3712181.json");

test("3712181 packs eight capacitor-sized legacy modules into the mesh-derived Reflex hull", {
  skip: process.env.EVEJS_CLIENT_BUILD !== "3712181",
}, () => {
  const { getCreationModule } = require("../src/services/frontier/creationStaticData");
  const occupancy = getCreationModule(95325).occupancy;
  assert.deepEqual(occupancy, { length: 1, width: 2, height: 3 });
  const boxTypeIDs = new Set([410001, 410002]);
  const getModule = (typeID: number) => boxTypeIDs.has(typeID)
    ? { _key: typeID, placement: {}, occupancy }
    : getCreationModule(typeID);
  const legacyItems = [11, 19, 20, 21, 22, 27, 28, 37].map((flagID, index) => ({
    itemID: 2000 + index,
    typeID: 410001 + index % 2,
    flagID,
  }));

  for (const withRepairer of [false, true]) {
    const template = structuredClone(candidate.template);
    const fittedItems = legacyItems.filter((item) => !withRepairer || item.flagID !== 19);
    if (withRepairer) template.interior_modules.push({
      ...candidate.legacyLayout.repairerPlacement,
      type_id: 95316,
      hardpoints: [],
    });
    const originalTemplate = structuredClone(template);
    const { placements, blockers } = planLegacyCreationBoxPlacements(template, candidate.parts, fittedItems, getModule);
    assert.deepEqual(blockers, []);
    assert.deepEqual(placements.map((placement) => placement.itemID), fittedItems.map((item) => item.itemID));
    assert.deepEqual(placements.map((placement) => placement.type_id), fittedItems.map((item) => item.typeID));
    assert.deepEqual(template, originalTemplate);
    assert.deepEqual(
      planLegacyCreationBoxPlacements(template, candidate.parts, [...fittedItems].reverse(), getModule).placements,
      placements,
    );
    template.interior_modules.push(...placements);
    assert.deepEqual(validateCreationTemplateLayout(template, {
      clientBuild: 3712181,
      compatibilityProfile: "frontier",
      getPart: (typeID: number) => candidate.parts[typeID],
      getModule,
    }), []);
  }
});

test("legacy box placement reports the first unplaced item and discards a partial layout", () => {
  const template = { parts: { "0": { type_id: 1 } }, interior_modules: [] };
  const parts = { 1: { cells: [0, 1].flatMap((y) => [0, 1, 2].map((z) => ({ x: 0, y, z }))) } };
  const getModule = () => ({ occupancy: { length: 1, width: 2, height: 3 } });
  const first = { itemID: 2000, typeID: 410001, flagID: 11 };
  const second = { itemID: 2001, typeID: 410001, flagID: 19 };
  assert.equal(planLegacyCreationBoxPlacements(template, parts, [first], getModule).placements.length, 1);
  const result = planLegacyCreationBoxPlacements(template, parts, [second, first], getModule);
  assert.deepEqual(result, {
    placements: [],
    blockers: [{ code: "LEGACY_BOX_PLACEMENT_UNAVAILABLE", ...second }],
  });
});
