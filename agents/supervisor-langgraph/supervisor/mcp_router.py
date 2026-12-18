"""LangGraph capability adapter using a lease-bound official MCP client."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from time import monotonic
from uuid import UUID, uuid4

from pydantic import ValidationError

from shared.agent.contracts import (
    Capability,
    ErrorInformation,
    EvidenceReference,
    NumericSummary,
    TaskRequest,
    ToolRequest,
    ToolResult,
)
from shared.mcp.auth import issue
from shared.mcp.catalog import target
from shared.mcp.client import CallFailure, MCPClient
from shared.mcp.contracts import Failure, Scope, ServerID, ToolDefinition
from supervisor.graph import TaskRouter, values_for

SERVER = ServerID.ANALYTICS
TOOL = "calculate_numeric_summary"
Scalar = Callable[..., Awaitable[object]]


class MCPRouter(TaskRouter):
    def __init__(self, lease: UUID, scalar: Scalar, client: MCPClient):
        self.lease, self.scalar, self.client = lease, scalar, client
        self.calls = 0

    async def scope(self, task: TaskRequest) -> tuple[Scope | None, str | None]:
        grant = await self.scalar(
            "SELECT nexus_mcp.worker_tool(%s,%s,%s,%s)",
            task.execution_id,
            self.lease,
            SERVER,
            TOOL,
        )
        if grant is None:
            return None, None
        return Scope(
            **task.owner.model_dump(exclude={"schema_version"}),
            execution_id=task.execution_id,
            request_id=grant["request_id"],
        ), grant["fingerprint"]

    async def authorized_tools(self, task: TaskRequest) -> tuple[ToolDefinition, ...]:
        if task.task.capability != Capability.NUMERIC_SUMMARY:
            return ()
        destination = target(SERVER, worker=True)
        if not destination:
            return ()
        scope, expected = await self.scope(task)
        if not scope:
            return ()
        try:
            catalog = await self.client.discover(
                SERVER,
                destination,
                issue(SERVER, destination.key, "langgraph", scope, TOOL, self.lease),
            )
        except CallFailure:
            return ()
        return tuple(
            item for item in catalog.tools if item.name == TOOL and item.fingerprint == expected
        )

    async def run(self, request: ToolRequest, task: TaskRequest) -> ToolResult:
        if request.capability == Capability.WORKSPACE_CONTEXT:
            return await super().run(request, task)
        if task.task.capability != Capability.NUMERIC_SUMMARY:
            raise ValueError("Numeric MCP calls require the matching task capability.")
        self.calls += 1
        call_number = self.calls
        started = monotonic()
        occurred = datetime.now(UTC)
        invocation = uuid4()
        scope, expected = await self.scope(task)
        detail = error = None
        try:
            if call_number > 4:
                raise CallFailure(Failure.BUDGET, "MCP tool call budget exhausted.")
            destination = target(SERVER, worker=True)
            if destination is None:
                raise CallFailure(
                    Failure.UNAVAILABLE, "The Analytics MCP server is not configured."
                )
            if scope is None or expected is None:
                raise CallFailure(
                    Failure.DENIED, "The Analytics MCP tool is disabled or unauthorized."
                )
            token = issue(SERVER, destination.key, "langgraph", scope, TOOL, self.lease, invocation)
            result = await self.client.invoke(
                SERVER,
                destination,
                token,
                TOOL,
                {"numbers": values_for(task)},
                expected,
            )
            if not any(
                item.source == "submitted numbers" and item.reference == "numbers"
                for item in result.evidence
            ):
                raise CallFailure(
                    Failure.PROTOCOL, "MCP result did not include the expected evidence."
                )
            detail = NumericSummary.model_validate(
                {
                    key: result.data.get(key)
                    for key in ("count", "total", "mean", "minimum", "maximum")
                },
            )
        except ValidationError:
            error = ErrorInformation(code=Failure.PROTOCOL, message="MCP output failed validation.")
        except CallFailure as failure:
            error = ErrorInformation(code=failure.category, message=str(failure))
        except asyncio.CancelledError:
            error = ErrorInformation(code=Failure.CANCELLED, message="MCP request was cancelled.")
            raise
        finally:
            elapsed = int((monotonic() - started) * 1000)
            await self.scalar(
                "SELECT nexus_mcp.record_worker(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                task.execution_id,
                self.lease,
                invocation,
                SERVER,
                TOOL,
                expected,
                occurred,
                elapsed,
                error.code if error else None,
            )
        return ToolResult(
            step_id=request.step_id,
            status="failed" if error else "completed",
            numeric=detail,
            error=error,
            mcp_server=SERVER.value,
            mcp_tool=TOOL,
            mcp_duration_ms=elapsed,
            mcp_invocation_id=invocation,
            evidence=EvidenceReference(source="submitted_numbers", reference=request.step_id)
            if detail
            else None,
        )
