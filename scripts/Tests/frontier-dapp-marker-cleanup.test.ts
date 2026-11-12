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

const INVOKE_HELPER = String.raw`
$ErrorActionPreference = 'Stop'
# Load the actual stop helpers through the side-effect-free missing-runtime path.
. $env:FRONTIER_CLEANUP_SCRIPT -Build 3693609 -ServerOnly -Status
$expected = Get-Content -LiteralPath $env:FRONTIER_CLEANUP_EXPECTED -Raw | ConvertFrom-Json
New-Item -ItemType Directory -Path $RuntimeRoot -Force | Out-Null
$expected | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $DappPidMarker -Encoding utf8
switch ($env:FRONTIER_CLEANUP_MODE) {
    'changed-pid' { $changed = $expected.PSObject.Copy(); $changed.pid++; $changed | ConvertTo-Json | Set-Content -LiteralPath $DappPidMarker }
    'changed-node' { $changed = $expected.PSObject.Copy(); $changed.nodePath += '.foreign'; $changed | ConvertTo-Json | Set-Content -LiteralPath $DappPidMarker }
    'foreign-build' { $changed = $expected.PSObject.Copy(); $changed.build = '3640684'; $changed | ConvertTo-Json | Set-Content -LiteralPath $DappPidMarker }
    'malformed' { Set-Content -LiteralPath $DappPidMarker -Value '{' }
    'already-absent' { Microsoft.PowerShell.Management\Remove-Item -LiteralPath $DappPidMarker -Force }
}
function Remove-Item {
    [CmdletBinding()]
    param([string]$LiteralPath, [switch]$Force)
    if ($LiteralPath -ne $DappPidMarker) { throw 'Unexpected cleanup target' }
    if ($env:FRONTIER_CLEANUP_MODE -eq 'remove-permission') {
        throw [UnauthorizedAccessException]::new('injected marker deletion permission failure')
    }
    if ($env:FRONTIER_CLEANUP_MODE -eq 'delete-race') {
        Microsoft.PowerShell.Management\Remove-Item -LiteralPath $LiteralPath -Force -ErrorAction Stop
    }
    Microsoft.PowerShell.Management\Remove-Item -LiteralPath $LiteralPath -Force -ErrorAction Stop
}
function Get-Content {
    [CmdletBinding()]
    param([string]$LiteralPath, [switch]$Raw)
    if ($LiteralPath -eq $DappPidMarker -and $env:FRONTIER_CLEANUP_MODE -eq 'read-race') {
        Microsoft.PowerShell.Management\Remove-Item -LiteralPath $LiteralPath -Force -ErrorAction Stop
    }
    Microsoft.PowerShell.Management\Get-Content -LiteralPath $LiteralPath -Raw:$Raw -ErrorAction Stop
}
function Get-Item {
    [CmdletBinding()]
    param([string]$LiteralPath, [switch]$Force)
    if ($LiteralPath -eq $DappPidMarker -and $env:FRONTIER_CLEANUP_MODE -eq 'read-permission') {
        throw [UnauthorizedAccessException]::new('injected marker read permission failure')
    }
    if ($LiteralPath -eq $DappPidMarker -and $env:FRONTIER_CLEANUP_MODE -eq 'marker-reparse') {
        return [pscustomobject]@{ Attributes = [IO.FileAttributes]::ReparsePoint }
    }
    if ($LiteralPath -eq $RuntimeRoot -and $env:FRONTIER_CLEANUP_MODE -eq 'ancestor-reparse') {
        return [pscustomobject]@{ Attributes = [IO.FileAttributes]::Directory -bor [IO.FileAttributes]::ReparsePoint }
    }
    Microsoft.PowerShell.Management\Get-Item -LiteralPath $LiteralPath -Force:$Force -ErrorAction Stop
}
Remove-MatchingDappPidMarker -Expected $expected
Remove-MatchingDappPidMarker -Expected $expected
`;

function runHelper(t, mode) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-dapp-marker-cleanup-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const script = path.join(root, "StopFrontier.ps1");
  fs.copyFileSync(path.join(REPO, "StopFrontier.ps1"), script);
  const common = path.join(root, "tools/frontier-client/FrontierWindows.Common.psm1");
  fs.mkdirSync(path.dirname(common), { recursive: true });
  fs.writeFileSync(common, "# No client process action is used by ServerOnly/Status.\n");
  const runtimeRoot = path.join(root, "_local/frontier-runtime/3693609");
  const expected = { kind: "evejs-frontier-dapp-process", schemaVersion: 1, build: "3693609", runtimeRoot,
    pid: 2147483647, processStartTimeUtcTicks: 123, nodePath: process.execPath,
    dappEntry: path.join(root, "smart-assembly-control/scripts/serve.mjs") };
  const expectedPath = path.join(root, "expected.json");
  fs.writeFileSync(expectedPath, JSON.stringify(expected));
  const result = spawnSync("pwsh", ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", INVOKE_HELPER], {
    encoding: "utf8", env: { ...process.env, FRONTIER_CLEANUP_SCRIPT: script,
      FRONTIER_CLEANUP_EXPECTED: expectedPath, FRONTIER_CLEANUP_MODE: mode },
  });
  assert.ifError(result.error);
  return { result, marker: path.join(runtimeRoot, ".evejs-frontier-dapp.pid.json") };
}

test("dApp PID cleanup is idempotent when an owned marker is absent or disappears during read/delete", { skip: !windows }, t => {
  for (const mode of ["matching", "already-absent", "read-race", "delete-race"]) {
    const { result, marker } = runHelper(t, mode);
    assert.equal(result.status, 0, `${mode}: ${result.stderr || result.stdout}`);
    assert.equal(fs.existsSync(marker), false, mode);
  }
});

test("dApp PID cleanup preserves changed, foreign and malformed markers", { skip: !windows }, t => {
  for (const [mode, diagnostic] of [["changed-pid", /changed while stopping/], ["changed-node", /changed while stopping/],
    ["foreign-build", /not an exact build-owned process record/], ["malformed", /PID marker is malformed/]] as const) {
    const { result, marker } = runHelper(t, mode);
    assert.notEqual(result.status, 0, mode);
    assert.match(result.stderr, diagnostic, mode);
    assert.equal(fs.existsSync(marker), true, mode);
  }
});

test("dApp PID cleanup propagates permission errors and refuses redirected marker paths", { skip: !windows }, t => {
  for (const [mode, diagnostic] of [["read-permission", /injected marker read permission failure/],
    ["remove-permission", /injected marker deletion permission failure/], ["marker-reparse", /reparse-point/],
    ["ancestor-reparse", /reparse-point/]] as const) {
    const { result, marker } = runHelper(t, mode);
    assert.notEqual(result.status, 0, mode);
    assert.match(result.stderr, diagnostic, mode);
    assert.equal(fs.existsSync(marker), true, mode);
  }
});
