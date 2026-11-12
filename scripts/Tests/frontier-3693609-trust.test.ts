"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const test = require("node:test");

const REPO = path.resolve(__dirname, "../..");
const probe = process.platform === "win32"
  ? spawnSync("pwsh", ["-NoLogo", "-NoProfile", "-Command", "exit 0"])
  : { status: 1 };
const windows = process.platform === "win32" && probe.status === 0;

const COMMON_FIXTURE = `
function Read-FrontierStageMarker {
    param([string]$StageRoot, [int]$ExpectedBuild)
    if ($ExpectedBuild -ne 3693609) { throw 'Unexpected fixture build' }
    return Get-Content -LiteralPath (Join-Path $StageRoot '.evejs-frontier-stage.json') -Raw | ConvertFrom-Json
}
function Get-FrontierNodePath { return $env:FRONTIER_TRUST_NODE }
function Get-FrontierPython312Path { param([string]$RepoRoot); return 'Invoke-FrontierCoreFixture' }
function Get-FrontierTrustedCaCount {
    param([string]$Thumbprint)
    if ($Thumbprint -ne 'FIXTURE-CA-THUMBPRINT') { throw 'Unexpected fixture CA thumbprint' }
    [IO.File]::AppendAllText($env:FRONTIER_TRUST_FRESH_LOG, ([string]$global:freshRootCount + [Environment]::NewLine))
    return $global:freshRootCount
}
function Set-FrontierPrivateFileAcl {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw 'Missing fixture key' }
}
Export-ModuleMember -Function *
`;

// All certificate-provider and executable-signature boundaries are mocked.
// These fixtures cannot read or mutate the real Windows certificate store.
const INVOKE_WRAPPER = String.raw`
$ErrorActionPreference = 'Stop'
$global:freshRootCount = [int]$env:FRONTIER_TRUST_ROOT_COUNT
function global:Get-AuthenticodeSignature {
    param([string]$LiteralPath)
    return [pscustomobject]@{ Status = [Management.Automation.SignatureStatus]$env:FRONTIER_TRUST_SIGNATURE }
}
function global:Get-PfxCertificate {
    param([string]$FilePath)
    return [pscustomobject]@{ Thumbprint = 'FIXTURE-CA-THUMBPRINT' }
}
function global:Get-ChildItem {
    [CmdletBinding()]
    param([Parameter(Position=0)][string]$Path, [string]$LiteralPath, [switch]$Force)
    if ($Path -eq 'Cert:\CurrentUser\Root') {
        for ($index = 0; $index -lt [int]$env:FRONTIER_TRUST_PROVIDER_COUNT; $index++) {
            [pscustomobject]@{ Thumbprint = 'FIXTURE-CA-THUMBPRINT' }
        }
        return
    }
    throw "Unexpected fixture certificate enumeration: $Path $LiteralPath"
}
function global:Import-Certificate {
    param([string]$FilePath, [string]$CertStoreLocation)
    [IO.File]::AppendAllText($env:FRONTIER_TRUST_IMPORT_LOG, ('mock import' + [Environment]::NewLine))
    if ($env:FRONTIER_TRUST_ALLOW_MOCK_IMPORT -ne '1') {
        throw 'This fixture forbids unexpected Windows certificate-store mutation'
    }
    if ($CertStoreLocation -ne 'Cert:\CurrentUser\Root') { throw 'Unexpected fixture trust destination' }
    $global:freshRootCount = 1
}
function global:Invoke-FrontierCoreFixture {
    [IO.File]::WriteAllText($env:FRONTIER_TRUST_CORE_LOG, (ConvertTo-Json -InputObject @($args) -Compress))
    $global:LASTEXITCODE = [int]$env:FRONTIER_TRUST_CORE_EXIT
    [ordered]@{ build = 3693609; state = 'complete'; tlsChainValid = $true; sourceHashesPreserved = $true; xmppPort = 28605 } | ConvertTo-Json -Compress
}
$parameters = $env:FRONTIER_TRUST_PARAMETERS | ConvertFrom-Json -AsHashtable
if ($env:FRONTIER_TRUST_STALE_PROVIDER -eq '1') {
    $providerBeforeImport = @(Get-ChildItem 'Cert:\CurrentUser\Root').Count
}
& $env:FRONTIER_TRUST_SCRIPT -Build 3693609 -StagedRoot $env:FRONTIER_TRUST_STAGE @parameters
if ($env:FRONTIER_TRUST_STALE_PROVIDER -eq '1') {
    [ordered]@{ providerBefore = $providerBeforeImport; providerAfter = @(Get-ChildItem 'Cert:\CurrentUser\Root').Count;
        freshAfter = $global:freshRootCount } | ConvertTo-Json -Compress |
        Set-Content -LiteralPath $env:FRONTIER_TRUST_PROVIDER_LOG -Encoding utf8
}
`;

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-3693609-trust-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const script = path.join(root, "PatchFrontierClientTrust.ps1");
  fs.copyFileSync(path.join(REPO, "PatchFrontierClientTrust.ps1"), script);
  const files = {
    "tools/frontier-client/FrontierWindows.Common.psm1": COMMON_FIXTURE,
    "tools/ClientSETUP/scripts/Install-EvEJSCerts.ps1": `
param([switch]$SkipClientBundles, [switch]$SkipRootStore)
if (-not $SkipClientBundles -or -not $SkipRootStore) { throw 'Fixture certificate generation must exclude trust stores' }
[IO.File]::WriteAllText($env:FRONTIER_TRUST_SETUP_LOG, 'SkipClientBundles;SkipRootStore')
`,
    "server/certs/xmpp-ca-cert.pem": "fixture public CA",
    "server/certs/xmpp-ca-key.pem": "fixture private CA key",
    "server/certs/xmpp-dev-cert.pem": "fixture XMPP leaf",
    "server/certs/xmpp-dev-key.pem": "fixture private XMPP key",
    "server/src/_secondary/express/certs/gateway-dev-cert.pem": "fixture gateway leaf",
    "server/src/_secondary/express/certs/gateway-dev-key.pem": "fixture private gateway key",
    "stage/3693609/bin64/exefile.exe": "immutable fixture executable",
    "stage/3693609/.evejs-frontier-stage.json": JSON.stringify({ build: 3693609, patchState: "complete" }),
  };
  for (const [relative, content] of Object.entries(files)) {
    const file = path.join(root, relative);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, content);
  }
  return { root, script, stage: path.join(root, "stage/3693609"),
    importLog: path.join(root, "certificate-import.log"), coreLog: path.join(root, "core.json"),
    freshLog: path.join(root, "fresh-root-count.log"), providerLog: path.join(root, "provider.json"),
    setupLog: path.join(root, "certificate-generation.log") };
}

