# Foundation architecture

The gateway factory supports two modes. Standalone serves metadata and health. PostgreSQL mode opens a bounded async pool and checks it in readiness. Enabling authentication additionally checks the security schema and restricted runtime grants. Local Uvicorn runs on loopback, with access logging and forwarded-header parsing disabled by the launcher. Request logs include correlation ID, status, and duration.

```mermaid
flowchart TD
    Req[HTTP request] --> Identity[Verify access token and session]
    Identity --> Role[Check active membership and role]
    Role --> Tenant[Set transaction tenant]
    Tenant --> RLS[PostgreSQL row-level policies]
    RLS --> Data[Workspace and organization records]
    Tenant --> Audit[Tenant audit events]
```

Client-provided organization IDs are lookup keys. The gateway checks membership independently, and sets the tenant only for the current transaction. Forced RLS filters tenant records against that context. The application login has narrow database privileges, and Alembic uses a separate migrator login. The scoped authentication functions are owned by a NOLOGIN role.

The two revisions are `0001_postgres_foundation` for PostgreSQL, pgvector, and the initial tenant schema, then `0002_authentication` for first-party credentials, sessions, invitations, ownership constraints, and auditing. The vector extension is enabled for future workloads. Database credentials are trusted server-side inputs and must remain private.

[Database setup](DATABASE_SETUP.md) · [Authentication](AUTHENTICATION.md) · [Authorization](AUTHORIZATION.md) · [Security test matrix](SECURITY_TEST_MATRIX.md)
