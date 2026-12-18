from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from apps.gateway.dependencies import GatewayDatabase
from apps.gateway.security.authorization import Permission, authorized_tenant
from apps.gateway.security.guards import Authenticated
from apps.gateway.security.organizations import Pagination
from apps.gateway.security.store import audit, execute, lock, row, rows
from shared.agent.contracts import (
    ACTIVE,
    AGENTS,
    AgentIdentity,
    Availability,
    Cancellation,
    Capability,
    Clarification,
    EventPayload,
    ExecutionEvent,
    ExecutionState,
    ExecutionView,
    Ownership,
    RuntimeStatus,
    TaskRequest,
    TaskSubmission,
)

registry = APIRouter(prefix="/api/v1", tags=["Agents"])
executions = APIRouter(
    prefix="/api/v1/organizations/{organization_id}/workspaces/{workspace_id}/executions",
    tags=["Executions"],
)
VIEW = """
    id, organization_id, workspace_id, actor_id, objective, state, provider, request_id,
    created_at, updated_at, started_at, finished_at, result
"""


async def status(session: AsyncSession) -> RuntimeStatus:
    # The optional worker integration must not affect gateway liveness or older deployments.
    supported = await row(session, "SELECT to_regnamespace('nexus_agents') IS NOT NULL AS enabled")
    if not supported["enabled"]:
        return RuntimeStatus(availability=Availability.NOT_CONFIGURED)
    saved = await row(
        session, "SELECT provider,model_name,model_available,checked_at FROM nexus_agents.heartbeat"
    )
    if saved is None:
        return RuntimeStatus(availability=Availability.NOT_CONFIGURED)
    fresh = saved["checked_at"] >= datetime.now(UTC) - timedelta(seconds=12)
    return RuntimeStatus(
        availability=Availability.AVAILABLE if fresh else Availability.UNAVAILABLE,
        **{**saved, "model_available": fresh and saved["model_available"]},
    )


@registry.get("/agent-runtime")
async def agent_runtime(database: GatewayDatabase, principal: Authenticated) -> RuntimeStatus:
    async with database.sessions.begin() as session:
        return await status(session)


def agent_list(runtime: RuntimeStatus) -> list[AgentIdentity]:
    return [
        AgentIdentity(
            id=agent,
            name=name,
            responsibilities=responsibility,
            capabilities=tuple(Capability),
            availability=(
                Availability.UNAVAILABLE
                if runtime.availability == Availability.AVAILABLE and not runtime.model_available
                else runtime.availability
            ),
            provider=runtime.provider,
        )
        for agent, name, responsibility in AGENTS
    ]


@registry.get("/agents")
async def list_agents(database: GatewayDatabase, principal: Authenticated) -> list[AgentIdentity]:
    async with database.sessions.begin() as session:
        return agent_list(await status(session))


@registry.get("/agents/{agent_id}")
async def get_agent(
    agent_id: str, database: GatewayDatabase, principal: Authenticated
) -> AgentIdentity:
    async with database.sessions.begin() as session:
        for agent in agent_list(await status(session)):
            if agent.id == agent_id:
                return agent
    raise HTTPException(status_code=404)


async def workspace(session: AsyncSession, org: UUID, space: UUID) -> dict:
    item = await row(
        session,
        "SELECT id,slug,name FROM nexus.workspaces WHERE id=:space AND organization_id=:org",
        org=org,
        space=space,
    )
    if item is None:
        raise HTTPException(status_code=404)
    return item


async def execution(
    session: AsyncSession, org: UUID, space: UUID, run: UUID, *, write=False
) -> dict:
    ending = " FOR UPDATE" if write else ""
    item = await row(
        session,
        f"SELECT {VIEW} FROM nexus_agents.runs "
        f"WHERE organization_id=:org AND workspace_id=:space AND id=:run{ending}",
        org=org,
        space=space,
        run=run,
    )
    if item is None:
        raise HTTPException(status_code=404)
    return item


async def event(session: AsyncSession, run: UUID, org: UUID, message: EventPayload) -> None:
    await execute(
        session,
        "INSERT INTO nexus_agents.events (execution_id,organization_id,payload) "
        "VALUES (:run,:org,CAST(:payload AS jsonb))",
        run=run,
        org=org,
        payload=message.model_dump_json(),
    )


