from secrets import token_hex

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from apps.gateway.main import create_app
from apps.gateway.security.authorization import Permission, allowed
from apps.gateway.security.tokens import digest_secret, new_secret
from shared.config.settings import Settings


@pytest.mark.parametrize(
    "overrides",
    [
        {"database_mode": "standalone"},
        {"auth_signing_key": None},
        {"auth_signing_key": "short"},
        {"cors_allowed_origins": ()},
        {"cors_allowed_origins": ("http://localhost:3000",)},
        {"auth_cookie_secure": False, "cors_allowed_origins": ("https://example.org",)},
        {"auth_dev_invitations": True, "cors_allowed_origins": ("https://example.org",)},
    ],
)
def test_auth_configuration_fails_closed(overrides) -> None:
    config = {
        "database_mode": "postgresql",
        "database_url": "postgresql+asyncpg://nexus_app:synthetic@127.0.0.1:9/nexus_test",
        "auth_signing_key": token_hex(32),
        "cors_allowed_origins": ("https://localhost:3000",),
    }
    with pytest.raises(ValidationError):
        Settings(**(config | overrides), auth_enabled=True, _env_file=None)


def test_standalone_auth_routes_are_unavailable() -> None:
    settings = Settings(database_mode="standalone", auth_enabled=False, _env_file=None)
    with TestClient(create_app(settings)) as client:
        assert client.get("/health/ready").status_code == 200
        assert client.post("/api/v1/auth/login").status_code == 404
        assert client.get("/api/v1/organizations").status_code == 404


@pytest.mark.parametrize(
    ("role", "permission", "expected"),
    [
        ("unknown", Permission.VIEW_ORG, False),
        (None, Permission.VIEW_ORG, False),
        ("owner", Permission.TRANSFER_OWNER, True),
        ("admin", Permission.TRANSFER_OWNER, False),
        ("admin", Permission.VIEW_AUDIT, True),
        ("member", Permission.MANAGE_ROLES, False),
        ("member", Permission.EDIT_WORKSPACE, True),
        ("viewer", Permission.EDIT_WORKSPACE, False),
    ],
)
def test_permissions_deny_by_default(role, permission, expected) -> None:
    assert allowed(role, permission) is expected


def test_opaque_token_shape_and_digest() -> None:
    secret = new_secret()
    assert len(secret) == 43
    assert digest_secret(secret) != digest_secret(new_secret())
    assert len(digest_secret(secret)) == 32
    assert digest_secret(secret + "x") is None
