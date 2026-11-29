"use strict";

// Run through the isolated test runner with the exact 3712181 generated seed
// and EVEJS_TEST_3712181_LOCAL_SHIPYARD=1.
const assert = require("node:assert/strict");
const test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const OWNER = 990371074;
const SYSTEM = 30000004;
const STATION = 64000001;
const MINI_BERTH = 88069;
const BERTH = 88070;
const HEAVY_BERTH = 88071;
const NETWORK_NODE = 88092;
const HAULER = 82430;
const REIVER = 97520;
const RACETRACK_RUNNER = 97233;
const RASP = 98323;
const START = 1700000000000;
const NATIVE_CREATION_TYPES = [95276, 95735, 95968, 97231, 97232, 97233, 97520, 97521, 98269, 98323, 98324];
const RECIPES = [
  { typeID: REIVER, blueprintID: 10097520, siteTypeID: 96050, durationSeconds: 60,
    cost: { 98214: 30, 98376: 3, 98210: 18, 98381: 1 } },
  { typeID: 95276, blueprintID: 10095276, siteTypeID: 97511, durationSeconds: 300,
    cost: { 98214: 300, 98376: 10, 98210: 60, 98381: 2, 98176: 4 } },
  { typeID: 98269, blueprintID: 10098269, siteTypeID: 98460, durationSeconds: 1200,
    cost: { 98214: 1200, 98376: 40, 98210: 240, 98381: 4, 98176: 12 } },
  { typeID: 98324, blueprintID: 10098324, siteTypeID: 98461, durationSeconds: 1500,
    cost: { 98214: 1500, 98376: 50, 98210: 300, 98381: 4, 98176: 16, 98185: 20 } },
  { typeID: 95968, blueprintID: 10095968, siteTypeID: null, durationSeconds: 90,
    cost: { 98214: 45, 98376: 5, 98210: 24, 98381: 1 } },
  { typeID: 97521, blueprintID: 10097521, siteTypeID: null, durationSeconds: 120,
    cost: { 98214: 60, 98376: 6, 98210: 36, 98381: 1, 98176: 2 } },
  { typeID: 95735, blueprintID: 10095735, siteTypeID: null, durationSeconds: 360,
    cost: { 98214: 360, 98376: 14, 98210: 84, 98381: 2, 98176: 6 } },
  { typeID: 97231, blueprintID: 10097231, siteTypeID: null, durationSeconds: 360,
    cost: { 98214: 360, 98376: 13, 98210: 78, 98381: 3, 98176: 6 } },
  { typeID: 97232, blueprintID: 10097232, siteTypeID: null, durationSeconds: 360,
    cost: { 98214: 360, 98376: 13, 98210: 78, 98381: 3, 98176: 6 } },
  { typeID: RACETRACK_RUNNER, blueprintID: 10097233, siteTypeID: null, durationSeconds: 330,
    cost: { 98214: 330, 98376: 12, 98210: 72, 98381: 3, 98176: 5 } },
  { typeID: RASP, blueprintID: 10098323, siteTypeID: null, durationSeconds: 1800,
    cost: { 98214: 1800, 98376: 60, 98210: 360, 98381: 6, 98176: 18 } },
];
const FLIGHT_HULLS = [
  [REIVER, 95320],
  [95968, 95320],
  [97521, 95320],
  [95735, 95320],
  [97231, 97360],
  [97232, 97360],
  [RACETRACK_RUNNER, 97360],
  [RASP, 97360],
];

function ok(result) {
  assert.equal(result.success, true, result.errorMsg);
  return result.data;
}

