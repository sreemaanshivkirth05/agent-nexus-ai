# Security test matrix

Run `pytest -m 'not postgres'` for settings, token primitives, permission defaults, standalone behavior, and gateway regressions. Run `pytest -m postgres` with both real PostgreSQL test URLs from [Database setup](DATABASE_SETUP.md). The combined suite requires those URLs to exercise PostgreSQL checks.

| Boundary | Evidence |
| --- | --- |
| Credentials and login | Real registration, duplicate suppression, password hash and refresh digest verification, generic errors, account disablement, and log redaction. |
| Bearer validation | Malformed, expired, wrong issuer, wrong audience, invalid signature, wrong algorithm, and missing session claim. |
| Session state | Cookie rotation, replay and concurrent refresh, logout, other-user session denial, single session revocation, password change, and logout-all. |
| Browser security and abuse | Exact origin and custom header, anonymous denial, CORS preflight, HTTPS secure cookie, forwarded-header rejection, chunked body size checks, and login and registration throttling. |
| Tenant authorization | Cross-tenant API reads and writes, spoofed organization scope, disabled/removed membership, owner/admin/member/viewer boundaries, serialized transfer, and the final-owner database trigger. |
| Invitations | Expired, invalid, revoked, wrong identity, unauthorized invite, replay, and concurrent acceptance. |
| Workspaces and audit | Workspace CRUD without delete, duplicates, pagination, audit scoping and request IDs, secret exclusion, and write privilege inspection. |
| PostgreSQL regressions | Restricted role, scope required, fresh and pooled transactions, rollback, pgvector, and upgrade/downgrade/re-upgrade on disposable databases. |

The tests verify the current application and database boundaries. External penetration testing, browser end-to-end verification, production ingress, and distributed abuse controls remain future work.
