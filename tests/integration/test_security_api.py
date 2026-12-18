import hashlib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from io import StringIO
from secrets import token_hex, token_urlsafe
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from apps.gateway.main import create_app
from apps.gateway.middleware import RequestTrackingMiddleware
from shared.config.settings import Settings

pytestmark = pytest.mark.postgres
ORIGIN = "http://localhost:3000"
BROWSER = {"Origin": ORIGIN, "X-Nexus-CSRF": "1"}
COOKIE = "nexus_refresh_local"
AUTH = "/api/v1/auth"
ORGS = "/api/v1/organizations"


@pytest.fixture
def client(migrated) -> Iterator[TestClient]:
    settings = Settings(
        database_mode="postgresql",
        database_url=migrated.runtime.render_as_string(hide_password=False),
        db_pool_size=3,
        auth_enabled=True,
        auth_signing_key=token_hex(32),
        auth_cookie_secure=False,
        auth_dev_invitations=True,
        cors_allowed_origins=(ORIGIN,),
        _env_file=None,
    )
    with TestClient(create_app(settings), base_url="http://localhost:8000") as gateway:
        yield gateway


def account(client: TestClient) -> dict:
    username = f"user-{uuid4().hex}"
    password = token_urlsafe(24)
    created = client.post(
        f"{AUTH}/register", json={"username": username, "password": password}, headers=BROWSER
    )
    assert created.status_code == 204
    assert created.headers["Cache-Control"] == "no-store"
    session = client.post(
        f"{AUTH}/login", json={"username": username, "password": password}, headers=BROWSER
    )
    assert session.status_code == 200, session.text
    access = session.json()["access_token"]
    cookies = session.headers["set-cookie"].lower()
    assert "httponly" in cookies and "samesite=strict" in cookies
    assert "secure" not in cookies
    headers = {"Authorization": f"Bearer {access}"}
    me = client.get(f"{AUTH}/me", headers=headers)
    assert me.status_code == 200
    return {
        **me.json(),
        "password": password,
        "access": access,
        "headers": headers,
        "refresh": session.cookies.get(COOKIE),
    }


def organization(client: TestClient, user: dict) -> str:
    response = client.post(
        ORGS, headers=user["headers"], json={"slug": f"org-{uuid4().hex}", "name": "Test org"}
    )
    assert response.status_code == 201, response.text
    return f"{ORGS}/{response.json()['id']}"


def invite(client: TestClient, org: str, owner: dict, user: dict, role: str = "member") -> dict:
    response = client.post(
        f"{org}/invitations",
        headers=owner["headers"],
        json={"intended_user_id": user["user_id"], "role": role},
    )
    assert response.status_code == 201, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


def accept(client: TestClient, invitation: dict, user: dict):
    return client.post(
        "/api/v1/invitations/accept",
        headers=user["headers"],
        json={"token": invitation["development_token"]},
    )


def member(client: TestClient, org: str, owner: dict, role: str = "member") -> dict:
    user = account(client)
    response = accept(client, invite(client, org, owner, user, role), user)
    assert response.status_code == 200, response.text
    assert response.json()["role"] == role
    return user


def refresh(client: TestClient, secret: str):
    return client.post(f"{AUTH}/refresh", headers={**BROWSER, "Cookie": f"{COOKIE}={secret}"})


