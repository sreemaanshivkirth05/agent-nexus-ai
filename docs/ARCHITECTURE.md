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

## Browser, agent and tool runtime

The Next.js frontend uses the authenticated gateway. The gateway stores scoped execution requests in PostgreSQL. An isolated LangGraph worker claims them through lease-checked database functions, validates the plan, and writes ordered events and typed results. Browser polling shows the stored result and its verification. The worker can use deterministic verification mode or a configured local Ollama model.

The gateway discovers the four approved MCP servers over loopback. Workspace policy binds a reviewed tool schema fingerprint to authorization. The admitted tools use bounded inputs and read through a restricted MCP role. The LangGraph numeric path uses a distinct MCP identity bound to a live worker lease. Managed document identifiers remain scoped to the workspace.

[Frontend architecture](FRONTEND_ARCHITECTURE.md) ? [Agent architecture](AGENT_ARCHITECTURE.md) ? [MCP architecture](MCP_ARCHITECTURE.md)
