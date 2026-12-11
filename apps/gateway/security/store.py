from typing import Any
from uuid import UUID, uuid4

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def row(session: AsyncSession, sql: str, **params: Any) -> dict | None:
    result = (await session.execute(text(sql), params)).mappings().one_or_none()
    return dict(result) if result is not None else None


async def rows(session: AsyncSession, sql: str, **params: Any) -> list[dict]:
    result = await session.execute(text(sql), params)
    return [dict(item) for item in result.mappings()]


async def execute(session: AsyncSession, sql: str, **params: Any) -> None:
    await session.execute(text(sql), params)


async def lock(session: AsyncSession, resource_id: UUID, *, domain: int) -> None:
    await execute(
        session,
        "SELECT pg_advisory_xact_lock(hashtextextended(:resource, :domain))",
        resource=str(resource_id),
        domain=domain,
    )


async def set_tenant(session: AsyncSession, organization_id: UUID) -> None:
    await execute(
        session, "SELECT set_config('nexus.tenant_id', :tenant, true)", tenant=str(organization_id)
    )


async def audit(
    session: AsyncSession,
    request: Request,
    event: str,
    *,
    actor: UUID | None = None,
    organization: UUID | None = None,
    target: UUID | None = None,
    denied: bool = False,
) -> None:
    await execute(
        session,
        """INSERT INTO nexus_security.audit_events
            (id, event_type, actor_id, organization_id, target_id, request_id, outcome)
            VALUES (:id, :event, :actor, :org, :target, :request, :outcome)""",
        id=uuid4(),
        event=event,
        actor=actor,
        org=organization,
        target=target,
        request=UUID(request.state.request_id),
        outcome="denied" if denied else "success",
    )
