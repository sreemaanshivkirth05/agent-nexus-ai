"""Add local identity, session families, tenant membership operations and security audit."""

from alembic import op

revision = "0002_authentication"
down_revision = "0001_postgres_foundation"
branch_labels = None
depends_on = None


def definer(signature: str, returns: str, body: str, *, stable: bool = False) -> None:
    volatility = "STABLE" if stable else "VOLATILE"
    op.execute(
        f"CREATE FUNCTION nexus_security.{signature} RETURNS {returns} "
        f"LANGUAGE SQL {volatility} SECURITY DEFINER SET search_path = pg_catalog, pg_temp "
        f"AS $$ {body} $$"
    )
    op.execute(f"REVOKE ALL ON FUNCTION nexus_security.{signature} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION nexus_security.{signature} TO nexus_app")
    op.execute(f"ALTER FUNCTION nexus_security.{signature} OWNER TO nexus_security_ops")


def upgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (
                SELECT FROM pg_catalog.pg_roles WHERE rolname = 'nexus_security_ops'
            ) THEN
                BEGIN
                    CREATE ROLE nexus_security_ops NOLOGIN NOINHERIT NOSUPERUSER
                        NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION;
                EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
                END;
            END IF;
            IF EXISTS (
                SELECT FROM pg_catalog.pg_roles WHERE rolname = 'nexus_security_ops'
                AND (rolcanlogin OR rolinherit OR rolsuper OR rolbypassrls OR rolcreatedb
                    OR rolcreaterole OR rolreplication)
            ) OR pg_catalog.pg_has_role('nexus_app', 'nexus_security_ops', 'MEMBER') THEN
                RAISE EXCEPTION 'Unexpected nexus_security_ops role privileges';
            END IF;
        END $$;
        CREATE SCHEMA nexus_security;
        GRANT USAGE ON SCHEMA nexus_security TO nexus_app, nexus_security_ops;
        GRANT USAGE ON SCHEMA nexus TO nexus_security_ops;

        ALTER TABLE nexus.memberships ADD COLUMN active boolean NOT NULL DEFAULT true;
        ALTER TABLE nexus.memberships DROP CONSTRAINT ck_memberships_role;
        ALTER TABLE nexus.memberships ADD CONSTRAINT ck_memberships_role
            CHECK (role IN ('owner','admin','member','viewer') AND (role <> 'owner' OR active));
        CREATE UNIQUE INDEX uq_memberships_single_owner ON nexus.memberships (organization_id)
            WHERE role = 'owner';

        CREATE TABLE nexus_security.credentials (
            user_id uuid PRIMARY KEY REFERENCES nexus.user_identities(id) ON DELETE RESTRICT,
            username varchar(64) NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9][a-z0-9_.-]{2,63}$'),
            password_hash text NOT NULL CHECK (password_hash LIKE '$argon2id$%'),
            disabled_at timestamptz
        );
        CREATE TABLE nexus_security.sessions (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES nexus_security.credentials(user_id) ON DELETE RESTRICT,
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
            revoked_at timestamptz
        );
        CREATE INDEX ix_sessions_user ON nexus_security.sessions (user_id, created_at DESC, id);
        CREATE TABLE nexus_security.refresh_tokens (
            digest bytea PRIMARY KEY CHECK (octet_length(digest) = 32),
            session_id uuid NOT NULL REFERENCES nexus_security.sessions(id) ON DELETE CASCADE,
            created_at timestamptz NOT NULL DEFAULT now(),
            used_at timestamptz
        );
        CREATE UNIQUE INDEX uq_refresh_unspent ON nexus_security.refresh_tokens (session_id)
            WHERE used_at IS NULL;
        CREATE TABLE nexus_security.invitations (
            id uuid PRIMARY KEY,
            organization_id uuid NOT NULL REFERENCES nexus.organizations(id) ON DELETE RESTRICT,
            intended_user_id uuid NOT NULL REFERENCES nexus_security.credentials(user_id),
            role varchar(16) NOT NULL CHECK (role IN ('admin','member','viewer')),
            digest bytea NOT NULL UNIQUE CHECK (octet_length(digest) = 32),
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
            accepted_at timestamptz,
            revoked_at timestamptz,
            CHECK (accepted_at IS NULL OR revoked_at IS NULL)
        );
        CREATE INDEX ix_invitations_org ON nexus_security.invitations (organization_id);
        CREATE UNIQUE INDEX uq_invitation_pending ON nexus_security.invitations
            (organization_id, intended_user_id) WHERE accepted_at IS NULL AND revoked_at IS NULL;
        CREATE TABLE nexus_security.audit_events (
            id uuid PRIMARY KEY,
            event_type varchar(64) NOT NULL,
            occurred_at timestamptz NOT NULL DEFAULT now(),
            actor_id uuid,
            organization_id uuid,
            target_id uuid,
            outcome varchar(16) NOT NULL CHECK (outcome IN ('success','denied')),
            request_id uuid NOT NULL,
            metadata jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(metadata) = 'object')
        );
        CREATE INDEX ix_audit_org_time ON nexus_security.audit_events
            (organization_id, occurred_at DESC, id DESC);

        GRANT INSERT ON nexus.user_identities TO nexus_security_ops;
        GRANT SELECT, INSERT ON nexus.organizations, nexus.memberships TO nexus_security_ops;
        GRANT SELECT, INSERT, UPDATE (password_hash) ON nexus_security.credentials
            TO nexus_security_ops;
        GRANT SELECT ON nexus_security.invitations TO nexus_security_ops;
        GRANT SELECT, INSERT, UPDATE (revoked_at) ON nexus_security.sessions TO nexus_app;
        GRANT SELECT, INSERT, UPDATE (used_at) ON nexus_security.refresh_tokens TO nexus_app;
        GRANT SELECT, INSERT, UPDATE (accepted_at, revoked_at) ON nexus_security.invitations
            TO nexus_app;
        GRANT SELECT, INSERT ON nexus_security.audit_events TO nexus_app;
        GRANT UPDATE (name, slug) ON nexus.organizations TO nexus_app;
        GRANT INSERT, UPDATE (role, active), DELETE ON nexus.memberships TO nexus_app;

        CREATE POLICY security_discovery ON nexus.organizations FOR SELECT
            TO nexus_security_ops USING (true);
        CREATE POLICY security_discovery ON nexus.memberships FOR SELECT
            TO nexus_security_ops USING (true);
        CREATE POLICY security_bootstrap ON nexus.organizations FOR INSERT
            TO nexus_security_ops WITH CHECK (true);
        CREATE POLICY security_bootstrap ON nexus.memberships FOR INSERT
            TO nexus_security_ops WITH CHECK (true);
        CREATE POLICY tenant_update ON nexus.organizations FOR UPDATE TO nexus_app
            USING (id = (SELECT nexus.require_tenant()))
            WITH CHECK (id = (SELECT nexus.require_tenant()));
        CREATE POLICY tenant_mutation ON nexus.memberships FOR ALL TO nexus_app
            USING (organization_id = (SELECT nexus.require_tenant()))
            WITH CHECK (organization_id = (SELECT nexus.require_tenant()));

        CREATE FUNCTION nexus_security.keep_owner() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
        AS $$
        BEGIN
            IF EXISTS (SELECT FROM nexus.organizations WHERE id = OLD.organization_id)
               AND NOT EXISTS (
                   SELECT FROM nexus.memberships
                   WHERE organization_id = OLD.organization_id AND role = 'owner'
               ) THEN
                RAISE EXCEPTION 'Organization must keep an owner' USING ERRCODE = '23514';
            END IF;
            RETURN NULL;
        END $$;
        REVOKE ALL ON FUNCTION nexus_security.keep_owner() FROM PUBLIC;
        CREATE CONSTRAINT TRIGGER keep_organization_owner
            AFTER UPDATE OR DELETE ON nexus.memberships DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW WHEN (OLD.role = 'owner')
            EXECUTE FUNCTION nexus_security.keep_owner();

        ALTER TABLE nexus_security.invitations ENABLE ROW LEVEL SECURITY;
        ALTER TABLE nexus_security.invitations FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant_invitations ON nexus_security.invitations TO nexus_app
            USING (organization_id = (SELECT nexus.require_tenant()))
            WITH CHECK (organization_id = (SELECT nexus.require_tenant()));
        CREATE POLICY invite_discovery ON nexus_security.invitations FOR SELECT
            TO nexus_security_ops USING (true);

        ALTER TABLE nexus_security.audit_events ENABLE ROW LEVEL SECURITY;
        ALTER TABLE nexus_security.audit_events FORCE ROW LEVEL SECURITY;
        CREATE POLICY audit_read ON nexus_security.audit_events FOR SELECT TO nexus_app
            USING (organization_id = (SELECT nexus.require_tenant()));
        CREATE POLICY audit_append ON nexus_security.audit_events FOR INSERT TO nexus_app
            WITH CHECK (CASE WHEN organization_id IS NULL THEN true
                        ELSE organization_id = (SELECT nexus.require_tenant()) END);
    """)
    definer(
        "register_local(p_id uuid, p_name text, p_hash text)",
        "void",
        """INSERT INTO nexus.user_identities(id, issuer, subject)
           VALUES (p_id, 'nexus-local', p_id::text);
           INSERT INTO nexus_security.credentials(user_id, username, password_hash)
           VALUES (p_id, p_name, p_hash);""",
    )
    definer(
        "login_record(p_name text)",
        "TABLE (user_id uuid, password_hash text, disabled boolean)",
        """SELECT c.user_id, c.password_hash, c.disabled_at IS NOT NULL
           FROM nexus_security.credentials c WHERE c.username = p_name""",
        stable=True,
    )
    definer(
        "active_username(p_id uuid)",
        "text",
        """SELECT c.username FROM nexus_security.credentials c
           WHERE c.user_id = p_id AND c.disabled_at IS NULL""",
        stable=True,
    )
    definer(
        "replace_password(p_id uuid, p_old_hash text, p_new_hash text)",
        "uuid",
        """UPDATE nexus_security.credentials SET password_hash = p_new_hash
           WHERE user_id = p_id AND password_hash = p_old_hash AND disabled_at IS NULL
           RETURNING user_id""",
    )
    definer(
        "create_organization(p_id uuid, p_owner uuid, p_membership uuid, p_slug text, p_name text)",
        "uuid",
        """WITH new_org AS (
               INSERT INTO nexus.organizations(id, slug, name)
               SELECT p_id, p_slug, p_name FROM nexus_security.credentials
               WHERE user_id = p_owner AND disabled_at IS NULL
               RETURNING id
           )
           INSERT INTO nexus.memberships(id, organization_id, user_id, role)
           SELECT p_membership, id, p_owner, 'owner' FROM new_org RETURNING organization_id""",
    )
    definer(
        "member_role(p_user uuid, p_org uuid)",
        "text",
        """SELECT m.role FROM nexus.memberships m
           JOIN nexus_security.credentials c ON c.user_id = m.user_id
           WHERE m.user_id = p_user AND m.organization_id = p_org AND m.active
             AND c.disabled_at IS NULL""",
        stable=True,
    )
    definer(
        "organizations_for(p_user uuid, p_limit integer, p_offset integer)",
        "TABLE (id uuid, slug text, name text, created_at timestamptz)",
        """SELECT o.id, o.slug::text, o.name::text, o.created_at
           FROM nexus.memberships m JOIN nexus.organizations o ON o.id = m.organization_id
           JOIN nexus_security.credentials c ON c.user_id = m.user_id
           WHERE m.user_id = p_user AND m.active AND c.disabled_at IS NULL
           ORDER BY o.created_at, o.id
           LIMIT greatest(1, least(p_limit, 100)) OFFSET greatest(0, least(p_offset, 10000))""",
        stable=True,
    )
    definer(
        "invitation_org(p_digest bytea, p_user uuid)",
        "uuid",
        """SELECT organization_id FROM nexus_security.invitations
           WHERE digest = p_digest AND intended_user_id = p_user
             AND accepted_at IS NULL AND revoked_at IS NULL AND expires_at > now()""",
        stable=True,
    )


def downgrade() -> None:
    op.execute("""
        DROP TRIGGER keep_organization_owner ON nexus.memberships;
        DROP SCHEMA nexus_security CASCADE;
        DROP POLICY tenant_mutation ON nexus.memberships;
        DROP POLICY tenant_update ON nexus.organizations;
        DROP POLICY security_bootstrap ON nexus.memberships;
        DROP POLICY security_bootstrap ON nexus.organizations;
        DROP POLICY security_discovery ON nexus.memberships;
        DROP POLICY security_discovery ON nexus.organizations;
        REVOKE ALL ON nexus.memberships FROM nexus_security_ops;
        REVOKE ALL ON nexus.organizations FROM nexus_security_ops;
        REVOKE ALL ON nexus.user_identities FROM nexus_security_ops;
        REVOKE USAGE ON SCHEMA nexus FROM nexus_security_ops;
        REVOKE UPDATE (name, slug) ON nexus.organizations FROM nexus_app;
        REVOKE INSERT, UPDATE (role, active), DELETE ON nexus.memberships FROM nexus_app;
        DROP INDEX nexus.uq_memberships_single_owner;
        ALTER TABLE nexus.memberships DROP CONSTRAINT ck_memberships_role;
        ALTER TABLE nexus.memberships ADD CONSTRAINT ck_memberships_role
            CHECK (role IN ('owner','admin','member'));
        ALTER TABLE nexus.memberships DROP COLUMN active;
    """)
