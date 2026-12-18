# Frontend testing

Run static and component checks from the repository root.

```powershell
npm.cmd --prefix apps/frontend run typecheck
npm.cmd --prefix apps/frontend run lint
npm.cmd --prefix apps/frontend run format:check
npm.cmd --prefix apps/frontend run test
npm.cmd --prefix apps/frontend audit
```

For Playwright, start a dedicated Compose project with a new database, migrate it, and point the local gateway at that project's restricted URL. Avoid running the browser suite against a database that contains user data. Playwright creates synthetic accounts, invitations, sessions, organizations and workspaces through the live gateway. Tests use an isolated deployment and one browser worker because registration is rate-limited. Restart the verification gateway or allow the limiter window to pass before repeating the full suite.

For example, if the disposable frontend and gateway listen at 3104 and 8104:

```powershell
$env:NEXUS_E2E_FRONTEND_URL = 'http://127.0.0.1:3104'
$env:NEXUS_E2E_GATEWAY_URL = 'http://127.0.0.1:8104'
Push-Location apps/frontend
npm.cmd exec -- playwright install chromium
npm.cmd run test:e2e
Pop-Location
```

The browser suite covers account creation and restoration, workspace edits, organization switches, invitations and roles, audit, password changes, session revocation, logout, age-triggered refresh, and real network unavailability. The gateway independently verifies expired credentials and authorization with PostgreSQL in its Python suite. The browser responsive scenario checks desktop, laptop, tablet, and mobile widths and runs an axe ruleset. Traces and automatic screenshots are disabled because auth forms may contain sensitive values.

Set `NEXUS_CAPTURE_SCREENSHOTS=1` to save selected real authenticated screens under `docs/screenshots/batch-4`. The capture steps avoid invitation tokens, credentials, and auth forms.
