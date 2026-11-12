import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

const runtime = require("../FrontierWorld/runtime-3693609");
function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "evejs-world369-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const generated = path.join(root, "generated"), world = path.join(root, "world/world.json");
  fs.mkdirSync(path.join(generated, "data"), { recursive: true });
  fs.mkdirSync(path.dirname(world));
  fs.writeFileSync(world, JSON.stringify({ targetBuild: 3693609, source: { targetCatalogProof: { manifestSHA256: "b".repeat(64), archiveSHA256: "d".repeat(64) } } }));
  const data = path.join(generated, "data/fixture.json"); fs.writeFileSync(data, '{"fixture":[]}\n');
  const asset = path.join(generated, "assets/collision/bundle.collision"); fs.mkdirSync(path.dirname(asset), { recursive: true }); fs.writeFileSync(asset, "collision fixture");
  const manifest = { profile: "frontier", build: 3693609,
    canonicalWorld: { sourceProfile: runtime.PROFILE, sourceBuild: 3551616, targetBuild: 3693609, baseRevision: "a".repeat(64), worldSHA256: runtime.digest(world) },
    targetCatalog: { build: 3693609, manifestSHA256: "b".repeat(64), archiveSHA256: "d".repeat(64) },
    dataFiles: { "fixture.json": { sha256: runtime.digest(data), bytes: fs.statSync(data).size } },
    assets: { collisionBundle: { path: "assets/collision/bundle.collision", sha256: runtime.digest(asset), bytes: fs.statSync(asset).size } } };
  const manifestFile = path.join(generated, "manifest.json"); fs.writeFileSync(manifestFile, JSON.stringify(manifest));
  const loader = () => ({ sourceProfile: runtime.PROFILE, canonicalSource: true, contentProfile: null, baseRevision: "a".repeat(64), revision: "a".repeat(64),
    regions: new Map([[1, {}]]), constellations: new Map([[2, {}]]), systems: new Map([[3, {}]]), stations: new Map() });
  return { root, world, generated, manifest, manifestFile, data, loader, selection: runtime.selectCandidate(world, generated, loader) };
}

test("369 runtime starts from attested seed copies and reuses mutable state without resetting it", t => {
  const f = fixture(t), directory = path.join(f.root, "runtime"), binding = runtime.prepareRuntime(f.selection, directory);
  const copied = path.join(binding.dataDir, "fixture.json"); assert.equal(fs.readFileSync(copied, "utf8"), fs.readFileSync(f.data, "utf8"));
  assert.notEqual(fs.statSync(copied).ino, fs.statSync(f.data).ino);
  fs.writeFileSync(copied, '{"fixture":["durable"]}');
  assert.deepEqual(runtime.prepareRuntime(f.selection, directory), binding);
  assert.equal(fs.readFileSync(copied, "utf8"), '{"fixture":["durable"]}');
  assert.equal(JSON.parse(fs.readFileSync(path.join(binding.configDir, "evejs.config.json"), "utf8")).clientBuildProfile, "frontier-3693609");
  assert.equal(runtime.digest(path.join(binding.gameStoreRoot, "assets/collision/bundle.collision")), f.manifest.assets.collisionBundle.sha256);
  fs.writeFileSync(path.join(binding.gameStoreRoot, "assets/collision/bundle.collision"), "tampered");
  assert.throws(() => runtime.prepareRuntime(f.selection, directory), /collision asset changed/);
});

test("altered seeds, wrong target provenance and mutable baseline databases reject", t => {
  const f = fixture(t);
  fs.writeFileSync(f.data, "altered"); assert.throws(() => runtime.selectCandidate(f.world, f.generated, f.loader), /receipt mismatch/);
  fs.writeFileSync(f.data, '{"fixture":[]}\n');
  f.manifest.canonicalWorld.sourceBuild = 3572727; fs.writeFileSync(f.manifestFile, JSON.stringify(f.manifest));
  assert.throws(() => runtime.selectCandidate(f.world, f.generated, f.loader), /identity mismatch/);
  f.manifest.canonicalWorld.sourceBuild = 3551616; fs.writeFileSync(f.manifestFile, JSON.stringify(f.manifest));
  fs.writeFileSync(path.join(f.generated, "gamestore.sqlite"), "mutable");
  assert.throws(() => runtime.selectCandidate(f.world, f.generated, f.loader), /mutable generated baseline/);
});

test("runtime rejects input overlap, foreign ownership and different revisions", t => {
  const f = fixture(t);
  assert.throws(() => runtime.prepareRuntime(f.selection, f.generated), /overlaps protected/);
  assert.throws(() => runtime.prepareRuntime(f.selection, f.root), /overlaps protected/);
  const repoRoot = path.resolve(__dirname, "../..");
  for (const source of ["frontier-client-stage", "frontier-runtime-data", "frontier-imports", "frontier-catalogs"]) {
    assert.throws(() => runtime.prepareRuntime(f.selection, path.join(repoRoot, "_local", source, "new-runtime-must-not-be-created")), /overlaps protected/);
  }
  const foreign = path.join(f.root, "foreign"); fs.mkdirSync(foreign); fs.writeFileSync(path.join(foreign, "keep"), "original");
  assert.throws(() => runtime.prepareRuntime(f.selection, foreign), /different owner/);
  assert.equal(fs.readFileSync(path.join(foreign, "keep"), "utf8"), "original");
  const owned = path.join(f.root, "owned"); runtime.prepareRuntime(f.selection, owned);
  assert.throws(() => runtime.prepareRuntime({ ...f.selection, worldRevision: "c".repeat(64) }, owned), /different owner or revision/);
});

test("runtime rejects source tampering during copy before publishing a candidate", t => {
  const f = fixture(t), directory = path.join(f.root, "runtime");
  fs.writeFileSync(f.data, "changed after selection");
  assert.throws(() => runtime.prepareRuntime(f.selection, directory), /Runtime copy differs/);
  assert.equal(fs.existsSync(directory), false);
  assert.equal(fs.readdirSync(f.root).some(name => name.includes(".initializing-")), false);
});

test("runtime environment fixes identity, paths and loopback ports independently of inherited settings", t => {
  const f = fixture(t), binding = runtime.prepareRuntime(f.selection, path.join(f.root, "runtime"));
  const env = runtime.environment(binding, 28600, { PATH: "native-tools", EVEJS_GAMESTORE_DATA_DIR: "foreign", EVEJS_CONFIG_DIR: "foreign", EVEJS_CLIENT_BUILD: "3640684", EVEJS_LANDSCAPE_CONTENT_PATH: "foreign", EVEJS_UNRELATED_STATE_PATH: "foreign" });
  assert.equal(env.PATH, "native-tools"); assert.equal(env.EVEJS_GAMESTORE_DATA_DIR, binding.dataDir);
  assert.equal(env.EVEJS_CLIENT_BUILD, "3693609"); assert.equal(env.EVEJS_CLIENT_BUILD_PROFILE, "frontier-3693609");
  assert.equal(env.EVEJS_GAME_SERVER_BIND_HOST, "127.0.0.1"); assert.equal(env.EVEJS_SERVER_PORT, "28600");
  assert.equal(env.EVEJS_LANDSCAPE_CONTENT_PATH, ""); assert.equal(env.EVEJS_UNRELATED_STATE_PATH, undefined);
  assert.equal(env.EVEJS_SUI_ASSEMBLY_SYNC_ENABLED, "false");
  assert.throws(() => runtime.environment(binding, 65530), /Port base/);
});
