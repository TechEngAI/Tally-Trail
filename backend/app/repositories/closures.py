"""unit_closures and closure_confirmations queries.

Units are public objects (not org-owned), so these are keyed by election and unit, never by org.
The caller has already resolved the election and, for officer actions, the assignment.
"""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ClosureConfirmation, UnitClosure, Upload


async def get_closure(
    session: AsyncSession, election_id: uuid.UUID, pu_id: str
) -> UnitClosure | None:
    return await session.get(UnitClosure, (election_id, pu_id))


async def lock_closure(session: AsyncSession, election_id: uuid.UUID, pu_id: str) -> UnitClosure:
    """The unit's closure row, created if missing, row-locked until the transaction ends."""
    await session.execute(
        insert(UnitClosure)
        .values(election_id=election_id, pu_id=pu_id)
        .on_conflict_do_nothing(index_elements=["election_id", "pu_id"])
    )
    result = await session.execute(
        select(UnitClosure)
        .where(UnitClosure.election_id == election_id, UnitClosure.pu_id == pu_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


async def insert_confirmation(
    session: AsyncSession,
    *,
    election_id: uuid.UUID,
    pu_id: str,
    user_id: uuid.UUID,
    verdict: str,
    note: str | None,
) -> datetime | None:
    """Insert one response; its created_at, or None if this user already responded."""
    result = await session.execute(
        insert(ClosureConfirmation)
        .values(election_id=election_id, pu_id=pu_id, user_id=user_id, verdict=verdict, note=note)
        .on_conflict_do_nothing(index_elements=["election_id", "pu_id", "user_id"])
        .returning(ClosureConfirmation.created_at)
    )
    return result.scalar_one_or_none()


async def unrevealed_units_with_uploads(
    session: AsyncSession, election_id: uuid.UUID, limit: int
) -> list[str]:
    """Units with at least one upload in the election and no revealed_at, in pu_id order."""
    revealed = select(UnitClosure.pu_id).where(
        UnitClosure.election_id == election_id, UnitClosure.revealed_at.is_not(None)
    )
    result = await session.scalars(
        select(Upload.pu_id)
        .where(Upload.election_id == election_id, Upload.pu_id.not_in(revealed))
        .distinct()
        .order_by(Upload.pu_id)
        .limit(limit)
    )
    return list(result)
