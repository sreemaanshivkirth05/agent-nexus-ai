from collections.abc import Mapping
from http import HTTPStatus

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response

REQUEST_ID_HEADER = "X-Request-ID"
HTTP_ERROR_HEADERS = {"allow", "retry-after", "www-authenticate"}


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


def error_response(
    request: Request,
    status_code: int,
    *,
    code: str,
    message: str,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "request_id": request.state.request_id}},
        status_code=status_code,
        headers=headers,
    )


async def handle_http_error(request: Request, exc: HTTPException) -> Response:
    headers = {
        name: value
        for name, value in (exc.headers or {}).items()
        if name.lower() in HTTP_ERROR_HEADERS
    }
    if exc.status_code < 200 or exc.status_code in (204, 205, 304):
        return Response(status_code=exc.status_code, headers=headers)
    try:
        status = HTTPStatus(exc.status_code)
    except ValueError:
        return error_response(
            request, exc.status_code, code="HTTP_ERROR", message="HTTP error.", headers=headers
        )
    return error_response(
        request, status.value, code=status.name, message=status.phrase, headers=headers
    )


async def handle_validation_error(request: Request, _exc: RequestValidationError) -> JSONResponse:
    return error_response(
        request, 422, code="VALIDATION_ERROR", message="Request validation failed."
    )
