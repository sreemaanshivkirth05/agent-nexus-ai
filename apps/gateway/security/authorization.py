from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from enum import StrEnum
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from apps.gateway.security.guards import Principal
from apps.gateway.security.store import execute, lock, row, set_tenant
from shared.database.connection import Database

ORG_LOCK = 1204


class Permission(StrEnum):
    VIEW_ORG = "organization.view"
    EDIT_ORG = "organization.edit"
    MANAGE_MEMBERS = "membership.manage"
    MANAGE_ROLES = "roles.manage"
    VIEW_WORKSPACE = "workspace.view"
    EDIT_WORKSPACE = "workspace.edit"
    VIEW_AUDIT = "audit.view"
    TRANSFER_OWNER = "organization.transfer_owner"
    VIEW_EXECUTION = "execution.view"
    MANAGE_EXECUTION = "execution.manage"
    VIEW_MCP = "mcp.view"
    INVOKE_MCP = "mcp.invoke"
    MANAGE_MCP = "mcp.manage"


READ = frozenset(
    {Permission.VIEW_ORG, Permission.VIEW_WORKSPACE, Permission.VIEW_EXECUTION, Permission.VIEW_MCP}
)
MEMBER = READ | {Permission.EDIT_WORKSPACE, Permission.MANAGE_EXECUTION, Permission.INVOKE_MCP}
ADMIN = MEMBER | {
    Permission.EDIT_ORG,
    Permission.MANAGE_MEMBERS,
    Permission.MANAGE_ROLES,
    Permission.VIEW_AUDIT,
    Permission.MANAGE_MCP,
}
PERMISSIONS = {
    "owner": ADMIN | {Permission.TRANSFER_OWNER},
    "admin": ADMIN,
    "member": MEMBER,
    "viewer": READ,
}
MANAGEABLE = {
    "owner": frozenset({"admin", "member", "viewer"}),
    "admin": frozenset({"member", "viewer"}),
}


def allowed(role: str | None, permission: Permission) -> bool:
    return permission in PERMISSIONS.get(role, ())


def require_manageable(actor_role: str, *roles: str) -> None:
    if not all(role in MANAGEABLE.get(actor_role, ()) for role in roles):
        raise HTTPException(status_code=403)


@asynccontextmanager
async def authorized_tenant(
    database: Database,
    principal: Principal,
    organization_id: UUID,
    permission: Permission,
    *,
    write: bool = False,
) -> AsyncIterator[tuple[AsyncSession, str]]:
    if organization_id.int == 0:
        raise HTTPException(status_code=404)
    async with database.sessions.begin() as session:
        if write:
            await lock(session, organization_id, domain=ORG_LOCK)
        else:
            await execute(
                session,
                "SELECT pg_advisory_xact_lock_shared(hashtextextended(:resource, :domain))",
                resource=str(organization_id),
                domain=ORG_LOCK,
            )
        membership = await row(
            session,
            "SELECT nexus_security.member_role(:user, :org) AS role",
            user=principal.user_id,
            org=organization_id,
        )
        role = membership["role"]
        if role is None:
            raise HTTPException(status_code=404)
        if not allowed(role, permission):
            raise HTTPException(status_code=403)
        await set_tenant(session, organization_id)
        yield session, role
