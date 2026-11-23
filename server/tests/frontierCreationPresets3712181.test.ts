import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const database = require("../src/gameStore");
const sqliteStore = require("../src/gameStore/sqliteStore");
const inventory = require("../src/services/inventory/itemStore");
const creation = require("../src/services/frontier/creationRuntime");
const { getCreationPart, getCreationTemplate } = require("../src/services/frontier/creationStaticData");
const CreationService = require("../src/services/frontier/creationService");
const { buildDict, buildList, unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");

test("3712181 uses native 3D draft coordinates and saves, previews and restores Reiver presets", () => {
  const ownerID = 140971820;
  const hullTypeID = 97520;
  const hullID = 299971820;
  const systemID = 30000004;
  const template = getCreationTemplate(hullTypeID);
  const seedPlan = creation.buildCreationSeedPlan(template);
  const modules = seedPlan.map((entry, index) => ({ itemID: hullID + index + 1, typeID: entry.typeID }));
  const state = creation.buildSeededCreationState(template, hullID, seedPlan, modules);
  const moduleID = modules[0].itemID;
  const secondModuleID = modules[1].itemID;

  database.ensureTable("items");
  function seed(itemID, typeID, locationID, flagID, data = {}) {
    assert.equal(database.write("items", `/${itemID}`, inventory.buildInventoryItem({
      itemID, typeID, ownerID, locationID, flagID, singleton: 1, ...data,
    })).success, true);
  }
  seed(hullID, hullTypeID, systemID, 0, { customInfo: creation.customInfoWithCreationState({}, state) });
  for (const module of modules) {
    seed(module.itemID, module.typeID, hullID, creation.CREATION_FITTING_FLAG_ID);
  }
  inventory.resetInventoryStoreForTests();

  const notifications: string[] = [];
  const session = { characterID: ownerID, shipid: hullID, sendNotification(name) { notifications.push(name); } };
  const service = new CreationService();
  const snapshot = () => unwrapMarshalValue(service.Handle_get_creation([hullID], session));
  const original = snapshot().interior_placements[moduleID];
  const secondOriginal = snapshot().interior_placements[secondModuleID];
  assert.deepEqual(original, { part_id: 1, position: { x: -4, y: 6, z: 0 }, rotation: { x: 0, y: 0, z: 90 } });

  function draft(...changes) {
    const payload = buildList(changes.map((change) => buildDict(Object.entries(change).map(([key, value]) =>
      [key, key === "position" || key === "rotation" ? buildDict(Object.entries(value)) : value]))));
    return unwrapMarshalValue(service.Handle_commit_management_draft([hullID, payload], session));
  }

  const oldPosition = { op: "move", itemID: moduleID, partID: original.part_id,
    position: original.position, rotation: original.rotation };
  // The stock module's width and height are equal. This X quarter turn and
  // shifted anchor occupy the original cells without using planar reflections.
  const rotated = { ...oldPosition, position: { x: -5, y: 6, z: 0 }, rotation: { x: 90, y: 0, z: 90 } };
  assert.equal(draft({ ...rotated, rotation: { x: 90, z: 90 } })[0].params.reason, "INVALID_3D_PLACEMENT");
  assert.equal(draft({ ...rotated, rotation: { ...rotated.rotation, x: 45 } })[0].params.reason, "UNSUPPORTED_GRID_TRANSFORM");
  assert.equal(draft({ ...rotated, position: { x: -500, y: 6, z: 0 } })[0].params.reason, "CELL_OUTSIDE_PART");
  assert.deepEqual(snapshot().interior_placements[moduleID], original);

  const hardpoint = state.hardpoints.find((entry) => modules.find((module) =>
    module.itemID === entry.interiorItemID)?.typeID === 95303);
  const alternate = getCreationPart(template.parts[1].type_id).hardpoints.weapons[0];
  const [x, y, z] = alternate.position;
  const [rotationX, rotationY, rotationZ, w] = alternate.rotation;
  const place = { op: "place", partID: 1, interiorItemID: hardpoint.interiorItemID,
    hardpointIndex: hardpoint.hardpointIndex, position: { x, y, z },
    rotation: { x: rotationX, y: rotationY, z: rotationZ, w } };
  assert.deepEqual(draft(rotated, place), []);
  const modified = snapshot();
  assert.deepEqual(modified.interior_placements[moduleID].rotation, rotated.rotation);
  assert.deepEqual(modified.interior_placements[moduleID].position, rotated.position);
  const modifiedSocket = modified.hardpoints.find((entry) => entry.interior_item_id === place.interiorItemID);
  assert.deepEqual(modifiedSocket.rotation, place.rotation);
  assert.deepEqual(modifiedSocket.position, place.position);

  const saved = unwrapMarshalValue(service.Handle_save_preset([hullID, "Rolled Reiver", ""], session));
  assert.equal(saved.success, true, JSON.stringify(saved.diagnostics));
  const { presetID } = saved.data;
  const listed = unwrapMarshalValue(service.Handle_list_presets([], { ...session }));
  assert.deepEqual(listed.find((entry) => entry.presetID === presetID).summary, {
    interiorModuleCount: 17, exteriorModuleCount: 6, moduleCount: 23, cellCount: 250,
    schemaCompatible: true, sdeCompatible: true,
  });

  // Give the lower-ID module the other saved module's exact placement. The
  // earlier unmatched descriptor must not take it from that exact match.
  const firstAtSecond = { ...oldPosition, position: secondOriginal.position, rotation: secondOriginal.rotation };
  const secondAtFirst = { ...oldPosition, itemID: secondModuleID };
  const engineID = modules.find((module) => module.typeID === 95320).itemID;
  const [firstBooster, secondBooster] = snapshot().hardpoints.filter((entry) => entry.interior_item_id === engineID);
  const relocate = (slot, newLocator) => ({ op: "place", interiorItemID: slot.interior_item_id,
    hardpointIndex: slot.hardpoint_index, partID: newLocator.part_id, position: newLocator.position, rotation: newLocator.rotation });
  assert.deepEqual(draft(firstAtSecond, secondAtFirst, relocate(firstBooster, secondBooster), relocate(secondBooster, firstBooster)), []);
  assert.deepEqual(snapshot().interior_placements[secondModuleID], original);
  const preview = unwrapMarshalValue(service.Handle_preview_preset([hullID, presetID], session));
  assert.equal(preview.success, true, JSON.stringify(preview.diagnostics));
  assert.deepEqual(preview.data.additions, []);
  assert.deepEqual(preview.data.removals, []);
  const changes = preview.data.moduleChanges;
  assert.deepEqual(changes.filter((entry) => entry.kind === "interior").map((entry) =>
    [entry.action, entry.itemID, entry.fields]), [
    ["modified", secondModuleID, ["position", "rotation"]],
    ["modified", engineID, ["hardpoints"]],
  ]);
  const boosted = changes.filter((entry) => entry.kind === "exterior");
  assert.deepEqual(boosted.map((entry) => [entry.action, entry.itemID, entry.fields.includes("position")]), [
    ["modified", firstBooster.attached_item_id, true],
    ["modified", secondBooster.attached_item_id, true],
  ]);
  assert.deepEqual(unwrapMarshalValue(boosted[0].after.position), firstBooster.position);
  assert.equal(boosted[0].after.providerItemID, engineID);
  const apply = () => unwrapMarshalValue(service.Handle_apply_preset([hullID, presetID, preview.data.previewToken], session));
  assert.equal(apply().success, true);
  assert.equal(apply().success, false, "preview token is single-use");
  assert.deepEqual(snapshot().interior_placements[moduleID], secondOriginal);
  assert.deepEqual(snapshot().interior_placements[secondModuleID], modified.interior_placements[moduleID]);
  assert.equal(notifications.filter((event) => event === "OnCreationChanged").length, 3);
  const unchanged = unwrapMarshalValue(service.Handle_preview_preset([hullID, presetID], session));
  assert.deepEqual(unchanged.data.moduleChanges, []);

  const cargoFlag = inventory.ITEM_FLAGS.CARGO_HOLD;
  const spareReceiverID = hullID + 100;
  seed(spareReceiverID, 95303, hullID, cargoFlag);
  inventory.resetInventoryStoreForTests();
  const spareSocket = getCreationPart(template.parts[1].type_id).hardpoints.weapons[1];
  const [socketX, socketY, socketZ] = spareSocket.position;
  const [socketRX, socketRY, socketRZ, socketRW] = spareSocket.rotation;
  const add = { op: "add", itemID: spareReceiverID, typeID: 95303, partID: 2,
    position: { x: -2, y: 6, z: 0 }, rotation: { x: 0, y: 0, z: 0 },
    sourceLocationID: hullID, sourceFlagID: cargoFlag };
  const placeSpare = { ...place, interiorItemID: spareReceiverID,
    position: { x: socketX, y: socketY, z: socketZ },
    rotation: { x: socketRX, y: socketRY, z: socketRZ, w: socketRW } };
  assert.equal(draft(add, { ...placeSpare, rotation: { x: socketRX, y: socketRY, z: socketRZ } })[0]
    .params.reason, "INVALID_3D_PLACEMENT");
  assert.equal(inventory.findItemById(spareReceiverID).flagID, cargoFlag);
  assert.deepEqual(draft(add, placeSpare), []);
  assert.deepEqual(snapshot().interior_placements[spareReceiverID], {
    part_id: add.partID, position: add.position, rotation: add.rotation,
  });
  assert.deepEqual(draft({ op: "detach", attachedItemID: firstBooster.attached_item_id,
    destLocationID: hullID, destFlagID: cargoFlag }), []);
  const alteredInventory = unwrapMarshalValue(service.Handle_preview_preset([hullID, presetID], session));
  assert.equal(alteredInventory.success, true, JSON.stringify(alteredInventory.diagnostics));
  assert.deepEqual(alteredInventory.data.moduleChanges.map((entry) => [entry.action, entry.kind, entry.itemID, entry.sourceItemID]), [
    ["added", "exterior", firstBooster.attached_item_id, firstBooster.attached_item_id],
    ["removed", "interior", spareReceiverID, null],
  ]);
  assert.equal(inventory.updateInventoryItem(firstBooster.attached_item_id, (item) => ({
    ...item, singleton: 0, stacksize: 2, quantity: 2,
  })).success, true);
  const plannedSplit = unwrapMarshalValue(service.Handle_preview_preset([hullID, presetID], session));
  const addedUnit = plannedSplit.data.moduleChanges.find((entry) => entry.action === "added");
  assert.deepEqual([addedUnit.itemID, addedUnit.sourceItemID], [null, firstBooster.attached_item_id]);

  const oneEmptySlot = unwrapMarshalValue(service.Handle_save_preset([hullID, "One empty slot", ""], session));
  assert.equal(oneEmptySlot.success, true, JSON.stringify(oneEmptySlot.diagnostics));
  assert.deepEqual(draft({ op: "move_attach", attachedItemID: secondBooster.attached_item_id,
    interiorItemID: engineID, hardpointIndex: firstBooster.hardpoint_index }), []);
  const movedSlot = unwrapMarshalValue(service.Handle_preview_preset([hullID, oneEmptySlot.data.presetID], session));
  assert.equal(movedSlot.success, true, JSON.stringify(movedSlot.diagnostics));
  assert.equal(movedSlot.data.moduleChanges.length, 1);
  const changedSlot = movedSlot.data.moduleChanges[0];
  assert.deepEqual([changedSlot.action, changedSlot.itemID], ["modified", secondBooster.attached_item_id]);
  assert.deepEqual(changedSlot.fields, ["position", "slot"]);
  assert.equal(changedSlot.before.hardpointIndex, firstBooster.hardpoint_index);
  assert.equal(changedSlot.after.hardpointIndex, secondBooster.hardpoint_index);

  assert.equal(database.flushTablesSync(["creationPresets"]).success, true);
  const persisted = sqliteStore.loadTableObject("creationPresets").owners[String(ownerID)].presets[presetID];
  assert.deepEqual(persisted.composition, saved.data.composition);
});
