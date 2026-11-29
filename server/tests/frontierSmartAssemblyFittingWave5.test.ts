import assert = require("node:assert/strict");
import path = require("node:path");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const db = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const CreationService = require("../src/services/frontier/creationService");
const deployment = require("../src/services/frontier/deploymentRuntime");
const { readSmartAssemblyFittedHullBonus } = require("../src/services/frontier/smartAssemblyFittingRuntime");
const { registerSuiAssemblyStatesRunner, readSuiAssemblyStatusIntent } = require("../src/services/frontier/suiAssemblyState");
const { getTypeDogmaAttributes } = require("../src/services/fitting/liveFittingState");
const { TABLE, readStaticRows } = require("../src/services/_shared/referenceData");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
const { getEntityMaxHealthLayers } = require("../src/space/combat/damage");
const { getDefaultCollisionBundle, loadCollisionBundle, resetDefaultCollisionBundleForTesting,
  resolveEntityCollisionPresentation, setDefaultCollisionBundleForTesting } = require("../src/space/destiny/collision/collisionBundle");
const { findSweptEntityCollision } = require("../src/space/destiny/simulation/collisions");

const OWNER = 140975500;
const SHIP = 299975500;
const SYSTEM = 30000004;
const BRACE = 95759;
const CONSTRUCTION_MATERIAL = 89089;
const CARGO = inventory.ITEM_FLAGS.CARGO_HOLD;
const FITTING = inventory.ITEM_FLAGS.CREATION_FITTING;
const ONLINE = deployment.ASSEMBLY_STATUS_ONLINE;
const PLACEMENT = {
  position: { x: 0, y: 0, z: 0 },
  rotation: { x: 0, y: 0, z: 0 },
  partID: 0,
};
const ROSTER = [
  { name: "Monolith 1", typeID: 88098, site: 91718, graphicID: 28058, duration: 2880 },
  { name: "Monolith 2", typeID: 88099, site: 91719, graphicID: 28059, duration: 2880 },
  { name: "Wall 1", typeID: 88100, site: 91720, graphicID: 28060, duration: 2880 },
  { name: "Wall 2", typeID: 88101, site: 91721, graphicID: 28061, duration: 2880 },
  { name: "SEER I", typeID: 89775, site: 91726, graphicID: 28394, duration: 11520 },
  { name: "SEER II", typeID: 89776, site: 91727, graphicID: 28395, duration: 11520 },
  { name: "HARBINGER I", typeID: 89777, site: 91724, graphicID: 28396, duration: 11520 },
  { name: "HARBINGER II", typeID: 89778, site: 91725, graphicID: 28397, duration: 11520 },
  { name: "RAINMAKER I", typeID: 89780, site: 91722, graphicID: 28399, duration: 11520 },
  { name: "RAINMAKER II", typeID: 89779, site: 91723, graphicID: 28398, duration: 11520 },
] as const;

function reason(result) {
  return (result.diagnostics ?? result)[0]?.params.reason;
}

