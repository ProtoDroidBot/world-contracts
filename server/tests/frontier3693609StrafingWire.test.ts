const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const vm = require("node:vm");
const v8 = require("node:v8");
const test = require("node:test");
const { buildSetStrafingThrustPayload, buildStopPayload } = require("../src/space/destiny/stream/actions");
const { buildDestinyUpdatePayload } = require("../src/space/destiny/stream/statePayloads");
const { buildPackagedActionPayload, decodeSerializedActions } = require("../src/space/destiny/batching/packagedAction");
const { isDestinyPayload } = require("../src/space/destiny/protocol/payloads");
const { getPayloadPrimaryEntityID } = require("../src/space/destiny/protocol/payloadIdentity");
const { marshalEncode, marshalDecodeExact } = require("../src/network/tcp/utils/marshal");
const { translateDestinyNotificationForProfile: translate } = require("../src/space/destiny/stream/actionWireCompatibility");
const target = { compatibilityProfile: "frontier", clientBuild: 3693609 };
const ID = 9988400000001;
const strafe = () => buildSetStrafingThrustPayload(ID, { x: 0, y: -30, z: 0.125 });
const notification = payload => buildDestinyUpdatePayload([{ stamp: 123, payload }], true, [[ID, "target-event"]]);
const decode = value => marshalDecodeExact(marshalEncode(value, { compatibilityProfile: "frontier" }), { compatibilityProfile: "frontier" });
const items = list => Array.isArray(list) ? list : list.items;
const clone = value => v8.deserialize(v8.serialize(value));

test("3693609 strafe translation changes only the marshal copy and preserves canonical authority/identity", () => {
  const canonical = strafe();
  const source = notification(canonical);
  const snapshot = clone(source);
  const wire = translate("DoDestinyUpdate", source, target);
  assert.notEqual(wire, source);
  assert.equal(isDestinyPayload(canonical), true);
  assert.equal(getPayloadPrimaryEntityID(canonical), ID);
  assert.equal(canonical[1].length, 4);
  assert.deepEqual(source, snapshot);
  assert.equal(wire[1], source[1]);
  assert.equal(wire[2], source[2]);
  assert.deepEqual(items(decode(wire)[0])[0], [123, ["SetStrafingThrust", [BigInt(ID), [0, -30, 0.125]]]]);
  const exactID = 9007199254740993n;
  const exact = notification(buildSetStrafingThrustPayload(exactID, { x: 1, y: 2, z: 3 }));
  assert.equal(items(decode(translate("DoDestinyUpdate", exact, target))[0])[0][1][1][0], exactID);
});

test("nested canonical PackagedAction buffers translate strafe while retaining stamps, other actions and input bytes", () => {
  const stop = buildStopPayload(ID);
  const inner = buildPackagedActionPayload([{ stamp: 121, payload: strafe() }, { stamp: 122, payload: stop }]);
  const outer = buildPackagedActionPayload([{ stamp: 123, payload: inner }]);
  const originalOuter = Buffer.from(outer[1]);
  const originalInner = Buffer.from(inner[1]);
  const source = notification(outer);
  const translated = translate("DoDestinyUpdate", source, target);
  const wireOuter = items(translated[0])[0][1];
  const decodedOuter = decodeSerializedActions(wireOuter[1], { compatibilityProfile: "frontier" });
  assert.equal(decodedOuter[0][0], 123);
  assert.equal(decodedOuter[0][1][0], "PackagedAction");
  const decodedInner = decodeSerializedActions(decodedOuter[0][1][1], { compatibilityProfile: "frontier" });
  assert.deepEqual(decodedInner[0], [121, ["SetStrafingThrust", [BigInt(ID), [0, -30, 0.125]]]]);
  const oldStop = decodeSerializedActions(originalInner)[1];
  assert.deepEqual(decodedInner[1], oldStop);
  assert.deepEqual(outer[1], originalOuter);
  assert.deepEqual(inner[1], originalInner);
  assert.equal(source[0].items[0][1], outer);
  const untouched = notification(buildPackagedActionPayload([{ stamp: 124, payload: stop }]));
  assert.equal(translate("DoDestinyUpdate", untouched, target), untouched);
  const frontierPackage = ["PackagedAction", marshalEncode([[1, strafe()]], { compatibilityProfile: "frontier" })];
  assert.notEqual(translate("DoDestinyUpdate", notification(frontierPackage), target)[0].items[0][1][1], frontierPackage[1]);
});

test("only Frontier builds with the native tuple contract translate Destiny notifications", () => {
  const source = notification(strafe());
  const before = marshalEncode(source, { compatibilityProfile: "frontier" });
  for (const options of [{}, { ...target, clientBuild: 3640684 }, { ...target, clientBuild: 3693608 },
    { ...target, clientBuild: 3693610 }, { ...target, clientBuild: 3712182 }, { ...target, clientBuild: 3767372 },
    { ...target, compatibilityProfile: "tranquility" }]) {
    assert.equal(translate("DoDestinyUpdate", source, options), source);
    assert.deepEqual(marshalEncode(source, { compatibilityProfile: "frontier" }), before);
  }
  assert.equal(translate("OnMultiEvent", source, target), source);
  const other = notification(buildStopPayload(ID));
  assert.equal(translate("DoDestinyUpdate", other, target), other);
});

