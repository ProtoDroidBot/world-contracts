const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const test = require("node:test");
const root = path.resolve(__dirname, "../..");
// Config loading is confined before importing any server helper; no store opens.
const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "creation369snapshot-"));
process.env.EVEJS_CONFIG_DIR = temporary;
test.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
const { buildCreationSnapshot } = require("../src/services/frontier/creationCompatibility");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const { marshalEncode, marshalDecode } = require("../src/network/tcp/utils/marshal");
const target = { clientBuild: 3693609, compatibilityProfile: "frontier" };

function fixture(template, typeID = 95276) {
  const item = { itemID: 9988400000100, typeID, ownerID: 140000001 };
  const state = { modules: [], interiorPlacements: [], hardpoints: [] };
  for (const [index, interior] of template.interior_modules.entries()) {
    const itemID = 9988400000200 + index;
    state.modules.push({ itemID, typeID: interior.type_id, abilities: ["online", "offline"] });
    state.interiorPlacements.push({ itemID, partID: interior.part_id,
      x: interior.position[0], y: interior.position[1], z: interior.position[2],
      rotation: { x: interior.rotation[0], y: interior.rotation[1], z: interior.rotation[2] } });
  }
  state.hardpoints.push({ interiorItemID: state.modules[0].itemID, hardpointIndex: 0,
    creationID: item.itemID, partID: template.interior_modules[0].part_id,
    x: 1.25, y: -2.5, z: 3.75, rotation: { x: 0, y: 0, z: 0, w: 1 }, attachedItemID: null });
  return { item, state, template };
}
function snapshot(f, options = target) {
  return buildCreationSnapshot(f.item, f.item.ownerID, f.state, f.template, options);
}

test("369 Creation snapshot preserves part0, authored type IDs and nested vectors", () => {
  const f = fixture({ parts: { 0: { type_id: 97291, graphic_id: 123, position: [1, 2, 3], rotation: [0, 0, 0, 1], mirrored: true } },
    interior_modules: [{ type_id: 95323, part_id: 0, position: [-2, 7, 3], rotation: [0, 0, 90] }] });
  const actual = unwrapMarshalValue(snapshot(f));
  assert.deepEqual(actual.layout.parts[0], { type_id: 97291, position: { x: 1, y: 2, z: 3 },
    rotation: { x: 0, y: 0, z: 0, w: 1 }, mirrored: true });
  assert.deepEqual(actual.interior_placements[f.state.modules[0].itemID].position, { x: -2, y: 7, z: 3 });
  assert.equal(actual.interior_placements[f.state.modules[0].itemID].part_id, 0);
  assert.deepEqual(actual.hardpoints[0].position, { x: 1.25, y: -2.5, z: 3.75 });
});

test("369 snapshots reject missing authored part types and invalid geometry", () => {
  const f = fixture({ parts: { 0: { graphic_id: 123, position: [1, 2, 3], rotation: [0, 0, 0, 1] } },
    interior_modules: [{ type_id: 95323, part_id: 0, position: [-2, 7, 3], rotation: [0, 0, 0] }] });
  assert.throws(() => snapshot(f), /authored part type_id/);
  f.template.parts[0].type_id = 97291; f.template.parts[0].position[0] = Infinity;
  assert.throws(() => snapshot(f), /finite coordinates/);
});

test("historical and neighboring builds retain their existing snapshot shape", () => {
  const f = fixture({ parts: { 1: { graphic_id: 123, type_id: 97291, position: [1, 2, 3], rotation: [0, 0, 0, 1] } },
    interior_modules: [{ type_id: 95323, part_id: 1, position: [-2, 7, 3], rotation: [0, 0, 0] }] });
  const expected = unwrapMarshalValue(snapshot(f, { ...target, clientBuild: 3640684 }));
  assert.deepEqual(expected.layout.parts[1], { graphic_id: 123, x: 1, y: 2, z: 3, rotation: { x: 0, y: 0, z: 0, w: 1 } });
  for (const build of [3502403, 3693608, 3693610]) {
    assert.deepEqual(unwrapMarshalValue(snapshot(f, { ...target, clientBuild: build })), expected);
  }
  assert.deepEqual(unwrapMarshalValue(snapshot(f, { ...target, compatibilityProfile: "tranquility" })), expected);
});

test("all four actual target templates survive server marshal and unmodified target data-model readers", () => {
  const file = path.join(root, "_local/frontier-runtime-data/3693609-3551616/generated/data/creationTemplates/data.json");
  const templates = JSON.parse(fs.readFileSync(file, "utf8")).templates;
  const snapshots = [];
  for (const typeID of [95276, 97520, 98269, 98324]) {
    const template = templates.find(row => row._key === typeID);
    assert.ok(template);
    const encoded = marshalEncode(snapshot(fixture(template, typeID)), target);
    const decoded = unwrapMarshalValue(marshalDecode(encoded, target));
    assert.equal(Object.keys(decoded.layout.parts).length, Object.keys(template.parts).length);
    for (const [id, part] of Object.entries<any>(template.parts)) {
      if (part.mirrored !== undefined) assert.equal(typeof part.mirrored, "boolean", "Authored mirror flags must be booleans");
      assert.deepEqual(decoded.layout.parts[id], { type_id: part.type_id,
        position: { x: part.position[0], y: part.position[1], z: part.position[2] },
        rotation: { x: part.rotation[0], y: part.rotation[1], z: part.rotation[2], w: part.rotation[3] },
        mirrored: part.mirrored ?? false });
    }
    snapshots.push(decoded);
  }
  const archive = path.join(root, "clientbuilds/E6C7mc-Stillness-3693609/stillness/code.ccp");
  const python = process.env.EVEJS_FRONTIER_PYTHON312 || path.join(root, "_local/frontier-contract-python312/Scripts/python.exe");
  const args = ["-I", "-B", path.join(root, "tools/frontier-client/verify_3693609_creation_snapshot.py"), "--archive", archive, "--templates", file];
  if (process.env.EVEJS_CREATION369_SNAPSHOT_REPORT) args.push("--report", process.env.EVEJS_CREATION369_SNAPSHOT_REPORT);
  const input = JSON.stringify(snapshots, (_key, value) => {
    if (typeof value !== "bigint") return value;
    assert.ok(Number.isSafeInteger(Number(value)), "Oracle JSON transport must preserve every integer exactly");
    return Number(value);
  });
  const result = spawnSync(python, args, { input, encoding: "utf8" });
  assert.ifError(result.error); assert.equal(result.status, 0, result.stderr);
  const receipt = JSON.parse(result.stdout);
  assert.equal(receipt.status, "pass"); assert.equal(receipt.snapshots.length, 4);
  assert.ok(receipt.snapshots.every(row => row.rootPartZeroPreserved && row.parts > 0 && row.modules > 0));
});