test("Wave 5 passive fitting preserves every local assembly's construction, placement, and collision", async t => {
  const components = new Map(readStaticRows(TABLE.SPACE_COMPONENTS_BY_TYPE).map(row => [row.typeID ?? row._key, row]));
  if (!components.has(88098) && !process.env.EVEJS_STATIC_JSONL_ROOT) {
    return t.skip("The exact 3712181 static catalog and collision bundle are required.");
  }
  const collisionBundle = getDefaultCollisionBundle() ?? (process.env.EVEJS_STATIC_JSONL_ROOT && loadCollisionBundle(
    path.join(process.env.EVEJS_STATIC_JSONL_ROOT, "assets", "collision", "bundle.collision"),
    { expectedSha256: "46efc59bf7c39206e00547413f6e5d6c78846e009b437eb87379b02df4190c20" },
  ));
  assert.ok(collisionBundle);
  setDefaultCollisionBundleForTesting(collisionBundle);
  t.after(resetDefaultCollisionBundleForTesting);
  db.ensureTable("characters");
  db.ensureTable("items");
  assert.equal(db.write("characters", "/" + OWNER, {
    characterID: OWNER, accountId: OWNER, shipID: SHIP, solarSystemID: SYSTEM,
  }).success, true);
  let now = Date.now();
  t.mock.method(Date, "now", () => now);
  t.after(registerSuiAssemblyStatesRunner(async ids => assert.fail("local assemblies must not refresh Sui state: " + ids)));
  t.after(() => deployment._testing.clearCompletionTimers());
  const shipEntity = { itemID: SHIP, kind: "ship", systemID: SYSTEM, position: { x: 0, y: 0, z: 0 } };
  const entities = new Map<number, any>([[SHIP, shipEntity]]);
  const scene = {
    systemID: SYSTEM,
    getEntityByID: (id: number) => entities.get(id),
    getCommandTimeEntitySurfaceDistance: (a, b) => Math.abs(a.position.x - b.position.x),
  };
  const oldScenes = space.scenes;
  space.scenes = new Map([[SYSTEM, scene]]);
  t.after(() => { space.scenes = oldScenes; });
  t.mock.method(space, "getEntity", (_session, id) => entities.get(id));
  t.mock.method(space, "getSceneForSession", () => scene);
  t.mock.method(space, "removeDynamicEntity", (_system, id) => ({ success: entities.delete(id) }));
  function spawn(id: number) {
    const item = inventory.findItemById(id);
    const attributes = getTypeDogmaAttributes(item.typeID);
    const entity = {
      itemID: id, typeID: item.typeID, categoryID: item.categoryID,
      graphicID: inventory.getItemMetadata(item.typeID).graphicID,
      kind: "deployable", systemID: SYSTEM, radius: item.radius,
      position: { ...item.spaceState.position }, dunRotation: item.dunRotation,
      structureHP: attributes[9] ?? 0, armorHP: attributes[265] ?? 0, shieldCapacity: attributes[263] ?? 0,
      passiveDerivedState: { attributes },
      conditionState: { damage: 0.125, armorDamage: 0.25, shieldCharge: 0.75 },
    };
    entities.set(id, entity);
    deployment.hydrateConstructionEntityFromInventoryItem(entity, item);
    return entity;
  }
  t.mock.method(space, "spawnDynamicInventoryEntity", (_system, id) => ({
    success: true, data: { entity: spawn(id) },
  }));

  const session = { characterID: OWNER, shipid: SHIP, solarsystemid2: SYSTEM,
    _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  const rpc = new CreationService();
  const call = async (name: string, args, actor = session) => unwrapMarshalValue(await rpc["Handle_" + name](args, actor));
  const snapshot = (id: number) => call("get_creation", [id]);
  const power = (id: number, online: boolean) => call("set_local_assembly_fitting_power", [id, online]);
  function seed(itemID: number, typeID: number, locationID: number, flagID: number, extra = {}) {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID: OWNER, locationID, flagID, singleton: 1, ...extra });
    assert.equal(db.write("items", "/" + itemID, item).success, true);
  }
  function refresh() {
    db.flushAllSync();
    inventory.resetInventoryStoreForTests();
  }

  seed(SHIP, 97520, SYSTEM, 0, { spaceState: { systemID: SYSTEM, mode: "STOP", position: shipEntity.position } });
  seed(SHIP + 1, CONSTRUCTION_MATERIAL, SHIP, CARGO, { singleton: 0, quantity: 220 });
  const materialID = SHIP + 1;
  const wrongModule = SHIP + 2;
  seed(wrongModule, 95302, SHIP, CARGO);
  for (let n = 0; n <= ROSTER.length; n++) seed(SHIP + 10 + n, BRACE, SHIP, CARGO, { singleton: 0, quantity: 1 });
  refresh();

  const movedPosition = { ...PLACEMENT.position, x: 1 };
  const add = (itemID: number, typeID = BRACE) => ({ ...PLACEMENT, op: "add", itemID, typeID });
  const move = (itemID: number) => ({ ...PLACEMENT, op: "move", itemID, position: movedPosition });
  function select(id: number) { shipEntity.position.x = entities.get(id).position.x - 150; }
  function stockCollision(id: number) {
    const entity = entities.get(id);
    const current = resolveEntityCollisionPresentation(entity, collisionBundle);
    assert.equal(current.collisionID, entity.graphicID);
    assert.ok(current.profile.boundingRadius > 0);
    return current;
  }

  function wallCollision(id: number) {
    const entity = entities.get(id);
    const box = stockCollision(id).profile.boxes[0];
    assert.ok(box);
    const model = [box.corner, box.edgeX, box.edgeY, box.edgeZ];
    const middle = Object.fromEntries(["x", "y", "z"].map(axis => [axis,
      model[0][axis] + (model[1][axis] + model[2][axis] + model[3][axis]) / 2]));
    const rotated = entity.dunRotation[2] === 90
      ? { x: -middle.y, y: middle.x, z: middle.z } : middle;
    const position = { x: entity.position.x + rotated.x, y: entity.position.y + rotated.y, z: entity.position.z + rotated.z };
    const hit = findSweptEntityCollision({ itemID: SHIP, kind: "ship", collisionRadius: 1 }, entity,
      { ...position, z: position.z - 2000 }, { ...position, z: position.z + 2000 }, entity.position, entity.position);
    assert.equal(hit.primitiveType, "box");
    return hit;
  }

  function checkAdjacentPlacement(id: number, typeID: number) {
    const center = entities.get(id).position;
    const atX = (x: number) => deployment.previewDeployablePlacement(session, typeID, { ...center, x }, [0, 0, 0]);
    const overlap = atX(center.x);
    assert.equal(overlap.errorMsg, "ASSEMBLY_PLACEMENT_OCCUPIED");
    assert.equal(overlap.data.blockerItemID, id);
    const inside = atX(center.x + overlap.data.minimumDistance - 1);
    assert.equal(inside.errorMsg, "ASSEMBLY_PLACEMENT_OCCUPIED");
    const adjacent = atX(center.x + overlap.data.minimumDistance);
    assert.equal(adjacent.success, true, adjacent.errorMsg);
    return overlap.data.minimumDistance;
  }

  async function build(target: (typeof ROSTER)[number], index: number, braceID: number) {
    const definition = deployment.getBuildDefinition(target.typeID);
    assert.deepEqual([definition.constructionSiteTypeID, definition.durationSeconds, definition.createOnChain],
      [target.site, target.duration, false]);
    assert.deepEqual(definition.constructionCost, { [CONSTRUCTION_MATERIAL]: 20 });
    const metadata = inventory.getItemMetadata(target.typeID);
    assert.deepEqual([metadata.published, metadata.categoryID, metadata.groupID, metadata.graphicID],
      [true, 22, 4855, target.graphicID]);
    const component = components.get(target.typeID);
    assert.deepEqual(Object.keys(component).filter(key => key !== "_key" && key !== "typeID").sort(),
      ["activate", "baseSignature", "smartDeployable"]);
    const x = 10_000 + index * 20_000;
    shipEntity.position.x = x - 150;
    const placed = deployment.buildDeployable(session, target.typeID, [x, 0, 0],
      [0, 0, target.typeID === 88101 ? Math.PI / 2 : 0]);
    assert.equal(placed.success, true, placed.errorMsg);
    const id = placed.data.item.itemID;
    assert.equal(placed.data.item.typeID, target.site);
    const deposited = deployment.depositItems(session, id, SHIP, definition.constructionCost);
    assert.equal(deposited.success, true, deposited.errorMsg);
    const item = inventory.findItemById(id);
    assert.deepEqual([item.typeID, item.ownerID, item.locationID, item.spaceState.position.x],
      [target.typeID, OWNER, SYSTEM, x]);
    assert.equal(deployment.readConstructionState(item).activationCompleteAtMs, now + target.duration * 1000);
    const blocked = await call("commit_management_draft", [id, [add(braceID)], 0]);
    assert.equal(reason(blocked), "ASSEMBLY_ACTIVATING");
    assert.equal(reason(await power(id, true)), "ASSEMBLY_ACTIVATING");
    assert.equal(inventory.findItemById(braceID).locationID, SHIP);

    now += target.duration * 1000;
    const activated = deployment.completeAssemblyActivation(id, { session });
    assert.equal(activated.success, true, activated.errorMsg);
    assert.equal(deployment.readConstructionState(activated.data.item).assemblyStatus, ONLINE);
    assert.equal(readSuiAssemblyStatusIntent(activated.data.item), null);
    assert.equal(entities.get(id).assembly_status, ONLINE);
    assert.equal(reason(await call("commit_management_draft", [id, [add(braceID)], 0])), "ASSEMBLY_NOT_OFFLINE");
    return { id, target, braceID };
  }

  const built: Awaited<ReturnType<typeof build>>[] = [];
  const presets: string[] = [];
  await t.test("each stock site realizes locally, retains its world shape, and accepts the brace while offline", async () => {
    for (const [index, target] of ROSTER.entries()) {
      const f = await build(target, index, SHIP + 10 + index);
      const { id, braceID } = f;
      built.push(f);
      const before = await snapshot(id);
      assert.deepEqual([before.type_id, before.revision, before.onboard_cargo], [target.typeID, 0, null]);
      assert.equal(before.part_definitions[target.graphicID].preview_model.graphic_id, target.graphicID);
      assert.deepEqual(Object.keys(before.module_definitions), [String(BRACE)]);
      const stock = inventory.findItemById(id);
      const collisionBefore = stockCollision(id);
      const isWall = target.typeID === 88100 || target.typeID === 88101;
      const wallBefore = isWall ? wallCollision(id) : null;
      const clearanceBefore = isWall ? checkAdjacentPlacement(id, target.typeID) : null;
      if (index === 0) {
        const denied = await call("set_local_assembly_fitting_power", [id, false], { ...session, characterID: OWNER + 1 });
        assert.equal(reason(denied), "ASSEMBLY_ACCESS_DENIED");
        const updated = inventory.updateInventoryItem(id, item => ({ ...item,
          customInfo: JSON.stringify({ ...JSON.parse(item.customInfo),
            evejsSuiAssemblyStatusIntent: { id: "legacy-local-intent", targetStatus: ONLINE } }),
        }));
        assert.equal(updated.success, true);
      }
      assert.equal((await power(id, false)).success, true);
      assert.equal(reason(await call("commit_management_draft", [id, [add(wrongModule, 95302)], 0])), "ASSEMBLY_MODULE_SOURCE_INVALID");
      assert.deepEqual(await call("commit_management_draft", [id, [add(braceID)], 0]), []);
      assert.deepEqual(await call("commit_management_draft", [id, [move(braceID)], 1]), []);
      const after = await snapshot(id);
      assert.deepEqual(after.interior_placements[braceID].position, movedPosition);
      assert.deepEqual(after.modules[braceID].abilities, []);
      assert.equal(inventory.findItemById(braceID).flagID, FITTING);
      const saved = await call("save_assembly_preset", [id, target.name + " brace"]);
      assert.equal(saved.success, true);
      presets.push(saved.data.presetID);
      assert.equal((await power(id, true)).success, true);
      const fitted = inventory.findItemById(id);
      assert.deepEqual([fitted.typeID, fitted.spaceState, fitted.dunRotation], [stock.typeID, stock.spaceState, stock.dunRotation]);
      assert.equal(readSmartAssemblyFittedHullBonus(fitted), 375);
      assert.deepEqual(stockCollision(id), collisionBefore);
      if (isWall) {
        assert.deepEqual(wallCollision(id), wallBefore);
        assert.equal(checkAdjacentPlacement(id, target.typeID), clearanceBefore);
      }
      const entity = entities.get(id);
      deployment.hydrateConstructionEntityFromInventoryItem(entity, fitted);
      assert.deepEqual(getEntityMaxHealthLayers(entity),
        { shield: target.duration === 2880 ? 600_000 : 300_000, armor: 300_000, structure: 300_375 });
      assert.deepEqual(entity.conditionState, { damage: 0.125, armorDamage: 0.25, shieldCharge: 0.75 });
    }
  });

  await t.test("presets survive a store reload and apply only to the exact finished type", async () => {
    refresh();
    for (const [index, { id, braceID, target }] of built.entries()) {
      select(id);
      assert.deepEqual((await snapshot(id)).interior_placements[braceID].position, movedPosition);
      const recreated = spawn(id);
      assert.equal(getEntityMaxHealthLayers(recreated).structure, 300_375);
      assert.equal((await power(id, false)).success, true);
      const mismatch = await call("preview_assembly_preset", [id, presets[(index + 1) % ROSTER.length]]);
      assert.equal(reason(mismatch), "PRESET_NOT_FOUND");
      const same = await call("list_assembly_presets", [id]);
      assert.deepEqual(same.data.presets.map(preset => preset.presetID), [presets[index]]);
      assert.equal((await snapshot(id)).type_id, target.typeID);
    }
    const spare = await build(ROSTER[0], ROSTER.length, SHIP + 10 + ROSTER.length);
    assert.equal(inventory.findItemById(materialID), null);
    assert.equal((await power(spare.id, false)).success, true);
    const preview = await call("preview_assembly_preset", [spare.id, presets[0]]);
    assert.equal(preview.success, true);
    const applied = await call("apply_assembly_preset", [spare.id, presets[0], preview.data.previewToken]);
    assert.equal(applied.success, true);
    assert.equal((await snapshot(spare.id)).revision, 1);
    assert.deepEqual((await snapshot(spare.id)).interior_placements[spare.braceID].position, movedPosition);
  });

  await t.test("brace removal and ordinary dismantle return the original inventory items", async () => {
    for (const { id, braceID, target } of built) {
      select(id);
      const removal = { op: "remove", itemID: braceID };
      assert.equal(reason(await call("commit_management_draft", [id, [removal], 1])), "ASSEMBLY_LAYOUT_STALE");
      assert.deepEqual(await call("commit_management_draft", [id, [removal], 2]), []);
      assert.deepEqual([inventory.findItemById(braceID).locationID, inventory.findItemById(braceID).flagID], [SHIP, CARGO]);
      assert.equal(getEntityMaxHealthLayers(entities.get(id)).structure, 300_000);
      if (target.typeID === 88101) {
        assert.deepEqual(await call("commit_management_draft", [id, [add(braceID)], 3]), []);
        const result = deployment.dismantleAssembly(session, id);
        assert.equal(result.success, true, result.errorMsg);
        assert.equal(inventory.findItemById(id), null);
        const contents = result.data.containers.flatMap(container => inventory.listContainerItems(OWNER, container.itemID, 0));
        assert.deepEqual(contents.filter(item => item.typeID === BRACE).map(item => item.itemID), [braceID]);
      }
    }
  });
});
