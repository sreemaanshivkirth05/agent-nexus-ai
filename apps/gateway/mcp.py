"""Authenticated workspace control plane for approved MCP services."""

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import AwareDatetime
from sqlalchemy.ext.asyncio import AsyncSession

from apps.gateway.agents import workspace
from apps.gateway.dependencies import GatewayDatabase
from apps.gateway.mcp_datasets import SEED, DatasetCreation, populate, records
from apps.gateway.security.authorization import Permission, authorized_tenant
from apps.gateway.security.guards import Authenticated
from apps.gateway.security.store import audit, execute, row, rows
from shared.mcp import documents
from shared.mcp.auth import issue
from shared.mcp.catalog import PLANNED, SERVERS, TOOL_NAMES, target
from shared.mcp.client import CallFailure, MCPClient
from shared.mcp.contracts import (
    MAX_UPLOAD,
    Contract,
    Failure,
    Invocation,
    Scope,
    ServerDefinition,
    ServerID,
    Status,
    ToolDefinition,
    ToolError,
    ToolInput,
    ToolName,
    ToolPermission,
    Usage,
)

router = APIRouter(
    prefix="/api/v1/organizations/{organization_id}/workspaces/{workspace_id}/mcp",
    tags=["MCP"],
)
health = APIRouter(prefix="/api/v1", tags=["MCP"])
Limit = Annotated[int, Query(ge=1, le=25)]
Offset = Annotated[int, Query(ge=0, le=2000)]
HISTORY = """
    id,server,tool,fingerprint,actor_id,execution_id,request_id::text,
    occurred_at,duration_ms,category
"""
DOC_FIELDS = "id,filename,format,size_bytes,sha256,created_at"


class Catalog(Contract):
    servers: list[ServerDefinition]
    planned: tuple[str, ...]
    can_manage: bool
    can_invoke: bool


class Dataset(Contract):
    id: UUID
    name: str
    seed: int
    created_at: AwareDatetime


class Document(Contract):
    id: UUID
    filename: str
    format: Literal["pdf", "docx", "csv", "txt", "xlsx"]
    size_bytes: int
    sha256: str
    created_at: AwareDatetime


def availability(server: ServerID, saved: dict) -> Status:
    if target(server) is None:
        return Status.NOT_CONFIGURED
    if saved.get("observed_at") is None:
        return Status.NOT_OBSERVED
    if saved["observed_at"] < datetime.now(UTC) - timedelta(seconds=90):
        return Status.STALE
    return Status.AVAILABLE if saved["available"] else Status.UNAVAILABLE


async def status(session: AsyncSession, workspace_id: UUID | None = None):
    if not (await row(session, "SELECT to_regnamespace('nexus_mcp') IS NOT NULL AS present"))[
        "present"
    ]:
        return [
            ServerDefinition(
                id=server, name=label, description=description, status=Status.NOT_CONFIGURED
            )
            for server, (label, description) in SERVERS.items()
        ]
    server_rows = await rows(
        session, "SELECT id,available,observed_at,discovered_at FROM nexus_mcp.servers"
    )
    overrides = {}
    if workspace_id is not None:
        overrides = {
            item["server"]: item["enabled"]
            for item in await rows(
                session,
                "SELECT server,enabled FROM nexus_mcp.server_policies WHERE workspace_id=:id",
                id=workspace_id,
            )
        }
    definitions = []
    for saved in server_rows:
        server = ServerID(saved["id"])
        name, description = SERVERS[server]
        enabled = overrides.get(server, True)
        tools = []
        if workspace_id:
            records = await rows(
                session,
                """
                SELECT t.definition, COALESCE(p.enabled AND
                  p.fingerprint=t.definition->>'fingerprint', false) AS enabled
                FROM nexus_mcp.tools t LEFT JOIN nexus_mcp.policies p
                  ON p.workspace_id=:space AND p.server=t.server AND p.tool=t.name
                WHERE t.server=:server ORDER BY t.name
            """,
                server=server.value,
                space=workspace_id,
            )
            tools = [
                ToolDefinition.model_validate({**item["definition"], "enabled": item["enabled"]})
                for item in records
            ]
        definitions.append(
            ServerDefinition(
                id=server,
                name=name,
                description=description,
                status=availability(server, saved) if enabled else Status.DISABLED,
                enabled=enabled,
                observed_at=saved["observed_at"],
                discovered_at=saved["discovered_at"],
                tools=tools,
            )
        )
    return sorted(definitions, key=lambda item: list(SERVERS).index(item.id))


