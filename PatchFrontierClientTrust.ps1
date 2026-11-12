#requires -Version 7.0

[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string]$StagedRoot,
    [ValidateRange(0, 2147483647)] [int]$Build = 0,
    [switch]$Check,
    [switch]$SkipRootTrust,
    [ValidateRange(1, 65535)] [int]$XmppPort,
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'PatchFrontierClientTrust.ps1 supports Windows only.' }

$RepoRoot = [IO.Path]::GetFullPath($PSScriptRoot)
Import-Module (Join-Path $RepoRoot 'tools\frontier-client\FrontierWindows.Common.psm1') -Force
$StagedRoot = [IO.Path]::GetFullPath($StagedRoot)
$marker = Read-FrontierStageMarker -StageRoot $StagedRoot -ExpectedBuild $Build
$selectXmppPort = $PSBoundParameters.ContainsKey('XmppPort')
if ($selectXmppPort -and [int]$marker.build -ne 3693609) { throw 'XMPP port selection requires exact build 3693609.' }
$node = Get-FrontierNodePath
$python = Get-FrontierPython312Path -RepoRoot $RepoRoot
$ca = Join-Path $RepoRoot 'server\certs\xmpp-ca-cert.pem'
$caKey = Join-Path $RepoRoot 'server\certs\xmpp-ca-key.pem'
$xmppKey = Join-Path $RepoRoot 'server\certs\xmpp-dev-key.pem'
$gatewayKey = Join-Path $RepoRoot 'server\src\_secondary\express\certs\gateway-dev-key.pem'

if ($DryRun) {
    Write-Output "[evejs-frontier] Dry run: stage marker build $($marker.build) is structurally valid."
    Write-Output "[evejs-frontier] Dry run: would $(if ($Check) { 'verify' } else { 'patch transaction for' }) $StagedRoot"
    return
}

if (-not $Check -and -not $selectXmppPort) {
    $nodeDirectory = Split-Path -Parent $node
    $oldPath = $env:Path
    try {
        $env:Path = "$nodeDirectory;$oldPath"
        & (Join-Path $RepoRoot 'tools\ClientSETUP\scripts\Install-EvEJSCerts.ps1') `
            -SkipClientBundles -SkipRootStore
    }
    finally {
        $env:Path = $oldPath
    }
    foreach ($privateFile in @($caKey, $xmppKey, $gatewayKey)) {
        Set-FrontierPrivateFileAcl -Path $privateFile
    }
}

foreach ($required in @(
    $ca,
    (Join-Path $RepoRoot 'server\certs\xmpp-dev-cert.pem'),
    (Join-Path $RepoRoot 'server\src\_secondary\express\certs\gateway-dev-cert.pem')
)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required EveJS certificate is missing: $required"
    }
}

if (-not $Check -and -not $SkipRootTrust -and -not $selectXmppPort) {
    # Trust only this checkout's public CA. Other worktrees can still depend on
    # their own development roots; staging must not remove those certificates.
    $stageCa = Get-PfxCertificate -FilePath $ca
    if ((Get-FrontierTrustedCaCount -Thumbprint $stageCa.Thumbprint) -eq 0) {
        Import-Certificate -FilePath $ca -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
    }
}

function Assert-FrontierPlatformTrust {
    $exefile = Join-Path $StagedRoot 'bin64\exefile.exe'
    if (-not (Test-Path -LiteralPath $exefile -PathType Leaf)) {
        throw "Staged exefile.exe is missing: $exefile"
    }
    $signature = Get-AuthenticodeSignature -LiteralPath $exefile
    if ($signature.Status -ne [Management.Automation.SignatureStatus]::Valid) {
        throw "Staged exefile.exe Authenticode signature is not valid: $($signature.Status)"
    }
    $caCertificate = Get-PfxCertificate -FilePath $ca
    $trustedCount = Get-FrontierTrustedCaCount -Thumbprint $caCertificate.Thumbprint
    if ($trustedCount -gt 1 -or (-not $SkipRootTrust -and $trustedCount -ne 1)) {
        throw "The EveJS public CA trust count in Cert:\CurrentUser\Root is $trustedCount, not one."
    }
    return ($trustedCount -eq 1)
}

# These platform checks are deliberately completed before Python can mutate the
# stage. Python never changes exefile.exe or the CurrentUser trust store, so a
# failure here cannot leave a successful stage marker after a partial wrapper run.
$caTrustedCurrentUser = Assert-FrontierPlatformTrust

$command = if ($Check) { 'check' } elseif ($selectXmppPort) { 'xmpp-port' } else { 'patch' }
$tool = Join-Path $RepoRoot 'tools\frontier-client\frontier_windows_client.py'
$arguments = @($tool, $command, '--staged-root', $StagedRoot, '--node', $node)
if ($selectXmppPort -and -not $Check) { $arguments += @('--port', [string]$XmppPort) }
$output = & $python @arguments
if ($LASTEXITCODE -ne 0) {
    throw "Frontier client $command failed."
}
try { $report = ($output -join [Environment]::NewLine) | ConvertFrom-Json }
catch { throw "Frontier client verifier returned invalid JSON: $($_.Exception.Message)" }
if ($selectXmppPort -and [int]$report.xmppPort -ne $XmppPort) { throw 'Verified staged XMPP port does not match the requested port.' }

$report | Add-Member -NotePropertyName exefileAuthenticode -NotePropertyValue 'Valid' -Force
$report | Add-Member -NotePropertyName caTrustedCurrentUser -NotePropertyValue $caTrustedCurrentUser -Force
$report | Add-Member -NotePropertyName windowsRootTrustRequiredBeforeLaunch -NotePropertyValue (-not $caTrustedCurrentUser) -Force
$report | Add-Member -NotePropertyName trustScope -NotePropertyValue $(if ($SkipRootTrust) { 'staged-bundles' } else { 'staged-bundles-and-windows-root' }) -Force
$report | ConvertTo-Json -Depth 12 -Compress
