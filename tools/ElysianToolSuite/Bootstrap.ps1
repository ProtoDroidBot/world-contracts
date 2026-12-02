param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("MergeImport", "FSD", "ItemForge", "NpcDogma", "Serenity", "EveOnline")]
    [string]$Tool,
    [string]$Client,
    [string]$Python,
    [string]$NativePython,
    [switch]$NoLaunch
)

$ErrorActionPreference = "Stop"
$suiteToolRoot = Split-Path -Parent $PSScriptRoot
$suiteRepoRoot = Split-Path -Parent $suiteToolRoot
$suiteStateRoot = Join-Path $suiteToolRoot ".elysian-suite"
$suiteVenvRoot = Join-Path $suiteStateRoot "venv"

function Test-SuitePython {
    param([string]$Executable)
    $ErrorActionPreference = "Continue"
    if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) { return $false }
    & $Executable -c "import sys,struct; raise SystemExit(0 if sys.version_info >= (3,11) and sys.version_info < (4,0) and struct.calcsize('P') == 8 else 1)" 2>$null
    return $LASTEXITCODE -eq 0
}

function Find-SuitePython {
    $ErrorActionPreference = "Continue"
    $candidates = [System.Collections.Generic.List[string]]::new()
    if ($Python) { $candidates.Add($Python) }
    if ($env:ELYSIAN_PYTHON) { $candidates.Add($env:ELYSIAN_PYTHON) }
    $candidates.Add((Join-Path $suiteVenvRoot "Scripts\python.exe"))
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) {
        foreach ($selector in @("-3.12", "-3")) {
            $resolved = & $launcher.Source $selector -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $resolved) {
                $candidates.Add(($resolved | Select-Object -First 1))
            }
        }
    }
    $command = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($command) { $candidates.Add($command.Source) }
    $localPrograms = Join-Path $env:LOCALAPPDATA "Programs\Python"
    if (Test-Path -LiteralPath $localPrograms) {
        Get-ChildItem -LiteralPath $localPrograms -Filter python.exe -Recurse -ErrorAction SilentlyContinue |
            ForEach-Object { $candidates.Add($_.FullName) }
    }
    foreach ($candidate in $candidates) {
        if (Test-SuitePython $candidate) { return (Resolve-Path -LiteralPath $candidate).Path }
    }
    return $null
}

function Ensure-SuitePython {
    if ($Python -and -not (Test-SuitePython $Python)) {
        throw "-Python must name a working 64-bit Python 3.11+ executable: $Python"
    }
    $executable = Find-SuitePython
    if ($executable) { return $executable }
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if (-not $winget) {
        throw "Install 64-bit Python 3.12, or supply -Python with its full executable path."
    }
    Write-Host "Installing 64-bit Python 3.12 for the current user..." -ForegroundColor Cyan
    & $winget.Source install --id Python.Python.3.12 --exact --scope user --architecture x64 `
        --silent --accept-package-agreements --accept-source-agreements | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "Python 3.12 installation failed (exit $LASTEXITCODE)." }
    $executable = Find-SuitePython
    if (-not $executable) { throw "Python installed but could not be found. Supply -Python with its executable path." }
    return $executable
}

function Ensure-Environment {
    param([string]$Executable)
    $venvPython = Join-Path $suiteVenvRoot "Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        Write-Host "Creating the isolated Elysian environment..." -ForegroundColor Cyan
        & $Executable -m venv $suiteVenvRoot | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "Could not create the Elysian virtual environment." }
    }
    if (-not (Test-SuitePython $venvPython)) {
        throw "The existing Elysian environment needs 64-bit Python 3.11+. Rename $suiteVenvRoot and launch again."
    }
    $inputs = @("ElysianMergeImport\pyproject.toml", "ElysianFSD\pyproject.toml", "ElysianItemForge\pyproject.toml", "ElysianNpcDogma\pyproject.toml", "SerenityImporter\pyproject.toml", "EveOnlineImporter\pyproject.toml") |
        ForEach-Object { Join-Path $suiteToolRoot $_ }
    $stampValue = ($inputs | ForEach-Object {
        $item = Get-Item -LiteralPath $_
        "$($item.FullName)|$($item.Length)|$($item.LastWriteTimeUtc.Ticks)"
    }) -join "`n"
    $stamp = Join-Path $suiteVenvRoot ".elysian-install-stamp"
    $current = if (Test-Path -LiteralPath $stamp) { [IO.File]::ReadAllText($stamp) } else { "" }
    if ($current -ne $stampValue) {
        Write-Host "Installing/updating the Elysian applications..." -ForegroundColor Cyan
        & $venvPython -m pip install --disable-pip-version-check `
            -e (Join-Path $suiteToolRoot "ElysianFSD") `
            -e (Join-Path $suiteToolRoot "ElysianItemForge") `
            -e (Join-Path $suiteToolRoot "ElysianNpcDogma") `
            -e (Join-Path $suiteToolRoot "SerenityImporter") `
            -e (Join-Path $suiteToolRoot "EveOnlineImporter") `
            -e (Join-Path $suiteToolRoot "ElysianMergeImport") | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "Elysian dependency installation failed." }
        [IO.File]::WriteAllText($stamp, $stampValue, [Text.UTF8Encoding]::new($false))
    }
    return $venvPython
}

