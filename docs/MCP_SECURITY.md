# First-party MCP security

| Boundary | Enforcement |
| --- | --- |
| Transport | Bind to 127.0.0.1 and require an exact loopback Host. Reject Origin, redirects, operator URLs with credentials, external schema references and non-loopback targets. The browser has no direct MCP integration. |
| Internal identity | Distinct gateway keys per server plus a separate Analytics worker key. A 15-second credential carries audience, subject, tool, request ID and trusted scope. A worker call also carries the active execution and lease identity. Browser tokens stay at the gateway. |
| Permissions | Workspace administrators control enablement. Only member, admin and owner can invoke tools. The server rechecks workspace ownership, membership and policy with PostgreSQL. Worker calls are limited to the approved numeric tool and an active lease. Model arguments cannot provide scope. |
| Database and files | The separate reader login can execute scoped functions and has no direct access to application or identity tables. Queries use typed parameters and allowed entities. Managed files use UUID-derived storage paths, signature checks, bounded parsing and reparse-point and integrity checks. |
| Budgets and logs | Bound catalog, request and response sizes, concurrency, database statement time, tool time and document extraction. History records safe metadata and failure categories. General audit logs exclude tool arguments and document text. |

This is first-party local authentication. Full MCP OAuth, TLS, automated key rotation, production file ACLs and storage isolation, parser process isolation, retention and quotas across deployments remain follow-up work. The local storage root must be writable only by the processes responsible for ingestion and protected from untrusted local writers. Python can reject observed symlinks, junctions and hard links. Protection against a malicious local administrator racing a filesystem check requires OS-level isolation. PostgreSQL default cluster connection policies are outside the application role; use a dedicated cluster and production connection ACLs.

Treat all tool descriptions and output as data. The application resolves tools using trusted names and schemas and never treats remote annotations as authorization. SQL and filesystem tools have no generic execution surface.
