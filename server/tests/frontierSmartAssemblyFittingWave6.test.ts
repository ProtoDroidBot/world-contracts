import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const config = require("../src/config");
const db = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const space = require("../src/space/runtime");
const CreationService = require("../src/services/frontier/creationService");
const DeploymentMgr = require("../src/services/frontier/deploymentMgrService");
const deployment = require("../src/services/frontier/deploymentRuntime");
const layouts = require("../src/services/frontier/smartAssemblyLayouts");
const fitting = require("../src/services/frontier/smartAssemblyFittingRuntime");
const berthing = require("../src/services/frontier/berthingRuntime");
const { configuredLaneCountForType } = require("../src/services/frontier/industryRuntime");
const { createDigitalChemistry3712181Runtime } = require("../src/services/frontier/digitalChemistry3712181Runtime");
const { chemistry3712181Catalog: chemistryCatalog } = require("../src/services/frontier/digitalChemistry3712181Catalog");
const { registerSuiAssemblyStatesRunner } = require("../src/services/frontier/suiAssemblyState");
const { getEntityMaxHealthLayers } = require("../src/space/combat/damage");
const { getTypeDogmaAttributes } = require("../src/services/fitting/liveFittingState");
const { TABLE, readStaticRows } = require("../src/services/_shared/referenceData");
const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");

const OWNER = 140975600;
const SHIP = 299975600;
const SYSTEM = 30000004;
const BRACE = 95759;
const FIELD_REFINERY = 87161;
const FIELD_PRINTER = 87162;
const NURSERY = 91978;
const CARGO = inventory.ITEM_FLAGS.CARGO_HOLD;
const FITTING = inventory.ITEM_FLAGS.CREATION_FITTING;
const OFFLINE = deployment.ASSEMBLY_STATUS_OFFLINE;
const ONLINE = deployment.ASSEMBLY_STATUS_ONLINE;
const ZERO = { x: 0, y: 0, z: 0 };
const TARGETS = [
  { typeID: FIELD_REFINERY, graphicID: 28053, site: 91752, duration: 30, moduleType: 95486, direct: true,
    stockRecipe: 1616, fittedRecipe: 13 },
  { typeID: FIELD_PRINTER, graphicID: 28050, site: 91753, duration: 30, moduleType: 95302, direct: true,
    stockRecipe: 1100, fittedRecipe: 1512 },
  { typeID: 88068, graphicID: 28033, site: 91708, duration: 192, moduleType: BRACE },
  { typeID: 88069, graphicID: 28056, site: 91705, duration: 192, moduleType: BRACE, shipyardRecipe: 1009 },
  { typeID: 88070, graphicID: 28055, site: 91706, duration: 1440, moduleType: BRACE, shipyardRecipe: 1233 },
  { typeID: 88071, graphicID: 28054, site: 91707, duration: 2880, moduleType: BRACE, shipyardRecipe: 1234 },
  { typeID: 88093, graphicID: 28045, site: 91709, duration: 2880, moduleType: BRACE, hangar: true },
  { typeID: 88094, graphicID: 28044, site: 91710, duration: 5760, moduleType: BRACE, hangar: true },
  { typeID: NURSERY, graphicID: 29354, site: 92165, duration: 192, moduleType: BRACE },
] as const;

type Target = (typeof TARGETS)[number];
type StaticComponentRow = { typeID?: number; _key: number;
  smartDeployable: { constructionCost: Record<number, number> }; fitting?: { range: number } };

function ok(result) {
  assert.equal(result.success, true, result.errorMsg ?? JSON.stringify(result.diagnostics));
  return result.data;
}

function reason(result) {
  return (result.diagnostics ?? result)[0]?.params.reason;
}

function unknownCreation(error) {
  return error?.machoErrorResponse?.payload?.header?.[1]?.[0] === "CreationError_UnknownCreation";
}

