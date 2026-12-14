"""COMPARE_UNIT handler (BE-15): payload {"pu_id"}. The rules live in app.checks.compare."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import comparison
from app.worker.kinds import JobKind
from app.worker.registry import register


async def on_final_failure(session: AsyncSession, payload: dict[str, Any], error: str) -> None:
    await comparison.compare_after_last_retry(session, payload, error)


@register(JobKind.COMPARE_UNIT, on_final_failure=on_final_failure)
async def compare_unit(session: AsyncSession, payload: dict[str, Any]) -> None:
    await comparison.compare_unit(session, payload)