@executions.post("", status_code=202, responses={200: {"model": ExecutionView}})
async def submit(
    organization_id: UUID,
    workspace_id: UUID,
    values: TaskSubmission,
    request: Request,
    response: Response,
    database: GatewayDatabase,
    principal: Authenticated,
) -> ExecutionView:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.MANAGE_EXECUTION,
        write=True,
    ) as (session, _):
        snapshot = await workspace(session, organization_id, workspace_id)
        existing = await row(
            session,
            f"SELECT {VIEW}, payload->'task' AS submitted FROM nexus_agents.runs "
            "WHERE organization_id=:org AND workspace_id=:space AND actor_id=:actor "
            "AND idempotency_key=:key",
            org=organization_id,
            space=workspace_id,
            actor=principal.user_id,
            key=values.idempotency_key,
        )
        if existing:
            if existing.pop("submitted") != values.model_dump(mode="json"):
                raise HTTPException(status_code=409)
            response.status_code = 200
            return ExecutionView.model_validate(existing)
        runtime = await status(session)
        if runtime.availability != Availability.AVAILABLE or not runtime.model_available:
            raise HTTPException(status_code=503)
        await lock(session, principal.user_id, domain=1355)
        counters = await row(
            session,
            "SELECT count(*) AS organization_count, nexus_agents.active_for(:actor) AS actor_count "
            "FROM nexus_agents.runs WHERE organization_id=:org AND finished_at IS NULL "
            "AND deadline_at>clock_timestamp()",
            org=organization_id,
            actor=principal.user_id,
        )
        if counters["organization_count"] >= 4 or counters["actor_count"] >= 2:
            raise HTTPException(status_code=429, headers={"Retry-After": "5"})
        run = uuid4()
        task = TaskRequest(
            execution_id=run,
            owner=Ownership(
                organization_id=organization_id,
                workspace_id=workspace_id,
                actor_id=principal.user_id,
            ),
            task=values,
            workspace=snapshot,
        )
        result = await row(
            session,
            "INSERT INTO nexus_agents.runs (id,organization_id,workspace_id,actor_id,"
            "idempotency_key,request_id,objective,provider,payload) "
            "VALUES (:id,:org,:space,:actor,:key,:request_id,:objective,:provider,"
            "CAST(:data AS jsonb)) "
            f"RETURNING {VIEW}",
            id=run,
            org=organization_id,
            space=workspace_id,
            actor=principal.user_id,
            key=values.idempotency_key,
            request_id=UUID(request.state.request_id),
            objective=values.objective,
            provider=runtime.provider,
            data=task.model_dump_json(),
        )
        await event(
            session,
            run,
            organization_id,
            EventPayload(kind="queued", summary="Execution accepted into the durable queue."),
        )
        await audit(
            session,
            request,
            "execution.submitted",
            actor=principal.user_id,
            organization=organization_id,
            target=run,
        )
        return ExecutionView.model_validate(result)


@executions.get("")
async def history(
    organization_id: UUID,
    workspace_id: UUID,
    database: GatewayDatabase,
    principal: Authenticated,
    page: Pagination,
    state: ExecutionState | None = None,
) -> list[ExecutionView]:
    async with authorized_tenant(
        database, principal, organization_id, Permission.VIEW_EXECUTION
    ) as (session, _):
        await workspace(session, organization_id, workspace_id)
        result = await rows(
            session,
            f"SELECT {VIEW} FROM nexus_agents.runs WHERE organization_id=:org "
            "AND workspace_id=:space AND (CAST(:state AS text) IS NULL OR state=:state) "
            "ORDER BY created_at DESC,id DESC LIMIT :limit OFFSET :offset",
            org=organization_id,
            space=workspace_id,
            state=state,
            **page.model_dump(),
        )
        return [ExecutionView.model_validate(item) for item in result]


@executions.get("/{execution_id}")
async def details(
    organization_id: UUID,
    workspace_id: UUID,
    execution_id: UUID,
    database: GatewayDatabase,
    principal: Authenticated,
) -> ExecutionView:
    async with authorized_tenant(
        database, principal, organization_id, Permission.VIEW_EXECUTION
    ) as (session, _):
        return ExecutionView.model_validate(
            await execution(session, organization_id, workspace_id, execution_id)
        )


