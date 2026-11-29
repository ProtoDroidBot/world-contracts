import assert = require("node:assert/strict");
import test = require("node:test");
import {
  getAuthoredSmartAssemblyLayout,
  validateAuthoredSmartAssemblyLayout,
} from "../src/services/frontier/smartAssemblyLayouts";

const MINI_PRINTER = 87119;
const EMERGENCY_PRINTER = 95302;
const PROFILE = { clientBuild: 3712181, compatibilityProfile: "frontier" };
const ROTATION = { x: 0, y: 0, z: 0 };

function place(itemID: number, x: number, y = 0, rotation = ROTATION) {
  return { itemID, partID: 0, x, y, z: 0, rotation };
}

function validate(interiorPlacements: ReturnType<typeof place>[], typeID = EMERGENCY_PRINTER) {
  return validateAuthoredSmartAssemblyLayout({
    templateTypeID: MINI_PRINTER,
    modules: interiorPlacements.map(({ itemID }) => ({ itemID, typeID })),
    interiorPlacements,
    hardpoints: [],
  }, PROFILE);
}

test("the draft catalog is scoped to the 3712181 Frontier Mini Printer", () => {
  const layout = getAuthoredSmartAssemblyLayout(MINI_PRINTER, PROFILE);
  assert.equal(layout.status, "draft");
  assert.equal(layout.version, 1);
  assert.equal(layout.build, PROFILE.clientBuild);
  assert.match(layout.fingerprint, /^[a-f0-9]{64}$/);
  assert.equal(layout.template.parts[0].type_id, 28050);
  assert.equal(layout.parts[28050].cells.length, 54);
  assert.deepEqual(layout.template.interior_modules, []);
  assert.equal(getAuthoredSmartAssemblyLayout(97520, PROFILE), null);
  assert.equal(getAuthoredSmartAssemblyLayout(MINI_PRINTER, { ...PROFILE, clientBuild: 3693609 }), null);
  assert.equal(getAuthoredSmartAssemblyLayout(MINI_PRINTER, { ...PROFILE, compatibilityProfile: "eve" }), null);
  layout.parts[28050].cells.pop();
  assert.equal(getAuthoredSmartAssemblyLayout(MINI_PRINTER, PROFILE).parts[28050].cells.length, 54);
});

test("the native Creation grid accepts an empty layout and multiple placements for the allowed module", () => {
  assert.deepEqual(validate([]), []);
  assert.deepEqual(validate([place(1, -3)]), []);
  assert.deepEqual(validate([place(1, 0, 2)]), []);
  assert.deepEqual(validate([place(1, 0, 0, { ...ROTATION, z: 90 })]), []);
});

test("the assembly allowlist, footprint, overlap and multiplicity constrain placements", () => {
  assert.ok(validate([place(1, 1)]).some(({ params }) => params.reason === "CELL_OUTSIDE_PART"));
  assert.ok(validate([place(1, 0, 0, { ...ROTATION, z: 45 })])
    .some(({ params }) => params.reason === "UNSUPPORTED_GRID_TRANSFORM"));
  assert.ok(validate([place(1, -3)], 95759).some(({ params }) => params.reason === "CREATION_MODULE_NOT_FOUND"));

  const crowded = validate([place(1, -3), place(2, -2)]);
  assert.ok(crowded.some(({ params }) => params.reason === "CELL_OCCUPIED"));
  const separated = validate([place(1, -3), place(2, 0)]);
  assert.deepEqual(separated.map(({ code }) => code), ["multiplicity_exceeded"]);
});
