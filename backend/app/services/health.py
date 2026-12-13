"""Health check: database reachability and queue depth."""

import asyncio
import logging
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncEngine

from app.repositories import health as health_repo

DB_TIMEOUT_SECONDS = 2.0

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HealthStatus:
    status: Literal["ok", "degraded"]
    db: Literal["ok", "down"]
    queue_depth: int
    version: str


async def check_health(engine: AsyncEngine, version: str) -> HealthStatus:
    """Report health; the database is "down" if SELECT 1 fails or takes over 2 s. Never raises."""
    try:
        async with asyncio.timeout(DB_TIMEOUT_SECONDS):
            await health_repo.ping(engine)
        db_ok = True
    except Exception:  # any failure means the database is unavailable
        logger.warning("health check: database unreachable", exc_info=True)
        db_ok = False
    queue_depth = 0  # TODO(BE-11): count PENDING jobs once the job queue exists.
    return HealthStatus(
        status="ok" if db_ok else "degraded",
        db="ok" if db_ok else "down",
        queue_depth=queue_depth,
        version=version,
    )
