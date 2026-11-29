"use strict";

// Run with EVEJS_TEST_3712181_UNPUBLISHED_LEGACY=1 through the isolated runner
// against the exact 3712181 generated seed. Candidate hulls and engines are
// provisioned for qualification without exposing a player acquisition path.
const assert = require("node:assert/strict");
const path = require("node:path");
const test = require("node:test");

const SYSTEM = 30000004;
const STATION = 64000001;
const MAUL = 82430;
const LORHA = 82426;
const CHUMAQ = 81611;
const RUNNER = 84216;
const FLEGEL = 82431;
const HACKATHON_FLEGEL = 83930;
const UNSTABLE_FUEL = 77818;
const EU40_FUEL = 78516;
const START = 1700000000000;
const QUALIFICATIONS = [
  {
    facility: "Mini Berth",
    haulerTypeID: MAUL, haulerCapacity: 20_800, fuelTypeID: UNSTABLE_FUEL,
    candidates: [
      { typeID: 84213, name: "Crawler", groupID: 31, graphicID: 27630,
        packagedVolume: 500, cargo: 440, fuel: 150, speed: 250, slots: [2, 1, 1], engineTypeID: 77753 },
      { typeID: 77799, name: "Jauv", groupID: 237, graphicID: 26977,
        packagedVolume: 20_500, cargo: 520, fuel: 360, speed: 290, slots: [2, 2, 2], engineTypeID: 81846 },
    ],
  },
  {
    facility: "Mini Berth",
    haulerTypeID: LORHA, haulerCapacity: 6240, fuelTypeID: UNSTABLE_FUEL,
    candidates: [
      { typeID: 85036, name: "Explorer", groupID: 31, graphicID: 27371,
        packagedVolume: 500, cargo: 520, fuel: 230, speed: 400, slots: [1, 1, 0], engineTypeID: 77753 },
      { typeID: 87184, name: "Explorer", groupID: 31, graphicID: 27629,
        packagedVolume: 500, cargo: 520, fuel: 280, speed: 400, slots: [1, 0, 0], engineTypeID: 77753 },
      { typeID: 85156, name: "Forager", groupID: 31, graphicID: 28005,
        packagedVolume: 500, cargo: 1040, fuel: 120, speed: 350, slots: [1, 1, 2], engineTypeID: 77753 },
      { typeID: 85157, name: "Ant", groupID: 31, graphicID: 27836,
        packagedVolume: 500, cargo: 2000, fuel: 150, speed: 350, slots: [0, 1, 4], engineTypeID: 77753,
        brakeSeconds: 300, warpAlignmentSeconds: 180, reserveFuel: true },
    ],
  },
  {
    facility: "Berth",
    haulerTypeID: LORHA, haulerCapacity: 6240, fuelTypeID: EU40_FUEL,
    candidates: [
      { typeID: 81810, name: "Samoskyd-1", groupID: 25, graphicID: 27369,
        packagedVolume: 2500, cargo: 5720, fuel: 300, speed: 305, slots: [0, 2, 4], engineTypeID: 78490 },
      { typeID: 82427, name: "Harpia", groupID: 420, graphicID: 27402,
        packagedVolume: 5000, cargo: 3120, fuel: 1020, speed: 324, slots: [3, 4, 3], engineTypeID: 78490 },
      { typeID: 85158, name: "Usojnica", groupID: 25, graphicID: 27629,
        packagedVolume: 2500, cargo: 510, fuel: 150, speed: 350, slots: [2, 2, 2], engineTypeID: 78490,
        accelerationSeconds: 30, brakeSeconds: 520, warpAlignmentSeconds: 180, reserveFuel: true },
      { typeID: 82428, name: "Strix", groupID: 420, graphicID: 27403,
        packagedVolume: 5000, cargo: 4160, fuel: 1550, speed: 304, slots: [3, 5, 3], engineTypeID: 78490 },
    ],
  },
  {
    facility: "Berth and Heavy Berth",
    haulerTypeID: MAUL, haulerCapacity: 20_800, fuelTypeID: EU40_FUEL,
    candidates: [
      { typeID: FLEGEL, name: "Flegel", groupID: 26, graphicID: 27419,
        packagedVolume: 10_000, cargo: 31_200, fuel: 2860, speed: 275, slots: [0, 4, 4], engineTypeID: 78502 },
      { typeID: 81809, name: "Klinge", groupID: 26, graphicID: 27374,
        packagedVolume: 10_000, cargo: 31_200, fuel: 21_970, speed: 295, slots: [3, 5, 4], engineTypeID: 78502,
        accelerationSeconds: 20, brakeSeconds: 260 },
      { typeID: 81905, name: "Anser", groupID: 26, graphicID: 27406,
        packagedVolume: 10_000, cargo: 36_400, fuel: 7050, speed: 270, slots: [4, 4, 5], engineTypeID: 78502 },
      { typeID: HACKATHON_FLEGEL, name: "Hackathon Flegel", groupID: 26, graphicID: 27419,
        packagedVolume: 10_000, cargo: 15_000, fuel: 550, speed: 275, slots: [4, 4, 4], engineTypeID: 78502 },
    ],
  },
  {
    facility: "Heavy Berth",
    haulerTypeID: MAUL, haulerCapacity: 20_800, fuelTypeID: EU40_FUEL,
    candidates: [
      { typeID: 82483, name: "Axte", groupID: 419, graphicID: 27418,
        packagedVolume: 15_000, cargo: 33_800, fuel: 22_030, speed: 255, slots: [4, 6, 4], engineTypeID: 78508 },
    ],
  },
  {
    facility: "Heavy Berth",
    haulerTypeID: CHUMAQ, haulerCapacity: 312_000, fuelTypeID: EU40_FUEL,
    candidates: [
      { typeID: 81907, name: "Caruda", groupID: 27, graphicID: 27393,
        packagedVolume: 50_000, cargo: 54_600, fuel: 49_870, speed: 220, slots: [6, 6, 6], engineTypeID: 78508 },
      { typeID: 81906, name: "Grus", groupID: 27, graphicID: 27400,
        packagedVolume: 50_000, cargo: 286_000, fuel: 71_340, speed: 195, slots: [4, 6, 6], engineTypeID: 78508 },
    ],
  },
  {
    facility: "Berth prototype audit",
    haulerTypeID: LORHA, haulerCapacity: 6240, fuelTypeID: EU40_FUEL,
    candidates: [
      { typeID: 77746, name: "RVS ‘SOTA’", groupID: 25, graphicID: 27327,
        packagedVolume: 2500, cargo: 250, fuel: 100, speed: 570, slots: [4, 5, 5], engineTypeID: 78490,
        nativeCollision: false, skill: { typeID: 3327, level: 2 } },
    ],
  },
];

