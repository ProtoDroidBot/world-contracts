import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { ARCHIVE_SHA256, bindBootstrapCapsules, configureLocalTestCredentials, emptyWorldAuthorities, indexWorld, LOCAL_TEST_PASSWORD_HASH, parseArgs, validateCatalog, validatePaths } from "../build-3693609-runtime-data.mjs";

function fixture() {
  const types = new Map<number, any>(), groups = new Map<number, any>(), categories = new Map([[1, {}]]), crosswalk: any = {};
  for (const [id, group] of [[10, 6], [11, 7], [12, 8], [13, 4870], [14, 10], [15, 15]]) {
    types.set(id, { _key: id, groupID: group, graphicID: id + 100, radius: id + .125 });
    groups.set(group, { _key: group, categoryID: 1 });
    crosswalk[id] = { sourceGroupID: group, targetGroupID: group, targetCategoryID: 1, targetGraphicID: id + 100, targetRadius: id + .125 };
  }
  const v = { x: 1.123456789012345, y: -2.000000000000001, z: 3.5 };
  const planet = { id: 101, typeId: 11, position: v, radiusM: 7000000.12345, hostCelestialId: 100,
    moons: [{ id: 102, typeId: 12, position: v, radiusM: 1700000, orbitIndex: 1 }],
    lagrangePoints: [{ id: 103, typeId: 13, position: v, pointIndex: 1 }] };
  const world: any = { source: { typeCrosswalk: crosswalk }, regions: [{ id: 1, center: v }], constellations: [{ id: 2, regionId: 1, center: v }],
    systems: [{ id: 3, regionId: 1, constellationId: 2, center: v, sun: { id: 100, typeId: 10, position: { x: 0, y: 0, z: 0 }, radiusM: 1 }, companionSuns: [], planets: [planet], neighbours: [4],
      stargates: [{ id: 104, typeId: 14, position: v, planetId: 101, lagrangePointId: 103, destinationGateId: 106, destinationSystemId: 4 }] },
    { id: 4, regionId: 1, constellationId: 2, center: v, sun: { id: 105, typeId: 10, position: v, radiusM: 2 }, companionSuns: [], planets: [], neighbours: [3],
      stargates: [{ id: 106, typeId: 14, position: v, destinationGateId: 104, destinationSystemId: 3 }] }],
    stations: [{ id: 107, typeID: 15, solarSystemID: 3, orbitID: 102, radius: 15.125, position: v }] };
  return { world, types, groups, categories };
}

test("exact donor graph indexes retain binary64 geometry and explicit parents", () => {
  const { world, types, groups, categories } = fixture();
  const result = indexWorld(world, types, groups, categories);
  assert.equal(result.local.size, 5); assert.equal(result.gates.size, 2); assert.equal(result.stations.size, 1);
  assert.equal(result.local.get(101).parent, 100); assert.equal(result.local.get(102).parent, 101);
  assert.equal(result.local.get(103).parent, 101);
  assert.strictEqual(result.local.get(101).row.position, world.systems[0].planets[0].position);
  assert.equal(result.local.get(101).row.position.x, 1.123456789012345);
});

test("graph validation rejects catalog substitutions and dangling or misowned references", () => {
  for (const change of [
    (f: any) => f.types.delete(11),
    (f: any) => { f.world.source.typeCrosswalk[11].targetGraphicID++; },
    (f: any) => { f.world.systems[0].planets[0].hostCelestialId = 105; },
    (f: any) => { f.world.systems[0].stargates[0].destinationGateId = 999; },
    (f: any) => { f.world.systems[1].stargates[0].destinationGateId = 106; },
    (f: any) => { f.world.stations[0].solarSystemID = 4; },
    (f: any) => { f.world.stations[0].id = 104; },
    (f: any) => { f.world.systems[0].planets[0].position.x = Infinity; },
  ]) {
    const f = fixture(); change(f); assert.throws(() => indexWorld(f.world, f.types, f.groups, f.categories));
  }
});

test("target catalog selection excludes raw sidecars and injected placements", () => {
  const catalogFiles = ["types.jsonl", "groups.jsonl", "categories.jsonl", "graphics.jsonl", "npcCorporations.jsonl", "races.jsonl", "bloodlines.jsonl", "typeLists.jsonl",
    "frontierDungeonTemplates.jsonl", "landscapeDungeonTemplates.jsonl", "landscapeEcosystems.jsonl"];
  const manifest = { format: "evejs-frontier-native-catalogs-v1", build: 3693609, archiveSHA256: ARCHIVE_SHA256, catalogFiles,
    outputs: Object.fromEntries([...catalogFiles, "sidecars/native/types.jsonl"].map(name => [name, { sha256: "a".repeat(64), bytes: 1 }])) };
  assert.doesNotThrow(() => validateCatalog(manifest));
  for (const name of ["sidecars/native/types.jsonl", "../types.jsonl", "landscapeSites.jsonl", "mapSolarSystems.jsonl"]) {
    assert.throws(() => validateCatalog({ ...manifest, catalogFiles: [...catalogFiles, name], outputs: { ...manifest.outputs, [name]: { sha256: "a".repeat(64) } } }));
  }
  assert.throws(() => validateCatalog({ ...manifest, build: 3640684 }));
  assert.throws(() => validateCatalog({ ...manifest, catalogFiles: [...catalogFiles, "types.jsonl"] }));
});

