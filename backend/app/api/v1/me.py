"""GET /me (contract §4)."""

from fastapi import APIRouter

from app.api.deps import PrincipalDep, SessionDep
from app.schemas.user import UserMe, user_me
from app.services import auth as auth_service

router = APIRouter(tags=["me"])


@router.get("/me", response_model=UserMe)
async def me(principal: PrincipalDep, session: SessionDep) -> UserMe:
    return user_me(await auth_service.get_profile(session, principal))
