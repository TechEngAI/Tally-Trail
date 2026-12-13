"""/org/invites: propose, list, approve, revoke (contract §7). ORG_ADMIN, own org only."""

import uuid

from fastapi import APIRouter, status

from app.api.access import OrgAdminDep
from app.api.deps import SessionDep
from app.api.pagination import Page, PageParamsDep
from app.db.enums import InviteStatus
from app.schemas.invite import InviteApprovedOut, InviteIn, InviteOut, RevokeIn, invite_out
from app.services import invites as invites_service

router = APIRouter(prefix="/org/invites", tags=["invites"])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=InviteOut)
async def propose_invite(principal: OrgAdminDep, session: SessionDep, body: InviteIn) -> InviteOut:
    view = await invites_service.propose(
        session,
        principal,
        invites_service.ProposeInput(
            role=body.role,
            election_id=body.election_id,
            invitee_name=body.invitee_name,
            invitee_email=body.invitee_email,
            invitee_phone=body.invitee_phone,
            pu_id=body.pu_id,
            reason=body.reason,
        ),
    )
    return invite_out(view)


@router.get("", response_model=Page[InviteOut])
async def list_invites(
    principal: OrgAdminDep,
    session: SessionDep,
    params: PageParamsDep,
    status: InviteStatus | None = None,
    pu_id: str | None = None,
) -> Page[InviteOut]:
    views, next_cursor = await invites_service.list_invites(
        session, principal, status, pu_id, params
    )
    return Page[InviteOut](items=[invite_out(v) for v in views], next_cursor=next_cursor)


@router.post("/{invite_id}/approve", response_model=InviteApprovedOut)
async def approve_invite(
    principal: OrgAdminDep, session: SessionDep, invite_id: uuid.UUID
) -> InviteApprovedOut:
    view, code = await invites_service.approve(session, principal, invite_id)
    # The only place the code ever appears. Never log it.
    return InviteApprovedOut(invite=invite_out(view), one_time_code=code)


@router.post("/{invite_id}/revoke", response_model=InviteOut)
async def revoke_invite(
    principal: OrgAdminDep,
    session: SessionDep,
    invite_id: uuid.UUID,
    body: RevokeIn | None = None,
) -> InviteOut:
    reason = body.reason if body is not None else None
    return invite_out(await invites_service.revoke(session, principal, invite_id, reason))
