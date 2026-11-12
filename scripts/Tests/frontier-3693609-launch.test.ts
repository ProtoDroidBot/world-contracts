"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const test = require("node:test");
const ROOT = path.resolve(__dirname, "../..");
const probe = process.platform === "win32" ? spawnSync("pwsh", ["-NoProfile", "-Command", "exit 0"]) : { status: 1 };
const windows = process.platform === "win32" && probe.status === 0;

const COMMON = String.raw`
function Read-FrontierStageMarker {
    param([string]$StageRoot, [int]$ExpectedBuild)
    $marker = Get-Content -LiteralPath (Join-Path $StageRoot '.evejs-frontier-stage.json') -Raw | ConvertFrom-Json
    if ($marker.build -ne $ExpectedBuild) { throw 'Wrong fixture stage build' }
    return $marker
}
function Test-FrontierSamePath([string]$Left, [string]$Right) {
    return [IO.Path]::GetFullPath($Left).Equals([IO.Path]::GetFullPath($Right), [StringComparison]::OrdinalIgnoreCase)
}
function Test-FrontierContainedPath([string]$Path, [string]$Root) {
    return [IO.Path]::GetFullPath($Path).StartsWith(([IO.Path]::GetFullPath($Root).TrimEnd('\') + '\'), [StringComparison]::OrdinalIgnoreCase)
}
function Protect-FrontierLaunchArgument([string]$Value) { return $Value }
function Get-FrontierClientProcessState {
    param([string]$MarkerPath, [int]$Build, [string]$ExpectedStageRoot)
    [ordered]@{ markerPath = $MarkerPath; build = $Build; expectedStageRoot = $ExpectedStageRoot } |
        ConvertTo-Json -Compress | Set-Content -LiteralPath $env:FRONTIER_LAUNCH_STATE_LOG
    return [pscustomobject]@{ State = $env:FRONTIER_LAUNCH_EXISTING_STATE; Marker = [pscustomobject]@{ pid = 888 } }
}
function Write-FrontierJsonAtomic {
    param([string]$Path, $Value)
    $Value | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $Path -Encoding utf8
}
Export-ModuleMember -Function *
`;

const INVOKE = String.raw`
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class NativeLaunchArgvFixture {
    [DllImport("shell32.dll", SetLastError=true)] static extern IntPtr CommandLineToArgvW([MarshalAs(UnmanagedType.LPWStr)] string command, out int count);
    [DllImport("kernel32.dll")] static extern IntPtr LocalFree(IntPtr value);
    public static string[] Parse(string command) {
        int count; IntPtr block = CommandLineToArgvW(command, out count);
        if (block == IntPtr.Zero) throw new Exception("Argument parser failed");
        try { var args = new string[count]; for (int i=0;i<count;i++) args[i] = Marshal.PtrToStringUni(Marshal.ReadIntPtr(block, i*IntPtr.Size)); return args; }
        finally { LocalFree(block); }
    }
}
'@
function global:Get-Acl { param([string]$LiteralPath); return [pscustomobject]@{ Access = @() } }
function global:Start-Process {
    param([string]$FilePath, [string[]]$ArgumentList, [string]$WorkingDirectory,
          [string]$RedirectStandardOutput, [string]$RedirectStandardError, [switch]$PassThru)
    $command = '"' + $FilePath + '" ' + [string]::Join(' ', $ArgumentList)
    [ordered]@{ filePath = $FilePath; arguments = @([NativeLaunchArgvFixture]::Parse($command) | Select-Object -Skip 1);
        nativeArguments = @($ArgumentList); workingDirectory = $WorkingDirectory;
        stdout = $RedirectStandardOutput; stderr = $RedirectStandardError;
        gateway = $env:FRONTIER_PUBLIC_GATEWAY_ADDRESS; secure = $env:FRONTIER_PUBLIC_GATEWAY_IS_SECURE;
        cache = $env:EO_REMOTEFILECACHEFOLDER; logRoot = [Environment]::GetEnvironmentVariable('JSONL-LOGPATH', 'Process') } |
        ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $env:FRONTIER_LAUNCH_START_LOG -Encoding utf8
    $process = [pscustomobject]@{ Id = 424242; StartTime = [DateTime]::Parse('2026-11-12T12:00:00Z'); HasExited = $false }
    $process | Add-Member -MemberType ScriptMethod -Name Refresh -Value {}
    return $process
}
$env:FRONTIER_PUBLIC_GATEWAY_ADDRESS = 'before-gateway'
$env:FRONTIER_PUBLIC_GATEWAY_IS_SECURE = 'before-secure'
[Environment]::SetEnvironmentVariable('JSONL-LOGPATH', 'before-logs', 'Process')
$parameters = $env:FRONTIER_LAUNCH_PARAMETERS | ConvertFrom-Json -AsHashtable
& $env:FRONTIER_LAUNCH_SCRIPT -Build $env:FRONTIER_LAUNCH_BUILD -StagedRoot $env:FRONTIER_LAUNCH_STAGE @parameters
[ordered]@{ gateway = $env:FRONTIER_PUBLIC_GATEWAY_ADDRESS; secure = $env:FRONTIER_PUBLIC_GATEWAY_IS_SECURE;
    logRoot = [Environment]::GetEnvironmentVariable('JSONL-LOGPATH', 'Process') } |
    ConvertTo-Json -Compress | Set-Content -LiteralPath $env:FRONTIER_LAUNCH_RESTORED_LOG
`;

