const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const vm = require("node:vm");
const { spawnSync } = require("node:child_process");
const test = require("node:test");
const { buildGPSTransportClosedCPickle, selectTransportCloseExceptionModule } = require("../src/network/tcp/transportCloseCompatibility");
const { marshalEncode, marshalDecodeExact } = require("../src/network/tcp/utils/marshal");
const target = { clientBuild: 3693609, clientCompatibilityProfile: "frontier" };

test("3693609 denial pickles use the defining Python 3 module and preserve reason data", () => {
  assert.equal(selectTransportCloseExceptionModule(target), "carbon.common.script.net.GPSExceptions");
  const raw = buildGPSTransportClosedCPickle("LoginAuthFailed", { remaining: 2 }, "LoginAuthFailed", target);
  assert.ok(raw.subarray(2).toString().startsWith("ccarbon.common.script.net.GPSExceptions\nGPSTransportClosed\n"));
  assert.ok(raw.includes(Buffer.from("LoginAuthFailed")));
  const decoded = marshalDecodeExact(marshalEncode({ type: "cpicked", data: raw }, { compatibilityProfile: "frontier" }));
  assert.equal(decoded.type, "cpicked");
  assert.deepEqual(decoded.data, raw);
});

test("historical and Tranquility transport failures retain their original pickle bytes", () => {
  const legacy = buildGPSTransportClosedCPickle("LoginAuthFailed");
  assert.equal(legacy.toString("hex"), "800263657863657074696f6e730a4750535472616e73706f7274436c6f7365640a580f0000004c6f67696e417574684661696c6564580f0000004c6f67696e417574684661696c65647d87522e");
  assert.ok(legacy.subarray(2).toString().startsWith("cexceptions\nGPSTransportClosed\n"));
  for (const config of [{}, { clientBuild: 3640684, clientCompatibilityProfile: "frontier" },
    { clientBuild: 3693608, clientCompatibilityProfile: "frontier" },
    { clientBuild: 3693609, clientCompatibilityProfile: "tranquility" }]) {
    assert.deepEqual(buildGPSTransportClosedCPickle("LoginAuthFailed", {}, "LoginAuthFailed", config), legacy);
  }
});

test("real handshake keeps unknown-account, password and banned denials closed without account creation", () => {
  const filename = path.resolve(__dirname, "../src/network/tcp/handshake.js");
  const nativeRequire = Module.createRequire(filename);
  const accounts = {
    test: { id: 1, passwordhash: "valid-hash", role: "0", chatRole: "0", banned: false },
    banned: { id: 2, passwordhash: "valid-hash", role: "0", chatRole: "0", banned: true },
  };
  let accountWrites = 0;
  const runtime = { ...target, devAutoCreateAccounts: false, devSkipPasswordValidation: false };
  const accountStore = {
    readAccountsTable: () => accounts,
    writeAccountRecord: () => { accountWrites++; throw new Error("denial must not write accounts"); },
    flushAccounts: () => { throw new Error("denial must not flush accounts"); },
  };
  const localRequire = request => {
    const resolved = nativeRequire.resolve(request).replace(/\\/g, "/");
    if (resolved.endsWith("/config/index.js")) return runtime;
    if (resolved.includes("/utils/logger/")) return new Proxy({}, { get: () => () => {} });
    if (resolved.endsWith("/utils/rotatingLog.js")) return {};
    if (resolved.endsWith("/services/login/accountStore.js")) return accountStore;
    if (resolved.endsWith("/services/account/accountRoleProfiles.js")) return {
      DEFAULT_CHAT_ROLE: 0, buildPersistedAccountRoleRecord: value => value, roleToString: String,
    };
    if (resolved.endsWith("/services/machoNet/globalConfig.js")) return {
      getRuntimeConfig: () => runtime, normalizeCountryCode: () => "US",
    };
    if (resolved.endsWith("/services/_shared/identityAllocator.js")) return {
      reserveAccountID: () => { throw new Error("denial must not allocate an account"); },
    };
    return nativeRequire(request);
  };
  const loaded = { exports: {} as any };
  vm.runInThisContext(Module.wrap(fs.readFileSync(filename, "utf8")), { filename })(loaded.exports, localRequire, loaded, filename, path.dirname(filename));
  const Handshake = loaded.exports;
  for (const [username, expectedReason] of [["unknown", "LoginAuthFailed"], ["test", "LoginAuthFailed"], ["banned", "ACCOUNTBANNED"]]) {
    const writes = [];
    let ended = false;
    const handshake = new Handshake({ remoteAddress: "127.0.0.1", write: value => writes.push(value), end: () => { ended = true; } });
    const result = handshake._handleAuthentication([Buffer.alloc(8), { type: "dict", entries: [
      ["user_name", username], ["user_password_hash", Buffer.alloc(20)], ["user_languageid", "EN"],
    ] }]);
    assert.deepEqual(result, { done: false });
    assert.equal(ended, true);
    assert.equal(handshake.userId, 0);
    const denial = marshalDecodeExact(writes.at(-1).subarray(4));
    assert.equal(denial.type, "cpicked");
    assert.ok(denial.data.subarray(2).toString().startsWith("ccarbon.common.script.net.GPSExceptions\nGPSTransportClosed\n"));
    assert.ok(denial.data.includes(Buffer.from(expectedReason)));
  }
  assert.equal(accountWrites, 0);
});

test("exact target exception bytecode decodes unknown-account, wrong-password and banned denials", t => {
  const root = path.resolve(__dirname, "../..");
  const python = process.env.EVEJS_FRONTIER_PYTHON312 || path.join(root, "_local/frontier-contract-python312/Scripts/python.exe");
  const archive = path.join(root, "clientbuilds/E6C7mc-Stillness-3693609/stillness/code.ccp");
  if (!fs.existsSync(python) || !fs.existsSync(archive)) return t.skip("requires the exact target archive and isolated external CPython 3.12");
  const cases = [
    ["LoginAuthFailed", {}, "LoginAuthFailed"],
    ["LoginAuthFailed", { remaining: 2 }, "Invalid password"],
    ["ACCOUNTBANNED", { until: null }, "ACCOUNTBANNED"],
  ];
  const payloads = cases.map(([code, args, reason]) => buildGPSTransportClosedCPickle(code, args, reason, target).toString("hex"));
  const checked = spawnSync(python, ["-I", "-B", path.join(root, "tools/frontier-contracts/test_transport_close_3693609.py"), archive], {
    cwd: root, input: JSON.stringify(payloads), encoding: "utf8", timeout: 30000,
  });
  assert.equal(checked.status, 0, checked.error?.message || checked.stderr);
  const values = JSON.parse(checked.stdout);
  assert.equal(values.length, cases.length);
  values.forEach((value, index) => {
    assert.equal(value.module, "carbon.common.script.net.GPSExceptions");
    assert.equal(value.reasonCode, cases[index][0]);
    assert.deepEqual(value.reasonArgs, cases[index][1]);
    assert.equal(value.reason, cases[index][2]);
    assert.equal(value.build, 3693609);
    assert.equal(value.machoVersion, 489);
  });
});
