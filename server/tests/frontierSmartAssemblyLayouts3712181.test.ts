import assert = require("node:assert/strict");
import fs = require("node:fs");
import test = require("node:test");
import {
  getAuthoredSmartAssemblyLayout,
  isSmartNetworkNodePilotProvider,
  validateAuthoredSmartAssemblyLayout,
} from "../src/services/frontier/smartAssemblyLayouts";

const MINI_PRINTER = 87119;
const EMERGENCY_PRINTER = 95302;
const PROFILE = { clientBuild: 3712181, compatibilityProfile: "frontier" };
const ROTATION = { x: 0, y: 0, z: 0 };
const RELEASED_LAYOUT_FINGERPRINT = "2e647f4d6c0538360ea9d9d22f681fde30e6f22d1487b5fc74b17bbe2d8d1cca";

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

test("the 3712181 Mini Printer mesh maps the released fitting grid and preserves its preset fingerprint", () => {
  const layout = getAuthoredSmartAssemblyLayout(MINI_PRINTER, PROFILE);
  assert.equal(layout.status, "mapped");
  assert.equal(layout.version, 1);
  assert.equal(layout.build, PROFILE.clientBuild);
  assert.equal(layout.fingerprint, RELEASED_LAYOUT_FINGERPRINT);
  assert.equal(layout.template.parts[0].type_id, 28050);
  const part = layout.parts[28050];
  assert.deepEqual(part.cell_origin, [0, 18, 8]);
  assert.equal(part.cells.length, 54);
  assert.deepEqual(part.preview_model, {
    graphic_id: 28050,
    resource_path: "res:/dx9/model/deployables/printer_s_01v01/dep_printer_s_01v01.cmf",
    mesh_sha256: "76d1688372dcb74e93944a19c800371a694313fe9a91edf7f298e90e28fde156",
  });
  assert.deepEqual(layout.template.interior_modules, []);
  assert.equal(getAuthoredSmartAssemblyLayout(97520, PROFILE), null);
  assert.equal(getAuthoredSmartAssemblyLayout(MINI_PRINTER, { ...PROFILE, clientBuild: 3693609 }), null);
  assert.equal(getAuthoredSmartAssemblyLayout(MINI_PRINTER, { ...PROFILE, compatibilityProfile: "eve" }), null);
  layout.parts[28050].cells.pop();
  assert.equal(getAuthoredSmartAssemblyLayout(MINI_PRINTER, PROFILE).parts[28050].cells.length, 54);
});

test("an unavailable mesh mapping leaves the released fitting grid available", t => {
  const layoutPath = require.resolve("../src/services/frontier/smartAssemblyLayouts");
  const previous = require.cache[layoutPath];
  const read = fs.readFileSync;
  t.mock.method(fs, "readFileSync", (file, options) => {
    if (String(file).endsWith("miniPrinterMesh3712181.json")) throw new Error("Mesh mapping is unavailable");
    return read(file, options);
  });
  delete require.cache[layoutPath];
  t.after(() => { require.cache[layoutPath] = previous; });
  const legacy = require(layoutPath) as typeof import("../src/services/frontier/smartAssemblyLayouts");
  const layout = legacy.getAuthoredSmartAssemblyLayout(MINI_PRINTER, PROFILE);
  assert.equal(layout.status, "draft");
  assert.equal(layout.fingerprint, RELEASED_LAYOUT_FINGERPRINT);
  assert.equal(layout.parts[28050].preview_model, undefined);
  assert.deepEqual(layout.parts[28050].cells, getAuthoredSmartAssemblyLayout(MINI_PRINTER, PROFILE).parts[28050].cells);
  assert.deepEqual(legacy.validateAuthoredSmartAssemblyLayout({
    templateTypeID: MINI_PRINTER,
    modules: [{ itemID: 1, typeID: EMERGENCY_PRINTER }],
    interiorPlacements: [place(1, -3, 2)],
    hardpoints: [],
  }, PROFILE), []);
});