@health.get("/mcp-health")
async def mcp_health(database: GatewayDatabase, principal: Authenticated) -> list[ServerDefinition]:
    async with database.sessions.begin() as session:
        return await status(session)


@router.get("/servers")
async def catalog(
    organization_id: UUID,
    workspace_id: UUID,
    database: GatewayDatabase,
    principal: Authenticated,
) -> Catalog:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.VIEW_MCP,
    ) as (session, role):
        await workspace(session, organization_id, workspace_id)
        return Catalog(
            servers=await status(session, workspace_id),
            planned=PLANNED,
            can_manage=role in {"owner", "admin"},
            can_invoke=role in {"owner", "admin", "member"},
        )


@router.get("/servers/{server}")
async def server_detail(
    organization_id: UUID,
    workspace_id: UUID,
    server: ServerID,
    database: GatewayDatabase,
    principal: Authenticated,
) -> ServerDefinition:
    result = await catalog(organization_id, workspace_id, database, principal)
    return next(item for item in result.servers if item.id == server)


@router.patch("/servers/{server}")
async def server_policy(
    organization_id: UUID,
    workspace_id: UUID,
    server: ServerID,
    body: ToolPermission,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> ServerDefinition:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.MANAGE_MCP,
        write=True,
    ) as (session, _):
        await workspace(session, organization_id, workspace_id)
        await execute(
            session,
            """
            INSERT INTO nexus_mcp.server_policies(organization_id,workspace_id,server,enabled)
            VALUES (:org,:space,:server,:enabled)
            ON CONFLICT (workspace_id,server) DO UPDATE SET enabled=EXCLUDED.enabled
        """,
            org=organization_id,
            space=workspace_id,
            server=server.value,
            enabled=body.enabled,
        )
        await audit(
            session,
            request,
            "mcp.server_policy_changed",
            actor=principal.user_id,
            organization=organization_id,
            target=workspace_id,
        )
        return next(item for item in await status(session, workspace_id) if item.id == server)


@router.post("/servers/{server}/refresh")
async def refresh(
    organization_id: UUID,
    workspace_id: UUID,
    server: ServerID,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> ServerDefinition:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.MANAGE_MCP,
    ) as (session, _):
        await workspace(session, organization_id, workspace_id)
    destination = target(server)
    if destination is None:
        raise HTTPException(503)
    discovered = None
    try:
        token = issue(server, destination.key, "gateway")
        discovered = await request.app.state.mcp.discover(server, destination, token)
    except CallFailure:
        pass
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.MANAGE_MCP,
        write=True,
    ) as (session, _):
        await workspace(session, organization_id, workspace_id)
        await execute(
            session,
            """
            UPDATE nexus_mcp.servers SET available=:available,observed_at=clock_timestamp(),
            discovered_at=CASE WHEN :available THEN clock_timestamp() ELSE discovered_at END
            WHERE id=:server
        """,
            available=discovered is not None,
            server=server.value,
        )
        if discovered:
            for definition in discovered.tools:
                await execute(
                    session,
                    """
                    INSERT INTO nexus_mcp.tools (server,name,definition)
                    VALUES (:server,:tool,CAST(:body AS jsonb))
                    ON CONFLICT (server,name) DO UPDATE SET definition=EXCLUDED.definition
                """,
                    server=server.value,
                    tool=definition.name,
                    body=definition.model_dump_json(),
                )
        return next(item for item in await status(session, workspace_id) if item.id == server)


def tool_name(server: ServerID, name: str) -> None:
    if name not in TOOL_NAMES[server]:
        raise HTTPException(404)


