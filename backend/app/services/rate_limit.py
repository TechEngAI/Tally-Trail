"""Fixed-window rate limiting stored in Postgres, shared by every API instance."""

import math
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.time import utcnow
from app.repositories import rate_limit as rate_limit_repo

LOGIN_WINDOW_SECONDS = 900
LOGIN_MAX_FAILURES = 5


def window_start(window_seconds: int, now: datetime | None = None) -> datetime:
    """floor(now / window) * window, as an aware UTC datetime."""
    epoch = (now or utcnow()).timestamp()
    return datetime.fromtimestamp(math.floor(epoch / window_seconds) * window_seconds, UTC)


def retry_after(window_seconds: int, now: datetime | None = None) -> int:
    """Whole seconds until the current window ends (at least 1)."""
    current = now or utcnow()
    end = window_start(window_seconds, current).timestamp() + window_seconds
    return max(1, math.ceil(end - current.timestamp()))


def login_buckets(identifier: str, client_ip: str) -> tuple[str, str]:
    """(identifier bucket, IP bucket) for failed logins."""
    return f"login:id:{identifier}", f"login:ip:{client_ip}"


async def peek(session: AsyncSession, bucket: str, window_seconds: int) -> int:
    """Current count for the bucket in this window."""
    return await rate_limit_repo.get_count(session, bucket, window_start(window_seconds))


async def hit(session: AsyncSession, bucket: str, window_seconds: int) -> int:
    """Add one to the bucket in this window; returns the new count."""
    return await rate_limit_repo.increment(session, bucket, window_start(window_seconds))


async def reset(session: AsyncSession, bucket: str, window_seconds: int) -> None:
    """Clear the bucket's current window."""
    await rate_limit_repo.delete_window(session, bucket, window_start(window_seconds))


async def hit_committed(
    session_factory: async_sessionmaker[AsyncSession], buckets: tuple[str, ...], window_seconds: int
) -> None:
    """Count one hit per bucket in a separate short transaction, committed immediately,
    so it survives a rollback of the caller's work."""
    async with session_factory() as session, session.begin():
        for bucket in buckets:
            await hit(session, bucket, window_seconds)


async def reset_committed(
    session_factory: async_sessionmaker[AsyncSession], bucket: str, window_seconds: int
) -> None:
    """Clear a bucket in its own committed transaction."""
    async with session_factory() as session, session.begin():
        await reset(session, bucket, window_seconds)