test("an invalid Wave 2 preview descriptor leaves a valid layout and its presets available", t => {
  const printerTypeID = 88067;
  const printerGraphicID = 28049;
  const printerModuleTypeID = 97517;
  const layoutPath = require.resolve("../src/services/frontier/smartAssemblyLayouts");
  const previous = require.cache[layoutPath];
  const read = fs.readFileSync;
  t.mock.method(fs, "readFileSync", (file, options) => {
    const data = read(file, options);
    if (!String(file).endsWith("wave2AssemblyMeshes3712181.json")) return data;
    const mapping = JSON.parse(String(data));
    mapping.layouts[printerTypeID].preview_model.graphic_id = 28050;
    return JSON.stringify(mapping);
  });
  delete require.cache[layoutPath];
  t.after(() => { require.cache[layoutPath] = previous; });
  const withoutPreview = require(layoutPath) as typeof import("../src/services/frontier/smartAssemblyLayouts");
  const layout = withoutPreview.getAuthoredSmartAssemblyLayout(printerTypeID, PROFILE);
  const original = getAuthoredSmartAssemblyLayout(printerTypeID, PROFILE);
  assert.equal(layout.parts[printerGraphicID].preview_model, undefined);
  assert.equal(layout.fingerprint, original.fingerprint);
  assert.deepEqual(layout.parts[printerGraphicID].cells, original.parts[printerGraphicID].cells);
  assert.deepEqual(withoutPreview.validateAuthoredSmartAssemblyLayout({
    templateTypeID: printerTypeID,
    modules: [{ itemID: 1, typeID: printerModuleTypeID }],
    interiorPlacements: [place(1, 0)],
    hardpoints: [],
  }, PROFILE), []);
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

test("the Network Node has room for both resource providers alongside its released printer fit", () => {
  const networkNode = 88092;
  const generator = 95318;
  const processor = 190000004;
  const layout = getAuthoredSmartAssemblyLayout(networkNode, PROFILE);
  assert.equal(layout.fingerprint, "8a6e52dc6a36d18eecf6532402664676d37ebfe5f555708164c7367b58d0e963");
  assert.equal(layout.parts[28034].cells.length, 150);
  assert.equal(layout.modules[generator].online_effect_id, 16);
  assert.equal(layout.modules[processor].online_effect_id, undefined);
  assert.equal(isSmartNetworkNodePilotProvider(networkNode, generator), true);
  assert.equal(isSmartNetworkNodePilotProvider(networkNode, processor), true);
  assert.equal(isSmartNetworkNodePilotProvider(networkNode, EMERGENCY_PRINTER), false);
  assert.equal(isSmartNetworkNodePilotProvider(87566, generator), false);

  const fit = (types: number[], interiorPlacements: ReturnType<typeof place>[]) =>
    validateAuthoredSmartAssemblyLayout({ templateTypeID: networkNode,
      modules: types.map((typeID, index) => ({ itemID: index + 1, typeID })), interiorPlacements,
    }, PROFILE);
  const printerFit = place(1, 0);
  const generatorFit = place(2, 3);
  const processorFit = place(3, 5);
  assert.deepEqual(fit([EMERGENCY_PRINTER], [printerFit]), []);
  assert.deepEqual(fit([EMERGENCY_PRINTER, generator, processor], [printerFit, generatorFit, processorFit]), []);
  assert.ok(fit([generator, generator], [place(1, 0), place(2, 3)])
    .some(({ code }) => code === "multiplicity_exceeded"));
  assert.ok(fit([processor, processor], [place(1, 0), place(2, 3)])
    .some(({ code }) => code === "multiplicity_exceeded"));
  assert.ok(validate([place(1, -3)], generator).some(({ params }) => params.reason === "CREATION_MODULE_NOT_FOUND"));
});

test("Heavy production layouts retain standard presets and accept one module per bay", () => {
  const families = [
    { host: 87120, standardHost: 88067, normal: 97517, heavy: 190000002, separate: { z: 3 },
      fingerprint: "cac37140c63042fbc6bb6c802137efb4bb3e9bcd8042fffe39ae1afcb0854b29" },
    { host: 88064, standardHost: 88063, normal: 97518, heavy: 190000003, separate: { y: 2 },
      fingerprint: "0024d9c3bd1a5f75da9edb2e7a710aead39a7baab2307d85ed868739d2cc0b71" },
  ];
  for (const { host, standardHost, normal, heavy, separate, fingerprint } of families) {
    const layout = getAuthoredSmartAssemblyLayout(host, PROFILE);
    assert.equal(layout.fingerprint, fingerprint);
    assert.deepEqual(Object.keys(layout.modules), [String(normal), String(heavy)]);
    assert.deepEqual(layout.modules[heavy].occupancy, layout.modules[normal].occupancy);
    const validateBay = (templateTypeID: number, typeIDs: number[], interiorPlacements: ReturnType<typeof place>[]) =>
      validateAuthoredSmartAssemblyLayout({ templateTypeID,
        modules: typeIDs.map((typeID, index) => ({ itemID: index + 1, typeID })), interiorPlacements,
      }, PROFILE);

    assert.deepEqual(validateBay(host, [normal], [place(1, 0)]), []);
    assert.deepEqual(validateBay(host, [heavy], [place(1, 0)]), []);
    assert.deepEqual(validateBay(host, [normal, heavy], [place(1, 0), { ...place(2, 0), ...separate }])
      .map(({ code, params }) => [code, params.capability]), [["capability_exceeded", "industry"]]);
    assert.ok(validateBay(standardHost, [heavy], [place(1, 0)])
      .some(({ params }) => params.reason === "CREATION_MODULE_NOT_FOUND"));
  }
});