test("fresh outputs cannot overlap sources, each other, or existing files", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-seed-369-"));
  try {
    const world = path.join(root, "world.json"), catalog = path.join(root, "catalog"), snapshot = path.join(root, "snapshot"), out = path.join(root, "generated");
    fs.writeFileSync(world, "{}"); fs.mkdirSync(catalog);
    assert.doesNotThrow(() => validatePaths(world, catalog, snapshot, out));
    for (const [s, o] of [[catalog, out], [path.join(catalog, "snapshot"), out], [root, out], [snapshot, path.join(snapshot, "generated")]]) assert.throws(() => validatePaths(world, catalog, s, o));
    fs.mkdirSync(snapshot); fs.writeFileSync(path.join(snapshot, "existing.json"), "{}");
    assert.throws(() => validatePaths(world, catalog, snapshot, out), /nonempty/);
  } finally { fs.rmSync(root, { recursive: true, force: true }); }
});

test("inherited world authorities are explicitly empty while target definitions are separate", () => {
  const tables = emptyWorldAuthorities("revision");
  assert.deepEqual(tables.npcStartupRules.startupRules, []);
  assert.deepEqual(tables.dungeonAuthority.templatesByID, {});
  assert.deepEqual(tables.asteroidTypesBySolarSystemID.systems, {});
  assert.deepEqual(tables.stargateVisualOverrides.byItemID, {});
  assert.equal(tables.agentAuthority.source.build, 3693609);
  assert.equal(tables.agentAuthority.source.geographySourceBuild, 3551616);
  assert.equal("frontierDungeonTemplates" in tables, false);
});

test("CLI requires explicit immutable inputs and fresh destinations", () => {
  const inputs = ["--world", "world with spaces", "--catalog", "catalog", "--snapshot", "snapshot", "--out", "generated"];
  assert.equal(parseArgs(inputs).world, path.resolve("world with spaces"));
  assert.equal(parseArgs(inputs).targetBuild, 3693609);
  assert.equal(parseArgs([...inputs, "--build", "3712181"]).targetBuild, 3712181);
  assert.throws(() => parseArgs([...inputs, "--build", "3640684"]), /Unsupported exact donor target/);
  for (const args of [[], ["--world", "--catalog"], ["--world", "w", "--build", "3640684"], ["--world", "w", "--world", "other"], ["--force"]]) assert.throws(() => parseArgs(args));
});

test("local bootstrap pointers resolve to owned target capsules and explicitly create the missing pilot capsule", () => {
  const characters = { 140000001: { shipID: 1000140000001, stationID: 64000001 }, 140000003: { shipID: 1000140000003, stationID: 64000001 } };
  const items: any = { 9988400000001: { itemID: 9988400000001, ownerID: 140000001, typeID: 670, groupID: 29, categoryID: 6, itemName: "Capsule", locationID: 64000001 } };
  const capsuleType = { typeID: 670, groupID: 29, categoryID: 6, name: "Capsule" };
  const receipt = bindBootstrapCapsules(characters, items, capsuleType);
  assert.equal(characters[140000001].shipID, 9988400000001);
  const created = receipt.createdCapsules[0];
  assert.equal(receipt.createdCapsules.length, 1); assert.equal(created.characterID, 140000003);
  assert.equal(characters[140000003].shipID, created.itemID); assert.equal(items[created.itemID].ownerID, 140000003);
  assert.equal(items[created.itemID].typeID, 670); assert.equal(items[created.itemID].locationID, 64000001);
  assert.equal(bindBootstrapCapsules(characters, items, capsuleType).createdCapsules.length, 0);
  assert.throws(() => bindBootstrapCapsules({ 140000001: { shipID: created.itemID } }, items, capsuleType), /foreign/);
  assert.throws(() => bindBootstrapCapsules(characters, items, { ...capsuleType, typeID: 606 }), /target capsule/);
});

test("fresh local test/test credentials use the exact369 client hash with authentication enabled", () => {
  const accounts = { test: { id: 1, passwordhash: "undocumented legacy hash" }, test2: { id: 2, passwordhash: "retained" } };
  const receipt = configureLocalTestCredentials(accounts);
  assert.equal(accounts.test.passwordhash, LOCAL_TEST_PASSWORD_HASH); assert.equal(accounts.test2.passwordhash, "retained");
  assert.equal(receipt.localOnly, true); assert.equal(receipt.username, "test"); assert.equal(receipt.password, "test");
  assert.match(receipt.contract, /authentication remains enabled/);
  assert.throws(() => configureLocalTestCredentials({ test: { id: 2 } }));
});
