"""Queries on rate_limit_counters (fixed windows)."""

from datetime import datetime

from sqlalchemy import Result, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import RateLimitCounter


async def get_count(session: AsyncSession, bucket: str, window_start: datetime) -> int:
    """Count in the given window, 0 if no row."""
    result = await session.execute(
        select(RateLimitCounter.count).where(
            RateLimitCounter.bucket == bucket, RateLimitCounter.window_start == window_start
        )
    )
    return int(result.scalar_one_or_none() or 0)


async def increment(session: AsyncSession, bucket: str, window_start: datetime) -> int:
    """INSERT ... ON CONFLICT DO UPDATE SET count = count + 1 RETURNING count."""
    stmt = insert(RateLimitCounter).values(bucket=bucket, window_start=window_start, count=1)
    result: Result[tuple[int]] = await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[RateLimitCounter.bucket, RateLimitCounter.window_start],
            set_={"count": RateLimitCounter.count + 1},
        ).returning(RateLimitCounter.count)
    )
    return int(result.scalar_one())


async def delete_window(session: AsyncSession, bucket: str, window_start: datetime) -> None:
    """Remove the counter row for one window."""
    await session.execute(
        delete(RateLimitCounter).where(
            RateLimitCounter.bucket == bucket, RateLimitCounter.window_start == window_start
        )
    )