function invoke(context, parameters = {}, options: { roots?: number; signature?: string; coreExit?: number;
  providerRoots?: number; allowMockImport?: boolean; staleProvider?: boolean } = {}) {
  return spawnSync("pwsh", ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", INVOKE_WRAPPER], {
    encoding: "utf8",
    env: { ...process.env, FRONTIER_TRUST_NODE: process.execPath, FRONTIER_TRUST_SCRIPT: context.script,
      FRONTIER_TRUST_STAGE: context.stage, FRONTIER_TRUST_PARAMETERS: JSON.stringify(parameters),
      FRONTIER_TRUST_ROOT_COUNT: String(options.roots ?? 0), FRONTIER_TRUST_SIGNATURE: options.signature || "Valid",
      FRONTIER_TRUST_PROVIDER_COUNT: String(options.providerRoots ?? options.roots ?? 0),
      FRONTIER_TRUST_ALLOW_MOCK_IMPORT: options.allowMockImport ? "1" : "0",
      FRONTIER_TRUST_STALE_PROVIDER: options.staleProvider ? "1" : "0",
      FRONTIER_TRUST_FRESH_LOG: context.freshLog, FRONTIER_TRUST_PROVIDER_LOG: context.providerLog,
      FRONTIER_TRUST_CORE_EXIT: String(options.coreExit ?? 0), FRONTIER_TRUST_IMPORT_LOG: context.importLog,
      FRONTIER_TRUST_CORE_LOG: context.coreLog, FRONTIER_TRUST_SETUP_LOG: context.setupLog },
  });
}

function report(result) {
  assert.ifError(result.error);
  assert.equal(result.status, 0, result.stderr || result.stdout);
  return JSON.parse(result.stdout.trim().split(/\r?\n/).at(-1));
}

for (const check of [false, true]) {
  test(`explicit XMPP ${check ? "check" : "update"} verifies current trust and never generates or imports certificates`,
    { skip: !windows }, t => {
      const context = fixture(t);
      const actual = report(invoke(context, { Check: check, XmppPort: 28605 }, { roots: 1 }));
      assert.equal(actual.xmppPort, 28605);
      assert.equal(actual.caTrustedCurrentUser, true);
      assert.equal(fs.existsSync(context.setupLog), false);
      assert.equal(fs.existsSync(context.importLog), false);
      const args = JSON.parse(fs.readFileSync(context.coreLog, "utf8"));
      assert.equal(args[1], check ? "check" : "xmpp-port");
      assert.equal(args.includes("--port"), !check);
      if (!check) assert.deepEqual(args.slice(-2), ["--port", "28605"]);
    });
}

