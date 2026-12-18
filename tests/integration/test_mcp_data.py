from secrets import token_hex
from uuid import uuid4

import psycopg
import pytest
from mcp_support import serve
from psycopg import sql
from test_security_api import account, invite, organization
from test_security_api import client as client

from services.mcp_runtime.server import DatabaseReader, http_app
from shared.mcp.contracts import ServerID

pytestmark = pytest.mark.postgres


@pytest.fixture
def reader(migrated, admin_engine):
    secret = token_hex(32)
    with admin_engine.begin() as connection:
        raw = connection.connection.driver_connection
        raw.execute(sql.SQL("ALTER ROLE nexus_mcp_reader PASSWORD {}").format(sql.Literal(secret)))
    dsn = migrated.runtime.set(
        drivername="postgresql",
        username="nexus_mcp_reader",
        password=secret,
    )
    url = dsn.render_as_string(hide_password=False)
    return DatabaseReader(url), url


@pytest.fixture
def stack(monkeypatch, tmp_path, reader):
    _, reader_url = reader
    monkeypatch.setenv("NEXUS_MCP_STORAGE_ROOT", str(tmp_path / "documents"))
    from contextlib import ExitStack

    with ExitStack() as context:
        for server in ServerID:
            key = token_hex(32)
            url = context.enter_context(
                serve(
                    lambda port, s=server, k=key: http_app(s, k, port, DatabaseReader(reader_url)),
                )
            )
            monkeypatch.setenv(f"NEXUS_MCP_{server.value.upper()}_URL", url)
            monkeypatch.setenv(f"NEXUS_MCP_{server.value.upper()}_KEY", key)
        yield


def scoped(client, user, org=None):
    org = org or organization(client, user)
    response = client.post(
        f"{org}/workspaces",
        headers=user["headers"],
        json={"name": "MCP test workspace", "slug": "mcp-" + uuid4().hex[:8]},
    )
    assert response.status_code == 201
    return f"{org}/workspaces/{response.json()['id']}/mcp"


def discover(client, base, user, server):
    response = client.post(f"{base}/servers/{server}/refresh", headers=user["headers"])
    assert response.status_code == 200, response.status_code
    assert response.json()["status"] == "available", response.json()["status"]
    return response


def configure(client, base, user, server, tool, enabled=True):
    response = client.patch(
        f"{base}/servers/{server}/tools/{tool}", headers=user["headers"], json={"enabled": enabled}
    )
    assert response.status_code == 200
    return response.json()["fingerprint"]


def invoke(client, base, user, server, tool, fingerprint, args):
    response = client.post(
        f"{base}/servers/{server}/tools/{tool}/invoke",
        headers=user["headers"],
        json={"arguments": args, "fingerprint": fingerprint},
    )
    assert response.status_code == 200, response.status_code
    return response.json()


def test_real_database_tools_ground_truth_and_workspace_scope(client, stack):
    owner = account(client)
    org = organization(client, owner)
    base, other = scoped(client, owner, org), scoped(client, owner, org)
    dataset = client.post(
        f"{base}/datasets", headers=owner["headers"], json={"name": "Rental fixtures"}
    )
    assert dataset.status_code == 201, dataset.status_code
    identifier = dataset.json()["id"]
    discover(client, base, owner, "database")
    cases = {
        "preview_dataset": ({"entity": "equipment", "limit": 1}, "rows", 1),
        "get_revenue_by_period": ({"start": "2026-08-01", "end": "2026-09-30"}, "periods", 2),
        "get_equipment_utilization": ({}, "equipment", 2),
        "get_overdue_invoices": ({"as_of": "2026-10-15"}, "invoices", 2),
    }
    results = {}
    for name, (args, field, count) in cases.items():
        fingerprint = configure(client, base, owner, "database", name)
        call = invoke(
            client, base, owner, "database", name, fingerprint, {**args, "dataset_id": identifier}
        )
        assert call["error"] is None, call["error"]
        results[field] = call["output"]["data"][field]
        assert len(results[field]) == count
    assert [row["invoiced"] for row in results["periods"]] == ["2000.00", "800.00"]
    assert [row["utilization_percent"] for row in results["equipment"]] == ["44.00", "3.45"]
    assert sum(int(float(row["balance"])) for row in results["invoices"]) == 900
    name = "preview_dataset"
    fingerprint = configure(client, other, owner, "database", name)
    call = invoke(
        client,
        other,
        owner,
        "database",
        name,
        fingerprint,
        {"entity": "invoices", "dataset_id": identifier},
    )
    assert call["output"] is None
    failing = invoke(
        client,
        base,
        owner,
        "database",
        name,
        fingerprint,
        {"entity": "nexus_security", "dataset_id": identifier},
    )
    assert failing["error"]["category"] == "invalid_input"
    outsider = account(client)
    assert client.get(f"{base}/history", headers=outsider["headers"]).status_code == 404
    assert client.get(f"{base}/servers", headers=outsider["headers"]).status_code == 404