def test_registration_login_privacy_and_duplicate(client, admin_engine) -> None:
    log_stream = StringIO()
    logging_middleware = next(
        item for item in client.app.user_middleware if item.cls is RequestTrackingMiddleware
    )
    logging_middleware.kwargs["logger"].handlers[0].stream = log_stream
    user = account(client)
    duplicate = client.post(
        f"{AUTH}/register",
        json={"username": user["username"].upper(), "password": token_urlsafe(24)},
        headers=BROWSER,
    )
    assert duplicate.status_code == 204 and not duplicate.content
    for username in (user["username"], f"missing-{uuid4().hex}"):
        response = client.post(
            f"{AUTH}/login", headers=BROWSER, json={"username": username, "password": "wrong"}
        )
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "UNAUTHORIZED"
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Request-ID"] == response.json()["error"]["request_id"]
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert username not in response.text
    invalid = client.post(
        f"{AUTH}/register",
        headers=BROWSER,
        json={"username": user["username"], "password": "too-short", "role": "owner"},
    )
    assert invalid.status_code == 422 and "too-short" not in invalid.text
    with admin_engine.connect() as connection:
        stored = connection.execute(
            text("SELECT password_hash FROM nexus_security.credentials WHERE username = :username"),
            {"username": user["username"]},
        ).scalar_one()
        digest = connection.execute(
            text("SELECT digest FROM nexus_security.refresh_tokens WHERE session_id = :id"),
            {"id": UUID(user["session_id"])},
        ).scalar_one()
        assert stored.startswith("$argon2id$") and user["password"] not in stored
        assert digest == hashlib.sha256(user["refresh"].encode()).digest()
        failed = connection.scalar(
            text(
                "SELECT count(*) FROM nexus_security.audit_events "
                "WHERE event_type = 'account.login' AND outcome = 'denied' "
                "AND actor_id IS NULL AND metadata = '{}'::jsonb"
            )
        )
        assert failed >= 2
    stderr = log_stream.getvalue()
    assert "http_request_completed" in stderr
    for secret in (user["password"], user["refresh"], user["access"], stored):
        assert secret not in stderr


@pytest.mark.parametrize(
    "mutation",
    ["malformed", "expired", "issuer", "audience", "signature", "algorithm", "missing_sid"],
)
def test_rejects_bad_access_tokens(client, mutation: str) -> None:
    user = account(client)
    tokens = client.app.state.access_tokens
    payload = jwt.decode(
        user["access"],
        tokens.key,
        algorithms=["HS256"],
        issuer=tokens.issuer,
        audience=tokens.audience,
    )
    if mutation == "expired":
        payload["exp"] = datetime.now(UTC) - timedelta(seconds=1)
    elif mutation == "issuer":
        payload["iss"] = "different-issuer"
    elif mutation == "audience":
        payload["aud"] = "different-audience"
    elif mutation == "missing_sid":
        del payload["sid"]
    key = {
        "signature": bytes.fromhex(token_hex(32)),
        "algorithm": tokens.key + bytes(16),
    }.get(mutation, tokens.key)
    token = jwt.encode(payload, key, algorithm="HS384" if mutation == "algorithm" else "HS256")
    if mutation == "malformed":
        token = "invalid-token"
    assert client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_disabled_user_cannot_use_session_login_or_refresh(client, admin_engine) -> None:
    user = account(client)
    with admin_engine.begin() as connection:
        connection.execute(
            text("UPDATE nexus_security.credentials SET disabled_at=now() WHERE user_id=:user"),
            {"user": UUID(user["user_id"])},
        )
    assert client.get(f"{AUTH}/me", headers=user["headers"]).status_code == 401
    assert refresh(client, user["refresh"]).status_code == 401
    assert (
        client.post(
            f"{AUTH}/login",
            headers=BROWSER,
            json={"username": user["username"], "password": user["password"]},
        ).status_code
        == 401
    )


def test_refresh_rotation_and_family_reuse(client) -> None:
    user = account(client)
    rotated = refresh(client, user["refresh"])
    assert rotated.status_code == 200
    next_refresh = rotated.cookies.get(COOKIE)
    assert next_refresh != user["refresh"] and "access_token" in rotated.json()
    assert next_refresh not in rotated.text
    assert refresh(client, user["refresh"]).status_code == 401
    assert refresh(client, next_refresh).status_code == 401
    assert client.get(f"{AUTH}/me", headers=user["headers"]).status_code == 401


def test_concurrent_refresh_and_session_isolation(client, admin_engine) -> None:
    user = account(client)
    other = account(client)
    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(lambda _: refresh(client, user["refresh"]), range(2)))
    assert sorted(item.status_code for item in outcomes) == [200, 401]
    assert client.get(f"{AUTH}/me", headers=user["headers"]).status_code == 401
    assert client.get(f"{AUTH}/me", headers=other["headers"]).status_code == 200
    with admin_engine.connect() as connection:
        assert (
            connection.scalar(
                text(
                    "SELECT count(*) FROM nexus_security.audit_events "
                    "WHERE event_type='session.refresh_reuse' AND target_id=:target"
                ),
                {"target": UUID(user["session_id"])},
            )
            == 1
        )


