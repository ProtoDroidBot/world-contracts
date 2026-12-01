import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import crypto from "node:crypto";
import test from "node:test";
import { readBuildManifest, verifyAttestedFile, validateContracts, validateCollisionAssets, validateComposedData } from "./data.mjs";
import { resolveHostPaths } from "./config.mjs";
import { PHASE4_SOURCE_HASHES } from "../frontier-static/lib/static-schema.mjs";

test("contract artifacts require matching build and every attested payload", t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier contract integrity "));
  t.after(() => fs.rmSync(root, { force: true, recursive: true }));
  const file = path.join(root, "descriptors.pb");
  fs.writeFileSync(file, "contract payload");
  const bytes = fs.readFileSync(file);
  const metadata = { bytes: bytes.length, sha256: crypto.createHash("sha256").update(bytes).digest("hex") };
  const manifest = { format: "evejs-frontier-contracts-v1", source: { build: 3640684 }, outputs: { "descriptors.pb": metadata } };
  const manifestPath = path.join(root, "frontier-contract-manifest.json");
  fs.writeFileSync(manifestPath, JSON.stringify(manifest));
  validateContracts(root, "3640684");
  assert.throws(() => readBuildManifest(manifestPath, "3502403", "contracts"), /differs/);
  fs.writeFileSync(file, "corrupt payload!");
  assert.throws(() => validateContracts(root, "3640684"), /attestation|hash mismatch/);
  assert.throws(() => verifyAttestedFile(root, "../outside", metadata), /escapes/);
  assert.throws(() => verifyAttestedFile(root, "nested\\outside", metadata), /Invalid/);
  fs.unlinkSync(file);
  assert.throws(() => validateContracts(root, "3640684"), /ENOENT/);
});

test("only an attested legacy schema may omit generated collision assets", t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier legacy collision "));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const schemaProfile = "frontier-phase4-2703993-v1";
  const snapshot = { schemaProfile, assets: {}, source: { client: { build: 2703993 },
    ...Object.fromEntries(Object.entries(PHASE4_SOURCE_HASHES).map(([key, sha256]) => [key, { sha256 }])) } };
  const database = { build: 2703993, schemaProfile, assets: {} };
  assert.equal(validateCollisionAssets(root, snapshot, database), null);
  assert.throws(() => validateCollisionAssets(root, snapshot, { ...database, schemaProfile: undefined }), /schema profile/);
  assert.throws(() => validateCollisionAssets(root, { ...snapshot, source: { ...snapshot.source, index: {} } }, database), /audited index/);
  fs.mkdirSync(path.join(root, "assets/collision"), { recursive: true });
  fs.writeFileSync(path.join(root, "assets/collision/bundle.collision"), "unexpected");
  assert.throws(() => validateCollisionAssets(root, snapshot, database), /undeclared collision/);
  assert.throws(() => validateCollisionAssets(root, { source: { client: { build: 3502403 } } }, { build: 3502403 }), /Invalid attested/);
});

test("3767371 composed startup data binds the snapshot, world, archive and selected contract index", t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier composition binding "));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const paths = resolveHostPaths(root, "3767371");
  function write(root: string, relative: string, value: unknown) {
    const file = path.join(root, relative), data = JSON.stringify(value);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, data);
    return { bytes: Buffer.byteLength(data), sha256: crypto.createHash("sha256").update(data).digest("hex") };
  }
  const sourceProfile = "3551616-fsd-for-3767371-v1";
  const sourceBuild = 3551616, targetBuild = 3767371, archiveSHA256 = "a".repeat(64), worldRevision = "b".repeat(64);
  const world = write(path.dirname(paths.composedWorldPath), "world.json", { targetBuild });
  const snapshotSde = write(paths.staticRoot, "_sde.jsonl", { buildNumber: targetBuild });
  const collisionPath = "assets/collision/bundle.collision";
  const collision = write(paths.generatedRoot, collisionPath, "collision bundle");
  const seedTypes = write(paths.generatedData, "itemTypes/data.json", { types: [{ typeID: 670 }] });
  const snapshot = write(paths.staticRoot, "composition-manifest.json", {
    format: "evejs-frontier-static-composition-v1", sourceBuild, sourceProfile, targetBuild, worldRevision,
    worldSHA256: world.sha256, targetArchiveSHA256: archiveSHA256,
    files: { [collisionPath]: collision, "_sde.jsonl": snapshotSde },
  });
  write(paths.generatedRoot, "manifest.json", { build: targetBuild, profile: "frontier",
    canonicalWorld: { sourceBuild, sourceProfile, targetBuild, baseRevision: worldRevision, worldSHA256: world.sha256 },
    composition: { snapshotManifestSHA256: snapshot.sha256 }, targetCatalog: { archiveSHA256 },
    assets: { collisionBundle: { path: collisionPath, ...collision } }, dataFiles: { "itemTypes/data.json": seedTypes },
  });
  function contractManifest(indexBuild: number) {
    const index = write(paths.contractsRoot, "frontier-contract-index.json", { format: "evejs-frontier-contract-index-v1", build: indexBuild });
    write(paths.contractsRoot, "frontier-contract-manifest.json", { format: "evejs-frontier-contracts-v1",
      source: { build: targetBuild, codeArchive: { sha256: archiveSHA256 } },
      outputs: { "frontier-contract-index.json": index },
    });
  }
  contractManifest(targetBuild);
  assert.deepEqual(validateComposedData(paths), { build: "3767371", collisionSha256: collision.sha256 });
  contractManifest(3712181);
  assert.throws(() => validateComposedData(paths), /contract index for Frontier 3767371/);
  contractManifest(targetBuild);
  write(path.dirname(paths.composedWorldPath), "world.json", { targetBuild: 3712181 });
  assert.throws(() => validateComposedData(paths), /Artifact hash mismatch/);
});
