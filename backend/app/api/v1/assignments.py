"""GET /org/assignments and POST /org/assignments/{assignment_id}/revoke (ORG_ADMIN, own org)."""

import uuid

from fastapi import APIRouter

from app.api.access import OrgAdminDep
from app.api.deps import SessionDep
from app.api.pagination import Page, PageParamsDep
from app.schemas.roster import AssignmentOut, AssignmentRevokeIn, assignment_out
from app.services import assignments as assignments_service

router = APIRouter(prefix="/org/assignments", tags=["assignments"])


@router.get("", response_model=Page[AssignmentOut])
async def list_assignments(
    principal: OrgAdminDep,
    session: SessionDep,
    params: PageParamsDep,
    active: bool = True,
    pu_id: str | None = None,
) -> Page[AssignmentOut]:
    items, next_cursor = await assignments_service.list_assignments(
        session, principal, active, pu_id, params
    )
    return Page[AssignmentOut](items=[assignment_out(i) for i in items], next_cursor=next_cursor)


@router.post("/{assignment_id}/revoke", response_model=AssignmentOut)
async def revoke_assignment(
    principal: OrgAdminDep, session: SessionDep, assignment_id: uuid.UUID, body: AssignmentRevokeIn
) -> AssignmentOut:
    detail = await assignments_service.revoke(session, principal, assignment_id, body.reason)
    return assignment_out(detail)
