"""GET /elections/current (contract §6): public."""

from fastapi import APIRouter

from app.api.access import public
from app.api.deps import SessionDep
from app.schemas.election import ElectionOut
from app.services import elections as elections_service

router = APIRouter(prefix="/elections", tags=["elections"])


@router.get("/current", response_model=ElectionOut, dependencies=[public()])
async def current_election(session: SessionDep) -> ElectionOut:
    return await elections_service.current_election(session)