test("malformed strafe identities, axes and packages fail closed without mutating the canonical notification", () => {
  const bad = [
    ["SetStrafingThrust", [ID, 0, 1]], ["SetStrafingThrust", [ID, [0, 1, 2]]],
    ...[0, Number.MAX_SAFE_INTEGER + 1, 9223372036854775808n, "invalid"].map(id => ["SetStrafingThrust", [id, 0, 0, 0]]),
    ...[NaN, Infinity, -Infinity, "1", undefined, { type: "real", value: "1" }].map(axis => ["SetStrafingThrust", [ID, axis, 0, 0]]),
    ["PackagedAction", Buffer.from([0xff])],
  ];
  for (const payload of bad) {
    const source = notification(payload);
    const snapshot = clone(source);
    assert.throws(() => translate("DoDestinyUpdate", source, target));
    assert.deepEqual(source, snapshot);
  }
  let nested = strafe();
  for (let index = 0; index < 34; index++) nested = buildPackagedActionPayload([{ stamp: index, payload: nested }]);
  assert.throws(() => translate("DoDestinyUpdate", notification(nested), target), /translation limit/);
});

// Execute the actual session method with only unrelated IO services stubbed.
// Its profile selection, action adapter and inner marshal codec are production.
function sessionHarness() {
  const filename = path.resolve(__dirname, "../src/network/clientSession.js");
  const nativeRequire = Module.createRequire(filename);
  const config = { clientBuild: 3693609, clientBuildProfile: "frontier-3693609", proxyNodeId: 65450 };
  const canonicalLogs = [], captures = [], traces = [], sends = [];
  const localRequire = request => {
    if (request === "path") return path;
    const resolved = nativeRequire.resolve(request).replace(/\\/g, "/");
    if (resolved.endsWith("/config/index.js")) return config;
    if (resolved.includes("/utils/logger/")) return new Proxy({}, { get: () => () => {} });
    if (resolved.endsWith("/network/syncLedger.js")) return {
      summarizeNotificationPayload(_name, payload) { canonicalLogs.push(payload); return {}; },
    };
    if (resolved.endsWith("/network/spatialTrace.js")) return {
      isEnabled: () => true,
      recordSerializedNotification(_session, canonical, inner) { traces.push({ canonical, inner }); },
    };
    if (resolved.endsWith("/serviceCallShapeCapture.js")) return { captureNotificationShape: value => captures.push(value) };
    if (resolved.endsWith("/dogmaInfoCompatibility.js")) return { normalizeDogmaNotificationForProfile: (_name, payload) => payload };
    if (resolved.endsWith("/actionWireCompatibility.js") || resolved.endsWith("/common/machoAddress.js") || resolved.endsWith("/common/packetTypes.js")) return nativeRequire(request);
    return {};
  };
  const loaded = { exports: {} as any };
  vm.runInThisContext(Module.wrap(fs.readFileSync(filename, "utf8")), { filename })(loaded.exports, localRequire, loaded, filename, path.dirname(filename));
  const session: any = { userid: 1, compatibilityProfile: "frontier", socket: { destroyed: false },
    sendPacket(packet, _callback, options) {
      const inner = marshalEncode(options.innerMarshals[0].value, { compatibilityProfile: this.compatibilityProfile });
      sends.push({ packet, inner });
      options.onEncoded({ innerPayloads: [inner], encodeElapsedMs: 0 });
    },
  };
  return { config, session, sends, canonicalLogs, captures, traces,
    send: (name, payload) => loaded.exports.prototype.sendNotification.call(session, name, "clientID", payload) };
}

test("the session marshal boundary sends the native strafe tuple while preserving canonical logging and identity", () => {
  const h = sessionHarness();
  const canonical = strafe();
  const source = notification(canonical);
  h.send("DoDestinyUpdate", source);
  assert.equal(h.sends.length, 1);
  const inner = marshalDecodeExact(h.sends[0].inner, { compatibilityProfile: "frontier" });
  assert.deepEqual(items(inner[1][1][0])[0][1], ["SetStrafingThrust", [BigInt(ID), [0, -30, 0.125]]]);
  assert.equal(h.canonicalLogs[0], source);
  assert.equal(h.traces[0].canonical, source);
  assert.equal(getPayloadPrimaryEntityID(source[0].items[0][1]), ID);
  assert.equal(source[0].items[0][1][1].length, 4);
  assert.equal(h.captures[0].payload[0].items[0][1][1].length, 2, "wire-shape capture sees actual native arguments");
  for (const build of [3712181, 3767371]) {
    h.config.clientBuild = build;
    h.send("DoDestinyUpdate", source);
    assert.deepEqual(h.sends.at(-1).inner, h.sends[0].inner);
  }
  h.config.clientBuild = 3640684;
  h.send("DoDestinyUpdate", source);
  const historical = marshalDecodeExact(h.sends.at(-1).inner, { compatibilityProfile: "frontier" });
  assert.equal(items(historical[1][1][0])[0][1][1].length, 4);
  h.config.clientBuild = 3693609;
  const before = h.sends.length;
  assert.throws(() => h.send("DoDestinyUpdate", notification(["SetStrafingThrust", [ID, NaN, 0, 0]])), /finite/);
  assert.equal(h.sends.length, before, "malformed target action never reaches packet encoding");
});
