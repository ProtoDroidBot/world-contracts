const assert = require("node:assert/strict");
const test = require("node:test");
const config = require("../src/config");
const spaceRuntime = require("../src/space/runtime");
const BeyonceService = require("../src/services/ship/beyonceService");
const { requiresInitialBallparkBind } = require("../src/services/ship/destinyCompatibility");
const { marshalEncode, marshalDecodeExact } = require("../src/network/tcp/utils/marshal");

const SYSTEM_ID = 30000004;
const SHIP_ID = 9988400000001;
const NODE_ID = 9988400000496;

function fixture(t, build = 3693609, profile = "frontier") {
  const previous = { clientBuild: config.clientBuild, clientCompatibilityProfile: config.clientCompatibilityProfile };
  const scene = new spaceRuntime._testing.SolarSystemScene(SYSTEM_ID);
  scene.system = { solarSystemID: SYSTEM_ID, constellationID: 20000001 };
  Object.assign(config, { clientBuild: build, clientCompatibilityProfile: profile });
  t.after(() => Object.assign(config, previous));
  const sent: any[] = [];
  const received: any[] = [];
  const failures: any[] = [];
  let localParkExists = false;
  const session = {
    compatibilityProfile: profile, characterID: 140000001, charid: 140000001,
    clientID: 1065450, shipid: SHIP_ID, shipID: SHIP_ID,
    solarsystemid: SYSTEM_ID, solarsystemid2: SYSTEM_ID, socket: { destroyed: false },
    _space: { systemID: SYSTEM_ID, shipID: SHIP_ID, beyonceBound: false, initialStateSent: false,
      deferInitialBallparkStateUntilBind: requiresInitialBallparkBind(profile, build),
      visibleDynamicEntityIDs: new Set(), visibleBubbleScopedStaticEntityIDs: new Set() },
    sendNotification(name, _id, payload) {
      sent.push([name, payload]);
      // Exact native Michelle._ApplyDestinyUpdate lines 619-620 drops these
      // notifications if AddBallpark has not yet assigned __bp.
      if (localParkExists) received.push([name, payload]);
      return true;
    },
  };
  const ship = { itemID: SHIP_ID, typeID: 670, ownerID: 140000001, singleton: 1,
    flagID: 0, locationID: SYSTEM_ID, itemName: "Bootstrap capsule",
    spaceState: { systemID: SYSTEM_ID, position: { x: 100, y: 200, z: 300 },
      velocity: { x: 0, y: 0, z: 0 }, mode: "STOP" } };
  const entity = spaceRuntime._testing.buildShipEntityForTesting(session, ship, SYSTEM_ID);
  const node = { ...entity, itemID: NODE_ID, typeID: 88092, kind: "structure",
    position: { x: 150, y: 200, z: 300 }, mode: "STOP", pilotCharacterID: 0, convexCollisionID: 0 };
  scene.sessions.set(session.characterID, session);
  t.mock.method(scene, "getShipEntityForSession", () => entity);
  t.mock.method(scene, "getVisibleDynamicEntitiesForSession", () => [entity, node]);
  t.mock.method(scene, "getVisibleStaticEntitiesForSession", () => []);
  t.mock.method(scene, "destroySessionAfterUnsafeDestinyDelivery", (_session, error) => failures.push(error));
  t.mock.method(spaceRuntime, "markBeyonceBound", value => scene.markBeyonceBound(value));
  t.mock.method(spaceRuntime, "ensureInitialBallpark", (value, options) => scene.ensureInitialBallpark(value, options));
  t.mock.method(spaceRuntime, "getSceneForSession", () => scene);
  t.mock.method(spaceRuntime, "recordSessionJumpTimingTrace", () => {});
  return { session, scene, sent, received, failures, service: new BeyonceService(),
    createLocalPark() { localParkExists = true; } };
}

function destinyActions(notifications) {
  return notifications.filter(([name]) => name === "DoDestinyUpdate")
    .flatMap(([, payload]) => payload[0].items.map(entry => entry[1][0]));
}

