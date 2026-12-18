# UI feature matrix

All tenant UI actions are backed by real API operations. Frontend role checks control presentation. Gateway authentication, permission checks and PostgreSQL RLS enforce access.

| API operations | Page or control | Behavior |
| --- | --- | --- |
| `POST /auth/register`, `POST /auth/login` | Register, Sign in | Username and passphrase validation, submit feedback and fixed safe destination |
| `POST /auth/refresh`, `GET /auth/me`, `POST /auth/logout` | Protected layout, account menu | Cookie rotation, in-memory bearer, restoration and sign out |
| `GET /auth/sessions`, `DELETE /auth/sessions/{id}`, `POST /auth/logout-all`, `POST /auth/change-password` | Profile & Security | Session table, current-session tag, confirmed revocation and password changes |
| `GET/POST /organizations`, `GET/PATCH /organizations/{org}` | Organizations, switcher, Command Center, Settings | Organization onboarding, active tenant, editing per role |
| `GET /organizations/{org}/access` | Organization layout, sidebar | Active role check before showing tenant page contents |
| `GET/POST /organizations/{org}/workspaces`, `GET/PATCH /organizations/{org}/workspaces/{workspace}` | Workspaces, selection menu and details | Bounded pages, creation, details and editing; no deletion endpoint |
| `GET /organizations/{org}/members`, `PATCH/DELETE /organizations/{org}/members/{user}`, leave and transfer routes | Members and Settings | List, edit role, remove, leave, and transfer with explicit confirmations |
| `GET/POST /organizations/{org}/invitations`, `DELETE /organizations/{org}/invitations/{id}`, `POST /invitations/accept` | Invitations, Accept invitation | Bounded status table, local one-time delivery, revocation and acceptance |
| `GET /organizations/{org}/audit-events` | Audit Logs, Command Center | Leader-only paginated history, selected recent events, and expandable request IDs |
| `GET /health/live`, `GET /health/ready`, `GET /api/v1/info` | System Health and Command Center | Gateway readiness, runtime database mode and version. Readiness does not expose separate database failure diagnostics. |

Deferred capabilities include real email delivery, account recovery, email verification, audit filtering, workspace search and deletion, organization deletion, and independent database diagnostics. The Command Center shows real preview items and does not extrapolate organization totals from a page. The agent registry and execution views cover the local LangGraph worker; the MCP views cover approved first-party tools. [Roadmap](DEVELOPMENT_ROADMAP.md)

Workspace slugs must be unique within their organization. Display names follow the backend's independent validation and can repeat.
