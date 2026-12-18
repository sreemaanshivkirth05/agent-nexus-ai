from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from alembic import command
from conftest import Cluster, migrations
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from apps.gateway.dependencies import GatewayDatabase
from apps.gateway.main import create_app
from shared.config.settings import Settings
from shared.database.connection import Database
from shared.database.models import Membership, Organization, UserIdentity, Workspace

pytestmark = pytest.mark.postgres


@dataclass(frozen=True)
class Tenants:
    a: UUID
    b: UUID
    user: UUID
    workspace_b: UUID


@pytest.fixture
def tenants(admin_engine: Engine) -> Tenants:
    ids = Tenants(uuid4(), uuid4(), uuid4(), uuid4())
    with Session(admin_engine) as session, session.begin():
        session.add_all(
            [
                Organization(id=ids.a, slug=f"a-{ids.a.hex}", name="Tenant A"),
                Organization(id=ids.b, slug=f"b-{ids.b.hex}", name="Tenant B"),
                UserIdentity(id=ids.user, issuer="test-idp", subject=ids.user.hex),
            ]
        )
        session.flush()
        session.add_all(
            [
                Membership(organization_id=ids.a, user_id=ids.user, role="member"),
                Membership(organization_id=ids.b, user_id=ids.user, role="admin"),
                Workspace(organization_id=ids.a, slug="home", name="Tenant A workspace"),
                Workspace(
                    id=ids.workspace_b,
                    organization_id=ids.b,
                    slug="home",
                    name="Tenant B workspace",
                ),
            ]
        )
    return ids


def test_migration_round_trip(new_database) -> None:
    with new_database() as cluster:
        config = migrations(cluster)
        engine = create_engine(cluster.admin, poolclass=NullPool, hide_parameters=True)
        try:
            command.upgrade(config, "0001_postgres_foundation")
            original_org = uuid4()
            with engine.begin() as connection:
                connection.execute(text("CREATE SCHEMA unrelated"))
                connection.execute(text("CREATE TABLE unrelated.records (id integer PRIMARY KEY)"))
                connection.execute(
                    text(
                        "INSERT INTO nexus.organizations (id, slug, name) "
                        "VALUES (:id, 'existing', 'Existing Batch 2 tenant')"
                    ),
                    {"id": original_org},
                )
            command.upgrade(config, "head")
            command.check(config)
            with engine.connect() as connection:
                assert connection.scalar(text("SELECT version_num FROM alembic_version")) == (
                    "0003_agent_executions"
                )
                assert (
                    connection.scalar(text("SELECT to_regclass('nexus.workspaces')::text"))
                    == "nexus.workspaces"
                )
            command.downgrade(config, "0001_postgres_foundation")
            with engine.connect() as connection:
                assert connection.scalar(text("SELECT to_regnamespace('nexus_security')")) is None
                assert (
                    connection.scalar(
                        text("SELECT id FROM nexus.organizations WHERE slug = 'existing'")
                    )
                    == original_org
                )
            command.upgrade(config, "head")
            command.downgrade(config, "base")
            with engine.connect() as connection:
                assert connection.scalar(text("SELECT to_regnamespace('nexus')")) is None
                assert (
                    connection.scalar(text("SELECT to_regclass('unrelated.records')::text"))
                    == "unrelated.records"
                )
                assert not connection.scalar(
                    text("SELECT EXISTS (SELECT FROM pg_extension WHERE extname = 'vector')")
                )
            command.upgrade(config, "head")
            command.check(config)
        finally:
            engine.dispose()


