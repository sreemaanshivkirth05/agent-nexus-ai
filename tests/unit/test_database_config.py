from socket import socket
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from apps.gateway.dependencies import GatewayDatabase
from apps.gateway.main import create_app
from shared.config.settings import Settings
from shared.database.connection import Database


@pytest.fixture(autouse=True)
def isolate_auth_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEXUS_AUTH_ENABLED", raising=False)


def test_database_config_from_environment_and_redaction(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXUS_DATABASE_MODE", "postgresql")
    monkeypatch.setenv(
        "NEXUS_DATABASE_URL", "postgresql+asyncpg://nexus_app:synthetic@127.0.0.1:55432/nexus_dev"
    )
    monkeypatch.setenv("NEXUS_DB_POOL_SIZE", "2")
    settings = Settings(_env_file=None)
    assert settings.database_mode == "postgresql"
    assert settings.db_pool_size == 2
    assert "synthetic" not in repr(settings)
    assert "synthetic" not in settings.model_dump_json()


@pytest.mark.parametrize(
    "url",
    [
        None,
        "postgresql+asyncpg://nexus_migrator:synthetic@localhost/db",
        "postgresql+asyncpg://nexus_app:synthetic@localhost",
        "postgresql+asyncpg://nexus_app@localhost/db",
        "postgresql://nexus_app:synthetic@localhost/db",
        "postgresql+asyncpg://nexus_app:synthetic@localhost/db?options=-ctest",
        "postgresql+asyncpg://nexus_app:synthetic@localhost:65536/db",
    ],
)
def test_database_mode_rejects_invalid_or_privileged_url(
    url: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NEXUS_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError) as error:
        Settings(database_mode="postgresql", database_url=url, _env_file=None)
    assert "synthetic" not in str(error.value)


def test_pool_and_timeouts_reject_invalid_values() -> None:
    with pytest.raises(ValidationError) as error:
        Settings(
            database_mode="standalone",
            db_pool_size=0,
            db_pool_timeout_seconds=0,
            db_connect_timeout_seconds=1,
            db_readiness_timeout_seconds=-1,
            _env_file=None,
        )
    assert {entry["loc"][0] for entry in error.value.errors()} == {
        "db_pool_size",
        "db_pool_timeout_seconds",
        "db_connect_timeout_seconds",
        "db_readiness_timeout_seconds",
    }


@pytest.mark.anyio
@pytest.mark.parametrize("tenant", [None, "not-a-uuid", UUID(int=0)])
async def test_invalid_tenant_is_rejected_before_checking_out_connection(tenant) -> None:
    settings = Settings(
        database_mode="postgresql",
        database_url="postgresql+asyncpg://nexus_app:synthetic@127.0.0.1:9/nexus_test",
        _env_file=None,
    )
    database = Database(settings)
    try:
        with pytest.raises(ValueError, match="valid tenant UUID"):
            async with database.tenant_session(tenant):
                pytest.fail("Invalid tenant opened a session")
        assert database.engine.sync_engine.pool.checkedout() == 0
    finally:
        await database.close()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def test_database_unavailable_keeps_liveness_and_redacts_error(capsys) -> None:
    with socket() as reserved_port:
        reserved_port.bind(("127.0.0.1", 0))
        port = reserved_port.getsockname()[1]
        app = create_app(
            Settings(
                database_mode="postgresql",
                database_url=f"postgresql+asyncpg://nexus_app:synthetic@127.0.0.1:{port}/nexus_test",
                db_readiness_timeout_seconds=0.5,
                _env_file=None,
            )
        )
        assert app.state.database is None
        with TestClient(app) as client:
            response = client.get("/health/ready")
            assert response.status_code == 503
            assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
            assert response.headers["X-Request-ID"] == response.json()["error"]["request_id"]
            assert client.get("/health/live").status_code == 200
            assert "synthetic" not in response.text
            assert "127.0.0.1" not in response.text
        assert app.state.database is None
    assert "synthetic" not in capsys.readouterr().err


def test_standalone_ignores_database_url_and_dependency_is_unavailable() -> None:
    app = create_app(Settings(database_mode="standalone", database_url="unused", _env_file=None))

    @app.get("/test-database-dependency")
    async def test_dependency(database: GatewayDatabase) -> None:
        pytest.fail("Standalone mode supplied a database")

    with TestClient(app) as client:
        assert client.get("/health/ready").status_code == 200
        assert client.get("/test-database-dependency").status_code == 503
