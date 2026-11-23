const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const vm = require("node:vm");
const test = require("node:test");
const { encodeEntityBall, encodeFrontierFreeBall, encodeFrontierRigidBall } = require("../src/space/destiny/stream/ballEncoding");
const { buildSetStateBuffer, buildAddBallsStateBuffer, encodeStateHeader, restampEncodedStateBuffer } = require("../src/space/destiny/stream/statePayloads");
const { FRONTIER_3693609_NATIVE_SHA256, usesFrontier3693609WireProfile, usesFrontierNativeDestinyWireProfile } = require("../src/space/destiny/stream/frontier3693609WireProfile");
const target = { compatibilityProfile: "frontier", clientBuild: 3693609, simFileTime: 134389651277720000n, tickIntervalMs: 1000 };
const station = { itemID: 64000001, kind: "station", typeID: 85226, radius: 33811,
  position: { x: 442225030434.5094, y: 25474265999.004036, z: -239758521911.4637 } };
const ego = { itemID: 9988400000001, kind: "ship", typeID: 670, pilotCharacterID: 140000001, radius: 2,
  position: { x: 442225060434.5094, y: 25474265999.004036, z: -239758521911.4637 }, mass: 50000,
  corporationID: 1000442, allianceID: 0, mode: "STOP", maxVelocity: 150, inertia: 20,
  speedFraction: 0, direction: { x: 1, y: 0, z: 0 } };

test("3693609 emits the exact native 141-byte state preamble and preserves header restamping", () => {
  assert.equal(FRONTIER_3693609_NATIVE_SHA256, "5367befd73c9bcaddb7c2471fee2a3e87d8d87d58a5ac95df70c84fc0b87f780");
  const header = encodeStateHeader(0, 1794491688, target);
  assert.equal(header.length, 141);
  assert.equal(header.readUInt8(0), 0);
  assert.equal(header.readUInt32LE(1), 1794491688);
  assert.equal(header.readBigInt64LE(5), target.simFileTime);
  assert.equal(header.readUInt32LE(13), 1000);
  assert.deepEqual([17, 25, 33].map(at => header.readDoubleLE(at)), [1, 0, 1]);
  assert.equal(header.readInt32LE(41), 1, "autoBankEnabled is a four-byte bool");
  assert.deepEqual(Array.from({ length: 12 }, (_, index) => header.readDoubleLE(45 + 8 * index)),
    [1.5009831567151233, 1, 1, 0.53, 1, 0, 0.4, 0.4, 0, 1, 1, 0]);
  const restamped = restampEncodedStateBuffer(header, 1794491689);
  assert.equal(restamped.readUInt32LE(1), 1794491689);
  assert.deepEqual(restamped.subarray(5), header.subarray(5));
  assert.equal(header.readUInt32LE(1), 1794491688, "restamp does not modify an already queued state");
});

test("3693609 free bodies include convex, strafe, applied strafe, angular velocity and brake fields in native order", () => {
  const encoded = encodeEntityBall({ ...ego, convexCollisionID: 0,
    velocity: { x: 3, y: 4, z: 5 }, manualStrafingThrust: { x: 6, y: 7, z: 8 },
    appliedStrafingThrust: { x: 9, y: 10, z: 11 }, angularVelocity: { x: 0.125, y: 0.25, z: 0.5 }, brakeForce: 2.5,
  }, target);
  assert.equal(encoded.length, 248);
  assert.equal(encoded.readBigInt64LE(0), BigInt(ego.itemID));
  assert.equal(encoded.readUInt8(8), 2);
  assert.equal(encoded.readDoubleLE(82), 50000);
  assert.equal(encoded.readUInt32LE(107), 0);
  assert.equal(encoded.readFloatLE(111), 150);
  assert.deepEqual([115, 123, 131].map(at => encoded.readDoubleLE(at)), [3, 4, 5]);
  assert.equal(encoded.readFloatLE(139), 20);
  assert.equal(encoded.readFloatLE(143), 0);
  assert.deepEqual([147, 155, 163].map(at => encoded.readDoubleLE(at)), [0, 0, 0], "disabled target strafe demand is zero even for stale entity state");
  assert.deepEqual([171, 179, 187].map(at => encoded.readDoubleLE(at)), [0, 0, 0], "disabled target applied strafe is also zero");
  assert.deepEqual([199, 207, 215].map(at => encoded.readDoubleLE(at)), [0.125, 0.25, 0.5]);
  assert.equal(encoded.readFloatLE(243), 2.5);
  assert.equal(encoded.readUInt8(247), 0xff);
  assert.equal(encodeEntityBall(station, target).length, 87, "rigid format remains the actual native 87-byte record");
});