test("Wave 6 layouts qualify only in fixtures while retaining stock 3712181 services", async t => {
  const rows: StaticComponentRow[] = readStaticRows(TABLE.SPACE_COMPONENTS_BY_TYPE);
  const components = new Map(rows.map(row => [row.typeID ?? row._key, row]));
  if (!components.has(NURSERY) && !process.env.EVEJS_STATIC_JSONL_ROOT) {
    return t.skip("The exact 3712181 static catalog is required.");
  }
  const previousClaims = config.frontierClaimsPolicy;
  const previousShipyard = config.frontierLocalShipyardEnabled;
  config.frontierClaimsPolicy = {};
  config.frontierLocalShipyardEnabled = false;
  t.after(() => {
    config.frontierClaimsPolicy = previousClaims;
    config.frontierLocalShipyardEnabled = previousShipyard;
    deployment._testing.clearCompletionTimers();
  });
  let now = Date.now();
  t.mock.method(Date, "now", () => now);
  db.ensureTable("characters");
  db.ensureTable("items");
  ok(db.write("characters", `/${OWNER}`, { characterID: OWNER, accountId: OWNER, shipID: SHIP,
    solarSystemID: SYSTEM, suiWalletAddress: "0x1234" }));
  let nextID = SHIP + 1;
  const entities = new Map<number, any>();
  const scene = { systemID: SYSTEM, getEntityByID: (id: number) => entities.get(id),
    getCommandTimeEntitySurfaceDistance: (a, b) => Math.abs(a.position.x - b.position.x) };
  const previousScenes = space.scenes;
  space.scenes = new Map([[SYSTEM, scene]]);
  t.after(() => { space.scenes = previousScenes; });
  t.mock.method(space, "getEntity", (_session, id) => entities.get(id));
  t.mock.method(space, "getSceneForSession", () => scene);
  t.mock.method(space, "removeDynamicEntity", (_system, id) => ({ success: entities.delete(id) }));
  t.mock.method(space, "spawnDynamicInventoryEntity", (_system, id) => ({ success: true, data: { entity: spawn(id) } }));

  function spawn(id: number) {
    const item = inventory.findItemById(id);
    const attributes = getTypeDogmaAttributes(item.typeID);
    const entity = { itemID: id, typeID: item.typeID, categoryID: item.categoryID, ownerID: item.ownerID,
      kind: item.categoryID === 6 ? "ship" : item.categoryID === 22 ? "deployable" : "container",
      systemID: SYSTEM, position: { ...item.spaceState.position }, dunRotation: item.dunRotation,
      structureHP: attributes[9] ?? 0, armorHP: attributes[265] ?? 0, shieldCapacity: attributes[263] ?? 0,
      passiveDerivedState: { attributes }, conditionState: { damage: 0.2, armorDamage: 0.1, shieldCharge: 0.75 } };
    entities.set(id, entity);
    if (entity.kind === "deployable") deployment.hydrateConstructionEntityFromInventoryItem(entity, item);
    return entity;
  }

  function seed(typeID: number, locationID: number, flagID: number, extra = {}, itemID = nextID++) {
    const item = inventory.buildInventoryItem({ itemID, typeID, ownerID: OWNER, locationID, flagID, singleton: 1, ...extra });
    ok(db.write("items", `/${itemID}`, item));
    return itemID;
  }

  function refresh() {
    db.flushAllSync();
    inventory.resetInventoryStoreForTests();
  }

  seed(82430, SYSTEM, 0, { spaceState: { systemID: SYSTEM, mode: "STOP", position: ZERO } }, SHIP);
  const modules = TARGETS.map(target => seed(target.moduleType, SHIP, CARGO));
  const spare = seed(BRACE, SHIP, CARGO);
  const otherAssembler = seed(88068, SYSTEM, 0, {
    spaceState: { systemID: SYSTEM, mode: "STOP", position: { ...ZERO, x: 200_000 } },
    customInfo: deployment._testing.writeConstructionState(null, {
      assemblyStatus: OFFLINE, assemblyTypeID: 88068, ownerID: OWNER, solarSystemID: SYSTEM,
    }, false),
  });
  refresh();
  const shipEntity = spawn(SHIP);
  spawn(otherAssembler);
  const session = { characterID: OWNER, charid: OWNER, shipid: SHIP, shipID: SHIP, solarsystemid2: SYSTEM,
    solarsystemid: SYSTEM, _space: { shipID: SHIP, systemID: SYSTEM }, sendNotification() {} };
  const service = new CreationService();
  const call = async (method: string, args, kwargs = {}, actor = session) =>
    unwrapMarshalValue(await service["Handle_" + method](args, actor, { type: "dict", entries: Object.entries(kwargs) }));
  const stock = createDigitalChemistry3712181Runtime({ now: () => now, timers: false,
    onInventoryChanged() {}, onCompleted() {} });
  const buildMenu = () => new DeploymentMgr().Handle_get_local_smart_assembly_build_catalog([], session).items
    .map(row => unwrapMarshalValue(row));
  const select = (id: number) => { shipEntity.position.x = entities.get(id).position.x - 250; };

  function setFixtureStatus(id: number, status: number) {
    const item = ok(inventory.updateInventoryItem(id, current => ({ ...current,
      customInfo: deployment._testing.writeConstructionState(current,
        { ...deployment.readConstructionState(current), assemblyStatus: status }, false),
    })));
    deployment.hydrateConstructionEntityFromInventoryItem(entities.get(id), item);
  }

  function createAssembly(target: Target, index: number) {
    const row = components.get(target.typeID);
    const definition = deployment.getBuildDefinition(target.typeID);
    const direct = "direct" in target;
    assert.deepEqual([definition.constructionSiteTypeID, definition.durationSeconds, definition.createOnChain,
      deployment.isPortableAssemblyType(target.typeID)], [target.site, target.duration, !direct, direct]);
    assert.deepEqual(definition.constructionCost, row.smartDeployable.constructionCost);
    const metadata = inventory.getItemMetadata(target.typeID);
    assert.deepEqual([metadata.published, metadata.categoryID, metadata.graphicID], [false, 22, target.graphicID]);
    const menu = buildMenu().find(row => row.type_id === target.typeID);
    assert.deepEqual([menu.construction_site_type_id, menu.construction_cost], [direct ? 0 : target.site, definition.constructionCost]);
    const position = [10_000 + index * 20_000, 0, 0];
    shipEntity.position.x = position[0] - 250;
    for (const [materialID, quantity] of Object.entries<number>(definition.constructionCost)) {
      ok(inventory.grantItemToCharacterLocation(OWNER, SHIP, CARGO, Number(materialID), quantity, { singleton: 0 }));
    }
    const preview = ok(deployment.previewDeployablePlacement(session, target.typeID, position, [0, 0, 0]));
    assert.equal(preview.directPlacement, direct);
    const placed = ok(deployment.buildDeployable(session, target.typeID, position, [0, 0, 0]));
    const id = placed.item.itemID;
    if (!direct) {
      assert.equal(placed.item.typeID, target.site);
      ok(deployment.depositItems(session, id, SHIP, definition.constructionCost));
    }
    const assembling = inventory.findItemById(id);
    assert.equal(assembling.typeID, target.typeID);
    assert.equal(deployment.readConstructionState(assembling).activationCompleteAtMs, now + target.duration * 1000);
    assert.equal(ok(deployment.completeAssemblyActivation(id, { session })).pending, true);
    now += target.duration * 1000;
    const { item } = ok(deployment.completeAssemblyActivation(id, { session }));
    assert.equal(deployment.readConstructionState(item).assemblyStatus, direct ? ONLINE : OFFLINE);
    return { ...target, id, moduleID: modules[index], stockPose: item.spaceState, stockRotation: item.dunRotation,
      baseHealth: getEntityMaxHealthLayers(entities.get(id)) };
  }

  const built = TARGETS.map(createAssembly);
  const presets = new Map<number, string>();
  const initial = ZERO;
  const moved = { ...ZERO, x: 1 };
  const placement = (itemID: number, typeID: number) => ({ op: "add", itemID, typeID, partID: 0, position: initial, rotation: ZERO });
  const draft = (id: number, revision: number, change, actor = session) =>
    call("commit_management_draft", [id, [change], revision], {}, actor);
  const snapshot = (id: number) => call("get_creation", [id]);

  await t.test("normal owner RPCs still deny fitting and leave all nine buildable", async () => {
    for (const target of built) {
      select(target.id);
      assert.ok(layouts.getAuthoredSmartAssemblyLayout(target.typeID));
      assert.equal(layouts.getPlayerSmartAssemblyLayout(target.typeID), null);
      await assert.rejects(snapshot(target.id), unknownCreation);
      assert.equal(reason(await draft(target.id, 0, placement(target.moduleID, target.moduleType))), "CREATION_NOT_FOUND");
      assert.equal(reason(await call("list_assembly_presets", [target.id])), "ASSEMBLY_NOT_FOUND");
      assert.equal(reason(await call("save_assembly_preset", [target.id, "Not exposed"])), "ASSEMBLY_NOT_FOUND");
      assert.equal(reason(await call("preview_assembly_preset", [target.id, "missing"])), "ASSEMBLY_NOT_FOUND");
      assert.equal(reason(await call("set_local_assembly_fitting_power", [target.id, false])), "ASSEMBLY_LOCAL_POWER_UNAVAILABLE");
      assert.equal(inventory.findItemById(target.moduleID).locationID, SHIP);
      assert.equal(buildMenu().find(row => row.type_id === target.typeID).build_enabled, true);
    }
  });

  const fixtureCatalog = t.mock.method(layouts, "getPlayerSmartAssemblyLayout", layouts.getAuthoredSmartAssemblyLayout);
  const chainCalls = new Set<number>();
  t.after(registerSuiAssemblyStatesRunner(async (ids, operation) => {
    for (const id of ids) {
      assert.equal(deployment.getBuildDefinition(inventory.findItemById(id).typeID).createOnChain, true);
      chainCalls.add(id);
    }
    return operation();
  }));

  await t.test("isolated fixtures exercise offline fitting, physical custody and exact-type presets", async () => {
    for (const target of built) {
      const { id, moduleID, moduleType, typeID, graphicID } = target;
      select(id);
      const before = await snapshot(id);
      assert.deepEqual([before.item_id, before.type_id, before.revision], [id, typeID, 0]);
      assert.equal(before.part_definitions[graphicID].preview_model.graphic_id, graphicID);
      assert.ok(before.module_definitions[moduleType]);
      assert.equal(reason(await call("set_local_assembly_fitting_power", [id, false])), "ASSEMBLY_LOCAL_POWER_UNAVAILABLE");
      setFixtureStatus(id, ONLINE);
      assert.equal(reason(await draft(id, 0, placement(moduleID, moduleType))), "ASSEMBLY_NOT_OFFLINE");
      setFixtureStatus(id, OFFLINE);
      assert.equal(reason(await draft(id, 0, placement(moduleID, moduleType), { ...session, characterID: OWNER + 1 })),
        "ASSEMBLY_ACCESS_DENIED");
      const unanchored = ok(inventory.updateInventoryItem(id, item => ({
        ...item, spaceState: { ...item.spaceState, mode: "GOTO" },
      })));
      assert.equal(unanchored.spaceState.mode, "GOTO");
      assert.equal(reason(await draft(id, 0, placement(moduleID, moduleType))), "ASSEMBLY_NOT_ANCHORED");
      ok(inventory.updateInventoryItem(id, item => ({ ...item, spaceState: target.stockPose })));
      assert.deepEqual(await draft(id, 0, placement(moduleID, moduleType)), []);
      assert.deepEqual(await draft(id, 1, { op: "move", itemID: moduleID, partID: 0, position: moved, rotation: ZERO }), []);
      const after = await snapshot(id);
      assert.equal(after.revision, 2);
      assert.deepEqual(after.interior_placements[moduleID].position, moved);
      assert.deepEqual([inventory.findItemById(moduleID).locationID, inventory.findItemById(moduleID).flagID], [id, FITTING]);
      const fitted = inventory.findItemById(id);
      assert.deepEqual([fitted.spaceState, fitted.dunRotation], [target.stockPose, target.stockRotation]);
      const bonus = moduleType === BRACE ? 375 : 0;
      assert.equal(fitting.readSmartAssemblyFittedHullBonus(fitted), bonus);
      assert.deepEqual(getEntityMaxHealthLayers(spawn(id)), { ...target.baseHealth, structure: target.baseHealth.structure + bonus });
      assert.equal(chainCalls.has(id), !("direct" in target));
      presets.set(id, ok(await call("save_assembly_preset", [id, "Wave 6 shared name"])).presetID);
    }
    refresh();
    for (const [index, target] of built.entries()) {
      select(target.id);
      assert.deepEqual((await snapshot(target.id)).interior_placements[target.moduleID].position, moved);
      const own = ok(await call("list_assembly_presets", [target.id]));
      assert.deepEqual(own.presets.map(preset => preset.presetID), [presets.get(target.id)]);
      const other = presets.get(built[(index + 1) % built.length].id);
      assert.equal(reason(await call("preview_assembly_preset", [target.id, other])), "PRESET_NOT_FOUND");
    }
    select(otherAssembler);
    const preset = presets.get(built.find(target => target.typeID === 88068)!.id);
    const preview = ok(await call("preview_assembly_preset", [otherAssembler, preset]));
    ok(await call("apply_assembly_preset", [otherAssembler, preset, preview.previewToken]));
    assert.deepEqual((await snapshot(otherAssembler)).interior_placements[spare].position, moved);
  });

  async function startRecipe(facility, recipeID: number) {
    const recipe = chemistryCatalog.recipes.find(row => row.recipe_id === recipeID);
    const inputs = Object.fromEntries(recipe.inputs.map(({ index, typeID, quantity }) => [index,
      [ok(inventory.grantItemToCharacterLocation(OWNER, SHIP, CARGO, typeID, quantity, { singleton: 0 })).items[0].itemID]]));
    const paid = await facility.start(recipeID, inputs, 1);
    assert.equal(paid.recipe_id, recipeID);
    return { paid, recipe, facility };
  }

  async function collectRecipe({ facility, recipe }) {
    const result = await facility.complete(SHIP, CARGO);
    const output = inventory.findItemById(result.minted_item_ids[0]);
    assert.deepEqual([output.typeID, output.locationID, output.flagID], [recipe.outputs[0].typeID, SHIP, CARGO]);
  }

  await t.test("native Field catalogs, shipyard policy, Shelter berthing and Nursery Shells keep their stock authority", async () => {
    for (const target of built) {
      const { id, moduleID } = target;
      select(id);
      setFixtureStatus(id, ONLINE);
      if ("stockRecipe" in target) {
        const base = stock.forFacility(session, id);
        assert.ok(base.listRecipes().some(row => row.recipe_id === target.stockRecipe));
        await call("activate_ability", [id, moduleID, "online"]);
        assert.deepEqual(base.getJobLanes().map(row => row.lane_id), [1]);
        assert.equal(fitting.readSmartAssemblyChemistryLaneEffect(inventory.findItemById(id)), null);
        const fitted = await call("activate_ability", [id, moduleID, "digital_chemistry_list_recipes"]);
        assert.ok(fitted.recipes.some(row => row.recipe_id === target.fittedRecipe));
        assert.equal(fitted.recipes.some(row => row.recipe_id === target.stockRecipe), false);
        const fittedFacility = stock.forFacility(session, moduleID, { assemblyID: id });
        assert.deepEqual(fittedFacility.getJobLanes().map(row => row.lane_id), [1]);
        assert.equal(inventory.findItemById(moduleID).moduleState.online, true);
        const baseJob = await startRecipe(base, target.stockRecipe);
        const fittedJob = await startRecipe(fittedFacility, target.fittedRecipe);
        assert.notEqual(baseJob.paid.recipe_job_id, fittedJob.paid.recipe_job_id);
        now += Math.max(baseJob.paid.run_seconds, fittedJob.paid.run_seconds) * 1000;
        await collectRecipe(baseJob);
        await collectRecipe(fittedJob);
      } else if ("shipyardRecipe" in target) {
        try {
          assert.deepEqual(stock.forFacility(session, id).listRecipes(), []);
          assert.deepEqual(stock.forFacility(session, id).getJobLanes(), []);
          const disabled = stock.forFacility(session, id);
          assert.throws(() => disabled.start(target.shipyardRecipe, {}, 1), /FacilityOffline/);
          config.frontierLocalShipyardEnabled = true;
          assert.ok(stock.forFacility(session, id).listRecipes().some(row => row.recipe_id === target.shipyardRecipe));
          const configuredLanes = configuredLaneCountForType(target.typeID);
          assert.deepEqual(stock.forFacility(session, id).getJobLanes().map(row => row.lane_id),
            Array.from({ length: configuredLanes }, (_row, index) => index + 1));
          assert.equal(berthing.getSmartHangarDefinition(target.typeID), null);
        } finally {
          config.frontierLocalShipyardEnabled = false;
        }
      } else if ("hangar" in target) {
        const movement = { getEntity: (_session, itemID) => entities.get(itemID),
          teleportSessionShipToPoint: (_session, position) => {
            shipEntity.position = { ...position };
            return { success: true };
          } };
        const opts = { spaceRuntime: movement };
        assert.equal(components.get(target.typeID).fitting.range, 5000);
        assert.ok(berthing.smartHangarAcceptsShip(berthing.getSmartHangarDefinition(target.typeID), inventory.findItemById(SHIP)));
        ok(berthing.berth(session, id, opts));
        assert.equal(berthing.readBerthHostIDFromCustomInfo(inventory.findItemById(SHIP).customInfo), id);
        assert.equal(deployment.hasAssemblyOccupants(inventory.findItemById(id)), true);
        assert.equal(deployment.dismantleAssembly(session, id).errorMsg, "ASSEMBLY_OCCUPIED");
        ok(berthing.undockBerth(session, id, opts));
        assert.equal(berthing.readBerthHostIDFromCustomInfo(inventory.findItemById(SHIP).customInfo), 0);
      } else if (target.typeID === NURSERY) {
        assert.equal(berthing.getSmartHangarDefinition(NURSERY), null);
        assert.ok(berthing.getSmartHangarDefinition(91871));
        const facility = stock.forFacility(session, id);
        const shellRecipes = [1475, 1476, 1487];
        const recipes = facility.listRecipes().map(row => row.recipe_id);
        for (const recipeID of shellRecipes) assert.ok(recipes.includes(recipeID));
        const job = await startRecipe(facility, shellRecipes[0]);
        assert.equal(deployment.dismantleAssembly(session, id).errorMsg, "ASSEMBLY_OCCUPIED");
        now += job.paid.run_seconds * 1000;
        await collectRecipe(job);
      }

      select(id);
      assert.equal(reason(await draft(id, 2, { op: "remove", itemID: moduleID })), "ASSEMBLY_NOT_OFFLINE");
      setFixtureStatus(id, OFFLINE);
      assert.equal(reason(await draft(id, 1, { op: "remove", itemID: moduleID })), "ASSEMBLY_LAYOUT_STALE");
      assert.deepEqual(await draft(id, 2, { op: "remove", itemID: moduleID }), []);
      assert.deepEqual([inventory.findItemById(moduleID).locationID, inventory.findItemById(moduleID).flagID], [SHIP, CARGO]);
      assert.deepEqual(getEntityMaxHealthLayers(entities.get(id)), target.baseHealth);
    }
  });

  await t.test("restoring player policy hides the persisted fixture fit without mutating it", async () => {
    fixtureCatalog.mock.restore();
    select(otherAssembler);
    const assembly = inventory.findItemById(otherAssembler);
    assert.deepEqual(fitting.readRealizedSmartAssemblyFittedItems(assembly), []);
    assert.equal(fitting.readSmartAssemblyFittedHullBonus(assembly), 0);
    await assert.rejects(snapshot(otherAssembler), unknownCreation);
    assert.deepEqual([inventory.findItemById(spare).locationID, inventory.findItemById(spare).flagID], [otherAssembler, FITTING]);
  });
});
