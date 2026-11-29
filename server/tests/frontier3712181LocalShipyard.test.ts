"use strict";

// Run through the isolated test runner with the exact 3712181 generated seed
// and EVEJS_TEST_3712181_LOCAL_SHIPYARD=1.
const assert = require("node:assert/strict");
const test = require("node:test");

const OWNER = 990371072;
const GUEST = 990371073;
const SYSTEM = 30000004;
const STATION = 64000001;
const MINI_BERTH = 88069;
const MINI_BERTH_SITE = 91705;
const DEPLOYABLE_SHIPYARD_PROP = 87484;
const RUNNER = 84216;
const RUNNER_BLUEPRINT = 10084216;
const REFLEX = 87847;
const REFLEX_BLUEPRINT = 1009;
const NETWORK_NODE = 88092;
const HAULER = 82430; // Published MAUL with a 20,800 m³ cargo hold.
const START = 1700000000000;
const COST = { 84180: 5, 84182: 20, 84210: 10 };

function ok(result) {
  assert.equal(result.success, true, result.errorMsg);
  return result.data;
}

test("3712181 Mini Berth constructs, builds and delivers an exact Runner hull for flight", {
  skip: process.env.EVEJS_TEST_3712181_LOCAL_SHIPYARD !== "1",
}, async t => {
  t.mock.timers.enable({ apis: ["Date"], now: START });
  const config = require("../src/config");
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const space = require("../src/space/runtime");
  const transitions = require("../src/space/transitions");
  const deployment = require("../src/services/frontier/deploymentRuntime");
  const energy = require("../src/services/frontier/networkNodeEnergyConfig");
  const fuel = require("../src/services/frontier/networkNodeFuelRuntime");
  const blueprints = require("../src/services/frontier/industryBlueprints");
  const industry = require("../src/services/frontier/industryRuntime");
  const production = require("../src/services/frontier/industryProduction");
  const { unwrapMarshalValue } = require("../src/services/_shared/serviceHelpers");
  const DeploymentMgr = require("../src/services/frontier/deploymentMgrService");
  const IndustryService = require("../src/services/frontier/industryService");
  const ShipService = require("../src/services/ship/shipService");
  const InvBroker = require("../src/services/inventory/invBrokerService");
  const BeyonceService = require("../src/services/ship/beyonceService");
  const { CARGO_HOLD, HANGAR } = inventory.ITEM_FLAGS;
  const previousScene = space.scenes.get(SYSTEM);
  const previousProfile = {
    clientBuild: config.clientBuild,
    clientCompatibilityProfile: config.clientCompatibilityProfile,
    frontierLocalShipyardEnabled: config.frontierLocalShipyardEnabled,
  };
  Object.assign(config, { clientBuild: 3712181, clientCompatibilityProfile: "frontier",
    frontierLocalShipyardEnabled: false });
  energy.setAssemblyEnergyConfig([{ typeID: MINI_BERTH, energyRequired: 100 }]);
  t.after(() => {
    energy.clearAssemblyEnergyConfig();
    deployment._testing.clearCompletionTimers();
    deployment._testing.clearPendingAssemblyTransitions();
    require("../src/services/frontier/industryProductionWorker").stopIndustryProductionWorker();
    if (previousScene) space.scenes.set(SYSTEM, previousScene);
    else space.scenes.delete(SYSTEM);
    for (const owner of [OWNER, GUEST]) {
      for (const item of inventory.listOwnedItems(owner)) {
        inventory.removeInventoryItem(item.itemID, { removeContents: true });
      }
      database.remove("characters", String(owner));
    }
    Object.assign(config, previousProfile);
  });

  function createPilot(characterID, x) {
    ok(database.write("characters", String(characterID), {
      characterID, accountId: 1, characterName: `Isolated shipyard ${characterID}`,
      corporationID: 1000442, solarSystemID: SYSTEM, stationID: null,
    }, { transient: true }));
    const ship = ok(inventory.createSpaceItemForCharacter(characterID, SYSTEM, HAULER, {
      position: { x, y: 200_000_000_000, z: 300_000_000_000 },
    }));
    ok(inventory.setActiveShipForCharacter(characterID, ship.itemID));
    const session: Record<string, any> = {
      characterID, charid: characterID, clientID: characterID, accountID: 1,
      corporationID: 1000442, solarsystemid: SYSTEM, solarsystemid2: SYSTEM,
      shipid: ship.itemID, shipID: ship.itemID, shipTypeID: HAULER,
      compatibilityProfile: "frontier", clientBuild: 3712181,
      socket: { destroyed: false, destroy() { this.destroyed = true; } },
      sendNotification() { return true; }, sendSessionChange() { return true; },
    };
    assert.ok(scene.attachSession(session, ship, {
      broadcast: false, initialStateSent: true, initialBallparkVisualsSent: true,
      initialBallparkClockSynced: true, beyonceBound: true,
      emitSimClockRebase: false, spawnAsteroidBeltRats: false,
    }));
    return { ship, session };
  }

  const scene = new space._testing.SolarSystemScene(SYSTEM);
  space.scenes.set(SYSTEM, scene);
  function setTestTime(nowMs) {
    t.mock.timers.setTime(nowMs);
    // The fixture's ships are parked. Advance the scene clock alongside the
    // production clock so command-time range does not project a stale scene.
    scene.advanceClock(nowMs);
  }
  const { ship, session } = createPilot(OWNER, 100_000_000_000);
  const guest = createPilot(GUEST, 99_999_998_000).session;
  // Supply an existing powered Network Node in the local test's grid.
  const node = ok(inventory.createSpaceItemForCharacter(OWNER, SYSTEM, NETWORK_NODE, {
    position: { x: 99_999_990_000, y: 200_000_000_000, z: 300_000_000_000 },
    customInfo: deployment._testing.writeConstructionState(null, {
      assemblyStatus: deployment.ASSEMBLY_STATUS_ONLINE, assemblyTypeID: NETWORK_NODE,
      ownerID: OWNER, solarSystemID: SYSTEM, completedAtMs: START,
    }),
  }));
  ok(fuel.writeNetworkNodeFuelState(node.itemID, { typeID: 77818, quantity: 25, updatedAtMs: START }));
  const build = new DeploymentMgr();
  const rpc = new IndustryService();
  const profile = () => unwrapMarshalValue(build.Handle_get_local_shipyard_profile([], session));
  const place = (typeID = MINI_BERTH) => build.Handle_build_deployable([typeID, [1200, 0, 0], [0, 0, 0]], session);
  const ownItems = () => inventory.listOwnedItems(OWNER);
  const find = (id: number) => inventory.findItemById(id);

  assert.equal(inventory.getItemMetadata(RUNNER).published, false);
  config.clientBuild = 3693609;
  config.frontierLocalShipyardEnabled = true;
  assert.equal(profile(), null);
  assert.equal(blueprints.getBlueprintForFacility(MINI_BERTH, RUNNER_BLUEPRINT), null);
  config.clientBuild = 3712181;
  config.frontierLocalShipyardEnabled = false;
  assert.equal(profile().build_enabled, false);
  assert.equal(profile().production_enabled, false);
  assert.throws(() => place());
  assert.equal(blueprints.getBlueprintForFacility(MINI_BERTH, RUNNER_BLUEPRINT), null);
  assert.equal(ownItems().some(row => row.typeID === MINI_BERTH_SITE), false);
  config.frontierLocalShipyardEnabled = true;
  assert.equal(profile().build_enabled, true);
  assert.equal(profile().production_enabled, true);
  const recipeList = profile().blueprints;
  assert.deepEqual(recipeList.map(row => row.blueprint_id).sort((a, b) => a - b),
    [REFLEX_BLUEPRINT, RUNNER_BLUEPRINT]);
  assert.throws(() => place(DEPLOYABLE_SHIPYARD_PROP));
  assert.throws(() => place(MINI_BERTH_SITE));
  assert.throws(() => place(88070));
  assert.equal(blueprints.getBlueprintForFacility(MINI_BERTH, 1233), null);

  place();
  const site = ownItems().find(row => row.typeID === MINI_BERTH_SITE);
  assert.ok(site);
  assert.equal(deployment.completeConstruction(site.itemID).errorMsg, "CONSTRUCTION_MATERIALS_INCOMPLETE");
  function grantCargo(typeID, quantity) {
    const result = ok(inventory.grantItemToCharacterLocation(OWNER, ship.itemID, CARGO_HOLD,
      Number(typeID), quantity, { singleton: 0 }));
    return result.items[0];
  }
  for (const [typeID, quantity] of Object.entries(COST)) grantCargo(typeID, quantity);
  assert.deepEqual(ok(deployment.depositItems(session, site.itemID, ship.itemID, COST)), COST);
  const facilityID = site.itemID;
  assert.equal(find(facilityID).typeID, MINI_BERTH);
  assert.deepEqual(inventory.listContainerItems(OWNER, facilityID), []);
  assert.equal(deployment.completeConstruction(facilityID).data.alreadyComplete, true);
  assert.equal(deployment.readConstructionState(find(facilityID)).activationCompleteAtMs, START + 192_000);
  assert.equal(industry.validateFacility(session, facilityID).errorMsg, "ASSEMBLY_ACTIVATING");
  setTestTime(START + 192_000);
  ok(deployment.completeAssemblyActivation(facilityID, { session }));
  assert.equal(deployment.readConstructionState(find(facilityID)).assemblyStatus, deployment.ASSEMBLY_STATUS_OFFLINE);
  // Use the authorized local relay with the test's powered grid in place of a wallet signature.
  ok(deployment.requestAuthorizedAssemblyStateTransition(session, facilityID, deployment.ASSEMBLY_STATUS_ONLINE));
  const guestDetails = unwrapMarshalValue(rpc.Handle_get_facility_details([facilityID], guest));
  assert.ok(guestDetails.job_lanes.length > 0);
  assert.ok(guestDetails.job_lanes.every(lane => lane.can_use === false && lane.can_manage === false));
  assert.throws(() => rpc.Handle_load_blueprint([facilityID, REFLEX_BLUEPRINT], guest));

  async function buildHull(blueprintID, outputTypeID, rollback = false) {
    const native = unwrapMarshalValue(rpc.Handle_load_blueprint([facilityID, blueprintID], session));
    const recipe = blueprints.getBlueprintForFacility(MINI_BERTH, blueprintID);
    const { content_hash: profileHash, ...profileRecipe } = recipeList.find(row => row.blueprint_id === blueprintID);
    assert.deepEqual(native, profileRecipe);
    assert.equal(profileHash, recipe.content_hash);
    const quantities = Object.fromEntries(Object.values<any>(native.inputs).map(slot => {
      const item = grantCargo(slot.type_id, slot.quantity_per_run);
      return [item.itemID, slot.quantity_per_run];
    }));
    await rpc.Handle_deposit_input_items([facilityID, quantities], session);
    assert.deepEqual(industry.getFacilityItems(find(facilityID)).inputs,
      Object.fromEntries(Object.values<any>(native.inputs).map(slot => [slot.type_id, slot.quantity_per_run])));
    const runs = rollback ? null : 1;
    ok(production.previewProduction(session, facilityID, blueprintID, recipe.content_hash, runs));
    await rpc.Handle_start_production([facilityID, blueprintID, recipe.content_hash, runs], session);
    assert.deepEqual(industry.getFacilityItems(find(facilityID)), { inputs: {}, outputs: {} });
    const paid = production.getProduction(find(facilityID));
    assert.equal(paid.state, "RUNNING");
    ok(production.advanceProduction(facilityID, { nowMs: paid.runEndAtMs - 1 }));
    assert.deepEqual(industry.getFacilityItems(find(facilityID)).outputs, {});
    if (rollback) {
      config.frontierLocalShipyardEnabled = false;
      assert.equal(profile().production_enabled, false);
      assert.throws(() => place());
      assert.equal(blueprints.getBlueprintForFacility(MINI_BERTH, RUNNER_BLUEPRINT), null);
    }
    setTestTime(paid.runEndAtMs);
    for (let retry = 0; retry < 2; retry++) ok(production.advanceProduction(facilityID, { nowMs: paid.runEndAtMs }));
    const outputs = inventory.listContainerItems(OWNER, facilityID, industry.industryOutputFlagForLane(1));
    assert.equal(outputs.length, 1);
    const [output] = outputs;
    assert.equal(output.typeID, outputTypeID);
    assert.equal(output.singleton, 0);
    assert.equal(output.stacksize, 1);
    if (rollback) {
      const stopped = production.getProduction(find(facilityID));
      assert.equal(stopped.state, "STOPPED");
      assert.equal(stopped.stopReason, "BLUEPRINT_CHANGED");
      assert.equal(production.startProduction(session, facilityID, blueprintID, recipe.content_hash, 1).success, false);
      assert.equal(unwrapMarshalValue(rpc.Handle_get_facility_details([facilityID], session)).items.outputs[outputTypeID], 1);
    }
    const withdraw = () => rpc.Handle_withdraw_output_items(
      [facilityID, { [outputTypeID]: 1 }, ship.itemID, CARGO_HOLD], session,
    );
    if (outputTypeID === RUNNER) {
      // The delivered Reflex already uses 13,000 m³ of the MAUL's cargo.
      const ballast = grantCargo(84182, 740);
      assert.equal(industry.withdrawItems(session, facilityID, { [RUNNER]: 1 }, ship.itemID, CARGO_HOLD,
        "outputs").errorMsg, "SHIP_CARGO_CAPACITY_EXCEEDED");
      assert.equal(find(output.itemID).locationID, facilityID);
      ok(inventory.removeInventoryItem(ballast.itemID));
    }
    ok(industry.validateFacility(session, facilityID));
    try {
      await withdraw();
    } catch (error) {
      const industryReason = error?.machoErrorResponse?.payload?.header?.[1]?.[0];
      throw new Error(`Failed to withdraw ${outputTypeID}: ${industryReason ?? error.message}`, { cause: error });
    }
    assert.deepEqual(industry.getFacilityItems(find(facilityID)).outputs, {});
    assert.equal(find(output.itemID).locationID, ship.itemID);
    assert.equal(find(output.itemID).flagID, CARGO_HOLD);
    return output.itemID;
  }

  const reflexID = await buildHull(REFLEX_BLUEPRINT, REFLEX);
  const runnerID = await buildHull(RUNNER_BLUEPRINT, RUNNER, true);
  ok(transitions.dockSession(session, STATION));
  const invBroker = new InvBroker();
  session.currentBoundObjectID = invBroker._extractBoundObjectId(invBroker.Handle_GetInventory([STATION], session));
  assert.ok(session.currentBoundObjectID);
  const shipService = new ShipService();
  for (const [itemID, typeID] of [[reflexID, REFLEX], [runnerID, RUNNER]]) {
    invBroker.Handle_Add([itemID, ship.itemID], session, { flag: HANGAR });
    assert.equal(find(itemID).locationID, STATION);
    assert.equal(find(itemID).flagID, HANGAR);
    assert.equal(shipService.Handle_AssembleShip([[itemID]], session, {})[0].items.length, 1);
    assert.equal(find(itemID).typeID, typeID);
    assert.equal(find(itemID).singleton, 1);
  }

  assert.ok(shipService.Handle_ActivateShip([runnerID], session, {}));
  assert.equal(inventory.getActiveShipItem(OWNER).itemID, runnerID);
  ok(transitions.undockSession(session));
  const runner = scene.getShipEntityForSession(session);
  assert.equal(runner.itemID, runnerID);
  assert.equal(runner.typeID, RUNNER);
  assert.equal(runner.maxVelocity, 350);
  const start = { ...runner.position };
  const controls = new BeyonceService();
  Object.assign(session._space, { beyonceBound: true, initialStateSent: true,
    initialBallparkClockSynced: true, initialBallparkVisualsSent: true });
  controls.Handle_CmdSetHeading([[1, 0, 0]], session);
  controls.Handle_CmdSetSpeedFraction([1], session);
  const now = scene.getCurrentSimTimeMs();
  for (let step = 1; step <= 10; step++) {
    space._testing.advanceMovementForTesting(runner, null, 1, now + step * 1000);
  }
  const speed = Math.hypot(runner.velocity.x, runner.velocity.y, runner.velocity.z);
  assert.ok(speed > 100 && speed <= 350);
  assert.notDeepEqual(runner.position, start);

  ok(space.persistSessionShipState(session));
  ok(database.flushAllSync());
  const savedPosition = structuredClone(find(runnerID).spaceState.position);
  const restoredScene = new space._testing.SolarSystemScene(SYSTEM);
  space.scenes.set(SYSTEM, restoredScene);
  const returningPilot = {
    characterID: OWNER, charid: OWNER, clientID: OWNER, accountID: 1, corporationID: 1000442,
    solarsystemid: SYSTEM, solarsystemid2: SYSTEM, shipid: runnerID, shipID: runnerID,
    compatibilityProfile: "frontier", clientBuild: 3712181, socket: { destroyed: false },
    sendNotification() { return true; }, sendSessionChange() { return true; },
  };
  assert.equal(transitions.restoreSpaceSession(returningPilot), true);
  const returnedRunner = restoredScene.getShipEntityForSession(returningPilot);
  assert.equal(returnedRunner.itemID, runnerID);
  assert.equal(returnedRunner.typeID, RUNNER);
  assert.deepEqual(returnedRunner.position, savedPosition);
  assert.equal(find(reflexID).locationID, STATION);
  assert.equal(restoredScene.getEntityByID(facilityID).typeID, MINI_BERTH);
});
