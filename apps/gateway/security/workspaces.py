from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy.exc import IntegrityError

from apps.gateway.dependencies import GatewayDatabase
from apps.gateway.security.authorization import Permission, authorized_tenant
from apps.gateway.security.guards import Authenticated
from apps.gateway.security.organizations import (
    Pagination,
    ResourceCreate,
    ResourceUpdate,
    WorkspaceView,
    conflict,
)
from apps.gateway.security.store import audit, row, rows

router = APIRouter(prefix="/api/v1/organizations/{organization_id}/workspaces", tags=["Workspaces"])


@router.post("", status_code=201)
async def create_workspace(
    organization_id: UUID,
    data: ResourceCreate,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> WorkspaceView:
    try:
        async with authorized_tenant(
            database, principal, organization_id, Permission.EDIT_WORKSPACE, write=True
        ) as (session, _):
            created = await row(
                session,
                """INSERT INTO nexus.workspaces (id, organization_id, slug, name)
                   VALUES (:id, :org, :slug, :name)
                   RETURNING id, organization_id, slug, name, created_at""",
                id=uuid4(),
                org=organization_id,
                **data.model_dump(),
            )
            await audit(
                session,
                request,
                "workspace.created",
                actor=principal.user_id,
                organization=organization_id,
                target=created["id"],
            )
    except IntegrityError as error:
        raise conflict(error) from None
    return WorkspaceView.model_validate(created)


@router.get("")
async def list_workspaces(
    organization_id: UUID, database: GatewayDatabase, principal: Authenticated, page: Pagination
) -> list[WorkspaceView]:
    async with authorized_tenant(
        database, principal, organization_id, Permission.VIEW_WORKSPACE
    ) as (session, _):
        items = await rows(
            session,
            """SELECT id, organization_id, slug, name, created_at FROM nexus.workspaces
                        WHERE organization_id = :org
                        ORDER BY created_at, id LIMIT :limit OFFSET :offset""",
            org=organization_id,
            **page.model_dump(),
        )
    return [WorkspaceView.model_validate(item) for item in items]


@router.get("/{workspace_id}")
async def get_workspace(
    organization_id: UUID, workspace_id: UUID, database: GatewayDatabase, principal: Authenticated
) -> WorkspaceView:
    async with authorized_tenant(
        database, principal, organization_id, Permission.VIEW_WORKSPACE
    ) as (session, _):
        workspace = await row(
            session,
            """SELECT id, organization_id, slug, name, created_at FROM nexus.workspaces
                         WHERE organization_id = :org AND id = :id""",
            org=organization_id,
            id=workspace_id,
        )
        if workspace is None:
            raise HTTPException(status_code=404)
    return WorkspaceView.model_validate(workspace)


@router.patch("/{workspace_id}")
async def update_workspace(
    organization_id: UUID,
    workspace_id: UUID,
    data: ResourceUpdate,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> WorkspaceView:
    try:
        async with authorized_tenant(
            database, principal, organization_id, Permission.EDIT_WORKSPACE, write=True
        ) as (session, _):
            updated = await row(
                session,
                """UPDATE nexus.workspaces
                   SET slug = coalesce(:slug, slug), name = coalesce(:name, name)
                   WHERE organization_id = :org AND id = :id
                   RETURNING id, organization_id, slug, name, created_at""",
                org=organization_id,
                id=workspace_id,
                **data.model_dump(),
            )
            if updated is None:
                raise HTTPException(status_code=404)
            await audit(
                session,
                request,
                "workspace.updated",
                actor=principal.user_id,
                organization=organization_id,
                target=workspace_id,
            )
    except IntegrityError as error:
        raise conflict(error) from None
    return WorkspaceView.model_validate(updated)