test("3693609 rejects unported convex meshes and non-RIGID static bodies before emitting invalid records", () => {
  const evidence = require("../../docs/client-builds/E6C7mc-Stillness-3693609/destiny-native-evidence.json");
  assert.equal(evidence.source.nativeSHA256, FRONTIER_3693609_NATIVE_SHA256);
  assert.deepEqual(evidence.source.ballFields.filter(field => field.block === "withConvexMesh")
    .map(field => [field.name, field.wireSize]), [["mesh:mNewRot.w", 8], ["mesh:mNewRot.v", 24]]);
  for (const convexCollisionID of [1, -1, 0x12345678, 0x100000000, NaN, Infinity]) {
    for (const [entity, encode] of [[ego, encodeFrontierFreeBall], [station, encodeFrontierRigidBall]] as const) {
      assert.throws(() => encode({ ...entity, convexCollisionID }, target), /convexCollisionID zero/);
      assert.throws(() => encodeEntityBall({ ...entity, convexCollisionID }, target), /convexCollisionID zero/);
    }
  }
  for (const destinyBallMode of ["STOP", "GOTO", "FOLLOW", "ORBIT", "FIELD"]) {
    assert.throws(() => encodeEntityBall({ ...station, destinyBallMode }, target), /require RIGID mode/);
    assert.doesNotThrow(() => encodeEntityBall({ ...station, destinyBallMode }, { ...target, clientBuild: 3640684 }));
  }
  assert.equal(encodeEntityBall({ ...station, convexCollisionID: 0, destinyBallMode: "RIGID" }, target).length, 87);
  assert.equal(encodeEntityBall({ ...ego, convexCollisionID: 0 }, target).length, 248);
  assert.doesNotThrow(() => encodeEntityBall({ ...station, convexCollisionID: 7 }, { ...target, clientBuild: 3640684 }));
});

test("SetState and AddBalls put multiple complete records after the extended target header", () => {
  const entities = [station, ego];
  for (const [kind, build] of [[0, buildSetStateBuffer], [1, buildAddBallsStateBuffer]] as const) {
    const bytes = build(1794491688, entities, target);
    assert.equal(bytes.length, 141 + 87 + 248);
    assert.equal(bytes[0], kind);
    assert.equal(bytes.readBigInt64LE(141), BigInt(station.itemID));
    assert.equal(bytes[149], 11);
    assert.equal(bytes.readBigInt64LE(228), BigInt(ego.itemID));
    assert.equal(bytes[236], 2);
    assert.deepEqual(bytes.subarray(141, 228), encodeEntityBall(station, target));
    assert.deepEqual(bytes.subarray(228), encodeEntityBall(ego, target));
  }
});

test("3712181 uses the same native state stream while 3693609-specific behavior stays gated", () => {
  const profile = { ...target, clientBuild: 3712181 };
  assert.equal(usesFrontier3693609WireProfile(profile), false);
  assert.equal(usesFrontierNativeDestinyWireProfile(profile), true);
  assert.equal(usesFrontierNativeDestinyWireProfile({ ...profile, clientBuild: 3712182 }), false);
  assert.equal(usesFrontierNativeDestinyWireProfile({ ...profile, compatibilityProfile: "tranquility" }), false);
  const ship = { ...ego, mode: "FOLLOW", targetEntityID: station.itemID, followRange: 1200,
    angularVelocity: { x: 0.125, y: 0.25, z: 0.5 }, brakeForce: 2.5 };
  for (const build of [buildSetStateBuffer, buildAddBallsStateBuffer]) {
    assert.deepEqual(build(1794491688, [station, ship], profile), build(1794491688, [station, ship], target));
  }
});

