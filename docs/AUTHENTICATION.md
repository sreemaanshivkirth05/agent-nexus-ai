# First-party authentication

Authentication is opt-in and requires PostgreSQL with Alembic revision `0002_authentication`. Standalone and database-only health modes remain available. Local accounts use case-insensitive ASCII usernames with a length of 3–64 characters. Registration and password changes require passwords of 12–256 characters and allow long passphrases. Registration returns the same empty 204 response for a new or duplicate valid username. Login returns the same 401 for unknown, disabled, and invalid credentials.

Passwords use Argon2id with 32 MiB per worker, three passes, and one lane. Two concurrent hash jobs are allowed per gateway process. Unknown usernames use a dummy verification. The process holds no plaintext password records. The restricted runtime calls exact-match credential functions and has no direct credential-table reads.

## Tokens and browser integration

Login returns a short-lived HS256 bearer token in JSON and a separate refresh cookie. Access tokens require valid issuer, audience, subject, session ID, issue time, and expiration. The gateway checks live session state and account status on every authenticated request. Password changes revoke every session. Users can revoke a single session, log out using the current refresh cookie, or revoke all sessions with a valid access token.

The frontend implements this contract using in-memory bearer tokens, HttpOnly cookies and a single-flight refresh coordinator. Supported browsers serialize refresh across tabs using Web Locks. Tenant queries are cleared on local sign-out, expiration and failed restoration. A non-secret marker suppresses automatic restoration after sign-out when the gateway cannot confirm revocation. [Frontend setup](FRONTEND_SETUP.md)

The gateway stores SHA-256 digests of 32-byte random refresh tokens. Refresh rotates the opaque token within the original absolute session lifetime. Concurrent requests for the same user serialize in PostgreSQL, and replaying a spent token revokes that session family. A normal concurrent retry using the same refresh token can therefore require reauthentication. The future frontend should coordinate refresh as a single in-flight operation across tabs.

The cookie is host-only, `HttpOnly`, and `SameSite=Strict`. The secure default uses `__Host-nexus_refresh` with `Path=/` and no Domain attribute, so a sibling host cannot plant a Domain cookie under that name. The gateway consumes it only on auth routes. Explicit loopback HTTP mode uses `nexus_refresh_local` scoped to `/api/v1/auth`. Browser clients keep short-lived access tokens in memory and include credentials for cookie operations. Use the exact configured origin on the same site as the gateway. Registration, login, refresh, logout, password change, and logout-all require an exact trusted `Origin` and `X-Nexus-CSRF: 1`. JavaScript requests from other origins fail preflight or server-side validation. Sensitive responses use `Cache-Control: no-store`.

The gateway limits security request bodies to 16 KiB and throttles registration, login, refresh, and password changes per peer and process. It rejects forwarding headers on security routes. Run the local entry point with proxy headers disabled. Production needs TLS and an ingress design with distributed throttling, credential rotation, and session and audit retention. Email verification, recovery, MFA, and OIDC federation remain planned. [OWASP CSRF guidance](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)

## Local PowerShell verification

Start the development profile, apply the migration, and export the runtime URL as described in [Database setup](DATABASE_SETUP.md). In the gateway window:

```powershell
$env:NEXUS_DATABASE_MODE = 'postgresql'
$env:NEXUS_AUTH_ENABLED = 'true'
$env:NEXUS_AUTH_SIGNING_KEY = & .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
$env:NEXUS_CORS_ALLOWED_ORIGINS = '["http://127.0.0.1:8000"]'
$env:NEXUS_AUTH_COOKIE_SECURE = 'false'
$env:NEXUS_AUTH_DEV_INVITATIONS = 'true'
.\.venv\Scripts\python.exe -m uvicorn apps.gateway.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log --no-proxy-headers
```

In a second PowerShell window, run the following. Response bodies containing secrets are assigned to variables rather than printed.

```powershell
$nexusApi = 'http://127.0.0.1:8000/api/v1'
$nexusBrowser = @{ Origin = 'http://127.0.0.1:8000'; 'X-Nexus-CSRF' = '1' }
$nexusSuffix = [guid]::NewGuid().ToString('N')
$nexusOwner = @{ username = "owner-$nexusSuffix"; password = ([guid]::NewGuid().ToString('N')) } | ConvertTo-Json
$nexusOther = @{ username = "other-$nexusSuffix"; password = ([guid]::NewGuid().ToString('N')) } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$nexusApi/auth/register" -Headers $nexusBrowser -ContentType 'application/json' -Body $nexusOwner
Invoke-RestMethod -Method Post -Uri "$nexusApi/auth/register" -Headers $nexusBrowser -ContentType 'application/json' -Body $nexusOther
$nexusLogin = Invoke-RestMethod -Method Post -Uri "$nexusApi/auth/login" -Headers $nexusBrowser -ContentType 'application/json' -Body $nexusOwner -SessionVariable nexusOwnerHttp
$nexusOutsider = Invoke-RestMethod -Method Post -Uri "$nexusApi/auth/login" -Headers $nexusBrowser -ContentType 'application/json' -Body $nexusOther
$nexusHeaders = @{ Authorization = "Bearer $($nexusLogin.access_token)" }
$nexusMe = Invoke-RestMethod -Uri "$nexusApi/auth/me" -Headers $nexusHeaders
$nexusOrg = Invoke-RestMethod -Method Post -Uri "$nexusApi/organizations" -Headers $nexusHeaders -ContentType 'application/json' -Body (@{slug="org-$nexusSuffix"; name='Local organization'} | ConvertTo-Json)
$nexusWorkspace = Invoke-RestMethod -Method Post -Uri "$nexusApi/organizations/$($nexusOrg.id)/workspaces" -Headers $nexusHeaders -ContentType 'application/json' -Body '{"slug":"home","name":"Home workspace"}'
Invoke-RestMethod -Uri "$nexusApi/organizations/$($nexusOrg.id)/workspaces/$($nexusWorkspace.id)" -Headers $nexusHeaders
try {
    Invoke-RestMethod -Uri "$nexusApi/organizations/$($nexusOrg.id)" -Headers @{Authorization="Bearer $($nexusOutsider.access_token)"}
    throw 'Unexpected cross-tenant access'
} catch {
    if ([int]$_.Exception.Response.StatusCode -ne 404) { throw }
    'Cross-tenant access rejected with HTTP 404'
}
$nexusRotated = Invoke-RestMethod -Method Post -Uri "$nexusApi/auth/refresh" -WebSession $nexusOwnerHttp -Headers $nexusBrowser
Invoke-RestMethod -Method Post -Uri "$nexusApi/auth/logout" -WebSession $nexusOwnerHttp -Headers $nexusBrowser
```

The registration and verification commands create synthetic rows in the chosen development database. Automated tests use disposable databases. Refreshing a page in a future frontend requires obtaining a new access token from the cookie-backed refresh route. Avoid persistent browser storage for bearer and refresh credentials.
