#requires -Version 7.0

[CmdletBinding()]
param(
    [string]$CandidateRoot,
    [string]$NodePath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$CandidateBase = Join-Path $RepoRoot '_local/nebula-content-conversion'
$Candidate = if ($CandidateRoot) {
    [IO.Path]::GetFullPath($CandidateRoot)
} else {
    Join-Path $CandidateBase '3767371-stage1'
}
if (-not [string]::Equals(
    (Split-Path -Parent $Candidate), $CandidateBase, [StringComparison]::OrdinalIgnoreCase
)) {
    throw "Select a direct candidate directory under $CandidateBase."
}

$Store = Join-Path $Candidate 'store'
$Data = Join-Path $Store 'data'
$RecipeOverlay = Join-Path $Store 'nebula-recipe-overlay.json'
foreach ($Path in @($CandidateBase, $Candidate, $Store, $Data, $RecipeOverlay)) {
    $Item = Get-Item -LiteralPath $Path -Force
    if ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Nebula candidate paths cannot be reparse points: $Path"
    }
}

if (-not $NodePath) {
    Import-Module (Join-Path $RepoRoot 'tools/frontier-client/FrontierWindows.Common.psm1') -Force
    $NodePath = Get-FrontierNodePath
}

foreach ($Port in @(26310, 26311, 26312, 26313, 26314, 5222)) {
    $Listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Port)
    try {
        $Listener.Start()
    } catch {
        throw "Cannot bind Nebula 3767371 candidate port ${Port}: $($_.Exception.Message)"
    } finally {
        $Listener.Stop()
    }
}

$Environment = @{
    EVEJS_CONFIG_DIR = $Candidate
    EVEJS_LOG_DIR = Join-Path $Candidate 'server-logs'
    EVEJS_GAMESTORE_DATA_DIR = $Data
    EVEJS_NEBULA_3712181_RECIPE_OVERLAY = $null
    EVEJS_NEBULA_3767371_RECIPE_OVERLAY = $RecipeOverlay
    EVEJS_FRONTIER_3767371_RETAIL_CHEMISTRY_ENABLED = 'true'
    EVEJS_FRONTIER_LOCAL_SHIPYARD_ENABLED = 'false'
    EVEJS_STATIC_JSONL_ROOT = Join-Path $RepoRoot '_local/frontier-sde/3767371'
    EVEJS_EXPLORATION_WORLD_PATH = Join-Path $RepoRoot '_local/frontier-worlds/3551616-for-3767371/candidate/world.json'
    EVEJS_FRONTIER_CONTRACT_INDEX = Join-Path $RepoRoot '_local/frontier-contracts/3767371/frontier-contract-index.json'
    EVEJS_CLIENT_COMPATIBILITY_PROFILE = 'frontier'
    EVEJS_CLIENT_BUILD_PROFILE = 'frontier-3767371'
    EVEJS_CLIENT_BUILD = '3767371'
    EVEJS_COLLISION_BUNDLE_REQUIRED = '1'
    EVEJS_GAME_SERVER_BIND_HOST = '127.0.0.1'
    EVEJS_GAME_SERVER_HOST = '127.0.0.1'
    EVEJS_SERVER_PORT = '26310'
    EVEJS_IMAGE_SERVER_URL = 'http://127.0.0.1:26311/'
    EVEJS_IMAGE_SERVER_BIND_HOST = '127.0.0.1'
    EVEJS_MICROSERVICES_REDIRECT_URL = 'http://127.0.0.1:26312/'
    EVEJS_MICROSERVICES_PUBLIC_BASE_URL = 'http://127.0.0.1:26312/'
    EVEJS_MICROSERVICES_BIND_HOST = '127.0.0.1'
    EVEJS_PROXY_GATEWAY_MODE = 'local'
    EVEJS_PROXY_LOCAL_INTERCEPT = 'true'
    EVEJS_PROXY_LOOPBACK_CDN_LISTEN_PORT = '0'
    EVEJS_PROXY_UNHANDLED_HOST_POLICY = 'block'
    EVEJS_PROXY_ALLOWED_HOSTS = ''
    EVEJS_REDSHIFT_MONITOR_HOST = '127.0.0.1'
    EVEJS_REDSHIFT_MONITOR_PORT = '26314'
    EVEJS_XMPP_SERVER_BIND_HOST = '127.0.0.1'
    EVEJS_XMPP_SERVER_PORT = '5222'
    EVEJS_XMPP_CONNECT_HOST = '127.0.0.1'
    EVEJS_DEV_AUTO_CREATE_ACCOUNTS = 'true'
    EVEJS_DEV_SKIP_PASSWORD_VALIDATION = 'true'
    EVEJS_SUI_ASSEMBLY_SYNC_ENABLED = 'false'
    EVEJS_SUI_CHARACTER_PROVISIONING_ENABLED = 'false'
    EVEJS_SUI_NPC_CHARACTER_PROVISIONING_ENABLED = 'false'
    EVEJS_NPC_PILOT_IDENTITIES_ENABLED = 'false'
    EVEJS_SUI_WORLD_CONFIG_PATH = Join-Path $Candidate 'world.private.json'
    EVEJS_VOXEL_MINING_ENABLED = 'false'
    EVEJS_SKIP_NPC_STARTUP = '1'
    EVEJS_MARKET_DAEMON_ENABLED = 'false'
    EVEJS_WORMHOLES_ENABLED = 'false'
}

$Previous = @{}
try {
    foreach ($Name in $Environment.Keys) {
        $Previous[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process')
        [Environment]::SetEnvironmentVariable($Name, $Environment[$Name], 'Process')
    }
    & $NodePath (Join-Path $RepoRoot 'server/index.js')
    if ($LASTEXITCODE -ne 0) { throw "Nebula 3767371 candidate server exited with code $LASTEXITCODE." }
} finally {
    foreach ($Name in $Previous.Keys) {
        [Environment]::SetEnvironmentVariable($Name, $Previous[$Name], 'Process')
    }
}