async function assertNativeBallparkBootstrap(t, build) {
  const f = fixture(t, build);
  await f.service.Handle_GetFormations([], f.session);
  assert.equal(f.session._space.beyonceBound, false);
  assert.deepEqual(f.sent, [], "configuration RPC must not send a snapshot that native Michelle drops");
  f.service.Handle_UpdateStateRequest([], f.session);
  assert.deepEqual(f.sent, [], "an early state request must not manufacture park readiness");
  f.service.Handle_MachoBindObject([SYSTEM_ID, ["GetFormations", []]], f.session);
  f.service.Handle_MachoBindObject([SYSTEM_ID + 1, null], f.session);
  f.service.Handle_MachoBindObject([String(SYSTEM_ID), null], f.session);
  assert.equal(f.session._space.beyonceBound, false);
  assert.deepEqual(f.sent, [], "inline configuration and unrelated system binds are not readiness signals");

  f.createLocalPark();
  f.service.Handle_MachoBindObject([SYSTEM_ID, null], f.session);
  assert.deepEqual(f.failures, []);
  assert.equal(f.session._space.beyonceBound, true);
  assert.equal(f.session._space.initialStateSent, true);
  assert.deepEqual(destinyActions(f.sent).slice(0, 2), ["AddBalls2", "SetState"]);
  assert.deepEqual(f.received, f.sent, "every bootstrap notification reaches an assigned local park");
  const decoded = f.sent.filter(([name]) => name === "DoDestinyUpdate")
    .flatMap(([, payload]) => {
      const wire = marshalDecodeExact(marshalEncode(payload, { compatibilityProfile: "frontier" }),
        { compatibilityProfile: "frontier" });
      return wire[0].items;
    });
  const keyval = decoded.find(entry => entry[1][0] === "SetState")[1][1][0];
  assert.equal(keyval.type, "objectex2");
  const state = new Map(keyval.header[1].entries);
  assert.equal(state.get("ego"), BigInt(SHIP_ID), "the zero-ego debug summary was only a KeyVal logger limitation");
  const crdata: any = state.get("crdata");
  assert.deepEqual(crdata.entries.map(([id]) => id), [BigInt(SHIP_ID), BigInt(NODE_ID)]);
  const body: any = state.get("state");
  assert.equal(body.length, 141 + 248 + 87);
  assert.equal(body.readBigInt64LE(141), BigInt(SHIP_ID));
  assert.equal(body.readBigInt64LE(141 + 248), BigInt(NODE_ID), "persisted user NetworkNode is retained in the native snapshot");
  await f.service.Handle_GetFormations([], f.session);
  f.service.Handle_MachoBindObject([SYSTEM_ID, null], f.session);
  assert.equal(destinyActions(f.sent).filter(name => name === "AddBalls2").length, 1);
  assert.equal(destinyActions(f.sent).filter(name => name === "SetState").length, 1);
}

for (const build of [3693609, 3712181, 3767371]) {
  test(`${build} waits for the native ballpark bind and sends one complete bootstrap`,
    t => assertNativeBallparkBootstrap(t, build));
}

test("the initial park bind policy selects only Frontier builds with the verified native ordering", () => {
  for (const build of [3693609, 3712181, 3767371]) {
    assert.equal(requiresInitialBallparkBind("frontier", build), true);
    assert.equal(requiresInitialBallparkBind("tranquility", build), false);
  }
  for (const build of [undefined, 3551616, 3640684, 3693608, 3693610, 3712180, 3712182, 3767370, 3767372]) {
    assert.equal(requiresInitialBallparkBind("frontier", build), false);
  }
});

test("historical GetFormations retains its bootstrap trigger", async t => {
  const f = fixture(t, 3640684);
  t.mock.method(spaceRuntime, "ensureInitialBallpark", session => {
    assert.equal(session._space.beyonceBound, true);
    return true;
  });
  await f.service.Handle_GetFormations([], f.session);
  assert.equal(f.session._space.beyonceBound, true);
  assert.equal(spaceRuntime.ensureInitialBallpark.mock.calls.length, 1);
});
