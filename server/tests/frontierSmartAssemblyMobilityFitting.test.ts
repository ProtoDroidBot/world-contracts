import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const db = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const CreationService = require("../src/services/frontier/creationService");
const fitting = require("../src/services/frontier/smartAssemblyFittingRuntime");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");

test("Field Storage fits and restores a real mobility installation alongside its original printer", async t => {
  const ownerID = 140875661;
  const systemID = 30000004;
  const shipID = 299875660;
  const assemblyID = shipID + 1;
  const printerID = shipID + 2;
  const generatorID = shipID + 3;
  const engineID = shipID + 4;
  const fuelBayID = shipID + 5;
  const thrusterID = shipID + 6;
  const remoteThrusterID = shipID + 7;
  const CARGO = inventory.ITEM_FLAGS.CARGO_HOLD;
  const FITTING = inventory.ITEM_FLAGS.CREATION_FITTING;
  const pose = { x: 200, y: 0, z: 0 };
  const transform = { position: pose, systemID, mode: "STOP" };
  const rotation = { x: 0, y: 0, z: 0 };
  db.ensureTable("items");
  db.ensureTable("characters");
  assert.equal(db.write("characters", "/" + ownerID, { characterID: ownerID, accountId: ownerID, shipID }).success, true);
  function seed(itemID, typeID, locationID, flagID, extra = {}) {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID, locationID, flagID, singleton: 1, ...extra });
    assert.equal(db.write("items", "/" + itemID, item).success, true);
  }
  seed(shipID, 81611, systemID, 0, { spaceState: { systemID, position: { x: 0, y: 0, z: 0 } } });
  seed(assemblyID, 87566, systemID, 0, { spaceState: transform, customInfo: JSON.stringify({
    evejsFrontierConstruction: { assemblyStatus: 1, assemblyTypeID: 87566, ownerID, solarSystemID: systemID },
  }) });
  seed(printerID, 95302, shipID, CARGO);
  seed(generatorID, 95318, shipID, CARGO);
  seed(engineID, 95320, shipID, CARGO);
  seed(fuelBayID, 95324, shipID, CARGO);
  seed(thrusterID, 95326, shipID, CARGO, { singleton: 0, quantity: 2 });
  seed(remoteThrusterID, 95326, shipID + 50, CARGO);
  db.flushAllSync();
  inventory.resetInventoryStoreForTests();

  const session = { characterID: ownerID, shipid: shipID, solarsystemid2: systemID, _space: { systemID, shipID } };
  t.mock.method(space, "getEntity", (_session, id) => id === shipID
    ? { itemID: shipID, kind: "ship", systemID, position: { x: 0, y: 0, z: 0 } }
    : id === assemblyID ? { itemID: id, kind: "deployable", systemID, position: pose } : null);
  t.mock.method(space, "getSceneForSession", () => ({ getCommandTimeEntitySurfaceDistance: () => 200 }));
  const service = new CreationService();
  const call = async (method, args) => unwrapMarshalValue(await service["Handle_" + method](args, session));
  const snapshot = () => call("get_creation", [assemblyID]);
  const submit = (revision, changes) => call("commit_management_draft", [assemblyID, changes, revision, 0]);
  const reason = diagnostics => diagnostics[0]?.params.reason;
  const getAssembly = () => inventory.findItemById(assemblyID);
  const anchoredPose = getAssembly().spaceState;
  const add = (itemID, typeID, x, y, z, ry = 0) => ({ op: "add", itemID, typeID, partID: 0,
    position: { x, y, z }, rotation: { ...rotation, y: ry } });
  const attach = (itemID = thrusterID, hardpointIndex = 2) => ({
    op: "attach", interiorItemID: engineID, hardpointIndex, attachedItemID: itemID, typeID: 95326,
  });
  assert.equal(fitting.supportsSmartAssemblyMobilityFitting(87566), true);
  assert.equal(fitting.supportsSmartAssemblyMobilityFitting(87160), false);
  assert.deepEqual(fitting.readSmartAssemblyMobilityFittedItems(getAssembly()), {
    generator: null, engine: null, fuelBay: null, thrusters: [],
  });

  assert.deepEqual(await submit(0, [add(printerID, 95302, 0, 0, 0)]), []);
  const unextended = await call("save_assembly_preset", [assemblyID, "Original storage layout"]);
  assert.equal(unextended.success, true);
  assert.deepEqual(unextended.data.composition.hardpoints, []);
  const components = [
    add(generatorID, 95318, 0, -1, -4),
    add(engineID, 95320, 1, -3, 5, 90),
    add(fuelBayID, 95324, 1, 0, 4),
  ];
  assert.equal(reason(await submit(1, [...components, attach(remoteThrusterID)])), "ASSEMBLY_MODULE_SOURCE_INVALID");
  assert.equal(inventory.findItemById(engineID).locationID, shipID);
  assert.equal((await snapshot()).revision, 1);
  assert.equal(reason(await submit(1, [...components, attach(thrusterID, 6)])), "ASSEMBLY_BOOSTER_SLOT_UNAVAILABLE");
  assert.deepEqual(await submit(1, [...components, attach()]), []);

  const fitted = await snapshot();
  assert.equal(fitted.revision, 2);
  assert.equal(fitted.hardpoints.length, 6);
  assert.equal(fitted.hardpoints.find(point => point.hardpoint_index === 2).attached_item_id, thrusterID);
  assert.equal(fitted.interior_placements[thrusterID], undefined);
  assert.deepEqual(fitted.interior_placements[printerID].position, { x: 0, y: 0, z: 0 });
  assert.equal(fitted.onboard_cargo.flag_id, 0);
  assert.equal(inventory.findItemById(thrusterID).flagID, FITTING);
  assert.equal(inventory.findItemById(thrusterID).stacksize, 1);
  const read = fitting.readSmartAssemblyMobilityFittedItems(getAssembly());
  assert.deepEqual([read.generator.itemID, read.engine.itemID, read.fuelBay.itemID,
    ...read.thrusters.map(row => row.itemID)], [generatorID, engineID, fuelBayID, thrusterID]);
  assert.equal(reason(await submit(2, [{ op: "remove", itemID: engineID }])), "ASSEMBLY_BOOSTER_DETACH_REQUIRED");
  assert.equal(reason(await submit(2, [{ op: "remove", itemID: thrusterID }])), "ASSEMBLY_BOOSTER_DETACH_REQUIRED");

  const full = await call("save_assembly_preset", [assemblyID, "Mobility layout"]);
  assert.equal(full.success, true);
  assert.equal(full.data.summary.moduleCount, 5);
  assert.equal(full.data.composition.hardpoints[2].attachedExteriorTypeID, 95326);
  const alternate = { op: "move_attach", attachedItemID: thrusterID, interiorItemID: engineID, hardpointIndex: 1 };
  assert.deepEqual(await submit(2, [alternate]), []);
  const apply = async (presetID: string) => {
    const preview = await call("preview_assembly_preset", [assemblyID, presetID]);
    assert.equal(preview.success, true, JSON.stringify(preview.diagnostics));
    const result = await call("apply_assembly_preset", [assemblyID, presetID, preview.data.previewToken]);
    assert.equal(result.success, true, JSON.stringify(result.diagnostics));
  };
  await apply(full.data.presetID);
  assert.equal((await snapshot()).hardpoints[2].attached_item_id, thrusterID);

  assert.equal(inventory.updateInventoryItem(assemblyID, item => ({
    ...item, conditionState: { ...item.conditionState, fuelCharge: 2, fuelTypeID: 78539,
      fuelQueue: [{ fuelTypeID: 78539, quantity: 2 }] },
  })).success, true);
  assert.equal(reason(await submit(4, [{ op: "remove", itemID: fuelBayID }])), "ASSEMBLY_MOBILITY_FUEL_LOADED");
  const occupied = await call("preview_assembly_preset", [assemblyID, unextended.data.presetID]);
  assert.equal(occupied.diagnostics[0].params.reason, "ASSEMBLY_MOBILITY_FUEL_LOADED");
  assert.equal(inventory.updateInventoryItem(assemblyID, item => ({
    ...item, conditionState: { ...item.conditionState, fuelCharge: 0, fuelTypeID: 0, fuelQueue: [] },
  })).success, true);
  await apply(unextended.data.presetID);
  assert.deepEqual(Object.keys((await snapshot()).modules), [String(printerID)]);
  assert.deepEqual((await snapshot()).hardpoints, []);
  assert.deepEqual(inventory.listContainerItems(ownerID, shipID, CARGO).filter(row => row.typeID === 95326)
    .reduce((sum, row) => sum + row.stacksize, 0), 2);
  await apply(full.data.presetID);

  db.flushAllSync();
  inventory.resetInventoryStoreForTests();
  const reopened = await snapshot();
  assert.equal(reopened.revision, 6);
  assert.equal(reopened.hardpoints.length, 6);
  assert.equal(inventory.findItemById(reopened.hardpoints[2].attached_item_id).typeID, 95326);
  assert.equal(fitting.readSmartAssemblyMobilityFittedItems(getAssembly()).thrusters.length, 1);
  assert.deepEqual(getAssembly().spaceState, anchoredPose);
  assert.equal(session.shipid, shipID);
});
