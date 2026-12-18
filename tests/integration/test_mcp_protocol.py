import asyncio
import sys
from secrets import token_hex
from uuid import uuid4

import httpx2
import jwt
import pytest
from mcp import Client, StdioServerParameters

from services.mcp_runtime.server import http_app
from shared.mcp.auth import issue, verify
from shared.mcp.catalog import TOOL_NAMES, Target
from shared.mcp.client import CallFailure, MCPClient
from shared.mcp.contracts import PROTOCOL, Failure, Scope, ServerID
from tests.integration.mcp_support import serve

ANALYTICS = ServerID.ANALYTICS
TOOL = "calculate_numeric_summary"


async def allow(*_):
    return {}


@pytest.fixture
def destination():
    key = token_hex(32)
    with serve(lambda port: http_app(ANALYTICS, key, port, allow)) as url:
        yield Target(url, key)


def scope():
    return Scope(
        organization_id=uuid4(),
        workspace_id=uuid4(),
        actor_id=uuid4(),
        request_id=str(uuid4()),
    )


@pytest.mark.anyio
async def test_real_http_discovery_resources_prompts_and_numeric_output(destination):
    client = MCPClient()
    catalog = await client.discover(
        ANALYTICS, destination, issue(ANALYTICS, destination.key, "gateway")
    )
    assert {tool.name for tool in catalog.tools} == set(TOOL_NAMES[ANALYTICS])
    assert [str(item.uri) for item in catalog.resources] == ["nexus://analytics/metrics"]
    assert [item.name for item in catalog.prompts] == ["interpret_metrics"]
    definition = next(tool for tool in catalog.tools if tool.name == TOOL)
    result = await client.invoke(
        ANALYTICS,
        destination,
        issue(ANALYTICS, destination.key, "gateway", scope(), TOOL),
        TOOL,
        {"numbers": [12, 18, 24]},
        definition.fingerprint,
    )
    assert result.data["total"] == 54 and result.data["mean"] == 18
    assert result.evidence[0].reference == "numbers"


@pytest.mark.anyio
async def test_schema_change_argument_validation_and_tool_failure(destination):
    client = MCPClient()
    catalog = await client.discover(
        ANALYTICS, destination, issue(ANALYTICS, destination.key, "gateway")
    )
    by_name = {item.name: item for item in catalog.tools}
    for arguments, fingerprint, kind in [
        ({"numbers": [1]}, "0" * 64, Failure.SCHEMA_CHANGED),
        ({"numbers": []}, by_name[TOOL].fingerprint, Failure.INVALID_INPUT),
        (
            {"numbers": [1], "organization_id": str(uuid4())},
            by_name[TOOL].fingerprint,
            Failure.INVALID_INPUT,
        ),
        ({"numbers": [float("inf")]}, by_name[TOOL].fingerprint, Failure.INVALID_INPUT),
    ]:
        with pytest.raises(CallFailure) as rejected:
            await client.invoke(
                ANALYTICS,
                destination,
                issue(ANALYTICS, destination.key, "gateway", scope(), TOOL),
                TOOL,
                arguments,
                fingerprint,
            )
        assert rejected.value.category == kind
    name = "calculate_percentage_change"
    with pytest.raises(CallFailure) as rejected:
        await client.invoke(
            ANALYTICS,
            destination,
            issue(ANALYTICS, destination.key, "gateway", scope(), name),
            name,
            {"previous": "0", "current": "12.50"},
            by_name[name].fingerprint,
        )
    assert rejected.value.category == Failure.TOOL


@pytest.mark.anyio
async def test_internal_transport_denies_wrong_audience_origin_and_unsupported_revision(
    destination,
):
    target = destination
    host_token = issue(ANALYTICS, target.key, "gateway")
    async with httpx2.AsyncClient(trust_env=False) as browser:
        for headers, code in [
            ({"Origin": "https://browser.invalid", "Authorization": f"Bearer {host_token}"}, 403),
            ({"Host": "not-loopback.invalid", "Authorization": f"Bearer {host_token}"}, 403),
            ({"Authorization": f"Bearer {issue(ServerID.DATABASE, target.key, 'gateway')}"}, 401),
            ({}, 401),
        ]:
            assert (await browser.post(target.url, headers=headers)).status_code == code
    from mcp.client.streamable_http import streamable_http_client

    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {host_token}"}) as http:
        unsupported = Client(streamable_http_client(target.url, http_client=http), mode="legacy")
        with pytest.raises(ExceptionGroup):
            async with unsupported:
                pytest.fail("MCP server accepted a handshake-era connection")
    with pytest.raises(jwt.InvalidTokenError):
        verify(ANALYTICS, target.key, issue(ANALYTICS, token_hex(32), "gateway"))


@pytest.mark.anyio
async def test_read_only_discovery_retry_and_cancelled_call():
    started = asyncio.Event()
    loop = asyncio.get_running_loop()

    async def delayed(*_):
        loop.call_soon_threadsafe(started.set)
        await asyncio.sleep(8)

    key = token_hex(32)
    with serve(lambda port: http_app(ANALYTICS, key, port, delayed)) as url:
        target = Target(url, key)
        client = MCPClient(timeout=5)
        found = await client.discover(ANALYTICS, target, issue(ANALYTICS, key, "gateway"))
        fingerprint = next(item.fingerprint for item in found.tools if item.name == TOOL)
        token = issue(ANALYTICS, key, "gateway", scope(), TOOL)
        job = asyncio.create_task(
            client.invoke(ANALYTICS, target, token, TOOL, {"numbers": [1]}, fingerprint)
        )
        await asyncio.wait_for(started.wait(), 3)
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
        with pytest.raises(CallFailure) as failed:
            await MCPClient(timeout=0.4).invoke(
                ANALYTICS, target, token, TOOL, {"numbers": [1]}, fingerprint
            )
        assert failed.value.category == Failure.TIMEOUT
    with pytest.raises(CallFailure) as failed:
        await MCPClient(timeout=0.5).discover(ANALYTICS, target, issue(ANALYTICS, key, "gateway"))
    assert failed.value.category == Failure.UNAVAILABLE


@pytest.mark.anyio
async def test_approved_stdio_catalog():
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "services.mcp_runtime", "analytics", "--stdio-discovery"],
    )
    async with Client(params, mode=PROTOCOL) as client:
        assert client.protocol_version == PROTOCOL
        assert {tool.name for tool in (await client.list_tools()).tools} == set(
            TOOL_NAMES[ANALYTICS]
        )


@pytest.mark.parametrize("ref", ["https://example.invalid/schema", "#bad", "//localhost/schema"])
def test_schema_reference_policy(ref):
    with pytest.raises(CallFailure, match="External MCP"):
        MCPClient.check_schema({"type": "object", "properties": {"a": {"$ref": ref}}})
