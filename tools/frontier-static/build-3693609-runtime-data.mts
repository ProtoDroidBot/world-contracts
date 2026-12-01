#!/usr/bin/env node
/** Build an isolated Stillness seed from exact target catalogs and declared donor geography. */
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { createDatabase } = require("../DatabaseCreator/database-creator.js");
const { calculateExplorationWorldRevision } = require("../../server/src/services/frontier/explorationWorld.js");
export const TARGET_BUILD = 3693609;
export const SOURCE_BUILD = 3551616;
export const SOURCE_PROFILE = "3551616-fsd-for-3693609-v1";
export const ARCHIVE_SHA256 = "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512";
const ARCHIVE_BY_BUILD = new Map([
  [TARGET_BUILD, ARCHIVE_SHA256],
  [3712181, "d76a534b1a1f953ffe21aa078467f8ae1434ab29ef4efb5b7971b92065c3c228"],
  [3767371, "7c43d81db6d05c3f3984fda56c896195687716734cd875b9691bba09ea18afc4"],
]);
export const BOOTSTRAP_TYPE_IDS = [670, 52568, 9854, 40519];
export const LOCAL_TEST_PASSWORD_HASH = "cbb469ea758d56880871dca6613c055b22e9fb60";
const WORLD_TABLES = ["agentAuthority", "dungeonAuthority", "missionAuthority", "explorationAuthority",
  "explorationWormholeStatic", "asteroidTypesBySolarSystemID", "trigDrifterSpawnAuthority", "npcStartupRules",
  "capitalNpcAuthority", "stargateVisualOverrides", "mapTagsAuthority"];

