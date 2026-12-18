"""First-party MCP server composition using the official MCPServer."""

import asyncio
import hashlib
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from datetime import date
from decimal import Decimal
from typing import Annotated
from uuid import UUID

import jwt
import psycopg
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from psycopg.types.json import Jsonb
from pydantic import Field, ValidationError
from starlette.datastructures import Headers
from starlette.responses import Response

from shared.mcp import documents
from shared.mcp.auth import Access, verify
from shared.mcp.catalog import SERVERS
from shared.mcp.contracts import (
    PROTOCOL,
    REQUEST_BYTES,
    RESULT_BYTES,
    Evidence,
    Object,
    PageOffset,
    PageSize,
    ServerID,
    ToolOutput,
    encode,
)

PERIOD = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2100, 1, 1))]
FINITE = Annotated[float, Field(strict=True, ge=-1e9, le=1e9, allow_inf_nan=False)]
VALUE = Annotated[Decimal, Field(ge=-1e9, le=1e9, max_digits=16, decimal_places=6)]
TOTAL = Annotated[Decimal, Field(ge=0, le=1e9, max_digits=16, decimal_places=6)]
CURRENT: ContextVar[Access | None] = ContextVar("mcp_authorization", default=None)
DataReader = Callable[[ServerID, str, Access, Object], Awaitable[dict | None]]


class DatabaseReader:
    def __init__(self, url: str):
        config = psycopg.conninfo.conninfo_to_dict(url)
        if (
            config.get("user") != "nexus_mcp_reader"
            or config.get("host") != "127.0.0.1"
            or not config.get("password")
            or not config.get("port")
            or not config.get("dbname")
            or set(config) - {"host", "port", "dbname", "user", "password", "sslmode"}
        ):
            raise ValueError("Use the restricted local MCP reader database credential.")
        self.url = url
        self.slots = asyncio.Semaphore(4)

    async def __call__(self, server: ServerID, tool: str, access: Access, params: Object):
        scope = access.scope
        args = (
            scope.organization_id,
            scope.workspace_id,
            scope.actor_id,
            server.value,
            tool,
            scope.execution_id,
            access.lease,
        )
        async with (
            self.slots,
            await psycopg.AsyncConnection.connect(
                self.url,
                connect_timeout=2,
                options="-c statement_timeout=2000 -c default_transaction_read_only=on",
            ) as connection,
            connection.cursor() as cursor,
        ):
            if server == ServerID.ANALYTICS:
                await cursor.execute("SELECT nexus_mcp.scope_ok(%s,%s,%s,%s,%s,%s,%s)", args)
                if not (await cursor.fetchone())[0]:
                    raise PermissionError
                return {}
            await cursor.execute(
                "SELECT nexus_mcp.read_tool(%s,%s,%s,%s,%s,%s,%s,%s)",
                (*args, Jsonb(params)),
            )
            return (await cursor.fetchone())[0]


class InternalAuth:
    def __init__(self, app, server: ServerID, key: str, port: int, worker_key: str | None):
        self.app, self.server, self.key, self.port = app, server, key, port
        self.worker_key = worker_key

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        if headers.getlist("host") != [f"127.0.0.1:{self.port}"] or headers.getlist("origin"):
            await Response(status_code=403)(scope, receive, send)
            return
        tokens = headers.getlist("authorization")
        try:
            if len(tokens) != 1 or not tokens[0].startswith("Bearer "):
                raise ValueError
            access = verify(self.server, self.key, tokens[0][7:], worker_key=self.worker_key)
        except (ValueError, jwt.InvalidTokenError, ValidationError):
            await Response(status_code=401)(scope, receive, send)
            return
        if headers.getlist("mcp-protocol-version") != [PROTOCOL]:
            await Response(status_code=400)(scope, receive, send)
            return
        binding = CURRENT.set(access)
        try:
            await self.app(scope, receive, send)
        finally:
            CURRENT.reset(binding)


def output(
    data: dict,
    evidence: list[Evidence] | None = None,
    warnings: list[str] | None = None,
) -> ToolOutput:
    result = ToolOutput(data=data, evidence=evidence or [], warnings=warnings or [])
    try:
        encode(result.model_dump(mode="json"), RESULT_BYTES)
    except ValueError:
        raise ToolError("NEXUS_OUTPUT_LIMIT") from None
    return result


