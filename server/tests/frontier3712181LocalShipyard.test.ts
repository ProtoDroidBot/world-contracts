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
const BERTH = 88070;
const BERTH_SITE = 91706;
const HEAVY_BERTH = 88071;
const HEAVY_BERTH_SITE = 91707;
const DEPLOYABLE_SHIPYARD_PROP = 87484;
const RUNNER = 84216;
const RUNNER_BLUEPRINT = 10084216;
const REFLEX = 87847;
const REFLEX_BLUEPRINT = 1009;
const NETWORK_NODE = 88092;
const MAUL = 82430;
const MAUL_BLUEPRINT = 1233;
const SHELTER = 88093;
const HEAVY_SHELTER = 88094;
const REIVER = 97520;
const REIVER_BLUEPRINT = 10097520;
const START = 1700000000000;
const LEGACY_RECIPE_OUTPUTS = {
  [MINI_BERTH]: { 1009: REFLEX, 1224: 87848, 1226: 87846, 1227: 87698, 1470: 91106, 1471: 91107,
    [RUNNER_BLUEPRINT]: RUNNER },
  [BERTH]: { 1228: 82426, 1229: 81904, 1230: 81808, 1231: 82424, 1232: 81609, 1233: MAUL, 1483: 82425 },
  [HEAVY_BERTH]: { 1233: MAUL, 1234: 81611 },
};
const NATIVE_CREATION_TYPES = [95276, 95735, 95968, 97231, 97232, 97233, 97520, 97521, 98269, 98323, 98324];

function ok(result) {
  assert.equal(result.success, true, result.errorMsg);
  return result.data;
}

