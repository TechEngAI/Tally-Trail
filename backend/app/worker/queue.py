"""The job queue: enqueue (inside the caller's transaction), claim, finish and retry.

Job bookkeeping (claim, retry, done, failed) writes no ledger entries (CLAUDE.md §8); handlers
record their own decisions. Payloads are small JSON objects of ids and values, never secrets.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.time import utcnow
from app.ledger.service import check_payload
from app.repositories import jobs as jobs_repo
from app.repositories.jobs import ClaimedJob
from app.worker.kinds import JobKind

MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (10, 60)  # wait after the 1st and 2nd failure
ERROR_MAX_CHARS = 2000

__all__ = [
    "MAX_ATTEMPTS",
    "ClaimedJob",
    "PermanentJobError",
    "claim",
    "enqueue",
    "finish_failure",
    "finish_success",
    "recover_stale",
]


class PermanentJobError(Exception):
    """Raised by a handler when retrying cannot help; the job fails at once."""


async def enqueue(
    session: AsyncSession,
    kind: JobKind,
    payload: Mapping[str, Any],
    *,
    run_after: datetime | None = None,
    dedupe: bool = False,
) -> int | None:
    """Add a job inside the caller's open transaction (it exists only if the action commits).

    With dedupe=True an identical PENDING job (same kind and payload) means nothing is added and
    None is returned. Raises RuntimeError outside a transaction and ValueError for a payload
    that is not canonical JSON or contains secret-looking keys.
    """
    if not session.in_transaction():
        raise RuntimeError("enqueue must be called inside an open transaction")
    body = dict(payload)
    canonical = check_payload(body)  # no floats, no secret keys
    if dedupe:
        await jobs_repo.lock_dedupe_key(session, f"{kind.value}|{canonical.decode('utf-8')}")
        if await jobs_repo.pending_exists(session, kind.value, body):
            return None
    return await jobs_repo.insert(session, kind.value, body, run_after)


async def claim(session_factory: async_sessionmaker[AsyncSession]) -> ClaimedJob | None:
    """Claim the next ready job in its own short transaction (FOR UPDATE SKIP LOCKED)."""
    async with session_factory() as session, session.begin():
        return await jobs_repo.claim_next(session)


def backoff(attempts: int) -> timedelta:
    """Delay before the next try after `attempts` failures (10 s, then 60 s)."""
    return timedelta(seconds=BACKOFF_SECONDS[min(attempts, len(BACKOFF_SECONDS)) - 1])


def describe(error: BaseException) -> str:
    """Exception class and message, at most 2,000 characters."""
    return f"{type(error).__name__}: {error}"[:ERROR_MAX_CHARS]


async def finish_success(session_factory: async_sessionmaker[AsyncSession], job_id: int) -> None:
    async with session_factory() as session, session.begin():
        await jobs_repo.mark_done(session, job_id)


async def finish_failure(
    session_factory: async_sessionmaker[AsyncSession],
    job: ClaimedJob,
    error: BaseException | str,
    *,
    permanent: bool = False,
) -> str:
    """Record a failed run: retry with backoff, or FAILED after 3 attempts / a permanent error.

    Returns the outcome ("retry" or "failed").
    """
    message = error[:ERROR_MAX_CHARS] if isinstance(error, str) else describe(error)
    permanent = permanent or isinstance(error, PermanentJobError)
    async with session_factory() as session, session.begin():
        if permanent or job.attempts >= MAX_ATTEMPTS:
            await jobs_repo.mark_failed(session, job.id, message)
            return "failed"
        await jobs_repo.mark_retry(session, job.id, utcnow() + backoff(job.attempts), message)
        return "retry"


async def recover_stale(
    session_factory: async_sessionmaker[AsyncSession], stale_seconds: int
) -> int:
    """Put RUNNING jobs locked longer than `stale_seconds` back to PENDING (crashed workers)."""
    async with session_factory() as session, session.begin():
        return await jobs_repo.recover_stale(session, utcnow() - timedelta(seconds=stale_seconds))
