"""Internal first-party authorization bound to one server and tool."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

import jwt
from pydantic import AwareDatetime

from shared.mcp.contracts import Contract, Scope, ServerID, ToolName


class Access(Contract):
    subject: Literal["gateway", "langgraph"]
    scope: Scope | None = None
    tool: ToolName | None = None
    lease: UUID | None = None
    invocation: UUID
    expires: AwareDatetime


def issue(
    server: ServerID,
    key: str,
    subject: Literal["gateway", "langgraph"],
    scope: Scope | None = None,
    tool: str | None = None,
    lease: UUID | None = None,
    invocation: UUID | None = None,
) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "iss": "urn:nexus:mcp-host",
            "aud": f"urn:nexus:mcp:{server.value}",
            "sub": subject,
            "iat": now,
            "nbf": now,
            "exp": now + timedelta(seconds=15),
            "jti": str(invocation or uuid4()),
            "scope": scope.model_dump(mode="json") if scope else None,
            "tool": tool,
            "lease": str(lease) if lease else None,
        },
        key,
        algorithm="HS256",
    )


def verify(server: ServerID, key: str, token: str, *, worker_key: str | None = None) -> Access:
    if len(token) > 2048:
        raise ValueError("Invalid internal authorization.")
    subject = jwt.decode(token, options={"verify_signature": False}).get("sub")
    selected = key if subject == "gateway" else worker_key if subject == "langgraph" else None
    if not selected or (subject == "langgraph" and selected == key):
        raise ValueError("Invalid service identity.")
    claims = jwt.decode(
        token,
        selected,
        algorithms=["HS256"],
        audience=f"urn:nexus:mcp:{server.value}",
        issuer="urn:nexus:mcp-host",
        options={"require": ["exp", "iat", "nbf", "aud", "sub", "jti", "iss"]},
    )
    if claims["exp"] - claims["iat"] != 15:
        raise ValueError("Invalid internal authorization.")
    access = Access(
        subject=claims["sub"],
        scope=claims.get("scope"),
        tool=claims.get("tool"),
        lease=claims.get("lease"),
        invocation=claims["jti"],
        expires=datetime.fromtimestamp(claims["exp"], UTC),
    )
    has_execution = bool(access.scope and access.scope.execution_id)
    if (
        bool(access.scope) != bool(access.tool)
        or (access.subject == "langgraph") != has_execution
        or has_execution != bool(access.lease)
    ):
        raise ValueError("Invalid internal authorization.")
    return access
