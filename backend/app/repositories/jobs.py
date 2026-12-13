"""Queries on jobs (the Postgres work queue)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import exists, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.db.enums import JobStatus
from app.db.models import Job

# Job payloads are small JSON objects of ids and values.
Payload = dict[str, Any]


@dataclass(frozen=True)
class ClaimedJob:
    id: int
    kind: str
    payload: Payload
    attempts: int


_CLAIM = text(
    """
    UPDATE jobs SET status = 'RUNNING', locked_at = now(), attempts = attempts + 1
    WHERE id = (
        SELECT id FROM jobs
        WHERE status = 'PENDING' AND run_after <= now()
        ORDER BY run_after, id
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    )
    RETURNING id, kind, payload, attempts
    """
)


async def lock_dedupe_key(session: AsyncSession, key: str) -> None:
    """Transaction-scoped advisory lock on hashtext(key)."""
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))


async def pending_exists(session: AsyncSession, kind: str, payload: Payload) -> bool:
    """A PENDING job of this kind with an identical (jsonb-equal) payload."""
    result = await session.execute(
        select(
            exists().where(
                Job.kind == kind, Job.status == JobStatus.PENDING, Job.payload == payload
            )
        )
    )
    return bool(result.scalar())


async def insert(
    session: AsyncSession, kind: str, payload: Payload, run_after: datetime | None
) -> int:
    job = Job(kind=kind, payload=payload)
    if run_after is not None:
        job.run_after = run_after
    session.add(job)
    await session.flush()
    return job.id


async def claim_next(session: AsyncSession) -> ClaimedJob | None:
    """Mark the next ready job RUNNING (skipping rows other workers have locked)."""
    row = (await session.execute(_CLAIM)).first()
    if row is None:
        return None
    return ClaimedJob(id=row.id, kind=row.kind, payload=row.payload, attempts=row.attempts)


async def mark_done(session: AsyncSession, job_id: int) -> None:
    await session.execute(
        update(Job).where(Job.id == job_id).values(status=JobStatus.DONE, last_error=None)
    )


async def mark_retry(session: AsyncSession, job_id: int, run_after: datetime, error: str) -> None:
    await session.execute(
        update(Job)
        .where(Job.id == job_id)
        .values(status=JobStatus.PENDING, run_after=run_after, locked_at=None, last_error=error)
    )


async def mark_failed(session: AsyncSession, job_id: int, error: str) -> None:
    await session.execute(
        update(Job).where(Job.id == job_id).values(status=JobStatus.FAILED, last_error=error)
    )


async def recover_stale(session: AsyncSession, locked_before: datetime) -> int:
    """RUNNING jobs locked before `locked_before` go back to PENDING; returns how many."""
    result = await session.execute(
        update(Job)
        .where(Job.status == JobStatus.RUNNING, Job.locked_at < locked_before)
        .values(status=JobStatus.PENDING, locked_at=None)
    )
    return int(result.rowcount)  # type: ignore[attr-defined]  # CursorResult for UPDATE


async def count_active(conn: AsyncConnection) -> int:
    """Jobs PENDING or RUNNING (the health endpoint's queue_depth)."""
    result = await conn.execute(
        select(func.count())
        .select_from(Job)
        .where(Job.status.in_((JobStatus.PENDING, JobStatus.RUNNING)))
    )
    return int(result.scalar_one())
