"""Allocating unique public pseudonyms (OFF-xxxxxx / ADM-xxxxxx)."""

from typing import Literal

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_pseudonym
from app.db.models import User

PSEUDONYM_ATTEMPTS = 5


async def unique_pseudonym(session: AsyncSession, prefix: Literal["OFF", "ADM"]) -> str:
    """A pseudonym no user has yet (up to 5 tries). Raises RuntimeError if all collide."""
    for _ in range(PSEUDONYM_ATTEMPTS):
        candidate = new_pseudonym(prefix)
        taken = await session.execute(select(exists().where(User.pseudonym == candidate)))
        if not taken.scalar():
            return candidate
    raise RuntimeError("could not allocate a unique pseudonym")
