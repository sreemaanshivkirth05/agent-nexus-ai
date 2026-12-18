param(
    [ValidateRange(1, 65535)] [int] $Port = 3000,
    [ValidateRange(1, 65535)] [int] $GatewayPort = 8000,
    [switch] $Production
)

$ErrorActionPreference = 'Stop'
$nexusFrontend = Join-Path (Split-Path -Parent $PSScriptRoot) 'apps/frontend'
$env:NEXT_PUBLIC_API_BASE_URL = "http://127.0.0.1:$GatewayPort"
Push-Location -LiteralPath $nexusFrontend
try {
    $nexusCommand = if ($Production) { 'start' } else { 'dev' }
    & npm.cmd run $nexusCommand -- --port $Port
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
