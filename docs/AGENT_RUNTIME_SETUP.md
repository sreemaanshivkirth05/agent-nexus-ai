# Run Batch 5 locally

Use PowerShell from the repository root. Use the existing database passwords for an existing volume. For a fresh volume, generate and save separate local admin and application passwords as described in [Database setup](DATABASE_SETUP.md).

```powershell
.\.venv\Scripts\python.exe -m pip install --no-build-isolation -e '.[dev]'
.\.venv\Scripts\python.exe -m venv --without-pip agents/supervisor-langgraph/.venv
.\.venv\Scripts\python.exe -m pip --python agents/supervisor-langgraph/.venv install -r agents/supervisor-langgraph/requirements-test.txt
npm.cmd --prefix apps/frontend ci
```

Run the following setup with `NEXUS_DEV_DB_ADMIN_PASSWORD` and `NEXUS_DEV_DB_RUNTIME_PASSWORD` supplied locally. Keep the generated worker password in your local secret store for reuse, or rotate it while the worker is stopped. This example assumes the default port.

```powershell
$env:NEXUS_DEV_DB_PORT = '55432'
docker compose -f infrastructure/docker/compose.postgres.yml --profile db-dev up -d --wait
$nexusAdmin = [uri]::EscapeDataString($env:NEXUS_DEV_DB_ADMIN_PASSWORD)
$nexusRuntime = [uri]::EscapeDataString($env:NEXUS_DEV_DB_RUNTIME_PASSWORD)
$env:NEXUS_MIGRATION_DATABASE_URL = "postgresql+psycopg://nexus_migrator:${nexusAdmin}@127.0.0.1:55432/nexus_dev"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check
if (-not $env:NEXUS_AGENT_WORKER_PASSWORD) {
    $env:NEXUS_AGENT_WORKER_PASSWORD = & .\.venv\Scripts\python.exe -c 'import secrets; print(secrets.token_urlsafe(32))'
}
.\.venv\Scripts\python.exe scripts/set_agent_worker_password.py
$nexusWorker = [uri]::EscapeDataString($env:NEXUS_AGENT_WORKER_PASSWORD)
$env:NEXUS_DATABASE_URL = "postgresql+asyncpg://nexus_app:${nexusRuntime}@127.0.0.1:55432/nexus_dev"
$env:NEXUS_AGENT_DATABASE_URL = "postgresql://nexus_agent_worker:${nexusWorker}@127.0.0.1:55432/nexus_dev"
Remove-Item Env:NEXUS_MIGRATION_DATABASE_URL,Env:NEXUS_AGENT_WORKER_PASSWORD,Env:NEXUS_DEV_DB_ADMIN_PASSWORD,Env:NEXUS_DEV_DB_RUNTIME_PASSWORD
Remove-Variable nexusAdmin,nexusRuntime,nexusWorker
```

Launch each blocking command in its own PowerShell session, injecting only its required URL. On Windows, if using child shells from setup, remove the unrelated URL in each child before launch.

```powershell
# Gateway session, with NEXUS_DATABASE_URL
.\scripts\Start-NexusGateway.ps1 -LocalAuth

# Worker session, with NEXUS_AGENT_DATABASE_URL
$env:NEXUS_AGENT_PROVIDER = 'deterministic'
.\scripts\Start-NexusAgentWorker.ps1

# Frontend session
.\scripts\Start-NexusFrontend.ps1
```

Open http://127.0.0.1:3000. Register a local account, create an organization and workspace, then open Task Workspace. Submit a numeric summary with `2, 4, 9` and verify the total is 15. Submit another numeric task with an empty number list, then provide numbers after the clarification appears. For cancellation, create another waiting task and select Cancel execution. Reopen Execution History to verify persistence. Stop the worker to see runtime availability become stale while gateway health remains independent. Stop the local processes with Ctrl+C, then run `docker compose -f infrastructure/docker/compose.postgres.yml --profile db-dev stop postgres-dev` to preserve the data.

See [Model setup](MODEL_PROVIDER_SETUP.md) for optional local inference and [Testing strategy](TESTING_STRATEGY.md) for verification.
