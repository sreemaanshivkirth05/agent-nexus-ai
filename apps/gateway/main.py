from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware import Middleware

from apps.gateway import agents, mcp
from apps.gateway.errors import (
    REQUEST_ID_HEADER,
    ErrorEnvelope,
    handle_http_error,
    handle_validation_error,
)
from apps.gateway.middleware import (
    ErrorBoundaryMiddleware,
    GatewayCORSMiddleware,
    RequestTrackingMiddleware,
    SecurityRequestMiddleware,
)
from apps.gateway.security import auth, organizations, workspaces
from apps.gateway.security.guards import ApiLimiter, AuthLimiter
from apps.gateway.security.tokens import AccessTokens, Passwords
from shared.config.settings import Settings
from shared.database.connection import Database
from shared.observability.logging import create_gateway_logger

SERVICE = "gateway"
PROJECT_NAME = "Agent Nexus AI"
PROJECT_VERSION = version("agent-nexus-ai")


class HealthResponse(BaseModel):
    status: Literal["alive", "ready"]
    service: Literal["gateway"] = SERVICE


class InfoResponse(BaseModel):
    name: str = PROJECT_NAME
    version: str = PROJECT_VERSION
    api_version: Literal["v1"] = "v1"
    service: Literal["gateway"] = SERVICE
    database_mode: Literal["standalone", "postgresql"]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings.load()
    logger = create_gateway_logger(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database = Database(settings) if settings.database_mode == "postgresql" else None
        app.state.database = database
        try:
            if settings.auth_enabled:
                app.state.access_tokens = AccessTokens(settings)
                app.state.passwords = Passwords()
                await app.state.passwords.start()
                app.state.auth_limiter = AuthLimiter()
                app.state.api_limiter = ApiLimiter()
                mcp.setup(app)
            app.state.ready = True
            logger.info("gateway_started")
            yield
        finally:
            app.state.ready = False
            app.state.database = None
            if database is not None:
                await database.close()
            logger.info("gateway_stopped")

    request_id_header = {
        "description": "Server-generated UUID for request correlation",
        "schema": {"type": "string", "format": "uuid"},
    }
    response_headers = {REQUEST_ID_HEADER: request_id_header}
    app = FastAPI(
        title=f"{PROJECT_NAME} Gateway",
        version=PROJECT_VERSION,
        description="Gateway metadata, process health, and optional PostgreSQL readiness.",
        lifespan=lifespan,
        exception_handlers={
            StarletteHTTPException: handle_http_error,
            RequestValidationError: handle_validation_error,
        },
        middleware=[
            Middleware(RequestTrackingMiddleware, logger=logger),
            Middleware(
                GatewayCORSMiddleware,
                allow_origins=settings.cors_allowed_origins,
                allow_methods=["GET", "POST", "PATCH", "DELETE"]
                if settings.auth_enabled
                else ["GET"],
                allow_headers=["Authorization", "X-Nexus-CSRF"] if settings.auth_enabled else [],
                allow_credentials=settings.auth_enabled,
                expose_headers=[REQUEST_ID_HEADER],
            ),
            Middleware(SecurityRequestMiddleware),
            Middleware(ErrorBoundaryMiddleware),
        ],
        responses={
            200: {"headers": response_headers},
            500: {"model": ErrorEnvelope, "headers": response_headers},
        },
    )
    app.state.ready = False
    app.state.database = None
    app.state.settings = settings

    if settings.auth_enabled:
        app.include_router(auth.router)
        app.include_router(organizations.router)
        app.include_router(workspaces.router)
        app.include_router(agents.registry)
        app.include_router(agents.executions)
        app.include_router(mcp.router)
        app.include_router(mcp.health)

    @app.get("/health/live", tags=["Health"])
    async def liveness() -> HealthResponse:
        """Report that the gateway process can answer HTTP requests."""
        return HealthResponse(status="alive")

    @app.get(
        "/health/ready",
        tags=["Health"],
        responses={503: {"model": ErrorEnvelope, "headers": response_headers}},
    )
    async def readiness(request: Request) -> HealthResponse:
        """Report gateway startup and PostgreSQL connectivity when enabled."""
        if not request.app.state.ready:
            raise HTTPException(status_code=503)
        database = request.app.state.database
        if database is not None and not await database.is_available(
            require_auth=settings.auth_enabled
        ):
            raise HTTPException(status_code=503)
        return HealthResponse(status="ready")

    @app.get("/api/v1/info", tags=["Platform"])
    async def info() -> InfoResponse:
        """Identify the running gateway and its API version."""
        return InfoResponse(database_mode=settings.database_mode)

    return app