$suitePython = Ensure-SuitePython
$venvPython = Ensure-Environment $suitePython
if ($Client) { $env:EVEJS_CLIENT_PATH = $Client }
if ($NativePython -and $Tool -notin @("EveOnline", "MergeImport")) {
    $env:ELYSIAN_NATIVE_PYTHON = $NativePython
}

if ($Tool -in @("EveOnline", "MergeImport")) {
    # Resource transfer and the merge/import chooser must be able to start
    # before a target runtime is selected. Workflows that need native FSD call
    # back through this bootstrap with their selected client.
    if ($NoLaunch) {
        Write-Host "$Tool environment is ready." -ForegroundColor Green
        exit 0
    }
    $pythonw = Join-Path $suiteVenvRoot "Scripts\pythonw.exe"
    $moduleArguments = if ($Tool -eq "MergeImport") {
        @("-m", "elysian_merge_import")
    } else {
        @("-m", "eve_online_importer")
    }
    Write-Host "Launching $Tool..." -ForegroundColor Green
    Start-Process -FilePath $pythonw -ArgumentList $moduleArguments `
        -WorkingDirectory $suiteRepoRoot -WindowStyle Hidden
    exit 0
}

# The application interpreter and CCP's native ABI may differ. Validate the
# selected client's DLL version and machine type before importing any .pyd.
Write-Host "Checking the client and its native Python runtime..." -ForegroundColor Cyan
$runtimeJson = & $venvPython -m elysian_fsd.cli runtime --json --save
if ($LASTEXITCODE -ne 0) {
    throw "Native Python preflight failed. Frontier build 3502403 needs 64-bit Python 3.12. Supply -NativePython with a matching executable."
}
$runtime = ($runtimeJson -join "`n") | ConvertFrom-Json
$env:EVEJS_CLIENT_PATH = $runtime.client
# runtime --save records this executable as an ABI-checked candidate. Do not
# force a target-only override into Serenity's source processes: an older
# source can require a different Python version from the target client.
Remove-Item Env:ELYSIAN_NATIVE_PYTHON -ErrorAction SilentlyContinue
Write-Host "Build $($runtime.build): Python $($runtime.version -join '.') / $($runtime.bits)-bit" -ForegroundColor Cyan
& $venvPython -m elysian_fsd.cli extract --if-needed
if ($LASTEXITCODE -ne 0) { throw "The selected client's native FSD extraction failed." }

if ($NoLaunch) {
    Write-Host "Bootstrap and native FSD preflight completed." -ForegroundColor Green
    exit 0
}
$pythonw = Join-Path $suiteVenvRoot "Scripts\pythonw.exe"
$moduleArguments = switch ($Tool) {
    "FSD" { @("-m", "elysian_fsd") }
    "ItemForge" { @("-m", "elysian_item_forge") }
    "NpcDogma" { @("-m", "elysian_npc_dogma") }
    "Serenity" { @("-m", "serenity_importer", "gui") }
}
Write-Host "Launching $Tool..." -ForegroundColor Green
Start-Process -FilePath $pythonw -ArgumentList $moduleArguments `
    -WorkingDirectory $suiteRepoRoot -WindowStyle Hidden
