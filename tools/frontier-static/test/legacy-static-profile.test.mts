import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { validateSnapshot } from "../validate-frontier-static.mjs";
import { validateDatabase } from "../build-frontier-database.mjs";
import { auditTypeListSnapshot } from "../type-list-audit.mjs";
import { PHASE4_SOURCE_HASHES } from "../lib/static-schema.mjs";

// Historical schema metadata remains available to discovery, but the current
// snapshot/database validators require complete collision and modern authority.
// Legacy blueprint conversion is no longer a validator capability; declared
// JSONL outputs still receive byte, hash and record-count integrity checks.
function fixture(t: { after: (fn: () => void) => void }) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-profile-validation-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  // One CollisionData.Items table containing collision ID 1 and no geometry.
  const collisionBytes = Buffer.alloc(44);
  for (const [offset, value] of [[4, 6], [6, 8], [8, 4], [28, 6], [30, 8], [32, 4]]) {
    collisionBytes.writeUInt16LE(value, offset);
  }
  for (const [offset, value] of [[0, 12], [12, 8], [16, 4], [20, 1], [24, 12], [36, 8], [40, 1]]) {
    collisionBytes.writeUInt32LE(value, offset);
  }
  const collision = { path: "bundle.collision", schema: "destiny.buffers.CollisionData",
    bytes: collisionBytes.length, sha256: crypto.createHash("sha256").update(collisionBytes).digest("hex"),
    items: 1, minCollisionID: 1, maxCollisionID: 1, meshItems: 0, uniformItems: 0 };
  fs.writeFileSync(path.join(root, collision.path), collisionBytes);
  const manifest: {
    format: string; schemaProfile: string;
    source: { client: { build: number }; collisionBundle: typeof collision };
    assets: { collisionBundle?: typeof collision };
    outputs: Record<string, { records: number; bytes: number; sha256: string }>;
  } = { format: "evejs-frontier-static-v1", schemaProfile: "frontier-phase4-2703993-v1",
    source: { client: { build: 2703993 }, collisionBundle: { ...collision },
      ...Object.fromEntries(Object.entries(PHASE4_SOURCE_HASHES).map(([key, sha256]) => [key, { sha256 }])) },
    assets: { collisionBundle: { ...collision } }, outputs: {} };
  const requiredListIDs = [36, 142, 231, 336, 492, 601, 612, 861, 923, 985];
  const rows: Record<string, Record<string, unknown>[]> = {
    "_sde.jsonl": [{ _key: "sde", buildNumber: 2703993 }],
    "categories.jsonl": [{ _key: 1 }], "groups.jsonl": [{ _key: 1, categoryID: 1 }],
    "types.jsonl": [0, 1].map(_key => ({ _key, groupID: 1, name: { en: "Type " + _key } })),
    "dogmaAttributes.jsonl": [], "dogmaEffects.jsonl": [], "typeDogma.jsonl": [],
    "creationHardpointTypes.jsonl": [], "creationModules.jsonl": [],
    "creationParts.jsonl": [{ _key: 1 }],
    "creationTemplates.jsonl": [{ _key: 1, parts: { hull: {
      graphic_id: 1, position: [0, 0, 0], rotation: [0, 0, 0],
    } }, interior_modules: [] }],
    "frontierDungeonTemplates.jsonl": [{ _key: 20, dungeonID: 20, rooms: [], triggers: [] }],
    "landscapeDungeonTemplates.jsonl": [{ _key: 30, dungeonID: 30, rooms: [] }],
    "landscapeEcosystems.jsonl": [{ _key: 40, ecosystemID: 40, entryDungeonID: 30,
      naturalWorldPatterns: [], brokenWorldPatterns: [] }],
    "landscapeSites.jsonl": [{ _key: 50, siteID: 50, solarSystemID: 100, typeID: 1,
      ecosystemID: 40, dungeonID: 30, featureKind: "asteroidBelt", position: { x: 0, y: 0, z: 0 } }],
    "locationCache.jsonl": [], "mapConstellations.jsonl": [], "mapJumps.jsonl": [],
    "mapLagrangePoints.jsonl": [], "mapMoons.jsonl": [], "mapPlanets.jsonl": [], "mapRegions.jsonl": [],
    "mapSolarSystems.jsonl": [{ _key: 100, starID: 10, sunTypeID: 1 }], "mapStargates.jsonl": [],
    "mapStars.jsonl": [{ _key: 10, solarSystemID: 100, typeID: 1 }],
    "npcStations.jsonl": [{ _key: 200, solarSystemID: 100, typeID: 1 }],
    "spaceComponentsByType.jsonl": [{ _key: 90184, smartDeployable: { constructionSite: 91717 } },
      { _key: 91717, assemblyConstruction: {} }],
    "typeLists.jsonl": requiredListIDs.map(_key => ({ _key, includedTypeIDs: [1] })),
  };
  function writeManifest() {
    fs.writeFileSync(path.join(root, "frontier-extraction-manifest.json"), JSON.stringify(manifest));
  }
  function write(file: string, value: Record<string, unknown>[]) {
    rows[file] = value;
    const payload = value.map(row => JSON.stringify(row) + "\n").join("");
    fs.writeFileSync(path.join(root, file), payload);
    manifest.outputs[file] = { records: value.length, bytes: Buffer.byteLength(payload),
      sha256: crypto.createHash("sha256").update(payload).digest("hex") };
    writeManifest();
  }
  for (const [file, value] of Object.entries(rows)) write(file, value);
  return { root, rows, manifest, write, writeManifest };
}

