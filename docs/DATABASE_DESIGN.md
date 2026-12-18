# Database design

PostgreSQL stores first-party identities, organizations, memberships, workspaces and audit events. Separate schemas store agent executions, guarded worker leases, the MCP registry, workspace tool approvals, invocation history and managed file metadata. Tenant transaction settings and row policies protect tenant-owned data. Narrow worker and reader functions enforce lease and scope checks alongside application authorization.

[PostgreSQL setup](DATABASE_SETUP.md) · [Agent security](AGENT_SECURITY.md) · [MCP security](MCP_SECURITY.md)
