import assert = require("node:assert/strict");
import test = require("node:test");

process.env.EVEJS_CLIENT_BUILD_PROFILE = "frontier-3712181";

const config = require("../src/config");
const database = require("../src/gameStore");
const inventory = require("../src/services/inventory/itemStore");
const deployment = require("../src/services/frontier/deploymentRuntime");
const propulsionRuntime = require("../src/services/frontier/smartAssemblyPropulsionRuntime");
const space = require("../src/space/runtime");
const { BALL_MODE } = require("../src/space/destiny/constants");
const { debugDescribeEntityBall } = require("../src/space/destiny/stream/ballEncoding");
const { buildCollisionImpactSnapshot } = require("../src/space/destiny/simulation/collisions");

const SYSTEM = 30_000_004;
const OWNER = 140_973_999;
const STORAGE_TYPE = 87_566;
const ZERO = { x: 0, y: 0, z: 0 };
const EAST = { x: 1, y: 0, z: 0 };
const SOURCE = { x: 10_000, y: 200_000_000_000 + 10_000, z: 300_000_000_000 + 10_000 };

function success(result) {
  assert.equal(result.success, true, result.errorMsg);
  return result.data;
}

function fixture(t, itemID: number, phase: string, position = SOURCE) {
  const previousScene = space.scenes.get(SYSTEM);
  const previousBuild = config.clientBuild;
  config.clientBuild = 3712181;
  const construction = {
    assemblyStatus: deployment.ASSEMBLY_STATUS_OFFLINE, assemblyTypeID: STORAGE_TYPE,
    ownerID: OWNER, solarSystemID: SYSTEM, createdAtMs: 1, completedAtMs: 2,
  };
  database.ensureTable("items");
  const item = inventory.buildInventoryItem({
    itemID, typeID: STORAGE_TYPE, ownerID: OWNER, locationID: SYSTEM, flagID: 0, singleton: 1,
    dunRotation: [0, 0, 0], spaceState: { systemID: SYSTEM, position, velocity: ZERO, mode: "STOP" },
    customInfo: JSON.stringify({ evejsFrontierConstruction: construction,
      evejsFrontierAssemblyRelocation: { phase, revision: 1 } }),
  });
  success(database.write("items", `/${itemID}`, item));
  success(database.flushAllSync());
  let scene;
  function loadScene() {
    inventory.resetInventoryStoreForTests();
    scene = new space._testing.SolarSystemScene(SYSTEM);
    space.scenes.set(SYSTEM, scene);
    assert.ok(scene.getEntityByID(itemID));
  }
  loadScene();
  t.after(() => {
    if (previousScene) space.scenes.set(SYSTEM, previousScene);
    else space.scenes.delete(SYSTEM);
    config.clientBuild = previousBuild;
    success(database.remove("items", `/${itemID}`));
    success(database.flushAllSync());
    inventory.resetInventoryStoreForTests();
  });

  return {
    loadScene,
    get scene() { return scene; },
    get body() { return scene.getEntityByID(itemID); },
    current() { return inventory.findItemById(itemID); },
    tick() { scene.tick(scene.lastWallclockTickAt + 100); },
    setPhase(next: string, revision: number, savePose = false) {
      success(inventory.updateInventoryItem(itemID, current => ({
        ...current,
        customInfo: JSON.stringify({ ...JSON.parse(current.customInfo),
          evejsFrontierAssemblyRelocation: { phase: next, revision } }),
        ...(savePose ? { spaceState: { ...current.spaceState,
          position: scene.getEntityByID(itemID).position, velocity: ZERO, mode: "STOP" } } : {}),
      }), { durable: true }));
      scene.applySmartAssemblyRelocation(itemID, { replacePose: savePose });
    },
  };
}

function bump(scene, body) {
  const mover = {
    itemID: 299_973_321, kind: "ship", mass: 1_000_000, maxVelocity: 300,
    velocity: { x: 60, y: 0, z: 0 },
  };
  const normal = { x: -1, y: 0, z: 0 };
  return space._testing.processSceneCollisionContactsForTesting(scene, [{
    mover, candidate: body,
    collision: { entityID: body.itemID, normal, startedOverlapping: false,
      impact: buildCollisionImpactSnapshot(mover, body, normal, body.collisionStatic) },
  }], scene.simTimeMs);
}

test("a released Smart Assembly takes collision impulses, checkpoints its live pose and freezes when anchoring", t => {
  const id = 299_973_320;
  const f = fixture(t, id, "anchored");
  const wire = () => debugDescribeEntityBall(f.body, { clientBuild: 3712181, compatibilityProfile: "frontier" }).summary;
  assert.equal(wire().modeCode, BALL_MODE.RIGID);
  assert.equal(bump(f.scene, f.body).pushed, 0);
  f.setPhase("unanchored", 2);
  assert.equal(wire().modeCode, BALL_MODE.STOP);
  assert.equal(wire().flags.isFree, true);
  assert.equal(f.body.mass, 142_500);
  assert.equal(bump(f.scene, f.body).pushed, 1);
  f.tick();
  assert.ok(f.body.position.x > SOURCE.x);
  assert.ok(f.current().spaceState.velocity.x > 0);

  f.tick();
  const movingPose = f.scene.getSmartAssemblyScenePose(id);
  f.setPhase("unanchored", 3);
  assert.deepEqual(f.body.position, movingPose.position, "a status revision must not snap the live pose");
  assert.deepEqual(f.body.velocity, movingPose.velocity);
  assert.equal(space.unloadSolarSystemScene(SYSTEM, { log: false, refreshStargates: false }).unloaded, true);
  f.loadScene();
  assert.deepEqual(f.body.position, movingPose.position);
  assert.deepEqual(f.body.velocity, movingPose.velocity);
  assert.equal(f.body.mode, "STOP");
  assert.equal(f.scene.getSmartAssemblyScenePose(id).throttle, 0);

  f.setPhase("anchoring", 4, true);
  assert.equal(wire().modeCode, BALL_MODE.RIGID);
  assert.equal(bump(f.scene, f.body).pushed, 0);
  f.tick();
  assert.deepEqual(f.body.position, movingPose.position);
  assert.deepEqual(f.body.velocity, ZERO);
});

test("a rejected fuel commit cannot move a released hull, and drifting stops at the public grid edge", t => {
  const id = 299_973_330;
  const source = { ...SOURCE, x: space._testing.PUBLIC_GRID_BOX_METERS - 1 };
  const f = fixture(t, id, "unanchored", source);
  const commit = t.mock.method(propulsionRuntime, "commitSmartAssemblyPropulsionStep", () => false);
  assert.equal(f.scene.setSmartAssemblyPropulsion(id, { ownerID: OWNER, revision: 1,
    throttle: 1, heading: { x: -1, y: 0, z: 0 }, maxVelocity: 100 }), true);
  f.tick();
  assert.equal(commit.mock.callCount(), 1);
  assert.ok(commit.mock.calls[0].arguments[3].position.x < source.x);
  assert.deepEqual(f.body.position, source);
  assert.deepEqual(f.body.velocity, ZERO);
  assert.equal(f.scene.getSmartAssemblyScenePose(id).throttle, 0);

  f.body.velocity = { ...EAST, x: 100 };
  const destination = { ...source, x: source.x + 5 };
  assert.notEqual(f.scene.getPublicGridClusterKeyForPosition(source), f.scene.getPublicGridClusterKeyForPosition(destination));
  f.tick();
  assert.deepEqual(f.body.position, source);
  assert.deepEqual(f.body.velocity, ZERO);
  assert.deepEqual(f.current().spaceState.position, source);
});
