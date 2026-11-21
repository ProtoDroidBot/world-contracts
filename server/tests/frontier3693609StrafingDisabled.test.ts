const assert = require("node:assert/strict");
const test = require("node:test");
const { isCustomStrafingDisabled, isStrafeEnabledForProfile } = require("../src/services/ship/strafeCompatibility");
const { createMovementManualFlightCommands } = require("../src/space/destiny/commands/manualFlightCommands");
const { createDestinyMovementSimulator } = require("../src/space/destiny/simulation/movement");
const { clearTrackingState } = require("../src/space/destiny/simulation/motionState");
const { buildSetStateBuffer } = require("../src/space/destiny/stream/statePayloads");
const { buildGlobalConfigEntries } = require("../src/services/machoNet/globalConfig");
const config = require("../src/config");
const spaceRuntime = require("../src/space/runtime");
const BeyonceService = require("../src/services/ship/beyonceService");
const target = { clientBuild: 3693609, clientCompatibilityProfile: "frontier", strafeEnabled: true };
const vector = value => ({ x: value?.x || 0, y: value?.y || 0, z: value?.z || 0 });
const sourceEntity = () => ({ itemID: 9988400000001, kind: "ship", mode: "GOTO", manualFlightActive: true,
  manualStrafingThrust: { x: 10, y: -20, z: 0 }, manualPitchRate: 0.2, manualYawRate: 0.3,
  manualRollRate: 0.4, manualBrakeFraction: 0.5, manualRoll: 0.6, manualHeading: { x: 1, y: 0, z: 0 },
  position: { x: 100, y: 200, z: 300 }, velocity: { x: 4, y: 5, z: 6 }, direction: { x: 1, y: 0, z: 0 },
  maxVelocity: 150, agilitySeconds: 1, radius: 2, mass: 50000, speedFraction: 0.5 });

function selectConfig(t, build) {
  const previous = { clientBuild: config.clientBuild, clientCompatibilityProfile: config.clientCompatibilityProfile, strafeEnabled: config.strafeEnabled };
  Object.assign(config, target, { clientBuild: build });
  t.after(() => Object.assign(config, previous));
}

test("3693609 strafing is disabled independently of the operator flag and advertised as disabled", () => {
  assert.equal(isCustomStrafingDisabled(target), true);
  assert.equal(isStrafeEnabledForProfile(target), false);
  assert.equal(new Map(buildGlobalConfigEntries(target)).get("strafe_enabled"), "0");
  for (const clientBuild of [undefined, 3640684, 3551616, 3693608, 3693610]) {
    const historical = { ...target, clientBuild };
    assert.equal(isCustomStrafingDisabled(historical), false);
    assert.equal(isStrafeEnabledForProfile(historical), true);
    assert.equal(new Map(buildGlobalConfigEntries(historical)).get("strafe_enabled"), "1");
    assert.equal(isStrafeEnabledForProfile({ ...historical, strafeEnabled: false }), false);
  }
  assert.equal(isCustomStrafingDisabled({ ...target, clientCompatibilityProfile: "tranquility" }), false);
});

test("3693609 custom strafe command does not obtain or mutate an entity, persist, trace or emit an action", () => {
  const entity = sourceEntity();
  const before = structuredClone(entity);
  const fail = () => { throw new Error("disabled strafe must not touch movement authority"); };
  const commands = createMovementManualFlightCommands({ getRuntimeConfig: () => target,
    persistShipEntity: fail, clearTrackingState: fail, armMovementTrace: fail });
  const runtime = { getShipEntityForSession: fail, broadcastPilotCommandMovementUpdates: fail };
  assert.equal(commands.setStrafingThrust(runtime, {}, [50, -50, 0]), false);
  assert.equal(commands.setStrafingThrust(runtime, {}, [0, 0, 0]), false);
  assert.deepEqual(entity, before);
});