async def effective_tool(
    session: AsyncSession,
    workspace_id: UUID,
    server: ServerID,
    name: str,
) -> ToolDefinition:
    tool_name(server, name)
    found = await row(
        session,
        """
        SELECT t.definition, COALESCE(p.enabled AND
          p.fingerprint=t.definition->>'fingerprint', false) AS enabled
        FROM nexus_mcp.tools t LEFT JOIN nexus_mcp.policies p
          ON p.workspace_id=:space AND p.server=t.server AND p.tool=t.name
        WHERE t.server=:server AND t.name=:tool
    """,
        space=workspace_id,
        server=server.value,
        tool=name,
    )
    if not found:
        raise HTTPException(404)
    return ToolDefinition.model_validate({**found["definition"], "enabled": found["enabled"]})


@router.get("/servers/{server}/tools/{name}")
async def tool_detail(
    organization_id: UUID,
    workspace_id: UUID,
    server: ServerID,
    name: ToolName,
    database: GatewayDatabase,
    principal: Authenticated,
) -> ToolDefinition:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.VIEW_MCP,
    ) as (session, _):
        await workspace(session, organization_id, workspace_id)
        return await effective_tool(session, workspace_id, server, name)


@router.patch("/servers/{server}/tools/{name}")
async def policy(
    organization_id: UUID,
    workspace_id: UUID,
    server: ServerID,
    name: ToolName,
    body: ToolPermission,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> ToolDefinition:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.MANAGE_MCP,
        write=True,
    ) as (session, _):
        await workspace(session, organization_id, workspace_id)
        definition = await effective_tool(session, workspace_id, server, name)
        await execute(
            session,
            """
            INSERT INTO nexus_mcp.policies
                (organization_id,workspace_id,server,tool,enabled,fingerprint)
              VALUES (:org,:space,:server,:tool,:enabled,:fingerprint)
            ON CONFLICT (workspace_id,server,tool) DO UPDATE SET
              enabled=EXCLUDED.enabled,fingerprint=EXCLUDED.fingerprint
        """,
            org=organization_id,
            space=workspace_id,
            server=server.value,
            tool=name,
            enabled=body.enabled,
            fingerprint=definition.fingerprint,
        )
        await audit(
            session,
            request,
            "mcp.policy_changed",
            actor=principal.user_id,
            organization=organization_id,
            target=workspace_id,
        )
        return definition.model_copy(update={"enabled": body.enabled})


@router.post("/servers/{server}/tools/{name}/invoke")
async def invoke(
    organization_id: UUID,
    workspace_id: UUID,
    server: ServerID,
    name: ToolName,
    body: ToolInput,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> Invocation:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.INVOKE_MCP,
    ) as (session, _):
        await workspace(session, organization_id, workspace_id)
        definition = await effective_tool(session, workspace_id, server, name)
        override = await row(
            session,
            """
            SELECT enabled FROM nexus_mcp.server_policies
            WHERE workspace_id=:space AND server=:server
        """,
            space=workspace_id,
            server=server.value,
        )
    start = monotonic()
    occurred = datetime.now(UTC)
    invocation = uuid4()
    scope = Scope(
        organization_id=organization_id,
        workspace_id=workspace_id,
        actor_id=principal.user_id,
        request_id=request.state.request_id,
    )
    destination = target(server)
    error = result = None
    try:
        if not definition.enabled or (override and not override["enabled"]):
            raise CallFailure(Failure.DENIED, "This tool is disabled in this workspace.")
        if definition.fingerprint != body.fingerprint:
            raise CallFailure(Failure.SCHEMA_CHANGED, "Discover and review the new schema.")
        if destination is None:
            raise CallFailure(Failure.UNAVAILABLE, "This MCP server has no configured connection.")
        result = await request.app.state.mcp.invoke(
            server,
            destination,
            issue(server, destination.key, "gateway", scope, name, invocation=invocation),
            name,
            body.arguments,
            definition.fingerprint,
        )
    except CallFailure as failure:
        error = ToolError(category=failure.category, message=str(failure))
    usage = Usage(
        id=invocation,
        server=server,
        tool=name,
        fingerprint=definition.fingerprint,
        actor_id=principal.user_id,
        request_id=scope.request_id,
        occurred_at=occurred,
        duration_ms=int((monotonic() - start) * 1000),
        category=error.category if error else None,
    )
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.INVOKE_MCP,
    ) as (session, _):
        await execute(
            session,
            """
            INSERT INTO nexus_mcp.invocations
                (id,organization_id,workspace_id,actor_id,server,tool,fingerprint,
                 request_id,occurred_at,duration_ms,category)
            VALUES (:id,:org,:space,:actor,:server,:tool,:fingerprint,
              :request,:occurred,:duration,:category)
        """,
            id=usage.id,
            org=organization_id,
            space=workspace_id,
            actor=principal.user_id,
            server=server.value,
            tool=name,
            fingerprint=usage.fingerprint,
            request=UUID(scope.request_id),
            occurred=occurred,
            duration=usage.duration_ms,
            category=usage.category,
        )
        if usage.category in {Failure.UNAVAILABLE, Failure.TIMEOUT, Failure.SCHEMA_CHANGED}:
            await execute(
                session,
                """
                UPDATE nexus_mcp.servers SET available=false,observed_at=clock_timestamp()
                WHERE id=:server
            """,
                server=server.value,
            )
        if usage.category == Failure.DENIED:
            await audit(
                session,
                request,
                "mcp.invocation_denied",
                actor=principal.user_id,
                organization=organization_id,
                target=invocation,
                denied=True,
            )
    return Invocation(usage=usage, output=result, error=error)