test("XMPP update with missing Windows root refuses without importing it", { skip: !windows }, t => {
  const context = fixture(t), result = invoke(context, { XmppPort: 28605 });
  assert.notEqual(result.status, 0);
  assert.equal(fs.existsSync(context.setupLog), false);
  assert.equal(fs.existsSync(context.importLog), false);
  assert.equal(fs.existsSync(context.coreLog), false);
});

for (const check of [false, true]) {
  test(`3693609 ${check ? "check" : "patch"} can verify staged bundles without importing an untrusted Windows CA`,
    { skip: !windows }, t => {
      const context = fixture(t);
      const executable = fs.readFileSync(path.join(context.stage, "bin64/exefile.exe"));
      const actual = report(invoke(context, { Check: check, SkipRootTrust: true }));
      assert.equal(actual.build, 3693609);
      assert.equal(actual.tlsChainValid, true);
      assert.equal(actual.sourceHashesPreserved, true);
      assert.equal(actual.exefileAuthenticode, "Valid");
      assert.equal(actual.caTrustedCurrentUser, false);
      assert.equal(actual.windowsRootTrustRequiredBeforeLaunch, true);
      assert.equal(actual.trustScope, "staged-bundles");
      assert.equal(fs.existsSync(context.importLog), false);
      const coreArgs = JSON.parse(fs.readFileSync(context.coreLog, "utf8"));
      assert.equal(coreArgs[1], check ? "check" : "patch");
      assert.equal(fs.existsSync(context.setupLog), !check);
      assert.deepEqual(fs.readFileSync(path.join(context.stage, "bin64/exefile.exe")), executable);
    });
}

test("normal Windows check rejects an untrusted root before core verification", { skip: !windows }, t => {
  const context = fixture(t);
  const result = invoke(context, { Check: true });
  assert.ifError(result.error);
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /public CA trust count[\s\S]*0, not one/);
  assert.equal(fs.existsSync(context.coreLog), false);
  assert.equal(fs.existsSync(context.importLog), false);
});

test("SkipRootTrust retains executable Authenticode validation", { skip: !windows }, t => {
  const context = fixture(t);
  const result = invoke(context, { Check: true, SkipRootTrust: true }, { signature: "NotSigned" });
  assert.ifError(result.error);
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /exefile\.exe Authenticode signature is not valid: NotSigned/);
  assert.equal(fs.existsSync(context.coreLog), false);
  assert.equal(fs.existsSync(context.importLog), false);
});

test("SkipRootTrust propagates failed Python core validation", { skip: !windows }, t => {
  const context = fixture(t);
  const result = invoke(context, { Check: true, SkipRootTrust: true }, { coreExit: 19 });
  assert.ifError(result.error);
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /Frontier client check failed/);
  assert.equal(fs.existsSync(context.coreLog), true);
  assert.equal(fs.existsSync(context.importLog), false);
  assert.equal(result.stdout.includes('"trustScope"'), false, "failed validation must not emit a successful trust report");
});

test("normal Windows check reports an already trusted root without importing it", { skip: !windows }, t => {
  const context = fixture(t);
  const actual = report(invoke(context, { Check: true }, { roots: 1 }));
  assert.equal(actual.caTrustedCurrentUser, true);
  assert.equal(actual.windowsRootTrustRequiredBeforeLaunch, false);
  assert.equal(actual.trustScope, "staged-bundles-and-windows-root");
  assert.equal(fs.existsSync(context.importLog), false);
  assert.equal(fs.existsSync(context.setupLog), false);
});

test("normal patch observes a newly imported CA through a fresh store count despite a stale Cert provider", { skip: !windows }, t => {
  const context = fixture(t);
  const actual = report(invoke(context, {}, { roots: 0, providerRoots: 0, allowMockImport: true, staleProvider: true }));
  assert.equal(actual.caTrustedCurrentUser, true);
  assert.equal(actual.windowsRootTrustRequiredBeforeLaunch, false);
  assert.equal(actual.trustScope, "staged-bundles-and-windows-root");
  const imports = fs.readFileSync(context.importLog, "utf8").trim().split(/\r?\n/);
  assert.deepEqual(imports, ["mock import"], "only one mocked import may occur");
  assert.deepEqual(fs.readFileSync(context.freshLog, "utf8").trim().split(/\r?\n/), ["0", "1"]);
  const provider = JSON.parse(fs.readFileSync(context.providerLog, "utf8").replace(/^\uFEFF/, ""));
  assert.deepEqual(provider, { providerBefore: 0, providerAfter: 0, freshAfter: 1 });
  const coreArgs = JSON.parse(fs.readFileSync(context.coreLog, "utf8"));
  assert.equal(coreArgs[1], "patch");
});
