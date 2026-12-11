# Local PostgreSQL setup

Run these commands in PowerShell from the cloned repository with Docker Desktop in Linux-container mode and the existing Python 3.12 virtual environment. The image pins pgvector 0.8.7 on PostgreSQL 17 Bookworm by OCI digest. Each profile owns a separate named volume and binds to `127.0.0.1` only.

```powershell
Set-Location 'agent-nexus-ai'
docker version
docker compose version
.\.venv\Scripts\python.exe -m pip install --no-build-isolation -e '.[dev]'
$nexusCompose = 'infrastructure/docker/compose.postgres.yml'
docker compose -f $nexusCompose --profile db-dev --profile db-test config --quiet
```

## Development profile

Use separate local passwords for the two roles. For a **new** named volume, the example generates URL-safe passwords without printing them. Keep these values in your local secret store for reuse with the existing volume. Set the port before starting if 55432 is occupied. To reopen an existing volume, inject its original passwords instead of generating new ones.

```powershell
$env:NEXUS_DEV_DB_ADMIN_PASSWORD = ([guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N'))
$env:NEXUS_DEV_DB_RUNTIME_PASSWORD = ([guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N'))
$env:NEXUS_DEV_DB_PORT = '55432'
docker compose -f $nexusCompose --profile db-dev up -d --wait
docker compose -f $nexusCompose --profile db-dev ps

$nexusAdminPassword = [uri]::EscapeDataString($env:NEXUS_DEV_DB_ADMIN_PASSWORD)
$env:NEXUS_MIGRATION_DATABASE_URL = "postgresql+psycopg://nexus_migrator:${nexusAdminPassword}@127.0.0.1:$($env:NEXUS_DEV_DB_PORT)/nexus_dev"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic check
Remove-Item Env:NEXUS_MIGRATION_DATABASE_URL
Remove-Variable nexusAdminPassword

$nexusRuntimePassword = [uri]::EscapeDataString($env:NEXUS_DEV_DB_RUNTIME_PASSWORD)
$env:NEXUS_DATABASE_URL = "postgresql+asyncpg://nexus_app:${nexusRuntimePassword}@127.0.0.1:$($env:NEXUS_DEV_DB_PORT)/nexus_dev"
$env:NEXUS_DATABASE_MODE = 'postgresql'
Remove-Item -LiteralPath 'Env:NEXUS_DEV_DB_ADMIN_PASSWORD','Env:NEXUS_DEV_DB_RUNTIME_PASSWORD'
.\.venv\Scripts\python.exe -m uvicorn apps.gateway.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log --no-proxy-headers
```

In another PowerShell window, `curl.exe -i http://127.0.0.1:8000/health/live` and `curl.exe -i http://127.0.0.1:8000/health/ready` should return 200. When PostgreSQL is unreachable, liveness stays 200 and readiness returns 503. Readiness checks runtime connectivity. Apply migrations separately and verify their revision before using the database.

The first revision creates the vector extension and tenant foundation. Revision `0002_authentication` extends it in place with the first-party identity, membership, session, and audit structures. Existing duplicate owners in any tenant must be resolved before the partial unique index can be added. `alembic upgrade head` applies outstanding revisions and preserves old identities. Use the automated disposable-database round trip to verify downgrade, since removing the authentication revision removes its data. The ordinary stop command preserves the named volume. [Authentication setup](AUTHENTICATION.md)

```powershell
docker compose -f $nexusCompose --profile db-dev stop postgres-dev
```

## Disposable integration tests

Set independent passwords for a new test volume, or inject the existing test credentials. The initial test cluster database is named `nexus_test`. The fixture creates databases with generated names in that cluster and never migrates or drops `nexus_test` itself.

```powershell
$env:NEXUS_TEST_DB_ADMIN_PASSWORD = ([guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N'))
$env:NEXUS_TEST_DB_RUNTIME_PASSWORD = ([guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N'))
$env:NEXUS_TEST_DB_PORT = '55433'
docker compose -f $nexusCompose --profile db-test up -d --wait

$nexusTestAdmin = [uri]::EscapeDataString($env:NEXUS_TEST_DB_ADMIN_PASSWORD)
$nexusTestRuntime = [uri]::EscapeDataString($env:NEXUS_TEST_DB_RUNTIME_PASSWORD)
$env:NEXUS_TEST_MIGRATION_DATABASE_URL = "postgresql+psycopg://nexus_migrator:${nexusTestAdmin}@127.0.0.1:$($env:NEXUS_TEST_DB_PORT)/nexus_test"
$env:NEXUS_TEST_DATABASE_URL = "postgresql+asyncpg://nexus_app:${nexusTestRuntime}@127.0.0.1:$($env:NEXUS_TEST_DB_PORT)/nexus_test"

.\.venv\Scripts\python.exe -m pytest tests/unit
.\.venv\Scripts\python.exe -m pytest tests/integration/test_gateway.py
.\.venv\Scripts\python.exe -m pytest -m postgres
docker compose -f $nexusCompose --profile db-test stop postgres-test
```

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Docker named pipe missing | Start Docker Desktop and wait for `docker version` to show a server version. Select the Linux engine. |
| Host port already in use | Choose another loopback port through `NEXUS_DEV_DB_PORT` or `NEXUS_TEST_DB_PORT` and use the same port in its URLs. |
| PostgreSQL rejects credentials after a restart | The init script runs only on an empty volume. Keep the original credentials or use authorized local role rotation. |
| Docker reports a healthy container but gateway readiness is 503 | The Docker probe measures server acceptance. Verify the runtime URL, password, port and mode. The gateway uses a real SQL query through that login. |
| Alembic reports vector or schema already exists | Check `alembic current` and confirm the URL targets the intended dedicated instance. Investigate a partially provisioned or previously managed database before applying changes. |
| SQL reports missing tenant context | Use `Database.tenant_session()` with a validated internal tenant UUID. Ensure the caller did not commit or roll back inside the context. |
| Real PostgreSQL tests skip | Export both test URLs and run `pytest -m postgres`. |

Keep connection strings out of shell output and use `docker compose config --quiet` for validation. Docker operators can inspect container environment variables, so keep production credentials and production services outside these local profiles.
