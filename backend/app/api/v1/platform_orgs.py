"""GET /platform/orgs, POST /platform/orgs/{org_id}/approve and /suspend (contract §5)."""

import uuid

from fastapi import APIRouter

from app.api.access import PlatformAdminDep
from app.api.deps import SessionDep
from app.api.pagination import Page, PageParamsDep
from app.db.enums import OrgStatus
from app.schemas.org import SuspendIn, org_out
from app.schemas.user import Org
from app.services import orgs as orgs_service

router = APIRouter(prefix="/platform/orgs", tags=["platform"])


@router.get("", response_model=Page[Org])
async def list_orgs(
    principal: PlatformAdminDep,
    session: SessionDep,
    params: PageParamsDep,
    status: OrgStatus | None = None,
) -> Page[Org]:
    orgs, next_cursor = await orgs_service.list_orgs(session, status, params)
    return Page[Org](items=[org_out(org) for org in orgs], next_cursor=next_cursor)


@router.post("/{org_id}/approve", response_model=Org)
async def approve_org(principal: PlatformAdminDep, session: SessionDep, org_id: uuid.UUID) -> Org:
    return org_out(await orgs_service.approve_org(session, principal, org_id))


@router.post("/{org_id}/suspend", response_model=Org)
async def suspend_org(
    principal: PlatformAdminDep, session: SessionDep, org_id: uuid.UUID, body: SuspendIn
) -> Org:
    return org_out(await orgs_service.suspend_org(session, principal, org_id, body.reason))