@router.get("/history")
async def history(
    organization_id: UUID,
    workspace_id: UUID,
    database: GatewayDatabase,
    principal: Authenticated,
    limit: Limit = 20,
    offset: Offset = 0,
    execution_id: UUID | None = None,
) -> list[Usage]:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.VIEW_MCP,
    ) as (session, _):
        await workspace(session, organization_id, workspace_id)
        result = await rows(
            session,
            f"""
            SELECT {HISTORY} FROM nexus_mcp.invocations WHERE organization_id=:org
              AND workspace_id=:space
              AND (CAST(:execution AS uuid) IS NULL OR execution_id=:execution)
            ORDER BY occurred_at DESC,id DESC LIMIT :limit OFFSET :offset
        """,
            org=organization_id,
            space=workspace_id,
            limit=limit,
            offset=offset,
            execution=execution_id,
        )
        return [Usage.model_validate(item) for item in result]


@router.get("/datasets")
async def datasets(
    organization_id: UUID,
    workspace_id: UUID,
    database: GatewayDatabase,
    principal: Authenticated,
    limit: Limit = 20,
    offset: Offset = 0,
) -> list[Dataset]:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.VIEW_MCP,
    ) as (session, _):
        await workspace(session, organization_id, workspace_id)
        items = await rows(
            session,
            """
            SELECT id,name,seed,created_at FROM nexus_mcp.datasets
            WHERE organization_id=:org AND workspace_id=:space
            ORDER BY created_at DESC,id LIMIT :limit OFFSET :offset
        """,
            org=organization_id,
            space=workspace_id,
            limit=limit,
            offset=offset,
        )
        return [Dataset.model_validate(item) for item in items]


@router.post("/datasets", status_code=201)
async def create_dataset(
    organization_id: UUID,
    workspace_id: UUID,
    body: DatasetCreation,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> Dataset:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.MANAGE_MCP,
        write=True,
    ) as (session, _):
        await workspace(session, organization_id, workspace_id)
        if len(body.name.strip()) < 3:
            raise HTTPException(422)
        count = await row(
            session,
            """
            SELECT count(*) AS count FROM nexus_mcp.datasets
            WHERE organization_id=:org AND workspace_id=:space
        """,
            org=organization_id,
            space=workspace_id,
        )
        if count["count"] >= 10:
            raise HTTPException(409)
        dataset = uuid4()
        item = await row(
            session,
            """
            INSERT INTO nexus_mcp.datasets (id,organization_id,workspace_id,name,seed)
            VALUES (:id,:org,:space,:name,:seed) RETURNING id,name,seed,created_at
        """,
            id=dataset,
            org=organization_id,
            space=workspace_id,
            name=body.name.strip(),
            seed=SEED,
        )
        await populate(session, dataset, organization_id, records(1 if body.size == "small" else 8))
        await audit(
            session,
            request,
            "mcp.dataset_generated",
            actor=principal.user_id,
            organization=organization_id,
            target=dataset,
        )
        return Dataset.model_validate(item)