function fixture(t, build = "3693609") {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "frontier-launch-ports-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const script = path.join(root, "PlayFrontier.ps1"), stage = path.join(root, "stages", build);
  fs.copyFileSync(path.join(ROOT, "PlayFrontier.ps1"), script);
  fs.mkdirSync(path.join(root, "tools/frontier-client"), { recursive: true });
  fs.writeFileSync(path.join(root, "tools/frontier-client/FrontierWindows.Common.psm1"), COMMON);
  fs.writeFileSync(path.join(root, "PatchFrontierClientTrust.ps1"), String.raw`
param([string]$StagedRoot, [switch]$Check)
if (-not $Check) { throw 'Launch must retain full staged trust verification' }
[IO.File]::WriteAllText($env:FRONTIER_LAUNCH_CHECK_LOG, 'full trust check retained')
`);
  fs.mkdirSync(path.join(stage, "bin64"), { recursive: true });
  fs.mkdirSync(path.join(stage, "ResFiles"));
  fs.writeFileSync(path.join(stage, "bin64/exefile.exe"), "fixture only; never executed");
  const retail = path.join(root, "retail"); fs.mkdirSync(retail);
  fs.writeFileSync(path.join(stage, ".evejs-frontier-stage.json"), JSON.stringify({ build: Number(build), sourceRoot: retail,
    sourceClientRoot: retail, resFiles: { mode: "copy", sourceTarget: path.join(retail, "ResFiles") } }));
  const session = path.join(root, "captured session.args");
  const captured = ['/server:203.0.113.1', '/port:26100', '/settingsprofile=OldProfile', '/custom:literal"quote', '/custompath:C:\\trailing path\\'];
  fs.writeFileSync(session, captured.join("\n") + "\n");
  const local = path.join(root, "local app data"), logRoot = path.join(root, "candidate client logs");
  return { root, script, stage, retail, session, captured, build, local, logRoot,
    marker: path.join(local, "EveJS-Frontier/windows/logs", build, "client.pid.json"),
    startLog: path.join(root, "mock-start.json"), stateLog: path.join(root, "state.json"),
    checkLog: path.join(root, "check.log"), restoredLog: path.join(root, "restored.json") };
}

function invoke(f, parameters, state = "absent") {
  const result = spawnSync("pwsh", ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", INVOKE], { encoding: "utf8",
    env: { ...process.env, LOCALAPPDATA: f.local, FRONTIER_LAUNCH_SCRIPT: f.script, FRONTIER_LAUNCH_STAGE: f.stage,
      FRONTIER_LAUNCH_BUILD: f.build, FRONTIER_LAUNCH_PARAMETERS: JSON.stringify(parameters),
      FRONTIER_LAUNCH_EXISTING_STATE: state, FRONTIER_LAUNCH_START_LOG: f.startLog,
      FRONTIER_LAUNCH_STATE_LOG: f.stateLog, FRONTIER_LAUNCH_CHECK_LOG: f.checkLog, FRONTIER_LAUNCH_RESTORED_LOG: f.restoredLog } });
  assert.ifError(result.error);
  return result;
}
function read(file) { return JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, "")); }