def test_sessions_logout_revoke_and_password_change(client) -> None:
    user = account(client)
    other = account(client)
    login = client.post(
        f"{AUTH}/login",
        json={"username": user["username"], "password": user["password"]},
        headers=BROWSER,
    )
    second_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    sessions = client.get(f"{AUTH}/sessions", headers=second_headers).json()
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1
    assert {key for item in sessions for key in item} == {
        "id",
        "current",
        "created_at",
        "expires_at",
    }
    assert (
        client.delete(f"{AUTH}/sessions/{other['session_id']}", headers=second_headers).status_code
        == 404
    )
    assert (
        client.delete(f"{AUTH}/sessions/{user['session_id']}", headers=second_headers).status_code
        == 204
    )
    assert refresh(client, user["refresh"]).status_code == 401
    assert (
        client.post(
            f"{AUTH}/logout", headers={**BROWSER, "Cookie": f"{COOKIE}={login.cookies.get(COOKIE)}"}
        ).status_code
        == 204
    )
    assert client.get(f"{AUTH}/me", headers=second_headers).status_code == 401

    login_details = {"username": user["username"], "password": user["password"]}
    login = client.post(f"{AUTH}/login", json=login_details, headers=BROWSER)
    access = {"Authorization": f"Bearer {login.json()['access_token']}", **BROWSER}
    new_password = token_urlsafe(24)
    assert (
        client.post(
            f"{AUTH}/change-password",
            headers=access,
            json={"current_password": "wrong", "new_password": new_password},
        ).status_code
        == 401
    )
    assert (
        client.post(
            f"{AUTH}/change-password",
            headers=access,
            json={"current_password": user["password"], "new_password": new_password},
        ).status_code
        == 204
    )
    assert client.get(f"{AUTH}/me", headers=access).status_code == 401
    assert client.post(f"{AUTH}/login", json=login_details, headers=BROWSER).status_code == 401
    login_details["password"] = new_password
    first = client.post(f"{AUTH}/login", json=login_details, headers=BROWSER)
    second = client.post(f"{AUTH}/login", json=login_details, headers=BROWSER)
    access = {"Authorization": f"Bearer {first.json()['access_token']}", **BROWSER}
    assert client.post(f"{AUTH}/logout-all", headers=access).status_code == 204
    assert refresh(client, second.cookies.get(COOKIE)).status_code == 401
    assert client.get(f"{AUTH}/me", headers=access).status_code == 401


def test_csrf_cors_body_and_forwarding_controls(client) -> None:
    user = account(client)
    raw_cookie = {"Cookie": f"{COOKIE}={user['refresh']}"}
    for headers in ({}, {"Origin": ORIGIN}, {**BROWSER, "Origin": "https://localhost.com"}):
        rejected = client.post(f"{AUTH}/refresh", headers={**headers, **raw_cookie})
        assert rejected.status_code == 403
    forwarded = client.post(
        f"{AUTH}/refresh", headers={**BROWSER, **raw_cookie, "X-Forwarded-For": "127.0.0.9"}
    )
    assert forwarded.status_code == 400
    cors = client.options(
        f"{AUTH}/refresh",
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-nexus-csrf, content-type",
        },
    )
    assert cors.status_code == 200 and cors.headers["Access-Control-Allow-Credentials"] == "true"
    body = client.post(
        f"{AUTH}/login",
        headers={**BROWSER, "Content-Type": "application/json"},
        content=iter([b"x" * 9000, b"x" * 9000]),
    )
    assert body.status_code == 413 and "x" * 100 not in body.text
    assert refresh(client, user["refresh"]).status_code == 200


@pytest.mark.parametrize(("endpoint", "limit"), [("register", 5), ("login", 12)])
def test_registration_and_login_throttling(client, endpoint, limit) -> None:
    for idx in range(limit):
        response = client.post(
            f"{AUTH}/{endpoint}",
            headers=BROWSER,
            json={"username": f"limited-{uuid4().hex}", "password": token_urlsafe(16)},
        )
        assert response.status_code == (204 if endpoint == "register" else 401), idx
    limited = client.post(
        f"{AUTH}/{endpoint}",
        headers=BROWSER,
        json={"username": "limited-last", "password": token_urlsafe(16)},
    )
    assert limited.status_code == 429
    assert 0 < int(limited.headers["Retry-After"]) <= 60


