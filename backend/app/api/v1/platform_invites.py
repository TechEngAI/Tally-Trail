"""GET /platform/invites, POST /platform/invites/{invite_id}/approve (contract v1.6 §7).

Bootstrap for the two-person rule: a platform admin approves an organisation's second-admin
invite while the organisation has only one admin.
"""

import uuid
from typing import Literal

from fastapi import APIRouter

from app.api.access import PlatformAdminDep
from app.api.deps import SessionDep
from app.api.pagination import Page, PageParamsDep
from app.db.enums import InviteStatus
from app.schemas.invite import InviteApprovedOut, InviteOut, invite_out
from app.services import invites as invites_service

router = APIRouter(prefix="/platform/invites", tags=["platform"])


@router.get("", response_model=Page[InviteOut])
async def list_admin_invites(
    principal: PlatformAdminDep,
    session: SessionDep,
    params: PageParamsDep,
    status: InviteStatus = InviteStatus.PROPOSED,
    role: Literal["ORG_ADMIN"] = "ORG_ADMIN",  # only admin invites ever qualify
) -> Page[InviteOut]:
    views, next_cursor = await invites_service.list_platform_admin_invites(session, status, params)
    return Page[InviteOut](items=[invite_out(v) for v in views], next_cursor=next_cursor)


@router.post("/{invite_id}/approve", response_model=InviteApprovedOut)
async def approve_admin_invite(
    principal: PlatformAdminDep, session: SessionDep, invite_id: uuid.UUID
) -> InviteApprovedOut:
    view, code = await invites_service.platform_approve(session, principal, invite_id)
    # The only place the code ever appears. Never log it.
    return InviteApprovedOut(invite=invite_out(view), one_time_code=code)
