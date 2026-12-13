"""POST /invites/accept (contract §7): public; the one-time code is the authority."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.access import public
from app.api.deps import ClientIpDep, SessionDep, SessionFactoryDep
from app.schemas.auth import TokenOut, token_out
from app.schemas.invite import AcceptIn
from app.services import invites as invites_service

router = APIRouter(prefix="/invites", tags=["invites"])


async def accept_rate_limit(session_factory: SessionFactoryDep, client_ip: ClientIpDep) -> None:
    """Counts every attempt, before the body is validated (10 per hour per IP)."""
    await invites_service.check_accept_rate(session_factory, client_ip)


@router.post(
    "/accept",
    status_code=status.HTTP_201_CREATED,
    response_model=TokenOut,
    dependencies=[public()],
)
async def accept_invite(
    _rate_limited: Annotated[None, Depends(accept_rate_limit)],
    body: AcceptIn,
    session: SessionDep,
) -> TokenOut:
    return token_out(await invites_service.accept(session, body.code, body.secret))
