"use strict";

const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const ROOT = path.resolve(__dirname, "../..");
const { digest, FORMAT, PROFILE } = require("./runtime-3693609");

async function validateRuntime() {
  const marker = process.env.EVEJS_3693609_RUNTIME_MARKER;
  assert.ok(marker, "Use the 3693609 runtime launcher");
  const binding = JSON.parse(fs.readFileSync(marker, "utf8"));
  assert.equal(binding.format, FORMAT);
  const config = require(path.join(ROOT, "server/src/config"));
  assert.equal(config.clientBuild, 3693609); assert.equal(config.clientBuildProfile, "frontier-3693609");
  const features = require(path.join(ROOT, "server/src/config/clientBuildProfiles")).getServerBuildFeatures(3693609);
  assert.equal(features.publicGatewayContracts, true, "The exact target shared gateway profile is required for native hydration");
  for (const domain of ["economy", "voxelMining", "progression"]) assert.equal(features[domain], false, `Unaudited gameplay domain ${domain} must remain disabled`);
  assert.equal(digest(binding.worldPath), binding.worldSHA256);
  const database = require(path.join(ROOT, "server/src/gameStore"));
  assert.equal(path.resolve(database._sqliteDbPath), path.join(binding.gameStoreRoot, "gamestore.sqlite"));
  const started = Date.now();
  try {
    database.preloadAll();
    const world = require(path.join(ROOT, "server/src/services/frontier/explorationWorld")).getConfiguredExplorationWorld();
    assert.equal(world.revision, binding.worldRevision); assert.equal(world.sourceProfile, PROFILE);
    assert.equal(require(path.join(ROOT, "server/src/services/frontier/temporaryLandscapeProfile")).getTemporaryLandscapeProfile(), null);
    const { getExplorationRuntime } = require(path.join(ROOT, "server/src/services/frontier/explorationRuntime"));
    const runtime = getExplorationRuntime();
    const reportPath = path.join(binding.runtimeRoot, "runtime-verification.json");
    if (process.env.EVEJS_3693609_RESTART_CHECK === "1") {
      const previous = JSON.parse(fs.readFileSync(reportPath, "utf8"));
      const receipt = database.read("voxelMiningState", "/port3693609ValidationReceipt").data;
      assert.equal(receipt.worldRevision, world.revision);
      let notices = 0; const unsubscribe = runtime.subscribe(() => notices++);
      runtime.revealSystem(previous.validationIdentity, previous.visitedSystemID);
      const page = runtime.getKnownUniverse(previous.validationIdentity, { size: 1 });
      assert.ok(page.knowledge.visited_system_ids.includes(String(previous.visitedSystemID)));
      assert.ok(runtime.getSystemDetail(previous.validationIdentity, String(previous.visitedSystemID)).payload.length);
      assert.equal(notices, 0); unsubscribe();
      const report = { status: "pass", clientBuild: 3693609, worldRevision: world.revision, independentProcess: true, persistedSqliteReceipt: true, persistedExplorationKnowledge: true, duplicateVisitNotices: notices, elapsedMs: Date.now() - started };
      fs.writeFileSync(path.join(binding.runtimeRoot, "restart-verification.json"), JSON.stringify(report, null, 2) + "\n");
      console.log(JSON.stringify(report)); return;
    }

    const maps = require(path.join(ROOT, "server/src/space/worldData")).ensureLoaded();
    const collision = require(path.join(ROOT, "server/src/space/destiny/collision/collisionBundle")).getDefaultCollisionBundle();
    assert.ok(collision, "The exact target collision bundle is required");
    assert.equal(maps.solarSystems.length, world.systems.size); assert.equal(maps.stations.length, world.stations.size);
    assert.equal(maps.asteroidBelts.length, 0); assert.equal(maps.landscapeSites.length, 0);
    let geometryChecks = 0, celestialCount = 0, gateCount = 0;
    for (const system of world.systems.values()) {
      assert.deepEqual(maps.solarSystemsById.get(system.id).center, system.center); geometryChecks++;
      function local(row, parent = null) {
        const scene = maps.celestialsById.get(row.id);
        assert.ok(scene, `Missing scene object ${row.id}`); assert.equal(scene.solarSystemID, system.id); assert.equal(scene.typeID, row.typeId);
        assert.deepEqual(scene.position, row.position); assert.equal(scene.radius, row.radiusM ?? world.source.typeCrosswalk[row.typeId].targetRadius);
        if (parent) assert.equal(scene.orbitID, parent); celestialCount++; geometryChecks++;
      }
      for (const sun of [system.sun, ...(system.companionSuns || [])]) local(sun);
      for (const planet of system.planets) { local(planet, planet.hostCelestialId); for (const moon of planet.moons || []) local(moon, planet.id); for (const point of planet.lagrangePoints || []) local(point, planet.id); }
      for (const gate of system.stargates || []) {
        const scene = maps.stargatesById.get(gate.id); assert.ok(scene); assert.equal(scene.solarSystemID, system.id);
        assert.equal(scene.destinationID, gate.destinationGateId); assert.equal(scene.destinationSolarSystemID, gate.destinationSystemId);
        assert.deepEqual(scene.position, gate.position); assert.equal(scene.radius, world.source.typeCrosswalk[gate.typeId].targetRadius); gateCount++; geometryChecks++;
      }
    }
    assert.equal(maps.celestials.length, celestialCount); assert.equal(maps.stargates.length, gateCount);
    for (const station of world.stations.values()) {
      const scene = maps.stationsById.get(station.id); assert.ok(scene); assert.equal(scene.typeID, station.typeID);
      assert.equal(scene.corporationID, station.ownerID); assert.deepEqual(scene.position, station.position); assert.equal(scene.radius, station.radius); geometryChecks++;
    }
    const voxelRevision = require(path.join(ROOT, "server/src/services/mining/voxelMiningWorld")).getVoxelMiningWorldRevision(config);
    assert.ok(voxelRevision.includes(world.baseRevision) && voxelRevision.startsWith("frontier-3693609/"));
    assert.equal(require(path.join(ROOT, "server/src/services/dungeon/dungeonContentProfile")).getContentProfileRevision(), world.revision);
    const ids = [...world.systems.keys()].sort((a: number, b: number) => a - b);
    const identity = { userID: 991369, characterID: 1900369609, currentSystemID: ids[0] };
    const visitedSystemID = ids[ids.length - 1];
    let token = "", pages = 0, total = 0;
    do { const page = runtime.getKnownUniverse(identity, { size: 512, token }); total += page.payload.length; pages++; token = page.next_page.token; assert.equal(Number(page.total_systems), ids.length); } while (token);
    assert.ok(total > 0);
    runtime.revealSystem(identity, visitedSystemID); assert.ok(runtime.getSystemDetail(identity, String(visitedSystemID)).payload.length);
    const { createTableRepository } = require(path.join(ROOT, "server/src/gameStore/tableRepository"));
    const repo = createTableRepository("service:mining", { strict: true }); repo.ensureTable("voxelMiningState");
    assert.equal(repo.write("voxelMiningState", "/port3693609ValidationReceipt", { worldRevision: world.revision, baseRevision: world.baseRevision }).success, true);
    assert.equal(database.flushAllSync().success, true);

    const wireDir = path.join(binding.runtimeRoot, "client-wire");
    fs.mkdirSync(wireDir, { recursive: true });
    const wireManifest = { format: "evejs-3693609-world-wire-v1", clientBuild: 3693609, sourceBuild: 3551616, worldRevision: world.revision, baseRevision: world.baseRevision, systems: ids.length, pages: [] as any[] };
    const { encodeUniverseDelta } = require(path.join(ROOT, "server/src/services/frontier/explorationUniverseEncoder"));
    for (let offset = 0; offset < ids.length; offset += 512) {
      const delta = world.makeDelta(ids.slice(offset, offset + 512), true, 0), stem = String(wireManifest.pages.length).padStart(3, "0"), expected = stem + ".json", payload = stem + ".bin";
      fs.writeFileSync(path.join(wireDir, expected), JSON.stringify(delta)); fs.writeFileSync(path.join(wireDir, payload), encodeUniverseDelta(delta));
      wireManifest.pages.push({ expected, payload, systems: delta.systems.length, expectedSHA256: digest(path.join(wireDir, expected)), payloadSHA256: digest(path.join(wireDir, payload)) });
    }
    fs.writeFileSync(path.join(wireDir, "manifest.json"), JSON.stringify(wireManifest, null, 2) + "\n");
    const report = { status: "pass", clientBuild: 3693609, sourceBuild: 3551616, worldRevision: world.revision, baseRevision: world.baseRevision, runtimeRoot: binding.runtimeRoot,
      counts: { systems: maps.solarSystems.length, celestials: celestialCount, stargates: gateCount, stations: maps.stations.length, landscapeSites: maps.landscapeSites.length, asteroidBelts: maps.asteroidBelts.length },
      geometryChecks, paginationPages: pages, wirePages: wireManifest.pages.length, validationIdentity: identity, visitedSystemID, persistedReceipt: true, gameplayFeatures: features,
      nativeClientLaunched: false, gameplayValidated: false, elapsedMs: Date.now() - started };
    fs.writeFileSync(reportPath, JSON.stringify(report, null, 2) + "\n"); console.log(JSON.stringify(report));
  } finally { database.flushAllSync(); await database._shutdownPersistenceWorkerForTests(); database._closeSqliteForTests(); }
}

async function smokeRuntime(options) {
  const report = await require("./validate-canonical-runtime").smokeRuntime(options);
  return { ...report, clientBuild: 3693609, sourceBuild: 3551616, scope: "3693609 isolated production startup, loopback listeners, TLS and game handshake; native client login and gameplay remain unvalidated." };
}
module.exports = { validateRuntime, smokeRuntime };
if (require.main === module) validateRuntime().then(() => process.exit(0), error => { console.error(error.stack || error.message); process.exit(1); });
