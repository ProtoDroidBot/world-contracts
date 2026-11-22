"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const test = require("node:test");

const REPO_ROOT = path.resolve(__dirname, "..", "..");
const powershellProbe = process.platform === "win32"
  ? spawnSync("pwsh", ["-NoLogo", "-NoProfile", "-Command", "exit 0"])
  : { status: 1 };
const canRunPowerShell = process.platform === "win32" && powershellProbe.status === 0;

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-3693609-identity-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  fs.copyFileSync(path.join(REPO_ROOT, "StartFrontierServer.ps1"), path.join(root, "StartFrontierServer.ps1"));
  const catalogPath = path.join(root, "server", "src", "config", "clientBuildCatalog.json");
  fs.mkdirSync(path.dirname(catalogPath), { recursive: true });
  fs.copyFileSync(path.join(REPO_ROOT, "server", "src", "config", "clientBuildCatalog.json"), catalogPath);
  return root;
}

function readIdentity(root, build, parameters = {}, overrides = {}) {
  const environment = Object.fromEntries(Object.entries(process.env)
    .filter(([key]) => !/^EVEJS_/i.test(key)));
  return spawnSync("pwsh", ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", `
    $ErrorActionPreference = 'Stop'
    $parameters = $env:FRONTIER_IDENTITY_PARAMETERS | ConvertFrom-Json -AsHashtable
    . $env:FRONTIER_IDENTITY_SCRIPT -Build $env:FRONTIER_IDENTITY_BUILD -Status @parameters
    [ordered]@{ environment = (Get-ServerEnvironment); legacyEvm = $LegacyEvmClientBuild } | ConvertTo-Json -Depth 8 -Compress
  `], {
    encoding: "utf8",
    env: {
      ...environment,
      FRONTIER_IDENTITY_SCRIPT: path.join(root, "StartFrontierServer.ps1"),
      FRONTIER_IDENTITY_BUILD: String(build),
      FRONTIER_IDENTITY_PARAMETERS: JSON.stringify(parameters),
      ...overrides,
    },
  });
}

function identityReport(result) {
  assert.ifError(result.error);
  assert.equal(result.status, 0, result.stderr || result.stdout);
  return JSON.parse(result.stdout.trim().split(/\r?\n/).at(-1));
}

test("Windows launcher selects exact cycle-7 and historical Sui/EVM identities", { skip: !canRunPowerShell }, t => {
  const root = fixture(t);
  for (const [build, codename, legacyEvm] of [
    [3712181, "cycle-7", false],
    [3693609, "cycle-7", false],
    [3640684, "cycle-7", false],
    [3572727, "demo-tool-v2", false],
    [2455427, "VS", true],
  ]) {
    const report = identityReport(readIdentity(root, build));
    assert.equal(report.environment.EVEJS_CLIENT_BUILD, String(build));
    assert.equal(report.environment.EVEJS_CLIENT_BUILD_PROFILE, `frontier-${build}`);
    assert.equal(report.environment.EVEJS_CLIENT_VERSION, "20.04");
    assert.equal(report.environment.EVEJS_MACHO_VERSION, "489");
    assert.equal(report.environment.EVEJS_PROJECT_CODENAME, codename);
    assert.equal(report.legacyEvm, legacyEvm);
    assert.equal(Object.hasOwn(report.environment, "EVEJS_LEGACY_EVM_SUI_BRIDGE_PATH"), legacyEvm);
  }
  const matching = identityReport(readIdentity(root, 3693609, {
    ClientVersion: "20.04", MachoVersion: 489, Codename: "cycle-7", Birthday: "170472",
  }, { EVEJS_CLIENT_BUILD_PROFILE: "auto", EVEJS_CLIENT_BUILD: "3693609" }));
  assert.equal(matching.environment.EVEJS_EVE_BIRTHDAY, "170472");
  assert.equal(matching.environment.EVEJS_CLIENT_BUILD_PROFILE, "frontier-3693609");
  assert.equal(fs.existsSync(path.join(root, "_local")), false, "status/identity checks must not initialize a runtime");
});

test("Windows launcher rejects 3693609 handshake overrides before accessing runtime inputs", { skip: !canRunPowerShell }, t => {
  const root = fixture(t);
  for (const parameters of [
    { ClientVersion: "20.05" }, { MachoVersion: 490 }, { Codename: "cycle-6" }, { Birthday: "42" },
  ]) {
    const result = readIdentity(root, 3693609, parameters);
    assert.notEqual(result.status, 0, JSON.stringify(parameters));
    assert.match(result.stderr, /Explicit handshake overrides do not match the audited identity for build 3693609/);
  }
  assert.equal(fs.existsSync(path.join(root, "_local")), false);
});

test("Windows launcher rejects conflicting inherited 3693609 identity settings", { skip: !canRunPowerShell }, t => {
  const root = fixture(t);
  for (const [name, value] of Object.entries({
    EVEJS_CLIENT_BUILD: "3640684",
    EVEJS_CLIENT_BUILD_PROFILE: "frontier-3640684",
    EVEJS_CLIENT_COMPATIBILITY_PROFILE: "tranquility",
    EVEJS_CLIENT_VERSION: "20.05",
    EVEJS_MACHO_VERSION: "490",
    EVEJS_PROJECT_CODENAME: "cycle-6",
    EVEJS_EVE_BIRTHDAY: "42",
    EVEJS_PROJECT_REGION: "other",
    EVEJS_PROJECT_VERSION: "V20.05@ccp",
  })) {
    const result = readIdentity(root, 3693609, {}, { [name]: value });
    assert.notEqual(result.status, 0, name);
    assert.ok(result.stderr.includes(`${name} does not match`), result.stderr);
  }
  assert.equal(fs.existsSync(path.join(root, "_local")), false);
});

test("Windows launcher preserves historical birthday settings when catalog evidence omits them", { skip: !canRunPowerShell }, t => {
  const root = fixture(t);
  const report = identityReport(readIdentity(root, 3640684, { Birthday: "42" }));
  assert.equal(report.environment.EVEJS_EVE_BIRTHDAY, "42");
  assert.equal(report.environment.EVEJS_PROJECT_CODENAME, "cycle-7");
  assert.equal(fs.existsSync(path.join(root, "_local")), false);
});
