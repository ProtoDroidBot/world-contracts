param(
    [switch]$IncludeProjects,
    [switch]$Yes
)

$ErrorActionPreference = "Stop"
$toolsRoot = Split-Path -Parent $PSScriptRoot
$allowedRoot = [IO.Path]::GetFullPath($toolsRoot).TrimEnd("\") + "\"
$ownershipRoots = @(
    (Join-Path $toolsRoot ".elysian\runtime\installations"),
    (Join-Path $toolsRoot "ElysianRegion\V2\runtime\installations"),
    (Join-Path $toolsRoot "ElysianRegion\V1\runtime\installations")
)

$active = @()
foreach ($ownershipRoot in $ownershipRoots) {
    if (Test-Path -LiteralPath $ownershipRoot) {
        $active += @(Get-ChildItem -LiteralPath $ownershipRoot `
            -Filter active-installation.json -File -Recurse)
    }
}
if ($active.Count -gt 0) {
    Write-Host "Cleaning is blocked because an Elysian bundle is currently installed." -ForegroundColor Red
    Write-Host "Open the owning tool and use its exact rollback/remove action first:"
    $active | ForEach-Object { Write-Host "  $($_.FullName)" }
    exit 2
}

# A terminated write may not have reached the ownership record yet. Keep its
# transaction journal and backups until the owning operation recovers them.
$transactionsRoot = Join-Path $toolsRoot ".elysian\runtime\transactions"
$pendingTransactions = @()
if (Test-Path -LiteralPath $transactionsRoot) {
    foreach ($journal in Get-ChildItem -LiteralPath $transactionsRoot -Filter journal.json -File -Recurse) {
        try {
            $transaction = Get-Content -LiteralPath $journal.FullName -Raw | ConvertFrom-Json
            if ($transaction.state -notin @("complete", "rolled-back")) {
                $pendingTransactions += $journal.FullName
            }
        } catch {
            # An unreadable journal may still describe files awaiting recovery.
            $pendingTransactions += $journal.FullName
        }
    }
}
if ($pendingTransactions.Count -gt 0) {
    Write-Host "Cleaning is blocked because an interrupted Elysian operation needs recovery." -ForegroundColor Red
    Write-Host "Retry the owning tool's apply/rollback operation before cleaning:"
    $pendingTransactions | ForEach-Object { Write-Host "  $_" }
    exit 2
}

if (-not $Yes) {
    Write-Host ""
    Write-Host "This removes only generated state for ElysianMergeImport, ElysianFSD,"
    Write-Host "ElysianItemForge, ElysianNpcDogma, SerenityImporter, EveOnlineImporter, and their shared Python/cache directory."
    Write-Host "EVE Online Importer bundles and their rollback files are preserved."
    Write-Host "It does not touch the configured EVE client, gameStore, market database,"
    Write-Host "ClientCodeGrabber output, or any other EveJS tool."
    if (-not $IncludeProjects) {
        $answer = Read-Host "Also delete authored .elysianfsdproj/.elysianitempack projects? [y/N]"
        $IncludeProjects = $answer -match "^(y|yes)$"
    }
    $answer = Read-Host "Clean these tools to shipping defaults now? [y/N]"
    if ($answer -notmatch "^(y|yes)$") {
        Write-Host "Cancelled. Nothing was removed."
        exit 0
    }
}

$targets = [System.Collections.Generic.List[string]]::new()
foreach ($tool in @("ElysianMergeImport", "ElysianFSD", "ElysianItemForge", "ElysianNpcDogma", "SerenityImporter", "EveOnlineImporter")) {
    $root = Join-Path $toolsRoot $tool
    foreach ($relative in @(".venv", "runtime", "build", "dist", ".pytest_cache")) {
        $targets.Add((Join-Path $root $relative))
    }
    if ($IncludeProjects) {
        $targets.Add((Join-Path $root "projects"))
    }
    if (Test-Path -LiteralPath $root) {
        Get-ChildItem -LiteralPath $root -Directory -Recurse -Force |
            Where-Object {
                $_.Name -eq "__pycache__" -or $_.Name -like "*.egg-info"
            } |
            ForEach-Object { $targets.Add($_.FullName) }
        Get-ChildItem -LiteralPath $root -File -Recurse -Force |
            Where-Object { $_.Extension -in @(".pyc", ".pyo") } |
            ForEach-Object { $targets.Add($_.FullName) }
    }
}
$targets.Add((Join-Path $toolsRoot ".elysian-suite"))
$targets.Add((Join-Path $toolsRoot ".elysian"))

$resolvedTargets = $targets |
    Sort-Object -Unique |
    Sort-Object { $_.Length } -Descending
foreach ($target in $resolvedTargets) {
    $absolute = [IO.Path]::GetFullPath($target)
    if (-not $absolute.StartsWith(
        $allowedRoot, [StringComparison]::OrdinalIgnoreCase
    )) {
        throw "Refusing to clean a path outside the EveJS tools folder: $absolute"
    }
    if (Test-Path -LiteralPath $absolute) {
        Remove-Item -LiteralPath $absolute -Recurse -Force
        Write-Host "Removed $absolute"
    }
}

Write-Host ""
Write-Host "The six Elysian tools are clean and ready to zip." -ForegroundColor Green
if (-not $IncludeProjects) {
    Write-Host "Authored project files were preserved."
}