function read(file: string) { return JSON.parse(fs.readFileSync(file, "utf8")); }
export function fingerprint(file: string) {
  const bytes = fs.readFileSync(file);
  return { bytes: bytes.length, sha256: crypto.createHash("sha256").update(bytes).digest("hex") };
}
function write(file: string, value: any) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify(value, null, 2) + "\n");
}
function table(data: string, name: string) { return read(path.join(data, name, "data.json")); }
function writeTable(data: string, name: string, value: any) { write(path.join(data, name, "data.json"), value); }
function jsonl(file: string, rows: Iterable<any>) {
  const fd = fs.openSync(file, "wx"); let count = 0;
  try { for (const row of rows) { fs.writeSync(fd, JSON.stringify(row) + "\n"); count++; } }
  finally { fs.closeSync(fd); }
  return count;
}
function keyed(file: string) {
  const result = new Map<number, any>();
  for (const line of fs.readFileSync(file, "utf8").split(/\r?\n/)) if (line.trim()) {
    const row = JSON.parse(line), key = row._key;
    if (!Number.isSafeInteger(key) || result.has(key)) throw new Error(`Invalid/duplicate catalog key in ${file}`);
    result.set(key, row);
  }
  return result;
}
function below(parent: string, child: string) {
  const relative = path.relative(parent, child);
  return relative === "" || (relative !== ".." && !relative.startsWith(".." + path.sep) && !path.isAbsolute(relative));
}
function assertNoLinks(file: string) {
  for (let current = path.resolve(file); ; current = path.dirname(current)) {
    if (fs.existsSync(current) && fs.lstatSync(current).isSymbolicLink()) throw new Error(`Refusing symlink/reparse path: ${current}`);
    if (current === path.dirname(current)) break;
  }
}
export function validatePaths(world: string, catalog: string, snapshot: string, generated: string) {
  for (const output of [snapshot, generated]) {
    assertNoLinks(output);
    for (const input of [world, catalog]) if (below(input, output) || below(output, input)) throw new Error("Outputs cannot overlap immutable inputs");
    if (fs.existsSync(output) && (!fs.statSync(output).isDirectory() || fs.readdirSync(output).length)) throw new Error(`Refusing nonempty output: ${output}`);
  }
  if (below(snapshot, generated) || below(generated, snapshot)) throw new Error("Outputs cannot overlap each other");
  assertNoLinks(world); assertNoLinks(catalog);
}
function safeCatalogPath(name: string) {
  if (typeof name !== "string" || path.basename(name) !== name || !name.endsWith(".jsonl") || name.startsWith(".")) throw new Error(`Invalid catalog input: ${name}`);
  return name;
}
export function validateCatalog(manifest: any, targetBuild = TARGET_BUILD) {
  const archiveSHA256 = ARCHIVE_BY_BUILD.get(targetBuild);
  if (!archiveSHA256 || manifest.format !== "evejs-frontier-native-catalogs-v1" || manifest.build !== targetBuild || manifest.archiveSHA256 !== archiveSHA256 ||
      !Array.isArray(manifest.catalogFiles) || new Set(manifest.catalogFiles).size !== manifest.catalogFiles.length) throw new Error("Invalid exact target catalog manifest");
  for (const name of manifest.catalogFiles) {
    safeCatalogPath(name);
    if (!manifest.outputs?.[name] || !/^[a-f0-9]{64}$/.test(manifest.outputs[name].sha256)) throw new Error(`Missing catalog receipt: ${name}`);
  }
  for (const required of ["types.jsonl", "groups.jsonl", "categories.jsonl", "graphics.jsonl", "npcCorporations.jsonl", "races.jsonl", "bloodlines.jsonl", "typeLists.jsonl",
    "frontierDungeonTemplates.jsonl", "landscapeDungeonTemplates.jsonl", "landscapeEcosystems.jsonl"]) {
    if (!manifest.catalogFiles.includes(required)) throw new Error(`Missing target catalog: ${required}`);
  }
  if (manifest.catalogFiles.some((name: string) => /^(map|npcStations|landscapeSites)/.test(name))) throw new Error("Catalog inputs cannot inject geography or placements");
}
function assertReceipt(file: string, receipt: any) {
  assertNoLinks(file);
  if (!fs.statSync(file).isFile()) throw new Error(`Not a regular input: ${file}`);
  const actual = fingerprint(file);
  if (actual.sha256 !== receipt?.sha256 || actual.bytes !== (receipt?.bytes ?? receipt?.size)) throw new Error(`Input fingerprint mismatch: ${file}`);
  return actual;
}
function vector(value: any, label: string) {
  if (!value || ![value.x, value.y, value.z].every(Number.isFinite)) throw new Error(`Nonfinite/missing position: ${label}`);
}
function metadata(row: any) {
  return Object.fromEntries(Object.entries(row).filter(([key]) => !["planets", "moons", "lagrangePoints", "stargates", "companionSuns", "sun"].includes(key)));
}
function bodyName(system: any, row: any) {
  return row.name || `${system.name} - Star${row.companionIndex === undefined ? "" : ` ${row.companionIndex + 1}`}`;
}
function localRow(system: any, row: any, parent: number | null = null) {
  return { ...metadata(row), _key: row.id, solarSystemID: system.id, typeID: row.typeId, position: row.position,
    radius: row.radiusM ?? null, orbitID: parent, celestialIndex: row.celestialIndex ?? null,
    orbitIndex: row.orbitIndex ?? null, name: bodyName(system, row) };
}
function insert(map: Map<number, any>, id: number, value: any, label: string) {
  if (!Number.isSafeInteger(id) || id <= 0 || map.has(id)) throw new Error(`Invalid/duplicate ${label}: ${id}`);
  map.set(id, value);
}
export function indexWorld(world: any, types: Map<number, any>, groups: Map<number, any>, categories: Map<number, any>) {
  const systems = new Map<number, any>(), local = new Map<number, any>(), gates = new Map<number, any>(), stations = new Map<number, any>();
  const regions = new Map<number, any>(), constellations = new Map<number, any>();
  const usedTypes = new Set<number>();
  function type(id: number, expectedGroup: number) {
    const row = types.get(id), group = row && groups.get(row.groupID);
    if (!row || row.groupID !== expectedGroup || !group || !categories.has(group.categoryID)) throw new Error(`Unknown/incompatible target type: ${id}`);
    const crosswalk = world.source.typeCrosswalk?.[id];
    if (!crosswalk || crosswalk.sourceGroupID !== expectedGroup || crosswalk.targetGroupID !== expectedGroup ||
        crosswalk.targetCategoryID !== group.categoryID || crosswalk.targetGraphicID !== row.graphicID || crosswalk.targetRadius !== row.radius) throw new Error(`Target type crosswalk differs: ${id}`);
    usedTypes.add(id);
    return row;
  }
  for (const r of world.regions) { insert(regions, r.id, r, "region"); vector(r.center, "region"); }
  for (const c of world.constellations) {
    insert(constellations, c.id, c, "constellation"); vector(c.center, "constellation");
    if (!regions.has(c.regionId)) throw new Error("Dangling constellation region");
  }
  for (const s of world.systems) {
    insert(systems, s.id, s, "system"); vector(s.center, "system");
    if (constellations.get(s.constellationId)?.regionId !== s.regionId || !regions.has(s.regionId)) throw new Error("Dangling system hierarchy");
    const stars = new Set<number>();
    function celestial(row: any, parent: number | null, group: number) {
      type(row.typeId, group); vector(row.position, `celestial ${row.id}`);
      if (row.radiusM !== undefined && (!Number.isFinite(row.radiusM) || row.radiusM < 0)) throw new Error("Invalid source radius");
      insert(local, row.id, { row, system: s, parent }, "celestial");
    }
    for (const sun of [s.sun, ...s.companionSuns]) { celestial(sun, null, 6); stars.add(sun.id); }
    for (const p of s.planets) {
      if (!stars.has(p.hostCelestialId)) throw new Error("Dangling stellar parent");
      celestial(p, p.hostCelestialId, 7);
      for (const m of p.moons) celestial(m, p.id, 8);
      for (const l of p.lagrangePoints) celestial(l, p.id, 4870);
    }
    for (const g of s.stargates) {
      type(g.typeId, 10); vector(g.position, "gate");
      insert(gates, g.id, { row: g, system: s }, "gate");
    }
  }
  for (const s of systems.values()) for (const neighbour of s.neighbours) if (!systems.has(neighbour)) throw new Error("Dangling system neighbour");
  for (const { row: g, system: s } of gates.values()) {
    const other = gates.get(g.destinationGateId);
    if (!other || other.system.id !== g.destinationSystemId || other.row.destinationGateId !== g.id || other.row.destinationSystemId !== s.id) throw new Error("Nonreciprocal gate graph");
    for (const id of [g.planetId, g.lagrangePointId]) if (id !== undefined && id !== null && local.get(id)?.system.id !== s.id) throw new Error("Misowned gate parent");
  }
  for (const s of world.stations) {
    insert(stations, s.id, s, "station"); vector(s.position, "station"); type(s.typeID, 15);
    if (!systems.has(s.solarSystemID) || local.get(s.orbitID)?.system.id !== s.solarSystemID) throw new Error("Misowned station parent");
    if (s.lagrangePointID && local.get(s.lagrangePointID)?.system.id !== s.solarSystemID) throw new Error("Misowned station Lagrange point");
    if (s.radius !== types.get(s.typeID).radius) throw new Error("Station radius differs from target catalog");
  }
  for (const [name, entries] of [["celestial", local], ["gate", gates], ["station", stations]] as const) {
    for (const id of entries.keys()) if ((name !== "celestial" && local.has(id)) || (name !== "gate" && gates.has(id)) || (name !== "station" && stations.has(id))) throw new Error("World item identities overlap");
  }
  return { systems, local, gates, stations, regions, constellations, usedTypes };
}
export function emptyWorldAuthorities(revision: string, targetBuild = TARGET_BUILD) {
  const source = { provider: `Explicit empty authority for isolated ${targetBuild} donor-geography candidate`, build: targetBuild, geographySourceBuild: SOURCE_BUILD, explorationWorldRevision: revision };
  return {
    agentAuthority: { version: 1, source, counts: { agentCount: 0 }, agentsByID: {}, missionPoolsByKindAndLevel: {}, indexes: {} },
    dungeonAuthority: { version: 1, source, counts: { templateCount: 0 }, templatesByID: {}, indexes: {}, spawnProfiles: {}, coverage: {}, clientData: {} },
    missionAuthority: { version: 1, source, counts: { missionCount: 0 }, missionsByID: {}, indexes: {} },
    explorationAuthority: { version: 1, source, counts: {}, scanContracts: {}, probeDefinitionsByTypeID: {}, probeLauncherDefinitionsByTypeID: {}, probeChargeDefinitionsByTypeID: {},
      probeLauncherChargeCompatibility: {}, probeLauncherDogmaProfilesByTypeID: {}, probeFormations: {}, probeScanGroups: {}, scanStrengthAttributes: {}, signatureTypeDefinitions: {},
      explorationSiteTemplatesByID: {}, sensorOverlayTemplatesByDungeonOrArchetypeID: {}, wormholeAuthority: {}, gmAliases: {} },
    explorationWormholeStatic: { version: 1, source, counts: {}, k162Type: null, codeTypes: [], wanderingProfiles: [], systems: [], systemsByClass: {} },
    asteroidTypesBySolarSystemID: { source, counts: { systemCount: 0, distinctTypeCount: 0, totalAssignmentCount: 0 }, systems: {} },
    trigDrifterSpawnAuthority: { version: 1, source, counts: {}, exclusions: {}, systemLists: {} },
    npcStartupRules: { source, startupRules: [] },
    capitalNpcAuthority: { source, counts: {}, entries: [], manifestsByProfileID: {} },
    stargateVisualOverrides: { source, byItemID: {} },
    mapTagsAuthority: { source, assets: {} },
  };
}
export function bindBootstrapCapsules(characters: Record<string, any>, items: Record<string, any>, capsuleType: any) {
  if (capsuleType?.typeID !== 670 || capsuleType.categoryID !== 6 || capsuleType.groupID !== 29) throw new Error("Exact target capsule670 contract required for local bootstrap");
  const template = Object.values<any>(items).find(item => item.typeID === 670 && item.categoryID === 6 && item.groupID === 29);
  if (!template) throw new Error("DatabaseCreator supplied no target capsule template");
  const mappings = [], createdCapsules = [];
  for (const [index, [key, character]] of Object.entries<any>(characters).sort(([a], [b]) => Number(a) - Number(b)).entries()) {
    const characterID = Number(key), referenced = items[String(character.shipID)];
    if (!Number.isSafeInteger(characterID) || characterID <= 0) throw new Error("Invalid bootstrap character identity");
    if (referenced && (referenced.ownerID !== characterID || referenced.typeID !== 670 || referenced.categoryID !== 6)) throw new Error("Bootstrap active ship references a foreign or incompatible item");
    const owned = Object.values<any>(items).filter(item => item.ownerID === characterID && item.typeID === 670 && item.categoryID === 6);
    let capsule = referenced;
    if (!capsule && owned.length > 1) throw new Error("Ambiguous existing bootstrap capsules");
    if (!capsule) capsule = owned[0];
    if (!capsule) {
      const itemID = 9988400000200 + index;
      if (items[String(itemID)]) throw new Error("Reserved bootstrap capsule itemID collision");
      capsule = { ...JSON.parse(JSON.stringify(template)), itemID, ownerID: characterID, locationID: character.stationID,
        itemName: capsuleType.name, singleton: 1, quantity: -1, stacksize: 1, flagID: 4, spaceState: null };
      items[String(itemID)] = capsule;
      createdCapsules.push({ characterID, itemID, typeID: 670 });
    }
    mappings.push({ characterID, previousShipID: character.shipID, itemID: capsule.itemID, typeID: 670 });
    character.shipID = capsule.itemID; character.shipTypeID = 670; character.shipName = capsule.itemName;
  }
  return { policy: "Every local bootstrap character uses an existing owned exact-target capsule670; a missing capsule is explicitly created at its donor station with a reserved deterministic local itemID",
    mappings, createdCapsules };
}
export function configureLocalTestCredentials(accounts: Record<string, any>, targetBuild = TARGET_BUILD) {
  if (accounts.test?.id !== 1) throw new Error("Expected fresh local test account1");
  accounts.test.passwordhash = LOCAL_TEST_PASSWORD_HASH;
  return { localOnly: true, accountID: 1, username: "test", password: "test", passwordHash: LOCAL_TEST_PASSWORD_HASH,
    contract: `Build ${targetBuild} client PasswordHash('test','test'); normal game-server authentication remains enabled` };
}
function files(directory: string, relative = ""): string[] {
  const found: string[] = [];
  for (const entry of fs.readdirSync(path.join(directory, relative), { withFileTypes: true })) {
    const next = path.join(relative, entry.name);
    if (entry.isSymbolicLink()) throw new Error(`Output contains a symlink: ${next}`);
    if (entry.isDirectory()) found.push(...files(directory, next));
    else if (entry.isFile()) found.push(next.split(path.sep).join("/"));
    else throw new Error(`Output is not a regular file: ${next}`);
  }
  return found.sort();
}
export function parseArgs(argv: string[]) {
  const args: Record<string, string> = {};
  for (let i = 0; i < argv.length; i += 2) {
    const flag = argv[i], value = argv[i + 1];
    if (!["--build", "--world", "--catalog", "--snapshot", "--out"].includes(flag) || !value || value.startsWith("--") || args[flag]) throw new Error(`Invalid argument ${flag}`);
    args[flag] = flag === "--build" ? value : path.resolve(value);
  }
  for (const flag of ["--world", "--catalog", "--snapshot", "--out"]) if (!args[flag]) throw new Error(`Missing ${flag}`);
  const targetBuild = Number(args["--build"] ?? TARGET_BUILD);
  if (!ARCHIVE_BY_BUILD.has(targetBuild) || args["--build"] && args["--build"] !== String(targetBuild)) throw new Error("Unsupported exact donor target build");
  return { world: args["--world"], catalog: args["--catalog"], snapshot: args["--snapshot"], generated: args["--out"], targetBuild };
}