test("complete snapshots retain collision, dungeon, map and landscape authority", async t => {
  const f = fixture(t);
  const checked = await validateSnapshot(f.root);
  assert.equal(checked.build, 2703993);
  assert.equal(checked.collisionItems, 1);
  assert.equal(checked.frontierDungeons, 1);
  assert.equal(checked.systems, 1);
  assert.equal(checked.landscapeSites, 1);
});

test("historical schema metadata cannot waive collision validation for any client build", async t => {
  const f = fixture(t);
  delete f.manifest.assets.collisionBundle;
  for (const build of [2703993, 3502403]) {
    f.manifest.source.client.build = build;
    f.writeManifest();
    await assert.rejects(validateSnapshot(f.root), /missing the collision bundle/);
  }
});

test("collision bytes and selected-client source identity remain authoritative", async t => {
  const f = fixture(t);
  f.manifest.source.collisionBundle.sha256 = "0".repeat(64);
  f.writeManifest();
  await assert.rejects(validateSnapshot(f.root), /does not match the selected client source/);
  f.manifest.source.collisionBundle.sha256 = f.manifest.assets.collisionBundle.sha256;
  f.writeManifest();
  fs.appendFileSync(path.join(f.root, "bundle.collision"), " ");
  await assert.rejects(validateSnapshot(f.root), /Collision bundle byte size mismatch/);
});

test("historical metadata cannot conceal missing or empty modern creation and landscape data", async t => {
  const f = fixture(t);
  delete f.manifest.outputs["creationParts.jsonl"];
  f.writeManifest();
  await assert.rejects(validateSnapshot(f.root), /missing required output: creationParts/);
  const templates = f.rows["creationTemplates.jsonl"];
  f.write("creationTemplates.jsonl", []);
  f.write("creationParts.jsonl", []);
  await assert.rejects(validateSnapshot(f.root), /no hull parts/);
  f.write("creationParts.jsonl", [{ _key: 1 }]);
  f.write("creationTemplates.jsonl", templates);
  f.write("landscapeSites.jsonl", []);
  await assert.rejects(validateSnapshot(f.root), /landscape contains no sites/);
});

test("historical metadata cannot waive Relay construction component authority", async t => {
  const f = fixture(t);
  f.write("spaceComponentsByType.jsonl", [{ _key: 90184, smartDeployable: { constructionSite: 91717 } }]);
  await assert.rejects(validateSnapshot(f.root), /construction site 91717 has no assemblyConstruction/);
});

test("snapshot validation rejects broken dungeon and Creation references", async t => {
  const f = fixture(t);
  f.write("frontierDungeonTemplates.jsonl", [{ _key: 20, dungeonID: 20, triggers: [],
    rooms: [{ roomID: 1, objects: [{ objectID: 1, typeID: 999 }] }] }]);
  await assert.rejects(validateSnapshot(f.root), /unknown type 999/);
  f.write("frontierDungeonTemplates.jsonl", [{ _key: 20, dungeonID: 20, rooms: [], triggers: [] }]);
  f.write("creationTemplates.jsonl", [{ _key: 1, parts: { hull: {
    graphic_id: 999, position: [0, 0, 0], rotation: [0, 0, 0],
  } } }]);
  await assert.rejects(validateSnapshot(f.root), /unknown graphic 999/);
});

test("required and optional outputs retain hash and record-count attestation", async t => {
  const f = fixture(t);
  const typesPath = path.join(f.root, "types.jsonl");
  const payload = fs.readFileSync(typesPath, "utf8");
  fs.writeFileSync(typesPath, payload.replace("Type 1", "TypE 1"));
  await assert.rejects(validateSnapshot(f.root), /SHA-256 mismatch: types/);
  fs.writeFileSync(typesPath, payload);
  f.write("blueprints.jsonl", [{ _key: 1, activities: { manufacturing: { time: 5 } } }]);
  f.manifest.outputs["blueprints.jsonl"].records += 1;
  f.writeManifest();
  await assert.rejects(validateSnapshot(f.root), /Record count mismatch: blueprints/);
});

test("historical geography cannot waive the current one-star-per-system requirement", async t => {
  const f = fixture(t);
  f.write("mapSolarSystems.jsonl", [...f.rows["mapSolarSystems.jsonl"],
    { _key: 101, starID: 0, sunTypeID: 0, sourceHasStar: false }]);
  await assert.rejects(validateSnapshot(f.root), /Every Frontier system must have exactly one star/);
});

