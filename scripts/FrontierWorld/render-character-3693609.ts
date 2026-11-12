#!/usr/bin/env node
"use strict";
/** Reversible, stopped-server relocation of the one isolated render-test pilot. */
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const assert = require("node:assert/strict");
const ROOT = path.resolve(__dirname, "../..");
const CHARACTER = 140000001, ACCOUNT = 1, SYSTEM = 30000004, CAPSULE = 670;
const PROFILE = "3551616-fsd-for-3693609-v1", FORMAT = "evejs-3693609-render-character-v1";
const CHARACTER_FIELDS = ["stationID", "stationid", "stationid2", "structureID", "structureid", "worldSpaceID", "worldspaceid",
  "solarSystemID", "solarSystemId", "solarsystemid", "solarsystemid2", "constellationID", "regionID", "locationID"];
const SHIP_FIELDS = ["locationID", "flagID", "spaceState"];
const copy = value => JSON.parse(JSON.stringify(value));
const read = file => JSON.parse(fs.readFileSync(file, "utf8"));
const hash = value => crypto.createHash("sha256").update(JSON.stringify(value)).digest("hex");
function digest(file) { return crypto.createHash("sha256").update(fs.readFileSync(file)).digest("hex"); }
function noRedirects(file) {
  for (let current = path.resolve(file);; current = path.dirname(current)) {
    if (fs.existsSync(current) && fs.lstatSync(current).isSymbolicLink()) throw new Error(`Redirected maintenance path: ${current}`);
    if (current === path.dirname(current)) break;
  }
}
function within(file, directory) {
  const relative = path.relative(path.resolve(directory), path.resolve(file));
  return relative !== "" && relative !== ".." && !relative.startsWith(".." + path.sep) && !path.isAbsolute(relative);
}
function unchangedRows(rows, except) { return hash(Object.fromEntries(Object.entries(rows).filter(([key]) => key !== String(except)))); }
function finiteVector(value) { assert.ok(value && [value.x, value.y, value.z].every(Number.isFinite), "Finite authored vector required"); }
function distance(a, b) { return Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z); }

function planView(world) {
  assert.equal(world.targetBuild, 3693609); assert.equal(world.source?.build, 3551616); assert.equal(world.source?.profile, PROFILE);
  const system = world.systems.find(row => row.id === SYSTEM);
  assert.ok(system && system.planets.length && system.sun, "Donor validation system has no authored planet/sun");
  const obstacles = [system.sun, ...system.companionSuns, ...system.planets.flatMap(p => [p, ...p.moons])];
  for (const planet of [...system.planets].sort((a, b) => a.id - b.id)) {
    finiteVector(planet.position); assert.ok(Number.isFinite(planet.radiusM) && planet.radiusM > 0);
    const delta = { x: system.sun.position.x - planet.position.x, y: system.sun.position.y - planet.position.y, z: system.sun.position.z - planet.position.z };
    const length = Math.hypot(delta.x, delta.y, delta.z);
    if (!(length > planet.radiusM * 10)) continue;
    const outward = { x: delta.x / length, y: delta.y / length, z: delta.z / length };
    const position = { x: planet.position.x + outward.x * planet.radiusM * 5, y: planet.position.y + outward.y * planet.radiusM * 5, z: planet.position.z + outward.z * planet.radiusM * 5 };
    if (obstacles.some(body => distance(position, body.position) <= (body.radiusM || 0) + 1000000)) continue;
    return { systemID: SYSTEM, systemName: system.name, constellationID: system.constellationId, regionID: system.regionId,
      planetID: planet.id, planetName: planet.name, planetTypeID: planet.typeId, planetRadiusM: planet.radiusM, authoredPlanetPosition: copy(planet.position),
      position, direction: { x: -outward.x, y: -outward.y, z: -outward.z },
      surfaceClearanceM: distance(position, planet.position) - planet.radiusM,
      policy: "Five authored planet radii from its center, on the sunlit side, pointed toward the planet; outside authored celestial surfaces by at least1000km" };
  }
  throw new Error("No safe authored planet viewing point in validation system");
}

