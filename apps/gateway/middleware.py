import logging
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from apps.gateway.errors import REQUEST_ID_HEADER, error_response

SECURITY_PATHS = (
    "/api/v1/auth",
    "/api/v1/organizations",
    "/api/v1/invitations",
    "/api/v1/mcp-health",
)
MAX_API_BODY = 16 * 1024


class RequestTrackingMiddleware:
    def __init__(self, app: ASGIApp, logger: logging.Logger) -> None:
        self.app = app
        self.logger = logger

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        started_at = perf_counter()
        status_code = None
        completed = False

        async def send_tracked(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = request_id
                if scope["path"].startswith(SECURITY_PATHS):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        try:
            await self.app(scope, receive, send_tracked)
            completed = True
        finally:
            level = (
                logging.INFO
                if completed and status_code is not None and status_code < 500
                else (logging.ERROR)
            )
            self.logger.log(
                level,
                "http_request_completed" if completed else "http_request_aborted",
                extra={
                    "request_id": request_id,
                    "status_code": status_code,
                    "duration_ms": round((perf_counter() - started_at) * 1000, 3),
                },
            )


class GatewayCORSMiddleware(CORSMiddleware):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] == "OPTIONS":
            headers = Headers(scope=scope)
            if "origin" in headers and "access-control-request-method" in headers:
                response = self.preflight_response(headers)
                if response.status_code == 400:
                    response = error_response(
                        Request(scope),
                        400,
                        code="CORS_PREFLIGHT_DENIED",
                        message="Cross-origin preflight denied.",
                        headers={
                            name: value
                            for name, value in response.headers.items()
                            if name not in {"content-type", "content-length"}
                        },
                    )
                await response(scope, receive, send)
                return
        await super().__call__(scope, receive, send)


class ErrorBoundaryMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_once(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_once)
        except Exception:
            if response_started:
                # A streaming response cannot be replaced once headers have been sent.
                raise RuntimeError("Gateway response interrupted.") from None
            response = error_response(
                Request(scope),
                500,
                code="INTERNAL_SERVER_ERROR",
                message="Internal server error.",
            )
            await response(scope, receive, send)


class SecurityRequestMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(SECURITY_PATHS):
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        headers = Headers(scope=scope)
        if "forwarded" in headers or any(key.startswith("x-forwarded-") for key in headers):
            response = error_response(
                request, 400, code="BAD_REQUEST", message="Forwarding headers are disabled."
            )
            await response(scope, receive, send)
            return

        if scope["method"] not in {"POST", "PATCH", "DELETE", "PUT"}:
            await self.app(scope, receive, send)
            return

        if scope["method"] == "POST" and scope["path"].endswith("/mcp/documents"):
            await self.app(scope, receive, send)
            return

        body = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            data = event.get("body", b"")
            if len(body) + len(data) > MAX_API_BODY:
                response = error_response(
                    request, 413, code="CONTENT_TOO_LARGE", message="Request body is too large."
                )
                await response(scope, receive, send)
                return
            body.extend(data)
            if not event.get("more_body"):
                break

        pending: bytes | None = bytes(body)
        del body

        async def receive_bounded() -> Message:
            nonlocal pending
            if pending is not None:
                message: Message = {"type": "http.request", "body": pending, "more_body": False}
                pending = None
                return message
            return await receive()

        await self.app(scope, receive_bounded, send)
