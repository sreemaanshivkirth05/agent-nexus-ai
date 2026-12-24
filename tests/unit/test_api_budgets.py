from uuid import uuid4

import pytest
from fastapi import HTTPException, Request

from apps.gateway.security.guards import ApiLimiter, AuthLimiter


def test_reads_and_writes_have_separate_budgets(monkeypatch):
    limiter = ApiLimiter()
    actor = uuid4()
    monkeypatch.setattr(ApiLimiter, "READS", 1)
    monkeypatch.setattr(ApiLimiter, "WRITES", 1)
    limiter.check(actor, write=False)
    limiter.check(actor, write=True)
    with pytest.raises(HTTPException) as exhausted:
        limiter.check(actor, write=True)
    assert exhausted.value.status_code == 429


def test_login_limit_follows_normalized_account_across_client_addresses(monkeypatch):
    limiter = AuthLimiter()
    monkeypatch.setitem(limiter.LIMITS, "login", (1, 10))
    first = Request({"type": "http", "client": ("192.0.2.10", 5001)})
    second = Request({"type": "http", "client": ("192.0.2.11", 5002)})
    limiter.check(first, "login", account="fixture")
    with pytest.raises(HTTPException) as exhausted:
        limiter.check(second, "login", account="fixture")
    assert exhausted.value.status_code == 429
    limiter.check(second, "login", account="another")