function characterAtView(record, view) {
  const next = copy(record);
  for (const key of ["stationID", "stationid", "stationid2", "structureID", "structureid"]) if (key in next || key === "stationID" || key === "structureID") next[key] = null;
  for (const key of ["worldSpaceID", "worldspaceid"]) if (key in next || key === "worldSpaceID") next[key] = 0;
  for (const key of ["solarSystemID", "solarSystemId", "solarsystemid", "solarsystemid2", "locationID"]) if (key in next || key === "solarSystemID") next[key] = SYSTEM;
  next.constellationID = view.constellationID; next.regionID = view.regionID;
  return next;
}
function patchFields(current, original, fields) {
  const result = copy(current);
  for (const key of fields) if (Object.hasOwn(original, key)) result[key] = copy(original[key]); else delete result[key];
  return result;
}
function success(result, message) { assert.equal(result?.success, true, `${message}: ${result?.errorMsg || "failed"}`); return result.data; }
function assertPilot(character, ship) {
  assert.equal(character?.accountId, ACCOUNT, "Only isolated account1 is authorized"); assert.equal(character.characterName, "Test Pilot");
  assert.equal(ship?.itemID, character.shipID, "Existing active ship required; this helper never provisions a hull");
  assert.equal(ship.ownerID, CHARACTER); assert.equal(ship.typeID, CAPSULE); assert.equal(ship.categoryID, 6);
}