def test_connectivity_vector_and_runtime_privileges(runtime_engine: Engine) -> None:
    with runtime_engine.connect() as connection:
        assert connection.scalar(text("SELECT current_user")) == "nexus_app"
        assert (
            connection.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
            == "0.8.7"
        )
        assert connection.scalar(text("SELECT '[1,2,3]'::vector <-> '[1,2,5]'::vector")) == 2
        assert (
            connection.execute(
                text(
                    "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolreplication "
                    "FROM pg_roles WHERE rolname = current_user"
                )
            ).one()
            == (False,) * 5
        )
        assert (
            connection.scalar(
                text(
                    "SELECT count(*) FROM pg_class WHERE "
                    "oid IN ('nexus.organizations'::regclass, 'nexus.memberships'::regclass, "
                    "'nexus.workspaces'::regclass) AND relrowsecurity AND relforcerowsecurity "
                    "AND pg_get_userbyid(relowner) <> current_user"
                )
            )
            == 3
        )
        assert not connection.scalar(
            text("SELECT has_table_privilege(current_user, 'nexus.user_identities', 'SELECT')")
        )
        assert not connection.scalar(
            text("SELECT has_table_privilege(current_user, 'nexus.workspaces', 'TRUNCATE')")
        )


@pytest.mark.parametrize(
    "constraint", ["organization", "workspace", "membership", "role", "fk", "identity", "slug"]
)
def test_foundation_integrity(admin_engine: Engine, tenants: Tenants, constraint: str) -> None:
    invalid = {
        "organization": Organization(slug=f"a-{tenants.a.hex}", name="Duplicate"),
        "workspace": Workspace(organization_id=tenants.a, slug="home", name="Duplicate"),
        "membership": Membership(organization_id=tenants.a, user_id=tenants.user, role="member"),
        "role": Membership(organization_id=tenants.a, user_id=tenants.user, role="unexpected"),
        "fk": Workspace(organization_id=uuid4(), slug="missing", name="Invalid relationship"),
        "identity": UserIdentity(issuer="test-idp", subject=tenants.user.hex),
        "slug": Workspace(organization_id=tenants.a, slug="Invalid Slug", name="Invalid slug"),
    }
    with (
        pytest.raises(IntegrityError) as failure,
        Session(admin_engine) as session,
        session.begin(),
    ):
        session.add(invalid[constraint])
        session.flush()
    expected = {"role": "23514", "slug": "23514", "fk": "23503"}
    assert failure.value.orig.sqlstate == expected.get(constraint, "23505")


def test_ownership_and_deletion(admin_engine: Engine, tenants: Tenants) -> None:
    with Session(admin_engine) as session, session.begin():
        workspace = session.query(Workspace).filter_by(organization_id=tenants.a).one()
        assert workspace.created_at.utcoffset() is not None
        session.delete(session.get(Organization, tenants.a))
        session.flush()
        assert session.query(Workspace).filter_by(organization_id=tenants.a).count() == 0
        assert session.query(Membership).filter_by(organization_id=tenants.a).count() == 0
        assert session.get(UserIdentity, tenants.user) is not None
        assert session.get(Workspace, tenants.workspace_b) is not None


def test_direct_sql_respects_tenant_scope(runtime_engine: Engine, tenants: Tenants) -> None:
    with runtime_engine.begin() as connection:
        connection.execute(
            text("SELECT set_config('nexus.tenant_id', :tenant, true)"),
            {"tenant": str(tenants.a)},
        )
        assert connection.scalars(text("SELECT id FROM nexus.organizations")).all() == [tenants.a]
        assert connection.scalars(text("SELECT organization_id FROM nexus.memberships")).all() == [
            tenants.a
        ]
        assert connection.scalars(text("SELECT organization_id FROM nexus.workspaces")).all() == [
            tenants.a
        ]
        params = {"id": tenants.workspace_b}
        assert (
            connection.execute(
                text("UPDATE nexus.workspaces SET name = 'denied' WHERE id = :id"), params
            ).rowcount
            == 0
        )
        assert (
            connection.execute(text("DELETE FROM nexus.workspaces WHERE id = :id"), params).rowcount
            == 0
        )
        created = connection.scalar(
            text(
                "INSERT INTO nexus.workspaces (id, organization_id, slug, name) "
                "VALUES (:id, :tenant, 'new', 'Allowed') RETURNING id"
            ),
            {"id": uuid4(), "tenant": tenants.a},
        )
        assert (
            connection.execute(
                text("UPDATE nexus.workspaces SET name = 'Allowed update' WHERE id = :id"),
                {"id": created},
            ).rowcount
            == 1
        )
        assert (
            connection.execute(
                text("DELETE FROM nexus.workspaces WHERE id = :id"), {"id": created}
            ).rowcount
            == 1
        )


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO nexus.workspaces (id, organization_id, slug, name)"
        " VALUES (:id, :other, 'blocked', 'Blocked')",
        "UPDATE nexus.workspaces SET organization_id = :other WHERE organization_id = :current",
    ],
)
def test_direct_sql_blocks_cross_tenant_writes(
    runtime_engine: Engine, tenants: Tenants, statement: str
) -> None:
    with pytest.raises(DBAPIError) as failure, runtime_engine.begin() as connection:
        connection.execute(
            text("SELECT set_config('nexus.tenant_id', :tenant, true)"),
            {"tenant": str(tenants.a)},
        )
        connection.execute(
            text(statement), {"id": uuid4(), "other": tenants.b, "current": tenants.a}
        )
    assert failure.value.orig.sqlstate == "42501"


