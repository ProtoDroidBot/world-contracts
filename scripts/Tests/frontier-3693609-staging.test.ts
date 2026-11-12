"use strict";

const assert = require("node:assert/strict");
const crypto = require("node:crypto");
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

// The real stage script runs unchanged in a disposable repository. Only its
// installation-discovery boundary and external robocopy process are replaced.
const COMMON_FIXTURE = `
function Get-FrontierSha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}
function Test-FrontierSamePath([string]$Left, [string]$Right) {
    return [IO.Path]::GetFullPath($Left).Equals([IO.Path]::GetFullPath($Right), [StringComparison]::OrdinalIgnoreCase)
}
function Test-FrontierContainedPath([string]$Path, [string]$Root) {
    $prefix = [IO.Path]::GetFullPath($Root).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    return [IO.Path]::GetFullPath($Path).StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)
}
function Invoke-FrontierDiscovery {
    param([string]$RepoRoot, [string]$SourceRoot, [int]$Build)
    return [pscustomobject]@{
        metadata = [pscustomobject]@{ build = 3693609 }
        buildRoot = $env:FRONTIER_STAGE_SOURCE
        resFilesRoot = $env:FRONTIER_STAGE_CACHE
        nativeBlueName = 'blue.pyd'
        clientRoot = (Split-Path -Parent $env:FRONTIER_STAGE_SOURCE)
        channel = 'stillness'
    }
}
function Write-FrontierJsonAtomic {
    param([string]$Path, $Value)
    $Value | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $Path -Encoding utf8
}
function Read-FrontierStageMarker {
    param([string]$StageRoot, [string]$ExpectedBase, [int]$ExpectedBuild)
    $marker = Get-Content -LiteralPath (Join-Path $StageRoot '.evejs-frontier-stage.json') -Raw | ConvertFrom-Json
    if ($marker.build -ne $ExpectedBuild -or -not (Test-FrontierSamePath $marker.stagingBase $ExpectedBase)) {
        throw 'Fixture rejected an unexpected marker identity'
    }
    return $marker
}
Export-ModuleMember -Function *
`;

const INVOKE_STAGE = `
$ErrorActionPreference = 'Stop'
$global:copyCalls = @()
function global:robocopy.exe {
    $source = [string]$args[0]
    $destination = [string]$args[1]
    $global:copyCalls += [pscustomobject]@{ source = $source; destination = $destination; arguments = @($args) }
    ConvertTo-Json -InputObject @($global:copyCalls) -Depth 8 | Set-Content -LiteralPath $env:FRONTIER_STAGE_COPY_LOG -Encoding utf8
    New-Item -ItemType Directory -Path $destination -Force | Out-Null
    $children = @(Get-ChildItem -LiteralPath $source -Force)
    $failing = $global:copyCalls.Count -eq [int]$env:FRONTIER_STAGE_FAIL_COPY
    # Interrupted build copies can have copied every required receipt file.
    # Interrupted resource copies deliberately retain only the first payload.
    if ($failing -and $global:copyCalls.Count -eq 2) { $children = @($children | Select-Object -First 1) }
    foreach ($child in $children) {
        Copy-Item -LiteralPath $child.FullName -Destination $destination -Recurse -Force
    }
    if ($failing) { $global:LASTEXITCODE = -1 } else { $global:LASTEXITCODE = 1 }
}
$parameters = $env:FRONTIER_STAGE_PARAMETERS | ConvertFrom-Json -AsHashtable
& $env:FRONTIER_STAGE_SCRIPT -Build 3693609 -SourceRoot $env:FRONTIER_STAGE_SOURCE -NoPatch @parameters
`;

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-3693609-staging-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const script = path.join(root, "StageFrontierClient.ps1");
  fs.copyFileSync(path.join(REPO, "StageFrontierClient.ps1"), script);
  const common = path.join(root, "tools/frontier-client/FrontierWindows.Common.psm1");
  fs.mkdirSync(path.dirname(common), { recursive: true });
  fs.writeFileSync(common, COMMON_FIXTURE);
  const source = path.join(root, "retail/stillness");
  const cache = path.join(root, "retail/ResFiles");
  for (const relative of ["code.ccp", "manifest.dat", "bin64/blue.pyd", "bin64/exefile.exe",
    "bin64/cacert.pem", "bin64/packages/certifi/cacert.pem"]) {
    const file = path.join(source, relative);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, `immutable source ${relative}\n`);
  }
  fs.writeFileSync(path.join(source, "start.ini"), "[main]\nbuild=3693609\nappname=FRONTIER\n");
  fs.mkdirSync(cache, { recursive: true });
  fs.writeFileSync(path.join(cache, "resource-a"), "resource payload a");
  fs.writeFileSync(path.join(cache, "resource-b"), "resource payload b");
  return { root, script, source, cache, stagingBase: path.join(root, "_local/frontier-client-stage"),
    copyLog: path.join(root, "copy-log.json"), localAppData: path.join(root, "local-app-data") };
}

