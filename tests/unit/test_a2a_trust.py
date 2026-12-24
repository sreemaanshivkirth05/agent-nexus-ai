from secrets import token_hex
from time import time
from uuid import uuid4

import jwt
import pytest

from shared.a2a.trust import Grant, base_url, issue, verify


@pytest.mark.parametrize(
    "address",
    [
        "http://localhost:8121",
        "http://127.0.0.1:8121/",
        "http://127.0.0.1:8121?next=x",
        "http://user@127.0.0.1:8121",
        "http://127.0.0.2:8121",
        "https://127.0.0.1:8121",
    ],
)
def test_only_exact_configured_loopback_is_permitted(address):
    with pytest.raises(ValueError):
        base_url(address)


def test_signed_grants_bind_peer_scope_and_expiry():
    key = token_hex(32)
    grant = Grant(
        run=uuid4(),
        organization=uuid4(),
        workspace=uuid4(),
        worker=uuid4(),
        attempt=1,
        peer="analytics",
    )
    now = int(time())
    token = issue(grant, key, now)
    assert verify(token, "analytics", key) == grant
    with pytest.raises(jwt.InvalidAudienceError):
        verify(token, "research", key)
    with pytest.raises(jwt.InvalidSignatureError):
        verify(token, "analytics", token_hex(32))
    with pytest.raises(jwt.ExpiredSignatureError):
        verify(issue(grant, key, now - 24), "analytics", key)
