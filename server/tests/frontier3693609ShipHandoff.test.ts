const test = require("node:test");
const assert = require("node:assert/strict");
const { deserialize, serialize } = require("node:v8");
const { buildSameSceneShipBoardingHandoffPlan } = require("../src/space/destiny/presentation/shipBoarding");
const handoff = require("../src/space/destiny/delivery/sameSceneShipHandoff");
const { DESTINY_CONTRACTS } = require("../src/space/destiny/authority/destinyContracts");

const previous = { itemID: 9988400000001, maxVelocity: 150, inertia: 20 };
const boarded = { itemID: 9988400000616, maxVelocity: 200, inertia: 1 };
const target = { compatibilityProfile: "frontier", clientBuild: 3693609 };
const clone = value => deserialize(serialize(value));

function plan(options: Record<string, any> = {}) {
  return buildSameSceneShipBoardingHandoffPlan({ previousEntity: previous, boardedEntity: boarded,
    buildSlimItemObject: () => null, stampOverride: 123, ...target, ...options });
}

function proofFixture(sendOptions) {
  const session = { _space: {} };
  const scope = handoff.createSameSceneShipHandoffDeliveryScope(session, sendOptions);
  const bound = handoff.bindSameSceneShipHandoffDeliveryScope(sendOptions, scope);
  return { session, scope, bound, record(updates) {
    return handoff.recordSameSceneShipHandoffTransactionProof({ deliveryTransaction: bound._deliveryTransaction,
      finalStamp: 123, originalStamp: 123, sendOptions: bound, updates });
  } };
}

test("exact369 null-slim handoff accepts only its immutable seven actions in one live generation", () => {
  const value = plan();
  assert.deepEqual(value.updates.map(update => update.payload[0]), ["SetBallInteractive", "Stop", "SetMaxSpeed",
    "SetBallAgility", "SetBallInteractive", "SetMaxSpeed", "SetBallAgility"]);
  assert.equal(value.followingRemoval, undefined);
  assert.equal(handoff.hasSameSceneShipHandoffCapability(value.sendOptions), true);
  const fixture = proofFixture(value.sendOptions);
  assert.equal(fixture.record(clone(value.updates)), false, "a value-equal copy cannot substitute authored payload identities");
  assert.equal(fixture.record(value.updates), true);
  assert.equal(fixture.record(value.updates), false, "the same transaction cannot mint a second handoff proof");
  const replaced = proofFixture(value.sendOptions);
  replaced.session._space = {};
  assert.equal(replaced.record(value.updates), false, "a replaced session generation invalidates the scope");
  assert.throws(() => handoff.buildFollowingTeardownSendOptions({ afterStamp: 123,
    entityID: previous.itemID, handoffSendOptions: value.sendOptions }), /retains the previous capsule/);
  assert.throws(() => plan({ includeFollowingRemoval: true }), /retains the previous capsule/);
});

test("target handoff rejects missing, extra, reordered or differently occupied/entity-authored actions", () => {
  const genuine = plan();
  const base = genuine.updates;
  const mutations = [
    updates => updates.pop(),
    updates => updates.push(clone(updates[6])),
    updates => { [updates[2], updates[3]] = [updates[3], updates[2]]; },
    updates => { updates[1].payload[1][0] = boarded.itemID; },
    updates => { updates[4].payload[1][0] = previous.itemID; },
    updates => { updates[0].payload[1][1] = 1; },
    updates => { updates[4].payload[1][1] = 0; },
    updates => { updates[6].stamp = 124; },
  ];
  for (const mutate of mutations) {
    const updates = clone(base); mutate(updates);
    let options;
    try {
      options = handoff.buildSameSceneShipHandoffSendOptions({}, { ...target, stamp: 123,
        previousEntityID: previous.itemID, boardedEntityID: boarded.itemID, updates });
    } catch (error) {
      assert.match(error.message, /exact immutable authored actions/);
      continue;
    }
    assert.equal(proofFixture(options).record(updates), false);
  }
  for (const clientBuild of [3640684, 3693608, 3693610]) {
    const updates = clone(base);
    const options = handoff.buildSameSceneShipHandoffSendOptions({}, { ...target, clientBuild, stamp: 123,
      previousEntityID: previous.itemID, boardedEntityID: boarded.itemID, updates });
    assert.equal(proofFixture(options).record(updates), false, "seven actions never relax another build's ten-action contract");
  }
});

test("legacy ten-action handoff retains its exact one-use following-capsule teardown authorization", () => {
  const value = plan({ compatibilityProfile: "tranquility", clientBuild: 3640684,
    buildSlimItemObject: entity => ({ itemID: entity.itemID }), includeFollowingRemoval: true });
  assert.equal(value.updates.length, 10);
  assert.equal(value.updates.filter(update => update.payload[0] === "OnSlimItemChange").length, 3);
  const fixture = proofFixture(value.sendOptions);
  assert.equal(fixture.record(value.updates), true);
  const options = handoff.bindSameSceneShipHandoffDeliveryScope(value.followingRemoval.sendOptions, fixture.scope);
  assert.equal(options.destinyAuthorityContract, DESTINY_CONTRACTS.DESTRUCTION_TEARDOWN);
  const details = { deliveryTransaction: options._deliveryTransaction, originalStamp: 124,
    previousLastSentDestinyStamp: 123, sendOptions: options,
    updates: [{ stamp: 124, payload: ["RemoveBalls", [{ type: "list", items: [previous.itemID] }]] }] };
  assert.equal(handoff.authorizeFollowingTeardownTransaction({ ...details,
    updates: [{ stamp: 124, payload: ["RemoveBalls", [{ type: "list", items: [boarded.itemID] }]] }] }), false);
  assert.equal(handoff.authorizeFollowingTeardownTransaction(details), true);
  assert.equal(handoff.authorizeFollowingTeardownTransaction(details), false, "following teardown remains one-use");
});