def test_membership_permissions_and_workspace_isolation(client, admin_engine) -> None:
    owner = account(client)
    org = organization(client, owner)
    viewer = member(client, org, owner, "viewer")
    writer = member(client, org, owner, "member")
    other_org = organization(client, writer)
    visible = client.get(ORGS, headers=viewer["headers"]).json()
    assert [item["id"] for item in visible] == [org.rsplit("/", 1)[1]]
    assert client.get(org).status_code == 401
    assert (
        client.get(
            other_org, headers={**owner["headers"], "X-Organization-ID": org.rsplit("/", 1)[1]}
        ).status_code
        == 404
    )
    assert client.patch(org, headers=viewer["headers"], json={"name": "Changed"}).status_code == 403
    payload = {"slug": "home", "name": "Home"}
    assert (
        client.post(f"{org}/workspaces", headers=viewer["headers"], json=payload).status_code == 403
    )
    created = client.post(f"{org}/workspaces", headers=writer["headers"], json=payload)
    assert created.status_code == 201, created.text
    workspace_id = created.json()["id"]
    path = f"{org}/workspaces/{workspace_id}"
    assert client.get(path, headers=viewer["headers"]).status_code == 200
    assert (
        client.patch(path, headers=writer["headers"], json={"name": "Next"}).json()["name"]
        == "Next"
    )
    assert (
        client.get(f"{other_org}/workspaces/{workspace_id}", headers=writer["headers"]).status_code
        == 404
    )
    assert (
        client.patch(
            f"{other_org}/workspaces/{workspace_id}",
            headers=writer["headers"],
            json={"name": "Wrong"},
        ).status_code
        == 404
    )
    assert (
        client.post(f"{org}/workspaces", headers=writer["headers"], json=payload).status_code == 409
    )
    assert (
        client.post(
            f"{org}/workspaces",
            headers=writer["headers"],
            json={**payload, "organization_id": other_org.rsplit("/", 1)[1]},
        ).status_code
        == 422
    )
    assert client.get(f"{org}/workspaces?limit=101", headers=writer["headers"]).status_code == 422
    assert len(client.get(f"{org}/workspaces?limit=1", headers=writer["headers"]).json()) == 1
    assert (
        client.patch(
            f"{org}/members/{writer['user_id']}",
            headers=writer["headers"],
            json={"role": "admin"},
        ).status_code
        == 403
    )
    with admin_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE nexus.memberships SET active=false "
                "WHERE user_id=:id AND organization_id=:org"
            ),
            {"id": UUID(viewer["user_id"]), "org": UUID(org.rsplit("/", 1)[1])},
        )
    assert client.get(path, headers=viewer["headers"]).status_code == 404
    assert client.get(ORGS, headers=viewer["headers"]).json() == []
    assert (
        client.delete(
            f"{org}/members/{writer['user_id']}",
            headers=owner["headers"],
        ).status_code
        == 204
    )
    assert client.get(path, headers=writer["headers"]).status_code == 404