def test_read_only_role_has_no_direct_table_grants(reader):
    _, url = reader
    with psycopg.connect(url, autocommit=True, connect_timeout=2) as conn:
        for statement in [
            "SELECT * FROM nexus_mcp.documents",
            "SELECT * FROM nexus_security.credentials",
            "DELETE FROM nexus_mcp.datasets",
            "SELECT * FROM nexus_agents.runs",
        ]:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)


def test_real_document_upload_preview_checksum_and_policy(client, stack):
    owner = account(client)
    org = organization(client, owner)
    base, other = scoped(client, owner, org), scoped(client, owner, org)
    auth = {**owner["headers"], "content-type": "application/octet-stream"}
    upload = client.post(
        f"{base}/documents",
        params={"filename": "synthetic.csv"},
        headers=auth,
        content=b"Item,Units\nCrane,12\nLift,\n",
    )
    assert upload.status_code == 201, upload.status_code
    identifier = upload.json()["id"]
    assert (
        client.get(f"{other}/documents/{identifier}", headers=owner["headers"]).status_code == 404
    )
    for server, name in [
        ("document", "read_spreadsheet_preview"),
        ("filesystem", "get_file_checksum"),
    ]:
        discover(client, base, owner, server)
        version = configure(client, base, owner, server, name)
        call = invoke(client, base, owner, server, name, version, {"document_id": identifier})
        assert call["error"] is None, call["error"]
        if server == "document":
            assert call["output"]["data"]["rows"][0] == ["Crane", "12"]
            assert call["output"]["warnings"]
        else:
            assert call["output"]["data"]["sha256"] == upload.json()["sha256"]
    response = client.post(
        f"{base}/documents", params={"filename": "fake.pdf"}, headers=auth, content=b"x"
    )
    assert response.status_code == 422
    response = client.post(
        f"{base}/documents",
        params={"filename": "big.txt"},
        headers=auth,
        content=b"x" * (4 * 1024 * 1024 + 1),
    )
    assert response.status_code == 413


def test_workspace_server_and_tool_policy_are_enforced(client, stack):
    owner = account(client)
    viewer = account(client)
    org = organization(client, owner)
    from test_security_api import accept

    assert (
        accept(client, invite(client, org, owner, viewer, role="viewer"), viewer).status_code == 200
    )
    base = scoped(client, owner, org)
    assert client.get(f"{base}/servers", headers=viewer["headers"]).json()["can_manage"] is False
    assert (
        client.post(f"{base}/servers/analytics/refresh", headers=viewer["headers"]).status_code
        == 403
    )
    name = "calculate_numeric_summary"
    discover(client, base, owner, "analytics")
    fingerprint = configure(client, base, owner, "analytics", name)
    assert invoke(client, base, owner, "analytics", name, fingerprint, {"numbers": [7, 8]})[
        "output"
    ]
    disabled = client.patch(
        f"{base}/servers/analytics", headers=owner["headers"], json={"enabled": False}
    ).json()
    assert disabled["status"] == "disabled" and disabled["enabled"] is False
    assert (
        invoke(client, base, owner, "analytics", name, fingerprint, {"numbers": [7, 8]})["error"][
            "category"
        ]
        == "denied"
    )
    response = client.get(f"{base}/history", headers=viewer["headers"])
    assert response.status_code == 200 and len(response.json()) == 2
    enabled = client.patch(
        f"{base}/servers/analytics", headers=owner["headers"], json={"enabled": True}
    ).json()
    assert enabled["status"] == "available" and enabled["enabled"] is True