test("3693609 endpoint launch uses native port override, private profile/logs and canonical PID ownership", { skip: !windows }, t => {
  const f = fixture(t);
  const result = invoke(f, { Background: true, ServerPort: 28600, GatewayPort: 28603, SettingsProfile: "EveJSFrontier3693609", LogRoot: f.logRoot, SessionFile: f.session });
  assert.equal(result.status, 0, result.stderr || result.stdout);
  const launched = read(f.startLog), marker = read(f.marker), state = read(f.stateLog);
  assert.deepEqual(launched.arguments.filter(arg => arg.startsWith("/server:")), ["/server:127.0.0.1"]);
  assert.deepEqual(launched.arguments.filter(arg => arg.startsWith("/port:")), ["/port:28600"]);
  assert.deepEqual(launched.arguments.filter(arg => arg.startsWith("/settingsprofile=")), ["/settingsprofile=EveJSFrontier3693609"]);
  assert.ok(launched.arguments.includes(f.captured[3])); assert.ok(launched.arguments.includes(f.captured[4]));
  assert.equal(launched.gateway, "127.0.0.1:28603"); assert.equal(launched.secure, "1"); assert.equal(launched.logRoot, f.logRoot);
  assert.equal(launched.workingDirectory, path.join(f.stage, "bin64"));
  assert.equal(state.markerPath, f.marker); assert.equal(state.expectedStageRoot, f.stage);
  assert.equal(marker.exefile, path.join(f.stage, "bin64/exefile.exe")); assert.equal(marker.pid, 424242);
  assert.equal(marker.serverPort, 28600); assert.equal(marker.gatewayPort, 28603); assert.equal(marker.logRoot, f.logRoot);
  assert.equal(marker.settingsProfile, "EveJSFrontier3693609");
  assert.deepEqual(read(f.restoredLog), { gateway: "before-gateway", secure: "before-secure", logRoot: "before-logs" });
  assert.equal(fs.existsSync(f.checkLog), true);
});

test("historical Windows launch defaults retain their endpoints, profile and log location", { skip: !windows }, t => {
  const f = fixture(t, "3502403"), result = invoke(f, { Background: true });
  assert.equal(result.status, 0, result.stderr || result.stdout);
  const launched = read(f.startLog);
  assert.ok(launched.arguments.includes("/port:26000")); assert.ok(launched.arguments.includes("/settingsprofile=EveJSFrontier"));
  assert.equal(launched.gateway, "127.0.0.1:26103"); assert.equal(launched.logRoot, path.dirname(f.marker));
});

test("launch rejects invalid/equal ports and unsafe settings before checking or starting a client", { skip: !windows }, t => {
  for (const parameters of [{ ServerPort: 0 }, { GatewayPort: 65536 }, { ServerPort: 28603, GatewayPort: 28603 }, { SettingsProfile: "../shared" }]) {
    const f = fixture(t), result = invoke(f, { Background: true, ...parameters });
    assert.notEqual(result.status, 0, JSON.stringify(parameters));
    assert.equal(fs.existsSync(f.startLog), false); assert.equal(fs.existsSync(f.checkLog), false);
  }
});

test("custom log roots cannot write staged/retail inputs or bypass existing background ownership", { skip: !windows }, t => {
  for (const source of ["stage", "retail"]) {
    const f = fixture(t), result = invoke(f, { Background: true, LogRoot: path.join(f[source], "logs") });
    assert.notEqual(result.status, 0); assert.match(result.stderr, /log root overlaps/);
    assert.equal(fs.existsSync(f.startLog), false); assert.equal(fs.existsSync(path.join(f[source], "logs")), false);
  }
  const f = fixture(t);
  fs.mkdirSync(path.dirname(f.marker), { recursive: true }); fs.writeFileSync(f.marker, "owned marker must survive");
  const result = invoke(f, { Background: true, LogRoot: f.logRoot }, "running");
  assert.notEqual(result.status, 0); assert.match(result.stderr, /already running/);
  assert.equal(read(f.stateLog).markerPath, f.marker); assert.equal(fs.existsSync(f.startLog), false);
  assert.equal(fs.readFileSync(f.marker, "utf8"), "owned marker must survive"); assert.equal(fs.existsSync(f.logRoot), false);
});