test("historical custom strafe retains its authoritative mutation and canonical action", () => {
  const entity = sourceEntity();
  const sent = [], persisted = [];
  const commands = createMovementManualFlightCommands({ getRuntimeConfig: () => ({ ...target, clientBuild: 3640684 }),
    cloneVector: vector, clamp: (v, min, max) => Math.max(min, Math.min(max, v)), clearTrackingState,
    normalizeVector: vector, addVectors: (a, b) => ({ x: a.x + b.x, y: a.y + b.y, z: a.z + b.z }),
    scaleVector: (v, n) => ({ x: v.x * n, y: v.y * n, z: v.z * n }),
    toFiniteNumber: (v, fallback = 0) => Number.isFinite(Number(v)) ? Number(v) : fallback,
    persistShipEntity: value => persisted.push(value), armMovementTrace() {}, summarizeVector: vector,
    roundNumber: v => v, DEFAULT_RIGHT: { x: 1, y: 0, z: 0 } });
  const runtime = { getShipEntityForSession: () => entity, getCurrentSimTimeMs: () => 1,
    getHistorySafeSessionDestinyStamp: () => 2, broadcastPilotCommandMovementUpdates: (_s, actions) => sent.push(...actions),
    scheduleWatcherMovementAnchor() {} };
  assert.equal(commands.setStrafingThrust(runtime, {}, [10, -10, 0]), true);
  assert.deepEqual(entity.manualStrafingThrust, { x: 10, y: -10, z: 0 });
  assert.equal(entity.manualPitchRate, 0.2);
  assert.equal(persisted.length, 1);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].payload[0], "SetStrafingThrust");
  assert.equal(sent[0].payload[1].length, 4);
});

test("3693609 simulation ignores stale custom thrust without altering other state", () => {
  const entity = sourceEntity();
  const before = structuredClone(entity);
  const simulator = createDestinyMovementSimulator({ getRuntimeConfig: () => target });
  assert.equal(simulator.applyManualStrafingThrust(entity, 10), false);
  assert.deepEqual(entity, before);
});

test("3693609 runtime/RPC entry points refuse custom strafe before scene or movement side effects", t => {
  selectConfig(t, 3693609);
  const calls = [];
  t.mock.method(spaceRuntime, "getSceneForSession", () => { throw new Error("disabled strafe must not acquire a scene"); });
  assert.equal(spaceRuntime.setStrafingThrust({}, [10, 20, 0]), false);
  t.mock.method(spaceRuntime, "setStrafingThrust", (...args) => { calls.push(args); return true; });
  const session = { characterID: 140000001 };
  assert.equal(BeyonceService.prototype.Handle_CmdSetStrafingThrust.call({}, [[10, 20, 0]], session), null);
  assert.equal(calls.length, 0);
  config.clientBuild = 3640684;
  BeyonceService.prototype.Handle_CmdSetStrafingThrust.call({}, [[10, 20, 30]], session);
  assert.deepEqual(calls, [[session, [10, 20, 0]]], "historical RPC still forwards its clamped two-axis request");
});

test("3693609 hydration/save projection clears only custom thrust and bootstraps zero native thrust vectors", t => {
  selectConfig(t, 3693609);
  const source = sourceEntity();
  const before = structuredClone(source);
  const restored = spaceRuntime._testing.persistedManualFlightStateForTesting(source, "GOTO");
  assert.deepEqual(restored.manualStrafingThrust, { x: 0, y: 0, z: 0 });
  config.clientBuild = 3640684;
  const historical = spaceRuntime._testing.persistedManualFlightStateForTesting(source, "GOTO");
  assert.deepEqual(historical.manualStrafingThrust, source.manualStrafingThrust);
  assert.deepEqual({ ...restored, manualStrafingThrust: historical.manualStrafingThrust }, historical,
    "pitch/yaw/roll/brake/heading survive the targeted reset");
  assert.deepEqual(source, before, "projection never modifies a live entity or stored record");
  const state = buildSetStateBuffer(1, [{ ...source, appliedStrafingThrust: { x: 7, y: 8, z: 9 } }],
    { compatibilityProfile: "frontier", clientBuild: 3693609 });
  assert.equal(state.length, 141 + 276);
  assert.deepEqual([147, 155, 163, 171, 179, 187].map(at => state.readDoubleLE(141 + at)), [0, 0, 0, 0, 0, 0]);
  assert.deepEqual([115, 123, 131].map(at => state.readDoubleLE(141 + at)), [4, 5, 6], "existing velocity is preserved");
});
