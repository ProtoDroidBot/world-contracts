$probeModule = Join-Path $PSScriptRoot 'server.mjs'
if (-not (Test-Path -LiteralPath $probeModule -PathType Leaf)) {
    throw 'The Sui gRPC probe is missing. Run npm run build:tools.'
}

$node = Get-Command node -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
if ($null -eq $node) {
    throw 'Node.js is required to validate EVEJS_SUI_RPC_URL.'
}

$probeSource = @'
const { pathToFileURL } = require('node:url');
import(pathToFileURL(process.argv[2]).href)
  .then(({ probeSuiRpcChainId }) => probeSuiRpcChainId(process.env.EVEJS_SUI_RPC_URL.trim()))
  .then(identifier => process.stdout.write(identifier))
  .catch(() => { process.exitCode = 1; });
'@
$response = @(& $node.Source -e $probeSource 'sui-chain-identifier' $probeModule 2>$null)
$identifier = [string]::Join("`n", $response).Trim()
if ($LASTEXITCODE -ne 0 -or $identifier -cnotmatch '^[0-9a-f]{8}$') {
    throw 'The Sui gRPC chain could not be checked at EVEJS_SUI_RPC_URL. Verify the fullnode and synchronized deployment.'
}
return $identifier