@executions.get("/{execution_id}/events")
async def events(
    organization_id: UUID,
    workspace_id: UUID,
    execution_id: UUID,
    database: GatewayDatabase,
    principal: Authenticated,
    after: Annotated[int, Query(ge=0, le=9_007_199_254_740_991)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ExecutionEvent]:
    async with authorized_tenant(
        database, principal, organization_id, Permission.VIEW_EXECUTION
    ) as (session, _):
        await execution(session, organization_id, workspace_id, execution_id)
        result = await rows(
            session,
            "SELECT id,occurred_at,payload FROM nexus_agents.events "
            "WHERE execution_id=:run AND organization_id=:org AND id>:after "
            "ORDER BY id LIMIT :limit",
            run=execution_id,
            org=organization_id,
            after=after,
            limit=limit,
        )
        return [
            ExecutionEvent(id=item["id"], occurred_at=item["occurred_at"], **item["payload"])
            for item in result
        ]


@executions.post("/{execution_id}/cancel")
async def cancel(
    organization_id: UUID,
    workspace_id: UUID,
    execution_id: UUID,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> Cancellation:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.MANAGE_EXECUTION,
        write=True,
    ) as (session, role):
        item = await execution(session, organization_id, workspace_id, execution_id, write=True)
        if role == "member" and item["actor_id"] != principal.user_id:
            await audit(
                session,
                request,
                "execution.denied",
                actor=principal.user_id,
                organization=organization_id,
                target=execution_id,
                denied=True,
            )
            state = None
        else:
            state = ExecutionState(item["state"])
            if state not in ACTIVE or state == ExecutionState.CANCELLING:
                return Cancellation(execution_id=execution_id, state=state)
            immediate = state in {ExecutionState.QUEUED, ExecutionState.WAITING}
            state = ExecutionState.CANCELLED if immediate else ExecutionState.CANCELLING
            await execute(
                session,
                "UPDATE nexus_agents.runs SET state=:state,updated_at=clock_timestamp(), "
                "finished_at=CASE WHEN :immediate THEN clock_timestamp() ELSE NULL END "
                "WHERE id=:run",
                state=state,
                immediate=immediate,
                run=execution_id,
            )
            await event(
                session,
                execution_id,
                organization_id,
                EventPayload(
                    kind="cancellation_requested",
                    summary="Cancellation requested by an authorized member.",
                ),
            )
            if immediate:
                await event(
                    session,
                    execution_id,
                    organization_id,
                    EventPayload(
                        kind="finished",
                        summary="Execution cancelled before another worker attempt.",
                    ),
                )
            await audit(
                session,
                request,
                "execution.cancelled" if immediate else "execution.cancel_requested",
                actor=principal.user_id,
                organization=organization_id,
                target=execution_id,
            )
    if state is None:
        raise HTTPException(status_code=403)
    return Cancellation(execution_id=execution_id, state=state)


@executions.post("/{execution_id}/clarification", status_code=202)
async def clarify(
    organization_id: UUID,
    workspace_id: UUID,
    execution_id: UUID,
    values: Clarification,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> ExecutionView:
    async with authorized_tenant(
        database,
        principal,
        organization_id,
        Permission.MANAGE_EXECUTION,
        write=True,
    ) as (session, _):
        item = await execution(session, organization_id, workspace_id, execution_id, write=True)
        if item["actor_id"] != principal.user_id:
            raise HTTPException(status_code=403)
        if item["state"] != ExecutionState.WAITING:
            raise HTTPException(status_code=409)
        updated = await row(
            session,
            "UPDATE nexus_agents.runs SET clarification=CAST(:input AS jsonb), "
            "clarification_count=1,state='queued',updated_at=clock_timestamp(), "
            "deadline_at=clock_timestamp()+interval '120 seconds' WHERE id=:run "
            f"AND clarification_count=0 AND deadline_at>clock_timestamp() RETURNING {VIEW}",
            input=values.model_dump_json(),
            run=execution_id,
        )
        if updated is None:
            raise HTTPException(status_code=409)
        await event(
            session,
            execution_id,
            organization_id,
            EventPayload(
                kind="clarification_received",
                summary="Clarification stored; the read-only task was requeued.",
            ),
        )
        await audit(
            session,
            request,
            "execution.clarified",
            actor=principal.user_id,
            organization=organization_id,
            target=execution_id,
        )
        return ExecutionView.model_validate(updated)
