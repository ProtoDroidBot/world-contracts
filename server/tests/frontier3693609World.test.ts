"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const profile3693609 = require("../src/services/frontier/explorationWorld3693609Profile.json");
const { createExplorationWorld, calculateExplorationWorldRevision, createTemporaryExplorationWorld, getConfiguredExplorationWorld } = require("../src/services/frontier/explorationWorld");

function seal(raw) { raw.contentRevision = calculateExplorationWorldRevision(raw); return raw; }
function fixture(target = 3693609, profile = profile3693609) {
  return seal({
    format: "evejs-frontier-exploration-world-v1", targetBuild: target,
    conversionPolicyRevision: profile.conversionPolicyRevision, conversionPolicy: structuredClone(profile.conversionPolicy),
    contentRevisionAlgorithm: "sha256-typed-f64-v1",
    source: { ...structuredClone(profile.source), label: profile.label, profile: profile.id,
      targetCatalogProof: structuredClone(profile.targetCatalogProof), typeCrosswalk: structuredClone(profile.typeCrosswalk) },
    regions: [{ id: 10000001, name: "Donor region", center: { x: 1e18, y: -2e18, z: 3e18 } }],
    constellations: [{ id: 20000001, regionId: 10000001, center: { x: 1e18, y: -2e18, z: 3e18 } }],
    systems: [1, 2].map(index => ({ id: 30000000 + index, regionId: 10000001, constellationId: 20000001,
      name: `Donor ${index}`, center: { x: index * 1e14, y: 0, z: 0 }, neighbours: [30000000 + 3 - index],
      sun: { id: 40000000 + index, typeId: 45031, position: { x: 0, y: 0, z: 0 }, radiusM: 1e8 },
      planets: [{ id: 42000000 + index, typeId: 2016, hostCelestialId: 40000000 + index,
        celestialIndex: 1, position: { x: 1e10, y: 0, z: 0 }, radiusM: 1e6,
        moons: [{ id: 48000000 + index, typeId: 14, position: { x: 1e10 + 1000, y: 0, z: 0 }, radiusM: 1e3, orbitIndex: 1 }],
        lagrangePoints: [1, 2, 3, 4, 5].map(pointIndex => ({ id: 402000000 + pointIndex * 10000000 + index,
          typeId: 88162 + pointIndex, pointIndex, position: { x: 2e10, y: 0, z: 0 } })),
      }],
      stargates: [{ id: 60000000 + index, typeId: 79787, position: { x: 2e10, y: 0, z: 0 },
        destinationGateId: 60000000 + 3 - index, destinationSystemId: 30000000 + 3 - index,
        planetId: 42000000 + index, lagrangePointId: 412000000 + index }],
    })),
    stations: [{ id: 64000001, stationID: 64000001, solarSystemID: 30000001, orbitID: 42000001,
      lagrangePointID: 412000001, typeID: 85226, groupID: 15, ownerID: 1000442, operationID: 51,
      name: "Donor Keep", position: { x: 2e10, y: 0, z: 0 }, radius: profile.typeCrosswalk["85226"].targetRadius }],
    starterSystemIds: [30000001],
  });
}

test("3693609 accepts only its independently pinned 3551616 world composition", () => {
  const raw = fixture(), world = createExplorationWorld(raw);
  assert.equal(world.targetBuild, 3693609);
  assert.equal(world.sourceProfile, "3551616-fsd-for-3693609-v1");
  assert.equal(world.canonicalSource, true);
  assert.match(world.versionString, /canonical-3551616-for-3693609/);
  assert.doesNotMatch(world.versionString, /3572727|3640684/);
  assert.equal(world.stations.get(64000001).name, "Donor Keep");
  assert.equal(world.makeDelta([30000001], true, 1).systems[0].planets[0].hostCelestialId, 40000001);
});

test("3712181 requires its own catalog proof and recovered donor fingerprint", () => {
  const target = require("../src/services/frontier/explorationWorld3712181Profile.json");
  const raw = fixture(3712181, target);
  const world = createExplorationWorld(raw);
  assert.equal(world.sourceProfile, "3551616-fsd-for-3712181-v1");
  assert.match(world.versionString, /canonical-3551616-for-3712181/);
  assert.throws(() => createExplorationWorld(fixture(3712181)), /exact 3551616/);
  const changed = fixture(3712181, target);
  changed.source.recoveredWorld.sha256 = "0".repeat(64);
  assert.throws(() => createExplorationWorld(seal(changed)), /recovered donor world/);
  assert.throws(() => createTemporaryExplorationWorld(raw, {}), /unverified landscape/);
});

test("3693609 rejects wrong build, source, catalog proof, geometry policy and unknown target types", () => {
  const changes = [
    (raw) => { raw.targetBuild = 3640684; },
    (raw) => { raw.source.build = 3572727; },
    (raw) => { raw.source.branch = "//frontier/master"; },
    (raw) => { raw.source.digests["code.ccp"].sha256 = "0".repeat(64); },
    (raw) => { raw.source.importManifestSHA256 = "0".repeat(64); },
    (raw) => { raw.source.targetCatalogProof.manifestSHA256 = "0".repeat(64); },
    (raw) => { raw.source.typeCrosswalk["85226"].targetRadius++; },
    (raw) => { raw.conversionPolicy.primaryPosition = "borrow SQLite"; },
    (raw) => { raw.systems[0].planets[0].typeId = 999999; },
    (raw) => { raw.stations[0].radius++; },
    (raw) => { raw.systems[0].planets[0].lagrangePoints[0].id++; },
    (raw) => { raw.temporaryLandscape = { profile: "old-landscape" }; },
  ];
  for (const change of changes) {
    const raw = fixture(); change(raw); seal(raw);
    assert.throws(() => createExplorationWorld(raw));
  }
  assert.throws(() => createTemporaryExplorationWorld(fixture(), {}), /unverified landscape/);
});

test("3693609 does not relax the historical 3572727/3640684 source guards", () => {
  const raw = fixture(); raw.targetBuild = 3640684; seal(raw);
  assert.throws(() => createExplorationWorld(raw), /pinned canonical 3572727/);
});

test("configured exploration cannot serve a world built for a different client", (t) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-world-build-binding-"));
  const filename = path.join(directory, "world.json");
  fs.writeFileSync(filename, JSON.stringify(fixture()));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const configPath = require.resolve("../src/config");
  const landscapePath = require.resolve("../src/services/frontier/temporaryLandscapeProfile");
  const priorConfig = require.cache[configPath], priorLandscape = require.cache[landscapePath];
  const priorFilename = process.env.EVEJS_EXPLORATION_WORLD_PATH;
  const config = { clientBuild: 3693609 };
  try {
    require.cache[configPath] = { exports: config } as any;
    require.cache[landscapePath] = { exports: { getTemporaryLandscapeProfile: () => null } } as any;
    process.env.EVEJS_EXPLORATION_WORLD_PATH = filename;
    assert.equal(getConfiguredExplorationWorld().targetBuild, 3693609);
    config.clientBuild = 3640684;
    assert.throws(() => getConfiguredExplorationWorld(), /TARGET_BUILD_MISMATCH/);
  } finally {
    if (priorConfig) require.cache[configPath] = priorConfig; else delete require.cache[configPath];
    if (priorLandscape) require.cache[landscapePath] = priorLandscape; else delete require.cache[landscapePath];
    if (priorFilename === undefined) delete process.env.EVEJS_EXPLORATION_WORLD_PATH;
    else process.env.EVEJS_EXPLORATION_WORLD_PATH = priorFilename;
  }
});
