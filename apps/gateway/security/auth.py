import math
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.gateway.dependencies import GatewayDatabase
from apps.gateway.security.guards import Authenticated, Principal, browser_guard
from apps.gateway.security.store import audit, execute, lock, row, rows
from apps.gateway.security.tokens import Identity, auth_error, digest_secret, new_secret
from shared.config.settings import Settings

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])
BROWSER = [Depends(browser_guard)]
COOKIE_PATH = "/api/v1/auth"
LOGIN_RECORD = "SELECT * FROM nexus_security.login_record(:username)"
USER_LOCK = 1203
SESSION_LIST_LIMIT = 100

Username = Annotated[str, Field(strict=True, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{2,63}$")]
Password = Annotated[SecretStr, Field(min_length=1, max_length=256)]
NewPassword = Annotated[SecretStr, Field(min_length=12, max_length=256)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Registration(Input):
    username: Username
    password: NewPassword


class Login(Input):
    username: Username
    password: Password


class PasswordChange(Input):
    current_password: Password
    new_password: NewPassword


class AccessResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class SessionView(BaseModel):
    id: UUID
    created_at: datetime
    expires_at: datetime
    current: bool


def cookie_name(settings: Settings) -> str:
    return "__Host-nexus_refresh" if settings.auth_cookie_secure else "nexus_refresh_local"


def cookie_path(settings: Settings) -> str:
    return "/" if settings.auth_cookie_secure else COOKIE_PATH


def clear_refresh(request: Request, response: Response) -> None:
    settings = request.app.state.settings
    response.delete_cookie(
        cookie_name(settings),
        path=cookie_path(settings),
        secure=settings.auth_cookie_secure,
        httponly=True,
        samesite="strict",
    )


def deliver(
    request: Request, response: Response, identity: Identity, secret: str, expiry: datetime
) -> AccessResponse:
    settings = request.app.state.settings
    response.set_cookie(
        cookie_name(settings),
        secret,
        path=cookie_path(settings),
        secure=settings.auth_cookie_secure,
        httponly=True,
        samesite="strict",
        max_age=max(0, math.ceil((expiry - datetime.now(UTC)).total_seconds())),
    )
    token, lifetime = request.app.state.access_tokens.issue(identity, expiry)
    return AccessResponse(access_token=token, expires_in=lifetime)


async def add_refresh(session: AsyncSession, session_id: UUID) -> str:
    secret = new_secret()
    await execute(
        session,
        "INSERT INTO nexus_security.refresh_tokens(digest, session_id) VALUES (:hash, :id)",
        hash=digest_secret(secret),
        id=session_id,
    )
    return secret


async def revoke(session: AsyncSession, user_id: UUID, session_id: UUID | None = None) -> bool:
    result = await row(
        session,
        """WITH revoked AS (
               UPDATE nexus_security.sessions SET revoked_at = now()
               WHERE user_id = :user AND revoked_at IS NULL
                 AND (CAST(:id AS uuid) IS NULL OR id = :id) RETURNING id
           ) SELECT EXISTS (SELECT FROM revoked) AS changed""",
        user=user_id,
        id=session_id,
    )
    return result["changed"]


async def find_refresh(session: AsyncSession, request: Request) -> dict | None:
    settings = request.app.state.settings
    digest = digest_secret(request.cookies.get(cookie_name(settings)))
    if digest is None:
        return None
    current = await row(
        session,
        """SELECT s.user_id FROM nexus_security.refresh_tokens t
           JOIN nexus_security.sessions s ON s.id = t.session_id WHERE t.digest = :hash""",
        hash=digest,
    )
    if current is None:
        return None
    await lock(session, current["user_id"], domain=USER_LOCK)
    return await row(
        session,
        """SELECT s.id, s.user_id, s.expires_at, t.used_at, t.digest,
                   nexus_security.active_username(s.user_id) IS NOT NULL AS enabled
           FROM nexus_security.refresh_tokens t
           JOIN nexus_security.sessions s ON s.id = t.session_id
           WHERE t.digest = :hash AND s.revoked_at IS NULL AND s.expires_at > clock_timestamp()""",
        hash=digest,
    )


@router.post("/register", status_code=204, dependencies=BROWSER)
async def register(data: Registration, request: Request, database: GatewayDatabase) -> None:
    request.app.state.auth_limiter.check(request, "register")
    hashed = await request.app.state.passwords.hash(data.password.get_secret_value())
    user_id = uuid4()
    async with database.sessions.begin() as session:
        try:
            async with session.begin_nested():
                await execute(
                    session,
                    "SELECT nexus_security.register_local(:id, :username, :hash)",
                    id=user_id,
                    username=data.username.lower(),
                    hash=hashed,
                )
        except IntegrityError as error:
            if error.orig.sqlstate != "23505":
                raise
            await audit(session, request, "account.registration", denied=True)
        else:
            await audit(session, request, "account.registration", actor=user_id)


@router.post("/login", dependencies=BROWSER)
async def login(
    data: Login, request: Request, response: Response, database: GatewayDatabase
) -> AccessResponse:
    username = data.username.lower()
    request.app.state.auth_limiter.check(request, "login", account=username)
    async with database.sessions.begin() as session:
        record = await row(session, LOGIN_RECORD, username=username)
        if record is not None:
            await lock(session, record["user_id"], domain=USER_LOCK)
            record = await row(session, LOGIN_RECORD, username=username)
        verified = await request.app.state.passwords.verify(
            record["password_hash"] if record else None, data.password.get_secret_value()
        )
        identity = None
        if verified and record and not record["disabled"]:
            identity = Identity(record["user_id"], uuid4())
            expiry = datetime.now(UTC) + timedelta(
                seconds=request.app.state.settings.auth_session_seconds
            )
            await execute(
                session,
                """INSERT INTO nexus_security.sessions(id, user_id, expires_at)
                   VALUES (:id, :user, :expiry)""",
                id=identity.session_id,
                user=identity.user_id,
                expiry=expiry,
            )
            secret = await add_refresh(session, identity.session_id)
        await audit(
            session,
            request,
            "account.login",
            actor=record["user_id"] if identity else None,
            target=identity.session_id if identity else None,
            denied=identity is None,
        )
    if identity is None:
        raise auth_error()
    return deliver(request, response, identity, secret, expiry)


@router.post("/refresh", dependencies=BROWSER)
async def refresh(
    request: Request, response: Response, database: GatewayDatabase
) -> AccessResponse:
    request.app.state.auth_limiter.check(request, "refresh")
    identity = None
    async with database.sessions.begin() as session:
        current = await find_refresh(session, request)
        if current and current["enabled"] and current["used_at"] is None:
            identity = Identity(current["user_id"], current["id"])
            await execute(
                session,
                "UPDATE nexus_security.refresh_tokens SET used_at = now() WHERE digest = :hash",
                hash=current["digest"],
            )
            secret = await add_refresh(session, identity.session_id)
            await audit(
                session,
                request,
                "session.refreshed",
                actor=identity.user_id,
                target=identity.session_id,
            )
        elif current and current["used_at"] is not None:
            await revoke(session, current["user_id"], current["id"])
            await audit(
                session,
                request,
                "session.refresh_reuse",
                actor=current["user_id"],
                target=current["id"],
                denied=True,
            )
        else:
            await audit(session, request, "session.refresh_denied", denied=True)
    if identity is None:
        raise auth_error()
    return deliver(request, response, identity, secret, current["expires_at"])


@router.post("/logout", status_code=204, dependencies=BROWSER)
async def logout(request: Request, response: Response, database: GatewayDatabase) -> None:
    async with database.sessions.begin() as session:
        current = await find_refresh(session, request)
        if current:
            await revoke(session, current["user_id"], current["id"])
            await audit(
                session, request, "session.logout", actor=current["user_id"], target=current["id"]
            )
    clear_refresh(request, response)


@router.post("/logout-all", status_code=204, dependencies=BROWSER)
async def logout_all(
    request: Request, response: Response, database: GatewayDatabase, principal: Authenticated
) -> None:
    async with database.sessions.begin() as session:
        await lock(session, principal.user_id, domain=USER_LOCK)
        await revoke(session, principal.user_id)
        await audit(session, request, "session.logout_all", actor=principal.user_id)
    clear_refresh(request, response)


@router.post("/change-password", status_code=204, dependencies=BROWSER)
async def change_password(
    data: PasswordChange,
    request: Request,
    response: Response,
    database: GatewayDatabase,
    principal: Authenticated,
) -> None:
    request.app.state.auth_limiter.check(request, "password")
    passwords = request.app.state.passwords
    async with database.sessions.begin() as session:
        await lock(session, principal.user_id, domain=USER_LOCK)
        record = await row(session, LOGIN_RECORD, username=principal.username)
        active_session = await row(
            session,
            """SELECT id FROM nexus_security.sessions
                         WHERE id = :id AND revoked_at IS NULL
                           AND expires_at > clock_timestamp()""",
            id=principal.session_id,
        )
        verified = bool(active_session and record and not record["disabled"]) and (
            await passwords.verify(
                record["password_hash"], data.current_password.get_secret_value()
            )
        )
        if verified:
            hashed = await passwords.hash(data.new_password.get_secret_value())
            updated = await row(
                session,
                "SELECT nexus_security.replace_password(:id, :old, :new) AS user_id",
                id=principal.user_id,
                old=record["password_hash"],
                new=hashed,
            )
            verified = updated is not None and updated["user_id"] == principal.user_id
        if verified:
            await revoke(session, principal.user_id)
        await audit(
            session,
            request,
            "account.password_change",
            actor=principal.user_id,
            denied=not verified,
        )
    if not verified:
        raise auth_error()
    clear_refresh(request, response)


@router.get("/me")
async def me(principal: Authenticated) -> Principal:
    return principal


@router.get("/sessions")
async def list_sessions(database: GatewayDatabase, principal: Authenticated) -> list[SessionView]:
    async with database.sessions.begin() as session:
        records = await rows(
            session,
            """SELECT id, created_at, expires_at, id = :current AS current
                        FROM nexus_security.sessions WHERE user_id = :user
                         AND revoked_at IS NULL AND expires_at > now()
                        ORDER BY created_at DESC, id LIMIT :limit""",
            user=principal.user_id,
            current=principal.session_id,
            limit=SESSION_LIST_LIMIT,
        )
    return [SessionView.model_validate(item) for item in records]


@router.delete("/sessions/{session_id}", status_code=204)
async def delete_session(
    session_id: UUID, request: Request, database: GatewayDatabase, principal: Authenticated
) -> None:
    async with database.sessions.begin() as session:
        await lock(session, principal.user_id, domain=USER_LOCK)
        if not await revoke(session, principal.user_id, session_id):
            raise HTTPException(status_code=404)
        await audit(session, request, "session.revoked", actor=principal.user_id, target=session_id)
