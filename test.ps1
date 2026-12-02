## EFIA + EFIA LOCALNET SUI + SERVER ##

# Stage 1
$gameRoot = $base.Path\3767371custom
$efiaRepoName = 'EFindustryautomate_demo1'
$efiaRoot = $base.Path\$efiaRepoName

Set-Location $gameRoot

$env:EVEJS_SUI_RPC_URL = 'http://127.0.0.1:9000'
$env:FRONTIER_SUI_LOCALNET_RPC = $env:EVEJS_SUI_RPC_URL

Set-Location $efiaRoot
$chainId = node --input-type=module -e @'
import { setTimeout as wait } from 'node:timers/promises';
import { readSuiLocalnetIdentity } from './server/sui-localnet.mjs';

for (let attempt = 1; ; attempt++) {
  try {
    const { chainID } = await readSuiLocalnetIdentity(process.env.FRONTIER_SUI_LOCALNET_RPC);
    console.log(chainID);
    break;
  } catch (error) {
    if (attempt === 20) throw error;
    await wait(2000);
  }
}
'@
if ($LASTEXITCODE -ne 0 -or $chainId -cnotmatch '^[1-9A-HJ-NP-Za-km-z]{32,44}$') {
    throw "Could not read the full Base58 chain ID from $env:FRONTIER_SUI_LOCALNET_RPC."
}

$env:FRONTIER_SUI_LOCALNET_CHAIN_ID = $chainId
Write-Host "Full Base58 chain ID: $chainId"

# Stage 2 #

Set-Location $gameRoot

if ([string]::IsNullOrWhiteSpace($env:EVEJS_WEB_GATEWAY_TOKEN)) {
    $env:EVEJS_WEB_GATEWAY_TOKEN = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
}

$gatewayUrl = 'http://127.0.0.1:26102/_evejs-web/v1'
$headers = @{ 'x-evejs-web-token' = $env:EVEJS_WEB_GATEWAY_TOKEN }
if (-not (Get-NetTCPConnection -LocalPort 26102 -State Listen -ErrorAction SilentlyContinue)) {
    .\StartFrontierServer.ps1 -Build 3767371 -Background
}

$gatewayHealth = $null
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    try {
        $gatewayHealth = Invoke-RestMethod -Uri "$gatewayUrl/health" -Headers $headers -TimeoutSec 2 -ErrorAction Stop
    } catch {
        if ($_.Exception -is [Microsoft.PowerShell.Commands.HttpResponseException] -and [int]$_.Exception.Response.StatusCode -eq 401) {
            throw 'The running gateway refused this token. Use the token it was started with or stop it with StopFrontier.ps1 -Build 3767371 and rerun Stage 2.'
        }
    }
    if ($gatewayHealth) {
        if ($gatewayHealth.source -ne 'evejs-web-gateway' -or $gatewayHealth.apiVersion -ne 1) {
            throw 'Port 26102 is serving an unexpected gateway.'
        }
        if ($gatewayHealth.runtime.characterEvents.dependencies.gatewayToken -ne $true) {
            throw 'The running gateway has no operator token. Stop it with StopFrontier.ps1 -Build 3767371 and rerun Stage 2 in this window.'
        }
        if ($gatewayHealth.runtime.ready -eq $true) { break }
    }
    Start-Sleep -Seconds 1
}
if ($gatewayHealth.runtime.ready -ne $true) { throw 'The gateway did not become ready on port 26102.' }

$gatewayStatus = Invoke-RestMethod -Uri "$gatewayUrl/status" -Headers $headers -TimeoutSec 2 -ErrorAction Stop
if ($gatewayStatus.clientBuild -ne 3767371 -or $gatewayStatus.clientBuildProfile -ne 'frontier-3767371') {
    throw 'The gateway did not report the frontier-3767371 runtime.'
}
$industry = $gatewayStatus.capabilities.industry
$assemblies = $gatewayStatus.capabilities.smartAssemblies
if ($industry.version -ne 1 -or $industry.operations -notcontains 'industry_discover' -or $industry.operations -notcontains 'industry' -or
    $assemblies.version -ne 1 -or $assemblies.operations -notcontains 'assemblies' -or $assemblies.operations -notcontains 'assembly') {
    throw 'The running gateway does not advertise both read capabilities. Stop the 3767371 server and rerun Stage 2 with the updated checkout.'
}
$gatewayStatus | Select-Object clientBuild, clientBuildProfile
Write-Host 'Industry and Smart Assembly reads are ready.'

# Stage 3 #

# Continue in the same PowerShell window so EFIA inherits the shared token.
Set-Location $efiaRoot

$env:FRONTIER_LOCAL_ACCOUNT = (Read-Host 'Existing local game account name').Trim()
if (-not $env:FRONTIER_LOCAL_ACCOUNT) { throw 'Enter the local game account that owns your pilot.' }

$vaultId = (Read-Host 'EVE Vault extension ID from Edge').Trim()
if ($vaultId -cnotmatch '^[a-p]{32}$') { throw 'Enter the 32-character extension ID from Edge.' }

$env:FRONTIER_EVE_VAULT_EXTENSION_ORIGIN = "chrome-extension://$vaultId"
$env:FRONTIER_GAME_SERVER = 'http://127.0.0.1:26102'
$env:PORT = '4173'

npm start

Set-Location $gameRoot