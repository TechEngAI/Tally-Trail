"""Queries for the COMPARE_UNIT job: a unit's copies, its unit-level flags and its summary.

Not org-scoped, by design: comparison runs in the worker as `system` on a revealed unit, where
every organisation's copy takes part. Nothing here is returned to a caller directly.
"""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import FlagSeverity
from app.db.models import Flag, UnitSummary, Upload, UploadField


async def lock_unit(session: AsyncSession, election_id: uuid.UUID, pu_id: str) -> None:
    """Transaction-scoped advisory lock: one comparison of a unit at a time."""
    key = f"compare|{election_id}|{pu_id}"
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))


async def unit_uploads(session: AsyncSession, election_id: uuid.UUID, pu_id: str) -> list[Upload]:
    result = await session.scalars(
        select(Upload)
        .where(Upload.election_id == election_id, Upload.pu_id == pu_id)
        .order_by(Upload.server_received_at, Upload.id)
    )
    return list(result)


async def verified_finals(
    session: AsyncSession, upload_ids: Sequence[uuid.UUID], fields: Sequence[str]
) -> dict[uuid.UUID, dict[str, int]]:
    """Per upload, the verified final values of `fields` (unverified fields are left out)."""
    finals: dict[uuid.UUID, dict[str, int]] = {upload_id: {} for upload_id in upload_ids}
    if not upload_ids:
        return finals
    result = await session.execute(
        select(UploadField.upload_id, UploadField.field, UploadField.final_value).where(
            UploadField.upload_id.in_(upload_ids),
            UploadField.field.in_(fields),
            UploadField.verified.is_(True),
            UploadField.final_value.is_not(None),
        )
    )
    for upload_id, field, value in result.all():
        finals[upload_id][field] = int(value)
    return finals


async def unit_flags(
    session: AsyncSession, election_id: uuid.UUID, pu_id: str, check_code: str
) -> list[Flag]:
    """Unit-level flags (upload_id null) of one code for the unit, oldest first."""
    result = await session.scalars(
        select(Flag)
        .where(
            Flag.election_id == election_id,
            Flag.pu_id == pu_id,
            Flag.upload_id.is_(None),
            Flag.check_code == check_code,
        )
        .order_by(Flag.created_at, Flag.id)
    )
    return list(result)


async def flag_counts(session: AsyncSession, election_id: uuid.UUID, pu_id: str) -> tuple[int, int]:
    """(all flags, HIGH flags) on the unit and on its uploads."""
    row = (
        await session.execute(
            select(
                func.count(Flag.id),
                func.count(case((Flag.severity == FlagSeverity.HIGH, Flag.id))),
            ).where(Flag.election_id == election_id, Flag.pu_id == pu_id)
        )
    ).one()
    return int(row[0]), int(row[1])


async def upsert_summary(
    session: AsyncSession,
    *,
    election_id: uuid.UUID,
    pu_id: str,
    status: str,
    witness_count: int,
    agreeing_roles: list[str],
    flag_count: int,
    computed_at: datetime,
) -> None:
    values = {
        "status": status,
        "witness_count": witness_count,
        "agreeing_roles": agreeing_roles,
        "flag_count": flag_count,
        "computed_at": computed_at,
    }
    statement = insert(UnitSummary).values(election_id=election_id, pu_id=pu_id, **values)
    await session.execute(
        statement.on_conflict_do_update(index_elements=["election_id", "pu_id"], set_=values)
    )


async def get_summary(
    session: AsyncSession, election_id: uuid.UUID, pu_id: str
) -> UnitSummary | None:
    return await session.get(UnitSummary, (election_id, pu_id))
