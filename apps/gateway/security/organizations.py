from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, SecretStr, StringConstraints, model_validator
from sqlalchemy.exc import IntegrityError

from apps.gateway.dependencies import GatewayDatabase
from apps.gateway.security.auth import Input
from apps.gateway.security.authorization import (
    ORG_LOCK,
    Permission,
    authorized_tenant,
    require_manageable,
)
from apps.gateway.security.guards import Authenticated
from apps.gateway.security.store import audit, execute, lock, row, rows, set_tenant
from apps.gateway.security.tokens import digest_secret, new_secret

router = APIRouter(prefix="/api/v1", tags=["Organizations"])
Slug = Annotated[
    str,
    StringConstraints(
        strict=True, min_length=1, max_length=80, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$"
    ),
]
Name = Annotated[
    str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=160)
]
AssignedRole = Literal["admin", "member", "viewer"]
Role = Literal["owner", "admin", "member", "viewer"]


class Page(BaseModel):
    limit: Annotated[int, Query(ge=1, le=100)] = 25
    offset: Annotated[int, Query(ge=0, le=10000)] = 0


def pagination(
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> Page:
    return Page(limit=limit, offset=offset)


Pagination = Annotated[Page, Depends(pagination)]


class ResourceCreate(Input):
    slug: Slug
    name: Name


class ResourceUpdate(Input):
    slug: Slug | None = None
    name: Name | None = None

    @model_validator(mode="after")
    def has_update(self) -> "ResourceUpdate":
        if not self.model_fields_set or any(
            getattr(self, field) is None for field in self.model_fields_set
        ):
            raise ValueError("Supply at least one non-null change.")
        return self


class OrganizationView(BaseModel):
    id: UUID
    slug: str
    name: str
    created_at: datetime


class OrganizationAccess(BaseModel):
    role: Role


class WorkspaceView(OrganizationView):
    organization_id: UUID


class MemberView(BaseModel):
    user_id: UUID
    role: Role
    active: bool
    created_at: datetime


class AssignRole(Input):
    role: AssignedRole


class Invite(AssignRole):
    intended_user_id: UUID


class InvitationView(BaseModel):
    id: UUID
    intended_user_id: UUID
    role: AssignedRole
    expires_at: datetime
    development_token: str


class InvitationSummary(BaseModel):
    id: UUID
    intended_user_id: UUID
    role: AssignedRole
    expires_at: datetime
    status: Literal["pending", "expired", "accepted", "revoked"]


class AcceptInvitation(Input):
    token: Annotated[SecretStr, Field(min_length=1, max_length=128)]


class OwnershipTransfer(Input):
    user_id: UUID


class AuditView(BaseModel):
    id: UUID
    event_type: str
    occurred_at: datetime
    actor_id: UUID | None
    organization_id: UUID
    target_id: UUID | None
    outcome: Literal["success", "denied"]
    request_id: UUID
    metadata: dict


def conflict(error: IntegrityError) -> HTTPException:
    if error.orig.sqlstate == "23505":
        return HTTPException(status_code=409)
    raise error


@router.post("/organizations", status_code=201)
async def create_organization(
    data: ResourceCreate, request: Request, database: GatewayDatabase, principal: Authenticated
) -> OrganizationView:
    organization_id = uuid4()
    try:
        async with database.sessions.begin() as session:
            created = await row(
                session,
                """SELECT nexus_security.create_organization(
                       :id, :owner, :membership, :slug, :name
                   ) AS id""",
                id=organization_id,
                owner=principal.user_id,
                membership=uuid4(),
                **data.model_dump(),
            )
            if created["id"] != organization_id:
                raise HTTPException(status_code=403)
            await set_tenant(session, organization_id)
            org = await row(
                session,
                "SELECT id, slug, name, created_at FROM nexus.organizations WHERE id = :id",
                id=organization_id,
            )
            await audit(
                session,
                request,
                "organization.created",
                actor=principal.user_id,
                organization=organization_id,
                target=organization_id,
            )
    except IntegrityError as error:
        raise conflict(error) from None
    return OrganizationView.model_validate(org)


@router.get("/organizations")
async def list_organizations(
    database: GatewayDatabase, principal: Authenticated, page: Pagination
) -> list[OrganizationView]:
    async with database.sessions.begin() as session:
        items = await rows(
            session,
            "SELECT * FROM nexus_security.organizations_for(:user, :limit, :offset)",
            user=principal.user_id,
            **page.model_dump(),
        )
    return [OrganizationView.model_validate(item) for item in items]


@router.get("/organizations/{organization_id}")
async def get_organization(
    organization_id: UUID, database: GatewayDatabase, principal: Authenticated
) -> OrganizationView:
    async with authorized_tenant(database, principal, organization_id, Permission.VIEW_ORG) as (
        session,
        _,
    ):
        org = await row(
            session,
            "SELECT id, slug, name, created_at FROM nexus.organizations WHERE id = :id",
            id=organization_id,
        )
    return OrganizationView.model_validate(org)


@router.patch("/organizations/{organization_id}")
async def update_organization(
    organization_id: UUID,
    data: ResourceUpdate,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> OrganizationView:
    try:
        async with authorized_tenant(
            database, principal, organization_id, Permission.EDIT_ORG, write=True
        ) as (session, _):
            updated = await row(
                session,
                """UPDATE nexus.organizations SET slug = coalesce(:slug, slug),
                       name = coalesce(:name, name) WHERE id = :id
                   RETURNING id, slug, name, created_at""",
                id=organization_id,
                **data.model_dump(),
            )
            await audit(
                session,
                request,
                "organization.updated",
                actor=principal.user_id,
                organization=organization_id,
                target=organization_id,
            )
    except IntegrityError as error:
        raise conflict(error) from None
    return OrganizationView.model_validate(updated)


@router.get("/organizations/{organization_id}/access")
async def organization_access(
    organization_id: UUID, database: GatewayDatabase, principal: Authenticated
) -> OrganizationAccess:
    async with authorized_tenant(database, principal, organization_id, Permission.VIEW_ORG) as (
        _,
        role,
    ):
        return OrganizationAccess.model_validate({"role": role})


@router.get("/organizations/{organization_id}/members")
async def list_members(
    organization_id: UUID, database: GatewayDatabase, principal: Authenticated, page: Pagination
) -> list[MemberView]:
    async with authorized_tenant(
        database, principal, organization_id, Permission.MANAGE_MEMBERS
    ) as (session, _):
        items = await rows(
            session,
            """SELECT user_id, role, active, created_at FROM nexus.memberships
                        WHERE organization_id = :org
                        ORDER BY created_at, id LIMIT :limit OFFSET :offset""",
            org=organization_id,
            **page.model_dump(),
        )
    return [MemberView.model_validate(item) for item in items]


@router.get("/organizations/{organization_id}/invitations")
async def list_invitations(
    organization_id: UUID, database: GatewayDatabase, principal: Authenticated, page: Pagination
) -> list[InvitationSummary]:
    async with authorized_tenant(
        database, principal, organization_id, Permission.MANAGE_MEMBERS
    ) as (session, _):
        items = await rows(
            session,
            """SELECT id, intended_user_id, role, expires_at,
                      CASE WHEN revoked_at IS NOT NULL THEN 'revoked'
                           WHEN accepted_at IS NOT NULL THEN 'accepted'
                           WHEN expires_at <= clock_timestamp() THEN 'expired'
                           ELSE 'pending' END AS status
               FROM nexus_security.invitations WHERE organization_id = :org
               ORDER BY created_at DESC, id DESC LIMIT :limit OFFSET :offset""",
            org=organization_id,
            **page.model_dump(),
        )
    return [InvitationSummary.model_validate(item) for item in items]


@router.post("/organizations/{organization_id}/invitations", status_code=201)
async def invite_member(
    organization_id: UUID,
    data: Invite,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> InvitationView:
    async with authorized_tenant(
        database, principal, organization_id, Permission.MANAGE_MEMBERS, write=True
    ) as (session, role):
        require_manageable(role, data.role)
        if not request.app.state.settings.auth_dev_invitations:
            raise HTTPException(status_code=503)
        target = await row(
            session,
            "SELECT nexus_security.active_username(:id) AS username",
            id=data.intended_user_id,
        )
        if target["username"] is None:
            raise HTTPException(status_code=404)
        existing = await row(
            session,
            """SELECT id FROM nexus.memberships WHERE organization_id = :org
                        AND user_id = :user""",
            org=organization_id,
            user=data.intended_user_id,
        )
        if existing:
            raise HTTPException(status_code=409)
        pending = await row(
            session,
            """SELECT id, role FROM nexus_security.invitations WHERE organization_id = :org
               AND intended_user_id = :user AND accepted_at IS NULL AND revoked_at IS NULL""",
            org=organization_id,
            user=data.intended_user_id,
        )
        if pending:
            require_manageable(role, pending["role"])
            await execute(
                session,
                "UPDATE nexus_security.invitations SET revoked_at = now() WHERE id = :id",
                id=pending["id"],
            )
            await audit(
                session,
                request,
                "membership.invitation_revoked",
                actor=principal.user_id,
                organization=organization_id,
                target=pending["id"],
            )
        secret = new_secret()
        invitation = await row(
            session,
            """INSERT INTO nexus_security.invitations
                   (id, organization_id, intended_user_id, role, digest, expires_at)
               VALUES (:id, :org, :user, :role, :digest, now() + interval '24 hours')
               RETURNING id, intended_user_id, role, expires_at""",
            id=uuid4(),
            org=organization_id,
            user=data.intended_user_id,
            role=data.role,
            digest=digest_secret(secret),
        )
        await audit(
            session,
            request,
            "membership.invited",
            actor=principal.user_id,
            organization=organization_id,
            target=invitation["id"],
        )
    return InvitationView.model_validate({**invitation, "development_token": secret})


@router.post("/invitations/accept", status_code=200)
async def accept_invitation(
    data: AcceptInvitation, request: Request, database: GatewayDatabase, principal: Authenticated
) -> MemberView:
    digest = digest_secret(data.token.get_secret_value())
    if digest is None:
        raise HTTPException(status_code=404)
    try:
        async with database.sessions.begin() as session:
            eligible = await row(
                session,
                "SELECT nexus_security.invitation_org(:digest, :user) AS org",
                digest=digest,
                user=principal.user_id,
            )
            organization_id = eligible["org"]
            if organization_id is None:
                raise HTTPException(status_code=404)
            await lock(session, organization_id, domain=ORG_LOCK)
            # Recheck the bound identity and one-time grant under the organization lock.
            approved = await row(
                session,
                """SELECT nexus_security.invitation_org(:digest, :user) AS org,
                          nexus_security.active_username(:user) AS username""",
                digest=digest,
                user=principal.user_id,
            )
            if approved["org"] != organization_id or approved["username"] is None:
                raise HTTPException(status_code=404)
            await set_tenant(session, organization_id)
            invitation = await row(
                session,
                """UPDATE nexus_security.invitations SET accepted_at = clock_timestamp()
                   WHERE digest = :digest AND intended_user_id = :user AND accepted_at IS NULL
                     AND revoked_at IS NULL AND expires_at > clock_timestamp()
                   RETURNING id, role""",
                digest=digest,
                user=principal.user_id,
            )
            if invitation is None:
                raise HTTPException(status_code=404)
            membership = await row(
                session,
                """INSERT INTO nexus.memberships (id, organization_id, user_id, role)
                   VALUES (:id, :org, :user, :role) RETURNING user_id, role, active, created_at""",
                id=uuid4(),
                org=organization_id,
                user=principal.user_id,
                role=invitation["role"],
            )
            await audit(
                session,
                request,
                "membership.invitation_accepted",
                actor=principal.user_id,
                organization=organization_id,
                target=invitation["id"],
            )
    except IntegrityError as error:
        raise conflict(error) from None
    return MemberView.model_validate(membership)


@router.delete("/organizations/{organization_id}/invitations/{invitation_id}", status_code=204)
async def revoke_invitation(
    organization_id: UUID,
    invitation_id: UUID,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> None:
    async with authorized_tenant(
        database, principal, organization_id, Permission.MANAGE_MEMBERS, write=True
    ) as (session, role):
        existing = await row(
            session,
            """SELECT role FROM nexus_security.invitations WHERE id = :id
                        AND revoked_at IS NULL AND accepted_at IS NULL""",
            id=invitation_id,
        )
        if not existing:
            raise HTTPException(status_code=404)
        require_manageable(role, existing["role"])
        await execute(
            session,
            "UPDATE nexus_security.invitations SET revoked_at = now() WHERE id = :id",
            id=invitation_id,
        )
        await audit(
            session,
            request,
            "membership.invitation_revoked",
            actor=principal.user_id,
            organization=organization_id,
            target=invitation_id,
        )


@router.patch("/organizations/{organization_id}/members/{user_id}")
async def update_role(
    organization_id: UUID,
    user_id: UUID,
    data: AssignRole,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> MemberView:
    async with authorized_tenant(
        database, principal, organization_id, Permission.MANAGE_ROLES, write=True
    ) as (session, role):
        current = await row(
            session,
            "SELECT role FROM nexus.memberships WHERE organization_id = :org AND user_id = :user",
            org=organization_id,
            user=user_id,
        )
        if current is None:
            raise HTTPException(status_code=404)
        require_manageable(role, current["role"], data.role)
        if user_id == principal.user_id:
            raise HTTPException(status_code=403)
        updated = await row(
            session,
            """UPDATE nexus.memberships SET role = :role WHERE organization_id = :org
                        AND user_id = :user RETURNING user_id, role, active, created_at""",
            org=organization_id,
            user=user_id,
            role=data.role,
        )
        await audit(
            session,
            request,
            "membership.role_changed",
            actor=principal.user_id,
            organization=organization_id,
            target=user_id,
        )
    return MemberView.model_validate(updated)


@router.delete("/organizations/{organization_id}/members/{user_id}", status_code=204)
async def remove_member(
    organization_id: UUID,
    user_id: UUID,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> None:
    async with authorized_tenant(
        database, principal, organization_id, Permission.MANAGE_MEMBERS, write=True
    ) as (session, role):
        current = await row(
            session,
            "SELECT role FROM nexus.memberships WHERE organization_id = :org AND user_id = :user",
            org=organization_id,
            user=user_id,
        )
        if current is None:
            raise HTTPException(status_code=404)
        require_manageable(role, current["role"])
        await execute(
            session,
            "DELETE FROM nexus.memberships WHERE organization_id = :org AND user_id = :user",
            org=organization_id,
            user=user_id,
        )
        await audit(
            session,
            request,
            "membership.removed",
            actor=principal.user_id,
            organization=organization_id,
            target=user_id,
        )


@router.post("/organizations/{organization_id}/leave", status_code=204)
async def leave(
    organization_id: UUID, request: Request, database: GatewayDatabase, principal: Authenticated
) -> None:
    async with authorized_tenant(
        database, principal, organization_id, Permission.VIEW_ORG, write=True
    ) as (session, role):
        if role == "owner":
            raise HTTPException(status_code=409)
        await execute(
            session,
            "DELETE FROM nexus.memberships WHERE organization_id = :org AND user_id = :user",
            org=organization_id,
            user=principal.user_id,
        )
        await audit(
            session,
            request,
            "membership.left",
            actor=principal.user_id,
            organization=organization_id,
            target=principal.user_id,
        )


@router.post("/organizations/{organization_id}/transfer-ownership", status_code=204)
async def transfer_ownership(
    organization_id: UUID,
    data: OwnershipTransfer,
    request: Request,
    database: GatewayDatabase,
    principal: Authenticated,
) -> None:
    async with authorized_tenant(
        database, principal, organization_id, Permission.TRANSFER_OWNER, write=True
    ) as (session, _):
        candidate = await row(
            session,
            "SELECT nexus_security.member_role(:user, :org) AS role",
            user=data.user_id,
            org=organization_id,
        )
        if candidate["role"] not in {"admin", "member", "viewer"}:
            raise HTTPException(status_code=409)
        await execute(
            session,
            """UPDATE nexus.memberships SET role = 'admin'
                        WHERE organization_id = :org AND user_id = :user""",
            org=organization_id,
            user=principal.user_id,
        )
        await execute(
            session,
            """UPDATE nexus.memberships SET role = 'owner'
                        WHERE organization_id = :org AND user_id = :user""",
            org=organization_id,
            user=data.user_id,
        )
        await audit(
            session,
            request,
            "organization.ownership_transferred",
            actor=principal.user_id,
            organization=organization_id,
            target=data.user_id,
        )


@router.get("/organizations/{organization_id}/audit-events")
async def audit_history(
    organization_id: UUID, database: GatewayDatabase, principal: Authenticated, page: Pagination
) -> list[AuditView]:
    async with authorized_tenant(database, principal, organization_id, Permission.VIEW_AUDIT) as (
        session,
        _,
    ):
        items = await rows(
            session,
            """SELECT id, event_type, occurred_at, actor_id, organization_id, target_id,
                               outcome, request_id, metadata
                        FROM nexus_security.audit_events WHERE organization_id = :org
                        ORDER BY occurred_at DESC, id DESC LIMIT :limit OFFSET :offset""",
            org=organization_id,
            **page.model_dump(),
        )
    return [AuditView.model_validate(item) for item in items]
