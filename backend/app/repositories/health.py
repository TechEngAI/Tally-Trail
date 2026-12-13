"""Database liveness query."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.repositories import jobs as jobs_repo


async def ping_and_queue_depth(engine: AsyncEngine) -> int:
    """Run SELECT 1, then count PENDING/RUNNING jobs. Raises if the database cannot be reached."""
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
        return await jobs_repo.count_active(conn)