def create_server(
    server: ServerID,
    reader: DataReader,
    storage: documents.LocalStorage | None = None,
) -> MCPServer:
    name, description = SERVERS[server]
    mcp = MCPServer(name, description=description, version="1.0", log_level="ERROR")
    readonly = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    storage = storage or documents.environment_storage()

    async def read(tool: str, args: Object) -> dict:
        access = CURRENT.get()
        if (
            access is None
            or access.tool != tool
            or access.scope is None
            or (
                access.subject == "langgraph"
                and (server, tool) != (ServerID.ANALYTICS, "calculate_numeric_summary")
            )
        ):
            raise ToolError("NEXUS_DENIED")
        try:
            item = await reader(server, tool, access, args)
        except (PermissionError, psycopg.errors.InsufficientPrivilege):
            raise ToolError("NEXUS_DENIED") from None
        except psycopg.Error:
            raise ToolError("NEXUS_DATA_UNAVAILABLE") from None
        if item is None:
            raise ToolError("NEXUS_RECORD_UNAVAILABLE")
        return item

    async def content(tool: str, document_id: UUID) -> tuple[bytes, dict]:
        metadata = await read(tool, {"document_id": str(document_id)})
        try:
            data = await asyncio.to_thread(storage.read, document_id, metadata["sha256"])
        except (OSError, documents.DocumentError):
            raise ToolError("NEXUS_FILE_UNAVAILABLE") from None
        return data, metadata

    if server == ServerID.ANALYTICS:

        @mcp.tool(annotations=readonly)
        async def calculate_numeric_summary(
            numbers: Annotated[list[FINITE], Field(min_length=1, max_length=64)],
        ) -> ToolOutput:
            """Calculate count, total, mean, minimum and maximum from supplied numbers."""
            await read("calculate_numeric_summary", {})
            values = [Decimal(str(number)) for number in numbers]
            total = sum(values)
            return output(
                {
                    "count": len(values),
                    "total": float(total),
                    "mean": float(total / len(values)),
                    "minimum": float(min(values)),
                    "maximum": float(max(values)),
                    "definition": "The arithmetic mean is the sum divided by the count.",
                    "units": "input units",
                },
                [Evidence(source="submitted numbers", reference="numbers")],
            )

        @mcp.tool(annotations=readonly)
        async def calculate_percentage_change(previous: VALUE, current: VALUE) -> ToolOutput:
            """Calculate change relative to the absolute value of a nonzero baseline."""
            await read("calculate_percentage_change", {})
            if previous == 0:
                raise ToolError("NEXUS_ZERO_BASELINE")
            return output(
                {
                    "value": str(
                        ((current - previous) * 100 / abs(previous)).quantize(Decimal(".01"))
                    ),
                    "definition": "(current - previous) / abs(previous) × 100.",
                    "units": "percent",
                    "input_count": 2,
                }
            )

        @mcp.tool(annotations=readonly)
        async def calculate_gross_margin(
            revenue: TOTAL,
            cost: TOTAL,
            currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")],
        ) -> ToolOutput:
            """Calculate gross profit and gross margin for amounts in one currency."""
            await read("calculate_gross_margin", {})
            if revenue == 0:
                raise ToolError("NEXUS_ZERO_REVENUE")
            return output(
                {
                    "gross_profit": str((revenue - cost).quantize(Decimal(".01"))),
                    "gross_margin_percent": str(
                        ((revenue - cost) * 100 / revenue).quantize(Decimal(".01"))
                    ),
                    "definition": "Revenue less cost, divided by revenue for margin.",
                    "currency": currency,
                    "input_count": 2,
                }
            )

        @mcp.resource("nexus://analytics/metrics")
        def metric_definitions() -> str:
            return "Numeric summary, percentage change and gross margin formulas."

        @mcp.prompt()
        def interpret_metrics() -> str:
            return "Report the units and assumptions for supplied metric results."

    if server == ServerID.DATABASE:
        from typing import Literal

        @mcp.tool(annotations=readonly)
        async def list_business_datasets(
            limit: PageSize = 10,
            offset: PageOffset = 0,
        ) -> ToolOutput:
            """List synthetic business datasets in the authorized workspace."""
            return output(await read("list_business_datasets", {"limit": limit, "offset": offset}))

        @mcp.tool(annotations=readonly)
        async def preview_dataset(
            dataset_id: UUID,
            entity: Literal["customers", "equipment", "rentals", "invoices"],
            limit: PageSize = 10,
            offset: PageOffset = 0,
        ) -> ToolOutput:
            """Read a bounded page of rows from an approved synthetic entity."""
            return output(
                await read(
                    "preview_dataset",
                    {
                        "dataset_id": str(dataset_id),
                        "entity": entity,
                        "limit": limit,
                        "offset": offset,
                    },
                ),
                [Evidence(source=entity, reference=str(dataset_id))],
            )

        @mcp.tool(annotations=readonly)
        async def get_revenue_by_period(
            dataset_id: UUID,
            start: PERIOD,
            end: PERIOD,
            limit: PageSize = 12,
            offset: PageOffset = 0,
        ) -> ToolOutput:
            """Return monthly invoice face amounts in USD for an inclusive date interval."""
            if not 0 <= (end - start).days <= 366:
                raise ToolError("NEXUS_DATE_RANGE")
            return output(
                await read(
                    "get_revenue_by_period",
                    {
                        "dataset_id": str(dataset_id),
                        "start": start.isoformat(),
                        "end": end.isoformat(),
                        "limit": limit,
                        "offset": offset,
                    },
                ),
                [Evidence(source="invoices", reference=str(dataset_id))],
            )

        @mcp.tool(annotations=readonly)
        async def get_equipment_utilization(
            dataset_id: UUID,
            limit: PageSize = 10,
            offset: PageOffset = 0,
        ) -> ToolOutput:
            """Measure rented days as a share of calendar days less maintenance days."""
            return output(
                await read(
                    "get_equipment_utilization",
                    {
                        "dataset_id": str(dataset_id),
                        "limit": limit,
                        "offset": offset,
                    },
                ),
                [Evidence(source="equipment and rentals", reference=str(dataset_id))],
            )

        @mcp.tool(annotations=readonly)
        async def get_overdue_invoices(
            dataset_id: UUID,
            as_of: PERIOD,
            limit: PageSize = 10,
            offset: PageOffset = 0,
        ) -> ToolOutput:
            """List unpaid balances due before an explicit reporting date."""
            return output(
                await read(
                    "get_overdue_invoices",
                    {
                        "dataset_id": str(dataset_id),
                        "as_of": as_of.isoformat(),
                        "limit": limit,
                        "offset": offset,
                    },
                ),
                [Evidence(source="invoices", reference=str(dataset_id))],
            )

    if server == ServerID.DOCUMENT:

        @mcp.tool(annotations=readonly)
        async def list_documents(limit: PageSize = 10, offset: PageOffset = 0) -> ToolOutput:
            """List uploaded documents and integrity metadata for this workspace."""
            return output(await read("list_documents", {"limit": limit, "offset": offset}))

        @mcp.tool(annotations=readonly)
        async def extract_document_text(document_id: UUID) -> ToolOutput:
            """Extract bounded plain text with PDF page numbers or DOCX paragraph labels."""
            data, metadata = await content("extract_document_text", document_id)
            try:
                values, warnings = await asyncio.to_thread(documents.text, data, metadata["format"])
            except documents.DocumentError:
                raise ToolError("NEXUS_EXTRACTION_FAILED") from None
            return output(
                values,
                [Evidence(source="workspace document", reference=str(document_id))],
                warnings,
            )

        @mcp.tool(annotations=readonly)
        async def read_spreadsheet_preview(
            document_id: UUID,
            sheet: Annotated[str, Field(max_length=31)] | None = None,
            limit: PageSize = 10,
        ) -> ToolOutput:
            """List worksheets and read table headers and a limited number of rows."""
            data, metadata = await content("read_spreadsheet_preview", document_id)
            try:
                values, warnings = await asyncio.to_thread(
                    documents.preview,
                    data,
                    metadata["format"],
                    sheet,
                    limit,
                )
            except documents.DocumentError:
                raise ToolError("NEXUS_EXTRACTION_FAILED") from None
            return output(
                values,
                [Evidence(source="workspace spreadsheet", reference=str(document_id))],
                warnings,
            )

    if server == ServerID.FILESYSTEM:

        @mcp.tool(annotations=readonly)
        async def list_workspace_files(limit: PageSize = 10, offset: PageOffset = 0) -> ToolOutput:
            """List application-managed file identifiers and metadata."""
            return output(await read("list_workspace_files", {"limit": limit, "offset": offset}))

        @mcp.tool(annotations=readonly)
        async def get_file_metadata(document_id: UUID) -> ToolOutput:
            """Get metadata for an authorized managed file identifier."""
            return output(await read("get_file_metadata", {"document_id": str(document_id)}))

        @mcp.tool(annotations=readonly)
        async def get_file_checksum(document_id: UUID) -> ToolOutput:
            """Read and verify the stored file's SHA-256 checksum."""
            data, _ = await content("get_file_checksum", document_id)
            return output({"sha256": hashlib.sha256(data).hexdigest()})

        @mcp.tool(annotations=readonly)
        async def read_text_file(document_id: UUID) -> ToolOutput:
            """Read a bounded UTF-8 text file by its authorized managed identifier."""
            data, metadata = await content("read_text_file", document_id)
            if metadata["format"] not in {"txt", "csv"}:
                raise ToolError("NEXUS_UNSUPPORTED_FILE")
            values, warnings = documents.text(data, metadata["format"])
            return output(
                values, [Evidence(source="workspace file", reference=str(document_id))], warnings
            )

    return mcp


def http_app(
    server: ServerID,
    key: str,
    port: int,
    reader: DataReader,
    *,
    worker_key: str | None = None,
):
    mcp = create_server(server, reader)
    app = mcp.streamable_http_app(
        stateless_http=True,
        json_response=False,
        max_request_body_size=REQUEST_BYTES + 4096,
        max_sessions=12,
    )
    return InternalAuth(app, server, key, port, worker_key)
