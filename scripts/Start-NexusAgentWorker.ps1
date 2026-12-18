param([switch] $Once)

$ErrorActionPreference = 'Stop'
$nexusRoot = Split-Path -Parent $PSScriptRoot
$nexusWorker = Join-Path $nexusRoot 'agents/supervisor-langgraph'
$nexusPython = Join-Path $nexusWorker '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $nexusPython)) { throw 'Install the isolated agent environment first.' }
if (-not $env:NEXUS_AGENT_DATABASE_URL) { throw 'Set the restricted worker database URL.' }
$nexusOldPath = $env:PYTHONPATH
$env:PYTHONPATH = "$nexusRoot;$nexusWorker"
try {
    if ($Once) { & $nexusPython -m supervisor --once }
    else { & $nexusPython -m supervisor }
    exit $LASTEXITCODE
}
finally {
    $env:PYTHONPATH = $nexusOldPath
}