test("3693609 GOTO, FOLLOW, ORBIT and WARP trailers match the native mode reader widths", () => {
  const entity = { ...ego, targetEntityID: 64000001, followRange: 1200,
    targetPoint: { x: 1, y: 2, z: 3 }, warpState: { effectStamp: 123, totalDistance: 80000, stopDistance: 300 } };
  for (const [mode, code, bytes] of [["GOTO", 0, 28], ["FOLLOW", 1, 12], ["ORBIT", 4, 12], ["WARP", 3, 56]] as const) {
    const encoded = encodeEntityBall({ ...entity, mode }, target);
    assert.equal(encoded[8], code);
    assert.equal(encoded.length, 248 + bytes, mode);
    if (mode === "FOLLOW" || mode === "ORBIT") {
      assert.equal(encoded.readBigInt64LE(248), 64000001n);
      assert.equal(encoded.readFloatLE(256), 1200);
      assert.equal(encodeEntityBall({ ...entity, mode }, { ...target, clientBuild: 3640684 }).length, 216 + 36,
        "historical Frontier targetXYZ trailer remains unchanged");
    }
    if (mode === "GOTO") {
      assert.equal(encoded.readFloatLE(248), 1200);
      assert.deepEqual([252, 260, 268].map(at => encoded.readDoubleLE(at)), [1, 2, 3]);
    }
    if (mode === "WARP") assert.equal(encoded.readBigInt64LE(272), 123n);
  }
});

test("legacy Frontier and Tranquility profiles retain byte-identical framing and bodies", () => {
  const oldHeaderHex = "0028c5f56ac0a9e501ad72dd01e8030000000000000000f03f0000000000000000000000000000f03f";
  const oldBodyHashes = ["519658e512af5796482cc06f1aa74db089ce75eeb7ff045e96168e5e2be3334a", "afdacc7eedae2353d762428851395037a267dac2cf7b468d407b647d99b92411"];
  for (const clientBuild of [undefined, 3640684, 3551616, 3693608, 3693610]) {
    const options = { ...target, clientBuild };
    assert.equal(usesFrontier3693609WireProfile(options), false);
    assert.equal(encodeStateHeader(0, 1794491688, options).toString("hex"), oldHeaderHex);
    [station, ego].forEach((entity, index) => assert.equal(crypto.createHash("sha256").update(encodeEntityBall(entity, options)).digest("hex"), oldBodyHashes[index]));
  }
  const tranquility = { ...target, compatibilityProfile: "tranquility" };
  assert.equal(usesFrontier3693609WireProfile(tranquility), false);
  assert.equal(encodeStateHeader(0, 1, tranquility).length, 5);
  assert.equal(encodeEntityBall(ego, tranquility).length, 100);
});

test("the production Destiny facade propagates exact build selection to both state routes", () => {
  const filename = path.resolve(__dirname, "../src/space/destiny/index.js");
  const nativeRequire = Module.createRequire(filename);
  const calls = [];
  const state = {
    buildSetStatePayload: (...args) => { calls.push(args.at(-1)); return "set"; },
    buildAddBalls2Payload: (...args) => { calls.push(args.at(-1)); return "add"; },
  };
  const localRequire = request => {
    if (request === "path") return path;
    const resolved = nativeRequire.resolve(request).replace(/\\/g, "/");
    if (resolved.endsWith("/config/index.js")) return { clientCompatibilityProfile: "frontier", clientBuild: 3693609 };
    if (resolved.endsWith("/stream/statePayloads.js")) return state;
    return {};
  };
  const loaded = { exports: {} as any };
  vm.runInThisContext(Module.wrap(fs.readFileSync(filename, "utf8")), { filename })(loaded.exports, localRequire, loaded, filename, path.dirname(filename));
  assert.equal(loaded.exports.buildSetStatePayload(1, {}, ego.itemID, []), "set");
  assert.equal(loaded.exports.buildAddBalls2Payload(1, []), "add");
  assert.equal(calls.length, 2);
  for (const deps of calls) {
    assert.equal(deps.clientBuild, 3693609);
    assert.equal(deps.compatibilityProfile, "frontier");
  }
});
