const test = require("node:test");
const assert = require("node:assert/strict");
const { planView, applySetup, restoreSetup } = require("../FrontierWorld/render-character-3693609");
const clone = value => JSON.parse(JSON.stringify(value));

function fixture() {
  const world = { targetBuild: 3693609, source: { build: 3551616, profile: "3551616-fsd-for-3693609-v1" }, systems: [
    { id: 30000004, name: "Authored system", constellationId: 20000004, regionId: 10000004,
      sun: { position: { x: 0, y: 0, z: 0 }, radiusM: 1000000 }, companionSuns: [],
      planets: [{ id: 40000001, name: "Authored planet", typeId: 2016, radiusM: 1000000,
        position: { x: 100000000, y: 20.125, z: 0 }, moons: [] }] }] };
  const characters = { 140000001: { accountId: 1, characterName: "Test Pilot", shipID: 1001, stationID: 64000001,
    structureID: null, worldSpaceID: 0, solarSystemID: 30000004, constellationID: 20000004, regionID: 10000004, balance: 123 },
    140000002: { accountId: 2, characterName: "Other pilot", balance: 456 } };
  const items = { 1001: { itemID: 1001, ownerID: 140000001, categoryID: 6, typeID: 670, locationID: 64000001, flagID: 4, spaceState: null, conditionState: { damage: 0 } },
    1002: { itemID: 1002, ownerID: 140000002, locationID: 64000001 } };
  const receipts = [];
  const deps = { database: { read: table => ({ success: true, data: clone(table === "characters" ? characters : items) }), flushAllSync: () => ({ success: true }) },
    characters: { writeCharacterRecord(id, row) { characters[id] = clone(row); return { success: true, data: clone(row) }; } },
    inventory: { normalizeInventoryItem: clone,
      setActiveShipForCharacter(id, shipID) { characters[id].shipID = shipID; return { success: true, data: clone(items[shipID]) }; },
      moveShipToSpace(id, systemID, state) { items[id] = { ...items[id], locationID: systemID, flagID: 0, spaceState: clone(state) }; return { success: true, data: clone(items[id]) }; },
      updateInventoryItem(id, row) { items[id] = clone(row); return { success: true, data: clone(row) }; } } };
  return { world, characters, items, deps, receipts, save: row => receipts.push(clone(row)) };
}

test("render viewpoint uses the authored donor planet and remains outside its surface", () => {
  const f = fixture(), view = planView(f.world), planet = f.world.systems[0].planets[0];
  assert.equal(view.systemID, 30000004); assert.equal(view.planetID, planet.id); assert.equal(view.planetName, planet.name);
  assert.deepEqual(view.authoredPlanetPosition, planet.position);
  assert.ok(view.surfaceClearanceM > planet.radiusM * 3.99);
  assert.ok(view.position.x < planet.position.x, "The capsule is placed on the sunlit side");
  assert.ok(view.direction.x > 0, "The capsule points toward the source planet");
  assert.throws(() => planView({ ...f.world, targetBuild: 3640684 }));
});

test("setup changes only one existing capsule and its authorized pilot; restore preserves unrelated later changes", () => {
  const f = fixture(), before = { characters: clone(f.characters), items: clone(f.items) };
  const receipt = applySetup(f.deps, planView(f.world), f.save);
  assert.equal(f.receipts[0].status, "backup-saved"); assert.equal(receipt.status, "applied");
  assert.equal(f.characters[140000001].stationID, null); assert.equal(f.items[1001].locationID, 30000004); assert.equal(f.items[1001].flagID, 0);
  assert.deepEqual(f.characters[140000002], before.characters[140000002]); assert.deepEqual(f.items[1002], before.items[1002]);
  f.characters[140000001].balance = 789; f.items[1001].conditionState.damage = .25;
  const restored = restoreSetup(f.deps, receipt, f.save);
  assert.equal(restored.status, "restored"); assert.equal(f.characters[140000001].stationID, 64000001);
  assert.equal(f.items[1001].flagID, 4); assert.equal(f.items[1001].spaceState, null);
  assert.equal(f.characters[140000001].balance, 789); assert.equal(f.items[1001].conditionState.damage, .25);
  assert.deepEqual(f.characters[140000002], before.characters[140000002]); assert.deepEqual(f.items[1002], before.items[1002]);
});

test("setup rejects another account, a substituted hull, and mutation of another row", () => {
  for (const mutate of [f => { f.characters[140000001].accountId = 2; }, f => { f.items[1001].typeID = 606; }]) {
    const f = fixture(); mutate(f); assert.throws(() => applySetup(f.deps, planView(f.world), f.save)); assert.equal(f.receipts.length, 0);
  }
  const f = fixture(), original = clone(f.items[1001]);
  const originalMove = f.deps.inventory.moveShipToSpace;
  f.deps.inventory.moveShipToSpace = (...args) => { f.items[1002].locationID = 999; return originalMove(...args); };
  assert.throws(() => applySetup(f.deps, planView(f.world), f.save), /Another inventory item/);
  assert.deepEqual(f.items[1001], original);
  assert.equal(f.receipts.at(-1).status, "setup-failed");
});

test("a failed restore rolls its one capsule/pilot back and retains a retryable backup receipt", () => {
  const f = fixture(), receipt = applySetup(f.deps, planView(f.world), f.save);
  const before = { character: clone(f.characters[140000001]), ship: clone(f.items[1001]) };
  const write = f.deps.characters.writeCharacterRecord; let failed = false;
  f.deps.characters.writeCharacterRecord = (...args) => {
    if (!failed) { failed = true; return { success: false, errorMsg: "Injected restore failure", data: null }; }
    return write(...args);
  };
  assert.throws(() => restoreSetup(f.deps, receipt, f.save), /Injected restore failure/);
  assert.deepEqual(f.characters[140000001], before.character); assert.deepEqual(f.items[1001], before.ship);
  const retry = f.receipts.at(-1);
  assert.equal(retry.status, "applied"); assert.equal(retry.lastRestoreAttempt.targetRowsRollbackSucceeded, true);
  assert.equal(restoreSetup(f.deps, retry, f.save).status, "restored");
});

test("a dangling seed pointer resolves only the one existing owned capsule and restore retains the valid pointer", () => {
  const f = fixture(); f.characters[140000001].shipID = 999999;
  const receipt = applySetup(f.deps, planView(f.world), f.save);
  assert.equal(receipt.activeShipResolution.repairedDanglingPointer, true);
  assert.equal(receipt.before.character.shipID, 999999); assert.equal(f.characters[140000001].shipID, 1001);
  restoreSetup(f.deps, receipt, f.save);
  assert.equal(f.characters[140000001].shipID, 1001); assert.equal(f.characters[140000001].stationID, 64000001);
  const ambiguous = fixture(); ambiguous.characters[140000001].shipID = 999999;
  ambiguous.items[1003] = { ...ambiguous.items[1001], itemID: 1003 };
  assert.throws(() => applySetup(ambiguous.deps, planView(ambiguous.world), ambiguous.save), /exactly one existing owned capsule/);
  assert.equal(ambiguous.receipts.length, 0);
});
