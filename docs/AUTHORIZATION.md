# Tenant authorization

The gateway verifies the bearer signature and queries the session and account status. The organization ID in a route is an untrusted lookup key. A dedicated PostgreSQL function checks active membership for the authenticated principal and target organization. Once the centralized permission check passes, the gateway sets `nexus.tenant_id` for the same transaction. PostgreSQL RLS still filters the SQL. Unknown and inaccessible organizations return the same 404. A known member without permission receives 403.

| Permission | Owner | Admin | Member | Viewer |
| --- | --- | --- | --- | --- |
| View organization and workspaces | Yes | Yes | Yes | Yes |
| Edit organization | Yes | Yes | — | — |
| List members | Yes | Yes | — | — |
| Invite, revoke invitations, remove members, and assign roles | Non-owners | Members and viewers only | — | — |
| Create and update workspaces | Yes | Yes | Yes | — |
| View tenant audit history | Yes | Yes | — | — |
| Transfer ownership | Yes | — | — | — |
| Leave the organization | After transfer | Yes | Yes | Yes |

Creating an organization and its first owner are atomic. Ownership transfer moves the former owner to admin and promotes an active member within the same transaction. A partial unique index holds ownership to one row, and a deferred trigger prevents removing the final owner. Shared and exclusive transaction-scoped locks serialize membership authorization against gateway mutations. A disabled or removed member loses access on the next membership check. Batch 3 exposes no organization or workspace deletion route.

## Invitations

An owner or qualifying admin invites an existing account by its user UUID, obtained by that account from `/auth/me`. An invitation binds the exact authenticated account, target organization, initial role, and a 24-hour expiry. Acceptance locks the organization and rechecks the bound principal, validity, and token state before consuming the invitation and creating the membership together. Reissuing a pending invitation revokes its previous token when the actor can manage the original role. PostgreSQL allows only one pending row for a recipient and organization. Invitation tokens are random, stored only by digest, and never written to audit metadata.

The opt-in loopback transport returns the raw invitation once to the authorized inviter for manual transfer. It provides no email delivery and verifies account control through first-party authentication. It makes no claim about email ownership. Invitation issuance returns 503 when the local transport is disabled.

## Database trust

Membership discovery, initial tenant creation, credential lookup and updates, and invitation lookup use narrow functions owned by `nexus_security_ops`. This is a NOLOGIN role without superuser, inheritance, or bypass privileges. Functions fully qualify their relations, set `search_path` to `pg_catalog, pg_temp`, and revoke PUBLIC execution. The normal login cannot become the function owner and has no direct user-identity or credential-table reads. The owner role has narrow RLS policies for its fixed membership-discovery and bootstrap queries.

The database credentials remain trusted. Someone with arbitrary SQL on the runtime account can call granted functions or set the tenant GUC. The boundary is verified request credentials and membership in the gateway, plus RLS for ordinary scoped SQL. Keep database credentials out of clients and keep SQL parameterized. Audit rows are append-only for the application role and can still be altered by a sufficiently privileged database operator.

The frontend uses the current-account access endpoint to resolve role affordances before rendering a protected organization page. Sidebar visibility and edit controls reflect the same matrix. The invitation list is manager-scoped and never includes the token or digest. The UI still treats authorization failures as authoritative after permission changes or a membership removal. [UI feature matrix](UI_FEATURE_MATRIX.md)