test("historical metadata cannot downgrade missing NPC lists or hide empty and invalid references", t => {
  const f = fixture(t);
  assert.equal(auditTypeListSnapshot(f.root, f.manifest).errors.length, 0);
  const required = f.rows["typeLists.jsonl"].filter(row => ![861, 923, 985].includes(Number(row._key)));
  f.write("typeLists.jsonl", required);
  const missing = auditTypeListSnapshot(f.root, f.manifest);
  assert.deepEqual(missing.errors.filter(issue => issue.code === "missing-runtime-list").map(issue => issue.listID), [861, 923, 985]);
  f.write("typeLists.jsonl", [...required, { _key: 861, includedTypeIDs: [] }]);
  assert.ok(auditTypeListSnapshot(f.root, f.manifest).errors.some(issue => issue.code === "empty-runtime-list" && issue.listID === 861));
  f.write("typeLists.jsonl", required.filter(row => row._key !== 142));
  assert.ok(auditTypeListSnapshot(f.root, f.manifest).errors.some(issue => issue.code === "missing-runtime-list" && issue.listID === 142));
  f.write("typeLists.jsonl", [...required, { _key: 861, includedTypeIDs: [999] }]);
  assert.ok(auditTypeListSnapshot(f.root, f.manifest).errors.some(issue => issue.code === "unknown-reference"));
});

function databaseFixture(t: { after: (fn: () => void) => void }) {
  const f = fixture(t);
  const data = path.join(f.root, "database");
  const writeTable = (name: string, value: object) => {
    fs.mkdirSync(path.join(data, name), { recursive: true });
    fs.writeFileSync(path.join(data, name, "data.json"), JSON.stringify(value));
  };
  for (const [name, key, source] of [
    ["solarSystems", "solarSystems", "mapSolarSystems"], ["stargates", "stargates", "mapStargates"],
    ["creationHardpointTypes", "hardpointTypes", "creationHardpointTypes"], ["creationModules", "modules", "creationModules"],
    ["creationParts", "parts", "creationParts"], ["creationTemplates", "templates", "creationTemplates"],
    ["frontierDungeonTemplates", "dungeons", "frontierDungeonTemplates"],
    ["landscapeDungeonTemplates", "dungeons", "landscapeDungeonTemplates"],
    ["landscapeEcosystems", "ecosystems", "landscapeEcosystems"], ["landscapeSites", "sites", "landscapeSites"],
    ["spaceComponentsByType", "types", "spaceComponentsByType"],
  ]) writeTable(name, { [key]: f.rows[source + ".jsonl"] });
  writeTable("solarSystems", { solarSystems: [{ solarSystemID: 100 }] });
  writeTable("celestials", { celestials: [{ kind: "sun", itemID: 10 }] });
  writeTable("stations", { stations: [{ stationID: 200 }] });
  writeTable("itemTypes", { types: [{ typeID: 1, tags: [] }] });
  function writeTypeLists(replaceListID?: number) {
    writeTable("clientTypeLists", { schemaVersion: 2, source: {
      typeListsSha256: f.manifest.outputs["typeLists.jsonl"].sha256, typesSha256: f.manifest.outputs["types.jsonl"].sha256,
    }, typeLists: f.rows["typeLists.jsonl"].map(row => ({ listID: row._key === replaceListID ? 9999 : row._key,
      includedTypeListIDs: [], excludedTypeListIDs: [], includedTags: [], excludedTags: [], filterByTags: [] })) });
  }
  writeTypeLists();
  writeTable("characters", {});
  const database = { build: 2703993, profile: "frontier", schemaProfile: f.manifest.schemaProfile,
    assets: {}, bootstrap: { stationID: 200, solarSystemID: 100 } };
  return { ...f, data, database, writeTable, writeTypeLists };
}

test("generated databases retain exact authority counts and selected build identity", t => {
  const f = databaseFixture(t);
  const checked = validateDatabase(f.data, f.manifest, f.database);
  assert.equal(checked.systems, 1);
  assert.equal(checked.creationParts, 1);
  assert.equal(checked.landscapeSites, 1);
  assert.deepEqual(checked.bootstrap, f.database.bootstrap);
  assert.throws(() => validateDatabase(f.data, f.manifest, { ...f.database, build: 3502403 }), /build does not match/);
  assert.throws(() => validateDatabase(f.data, f.manifest, { ...f.database, profile: "tranquility" }), /does not declare the Frontier profile/);
  f.writeTable("creationParts", { parts: [] });
  assert.throws(() => validateDatabase(f.data, f.manifest, f.database), /creationParts count mismatch/);
});

test("generated historical metadata cannot waive Relay, required NPC lists or bootstrap authority", t => {
  const f = databaseFixture(t);
  f.writeTypeLists(861);
  assert.throws(() => validateDatabase(f.data, f.manifest, f.database), /missing list 861/);
  f.writeTypeLists();
  assert.throws(() => validateDatabase(f.data, f.manifest, { ...f.database,
    bootstrap: { stationID: 999, solarSystemID: 100 } }), /Bootstrap station is absent/);
  f.writeTable("spaceComponentsByType", { types: [] });
  assert.throws(() => validateDatabase(f.data, f.manifest, f.database), /Relay component data/);
});
