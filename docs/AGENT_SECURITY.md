# Agent security

| Boundary | Enforcement |
| --- | --- |
| Workspace and tenant | Authenticated gateway membership lookup, explicit workspace scope, forced RLS on runs and events, and composite references that bind each workspace and event to its organization. |
| Worker | Local login with function execution privileges and no direct reads of application, identity, run or event tables. Security-definer functions use a fixed search path and a separate non-login owner. Lease checks fence stale writes. |
| API | Viewers can read authorized runs. Owner, admin and member can submit. Members can cancel their own runs and owners and admins can cancel any run in scope. Only the requester with write access can answer clarification. |
| Model and tools | Model output is untrusted and validated for schema, permitted capabilities, identifiers, acyclic dependencies and budgets. The router invokes only typed, read-only handlers. Objectives and answers grant no authority. |
| Event and frontend | Ordered event replay uses authenticated requests and the same tenant and workspace checks as run details. Query keys include the tenant and workspace. Event summaries carry only bounded observable details. |

Worker secrets are distinct from gateway, authentication and migration credentials. The Ollama adapter accepts explicit HTTP loopback addresses, rejects remote tags, bypasses proxies and disables redirects. Operate the local Ollama server under trusted local administration. A compromised worker or local model server remains a trusted-host risk. The worker sees the scoped task and workspace snapshot it claims, so run the worker under a restricted OS identity in a production deployment.

Batch 5 checkpoints reside in worker memory and have no public API. PostgreSQL holds task inputs, clarification, results and lifecycle events for tenant-scoped retrieval. General security audit events use safe structured metadata. Prompts, model reasoning, credentials and raw exceptions belong outside audit and runtime logs. Retention, deletion and production backup controls for execution artifacts remain deferred. Use synthetic fixtures in tests and captures.

See [Execution lifecycle](EXECUTION_LIFECYCLE.md) and [Technical debt](TECHNICAL_DEBT.md).
