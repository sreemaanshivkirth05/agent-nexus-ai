"""Create the PostgreSQL tenant foundation and vector extension."""

import sqlalchemy as sa
from alembic import op

revision = "0001_postgres_foundation"
down_revision = None
branch_labels = None
depends_on = None


def record_columns() -> tuple[sa.Column, sa.Column]:
    return (
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def organization_key() -> sa.Column:
    return sa.Column(
        "organization_id",
        sa.Uuid(),
        sa.ForeignKey("nexus.organizations.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.execute("CREATE EXTENSION vector WITH SCHEMA public")
    op.execute("CREATE SCHEMA nexus")
    op.create_table(
        "organizations",
        *record_columns(),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.UniqueConstraint("slug", name="uq_organizations_slug"),
        sa.CheckConstraint("slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="ck_organizations_slug"),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_organizations_name"),
        schema="nexus",
    )
    op.create_table(
        "user_identities",
        *record_columns(),
        sa.Column("issuer", sa.String(255), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.UniqueConstraint("issuer", "subject", name="uq_user_identities_issuer_subject"),
        sa.CheckConstraint(
            "btrim(issuer) <> '' AND btrim(subject) <> ''", name="ck_user_identities_keys"
        ),
        schema="nexus",
    )
    op.create_table(
        "memberships",
        *record_columns(),
        organization_key(),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("nexus.user_identities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(16), nullable=False),
        sa.UniqueConstraint("organization_id", "user_id", name="uq_memberships_org_user"),
        sa.CheckConstraint("role IN ('owner','admin','member')", name="ck_memberships_role"),
        schema="nexus",
    )
    op.create_index("ix_nexus_memberships_user_id", "memberships", ["user_id"], schema="nexus")
    op.create_table(
        "workspaces",
        *record_columns(),
        organization_key(),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.UniqueConstraint("organization_id", "slug", name="uq_workspaces_org_slug"),
        sa.CheckConstraint("slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="ck_workspaces_slug"),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_workspaces_name"),
        schema="nexus",
    )
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT FROM pg_roles WHERE rolname = 'nexus_app' AND rolcanlogin
                    AND NOT (rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole
                             OR rolreplication)
            ) THEN
                RAISE EXCEPTION 'Provision the restricted nexus_app login before migrating';
            END IF;
        END $$;
    """)
    op.execute("GRANT USAGE ON SCHEMA nexus TO nexus_app")
    op.execute("GRANT SELECT ON nexus.organizations, nexus.memberships TO nexus_app")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON nexus.workspaces TO nexus_app")
    op.execute("""
        CREATE FUNCTION nexus.require_tenant() RETURNS uuid
        LANGUAGE plpgsql STABLE SET search_path = pg_catalog
        AS $$
        DECLARE tenant uuid;
        BEGIN
            tenant := nullif(current_setting('nexus.tenant_id', true), '')::uuid;
            IF tenant IS NULL OR tenant = '00000000-0000-0000-0000-000000000000'::uuid THEN
                RAISE EXCEPTION 'Tenant context is required' USING ERRCODE = '22023';
            END IF;
            RETURN tenant;
        EXCEPTION WHEN invalid_text_representation THEN
            RAISE EXCEPTION 'Invalid tenant context' USING ERRCODE = '22023';
        END $$;
    """)
    op.execute("REVOKE ALL ON FUNCTION nexus.require_tenant() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION nexus.require_tenant() TO nexus_app")

    for table, tenant_key in (
        ("organizations", "id"),
        ("memberships", "organization_id"),
        ("workspaces", "organization_id"),
    ):
        tenant_match = f"{tenant_key} = (SELECT nexus.require_tenant())"
        op.execute(f"ALTER TABLE nexus.{table} ENABLE ROW LEVEL SECURITY")
        policy = "ALL" if table == "workspaces" else "SELECT"
        with_check = f" WITH CHECK ({tenant_match})" if policy == "ALL" else ""
        op.execute(
            f"CREATE POLICY tenant_access ON nexus.{table} FOR {policy} TO nexus_app "
            f"USING ({tenant_match}){with_check}"
        )
        op.execute(f"ALTER TABLE nexus.{table} FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("workspaces", schema="nexus")
    op.drop_table("memberships", schema="nexus")
    op.drop_table("user_identities", schema="nexus")
    op.drop_table("organizations", schema="nexus")
    op.execute("DROP FUNCTION nexus.require_tenant()")
    op.execute("DROP SCHEMA nexus")
    op.execute("DROP EXTENSION vector")