function applySetup(deps, view, saveReceipt) {
  const characters = copy(success(deps.database.read("characters", "/"), "Read characters"));
  const items = copy(success(deps.database.read("items", "/"), "Read inventory"));
  const beforeCharacter = characters[String(CHARACTER)];
  let beforeShip = items[String(beforeCharacter?.shipID)];
  if (!beforeShip) {
    const capsules = Object.values<any>(items).filter(item => item.ownerID === CHARACTER && item.typeID === CAPSULE && item.categoryID === 6);
    assert.equal(capsules.length, 1, "Dangling active ship requires exactly one existing owned capsule; no hull is created or guessed");
    beforeShip = capsules[0];
  }
  assertPilot({ ...beforeCharacter, shipID: beforeShip.itemID }, beforeShip);
  const normalizedShip = deps.inventory.normalizeInventoryItem(beforeShip);
  assertPilot({ ...beforeCharacter, shipID: beforeShip.itemID }, normalizedShip);
  const unrelated = { characters: unchangedRows(characters, CHARACTER), items: unchangedRows(items, beforeShip.itemID) };
  const receipt: Record<string, any> = { format: FORMAT, characterID: CHARACTER, accountID: ACCOUNT, shipID: beforeShip.itemID,
    createdAt: new Date().toISOString(), status: "backup-saved", viewpoint: view, before: { character: beforeCharacter, ship: beforeShip },
    restoredFields: { character: CHARACTER_FIELDS, ship: SHIP_FIELDS }, unrelatedBefore: unrelated,
    activeShipResolution: { originalShipID: beforeCharacter.shipID, selectedExistingShipID: beforeShip.itemID,
      repairedDanglingPointer: beforeCharacter.shipID !== beforeShip.itemID,
      restorePolicy: "Retain the inventory owner's valid existing capsule pointer; reverse only temporary relocation" },
    inventoryNormalization: { rawBeforePreserved: true, normalizedBefore: normalizedShip,
      policy: "Inventory owner may normalize this one capsule; restore reverses relocation fields and retains its canonical metadata and later condition changes" } };
  saveReceipt(receipt, true);
  try {
    success(deps.inventory.setActiveShipForCharacter(CHARACTER, beforeShip.itemID), "Select existing capsule through inventory owner");
    success(deps.inventory.moveShipToSpace(beforeShip.itemID, SYSTEM, { systemID: SYSTEM, position: view.position, direction: view.direction,
      velocity: { x: 0, y: 0, z: 0 }, mode: "STOP", speedFraction: 0, offlinePersistent: false }), "Move capsule through inventory owner");
    const activeCharacter = success(deps.database.read("characters", "/"), "Read canonical active capsule pointer")[String(CHARACTER)];
    assert.equal(activeCharacter.shipID, beforeShip.itemID);
    success(deps.characters.writeCharacterRecord(CHARACTER, characterAtView(activeCharacter, view)), "Move pilot through character owner");
    const afterCharacters = success(deps.database.read("characters", "/"), "Read relocated characters"), afterItems = success(deps.database.read("items", "/"), "Read relocated inventory");
    assert.equal(unchangedRows(afterCharacters, CHARACTER), unrelated.characters, "Another character changed during setup");
    assert.equal(unchangedRows(afterItems, beforeShip.itemID), unrelated.items, "Another inventory item changed during setup");
    const afterCharacter = afterCharacters[String(CHARACTER)], afterShip = afterItems[String(beforeShip.itemID)];
    assert.equal(afterCharacter.stationID, null); assert.equal(afterCharacter.structureID, null); assert.equal(afterCharacter.worldSpaceID, 0);
    assert.equal(afterCharacter.solarSystemID, SYSTEM); assert.equal(afterShip.locationID, SYSTEM); assert.equal(afterShip.flagID, 0);
    assert.deepEqual(afterShip.spaceState.position, view.position); assert.equal(afterShip.spaceState.systemID, SYSTEM);
    receipt.after = { character: copy(afterCharacter), ship: copy(afterShip) }; receipt.unrelatedAfter = unrelated; receipt.status = "applied";
    success(deps.database.flushAllSync(), "Persist render setup"); saveReceipt(receipt, false);
    return receipt;
  } catch (error) {
    const ship = deps.inventory.updateInventoryItem(beforeShip.itemID, beforeShip);
    const character = deps.characters.writeCharacterRecord(CHARACTER, beforeCharacter);
    const flush = deps.database.flushAllSync();
    receipt.status = "setup-failed"; receipt.error = String(error); receipt.targetRowsRollbackSucceeded = Boolean(ship?.success && character?.success && flush?.success);
    saveReceipt(receipt, false); throw error;
  }
}

function restoreSetup(deps, receipt, saveReceipt) {
  assert.equal(receipt.format, FORMAT); assert.equal(receipt.characterID, CHARACTER); assert.equal(receipt.accountID, ACCOUNT); assert.equal(receipt.status, "applied");
  assertPilot({ ...receipt.before.character, shipID: receipt.shipID }, receipt.before.ship); assert.equal(receipt.shipID, receipt.before.ship.itemID);
  const characters = copy(success(deps.database.read("characters", "/"), "Read characters")), items = copy(success(deps.database.read("items", "/"), "Read inventory"));
  const currentCharacter = characters[String(CHARACTER)], currentShip = items[String(receipt.shipID)]; assertPilot(currentCharacter, currentShip);
  const unrelated = { characters: unchangedRows(characters, CHARACTER), items: unchangedRows(items, receipt.shipID) };
  // Restore only relocation-owned fields; retain any subsequent pilot wallet,
  // skill, inventory condition, or other legitimate runtime changes.
  const restoredShip = patchFields(currentShip, receipt.before.ship, SHIP_FIELDS);
  const restoredCharacter = patchFields(currentCharacter, receipt.before.character, CHARACTER_FIELDS);
  try {
    success(deps.inventory.updateInventoryItem(receipt.shipID, restoredShip), "Restore capsule through inventory owner");
    success(deps.characters.writeCharacterRecord(CHARACTER, restoredCharacter), "Restore pilot through character owner");
    const afterCharacters = success(deps.database.read("characters", "/"), "Read restored characters"), afterItems = success(deps.database.read("items", "/"), "Read restored inventory");
    assert.deepEqual(afterCharacters[String(CHARACTER)], restoredCharacter);
    assert.deepEqual(afterItems[String(receipt.shipID)], restoredShip);
    assert.equal(unchangedRows(afterCharacters, CHARACTER), unrelated.characters); assert.equal(unchangedRows(afterItems, receipt.shipID), unrelated.items);
    success(deps.database.flushAllSync(), "Persist restored locations");
    const updated = { ...receipt, status: "restored", restoredAt: new Date().toISOString(), restoreUnrelatedRowsUnchanged: true,
      restored: { character: copy(restoredCharacter), ship: copy(restoredShip) } };
    saveReceipt(updated, false); return updated;
  } catch (error) {
    const ship = deps.inventory.updateInventoryItem(receipt.shipID, currentShip);
    const character = deps.characters.writeCharacterRecord(CHARACTER, currentCharacter);
    const flush = deps.database.flushAllSync();
    saveReceipt({ ...receipt, status: "applied", lastRestoreAttempt: { at: new Date().toISOString(), error: String(error),
      targetRowsRollbackSucceeded: Boolean(ship?.success && character?.success && flush?.success),
      before: { character: currentCharacter, ship: currentShip } } }, false);
    throw error;
  }
}

