"use strict";

const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const root = path.resolve(__dirname, "../..");
const evidence = require("../../docs/client-builds/E6C7mc-Stillness-3693609/source-manifest.json");
const receipt = require("../../docs/client-builds/E6C7mc-Stillness-3693609/contract-receipt.json");
const { getClientBuildProfile } = require("../../server/src/config/clientBuildProfiles");
const sourceRoot = path.resolve(process.env.FRONTIER_3693609_CLIENT_ROOT || path.join(root, evidence.source.rootRelativeToRepository));
const buildRoot = path.join(sourceRoot, evidence.source.channel);
const indexPath = process.env.EVEJS_FRONTIER_CONTRACT_INDEX;

function fingerprint(file: string) {
  const bytes = fs.readFileSync(file);
  return { bytes: bytes.length, sha256: crypto.createHash("sha256").update(bytes).digest("hex") };
}

test("3693609 actual installation retains the recorded source and static payloads", () => {
  assert.equal(evidence.format, "evejs-frontier-source-evidence-v1");
  assert.equal(evidence.source.identity.build, "3693609");
  assert.equal(evidence.source.identity.branch, "//frontier/cycle-7");
  assert.deepEqual(evidence.missingReceiptFiles, []);
  const profile = getClientBuildProfile("frontier-3693609");
  assert.equal(profile.machoVersion, evidence.handshake.machoVersion.value);
  assert.equal(profile.eveBirthday, evidence.handshake.birthday.value);
  assert.equal(profile.clientVersion, Number(evidence.source.identity.version));
  for (const [relative, expected] of Object.entries<any>(evidence.files)) {
    assert.deepEqual(fingerprint(path.join(buildRoot, relative)), { bytes: expected.bytes, sha256: expected.sha256 }, relative);
  }
  const cacheRoot = path.resolve(buildRoot, evidence.source.resourceCache);
  assert.equal(evidence.resources.static.length, 120);
  for (const payload of evidence.resources.static) {
    const actual = fingerprint(path.join(cacheRoot, payload.cachePath));
    assert.deepEqual(actual, { bytes: payload.actual.bytes, sha256: payload.actual.sha256 }, payload.resource);
    assert.equal(payload.verified, true);
  }
  assert.equal(fs.existsSync(path.join(buildRoot, "bin64/staticdata/mapObjects.db")), false);
  assert.equal(evidence.resources.mapObjectsDatabasePresent, false);
  assert.deepEqual(evidence.resources.geographyStaticResources, []);
});

test("3693609 descriptor export is complete and bound to the actual archive", () => {
  assert.ok(indexPath, "Set EVEJS_FRONTIER_CONTRACT_INDEX to the exported 3693609 frontier-contract-index.json; missing exports are failures.");
  const index = JSON.parse(fs.readFileSync(indexPath, "utf8"));
  const manifest = JSON.parse(fs.readFileSync(path.join(path.dirname(indexPath), "frontier-contract-manifest.json"), "utf8"));
  assert.equal(manifest.format, "evejs-frontier-contracts-v1");
  assert.equal(manifest.source.build, 3693609);
  assert.equal(manifest.source.channel, "stillness");
  assert.equal(manifest.source.branch, "//frontier/cycle-7");
  assert.equal(manifest.source.codeArchive.sha256, evidence.files["code.ccp"].sha256);
  assert.equal(index.build, 3693609);
  assert.equal(index.scope, "all-packaged-pb2-with-dependency-closure");
  assert.equal(index.dependencyClosureVerified, true);
  assert.deepEqual(index.failures, []);
  assert.equal(index.protoMembersScanned.length, evidence.archive.protoMembers);
  assert.equal(index.descriptorFiles.length, 949);
  assert.equal(index.publicDescriptorNames.length, 190);
  assert.deepEqual(manifest.outputs, receipt.outputs);
  const names = new Set(index.descriptorFiles.map(descriptor => descriptor.name));
  assert.equal(names.size, index.descriptorFiles.length);
  for (const descriptor of index.descriptorFiles) {
    for (const dependency of descriptor.dependencies) assert.ok(names.has(dependency), `${descriptor.name}: ${dependency}`);
  }
  assert.ok(index.descriptorFiles.some(descriptor => descriptor.package.startsWith("eve.")));
  assert.ok(index.descriptorFiles.some(descriptor => descriptor.package.startsWith("eve_public.")));
  for (const [name, expected] of Object.entries<any>(manifest.outputs)) {
    assert.deepEqual(fingerprint(path.join(path.dirname(indexPath), name)), expected, name);
  }
  assert.equal(fingerprint(path.join(path.dirname(indexPath), "frontier-protos.pb")).sha256, index.descriptorSHA256);
});
