"""GET /me (contract §4): any authenticated role."""

from fastapi import APIRouter

from app.api.access import AnyUserDep
from app.api.deps import SessionDep
from app.schemas.user import UserMe, user_me
from app.services import auth as auth_service

router = APIRouter(tags=["me"])


@router.get("/me", response_model=UserMe)
async def me(principal: AnyUserDep, session: SessionDep) -> UserMe:
    return user_me(await auth_service.get_profile(session, principal))
