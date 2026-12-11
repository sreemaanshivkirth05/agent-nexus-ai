import math
from collections import Counter
from time import monotonic
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from apps.gateway.dependencies import GatewayDatabase
from apps.gateway.security.store import row
from apps.gateway.security.tokens import AccessTokens, auth_error
from shared.config.settings import Settings

bearer = HTTPBearer(auto_error=False)


class Principal(BaseModel):
    user_id: UUID
    session_id: UUID
    username: str


def browser_guard(request: Request) -> None:
    settings: Settings = request.app.state.settings
    origins = request.headers.getlist("origin")
    if (
        len(origins) != 1
        or origins[0] not in settings.cors_allowed_origins
        or request.headers.getlist("x-nexus-csrf") != ["1"]
    ):
        raise HTTPException(status_code=403)


class AuthLimiter:
    WINDOW = 60
    LIMITS = {"register": (5, 60), "login": (12, 180), "refresh": (30, 360), "password": (6, 60)}

    def __init__(self) -> None:
        self.deadline = monotonic() + self.WINDOW
        self.peers: Counter[tuple[str, str]] = Counter()
        self.total: Counter[str] = Counter()

    def check(self, request: Request, operation: str) -> None:
        now = monotonic()
        if now >= self.deadline:
            self.deadline = now + self.WINDOW
            self.peers.clear()
            self.total.clear()
        peer = request.client.host if request.client else "unknown"
        key = (operation, peer)
        peer_limit, total_limit = self.LIMITS[operation]
        if self.peers[key] >= peer_limit or self.total[operation] >= total_limit:
            raise HTTPException(
                status_code=429, headers={"Retry-After": str(math.ceil(self.deadline - now))}
            )
        self.peers[key] += 1
        self.total[operation] += 1


async def current_principal(
    request: Request,
    database: GatewayDatabase,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Principal:
    if credentials is None:
        raise auth_error()
    tokens: AccessTokens = request.app.state.access_tokens
    token = tokens.verify(credentials.credentials)
    async with database.sessions.begin() as session:
        result = await row(
            session,
            """SELECT nexus_security.active_username(user_id) AS username
               FROM nexus_security.sessions WHERE id = :id AND user_id = :user
               AND revoked_at IS NULL AND expires_at > now()""",
            id=token.session_id,
            user=token.user_id,
        )
    if result is None or result["username"] is None:
        raise auth_error()
    return Principal(
        user_id=token.user_id, session_id=token.session_id, username=result["username"]
    )


Authenticated = Annotated[Principal, Depends(current_principal)]