def test_admin_final_owner_transfer_and_leave(client) -> None:
    owner = account(client)
    org = organization(client, owner)
    admin = member(client, org, owner, "admin")
    viewer = member(client, org, owner, "viewer")
    admin_members = client.get(f"{org}/members", headers=admin["headers"])
    assert admin_members.status_code == 200 and len(admin_members.json()) == 3
    assert client.patch(org, headers=admin["headers"], json={"name": "New name"}).status_code == 200
    assert (
        client.patch(
            f"{org}/members/{viewer['user_id']}",
            headers=admin["headers"],
            json={"role": "admin"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"{org}/members/{admin['user_id']}",
            headers=admin["headers"],
            json={"role": "owner"},
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"{org}/members/{viewer['user_id']}",
            headers=admin["headers"],
            json={"role": "member"},
        ).status_code
        == 200
    )
    assert (
        client.delete(
            f"{org}/members/{owner['user_id']}",
            headers=admin["headers"],
        ).status_code
        == 403
    )
    assert client.post(f"{org}/leave", headers=owner["headers"]).status_code == 409
    for actor, target, status in [(admin, viewer, 403), (owner, owner, 409), (owner, viewer, 204)]:
        result = client.post(
            f"{org}/transfer-ownership",
            headers=actor["headers"],
            json={"user_id": target["user_id"]},
        )
        assert result.status_code == status, result.text
    memberships = client.get(f"{org}/members", headers=viewer["headers"]).json()
    assert [item["user_id"] for item in memberships if item["role"] == "owner"] == [
        viewer["user_id"]
    ]
    assert client.post(f"{org}/leave", headers=owner["headers"]).status_code == 204
    assert client.get(org, headers=owner["headers"]).status_code == 404


def test_invite_expired_revoked_wrong_identity_and_concurrent_acceptance(
    client, admin_engine
) -> None:
    owner = account(client)
    org = organization(client, owner)
    target = account(client)
    outsider = account(client)
    assert (
        client.post(
            f"{org}/invitations",
            headers=outsider["headers"],
            json={"intended_user_id": target["user_id"], "role": "viewer"},
        ).status_code
        == 404
    )
    assert accept(client, {"development_token": "wrong-format"}, target).status_code == 404
    expired = invite(client, org, owner, target)
    with admin_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE nexus_security.invitations SET created_at=now()-interval '2 days', "
                "expires_at=now()-interval '1 day' WHERE id=:id"
            ),
            {"id": UUID(expired["id"])},
        )
    assert accept(client, expired, target).status_code == 404
    revoked = invite(client, org, owner, target)
    assert (
        client.delete(f"{org}/invitations/{revoked['id']}", headers=owner["headers"]).status_code
        == 204
    )
    assert accept(client, revoked, target).status_code == 404
    claimed = invite(client, org, owner, target)
    assert accept(client, claimed, outsider).status_code == 404
    with ThreadPoolExecutor(2) as pool:
        attempts = list(pool.map(lambda _: accept(client, claimed, target), range(2)))
    assert sorted(response.status_code for response in attempts) == [200, 404]
    assert accept(client, claimed, target).status_code == 404


def test_audit_history_isolated_redacted_and_append_only(client, runtime_engine) -> None:
    owner = account(client)
    org = organization(client, owner)
    outsider = account(client)
    other_org = organization(client, outsider)
    invitation = invite(client, org, owner, outsider, "viewer")
    assert accept(client, invitation, outsider).status_code == 200
    workspace = client.post(
        f"{org}/workspaces", headers=owner["headers"], json={"slug": "audit", "name": "Audit"}
    )
    history = client.get(f"{org}/audit-events", headers=owner["headers"])
    assert history.status_code == 200
    assert client.get(f"{org}/audit-events", headers=outsider["headers"]).status_code == 403
    assert client.get(f"{other_org}/audit-events", headers=owner["headers"]).status_code == 404
    events = history.json()
    assert {event["event_type"] for event in events} >= {
        "workspace.created",
        "membership.invited",
        "membership.invitation_accepted",
        "organization.created",
    }
    assert {event["organization_id"] for event in events} == {org.rsplit("/", 1)[1]}
    assert any(event["request_id"] == workspace.headers["x-request-id"] for event in events)
    for secret in (
        invitation["development_token"],
        owner["password"],
        owner["refresh"],
        owner["access"],
    ):
        assert secret not in history.text
    with runtime_engine.connect() as connection:
        assert (
            connection.execute(
                text(
                    "SELECT has_table_privilege(current_user, 'nexus.user_identities', 'SELECT'), "
                    "has_table_privilege(current_user, 'nexus_security.credentials', 'SELECT'), "
                    "has_table_privilege(current_user, 'nexus_security.audit_events', 'UPDATE'), "
                    "has_table_privilege(current_user, 'nexus_security.audit_events', 'DELETE'), "
                    "pg_has_role('nexus_security_ops', 'MEMBER')"
                )
            ).one()
            == (False,) * 5
        )
        assert connection.execute(
            text(
                "SELECT r.rolcanlogin, r.rolsuper, r.rolbypassrls FROM pg_catalog.pg_proc p "
                "JOIN pg_catalog.pg_roles r ON r.oid=p.proowner "
                "WHERE p.oid = 'nexus_security.member_role(uuid,uuid)'::regprocedure "
                "AND p.prosecdef"
            )
        ).one() == (False, False, False)