function selectRuntime(runtimeRoot, receiptPath) {
  runtimeRoot = path.resolve(runtimeRoot); receiptPath = path.resolve(receiptPath);
  noRedirects(runtimeRoot); noRedirects(receiptPath);
  assert.ok(within(runtimeRoot, path.join(ROOT, "_local/frontier-worlds/3551616-for-3693609/runtimes")), "Only an owned isolated369 runtime under its runtimes directory is allowed");
  assert.ok(within(receiptPath, runtimeRoot) && !within(receiptPath, path.join(runtimeRoot, "gameStore")), "Backup receipt must be inside runtime evidence, outside the store");
  if (fs.existsSync(receiptPath)) assert.equal(fs.statSync(receiptPath).nlink, 1, "Backup receipt is hardlinked");
  const marker = path.join(runtimeRoot, ".evejs-3693609-runtime.json"), binding = read(marker);
  assert.equal(binding.format, "evejs-3693609-runtime-v1"); assert.equal(binding.sourceProfile, PROFILE); assert.equal(binding.targetBuild, 3693609); assert.equal(binding.sourceBuild, 3551616);
  assert.equal(path.resolve(binding.runtimeRoot), runtimeRoot); assert.equal(path.resolve(binding.dataDir), path.join(runtimeRoot, "gameStore/data"));
  noRedirects(binding.worldPath); noRedirects(binding.generatedRoot);
  assert.equal(digest(binding.worldPath), binding.worldSHA256); assert.equal(digest(path.join(binding.generatedRoot, "manifest.json")), binding.generatedManifestSHA256);
  const world = read(binding.worldPath); assert.equal(world.contentRevision, binding.baseRevision);
  return { binding, viewpoint: planView(world), receiptPath, markerSHA256: digest(marker) };
}
function publish(file, value, first) {
  noRedirects(file); fs.mkdirSync(path.dirname(file), { recursive: true });
  if (first) fs.writeFileSync(file, JSON.stringify(value, null, 2) + "\n", { flag: "wx", mode: 0o600 });
  else {
    if (fs.existsSync(file)) assert.equal(fs.statSync(file).nlink, 1);
    const temporary = `${file}.${crypto.randomUUID()}.tmp`;
    try { fs.writeFileSync(temporary, JSON.stringify(value, null, 2) + "\n", { flag: "wx", mode: 0o600 }); fs.renameSync(temporary, file); }
    finally { if (fs.existsSync(temporary)) fs.unlinkSync(temporary); }
  }
}
async function main(argv) {
  const args = {} as Record<string, string>;
  for (let i = 0; i < argv.length; i += 2) {
    const flag = argv[i], value = argv[i + 1];
    if (!["--mode", "--runtime-root", "--receipt"].includes(flag) || !value || value.startsWith("--") || args[flag]) throw new Error("Invalid option: " + flag);
    args[flag] = value;
  }
  const mode = args["--mode"] || "plan"; assert.ok(["plan", "setup", "restore"].includes(mode)); assert.ok(args["--runtime-root"], "Explicit isolated runtime required");
  const runtimeRoot = path.resolve(args["--runtime-root"]), receiptPath = path.resolve(args["--receipt"] || path.join(runtimeRoot, "evidence/render-character-140000001.json"));
  const selected = selectRuntime(runtimeRoot, receiptPath), { binding, viewpoint, markerSHA256 } = selected;
  if (mode === "plan") { console.log(JSON.stringify({ mode, characterID: CHARACTER, accountID: ACCOUNT, capsuleTypeID: CAPSULE, runtimeRoot, receiptPath, viewpoint, worldSHA256: binding.worldSHA256, nativeClientValidated: false }, null, 2)); return; }
  const lease = path.join(runtimeRoot, ".process-lease.json"), leaseValue = { pid: process.pid, purpose: "3693609 render-character maintenance" };
  // The server launcher uses the same exclusive lease. A live or stale server
  // lease must be resolved by its owner, never silently removed by this helper.
  fs.writeFileSync(lease, JSON.stringify(leaseValue) + "\n", { flag: "wx", mode: 0o600 });
  let database = null;
  try {
    if (mode === "setup") assert.ok(!fs.existsSync(receiptPath), "Existing backup receipt must be preserved");
    const environment = require("./runtime-3693609").environment(binding);
    for (const key of Object.keys(process.env)) if (/^EVEJS_/i.test(key)) delete process.env[key];
    Object.assign(process.env, environment);
    database = require("../../server/src/gameStore"); assert.equal(path.resolve(database._sqliteDbPath), path.join(binding.gameStoreRoot, "gamestore.sqlite"));
    const deps = { database, inventory: require("../../server/src/services/inventory/itemStore"), characters: require("../../server/src/services/character/characterState") };
    const save = (receipt, first) => publish(receiptPath, { ...receipt, runtimeRoot, runtimeMarkerSHA256: markerSHA256,
      generatedManifestSHA256: binding.generatedManifestSHA256, worldSHA256: binding.worldSHA256, worldRevision: binding.worldRevision }, first);
    let result;
    if (mode === "setup") result = applySetup(deps, viewpoint, save);
    else {
      const receipt = read(receiptPath); assert.equal(receipt.runtimeRoot, runtimeRoot); assert.equal(receipt.runtimeMarkerSHA256, markerSHA256);
      assert.equal(receipt.worldSHA256, binding.worldSHA256); assert.equal(receipt.generatedManifestSHA256, binding.generatedManifestSHA256);
      result = restoreSetup(deps, receipt, save);
    }
    assert.equal(digest(binding.worldPath), binding.worldSHA256); assert.equal(digest(path.join(binding.generatedRoot, "manifest.json")), binding.generatedManifestSHA256);
    console.log(JSON.stringify({ mode, status: result.status, characterID: CHARACTER, shipID: result.shipID, receiptPath, viewpoint, unrelatedRowsUnchanged: true }));
  } finally {
    if (database) { database.flushAllSync(); await database._shutdownPersistenceWorkerForTests(); database._closeSqliteForTests(); }
    if (fs.existsSync(lease) && JSON.stringify(read(lease)) === JSON.stringify(leaseValue)) fs.unlinkSync(lease);
  }
}
module.exports = { planView, characterAtView, patchFields, applySetup, restoreSetup, selectRuntime, main };
if (require.main === module) main(process.argv.slice(2)).catch(error => { console.error(error.stack || error.message); process.exitCode = 1; });