export async function build(options: ReturnType<typeof parseArgs>) {
  const { world: worldFile, catalog, snapshot, generated, targetBuild = TARGET_BUILD } = options;
  const sourceProfile = `3551616-fsd-for-${targetBuild}-v1`;
  const archiveSHA256 = ARCHIVE_BY_BUILD.get(targetBuild);
  validatePaths(worldFile, catalog, snapshot, generated);
  const world = read(worldFile), catalogFile = path.join(catalog, "manifest.json"), catalogManifest = read(catalogFile);
  validateCatalog(catalogManifest, targetBuild);
  if (world.format !== "evejs-frontier-exploration-world-v1" || world.targetBuild !== targetBuild || world.source?.profile !== sourceProfile ||
      world.source?.build !== SOURCE_BUILD || world.source?.label !== "3551616-CANONICAL-FSD" || world.conversionPolicyRevision !== `3551616-fsd-to-${targetBuild}-v1` ||
      calculateExplorationWorldRevision(world) !== world.contentRevision) throw new Error("Invalid exact donor/target world artifact");
  const worldReceipt = fingerprint(worldFile), catalogReceipt = fingerprint(catalogFile);
  const proof = world.source.targetCatalogProof;
  if (proof?.build !== targetBuild || proof.archiveSHA256 !== archiveSHA256 || proof.manifestSHA256 !== catalogReceipt.sha256) throw new Error("World is bound to a different catalog export");
  for (const name of catalogManifest.catalogFiles) assertReceipt(path.join(catalog, name), catalogManifest.outputs[name]);
  for (const name of ["types.jsonl", "groups.jsonl", "categories.jsonl", "graphics.jsonl"]) assertReceipt(path.join(catalog, name), proof.outputs[name]);
  const types = keyed(path.join(catalog, "types.jsonl")), groups = keyed(path.join(catalog, "groups.jsonl")), categories = keyed(path.join(catalog, "categories.jsonl"));
  for (const id of BOOTSTRAP_TYPE_IDS) if (!types.has(id) || !groups.has(types.get(id).groupID)) throw new Error(`Missing required target bootstrap type ${id}; no automatic substitution is allowed`);
  const indexed = indexWorld(world, types, groups, categories), corporations = keyed(path.join(catalog, "npcCorporations.jsonl"));
  for (const s of indexed.stations.values()) if (!corporations.has(s.ownerID)) throw new Error(`Source station owner ${s.ownerID} is absent from target corporations`);
  const races = keyed(path.join(catalog, "races.jsonl")), bloodlines = keyed(path.join(catalog, "bloodlines.jsonl"));
  const playable = [...races.values()].filter(r => r.shipTypeID !== undefined && r.shipTypeID !== null).sort((a, b) => a._key - b._key)[0];
  if (!playable || !types.has(playable.shipTypeID) || ![...bloodlines.values()].some(b => b.raceID === playable._key)) throw new Error("Missing exact target character-creation references");
  fs.mkdirSync(snapshot, { recursive: true }); fs.mkdirSync(generated, { recursive: true });
  const snapshotFiles: Record<string, any> = {};
  for (const name of [...catalogManifest.catalogFiles].sort()) {
    fs.copyFileSync(path.join(catalog, name), path.join(snapshot, name));
    assertReceipt(path.join(snapshot, name), catalogManifest.outputs[name]);
    snapshotFiles[name] = { rows: catalogManifest.outputs[name].rows, ...fingerprint(path.join(snapshot, name)), sourceBuild: targetBuild, kind: "target-native-catalog" };
  }
  const collision = catalogManifest.assets?.collisionBundle;
  if (!collision || collision.path !== "assets/collision/bundle.collision") throw new Error("Missing exact target collision bundle receipt");
  assertReceipt(path.join(catalog, collision.path), collision);
  fs.mkdirSync(path.join(snapshot, "assets/collision"), { recursive: true });
  fs.copyFileSync(path.join(catalog, collision.path), path.join(snapshot, collision.path));
  assertReceipt(path.join(snapshot, collision.path), collision);
  snapshotFiles[collision.path] = { ...fingerprint(path.join(snapshot, collision.path)), sourceBuild: targetBuild, kind: "target-native-asset" };
  function emit(name: string, rows: Iterable<any>, kind = "donor-fsd-projection") {
    const file = path.join(snapshot, name), count = jsonl(file, rows);
    snapshotFiles[name] = { rows: count, ...fingerprint(file), sourceBuild: kind === "composition-metadata" ? targetBuild : SOURCE_BUILD, kind };
  }
  emit("_sde.jsonl", [{ _key: "sde", buildNumber: targetBuild, branch: "//frontier/cycle-7", codename: "cycle-7", version: "20.04",
    provider: `Explicit 3551616 FSD geography with exact ${targetBuild} native catalogs`, geographySourceBuild: SOURCE_BUILD, worldRevision: world.contentRevision }], "composition-metadata");
  emit("mapRegions.jsonl", world.regions.map((r: any) => ({ ...r, _key: r.id, regionID: r.id, factionID: r.factionId, position: r.center })));
  emit("mapConstellations.jsonl", world.constellations.map((r: any) => ({ ...r, _key: r.id, constellationID: r.id, regionID: r.regionId, factionID: r.factionId, position: r.center })));
  emit("mapSolarSystems.jsonl", world.systems.map((s: any) => ({ ...metadata(s), _key: s.id, solarSystemID: s.id, regionID: s.regionId,
    constellationID: s.constellationId, factionID: s.factionId, starID: s.sun.id, position: s.center, radius: s.radiusM, securityStatus: s.security,
    securityClass: s.securityClass, starTemperature: s.sunTemperatureK, frostLine: s.frostLineM, habitableZone: [s.habitableZoneInnerM, s.habitableZoneOuterM], sunTypeID: s.sunTypeId })));
  emit("mapStars.jsonl", (function* () { for (const s of world.systems) for (const r of [s.sun, ...s.companionSuns]) yield { ...localRow(s, r), statistics: { temperature: r.temperature } }; })());
  emit("mapPlanets.jsonl", (function* () { for (const s of world.systems) for (const p of s.planets) yield localRow(s, p, p.hostCelestialId); })());
  emit("mapMoons.jsonl", (function* () { for (const s of world.systems) for (const p of s.planets) for (const m of p.moons) yield localRow(s, m, p.id); })());
  emit("mapLagrangePoints.jsonl", (function* () { for (const s of world.systems) for (const p of s.planets) for (const l of p.lagrangePoints) yield { ...localRow(s, l, p.id), groupID: 4870, pointIndex: l.pointIndex }; })());
  emit("mapStargates.jsonl", (function* () { for (const s of world.systems) for (const g of s.stargates) yield { ...localRow(s, g), planetID: g.planetId ?? null,
    lagrangePointID: g.lagrangePointId ?? null, destination: { solarSystemID: g.destinationSystemId, stargateID: g.destinationGateId } }; })());
  emit("npcStations.jsonl", world.stations.map((s: any) => ({ ...s, _key: s.id })));
  emit("mapAsteroidBelts.jsonl", [], "unsupported-no-placement");
  emit("landscapeSites.jsonl", [], "unsupported-no-placement");
  const policy = { geography: "Only the validated 3551616 FSD-derived world; explicit converter policies retained in world artifact",
    excluded: ["donor SQLite", "locationcache", "legacy fsdbinary geography", "donor and target landscape placements"],
    targetDefinitions: `All catalogFiles from exact ${targetBuild}; dungeon/ecosystem definitions remain reference-only`,
    industry: "Native Frontier recipes and facilities retained as catalog inputs; no fabricated EVE activity conversion",
    repositoryPolicies: "DatabaseCreator repository behavior and type-based definitions remain separately listed; inherited world authorities and per-ID placements are emptied",
    bootstrap: "Fresh local test accounts at the lowest-ID donor FSD station; required local test item type IDs must exist in exact target catalogs; no type substitution" };
  const snapshotManifestFile = path.join(snapshot, "composition-manifest.json");
  write(snapshotManifestFile, { format: "evejs-frontier-static-composition-v1", sourceBuild: SOURCE_BUILD, targetBuild, sourceProfile,
    worldRevision: world.contentRevision, worldSHA256: worldReceipt.sha256, catalogManifestSHA256: catalogReceipt.sha256, targetArchiveSHA256: archiveSHA256,
    donorImportManifestSHA256: world.source.importManifestSHA256, catalogFiles: catalogManifest.catalogFiles, compositionPolicy: policy, files: snapshotFiles });
  const data = path.join(generated, "data");
  const manifest = await createDatabase({ sdeDir: snapshot, outDir: data, build: targetBuild, profile: "frontier", sdeUrl: `local:${sourceProfile}/${world.contentRevision}`, force: false });
  const celestialTable = table(data, "celestials");
  if (celestialTable.celestials.length !== indexed.local.size) throw new Error("Creator omitted donor celestials");
  for (const r of celestialTable.celestials) {
    const s = indexed.local.get(r.itemID); if (!s) throw new Error("Creator emitted a foreign celestial");
    r.position = s.row.position; r.radius = s.row.radiusM ?? types.get(s.row.typeId).radius; r.orbitID = s.parent;
    // Full authored metadata remains in the world and snapshot JSONL. Repeating
    // it in 670k rows would exceed Node's maximum single JSON string size.
    r.itemName = bodyName(s.system, s.row); r.explorationWorldRevision = world.contentRevision;
    for (const key of ["celestialIndex", "orbitIndex", "pointIndex"]) if (s.row[key] !== undefined) r[key] = s.row[key];
  }
  writeTable(data, "celestials", celestialTable);
  const gateTable = table(data, "stargates");
  if (gateTable.stargates.length !== indexed.gates.size) throw new Error("Creator omitted donor gates");
  for (const r of gateTable.stargates) {
    const s = indexed.gates.get(r.itemID); if (!s) throw new Error("Creator emitted a foreign gate");
    r.position = s.row.position; r.radius = types.get(s.row.typeId).radius; r.destinationID = s.row.destinationGateId; r.destinationSolarSystemID = s.row.destinationSystemId;
    r.planetID = s.row.planetId ?? null; r.lagrangePointID = s.row.lagrangePointId ?? null; r.explorationWorldRevision = world.contentRevision; r.frontierGeography = metadata(s.row);
  }
  writeTable(data, "stargates", gateTable);
  const stationTable = table(data, "stations");
  if (stationTable.stations.length !== indexed.stations.size) throw new Error("Creator omitted donor stations");
  for (const r of stationTable.stations) {
    const s = indexed.stations.get(r.stationID); if (!s) throw new Error("Creator emitted a foreign station");
    r.position = s.position; r.radius = r.interactionRadius = s.radius; r.orbitID = s.orbitID; r.lagrangePointID = s.lagrangePointID ?? null; r.itemName = r.stationName = s.name;
    const parent = indexed.local.get(s.orbitID);
    r.orbitName = bodyName(parent.system, parent.row);
    r.rotation = s.rotation ?? null; r.dockEntry = r.dockPosition = r.dockOrientation = r.undockDirection = r.undockPosition = null;
    r.dunRotation = s.rotation ? { x: s.rotation[0], y: s.rotation[1], z: s.rotation[2] } : null;
    r.explorationWorldRevision = world.contentRevision; r.frontierGeography = metadata(s);
  }
  stationTable.source.staticAugmentations = { stationDockingPlacements: 0, stationDunRotations: 0,
    authoredSourceRotations: world.stations.filter((s: any) => s.rotation).length };
  writeTable(data, "stations", stationTable);
  const systemTable = table(data, "solarSystems");
  if (systemTable.solarSystems.length !== indexed.systems.size) throw new Error("Creator omitted donor systems");
  for (const r of systemTable.solarSystems) {
    const s = indexed.systems.get(r.solarSystemID); if (!s) throw new Error("Creator emitted a foreign system");
    r.position = s.center; r.radius = s.radiusM; r.starTemperature = s.sunTemperatureK;
    r.explorationWorldRevision = world.contentRevision; r.frontierGeography = metadata(s);
  }
  writeTable(data, "solarSystems", systemTable);
  for (const [name, value] of Object.entries(emptyWorldAuthorities(world.contentRevision, targetBuild))) writeTable(data, name, value);
  const characters = table(data, "characters"), items = table(data, "items"), itemTypes = table(data, "itemTypes");
  const accounts = table(data, "accounts"), bootstrapCredential = configureLocalTestCredentials(accounts, targetBuild);
  writeTable(data, "accounts", accounts);
  const validTypes = new Set(itemTypes.types.map((r: any) => r.typeID));
  const bootstrapCapsules = bindBootstrapCapsules(characters, items, itemTypes.types.find((r: any) => r.typeID === 670));
  const bootstrapStation = [...indexed.stations.values()].sort((a, b) => a.id - b.id)[0];
  if (manifest.bootstrap.stationID !== bootstrapStation?.id || manifest.bootstrap.solarSystemID !== bootstrapStation.solarSystemID || !corporations.has(manifest.bootstrap.corporationID)) throw new Error("Unexpected bootstrap location or corporation fallback");
  if (!races.has(manifest.bootstrap.raceID) || bloodlines.get(manifest.bootstrap.bloodlineID)?.raceID !== manifest.bootstrap.raceID) throw new Error("Unexpected bootstrap character-creation fallback");
  for (const c of Object.values<any>(characters)) {
    if (c.stationID !== bootstrapStation.id || c.solarSystemID !== bootstrapStation.solarSystemID || c.homeStationID !== bootstrapStation.id || c.cloneStationID !== bootstrapStation.id || !validTypes.has(c.typeID)) throw new Error("Creator emitted a foreign bootstrap character");
    // buildCharacter's legacy `||` defaults replace legitimate zero faction/school IDs.
    c.factionID = c.empireID = manifest.bootstrap.factionID; c.schoolID = manifest.bootstrap.schoolID;
  }
  writeTable(data, "characters", characters);
  for (const item of Object.values<any>(items)) if (!validTypes.has(item.typeID) || item.locationID !== bootstrapStation.id || !characters[item.ownerID]) throw new Error("Creator emitted a foreign bootstrap item");
  for (const [key, character] of Object.entries<any>(characters)) {
    const ship = items[String(character.shipID)];
    if (!ship || ship.ownerID !== Number(key) || ship.typeID !== character.shipTypeID || ship.typeID !== 670) throw new Error("Bootstrap active ship does not reference its owned capsule");
  }
  writeTable(data, "items", items);
  // Target catalog home references belong to their packaged snapshot, not this donor universe.
  const corporationTable = table(data, "corporations"), factionTable = table(data, "factions");
  let unboundCatalogHomeReferences = 0;
  for (const record of [...Object.values<any>(corporationTable.records), ...Object.values<any>(factionTable.records)]) {
    for (const [key, allowed] of [["stationID", indexed.stations], ["solarSystemID", indexed.systems]] as const) if (record[key] && !allowed.has(record[key])) { record[key] = null; unboundCatalogHomeReferences++; }
  }
  writeTable(data, "corporations", corporationTable); writeTable(data, "factions", factionTable);
  manifest.canonicalWorld = { sourceProfile, sourceBuild: SOURCE_BUILD, targetBuild, baseRevision: world.contentRevision, worldSHA256: worldReceipt.sha256 };
  manifest.targetCatalog = { build: targetBuild, manifestSHA256: catalogReceipt.sha256, archiveSHA256, tableCount: catalogManifest.catalogFiles.length };
  fs.mkdirSync(path.join(generated, "assets/collision"), { recursive: true });
  fs.copyFileSync(path.join(snapshot, collision.path), path.join(generated, collision.path));
  assertReceipt(path.join(generated, collision.path), collision);
  manifest.assets = { collisionBundle: { path: collision.path, ...fingerprint(path.join(generated, collision.path)), sourceBuild: targetBuild } };
  manifest.composition = { format: "evejs-frontier-generated-composition-v1", sourceBuild: SOURCE_BUILD, targetBuild, sourceProfile,
    snapshotManifestSHA256: fingerprint(snapshotManifestFile).sha256, policy, suppressedRepositoryWorldTables: WORLD_TABLES,
    corrections: ["source-exact celestial positions, radii, names, indices and parents", "source-exact gate positions and topology; exact target type radii", "source station geometry and names without legacy per-ID dock placements", "preserve zero bootstrap faction/school IDs", "unbound incompatible target catalog home references explicitly cleared"],
    bootstrapCapsules, bootstrapCredential,
    validation: { canonicalRegions: indexed.regions.size, canonicalConstellations: indexed.constellations.size, canonicalSystems: indexed.systems.size, canonicalCelestials: indexed.local.size,
      canonicalGates: indexed.gates.size, canonicalStations: indexed.stations.size, targetTypes: validTypes.size, usedWorldTypes: indexed.usedTypes.size,
      bootstrapCharacters: Object.keys(characters).length, bootstrapItems: Object.keys(items).length, unboundCatalogHomeReferences, activeLandscapeSites: 0, activeLegacyAuthorities: 0, nativeClientLaunch: false } };
  manifest.staticTables = manifest.staticTables.filter((name: string) => !WORLD_TABLES.includes(name));
  manifest.dataFiles = Object.fromEntries(files(data).map(relative => [relative, fingerprint(path.join(data, relative))]));
  write(path.join(generated, "manifest.json"), manifest);
  console.log(JSON.stringify({ generated, snapshot, bootstrap: manifest.bootstrap, validation: manifest.composition.validation, attestedFiles: Object.keys(manifest.dataFiles).length }));
  return manifest;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  build(parseArgs(process.argv.slice(2))).catch(error => { console.error(error.stack || String(error)); process.exitCode = 1; });
}
