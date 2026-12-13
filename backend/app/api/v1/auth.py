"""POST /auth/login, /auth/refresh, /auth/logout (contract §4)."""

from fastapi import APIRouter, Response, status

from app.api.deps import ClientIpDep, PrincipalDep, SessionDep, SessionFactoryDep
from app.schemas.auth import LoginIn, LogoutIn, RefreshIn, TokenOut, token_out
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenOut)
async def login(
    body: LoginIn, session: SessionDep, session_factory: SessionFactoryDep, client_ip: ClientIpDep
) -> TokenOut:
    result = await auth_service.login(
        session, session_factory, body.identifier, body.secret, client_ip
    )
    return token_out(result)


@router.post("/refresh", response_model=TokenOut)
async def refresh(body: RefreshIn, session: SessionDep) -> TokenOut:
    return token_out(await auth_service.refresh(session, body.refresh_token))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(body: LogoutIn, principal: PrincipalDep, session: SessionDep) -> Response:
    await auth_service.logout(session, principal, body.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
