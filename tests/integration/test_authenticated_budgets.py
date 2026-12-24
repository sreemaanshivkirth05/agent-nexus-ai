import pytest
from test_security_api import account
from test_security_api import client as client

from apps.gateway.security.guards import ApiLimiter

pytestmark = pytest.mark.postgres


def test_account_budget_denies_excess_authenticated_reads(client, monkeypatch):
    first, second = account(client), account(client)
    monkeypatch.setattr(ApiLimiter, "READS", 2)
    url = "/api/v1/auth/me"
    assert client.get(url, headers=first["headers"]).status_code == 200
    denied = client.get(url, headers=first["headers"])
    assert denied.status_code == 429
    assert int(denied.headers["Retry-After"]) > 0
    assert client.get(url, headers=second["headers"]).status_code == 200
