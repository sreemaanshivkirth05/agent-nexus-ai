from concurrent.futures import ThreadPoolExecutor
from secrets import token_hex
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_security_api import account, organization
from test_security_api import client as client

pytestmark = pytest.mark.postgres


@pytest.fixture(scope="module")
def worker_url(migrated):
    password = token_hex(24)
    admin = migrated.admin.set(drivername="postgresql")
    with psycopg.connect(admin.render_as_string(hide_password=False)) as connection:
        connection.execute("SET LOCAL log_statement='none'")
        connection.execute("SET LOCAL log_min_error_statement='panic'")
        connection.execute(
            sql.SQL("ALTER ROLE nexus_agent_worker PASSWORD {}").format(sql.Literal(password))
        )
    return admin.set(username="nexus_agent_worker", password=password)


def worker_call(worker_url, statement, *args):
    with psycopg.connect(worker_url.render_as_string(hide_password=False)) as connection:
        return connection.execute(statement, args).fetchone()[0]


def prepare(client, worker_url):
    worker_call(worker_url, "SELECT nexus_agents.heartbeat('deterministic',NULL,true)")
    identity = account(client)
    org = organization(client, identity)
    space = client.post(
        f"{org}/workspaces",
        headers=identity["headers"],
        json={"name": "Source workspace", "slug": "source"},
    ).json()["id"]
    return identity, org, space


def data():
    return {
        "objective": "Summarize approved synthetic numbers",
        "numbers": [2, 4, 9],
        "capability": "numeric_summary",
        "idempotency_key": str(uuid4()),
    }


def test_submission_idempotency_permissions_and_events(client, worker_url, admin_engine):
    owner, org, space = prepare(client, worker_url)
    path = f"{org}/workspaces/{space}/executions"
    assert len(client.get("/api/v1/agents", headers=owner["headers"]).json()) == 4
    payload = data()
    first = client.post(path, headers=owner["headers"], json=payload)
    assert first.status_code == 202, first.text
    run = first.json()["id"]
    assert client.post(path, headers=owner["headers"], json=payload).json()["id"] == run
    assert (
        client.post(path, headers=owner["headers"], json={**payload, "numbers": [99]}).status_code
        == 409
    )
    events_url = f"{path}/{run}/events"
    initial = client.get(events_url, headers=owner["headers"]).json()
    assert [item["kind"] for item in initial] == ["queued"]
    outsider = account(client)
    assert client.get(events_url, headers=outsider["headers"]).status_code == 404
    assert client.post(f"{path}/{run}/cancel", headers=outsider["headers"]).status_code == 404
    another = client.post(
        f"{org}/workspaces",
        headers=owner["headers"],
        json={"name": "Other workspace", "slug": "other"},
    ).json()["id"]
    assert (
        client.get(
            f"{org}/workspaces/{another}/executions/{run}", headers=owner["headers"]
        ).status_code
        == 404
    )
    with admin_engine.connect() as connection:
        assert (
            connection.scalar(
                text("SELECT count(*) FROM nexus_agents.runs WHERE id=:id"), {"id": UUID(run)}
            )
            == 1
        )
    assert (
        client.post(f"{path}/{run}/cancel", headers=owner["headers"]).json()["state"] == "cancelled"
    )
    replay = client.get(f"{events_url}?after={initial[0]['id']}", headers=owner["headers"]).json()
    assert [item["kind"] for item in replay] == ["cancellation_requested", "finished"]
    assert replay[0]["id"] < replay[1]["id"]


def test_concurrent_claim_restart_and_stale_lease_fence(client, worker_url, admin_engine):
    owner, org, space = prepare(client, worker_url)
    path = f"{org}/workspaces/{space}/executions"
    response = client.post(path, headers=owner["headers"], json=data())
    assert response.status_code == 202, response.text
    run = UUID(response.json()["id"])
    worker_ids = [uuid4(), uuid4()]
    with ThreadPoolExecutor(2) as executor:
        claims = list(
            executor.map(
                lambda identity: worker_call(
                    worker_url, "SELECT nexus_agents.claim(%s,'deterministic')", identity
                ),
                worker_ids,
            )
        )
    assert sum(item is not None for item in claims) == 1
    winner = next(index for index, item in enumerate(claims) if item is not None)
    assert claims[winner]["id"] == str(run)
    with admin_engine.begin() as connection:
        connection.execute(
            text("UPDATE nexus_agents.runs SET lease_until=clock_timestamp() WHERE id=:id"),
            {"id": run},
        )
    recovered = worker_call(
        worker_url, "SELECT nexus_agents.claim(%s,'deterministic')", worker_ids[1 - winner]
    )
    assert recovered["id"] == str(run) and recovered["attempt"] == 2
    assert (
        worker_call(
            worker_url,
            "SELECT nexus_agents.finish(%s,%s,%s,'completed',NULL)",
            run,
            worker_ids[winner],
            1,
        )
        is None
    )
    assert (
        client.post(f"{path}/{run}/cancel", headers=owner["headers"]).json()["state"]
        == "cancellation_requested"
    )
    assert (
        worker_call(
            worker_url,
            "SELECT nexus_agents.finish(%s,%s,%s,'completed',NULL)",
            run,
            worker_ids[1 - winner],
            2,
        )
        == "cancelled"
    )
    events = client.get(f"{path}/{run}/events", headers=owner["headers"]).json()
    assert [item["kind"] for item in events].count("started") == 2


def test_worker_cannot_read_tables_or_publish_without_lease(worker_url):
    with psycopg.connect(worker_url.render_as_string(hide_password=False)) as connection:
        with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
            connection.execute("SELECT id FROM nexus_agents.runs")
        with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
            connection.execute("SELECT id FROM nexus.user_identities")
        assert not connection.execute(
            "SELECT nexus_agents.event(%s,%s,1,%s)",
            (uuid4(), uuid4(), Jsonb({"kind": "started", "summary": "Invalid lease"})),
        ).fetchone()[0]


def test_unavailable_runtime_and_submission_rollback(client, worker_url, runtime_engine):
    owner, org, space = prepare(client, worker_url)
    path = f"{org}/workspaces/{space}/executions"
    try:
        worker_call(worker_url, "SELECT nexus_agents.heartbeat('unavailable',NULL,false)")
        result = client.post(path, headers=owner["headers"], json=data())
        assert result.status_code == 503
        assert client.get(path, headers=owner["headers"]).json() == []
        with pytest.raises(DBAPIError) as failure, runtime_engine.begin() as connection:
            connection.execute(text("SELECT nexus.require_tenant()"))
        assert failure.value.orig.sqlstate == "22023"
    finally:
        worker_call(worker_url, "SELECT nexus_agents.heartbeat('deterministic',NULL,true)")
