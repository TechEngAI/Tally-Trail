"""Queries on elections (one election in this build)."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Election

# pg_advisory_xact_lock key serialising election creation (only one election may exist).
ELECTION_CREATE_LOCK_KEY = 7243912


async def get_current(session: AsyncSession) -> Election | None:
    """The election (the oldest, should more than one ever exist)."""
    result = await session.execute(
        select(Election).order_by(Election.created_at, Election.id).limit(1)
    )
    return result.scalar_one_or_none()


async def get_for_update(session: AsyncSession, election_id: uuid.UUID) -> Election | None:
    result = await session.execute(
        select(Election).where(Election.id == election_id).with_for_update()
    )
    return result.scalar_one_or_none()


async def lock_creation(session: AsyncSession) -> None:
    """Serialise creates until the end of the transaction."""
    await session.execute(select(func.pg_advisory_xact_lock(ELECTION_CREATE_LOCK_KEY)))


async def add(session: AsyncSession, election: Election) -> None:
    session.add(election)
    await session.flush()
