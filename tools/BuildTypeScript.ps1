[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$npm = Get-Command npm.cmd, npm -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
$node = Get-Command node.exe, node -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
if (-not $npm -or -not $node) {
    throw 'npm is required to build EveJS. Install Node.js 24 LTS and open a fresh terminal.'
}

function Test-ToolSqlite {
    $ErrorActionPreference = 'Continue'
    & $node.Source -e "const Database = require(process.argv[1]); const db = new Database(':memory:'); try { if (db.prepare('SELECT 1 AS ok').get().ok !== 1) process.exitCode = 1; } finally { db.close(); }" (Join-Path $repoRoot 'server\node_modules\better-sqlite3') *> $null
    return $LASTEXITCODE -eq 0
}

function Test-ToolDependencies {
    param([string]$Directory)
    $ErrorActionPreference = 'Continue'
    Push-Location $Directory
    try {
        & $npm.Source ls --all --include=dev --silent *> $null
        return $LASTEXITCODE -eq 0
    }
    finally {
        Pop-Location
    }
}

Push-Location $repoRoot
try {
    # Include development dependencies even when NODE_ENV=production: the
    # compiler and the tools' runtime imports are both needed. A lone tsc file
    # can survive an incomplete install, so verify the whole dependency tree.
    if (-not (Test-ToolDependencies $repoRoot)) {
        Write-Host '[evejs] Installing the TypeScript build dependencies ...'
        # Defer the root postinstall build until server dependencies are ready.
        & $npm.Source ci --include=dev --ignore-scripts
        if ($LASTEXITCODE -ne 0) { throw 'Root npm ci failed.' }
    }
    $serverRoot = Join-Path $repoRoot 'server'
    if (-not (Test-ToolDependencies $serverRoot)) {
        Write-Host '[evejs] Installing the server dependencies used by tools ...'
        & $npm.Source --prefix $serverRoot ci --include=dev
        if ($LASTEXITCODE -ne 0) { throw 'Server npm ci failed.' }
    }
    if (-not (Test-ToolSqlite)) {
        Write-Host '[evejs] Repairing the native SQLite dependency used by tools ...'
        & $npm.Source --prefix $serverRoot rebuild better-sqlite3 --ignore-scripts=false
        if ($LASTEXITCODE -ne 0 -or -not (Test-ToolSqlite)) {
            throw 'The server SQLite binding could not be loaded after rebuilding better-sqlite3.'
        }
    }
    Write-Host '[evejs] Compiling TypeScript ...'
    & $npm.Source run build
    if ($LASTEXITCODE -ne 0) { throw 'TypeScript build failed.' }
}
finally {
    Pop-Location
}
