# Frontend architecture

The local application lives in `apps/frontend`. Next.js App Router supplies route entry points, layouts, metadata and 404 handling. Authenticated views load their data on the client after credential restoration. Static route responses contain the shell and loading states, with account and tenant payloads fetched only after the gateway validates the signed bearer. The gateway remains the enforcement boundary.

| Directory | Responsibility |
| --- | --- |
| `src/app` | App Router entry points, global theme tokens and metadata |
| `src/components/ui` | Source-owned shadcn-style primitives, Radix dialogs, buttons, fields, feedback, tables and tabs |
| `src/components/shell` | Sidebar, organization and workspace selectors, breadcrumbs, page headers and protected layout |
| `src/features/auth` | Registration, login, account and session controls |
| `src/features/organizations` | Command Center, workspaces, members, invitations, settings, audit and health |
| `src/lib` | Generated API types, response validation, fetch boundary, in-memory session coordinator and permission helpers |
| `tests` | Vitest component tests and real gateway Playwright flows |

The browser calls the configured loopback gateway directly. Explicit Batch 3 CORS and Origin checks already support a same-site browser on separate ports. Direct requests keep the existing cookie and CSRF strategy and avoid a general-purpose proxy. The browser adds `X-Nexus-CSRF: 1` and includes cookies only for browser auth operations. Authenticated resource requests carry a bearer and omit cookies.

The client validates decoded responses against schemas typed from exported FastAPI OpenAPI declarations. Unexpected responses and failures show fixed messages and a validated, copyable request identifier when available. The transport aborts on query cancellation, applies an eight-second deadline, and rejects redirects. Reads can recover once after a stale bearer. Mutations are never replayed.

Tenants are addressed by validated URL path UUIDs. Every organization-scoped query key begins with `["tenant", organizationId]`. Navigation retires older tenant queries and uses no prior-tenant placeholder data. Account changes and session loss clear client caches. Organization pages check the current membership before mounting protected sections. A denied role or membership never causes a broader lookup.

Only theme and a non-secret session-change marker use browser storage. The refresh cookie remains HttpOnly and access tokens remain in memory. One shared refresh promise deduplicates a tab's refreshes, and browser Web Locks serialize cookie mutations across supported tabs. Without Web Locks, coordination is limited to a single tab. See [authentication](AUTHENTICATION.md), [API contracts](API_CONTRACTS.md), and [frontend testing](FRONTEND_TESTING.md).
