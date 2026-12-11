import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from uuid import UUID

import jwt
from anyio import CapacityLimiter, to_thread
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException

from shared.config.settings import Settings

OPAQUE_PATTERN = r"^[A-Za-z0-9_-]{43}$"


@dataclass(frozen=True)
class Identity:
    user_id: UUID
    session_id: UUID


def auth_error() -> HTTPException:
    return HTTPException(status_code=401, headers={"WWW-Authenticate": "Bearer"})


def new_secret() -> str:
    return token_urlsafe(32)


def digest_secret(value: str | None) -> bytes | None:
    if value is None or not re.fullmatch(OPAQUE_PATTERN, value):
        return None
    return hashlib.sha256(value.encode("ascii")).digest()


class AccessTokens:
    def __init__(self, settings: Settings) -> None:
        assert settings.auth_signing_key is not None
        self.key = bytes.fromhex(settings.auth_signing_key.get_secret_value())
        self.issuer = settings.auth_issuer
        self.audience = settings.auth_audience
        self.lifetime = settings.auth_access_seconds

    def issue(self, identity: Identity, expires_at: datetime) -> tuple[str, int]:
        now = datetime.now(UTC)
        expiry = min(now + timedelta(seconds=self.lifetime), expires_at)
        return jwt.encode(
            {
                "iss": self.issuer,
                "aud": self.audience,
                "sub": str(identity.user_id),
                "sid": str(identity.session_id),
                "iat": now,
                "exp": expiry,
            },
            self.key,
            algorithm="HS256",
        ), max(0, int(expiry.timestamp()) - int(now.timestamp()))

    def verify(self, token: str) -> Identity:
        if len(token) > 2048:
            raise auth_error()
        try:
            payload = jwt.decode(
                token,
                self.key,
                algorithms=["HS256"],
                issuer=self.issuer,
                audience=self.audience,
                options={"require": ["iss", "aud", "sub", "sid", "iat", "exp"], "strict_aud": True},
            )
            return Identity(UUID(payload["sub"]), UUID(payload["sid"]))
        except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError, OverflowError):
            raise auth_error() from None


class Passwords:
    def __init__(self) -> None:
        self.hasher = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1, type=Type.ID)
        self.limiter = CapacityLimiter(2)
        self.dummy_hash = ""

    async def start(self) -> None:
        self.dummy_hash = await self.hash(new_secret())

    async def hash(self, password: str) -> str:
        return await to_thread.run_sync(self.hasher.hash, password, limiter=self.limiter)

    async def verify(self, stored: str | None, password: str) -> bool:
        try:
            return (
                await to_thread.run_sync(
                    self.hasher.verify, stored or self.dummy_hash, password, limiter=self.limiter
                )
                and stored is not None
            )
        except (VerificationError, InvalidHashError):
            return False
