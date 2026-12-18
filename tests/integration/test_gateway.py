import json
from uuid import UUID

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from httpx2 import Response

from apps.gateway.main import create_app
from shared.config.settings import Settings

ORIGIN = "http://localhost:3000"


def assert_error(response: Response, status: int, code: str) -> None:
    assert response.status_code == status
    error = response.json()["error"]
    assert set(error) == {"code", "message", "request_id"}
    assert error["code"] == code
    assert error["message"]
    assert error["request_id"] == response.headers["X-Request-ID"]
    assert UUID(error["request_id"]).version == 4


@pytest.fixture
def gateway_settings() -> Settings:
    return Settings(
        log_level="INFO",
        cors_allowed_origins=(ORIGIN,),
        database_mode="standalone",
        auth_enabled=False,
        _env_file=None,
    )


@pytest.fixture
def app(gateway_settings: Settings) -> FastAPI:
    return create_app(gateway_settings)


def test_health_is_scoped_to_gateway_lifespan(app: FastAPI) -> None:
    assert_error(TestClient(app).get("/health/ready"), 503, "SERVICE_UNAVAILABLE")
    with TestClient(app) as client:
        live = client.get("/health/live")
        ready = client.get("/health/ready")
        assert (live.status_code, live.json()) == (200, {"status": "alive", "service": "gateway"})
        assert (ready.status_code, ready.json()) == (200, {"status": "ready", "service": "gateway"})
    assert_error(TestClient(app).get("/health/ready"), 503, "SERVICE_UNAVAILABLE")


def test_info_and_openapi(app: FastAPI) -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/info")
        assert response.status_code == 200
        assert response.json() == {
            "name": "Agent Nexus AI",
            "version": app.version,
            "api_version": "v1",
            "service": "gateway",
            "database_mode": "standalone",
        }
        schema = client.get("/openapi.json").json()
        assert set(schema["paths"]) == {"/health/live", "/health/ready", "/api/v1/info"}
        responses = schema["paths"]["/health/ready"]["get"]["responses"]
        assert responses["200"]["headers"]["X-Request-ID"]["schema"]["format"] == "uuid"
        assert responses["503"]["content"]["application/json"]["schema"]["$ref"].endswith(
            "/ErrorEnvelope"
        )
        assert client.get("/docs").status_code == 200


def test_request_ids_are_generated_and_logged(
    gateway_settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    app = create_app(gateway_settings)
    with TestClient(app) as client:
        first = client.get(
            "/health/live?token=private-query",
            headers={
                "X-Request-ID": "private-inbound-id",
                "Authorization": "Bearer private-bearer",
                "Cookie": "session=private-cookie",
            },
        )
        second = client.get("/private-path")
    first_id = first.headers["X-Request-ID"]
    second_id = second.headers["X-Request-ID"]
    assert UUID(first_id).version == UUID(second_id).version == 4
    assert first_id != second_id
    stderr = capsys.readouterr().err
    assert "private-" not in stderr
    startup, first_log, second_log, shutdown = map(json.loads, stderr.splitlines())
    assert startup["event"] == "gateway_started"
    assert first_log["event"] == second_log["event"] == "http_request_completed"
    assert first_log["request_id"] == first_id
    assert second_log["request_id"] == second_id
    assert first_log["status_code"] == 200
    assert second_log["status_code"] == 404
    assert first_log["duration_ms"] >= 0
    assert startup["service"] == "gateway"
    assert shutdown["event"] == "gateway_stopped"


def test_http_errors_preserve_status_and_allow_header(app: FastAPI) -> None:
    with TestClient(app) as client:
        assert_error(client.get("/unknown"), 404, "NOT_FOUND")
        method_error = client.post("/health/live")
        assert_error(method_error, 405, "METHOD_NOT_ALLOWED")
        assert "GET" in method_error.headers["Allow"]


def test_error_bodies_and_logs_exclude_invalid_inputs_and_exceptions(
    gateway_settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    app = create_app(gateway_settings)

    @app.get("/validation")
    async def validation(count: int) -> int:
        return count

    @app.get("/handled-error")
    async def handled_error() -> None:
        raise HTTPException(status_code=403, detail="private-detail")

    @app.get("/unexpected-error")
    async def unexpected_error() -> None:
        raise RuntimeError("private-exception")

    with TestClient(app) as client:
        responses = (
            client.get("/validation?count=private-input"),
            client.get("/handled-error"),
            client.get("/unexpected-error", headers={"Origin": ORIGIN}),
        )
        for response, status, code in zip(
            responses,
            (422, 403, 500),
            ("VALIDATION_ERROR", "FORBIDDEN", "INTERNAL_SERVER_ERROR"),
            strict=True,
        ):
            assert_error(response, status, code)
            assert "private-" not in response.text
        assert responses[-1].headers["Access-Control-Allow-Origin"] == ORIGIN
    stderr = capsys.readouterr().err
    assert "private-" not in stderr
    failure_log = json.loads(stderr.splitlines()[-2])
    assert failure_log["request_id"] == responses[-1].headers["X-Request-ID"]
    assert failure_log["level"] == "ERROR"


def test_cors_allows_only_configured_origins_and_methods(app: FastAPI) -> None:
    with TestClient(app) as client:
        allowed = client.get("/api/v1/info", headers={"Origin": ORIGIN})
        assert allowed.headers["Access-Control-Allow-Origin"] == ORIGIN
        assert allowed.headers["Access-Control-Expose-Headers"] == "X-Request-ID"
        assert "Access-Control-Allow-Credentials" not in allowed.headers
        blocked = client.get("/api/v1/info", headers={"Origin": "https://other.example"})
        assert "Access-Control-Allow-Origin" not in blocked.headers

        preflight_headers = {"Origin": ORIGIN, "Access-Control-Request-Method": "GET"}
        options = client.options("/api/v1/info", headers=preflight_headers)
        assert options.status_code == 200
        assert options.headers["Access-Control-Allow-Origin"] == ORIGIN
        assert UUID(options.headers["X-Request-ID"]).version == 4
        for override in (
            {"Origin": "https://other.example"},
            {"Access-Control-Request-Method": "DELETE"},
        ):
            denied = client.options("/api/v1/info", headers=preflight_headers | override)
            assert_error(denied, 400, "CORS_PREFLIGHT_DENIED")