function ok(result, stage: string) {
  assert.equal(result.success, true, `${stage}: ${result.errorMsg}`);
  return result.data;
}

function distance(left, right) {
  return Math.hypot(left.x - right.x, left.y - right.y, left.z - right.z);
}

let nextOwnerID = 990371075;
for (const { facility, candidates, ...transport } of QUALIFICATIONS) {
  for (const candidate of candidates) {
    const ownerID = nextOwnerID++;
    test(`3712181 qualifies ${candidate.name} ${candidate.typeID} for ${facility}`, {
      skip: process.env.EVEJS_TEST_3712181_UNPUBLISHED_LEGACY !== "1",
    }, t => qualifyCandidate(t, { ...transport, ownerID, candidate }));
  }
}

function qualifyCandidate(t, { ownerID, haulerTypeID, haulerCapacity, fuelTypeID, candidate }) {
  const { typeID, name, groupID, graphicID, packagedVolume, cargo, fuel, slots, engineTypeID,
    accelerationSeconds = 15, brakeSeconds = 180, warpAlignmentSeconds = 90, reserveFuel = false,
    nativeCollision = true, skill } = candidate;
  t.mock.timers.enable({ apis: ["Date"], now: START });
  const config = require("../src/config");
  const database = require("../src/gameStore");
  const inventory = require("../src/services/inventory/itemStore");
  const fitting = require("../src/services/fitting/liveFittingState");
  const space = require("../src/space/runtime");
  const transitions = require("../src/space/transitions");
  const { getCreationTemplate, getCreationTemplateForItem } = require("../src/services/frontier/creationStaticData");
  const { readCreationState } = require("../src/services/frontier/creationRuntime");
  const { recipesAtFacility } = require("../src/services/frontier/digitalChemistry3712181Plan");
  const { chemistry3712181Catalog } = require("../src/services/frontier/digitalChemistry3712181Catalog");
  const { getShipFuelCharge } = require("../src/services/frontier/fuelTankRuntime");
  const { loadCollisionBundle } = require("../src/space/destiny/collision/collisionBundle");
  const ShipService = require("../src/services/ship/shipService");
  const DogmaService = require("../src/services/dogma/dogmaService");
  const InvBrokerService = require("../src/services/inventory/invBrokerService");
  const BeyonceService = require("../src/services/ship/beyonceService");
  const { CARGO_HOLD, HANGAR, ENGINE_SLOT } = inventory.ITEM_FLAGS;
  const snapshot = {
    clientBuild: config.clientBuild,
    clientCompatibilityProfile: config.clientCompatibilityProfile,
    frontierLocalShipyardEnabled: config.frontierLocalShipyardEnabled,
  };
  const previousScene = space.scenes.get(SYSTEM);
  Object.assign(config, { clientBuild: 3712181, clientCompatibilityProfile: "frontier",
    frontierLocalShipyardEnabled: true });
  t.after(() => {
    if (previousScene) space.scenes.set(SYSTEM, previousScene);
    else space.scenes.delete(SYSTEM);
    for (const item of inventory.listOwnedItems(ownerID)) inventory.removeInventoryItem(item.itemID, { removeContents: true });
    database.remove("characters", String(ownerID));
    Object.assign(config, snapshot);
  });
  const baseline = process.env.EVEJS_TEST_STORE_BASELINE_ROOT;
  assert.ok(baseline, "the qualification needs the exact generated seed and its collision asset");
  const collision = loadCollisionBundle(path.join(baseline, "assets", "collision", "bundle.collision"));
  ok(database.write("characters", String(ownerID), {
    characterID: ownerID, accountId: 1, characterName: "Isolated legacy candidates",
    corporationID: 1000442, solarSystemID: SYSTEM, stationID: STATION,
  }, { transient: true }), "create owner");

  let scene = new space._testing.SolarSystemScene(SYSTEM);
  space.scenes.set(SYSTEM, scene);
  function makeSession(shipID = 0, stationID: number | null = STATION): Record<string, any> {
    return {
      characterID: ownerID, charid: ownerID, clientID: ownerID, accountID: 1, corporationID: 1000442,
      solarsystemid: SYSTEM, solarsystemid2: SYSTEM, shipid: shipID, shipID,
      stationid: stationID, stationid2: stationID, stationID,
      compatibilityProfile: "frontier", clientBuild: 3712181,
      socket: { destroyed: false, destroy() { this.destroyed = true; } },
      sendNotification() { return true; }, sendSessionChange() { return true; },
    };
  }
  let session = makeSession();
  const ship = new ShipService();
  const dogma = new DogmaService();
  const broker = new InvBrokerService();
  const controls = new BeyonceService();
  const find = itemID => inventory.findItemById(itemID);
  const enabledOutputs = [88069, 88070, 88071].flatMap(facilityTypeID =>
    recipesAtFacility(chemistry3712181Catalog, facilityTypeID).flatMap(recipe => recipe.outputs.map(output => output.typeID)));
  assert.ok(enabledOutputs.includes(RUNNER), "existing opt-in recipes are visible during the qualification");

  function assertFlegelConversionBoundary(hull) {
    const { LEGACY_SHIP_CREATION_REVISION_KEY, getLegacyShipCreationCandidate } =
      require("../src/services/frontier/reflexCreationCandidate");
    const flegel = getLegacyShipCreationCandidate(FLEGEL);
    assert.equal(flegel.template._key, FLEGEL);
    assert.equal(getLegacyShipCreationCandidate(HACKATHON_FLEGEL).template._key, HACKATHON_FLEGEL);
    assert.equal(inventory.getItemMetadata(HACKATHON_FLEGEL).name, "Hackathon Flegel");
    assert.ok(!enabledOutputs.includes(HACKATHON_FLEGEL));
    const withRevision = revision => ({
      ...hull, customInfo: JSON.stringify({ [LEGACY_SHIP_CREATION_REVISION_KEY]: revision }),
    });
    assert.equal(getCreationTemplateForItem(withRevision(flegel.revision))._key, FLEGEL);
    assert.equal(getCreationTemplateForItem(withRevision(flegel.revision + 1)), null);
  }

  function readyForFlight() {
    Object.assign(session._space, { beyonceBound: true, initialStateSent: true,
      initialBallparkClockSynced: true, initialBallparkVisualsSent: true });
    return scene.getShipEntityForSession(session);
  }
  function tick() {
    const next = Date.now() + 1000;
    t.mock.timers.setTime(next);
    scene.tick(next);
  }
  function tickUntil(predicate, seconds = 90) {
    for (let step = 0; step < seconds && !predicate(); step++) tick();
    return predicate();
  }
  function speed(entity) {
    return Math.hypot(entity.velocity.x, entity.velocity.y, entity.velocity.z);
  }
  function grant(typeID, singleton = 0, quantity = 1) {
    return ok(inventory.grantItemToCharacterLocation(ownerID, STATION, HANGAR, typeID, quantity, { singleton }),
      `grant ${typeID}`).items[0];
  }
  function bindInventory(result) {
    session.currentBoundObjectID = broker._extractBoundObjectId(result);
    assert.ok(session.currentBoundObjectID);
  }
  let reserveFuelItemID = 0;
  function warp(entity, point, label) {
    const refillQuantity = Math.floor(fuel - getShipFuelCharge(entity));
    if (reserveFuelItemID && refillQuantity > 0) {
      const supplyBefore = find(reserveFuelItemID).stacksize;
      assert.equal(dogma.Handle_LoadFuel(
        [entity.itemID, fuelTypeID, refillQuantity, [reserveFuelItemID], entity.itemID], session,
      ), null);
      assert.equal(find(reserveFuelItemID).stacksize, supplyBefore - refillQuantity);
      assert.ok(getShipFuelCharge(entity) >= fuel - 1);
    }
    const capacitorBefore = scene.getShipCapacitorState(session).amount;
    const fuelBefore = getShipFuelCharge(entity);
    ok(space.warpToPoint(session, point), label);
    assert.ok(entity.pendingWarp, `${label}: accepted as a real warp`);
    const enteredWarp = tickUntil(() => Boolean(entity.warpState) && !entity.pendingWarp, warpAlignmentSeconds);
    assert.ok(enteredWarp, `${label}: alignment entered warp (fuel ${getShipFuelCharge(entity)}/${fuelBefore})`);
    assert.ok(scene.getShipCapacitorState(session).amount < capacitorBefore, `${label}: capacitor debit`);
    assert.ok(tickUntil(() => !entity.warpState && !entity.pendingWarp), `${label}: landed`);
    assert.ok(distance(entity.position, point) < 500, `${label}: reached the specified coordinates`);
    assert.ok(getShipFuelCharge(entity) < fuelBefore, `${label}: propulsion fuel debit`);
  }

  const hauler = grant(haulerTypeID, 1);
  assert.equal(inventory.getItemMetadata(haulerTypeID).published, true);
  const metadata = inventory.getItemMetadata(typeID);
  assert.equal(metadata.name, name);
  assert.equal(metadata.groupID, groupID);
  assert.equal(metadata.categoryID, 6);
  assert.equal(metadata.graphicID, graphicID);
  assert.equal(metadata.published, false);
  assert.equal(collision.getMetadata(graphicID)?.boundingRadius > 0, nativeCollision, `${name}: native collision`);
  assert.equal(getCreationTemplate(typeID), null);
  assert.ok(!enabledOutputs.includes(typeID), `${name}: qualification adds no recipe`);
  const count = fitting.getShipSlotCounts(typeID);
  assert.deepEqual([count.high, count.med, count.low], slots);
  assert.equal(count.engine, 1);
  if (skill) {
    assert.deepEqual(fitting.getRequiredSkillRequirements(typeID), [{ skillTypeID: skill.typeID, level: skill.level }]);
    const { grantCharacterSkillLevels } = require("../src/services/skills/skillState");
    grantCharacterSkillLevels(ownerID, [skill]);
  }

  const packaged = grant(typeID);
  const itemID = packaged.itemID;
  assert.equal(packaged.singleton, 0);
  assert.equal(getCreationTemplateForItem(packaged), null);
  assert.equal(inventory.getInventoryItemUnitVolume(packaged), packagedVolume);
  assert.ok(ship.Handle_ActivateShip([hauler.itemID], session, {}));
  bindInventory(broker.Handle_GetInventoryFromId([hauler.itemID], session, {}));
  assert.equal(broker.Handle_Add([itemID, STATION], session, { flag: CARGO_HOLD }), itemID);
  assert.deepEqual(Object.fromEntries(broker.Handle_GetCapacity([CARGO_HOLD], session).args.entries), {
    capacity: haulerCapacity,
    used: packagedVolume,
  });
  assert.equal(find(itemID).locationID, hauler.itemID);
  assert.equal(find(itemID).singleton, 0);
  bindInventory(broker.Handle_GetInventory([STATION], session));
  assert.equal(broker.Handle_Add([itemID, hauler.itemID], session, { flag: HANGAR }), itemID);
  assert.equal(find(itemID).locationID, STATION);
  assert.equal(ship.Handle_AssembleShip([[itemID]], session, {})[0].items.length, 1);
  assert.equal(find(itemID).singleton, 1);
  assert.equal(find(itemID).typeID, typeID);
  assert.equal(getCreationTemplateForItem(find(itemID)), null);
  assert.equal(readCreationState(find(itemID)), null);
  assert.deepEqual(inventory.listContainerItems(ownerID, itemID), []);
  if (typeID === FLEGEL) assertFlegelConversionBoundary(find(itemID));
  assert.ok(ship.Handle_ActivateShip([itemID], session, {}));

  const engine = grant(engineTypeID);
  bindInventory(broker.Handle_GetInventoryFromId([itemID], session, {}));
  assert.equal(broker.Handle_Add([engine.itemID, STATION], session, { flag: 0, qty: 1 }), engine.itemID);
  assert.equal(find(engine.itemID).locationID, itemID);
  assert.equal(find(engine.itemID).flagID, ENGINE_SLOT);
  assert.equal(find(engine.itemID).moduleState.online, true);
  if (fuelTypeID === EU40_FUEL) {
    const source = grant(fuelTypeID, 0, fuel);
    assert.equal(dogma.Handle_LoadFuel([itemID, fuelTypeID, fuel, [source.itemID], STATION], session), null);
    assert.equal(find(source.itemID), null);
  } else {
    assert.equal(dogma.Handle_LoadFuel([itemID, fuelTypeID, fuel], session), null);
  }
  assert.equal(getShipFuelCharge(find(itemID)), fuel);
  if (reserveFuel) {
    const extraFuel = ok(inventory.grantItemToCharacterLocation(
      ownerID, STATION, HANGAR, fuelTypeID, fuel * 3, { singleton: 0, forceNewStack: true },
    ), "provision ordinary reserve fuel").items[0];
    assert.equal(broker.Handle_Add([extraFuel.itemID, STATION], session, { flag: CARGO_HOLD }), extraFuel.itemID);
    assert.equal(find(extraFuel.itemID).locationID, itemID);
    reserveFuelItemID = extraFuel.itemID;
  }

  ok(transitions.undockSession(session), `${name} undock`);
  let entity = readyForFlight();
  assert.equal(entity.itemID, itemID);
  assert.equal(entity.typeID, typeID);
  assert.equal(entity.maxVelocity, candidate.speed);
  assert.equal(entity.passiveDerivedState.cargoCapacity, cargo);
  const undockPosition = { ...entity.position };
  controls.Handle_CmdSetHeading([[1, 0, 0]], session);
  controls.Handle_CmdSetSpeedFraction([1], session);
  assert.ok(tickUntil(() => speed(entity) > 100 && distance(entity.position, undockPosition) > 100, accelerationSeconds),
    `${name} accelerates and moves on a heading`);
  assert.ok(speed(entity) <= candidate.speed);
  controls.Handle_CmdStop([], session);
  assert.equal(entity.mode, "STOP");
  assert.ok(tickUntil(() => speed(entity) < 0.01, brakeSeconds), `${name} brakes to a stop`);
  warp(entity, { ...undockPosition, x: undockPosition.x + 2_000_000 }, `${name} outbound warp`);

  ok(space.persistSessionShipState(session), `${name} save`);
  ok(database.flushAllSync(), `${name} flush`);
  const saved = structuredClone(find(itemID));
  scene = new space._testing.SolarSystemScene(SYSTEM);
  space.scenes.set(SYSTEM, scene);
  session = makeSession(itemID, null);
  assert.equal(transitions.restoreSpaceSession(session), true);
  entity = readyForFlight();
  assert.equal(entity.itemID, itemID);
  assert.equal(entity.typeID, typeID);
  assert.deepEqual(entity.position, saved.spaceState.position);
  assert.equal(getShipFuelCharge(entity), getShipFuelCharge(saved));
  assert.equal(find(engine.itemID).locationID, itemID);
  assert.equal(find(engine.itemID).moduleState.online, true);

  warp(entity, undockPosition, `${name} return warp`);
  assert.ok(space.canDockAtStation(session, STATION), `${name} is eligible to dock at its origin station`);
  assert.ok(controls.Handle_CmdDock([STATION], session));
  assert.ok(tickUntil(() => Number(session.stationid2 || session.stationid) === STATION), `${name} docked`);
  assert.equal(find(itemID).locationID, STATION);
  assert.equal(find(itemID).flagID, HANGAR);
  assert.equal(find(itemID).typeID, typeID);
  assert.equal(getCreationTemplateForItem(find(itemID)), null);
}
