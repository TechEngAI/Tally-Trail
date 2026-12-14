"""RUN_CHECKS handler (BE-13): payload {"upload_id"}. The rules live in app.checks."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import checks
from app.worker.kinds import JobKind
from app.worker.registry import register


@register(JobKind.RUN_CHECKS)
async def run_checks(session: AsyncSession, payload: dict[str, Any]) -> None:
    await checks.run_checks(session, payload)
