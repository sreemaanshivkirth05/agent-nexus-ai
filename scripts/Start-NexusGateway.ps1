param(
    [ValidateRange(1, 65535)] [int] $Port = 8000,
    [ValidateRange(1, 65535)] [int] $TrustedOriginPort = 8000,
    [switch] $LocalAuth,
    [switch] $LocalInvitations
)

$ErrorActionPreference = 'Stop'
$nexusRoot = Split-Path -Parent $PSScriptRoot
if ($LocalInvitations -and -not $LocalAuth) { throw 'Local invitations require -LocalAuth.' }
Push-Location -LiteralPath $nexusRoot
try {
    if ($LocalAuth) {
        if (-not $env:NEXUS_DATABASE_URL) { throw 'Set NEXUS_DATABASE_URL to the restricted runtime URL first.' }
        $env:NEXUS_DATABASE_MODE = 'postgresql'
        $env:NEXUS_AUTH_ENABLED = 'true'
        $env:NEXUS_AUTH_COOKIE_SECURE = 'false'
        $env:NEXUS_AUTH_DEV_INVITATIONS = if ($LocalInvitations) { 'true' } else { 'false' }
        $env:NEXUS_CORS_ALLOWED_ORIGINS = ConvertTo-Json -InputObject @("http://127.0.0.1:$TrustedOriginPort") -Compress
        if (-not $env:NEXUS_AUTH_SIGNING_KEY) {
            $env:NEXUS_AUTH_SIGNING_KEY = & './.venv/Scripts/python.exe' -c "import secrets; print(secrets.token_hex(32))"
            if ($LASTEXITCODE) { exit $LASTEXITCODE }
        }
    }
    & './.venv/Scripts/python.exe' -m uvicorn apps.gateway.main:create_app --factory --host 127.0.0.1 --port $Port --no-access-log --no-proxy-headers
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
