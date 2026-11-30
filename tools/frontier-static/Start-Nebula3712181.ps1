#requires -Version 7.0

[CmdletBinding()]
param([string]$CandidateRoot)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$CandidateBase = Join-Path $RepoRoot '_local/nebula-content-conversion'
$Candidate = if ($CandidateRoot) { [IO.Path]::GetFullPath($CandidateRoot) } else { Join-Path $CandidateBase 'candidate' }
if (-not $Candidate.StartsWith("$CandidateBase$([IO.Path]::DirectorySeparatorChar)", [StringComparison]::OrdinalIgnoreCase)) {
    throw "Candidate root must be within $CandidateBase."
}
$Store = Join-Path $Candidate 'store'
$Stage = Join-Path $Candidate 'stage/3712181'
$Data = Join-Path $Store 'data'
foreach ($Path in @($CandidateBase, $Candidate, $Store, $Data, $Stage)) {
    if ((Get-Item -LiteralPath $Path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Candidate directories cannot be reparse points: $Path"
    }
}
$RecipeOverlay = Join-Path $Store 'nebula-recipe-overlay.json'
$ItemEvidence = Join-Path $Store 'nebula-item-evidence.json'
$StoreManifest = Get-Content -LiteralPath (Join-Path $Store 'manifest.json') -Raw | ConvertFrom-Json
$Marker = Get-Content -LiteralPath (Join-Path $Stage '.evejs-frontier-stage.json') -Raw | ConvertFrom-Json
$Receipt = $Marker.nebulaContent3712181

if ($Marker.build -ne 3712181 -or $Marker.resFiles.mode -ne 'copy' -or
    $Receipt.sourceBuild -ne 2703993 -or
    (Get-FileHash -LiteralPath $RecipeOverlay -Algorithm SHA256).Hash -ine $Receipt.recipeOverlaySha256 -or
    (Get-FileHash -LiteralPath $ItemEvidence -Algorithm SHA256).Hash -ine $Receipt.itemEvidenceSha256 -or
    (Get-FileHash -LiteralPath (Join-Path $Stage 'code.ccp') -Algorithm SHA256).Hash -ine $Marker.currentHashes.'code.ccp') {
    throw 'The Nebula stage and its isolated store must have matching content receipts.'
}

foreach ($Port in @(26300, 26301, 26302, 26303, 26304, 5522)) {
    $Listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Port)
    try {
        $Listener.Start()
    } catch {
        throw "Cannot reserve Nebula candidate port ${Port}: $($_.Exception.Message)"
    } finally {
        $Listener.Stop()
    }
}

$Environment = @{
    EVEJS_CONFIG_DIR = $Candidate
    EVEJS_LOG_DIR = Join-Path $Candidate 'server-logs'
    EVEJS_GAMESTORE_DATA_DIR = $Data
    EVEJS_NEBULA_3712181_RECIPE_OVERLAY = $RecipeOverlay
    EVEJS_NEBULA_3712181_VOXEL_MINING = '0'
    EVEJS_STATIC_JSONL_ROOT = Join-Path $RepoRoot '_local/frontier-sde/3712181'
    EVEJS_EXPLORATION_WORLD_PATH = Join-Path $RepoRoot '_local/frontier-worlds/3551616-for-3712181/candidate/world.json'
    EVEJS_FRONTIER_CONTRACT_INDEX = Join-Path $RepoRoot '_local/frontier-contracts/3712181/frontier-contract-index.json'
    EVEJS_CLIENT_COMPATIBILITY_PROFILE = 'frontier'
    EVEJS_CLIENT_BUILD_PROFILE = 'frontier-3712181'
    EVEJS_CLIENT_BUILD = '3712181'
    EVEJS_CLIENT_VERSION = '20.04'
    EVEJS_PROJECT_CODENAME = 'cycle-7'
    EVEJS_COLLISION_BUNDLE_REQUIRED = '1'
    EVEJS_GAME_SERVER_BIND_HOST = '127.0.0.1'
    EVEJS_GAME_SERVER_HOST = '127.0.0.1'
    EVEJS_SERVER_PORT = '26300'
    EVEJS_IMAGE_SERVER_URL = 'http://127.0.0.1:26301/'
    EVEJS_IMAGE_SERVER_BIND_HOST = '127.0.0.1'
    EVEJS_MICROSERVICES_REDIRECT_URL = 'http://127.0.0.1:26302/'
    EVEJS_MICROSERVICES_PUBLIC_BASE_URL = 'http://127.0.0.1:26302/'
    EVEJS_MICROSERVICES_BIND_HOST = '127.0.0.1'
    EVEJS_PROXY_GATEWAY_MODE = 'local'
    EVEJS_PROXY_LOOPBACK_CDN_LISTEN_PORT = '0'
    EVEJS_PROXY_UNHANDLED_HOST_POLICY = 'block'
    EVEJS_PROXY_ALLOWED_HOSTS = ''
    EVEJS_REDSHIFT_MONITOR_HOST = '127.0.0.1'
    EVEJS_REDSHIFT_MONITOR_PORT = '26304'
    EVEJS_XMPP_SERVER_BIND_HOST = '127.0.0.1'
    EVEJS_XMPP_SERVER_PORT = '5522'
    EVEJS_XMPP_CONNECT_HOST = '127.0.0.1'
    EVEJS_DEV_AUTO_CREATE_ACCOUNTS = 'true'
    EVEJS_DEV_SKIP_PASSWORD_VALIDATION = 'true'
    EVEJS_SUI_ASSEMBLY_SYNC_ENABLED = 'false'
    EVEJS_SUI_NPC_CHARACTER_PROVISIONING_ENABLED = 'false'
    EVEJS_NPC_PILOT_IDENTITIES_ENABLED = 'false'
    EVEJS_SUI_WORLD_CONFIG_PATH = Join-Path $Candidate 'world.private.json'
    EVEJS_SKIP_NPC_STARTUP = '1'
    EVEJS_MARKET_DAEMON_ENABLED = 'false'
    EVEJS_WORMHOLES_ENABLED = 'false'
}

if ($StoreManifest.nebulaContent.PSObject.Properties['voxelMining']) {
    $Environment.EVEJS_NEBULA_3712181_VOXEL_MINING = '1'
    $Environment.EVEJS_VOXEL_MINING_ENABLED = 'true'
    $Environment.EVEJS_MINING_ENABLED = 'true'
}

$Previous = @{}
try {
    foreach ($Name in $Environment.Keys) {
        $Previous[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process')
        [Environment]::SetEnvironmentVariable($Name, $Environment[$Name], 'Process')
    }
    & node (Join-Path $RepoRoot 'server/index.js')
    if ($LASTEXITCODE -ne 0) { throw "Nebula candidate server exited with code $LASTEXITCODE." }
} finally {
    foreach ($Name in $Previous.Keys) {
        [Environment]::SetEnvironmentVariable($Name, $Previous[$Name], 'Process')
    }
}
