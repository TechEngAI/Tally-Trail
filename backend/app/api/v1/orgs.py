"""POST /orgs/requests (contract §5): public."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.access import public
from app.api.deps import ClientIpDep, SessionDep, SessionFactoryDep
from app.schemas.org import AdminPseudonym, OrgRequestIn, OrgRequestOut, org_out
from app.services import orgs as orgs_service

router = APIRouter(prefix="/orgs", tags=["organisations"])


async def org_request_rate_limit(
    session_factory: SessionFactoryDep, client_ip: ClientIpDep
) -> None:
    """Counts every attempt, before the body is validated (10 per hour per IP)."""
    await orgs_service.check_org_request_rate(session_factory, client_ip)


@router.post(
    "/requests",
    status_code=status.HTTP_201_CREATED,
    response_model=OrgRequestOut,
    dependencies=[public()],
)
async def request_org(
    _rate_limited: Annotated[None, Depends(org_request_rate_limit)],
    body: OrgRequestIn,
    session: SessionDep,
) -> OrgRequestOut:
    result = await orgs_service.request_org(
        session,
        orgs_service.OrgRequest(
            name=body.name,
            type=body.type,
            party_label=body.party_label,
            admin_display_name=body.admin.display_name,
            admin_email=body.admin.email,
            admin_password=body.admin.password,
        ),
    )
    return OrgRequestOut(
        org=org_out(result.org), admin=AdminPseudonym(pseudonym=result.admin_pseudonym)
    )