def test_runtime_cannot_commit_owner_removal(client, runtime_engine) -> None:
    owner = account(client)
    org = organization(client, owner)
    with pytest.raises(IntegrityError) as failure, runtime_engine.begin() as connection:
        connection.execute(
            text("SELECT set_config('nexus.tenant_id', :org, true)"),
            {"org": org.rsplit("/", 1)[1]},
        )
        connection.execute(
            text("DELETE FROM nexus.memberships WHERE user_id = :user"),
            {"user": UUID(owner["user_id"])},
        )
    assert failure.value.orig.sqlstate == "23514"


def test_secure_cookie_default_over_https(migrated) -> None:
    origin = "https://localhost:3000"
    settings = Settings(
        database_mode="postgresql",
        database_url=migrated.runtime.render_as_string(hide_password=False),
        auth_enabled=True,
        auth_signing_key=token_hex(32),
        cors_allowed_origins=(origin,),
        _env_file=None,
    )
    with TestClient(create_app(settings), base_url="https://localhost") as gateway:
        credentials = {"username": f"user-{uuid4().hex}", "password": token_urlsafe(24)}
        browser = {"Origin": origin, "X-Nexus-CSRF": "1"}
        assert (
            gateway.post(f"{AUTH}/register", json=credentials, headers=browser).status_code == 204
        )
        login = gateway.post(f"{AUTH}/login", json=credentials, headers=browser)
        assert login.status_code == 200
        header = login.headers["set-cookie"].lower()
        assert header.startswith("__host-nexus_refresh=")
        assert "; secure" in header and "; httponly" in header and "samesite=strict" in header
        assert "path=/" in header and "domain=" not in header
        assert gateway.post(f"{AUTH}/refresh", headers=browser).status_code == 200


def test_frontend_access_and_invitation_reads_remain_tenant_authorized(client) -> None:
    owner = account(client)
    org = organization(client, owner)
    viewer = account(client)
    invitee = account(client)
    assert client.get("/api/v1/info").json()["database_mode"] == "postgresql"
    assert client.get(f"{org}/access", headers=owner["headers"]).json() == {"role": "owner"}
    assert client.get(f"{org}/access", headers=viewer["headers"]).status_code == 404
    assert accept(client, invite(client, org, owner, viewer, "viewer"), viewer).status_code == 200
    assert client.get(f"{org}/access", headers=viewer["headers"]).json() == {"role": "viewer"}
    assert client.get(f"{org}/invitations", headers=viewer["headers"]).status_code == 403
    assert client.get(f"{org}/invitations", headers=invitee["headers"]).status_code == 404
    pending = invite(client, org, owner, invitee)
    listing = client.get(f"{org}/invitations?limit=1", headers=owner["headers"])
    assert listing.status_code == 200
    assert listing.headers["Cache-Control"] == "no-store"
    record = listing.json()[0]
    assert record["id"] == pending["id"] and record["status"] == "pending"
    assert set(record) == {"id", "role", "status", "intended_user_id", "expires_at"}
    assert pending["development_token"] not in listing.text
    assert (
        client.delete(f"{org}/invitations/{pending['id']}", headers=owner["headers"]).status_code
        == 204
    )
    assert (
        client.get(f"{org}/invitations?limit=1", headers=owner["headers"]).json()[0]["status"]
        == "revoked"
    )


def test_ownership_transfer_is_serialized(client) -> None:
    owner = account(client)
    org = organization(client, owner)
    candidates = [member(client, org, owner), member(client, org, owner)]

    def transfer(target):
        return client.post(
            f"{org}/transfer-ownership",
            headers=owner["headers"],
            json={"user_id": target["user_id"]},
        )

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(transfer, candidates))
    assert sorted(response.status_code for response in responses) == [204, 403]
    members = client.get(f"{org}/members", headers=owner["headers"]).json()
    assert sum(item["role"] == "owner" for item in members) == 1
