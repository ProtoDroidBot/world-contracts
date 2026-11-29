import assert = require("node:assert/strict");
import test = require("node:test");

const config = require("../src/config");
const database = require("../src/gameStore");
const { createTableRepository } = require("../src/gameStore/tableRepository");
const catalog = require("../src/services/frontier/data/chemistry3712181.json");
const inventory = require("../src/services/inventory/itemStore");
const registry = require("../src/services/inventory/itemTypeRegistry");
const InvBroker = require("../src/services/inventory/invBrokerService");
const { emitItemsChangedBatchForSession } = require("../src/services/character/characterState");

test("invbroker serves owned 3712181 material details and refreshes quantity after a partial singleton debit", t => {
  const before = { clientBuild: config.clientBuild, clientCompatibilityProfile: config.clientCompatibilityProfile };
  Object.assign(config, { clientBuild: 3712181, clientCompatibilityProfile: "frontier" });
  const actor = 140971219, locationID = 60000004, flagID = 4;
  const material = 299971231, legacy = material + 1, foreign = material + 2, vanilla = material + 3;
  const plainStacks = [[89978, 3], [89979, 5], [95829, 30], [95834, 31], [99016, 7], [99013, 10], [88782, 2],
    ...Array.from({ length: 10 }, (_, index) => [89980 + index, 1])]
    .map(([typeID, quantity], index) => ({ itemID: material + 4 + index, typeID, singleton: 0, quantity, stacksize: quantity }));
  const singletonStack = material + 4 + plainStacks.length;
  const stock = createTableRepository("service:inventory", { strict: true });
  const people = createTableRepository("service:character", { strict: true });
  people.ensureTable("characters");
  stock.ensureTable("items");
  const properties = catalog.defaultProperties[96713];
  registry._setEntriesForTests(catalog.types);
  t.after(() => {
    for (const id of [material, legacy, foreign, vanilla, ...plainStacks.map(item => item.itemID), singletonStack]) stock.remove("items", "/" + id);
    people.remove("characters", "/" + actor);
    inventory.resetInventoryStoreForTests();
    registry._setEntriesForTests(null);
    Object.assign(config, before);
  });
  people.write("characters", "/" + actor, { characterID: actor, accountId: 971219, stationID: locationID });
  for (const item of [
    { itemID: material, typeID: 96713, singleton: 1, chemistryVariant: { quantity: 4.25, properties } },
    { itemID: legacy, typeID: 96713, singleton: 0, quantity: 8, stacksize: 8 },
    { itemID: foreign, typeID: 96713, ownerID: actor + 1 },
    { itemID: vanilla, typeID: 34 },
    ...plainStacks,
    { itemID: singletonStack, typeID: 89978, singleton: 1 },
  ]) {
    stock.write("items", "/" + item.itemID, inventory.buildInventoryItem({ ownerID: actor, locationID, flagID, ...item }));
  }
  database.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const broker = new InvBroker(), events = [];
  const session = { charid: actor, sendNotification: (...args) => events.push(args) };
  const details = request => new Map<number, any>(broker.Handle_GetVariantDetails([request], session).entries);
  const first = details({ type: "list", items: [material, legacy, foreign, vanilla, material, 1, String(material)] });
  assert.deepEqual([...first.keys()], [material, legacy]);
  const previously = Object.fromEntries(first.get(material).entries);
  const fallback = Object.fromEntries(first.get(legacy).entries);
  assert.equal(previously.type_id, 96713);
  assert.ok(previously.variant_id > 0n);
  assert.equal(previously.quantity_kind, "continuous");
  assert.deepEqual(previously.quantity, { type: "real", value: 4.25 });
  assert.deepEqual(fallback.quantity, { type: "real", value: 8 });
  assert.equal(fallback.variant_id, previously.variant_id);
  assert.deepEqual(previously.properties.entries, Object.entries(properties).map(([key, value]) => [Number(key), { type: "real", value }]));
  assert.equal(details(Array(1001).fill(material)).size, 0);
  assert.deepEqual(broker.Handle_GetVariantDetails([[material]], {}).entries, []);
  const plainIDs = plainStacks.map(item => item.itemID);
  const plainDetails = details([...plainIDs, singletonStack]);
  assert.deepEqual([...plainDetails.keys()], plainIDs);
  for (const { itemID, typeID, quantity } of plainStacks) {
    const row = Object.fromEntries(plainDetails.get(itemID).entries);
    assert.equal(row.type_id, typeID);
    assert.equal(row.quantity_kind, "discrete");
    assert.equal(row.quantity, quantity);
    assert.deepEqual(row.properties.entries, []);
  }

  const debit = inventory.applyInventoryTransactionWithAtomicRows({ characterID: actor, sourceLocationIDs: [locationID],
    sourceFlagIDs: [flagID], consumptions: [{ itemID: material, typeID: 96713, quantity: 1.125,
      chemistryDebit: { availableQuantity: 4.25, properties } }] });
  assert.equal(debit.success, true, debit.errorMsg);
  assert.equal(emitItemsChangedBatchForSession(session, debit.data.changes), true);
  assert.equal(events.length, 1);
  assert.deepEqual(events[0].slice(0, 2), ["OnItemsChanged", "charid"]);
  // Stillness marks the material details stale on each row even with zero
  // changed inventory columns. The singleton itself still occupies one row.
  const [rows, changes] = events[0][2];
  assert.equal(rows.items[0].fields.itemID, material);
  assert.deepEqual(changes.entries, []);
  const refreshed = Object.fromEntries(details([material]).get(material).entries);
  assert.equal(refreshed.variant_id, previously.variant_id);
  assert.deepEqual(refreshed.quantity, { type: "real", value: 3.125 });
  config.clientBuild = 3693609;
  assert.equal(broker.Handle_GetVariantDetails([[material]], session), null);
});
