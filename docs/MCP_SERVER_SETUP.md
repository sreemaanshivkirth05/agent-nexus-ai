# Run Batch 6 on Windows

Run from the cloned repository root. Use the existing credentials for an existing Compose volume. [Database setup](DATABASE_SETUP.md) covers fresh passwords and local database profiles. Keep credential values in your local secret store and inject them into the PowerShell sessions that require them. Create the gateway and isolated worker environments first using the [agent setup](AGENT_RUNTIME_SETUP.md).

```powershell
.\.venv\Scripts\python.exe -m pip install --no-build-isolation -e '.[dev]'
.\.venv\Scripts\python.exe -m pip --python agents/supervisor-langgraph/.venv install -r agents/supervisor-langgraph/requirements-test.txt
npm.cmd --prefix apps/frontend ci
docker compose -f infrastructure/docker/compose.postgres.yml --profile db-dev up -d --wait
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe scripts/set_agent_worker_password.py
.\.venv\Scripts\python.exe scripts/set_mcp_reader_password.py
```

Before migration or provisioning, inject the migration URL, worker password, and a dedicated MCP reader password. The credential provisioning scripts target local PostgreSQL. For a new reader password, use `$env:NEXUS_MCP_READER_PASSWORD = & .\.venv\Scripts\python.exe -c 'import secrets; print(secrets.token_urlsafe(32))'` and store the generated value securely. Generate each server key independently with the same generator. In runtime shells, remove migration and provisioning values and retain only the connection and signing credentials required by that service. Connection formats appear in [.env.example](../.env.example).

| Shell | Required settings |
| --- | --- |
| Gateway | Gateway database URL and the configured approved server URL/key pairs. Set a managed storage root for uploads if using a custom directory. |
| LangGraph worker | Worker database URL, Analytics URL and distinct Analytics worker key. Set the selected model provider. |
| Each MCP server | MCP reader database URL and that server's gateway key. Analytics also receives the distinct worker key when serving agent calls. Document and Filesystem share the gateway's managed storage root. |
| Frontend | Gateway origin from the launch script. |

The default development pairing is 8111 Analytics, 8112 Database, 8113 Document, and 8114 Filesystem. A server's URL has format `http://127.0.0.1:8111/mcp`. Supply URLs and keys as process environment variables, using other unused loopback ports if needed. Run one command per PowerShell tab.

```powershell
.\scripts\Start-NexusMcp.ps1 -Server analytics -Port 8111
.\scripts\Start-NexusMcp.ps1 -Server database -Port 8112
.\scripts\Start-NexusMcp.ps1 -Server document -Port 8113
.\scripts\Start-NexusMcp.ps1 -Server filesystem -Port 8114
.\scripts\Start-NexusGateway.ps1 -LocalAuth
$env:NEXUS_AGENT_PROVIDER = 'deterministic'
.\scripts\Start-NexusAgentWorker.ps1
.\scripts\Start-NexusFrontend.ps1
```

Open a workspace's MCP Marketplace. Discover a running service and enable the desired tool in Tool Registry. For numeric LangGraph tasks, enable `calculate_numeric_summary` and start the Analytics server and worker. [Optional Ollama setup](MODEL_PROVIDER_SETUP.md) uses an installed local model. Stdio is available for development catalog discovery of the approved analytics child using `Start-NexusMcp.ps1 -Server analytics -StdioDiscovery` as the entry point. The real service uses Streamable HTTP.

Stop each foreground process with Ctrl+C. Keep existing Compose volumes by running `docker compose -f infrastructure/docker/compose.postgres.yml --profile db-dev stop postgres-dev`.
