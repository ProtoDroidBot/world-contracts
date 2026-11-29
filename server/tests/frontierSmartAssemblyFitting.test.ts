import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const db = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const CreationService = require("../src/services/frontier/creationService");
const { CREATION_FITTING_FLAG_ID } = require("../src/services/frontier/creationRuntime");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");

test("assembly drafts atomically move real modules while preserving the anchored root", async t => {
  const ownerID = 140971821, systemID = 30000004, shipID = 299971821;
  const assemblyID = shipID + 1, stackID = shipID + 2, remoteID = shipID + 3;
  const CARGO = inventory.ITEM_FLAGS.CARGO_HOLD;
  const rotation = { x: 0, y: 0, z: 0 };
  const transform = { position: { x: 250, y: 50, z: -10 }, systemID, mode: "STOP" };
  const info = { evejsFrontierConstruction: { assemblyStatus: 1, assemblyTypeID: 87119, ownerID, solarSystemID: systemID },
    unrelated: { value: "keep" } };
  db.ensureTable("items");
  db.ensureTable("characters");
  assert.equal(db.write("characters", `/${ownerID}`, { characterID: ownerID, accountId: ownerID, shipID }).success, true);
  const seed = (itemID, typeID, locationID, flagID, extra = {}) => {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID, singleton: 1, ...extra });
    assert.equal(db.write("items", `/${itemID}`, item).success, true);
  };
  seed(shipID, 97520, systemID, 0, { spaceState: { systemID, position: { x: 0, y: 0, z: 0 } } });
  seed(assemblyID, 87119, systemID, 0, { spaceState: transform, dunRotation: { x: 0, y: 0.5, z: 0 },
    customInfo: JSON.stringify(info) });
  seed(stackID, 95302, shipID, CARGO, { singleton: 0, quantity: 2 });
  seed(remoteID, 95302, shipID + 50, CARGO);
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const service = new CreationService();
  const notices = [];
  const session = { characterID: ownerID, solarsystemid2: systemID, shipid: shipID, _space: { shipID, systemID },
    sendNotification(name, target, args) { notices.push({ name, target, args }); } };
  const shipEntity = { itemID: shipID, kind: "ship", systemID, position: { x: 0, y: 0, z: 0 } };
  const assemblyEntity = { itemID: assemblyID, kind: "deployable", systemID, position: { ...transform.position } };
  t.mock.method(space, "getEntity", (_s, id) => id === assemblyID ? assemblyEntity : id === shipID ? shipEntity : null);
  t.mock.method(space, "getSceneForSession", () => ({
    getCommandTimeEntitySurfaceDistance: (left, right) => Math.abs(left.position.x - right.position.x),
  }));
  const snapshot = () => unwrapMarshalValue(service.Handle_get_creation([assemblyID], session));
  const draft = async (revision, changes, actor = session) => unwrapMarshalValue(
    await service.Handle_commit_management_draft([assemblyID, changes, revision], actor));
  const primaryReason = diagnostics => diagnostics[0]?.params.reason;
  const insert = (id = stackID, x = -3) => ({ op: "add", itemID: id, typeID: 95302,
    partID: 0, position: { x, y: 0, z: 0 }, rotation });
  const current = () => inventory.findItemById(assemblyID);
  const base = current();
  assert.equal(snapshot().revision, 0);
  assert.equal(snapshot().onboard_cargo, null);
  const rootPart = snapshot().part_definitions[28050];
  assert.deepEqual(rootPart.cell_origin, [0, 18, 8]);
  assert.equal(rootPart.preview_model.graphic_id, 28050);
  assert.equal(rootPart.cells.length, 54);
  assert.equal(JSON.parse(current().customInfo).evejsFrontierAssemblyFitting, undefined);

  assert.equal(primaryReason(await draft(0, [insert()], { ...session, characterID: ownerID + 1 })), "ASSEMBLY_ACCESS_DENIED");
  assemblyEntity.position.x = 5001;
  assert.equal(primaryReason(await draft(0, [insert()])), "ASSEMBLY_OUT_OF_RANGE");
  assemblyEntity.position.x = 250;
  assert.equal(primaryReason(await draft(0, [insert(remoteID)])), "ASSEMBLY_MODULE_SOURCE_INVALID");
  assert.equal(primaryReason(await draft(0, [insert(stackID, 2)])), "CELL_OUTSIDE_PART");
  assert.equal(inventory.findItemById(stackID).stacksize, 2);

  const setConstruction = (overrides: Record<string, any>) => inventory.updateInventoryItem(assemblyID, item => ({
    ...item, customInfo: JSON.stringify({ ...JSON.parse(item.customInfo),
      evejsFrontierConstruction: { ...info.evejsFrontierConstruction, ...overrides } }),
  }));
  setConstruction({ assemblyStatus: 2 });
  assert.equal(primaryReason(await draft(0, [insert()])), "ASSEMBLY_NOT_OFFLINE");
  setConstruction({ activationCompleteAtMs: Date.now() + 1000 });
  assert.equal(primaryReason(await draft(0, [insert()])), "ASSEMBLY_ACTIVATING");
  setConstruction({});
  assert.deepEqual(await draft(0, [insert()]), []);
  const fitted = inventory.listContainerItems(ownerID, assemblyID, CREATION_FITTING_FLAG_ID)[0];
  assert.deepEqual([fitted.itemID, fitted.singleton, fitted.stacksize, fitted.moduleState.online], [stackID, 1, 1, false]);
  assert.equal(inventory.listContainerItems(ownerID, shipID, CARGO).find(item => item.typeID === 95302).stacksize, 1);
  assert.equal(snapshot().revision, 1);
  assert.equal(snapshot().interior_placements[fitted.itemID].part_id, 0);
  assert.equal(inventory.moveItemToLocation(fitted.itemID, shipID, CARGO).errorMsg, "ASSEMBLY_FITTING_RESERVED");
  assert.equal(inventory.removeInventoryItem(fitted.itemID, { removeContents: true }).errorMsg, "ASSEMBLY_FITTING_RESERVED");

  const move = { op: "move", itemID: fitted.itemID, partID: 0, position: { x: 0, y: 0, z: 0 }, rotation };
  assert.equal(primaryReason(await draft(0, [move])), "ASSEMBLY_LAYOUT_STALE");
  const outcomes = await Promise.all([draft(1, [move]), draft(1, [move])]);
  assert.equal(outcomes.filter(diagnostics => diagnostics.length === 0).length, 1);
  assert.equal(outcomes.map(primaryReason).find(Boolean), "ASSEMBLY_LAYOUT_STALE");
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();
  assert.equal(snapshot().revision, 2);
  assert.deepEqual(snapshot().interior_placements[fitted.itemID].position, move.position);
  assert.deepEqual(current().spaceState, base.spaceState);
  assert.deepEqual(current().dunRotation, base.dunRotation);
  assert.equal(current().locationID, base.locationID);
  assert.deepEqual(JSON.parse(current().customInfo).evejsFrontierConstruction, info.evejsFrontierConstruction);
  assert.deepEqual(JSON.parse(current().customInfo).unrelated, info.unrelated);
  assert.equal(session.shipid, shipID);

  assert.deepEqual(await draft(2, [{ op: "remove", itemID: fitted.itemID, destLocationID: shipID + 50 }]), []);
  assert.equal(snapshot().revision, 3);
  assert.deepEqual(snapshot().modules, {});
  assert.equal(inventory.findItemById(fitted.itemID).locationID, shipID);
  assert.equal(inventory.findItemById(fitted.itemID).flagID, CARGO);
  assert.equal(notices.filter(({ name }) => name === "OnSmartAssemblyFittingChanged").length, 3);
  assert.equal(notices.filter(({ name }) => name === "OnCreationChanged").length, 0);

  assert.deepEqual(await draft(3, [insert(fitted.itemID)]), []);
  assert.equal(inventory.removeInventoryItem(assemblyID).errorMsg, "ASSEMBLY_FITTING_RESERVED");
  assert.equal(inventory.removeInventoryItem(fitted.itemID, { destroyAssemblyContents: true }).errorMsg,
    "ASSEMBLY_FITTING_RESERVED");
  assert.equal(inventory.removeInventoryItem(assemblyID, { destroyAssemblyContents: true }).success, true);
  assert.equal(inventory.findItemById(assemblyID), null);
  assert.equal(inventory.findItemById(fitted.itemID), null);
});
