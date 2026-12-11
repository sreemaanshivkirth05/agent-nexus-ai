import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine
from sqlalchemy.pool import NullPool

from shared.config.database import postgres_url


@dataclass(frozen=True)
class Cluster:
    admin: URL
    runtime: URL


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def test_cluster() -> Cluster:
    admin = os.environ.get("NEXUS_TEST_MIGRATION_DATABASE_URL")
    runtime = os.environ.get("NEXUS_TEST_DATABASE_URL")
    if admin is None and runtime is None:
        pytest.skip("Configure both PostgreSQL test URLs to run the real database suite.")
    if not admin or not runtime:
        pytest.fail("Both PostgreSQL test URLs are required.", pytrace=False)
    admin_url = postgres_url(admin, username="nexus_migrator", driver="psycopg")
    runtime_url = postgres_url(runtime, username="nexus_app", driver="asyncpg")
    if (
        admin_url.host not in {"localhost", "127.0.0.1", "::1"}
        or admin_url.database != "nexus_test"
        or (runtime_url.host, runtime_url.port, runtime_url.database)
        != (admin_url.host, admin_url.port, admin_url.database)
    ):
        pytest.fail(
            "Integration URLs must target the same loopback nexus_test cluster.", pytrace=False
        )
    return Cluster(admin_url, runtime_url)


@pytest.fixture(scope="session")
def new_database(test_cluster: Cluster) -> Callable[[], AbstractContextManager[Cluster]]:
    @contextmanager
    def create_database() -> Iterator[Cluster]:
        name = f"nexus_test_{uuid4().hex}"
        admin = create_engine(
            test_cluster.admin,
            isolation_level="AUTOCOMMIT",
            poolclass=NullPool,
            hide_parameters=True,
            connect_args={"connect_timeout": 3},
        )
        try:
            with admin.connect() as connection:
                connection.exec_driver_sql(f'CREATE DATABASE "{name}" TEMPLATE template0')
            try:
                yield Cluster(
                    test_cluster.admin.set(database=name), test_cluster.runtime.set(database=name)
                )
            finally:
                with admin.connect() as connection:
                    connection.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')
        finally:
            admin.dispose()

    return create_database


def migrations(cluster: Cluster) -> Config:
    config = Config("alembic.ini")
    config.attributes["database_url"] = cluster.admin.render_as_string(hide_password=False)
    return config


@pytest.fixture(scope="session")
def migrated(new_database) -> Iterator[Cluster]:
    with new_database() as cluster:
        command.upgrade(migrations(cluster), "head")
        yield cluster


@pytest.fixture(scope="session")
def admin_engine(migrated: Cluster) -> Iterator[Engine]:
    engine = create_engine(migrated.admin, poolclass=NullPool, hide_parameters=True)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def runtime_engine(migrated: Cluster) -> Iterator[Engine]:
    dsn = migrated.runtime.set(drivername="postgresql+psycopg")
    engine = create_engine(dsn, poolclass=NullPool, hide_parameters=True)
    try:
        yield engine
    finally:
        engine.dispose()
