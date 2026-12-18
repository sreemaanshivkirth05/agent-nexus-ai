param(
    [Parameter(Mandatory=$true)]
    [ValidateSet('analytics','database','document','filesystem')]
    [string] $Server,
    [ValidateRange(1024,65535)]
    [int] $Port = 8111,
    [switch] $StdioDiscovery
)

$ErrorActionPreference = 'Stop'
$nexusRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $nexusRoot
try {
    if ($StdioDiscovery) {
        & './.venv/Scripts/python.exe' -m services.mcp_runtime $Server --stdio-discovery
    } else {
        & './.venv/Scripts/python.exe' -m services.mcp_runtime $Server --port $Port
    }
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