function treeHashes(root) {
  const output = {};
  function visit(directory) {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const file = path.join(directory, entry.name);
      if (entry.isDirectory()) visit(file);
      else output[path.relative(root, file)] = crypto.createHash("sha256").update(fs.readFileSync(file)).digest("hex");
    }
  }
  visit(root);
  return output;
}

function runStage(context, failCopy = 0, parameters = {}) {
  return spawnSync("pwsh", ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", INVOKE_STAGE], {
    encoding: "utf8",
    env: { ...process.env, LOCALAPPDATA: context.localAppData,
      FRONTIER_STAGE_SCRIPT: context.script, FRONTIER_STAGE_SOURCE: context.source,
      FRONTIER_STAGE_CACHE: context.cache, FRONTIER_STAGE_FAIL_COPY: String(failCopy),
      FRONTIER_STAGE_COPY_LOG: context.copyLog, FRONTIER_STAGE_PARAMETERS: JSON.stringify(parameters) },
  });
}

for (const [failCopy, label] of [[1, "build"], [2, "resource"]] as const) {
  test(`3693609 interrupted ${label} copy rejects a negative exit and removes incomplete staging`, { skip: !windows }, t => {
    const context = fixture(t);
    const original = treeHashes(path.join(context.root, "retail"));
    const result = runStage(context, failCopy);
    assert.ifError(result.error);
    assert.notEqual(result.status, 0, result.stdout);
    assert.match(result.stderr, /robocopy failed with exit code -1/);
    assert.equal(fs.existsSync(path.join(context.stagingBase, "3693609")), false, "no stage may be published");
    assert.deepEqual(fs.readdirSync(context.stagingBase), [], "the initializing copy must be removed");
    const calls = JSON.parse(fs.readFileSync(context.copyLog, "utf8").replace(/^\uFEFF/, ""));
    assert.equal(calls.length, failCopy);
    if (failCopy === 2) assert.ok(calls[1].arguments.includes("/MT:16"));
    assert.deepEqual(treeHashes(path.join(context.root, "retail")), original);
  });
}

test("3693609 stages copied resources in this worktree and reuses its unpatched marker", { skip: !windows }, t => {
  const context = fixture(t);
  const original = treeHashes(path.join(context.root, "retail"));
  const first = runStage(context);
  assert.ifError(first.error);
  assert.equal(first.status, 0, first.stderr || first.stdout);
  const stage = path.join(context.stagingBase, "3693609");
  const markerPath = path.join(stage, ".evejs-frontier-stage.json");
  const markerBytes = fs.readFileSync(markerPath);
  const marker = JSON.parse(markerBytes.toString("utf8").replace(/^\uFEFF/, ""));
  assert.equal(path.resolve(marker.stagingBase), path.resolve(context.stagingBase));
  assert.equal(marker.resFiles.mode, "copy");
  assert.equal(Object.hasOwn(marker, "sourceSync"), true);
  assert.equal(marker.sourceSync, null);
  assert.equal(marker.patchState, "unpatched");
  assert.equal(fs.lstatSync(path.join(stage, "ResFiles")).isSymbolicLink(), false);
  assert.deepEqual(treeHashes(path.join(stage, "ResFiles")), treeHashes(context.cache));
  assert.equal(fs.existsSync(path.join(context.localAppData, "EveJS-Frontier/windows/staged-client")),
    false, "target staging must not create the shared default stage base");
  const beforeRepeat = treeHashes(stage);
  const second = runStage(context);
  assert.ifError(second.error);
  assert.equal(second.status, 0, second.stderr || second.stdout);
  assert.deepEqual(treeHashes(stage), beforeRepeat);
  assert.deepEqual(fs.readFileSync(markerPath), markerBytes);
  assert.deepEqual(treeHashes(path.join(context.root, "retail")), original);
});

test("3693609 explicitly disabled resource copying rejects before creating staging files", { skip: !windows }, t => {
  const context = fixture(t);
  const original = treeHashes(path.join(context.root, "retail"));
  const result = runStage(context, 0, { CopyResFiles: false });
  assert.ifError(result.error);
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /3693609 staging requires a copied ResFiles cache/);
  assert.equal(fs.existsSync(context.stagingBase), false);
  assert.equal(fs.existsSync(context.copyLog), false);
  assert.deepEqual(treeHashes(path.join(context.root, "retail")), original);
});
