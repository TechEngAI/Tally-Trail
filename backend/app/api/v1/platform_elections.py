"""POST /platform/elections and PATCH /platform/elections/{election_id} (contract §6)."""

import uuid

from fastapi import APIRouter, status

from app.api.access import PlatformAdminDep
from app.api.deps import SessionDep
from app.schemas.election import ElectionCreateIn, ElectionOut, ElectionPatchIn
from app.services import elections as elections_service

router = APIRouter(prefix="/platform/elections", tags=["platform"])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ElectionOut)
async def create_election(
    principal: PlatformAdminDep, session: SessionDep, body: ElectionCreateIn
) -> ElectionOut:
    return await elections_service.create_election(
        session,
        principal,
        name=body.name,
        polls_open_at=body.polls_open_at,
        polls_close_at=body.polls_close_at,
        roster_freeze_at=body.roster_freeze_at,
        auto_reveal_after_hours=body.auto_reveal_after_hours,
    )


@router.patch("/{election_id}", response_model=ElectionOut)
async def update_election(
    principal: PlatformAdminDep, session: SessionDep, election_id: uuid.UUID, body: ElectionPatchIn
) -> ElectionOut:
    # Only fields actually sent count; an explicit "roster_freeze_at": null means "reset".
    sent = {name: getattr(body, name) for name in body.model_fields_set}
    return await elections_service.update_election(
        session, principal, election_id, elections_service.ElectionPatch(values=sent)
    )