@pytest.mark.parametrize("tenant", [None, "invalid", str(UUID(int=0))])
def test_direct_sql_rejects_missing_or_invalid_context(
    runtime_engine: Engine, tenants: Tenants, tenant: str | None
) -> None:
    with pytest.raises(DBAPIError) as failure, runtime_engine.begin() as connection:
        if tenant is not None:
            connection.execute(
                text("SELECT set_config('nexus.tenant_id', :tenant, true)"), {"tenant": tenant}
            )
        connection.execute(text("SELECT id FROM nexus.workspaces")).all()
    assert failure.value.orig.sqlstate == "22023"


def gateway_settings(cluster: Cluster) -> Settings:
    return Settings(
        database_mode="postgresql",
        database_url=cluster.runtime.render_as_string(hide_password=False),
        auth_enabled=False,
        db_pool_size=1,
        _env_file=None,
    )


@pytest.mark.anyio
async def test_pooled_transactions_rollback_and_clear_tenant(
    migrated: Cluster, tenants: Tenants
) -> None:
    database = Database(gateway_settings(migrated))
    try:
        assert await database.is_available()
        async with database.tenant_session(tenants.a) as session:
            pid = await session.scalar(text("SELECT pg_backend_pid()"))
            session.add(Workspace(organization_id=tenants.a, slug="saved", name="Committed"))
        with pytest.raises(RuntimeError, match="abort"):
            async with database.tenant_session(tenants.b) as session:
                assert await session.scalar(text("SELECT pg_backend_pid()")) == pid
                assert (
                    await session.scalars(text("SELECT organization_id FROM nexus.workspaces"))
                ).all() == [tenants.b]
                session.add(Workspace(organization_id=tenants.b, slug="rollback", name="Discard"))
                await session.flush()
                raise RuntimeError("abort")
        async with database.engine.connect() as connection:
            assert await connection.scalar(text("SELECT pg_backend_pid()")) == pid
            assert not await connection.scalar(
                text("SELECT current_setting('nexus.tenant_id', true)")
            )
        async with database.tenant_session(tenants.b) as session:
            assert (await session.scalars(text("SELECT slug FROM nexus.workspaces"))).all() == [
                "home"
            ]
        async with database.tenant_session(tenants.a) as session:
            assert set(await session.scalars(text("SELECT slug FROM nexus.workspaces"))) == {
                "home",
                "saved",
            }
    finally:
        await database.close()


def test_database_enabled_gateway(migrated: Cluster) -> None:
    app = create_app(gateway_settings(migrated))
    assert app.state.database is None

    @app.get("/test-database-dependency")
    async def test_dependency(database: GatewayDatabase) -> dict[str, bool]:
        return {"connected": await database.is_available()}

    with TestClient(app) as client:
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").json() == {"status": "ready", "service": "gateway"}
        assert client.get("/test-database-dependency").json() == {"connected": True}
    assert app.state.database is None
