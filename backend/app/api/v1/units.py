"""POST /units/{pu_id}/close (INEC officer); POST /units/{pu_id}/closure-confirmations
(party or observer officer). Contract §9."""

from typing import Annotated

from fastapi import APIRouter, Path, status

from app.api.access import OfficerDep
from app.api.deps import SessionDep
from app.schemas.unit import CloseOut, ClosureConfirmationIn, ClosureConfirmationOut
from app.services import closures as closures_service

router = APIRouter(prefix="/units", tags=["units"])

PuIdPath = Annotated[str, Path(max_length=16)]


@router.post("/{pu_id}/close", response_model=CloseOut)
async def close_unit(principal: OfficerDep, session: SessionDep, pu_id: PuIdPath) -> CloseOut:
    result = await closures_service.close_unit(session, principal, pu_id)
    return CloseOut(
        pu_id=result.pu_id,
        closed_at=result.closed_at,
        closed_by=result.closed_by,
        revealed_at=result.revealed_at,
    )


@router.post(
    "/{pu_id}/closure-confirmations",
    status_code=status.HTTP_201_CREATED,
    response_model=ClosureConfirmationOut,
)
async def confirm_closure(
    principal: OfficerDep, session: SessionDep, pu_id: PuIdPath, body: ClosureConfirmationIn
) -> ClosureConfirmationOut:
    result = await closures_service.respond(session, principal, pu_id, body.verdict, body.note)
    return ClosureConfirmationOut(
        pu_id=result.pu_id, verdict=result.verdict, created_at=result.created_at
    )