test("3712181 regular Berth produces all 11 native Creations through Chemistry with exact stock fitting", {
  skip: process.env.EVEJS_TEST_3712181_LOCAL_SHIPYARD !== "1",
}, async t => {
  t.mock.timers.enable({ apis: ["Date"], now: START });
  const config = require("../src/config");
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const space = require("../src/space/runtime");
  const transitions = require("../src/space/transitions");
  const creation = require("../src/services/frontier/creationRuntime");
  const staticCreation = require("../src/services/frontier/creationStaticData");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const { getCreationShipBuildDefinition } = require("../src/services/frontier/creationShipBuildRecipes3693609");
  const energy = require("../src/services/frontier/networkNodeEnergyConfig");
  const fuel = require("../src/services/frontier/networkNodeFuelRuntime");
  const blueprints = require("../src/services/frontier/industryBlueprints");
  const { chemistry3712181Catalog } = require("../src/services/frontier/digitalChemistry3712181Catalog");
  const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
  const DigitalChemistryService = require("../src/services/frontier/digitalChemistryService");
  const CreationService = require("../src/services/frontier/creationService");
  const DogmaService = require("../src/services/dogma/dogmaService");
  const { getShipFuelCharge } = require("../src/services/frontier/fuelTankRuntime");
  const ShipService = require("../src/services/ship/shipService");
  const InvBroker = require("../src/services/inventory/invBrokerService");
  const BeyonceService = require("../src/services/ship/beyonceService");
  const { CARGO_HOLD, HANGAR } = inventory.ITEM_FLAGS;
  const previous = {
    clientBuild: config.clientBuild,
    clientCompatibilityProfile: config.clientCompatibilityProfile,
    frontierLocalShipyardEnabled: config.frontierLocalShipyardEnabled,
  };
  const previousScene = space.scenes.get(SYSTEM);
  Object.assign(config, { clientBuild: 3712181, clientCompatibilityProfile: "frontier",
    frontierLocalShipyardEnabled: true });
  energy.setAssemblyEnergyConfig([{ typeID: BERTH, energyRequired: 200 }]);
  t.after(() => {
    deployment._testing.clearCompletionTimers();
    energy.clearAssemblyEnergyConfig();
    if (previousScene) space.scenes.set(SYSTEM, previousScene);
    else space.scenes.delete(SYSTEM);
    for (const row of inventory.listOwnedItems(OWNER)) inventory.removeInventoryItem(row.itemID, { removeContents: true });
    database.remove("characters", String(OWNER));
    Object.assign(config, previous);
  });

  ok(database.write("characters", String(OWNER), {
    characterID: OWNER, accountId: 1, characterName: "Isolated Creation shipyard",
    corporationID: 1000442, solarSystemID: SYSTEM, stationID: null,
  }, { transient: true }));
  const origin = { x: 100_000_000_000, y: 200_000_000_000, z: 300_000_000_000 };
  const hauler = ok(inventory.createSpaceItemForCharacter(OWNER, SYSTEM, HAULER, { position: origin }));
  ok(inventory.setActiveShipForCharacter(OWNER, hauler.itemID));

  function fixtureAssembly(typeID, x) {
    return ok(inventory.createSpaceItemForCharacter(OWNER, SYSTEM, typeID, {
      position: { ...origin, x },
      customInfo: deployment._testing.writeConstructionState(null, {
        assemblyStatus: deployment.ASSEMBLY_STATUS_ONLINE, assemblyTypeID: typeID,
        ownerID: OWNER, solarSystemID: SYSTEM, completedAtMs: START,
      }),
    }));
  }
  const node = fixtureAssembly(NETWORK_NODE, origin.x - 9000);
  ok(fuel.writeNetworkNodeFuelState(node.itemID, { typeID: 77818, quantity: 25, updatedAtMs: START }));
  const facility = fixtureAssembly(BERTH, origin.x + 1100);
  const scene = new space._testing.SolarSystemScene(SYSTEM);
  space.scenes.set(SYSTEM, scene);
  function newSession(shipID, shipTypeID) {
    return {
      characterID: OWNER, charid: OWNER, clientID: OWNER, accountID: 1,
      corporationID: 1000442, solarsystemid: SYSTEM, solarsystemid2: SYSTEM,
      shipid: shipID, shipID, shipTypeID, compatibilityProfile: "frontier", clientBuild: 3712181,
      socket: { destroyed: false, destroy() { this.destroyed = true; } },
      sendNotification() { return true; }, sendSessionChange() { return true; },
    };
  }
  const session: Record<string, any> = newSession(hauler.itemID, HAULER);
  assert.ok(scene.attachSession(session, hauler, {
    broadcast: false, initialStateSent: true, initialBallparkVisualsSent: true,
    initialBallparkClockSynced: true, beyonceBound: true,
    emitSimClockRebase: false, spawnAsteroidBeltRats: false,
  }));
  const rpc = new DigitalChemistryService();
  const ship = new ShipService();
  const creationService = new CreationService();
  const find = itemID => inventory.findItemById(itemID);
  function grant(locationID, flagID, typeID, quantity) {
    return ok(inventory.grantItemToCharacterLocation(OWNER, locationID, flagID,
      Number(typeID), quantity, { singleton: 0 })).items[0];
  }
  function advance(seconds) {
    const now = Date.now() + seconds * 1000;
    t.mock.timers.setTime(now);
    scene.advanceClock(now);
  }
  function assertPackaged(itemID, expectedTypeID, quantity = 1) {
    const item = find(itemID);
    assert.equal(item.typeID, expectedTypeID);
    assert.equal(item.ownerID, OWNER);
    assert.equal(item.singleton, 0);
    assert.equal(item.stacksize, quantity);
    assert.equal(creation.readCreationState(item), null);
    assert.deepEqual(inventory.listContainerItems(OWNER, itemID), []);
  }
  function assertStock(itemID, expectedTypeID) {
    const item = find(itemID);
    const template = staticCreation.getCreationTemplate(expectedTypeID);
    const plan = creation.buildCreationSeedPlan(template);
    assert.equal(item.typeID, expectedTypeID);
    assert.equal(item.ownerID, OWNER);
    assert.equal(item.singleton, 1);
    assert.ok(plan.length > 0);
    const state = creation.readCreationState(item);
    assert.equal(state.templateTypeID, expectedTypeID);
    assert.deepEqual(state.modules.map(module => module.typeID), plan.map(entry => entry.typeID));
    assert.deepEqual(state.interiorPlacements.map(placement => [
      placement.partID, placement.x, placement.y, placement.z,
      placement.rotation.x, placement.rotation.y, placement.rotation.z,
    ]), template.interior_modules.map(module => [
      module.part_id, ...module.position, ...module.rotation.slice(0, 3),
    ]));
    const moduleTypes = new Map<number, number>(state.modules.map(module => [module.itemID, module.typeID]));
    const parents = new Map<number, number>(state.interiorPlacements.map((placement, index) => [placement.itemID, index]));
    assert.deepEqual(state.hardpoints.map(hardpoint => [
      hardpoint.creationID, parents.get(hardpoint.interiorItemID), hardpoint.hardpointIndex, hardpoint.partID,
      hardpoint.x, hardpoint.y, hardpoint.z, hardpoint.rotation.x, hardpoint.rotation.y,
      hardpoint.rotation.z, hardpoint.rotation.w, moduleTypes.get(hardpoint.attachedItemID) ?? null,
    ]), template.interior_modules.flatMap((module, index) => module.hardpoints.map((hardpoint, hardpointIndex) => [
      itemID, index, hardpointIndex, hardpoint.part_id, ...hardpoint.position, ...hardpoint.rotation,
      hardpoint.exterior_type_id ?? null,
    ])));
    const rows = inventory.listContainerItems(OWNER, itemID, creation.CREATION_FITTING_FLAG_ID);
    assert.deepEqual(rows.map(row => row.itemID).sort(), state.modules.map(module => module.itemID).sort());
    return state;
  }

  assert.equal(inventory.getItemMetadata(RASP).published, false);
  assert.equal(inventory.getItemMetadata(RACETRACK_RUNNER).published, false);
  const creationOffers = blueprints.getLocalShipyardBlueprints(BERTH)
    .filter(blueprint => NATIVE_CREATION_TYPES.includes(blueprint.primary_type_id));
  assert.deepEqual(creationOffers.map(blueprint => [blueprint.blueprint_id, blueprint.primary_type_id]).sort(),
    RECIPES.map(recipe => [recipe.blueprintID, recipe.typeID]).sort());
  assert.deepEqual(blueprints.listBlueprintsForFacility(BERTH), []);
  const offeredIDs = new Set(unwrapMarshalValue(rpc.Handle_list_recipes([facility.itemID], session))
    .map(recipe => recipe.recipe_id));
  assert.equal(offeredIDs.size, 18);
  for (const fixture of RECIPES) {
    const { typeID, blueprintID, siteTypeID, durationSeconds, cost } = fixture;
    assert.ok(staticCreation.getCreationTemplate(typeID));
    assert.ok(offeredIDs.has(blueprintID));
    const blueprint = blueprints.getStoredBlueprintForFacility(BERTH, blueprintID);
    assert.equal(blueprint.run_time, durationSeconds);
    assert.equal(blueprints.getStoredBlueprintForFacility(MINI_BERTH, blueprintID), null);
    assert.equal(blueprints.getStoredBlueprintForFacility(HEAVY_BERTH, blueprintID), null);
    assert.deepEqual(blueprint.outputs, { [typeID]: { max_storable_quantity: 1, quantity_per_run: 1, type_id: typeID } });
    assert.deepEqual(blueprint.inputs, Object.fromEntries(Object.entries(cost).map(([materialID, quantity]) =>
      [materialID, { max_storable_quantity: quantity, quantity_per_run: quantity, type_id: Number(materialID) }])));
    const depot = getCreationShipBuildDefinition(typeID);
    if (siteTypeID === null) assert.equal(depot, null);
    else {
      assert.equal(depot.constructionSiteTypeID, siteTypeID);
      assert.deepEqual(depot.constructionCost, cost);
    }
  }
  const retailTemplate = staticCreation.getCreationTemplate;
  const converted = t.mock.method(staticCreation, "getCreationTemplate", typeID =>
    [87847, 82430].includes(Number(typeID)) ? { _key: Number(typeID) } : retailTemplate(typeID));
  try {
    assert.equal(blueprints.getStoredBlueprintForFacility(MINI_BERTH, 1009).outputs[87847].quantity_per_run, 1);
    assert.equal(blueprints.getStoredBlueprintForFacility(BERTH, 1009), null);
    assert.equal(blueprints.getStoredBlueprintForFacility(BERTH, 10087847), null);
    assert.equal(blueprints.getStoredBlueprintForFacility(BERTH, 10082430), null);
    assert.deepEqual(blueprints.getStoredBlueprintForFacility(BERTH, 1233),
      blueprints.getStoredBlueprintForFacility(HEAVY_BERTH, 1233));
  } finally {
    converted.mock.restore();
  }

  async function craft({ typeID, blueprintID, durationSeconds, cost }, rollBack = false) {
    const converted = chemistry3712181Catalog.recipes.find(row => row.recipe_id === blueprintID);
    const inputRows = converted.inputs.map(({ index, typeID, quantity }) => {
      const cargo = grant(hauler.itemID, CARGO_HOLD, typeID, quantity);
      return [index, [cargo.itemID]];
    });
    const args = [facility.itemID, blueprintID, Object.fromEntries(inputRows), 1];
    const plan = unwrapMarshalValue(rpc.Handle_preview(args, session));
    assert.equal(plan.duration, durationSeconds);
    assert.equal(plan.max_multiplier, 1);
    assert.deepEqual(Object.fromEntries(Object.values<any>(plan.inputs).map(slot => [slot.type_id, slot.consumed])), cost);
    assert.equal(plan.outputs[0].type_id, typeID);
    assert.equal(plan.outputs[0].quantity, 1);
    const paid = unwrapMarshalValue(await rpc.Handle_start(args, session));
    assert.equal(paid.end_time - paid.start_time, BigInt(durationSeconds) * 10_000_000n);
    assert.ok(inputRows.every(([, [itemID]]) => !find(itemID)));
    const destination = [facility.itemID, hauler.itemID, CARGO_HOLD];
    await assert.rejects(async () => rpc.Handle_complete(destination, session), /TimerNotReached/);
    if (rollBack) config.frontierLocalShipyardEnabled = false;
    advance(durationSeconds);
    const completed = unwrapMarshalValue(await rpc.Handle_complete(destination, session));
    assert.equal(completed.state, 4);
    await assert.rejects(async () => rpc.Handle_complete(destination, session), /NothingToComplete/);
    const cargoID = completed.minted_item_ids[0];
    assertPackaged(cargoID, typeID);
    assert.equal(find(cargoID).locationID, hauler.itemID);
    assert.equal(find(cargoID).flagID, CARGO_HOLD);
    return cargoID;
  }

  const cargoIDs = new Map<number, number>();
  cargoIDs.set(REIVER, await craft(RECIPES[0]));
  const secondReiverID = await craft(RECIPES[0]);
  assert.notEqual(secondReiverID, cargoIDs.get(REIVER));
  for (const recipe of RECIPES.slice(1)) cargoIDs.set(recipe.typeID, await craft(recipe, recipe.typeID === RASP));

  // The authored depot completes directly into a stock ship even while Berth work is disabled.
  for (const [index, recipe] of RECIPES.filter(row => row.siteTypeID).entries()) {
    const offset = [1300 + 550 * index, 1300, 0];
    const placed = ok(deployment.buildDeployable(session, recipe.typeID, offset, [0, 0, 0]));
    const siteID = placed.item.itemID;
    assert.equal(placed.item.typeID, recipe.siteTypeID);
    for (const [materialID, quantity] of Object.entries(recipe.cost)) grant(hauler.itemID, CARGO_HOLD, materialID, quantity);
    ok(deployment.depositItems(session, siteID, hauler.itemID, recipe.cost));
    assertStock(siteID, recipe.typeID);
    assert.equal(deployment.readConstructionState(find(siteID)), null);
  }

  ok(transitions.dockSession(session, STATION));
  const invBroker = new InvBroker();
  session.currentBoundObjectID = invBroker._extractBoundObjectId(invBroker.Handle_GetInventory([STATION], session));
  assert.ok(session.currentBoundObjectID);
  for (const cargoID of [...cargoIDs.values(), secondReiverID]) {
    invBroker.Handle_Add([cargoID, hauler.itemID], session, { flag: HANGAR });
    assert.equal(find(cargoID).locationID, STATION);
    assert.equal(find(cargoID).flagID, HANGAR);
  }
  assert.equal(invBroker.Handle_StackAll([HANGAR], session, {}), true);
  assert.equal(find(secondReiverID), null, "the second Reiver merged into the original package on Stack All");
  const assembledIDs = new Map<number, number>();
  for (const [typeID, cargoID] of cargoIDs) {
    const stacked = typeID === REIVER;
    assertPackaged(cargoID, typeID, stacked ? 2 : 1);
    assert.throws(() => creationService.Handle_get_creation([cargoID], session));
    assertPackaged(cargoID, typeID, stacked ? 2 : 1);
    if (stacked) {
      const beforeFailure = structuredClone(inventory.listOwnedItems(OWNER));
      const unavailable = t.mock.method(staticCreation, "getCreationTemplate", hullTypeID =>
        Number(hullTypeID) === REIVER ? null : retailTemplate(hullTypeID));
      try {
        assert.equal(ship.Handle_AssembleShip([[cargoID]], session, {})[0].items.length, 0);
      } finally {
        unavailable.mock.restore();
      }
      assert.deepEqual(inventory.listOwnedItems(OWNER), beforeFailure, "failed assembly leaves the package and all stock rows intact");
    }
    assert.equal(ship.Handle_AssembleShip([[cargoID]], session, {})[0].items.length, 1);
    const item = inventory.listContainerItems(OWNER, STATION, HANGAR).find(row => row.typeID === typeID && row.singleton === 1);
    assert.ok(item);
    if (stacked) {
      assert.notEqual(item.itemID, cargoID);
      assertPackaged(cargoID, typeID);
    } else assert.equal(item.itemID, cargoID);
    const firstAssembly = assertStock(item.itemID, typeID);
    assert.equal(ship.Handle_AssembleShip([[item.itemID]], session, {})[0].items.length, 0);
    assert.ok(creationService.Handle_get_creation([item.itemID], session));
    assert.deepEqual(assertStock(item.itemID, typeID), firstAssembly);
    assembledIDs.set(typeID, item.itemID);
  }

  const controls = new BeyonceService();
  const dogma = new DogmaService();
  for (const [typeID, engineTypeID] of FLIGHT_HULLS) {
    const itemID = assembledIDs.get(typeID);
    assert.ok(ship.Handle_ActivateShip([itemID], session, {}));
    assert.equal(dogma.Handle_LoadFuel([itemID, 77818, 0], session), null);
    assert.ok(getShipFuelCharge(find(itemID)) > 0);
    ok(transitions.undockSession(session));
    const entity = scene.getShipEntityForSession(session);
    assert.equal(entity.itemID, itemID);
    assert.equal(entity.typeID, typeID);
    const stock = assertStock(itemID, typeID);
    const engine = stock.modules.find(row => row.typeID === engineTypeID);
    if (!creation.isCreationModuleOnline(find(engine.itemID))) {
      assert.ok(creationService.Handle_activate_ability([itemID, engine.itemID, "online"], session));
    }
    assert.ok(entity.maxVelocity > 0, "stock Creation has usable flight controls");
    Object.assign(session._space, { beyonceBound: true, initialStateSent: true,
      initialBallparkClockSynced: true, initialBallparkVisualsSent: true });
    const position = { ...entity.position };
    controls.Handle_CmdSetHeading([[1, 0, 0]], session);
    controls.Handle_CmdSetSpeedFraction([1], session);
    const simTime = scene.getCurrentSimTimeMs();
    for (let step = 1; step <= 10; step++) space._testing.advanceMovementForTesting(entity, null, 1, simTime + step * 1000);
    assert.ok(Math.hypot(entity.velocity.x, entity.velocity.y, entity.velocity.z) > 0);
    assert.notDeepEqual(entity.position, position);
    assert.deepEqual(assertStock(itemID, typeID).modules, stock.modules);
    if (typeID !== RASP) ok(transitions.dockSession(session, STATION));
  }

  const raspID = assembledIDs.get(RASP);
  ok(space.persistSessionShipState(session));
  ok(database.flushAllSync());
  const savedPosition = structuredClone(find(raspID).spaceState.position);
  const restoredScene = new space._testing.SolarSystemScene(SYSTEM);
  space.scenes.set(SYSTEM, restoredScene);
  const returningPilot = newSession(raspID, RASP);
  assert.equal(transitions.restoreSpaceSession(returningPilot), true);
  assert.deepEqual(restoredScene.getShipEntityForSession(returningPilot).position, savedPosition);
  assertStock(raspID, RASP);
});