@router.get("/documents")
async def list_documents(
    organization_id: UUID,
    workspace_id: UUID,
    database: GatewayDatabase,
    principal: Authenticated,
    limit: Limit = 20,
    offset: Offset = 0,
) -> list[Document]:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.VIEW_MCP,
    ) as (session, _):
        await workspace(session, organization_id, workspace_id)
        items = await rows(
            session,
            f"""
            SELECT {DOC_FIELDS} FROM nexus_mcp.documents
            WHERE organization_id=:org AND workspace_id=:space
            ORDER BY created_at DESC,id LIMIT :limit OFFSET :offset
        """,
            org=organization_id,
            space=workspace_id,
            limit=limit,
            offset=offset,
        )
        return [Document.model_validate(item) for item in items]


@router.get("/documents/{document_id}")
async def document(
    organization_id: UUID,
    workspace_id: UUID,
    document_id: UUID,
    database: GatewayDatabase,
    principal: Authenticated,
) -> Document:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.VIEW_MCP,
    ) as (session, _):
        await workspace(session, organization_id, workspace_id)
        item = await row(
            session,
            f"""
            SELECT {DOC_FIELDS} FROM nexus_mcp.documents
            WHERE organization_id=:org AND workspace_id=:space AND id=:id
        """,
            org=organization_id,
            space=workspace_id,
            id=document_id,
        )
        if not item:
            raise HTTPException(404)
        return Document.model_validate(item)


@router.post(
    "/documents",
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {
                    "schema": {
                        "type": "string",
                        "format": "binary",
                    }
                }
            },
        }
    },
)
async def upload(
    organization_id: UUID,
    workspace_id: UUID,
    filename: Annotated[str, Query(max_length=180)],
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> Document:
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415)
    try:
        format = documents.filename_format(filename)
    except documents.DocumentError:
        raise HTTPException(422) from None
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.INVOKE_MCP,
    ) as (session, _):
        await workspace(session, organization_id, workspace_id)
    async with request.app.state.document_slots:
        content = bytearray()
        try:
            async with asyncio.timeout(12):
                async for chunk in request.stream():
                    if len(content) + len(chunk) > MAX_UPLOAD:
                        raise HTTPException(413)
                    content.extend(chunk)
                data = bytes(content)
                await asyncio.to_thread(documents.validate_upload, format, data)
        except documents.DocumentError:
            raise HTTPException(422) from None
        except TimeoutError:
            raise HTTPException(408) from None
        identifier = uuid4()
        storage = documents.environment_storage()
        written = False
        try:
            async with authorized_tenant(
                database,
                principal,
                organization_id,
                Permission.INVOKE_MCP,
                write=True,
            ) as (session, _):
                await workspace(session, organization_id, workspace_id)
                count = await row(
                    session,
                    """
                    SELECT count(*) AS count FROM nexus_mcp.documents
                    WHERE organization_id=:org AND workspace_id=:space
                """,
                    org=organization_id,
                    space=workspace_id,
                )
                if count["count"] >= 25:
                    raise HTTPException(409)
                storage.put(identifier, data)
                written = True
                item = await row(
                    session,
                    f"""
                    INSERT INTO nexus_mcp.documents
                        (id,organization_id,workspace_id,filename,format,size_bytes,sha256)
                    VALUES (:id,:org,:space,:filename,:format,:size,:sha)
                    RETURNING {DOC_FIELDS}
                """,
                    id=identifier,
                    org=organization_id,
                    space=workspace_id,
                    filename=filename,
                    format=format,
                    size=len(data),
                    sha=hashlib.sha256(data).hexdigest(),
                )
                await audit(
                    session,
                    request,
                    "mcp.document_uploaded",
                    actor=principal.user_id,
                    organization=organization_id,
                    target=identifier,
                )
        except BaseException:
            if written:
                storage.discard(identifier)
            raise
        return Document.model_validate(item)


def setup(app) -> None:
    app.state.mcp = MCPClient()
    app.state.document_slots = asyncio.Semaphore(2)