test("3712181 Berths produce approved hulls and deliver packaged ships to Shelters", {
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
  const { TABLE, readStaticRows } = require("../src/services/_shared/referenceData");
  const creationStaticData = require("../src/services/frontier/creationStaticData");
  const DeploymentMgr = require("../src/services/frontier/deploymentMgrService");
  const IndustryService = require("../src/services/frontier/industryService");
  const { createSmartIndustryApi } = require("../src/_secondary/express/smartIndustryEndpoints");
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
  energy.setAssemblyEnergyConfig([
    { typeID: MINI_BERTH, energyRequired: 100 },
    { typeID: BERTH, energyRequired: 200 },
    { typeID: HEAVY_BERTH, energyRequired: 300 },
  ]);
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
    const ship = ok(inventory.createSpaceItemForCharacter(characterID, SYSTEM, MAUL, {
      position: { x, y: 200_000_000_000, z: 300_000_000_000 },
    }));
    ok(inventory.setActiveShipForCharacter(characterID, ship.itemID));
    const session: Record<string, any> = {
      characterID, charid: characterID, clientID: characterID, accountID: 1,
      corporationID: 1000442, solarsystemid: SYSTEM, solarsystemid2: SYSTEM,
      shipid: ship.itemID, shipID: ship.itemID, shipTypeID: MAUL,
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
  ok(fuel.writeNetworkNodeFuelState(node.itemID, { typeID: 77818, quantity: 1000, updatedAtMs: START }));
  const build = new DeploymentMgr();
  const rpc = new IndustryService();
  const profile = () => {
    const wire = build.Handle_get_local_shipyard_profile([], session);
    if (!wire) return null;
    const decoded = unwrapMarshalValue(wire);
    // The marshal helper bounds recursion. Unwrap each nested facility at its root.
    const facilityRows = wire.entries.find(([key]) => key === "facilities")[1].items;
    return { ...decoded, facilities: facilityRows.map(row => unwrapMarshalValue(row)) };
  };
  const place = (typeID = MINI_BERTH, offset = [1200, 0, 0]) =>
    build.Handle_build_deployable([typeID, offset, [0, 0, 0]], session);
  const ownItems = () => inventory.listOwnedItems(OWNER);
  const find = (id: number) => inventory.findItemById(id);

  assert.equal(inventory.getItemMetadata(RUNNER).published, false);
  config.clientBuild = 3693609;
  config.frontierLocalShipyardEnabled = true;
  assert.equal(profile(), null);
  assert.equal(blueprints.getBlueprintForFacility(MINI_BERTH, RUNNER_BLUEPRINT), null);
  const historicalMaulBlueprint = blueprints.getBlueprintForFacility(HEAVY_BERTH, MAUL_BLUEPRINT);
  assert.ok(historicalMaulBlueprint);
  assert.equal(blueprints.getBlueprintForFacility(BERTH, MAUL_BLUEPRINT), null);
  config.clientBuild = 3712181;
  config.frontierLocalShipyardEnabled = false;
  assert.equal(profile().build_enabled, false);
  assert.equal(profile().production_enabled, false);
  assert.deepEqual(profile().shelters, [SHELTER, HEAVY_SHELTER].map(facility_type_id =>
    ({ facility_type_id, build_enabled: false })));
  for (const typeID of [MINI_BERTH, BERTH, HEAVY_BERTH]) assert.throws(() => place(typeID));
  assert.equal(blueprints.getBlueprintForFacility(MINI_BERTH, RUNNER_BLUEPRINT), null);
  assert.equal(ownItems().some(row => row.typeID === MINI_BERTH_SITE), false);
  config.frontierLocalShipyardEnabled = true;
  const { facilities, shelters, ...legacyMiniBerthProfile } = profile();
  assert.deepEqual(shelters, [SHELTER, HEAVY_SHELTER].map(facility_type_id =>
    ({ facility_type_id, build_enabled: true })));
  const profilesByType = new Map<number, any>(facilities.map(row => [row.facility_type_id, row]));
  assert.deepEqual([...profilesByType.keys()].sort((a, b) => a - b), [MINI_BERTH, BERTH, HEAVY_BERTH]);
  const { blueprints: expandedMiniRecipes, ...miniBerthFlags } = profilesByType.get(MINI_BERTH);
  const legacyMiniRecipes = [REFLEX_BLUEPRINT, RUNNER_BLUEPRINT].map(blueprintID => {
    const { primary_type_id, ...recipe } = expandedMiniRecipes.find(row => row.blueprint_id === blueprintID);
    return recipe;
  });
  assert.deepEqual(legacyMiniBerthProfile, { ...miniBerthFlags, blueprints: legacyMiniRecipes });
  const retailTemplates = readStaticRows(TABLE.CREATION_TEMPLATES)
    .map(row => Number(row.typeID ?? row._key));
  assert.ok(NATIVE_CREATION_TYPES.every(typeID => retailTemplates.includes(typeID)));
  for (const [typeID, expectedOutputs] of Object.entries(LEGACY_RECIPE_OUTPUTS)) {
    const facility = profilesByType.get(Number(typeID));
    assert.equal(facility.build_enabled, true);
    assert.equal(facility.production_enabled, true);
    const legacyRecipes = facility.blueprints.filter(row => !NATIVE_CREATION_TYPES.includes(row.primary_type_id));
    assert.deepEqual(Object.fromEntries(legacyRecipes.map(row => [row.blueprint_id, row.primary_type_id])),
      expectedOutputs);
    for (const recipe of legacyRecipes) {
      assert.equal(recipe.outputs[recipe.primary_type_id].quantity_per_run, 1);
      assert.equal(blueprints.getBlueprintForFacility(Number(typeID), recipe.blueprint_id).content_hash,
        recipe.content_hash);
    }
  }
  // A legacy hull's template becoming available does not reassign its production tier.
  const retailTemplate = creationStaticData.getCreationTemplate;
  const conversion = t.mock.method(creationStaticData, "getCreationTemplate", typeID =>
    [REFLEX, MAUL].includes(Number(typeID)) ? { _key: Number(typeID), restrictions: [] } : retailTemplate(typeID));
  try {
    assert.ok(creationStaticData.getCreationTemplate(REFLEX));
    assert.ok(creationStaticData.getCreationTemplate(MAUL));
    assert.deepEqual(profile().facilities, facilities);
  } finally {
    conversion.mock.restore();
  }
  assert.throws(() => place(DEPLOYABLE_SHIPYARD_PROP));
  assert.throws(() => place(MINI_BERTH_SITE));
  assert.equal(blueprints.getBlueprintForFacility(MINI_BERTH, MAUL_BLUEPRINT), null);
  assert.equal(blueprints.getBlueprintForFacility(BERTH, 1234), null);
  assert.equal(blueprints.getBlueprintForFacility(HEAVY_BERTH, REFLEX_BLUEPRINT), null);
  assert.equal(blueprints.getBlueprintForFacility(HEAVY_BERTH, RUNNER_BLUEPRINT), null);
  for (const typeID of [BERTH, HEAVY_BERTH]) {
    assert.deepEqual(blueprints.getBlueprintForFacility(typeID, MAUL_BLUEPRINT), historicalMaulBlueprint);
  }

  const dapp = createSmartIndustryApi({
    auth: { authenticate: () => ({ success: true, data: { characterID: OWNER, walletAddress: "0x1", session } }) },
    readChain: request => ({ ...request, status: "disabled" }),
  });
  function grantCargo(typeID, quantity) {
    const result = ok(inventory.grantItemToCharacterLocation(OWNER, ship.itemID, CARGO_HOLD,
      Number(typeID), quantity, { singleton: 0 }));
    return result.items[0];
  }

  async function constructShipyard(typeID, siteTypeID, offset, cost, activationMs, radius) {
    const definition = deployment.getBuildDefinition(typeID);
    assert.equal(deployment.getFrontierAssemblyFootprintRadius(definition), radius);
    place(typeID, offset);
    const site = ownItems().find(row => row.typeID === siteTypeID);
    assert.ok(site);
    assert.equal(deployment.completeConstruction(site.itemID).errorMsg, "CONSTRUCTION_MATERIALS_INCOMPLETE");
    for (const [materialTypeID, quantity] of Object.entries(cost)) grantCargo(materialTypeID, quantity);
    assert.deepEqual(ok(deployment.depositItems(session, site.itemID, ship.itemID, cost)), cost);
    const facilityID = site.itemID;
    assert.equal(find(facilityID).typeID, typeID);
    assert.deepEqual(inventory.listContainerItems(OWNER, facilityID), []);
    assert.equal(deployment.completeConstruction(facilityID).data.alreadyComplete, true);
    const activationEnd = Date.now() + activationMs;
    assert.equal(deployment.readConstructionState(find(facilityID)).activationCompleteAtMs, activationEnd);
    assert.equal(industry.validateFacility(session, facilityID).errorMsg, "ASSEMBLY_ACTIVATING");
    setTestTime(activationEnd);
    ok(deployment.completeAssemblyActivation(facilityID, { session }));
    assert.equal(deployment.readConstructionState(find(facilityID)).assemblyStatus, deployment.ASSEMBLY_STATUS_OFFLINE);
    // The fixture has a powered local grid and uses the internal relay in place of a wallet signature.
    ok(deployment.requestAuthorizedAssemblyStateTransition(session, facilityID, deployment.ASSEMBLY_STATUS_ONLINE));
    const nativeRecipes = profilesByType.get(typeID).blueprints;
    const webRecipes = ok(await dapp.blueprints("test-token", facilityID)).blueprints;
    assert.deepEqual(Object.fromEntries(webRecipes.map(recipe => [recipe.blueprintID, recipe.blueprintHash])),
      Object.fromEntries(nativeRecipes.map(recipe => [recipe.blueprint_id, recipe.content_hash])));
    return facilityID;
  }

  const miniBerthID = await constructShipyard(MINI_BERTH, MINI_BERTH_SITE, [1200, 0, 0],
    { 84180: 5, 84182: 20, 84210: 10 }, 192_000, 250);
  const berthID = await constructShipyard(BERTH, BERTH_SITE, [-1500, 0, 0],
    { 89088: 1, 89089: 20 }, 1_440_000, 325);
  const heavyBerthID = await constructShipyard(HEAVY_BERTH, HEAVY_BERTH_SITE, [0, 2000, 0],
    { 89087: 1, 89089: 130 }, 2_880_000, 641);
  const guestDetails = unwrapMarshalValue(rpc.Handle_get_facility_details([miniBerthID], guest));
  assert.ok(guestDetails.job_lanes.length > 0);
  assert.ok(guestDetails.job_lanes.every(lane => lane.can_use === false && lane.can_manage === false));
  assert.throws(() => rpc.Handle_load_blueprint([miniBerthID, REFLEX_BLUEPRINT], guest));
  assert.throws(() => rpc.Handle_load_blueprint([miniBerthID, MAUL_BLUEPRINT], session));
  assert.throws(() => rpc.Handle_load_blueprint([berthID, 1234], session));
  assert.throws(() => rpc.Handle_load_blueprint([heavyBerthID, RUNNER_BLUEPRINT], session));

  async function buildHull(facilityID, blueprintID, outputTypeID, { rollback = false } = {}) {
    const facilityTypeID = find(facilityID).typeID;
    const native = unwrapMarshalValue(rpc.Handle_load_blueprint([facilityID, blueprintID], session));
    const recipe = blueprints.getBlueprintForFacility(facilityTypeID, blueprintID);
    const profileEntry = profilesByType.get(facilityTypeID).blueprints.find(row => row.blueprint_id === blueprintID);
    const { content_hash: profileHash, primary_type_id: primaryTypeID, ...profileRecipe } = profileEntry;
    assert.deepEqual(native, profileRecipe);
    assert.equal(primaryTypeID, outputTypeID);
    assert.equal(profileHash, recipe.content_hash);
    // MAUL's historical inputs exceed the active ship's hold. Stage repeat deposits in small lots.
    for (const slot of Object.values<any>(native.inputs)) {
      for (let remaining = slot.quantity_per_run; remaining > 0;) {
        const quantity = Math.min(remaining, 10);
        const item = grantCargo(slot.type_id, quantity);
        const usedVolume = inventory.listContainerItems(OWNER, ship.itemID, CARGO_HOLD)
          .reduce((total, row) => total + inventory.getInventoryItemUnitVolume(row) * row.stacksize, 0);
        assert.ok(usedVolume <= 20_800, "the local hauler can carry each material lot");
        await rpc.Handle_deposit_input_items([facilityID, { [item.itemID]: quantity }], session);
        remaining -= quantity;
      }
    }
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
      assert.deepEqual(ok(await dapp.blueprints("test-token", berthID)).blueprints, []);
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
      assert.equal(ok(await dapp.status("test-token", facilityID)).blueprintHash, profileHash);
    }
    return output;
  }

  async function withdrawHull(facilityID, output) {
    const outputTypeID = output.typeID;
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

  const regularMaul = await buildHull(berthID, MAUL_BLUEPRINT, MAUL);
  const heavyMaul = await buildHull(heavyBerthID, MAUL_BLUEPRINT, MAUL);
  assert.notEqual(regularMaul.itemID, heavyMaul.itemID);
  assert.equal(inventory.getInventoryItemUnitVolume(regularMaul), 10_000);
  assert.equal(inventory.getInventoryItemUnitVolume(heavyMaul), 10_000);

  function fixtureShelter(typeID, x, ownerID = OWNER, assemblyStatus = deployment.ASSEMBLY_STATUS_ONLINE) {
    const shelter = ok(inventory.createSpaceItemForCharacter(ownerID, SYSTEM, typeID, {
      position: { x: 100_000_000_000 + x, y: 200_000_000_000, z: 300_000_000_000 },
      customInfo: deployment._testing.writeConstructionState(null, {
        assemblyStatus, assemblyTypeID: typeID, ownerID, solarSystemID: SYSTEM, completedAtMs: Date.now(),
      }),
    }));
    ok(space.spawnDynamicInventoryEntity(SYSTEM, shelter.itemID, { broadcast: false }));
    return shelter.itemID;
  }
  const shelterID = fixtureShelter(SHELTER, 2600);
  const heavyShelterID = fixtureShelter(HEAVY_SHELTER, -3000);
  const foreignShelterID = fixtureShelter(SHELTER, -2200, GUEST);
  const farShelterID = fixtureShelter(SHELTER, 30_000);
  const offlineShelterID = fixtureShelter(SHELTER, 4100, OWNER, deployment.ASSEMBLY_STATUS_OFFLINE);
  const withdrawToShelter = async (facilityID, output, destinationID, flag = CARGO_HOLD, pilot = session) =>
    rpc.Handle_withdraw_output_items([facilityID, { [output.typeID]: 1 }, destinationID, flag], pilot);
  async function rejectShelterTransfer(facilityID, output, destinationID, reason, flag = CARGO_HOLD, pilot = session) {
    const stored = find(output.itemID);
    await assert.rejects(() => withdrawToShelter(facilityID, output, destinationID, flag, pilot), error => {
      assert.equal(error?.machoErrorResponse?.payload?.header?.[1]?.[0], reason, error.message);
      return true;
    });
    assert.deepEqual(find(output.itemID), stored);
  }
  async function deliverToShelter(facilityID, output, destinationID) {
    const result = await withdrawToShelter(facilityID, output, destinationID);
    assert.deepEqual(result.map(row => unwrapMarshalValue(row)), [{ [output.typeID]: 1 }, {}]);
    assert.deepEqual(industry.getFacilityItems(find(facilityID)).outputs, {});
    const stored = find(output.itemID);
    assert.equal(stored.locationID, destinationID);
    assert.equal(stored.flagID, CARGO_HOLD);
    assert.equal(stored.ownerID, OWNER);
    assert.equal(stored.typeID, output.typeID);
    assert.equal(stored.singleton, 0);
    assert.equal(stored.stacksize, 1);
    await rejectShelterTransfer(facilityID, output, destinationID, "IndustryInventoryError_NoItemsAvailable");
  }

  for (const destinationID of [foreignShelterID, farShelterID, offlineShelterID, heavyBerthID]) {
    await rejectShelterTransfer(berthID, regularMaul, destinationID, "IndustryInventoryError_InventoryNotFound");
  }
  await rejectShelterTransfer(berthID, regularMaul, shelterID, "IndustryInventoryError_InventoryNotFound", HANGAR);
  await rejectShelterTransfer(berthID, regularMaul, foreignShelterID, "IndustryError_FacilityAccessDenied",
    CARGO_HOLD, guest);
  const blockingStock = ok(inventory.grantItemToCharacterLocation(
    OWNER, shelterID, CARGO_HOLD, RUNNER, 240, { singleton: 0 },
  )).items[0];
  assert.equal(inventory.getInventoryItemUnitVolume(blockingStock) * blockingStock.stacksize, 120_000);
  await rejectShelterTransfer(berthID, regularMaul, shelterID, "IndustryInventoryError_NotEnoughCapacity");
  assert.deepEqual(find(blockingStock.itemID), blockingStock);
  ok(inventory.removeInventoryItem(blockingStock.itemID));
  const nonShipOutput = ok(inventory.grantItemToCharacterLocation(
    OWNER, berthID, industry.industryOutputFlagForLane(1), 84182, 1, { singleton: 0 },
  )).items[0];
  await rejectShelterTransfer(berthID, nonShipOutput, shelterID, "IndustryInventoryError_InvalidType");
  ok(inventory.removeInventoryItem(nonShipOutput.itemID));

  await deliverToShelter(berthID, regularMaul, shelterID);
  const shelterRunner = await buildHull(miniBerthID, RUNNER_BLUEPRINT, RUNNER);
  await deliverToShelter(miniBerthID, shelterRunner, shelterID);
  const reiver = await buildHull(berthID, REIVER_BLUEPRINT, REIVER);
  assert.equal(reiver.groupID, 5128);
  await deliverToShelter(berthID, reiver, shelterID);

  const reflexID = await withdrawHull(miniBerthID, await buildHull(miniBerthID, REFLEX_BLUEPRINT, REFLEX));
  const runnerID = await withdrawHull(miniBerthID, await buildHull(miniBerthID, RUNNER_BLUEPRINT, RUNNER, { rollback: true }));
  // Disabling new shipyard work leaves paid products available for delivery.
  await deliverToShelter(heavyBerthID, heavyMaul, heavyShelterID);
  const invBroker = new InvBroker();
  function bindInventory(itemID) {
    session.currentBoundObjectID = invBroker._extractBoundObjectId(
      invBroker.Handle_GetInventoryFromId([itemID], session, {}),
    );
    assert.ok(session.currentBoundObjectID);
  }
  assert.throws(() => invBroker.Handle_GetInventoryFromId([shelterID], guest, {}));
  bindInventory(heavyShelterID);
  assert.deepEqual(invBroker.Handle_List([CARGO_HOLD], session).items.map(row => row.fields.itemID), [heavyMaul.itemID]);
  assert.deepEqual(Object.fromEntries(invBroker.Handle_GetCapacity([CARGO_HOLD], session).args.entries), {
    capacity: 3_000_000,
    used: 10_000,
  });
  bindInventory(shelterID);
  const shelterStock = invBroker.Handle_List([CARGO_HOLD], session).items.map(row => row.fields.itemID);
  assert.deepEqual(new Set(shelterStock), new Set([regularMaul.itemID, shelterRunner.itemID, reiver.itemID]));
  const reiverVolume = inventory.getInventoryItemUnitVolume(reiver);
  assert.deepEqual(Object.fromEntries(invBroker.Handle_GetCapacity([CARGO_HOLD], session).args.entries), {
    capacity: 120_000,
    used: 10_500 + reiverVolume,
  });
  bindInventory(ship.itemID);
  assert.equal(invBroker.Handle_Add([reiver.itemID, shelterID], session, { flag: CARGO_HOLD }), reiver.itemID);
  assert.equal(find(reiver.itemID).locationID, ship.itemID);
  assert.equal(find(reiver.itemID).singleton, 0);
  ok(transitions.dockSession(session, STATION));
  session.currentBoundObjectID = invBroker._extractBoundObjectId(invBroker.Handle_GetInventory([STATION], session));
  assert.ok(session.currentBoundObjectID);
  assert.equal(invBroker.Handle_Add([reiver.itemID, ship.itemID], session, { flag: HANGAR }), reiver.itemID);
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
  assert.equal(restoredScene.getEntityByID(miniBerthID).typeID, MINI_BERTH);
  assert.equal(restoredScene.getEntityByID(berthID).typeID, BERTH);
  assert.equal(restoredScene.getEntityByID(heavyBerthID).typeID, HEAVY_BERTH);
  assert.equal(find(regularMaul.itemID).locationID, shelterID);
  assert.equal(find(shelterRunner.itemID).locationID, shelterID);
  assert.equal(find(heavyMaul.itemID).locationID, heavyShelterID);
  assert.equal(find(reiver.itemID).locationID, STATION);
  assert.equal(find(reiver.itemID).singleton, 0);
});
