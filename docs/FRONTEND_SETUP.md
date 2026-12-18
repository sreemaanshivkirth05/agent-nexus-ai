# Local frontend setup

Use the supported Node.js 24 or 26. Release verification used Node.js 26.15.0 and npm 11.21.3. Dependencies are pinned by the frontend manifest and npm lockfile. Keep the existing Python virtual environment.

```powershell
npm.cmd --prefix apps/frontend ci
.\.venv\Scripts\python.exe scripts/export_frontend_openapi.py
npm.cmd --prefix apps/frontend run generate:api
```

Start PostgreSQL and apply Alembic using the migration login and procedure in [Database setup](DATABASE_SETUP.md). In the gateway shell, set `NEXUS_DATABASE_URL` to the restricted runtime URL for that database. Keep the migration URL out of the gateway environment.

```powershell
.\scripts\Start-NexusGateway.ps1 -Port 8000 -FrontendPort 3000 -LocalAuth -LocalInvitations
```

In a second PowerShell window:

```powershell
.\scripts\Start-NexusFrontend.ps1 -Port 3000 -GatewayPort 8000
```

Open `http://127.0.0.1:3000`. Use the same hostname in the browser and the gateway URL so the development refresh cookie stays same-site. Local launchers set the exact allowed frontend origin, disable gateway raw access and proxy headers, and bind both processes to loopback. The gateway launcher generates a signing key into its process environment if one was not supplied. Preserve a key across development restarts only through a local secret mechanism. The frontend environment example contains just the public gateway address.

For a local production build, use the same public gateway address at build and run time.

```powershell
$env:NEXT_PUBLIC_API_BASE_URL = 'http://127.0.0.1:8000'
npm.cmd --prefix apps/frontend run build
.\scripts\Start-NexusFrontend.ps1 -Production -Port 3000 -GatewayPort 8000
```

The production launcher runs the local build over loopback. A deployed environment needs HTTPS on both browser-facing origins, secure cookies, a stable signing key, and an explicit origin allowlist. Build with the deployed public API URL and keep secrets on the gateway. Production responses send a CSP restricting connection targets and frame ancestors. Inline scripts and styles are allowed for the current Next.js rendering path. Nonce-based hardening remains open.

Use Ctrl+C to stop the two launchers. Use `docker compose` with the same project name and profiles to stop only the databases you started. Keep existing named volumes unless they were created specifically as disposable verification infrastructure.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Browser cannot reach gateway | Verify the configured gateway URL, loopback port, browser hostname, and exact allowed origin. |
| Login succeeds but reload cannot restore it | Check development HTTP cookie mode, same-site hostnames, and blocked browser cookies. |
| Readiness returns unavailable | Confirm PostgreSQL is running and that Alembic reached `0004_mcp_foundation`. |
| Invitations are unavailable | Enable local invitation delivery explicitly with `-LocalInvitations`. |
| Tooling complains about API types | Export the schema again and run the generator. Keep the generated declaration current. |
