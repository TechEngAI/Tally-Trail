"""Inserts and existence checks for flags (immutable records; never updated or deleted).

Not org-scoped: flags are written by the server (worker jobs and unit actions) for a unit or
upload it has already resolved. Reads for display stay in the org-scoped uploads repository.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Flag


async def add_flag(session: AsyncSession, flag: Flag) -> Flag:
    session.add(flag)
    await session.flush()
    return flag


async def lock_key(session: AsyncSession, key: str) -> None:
    """Transaction-scoped advisory lock so two jobs cannot add the same flag at once."""
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"flag|{key}"))))


async def upload_flag_exists(session: AsyncSession, upload_id: uuid.UUID, check_code: str) -> bool:
    found = await session.scalar(
        select(Flag.id).where(Flag.upload_id == upload_id, Flag.check_code == check_code).limit(1)
    )
    return found is not None


async def unit_flag_exists(
    session: AsyncSession, election_id: uuid.UUID, pu_id: str, check_code: str
) -> bool:
    """A unit-level flag (upload_id null) with this code for the unit."""
    found = await session.scalar(
        select(Flag.id)
        .where(
            Flag.election_id == election_id,
            Flag.pu_id == pu_id,
            Flag.upload_id.is_(None),
            Flag.check_code == check_code,
        )
        .limit(1)
    )
    return found is not None
