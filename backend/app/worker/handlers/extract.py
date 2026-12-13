"""EXTRACT handler (BE-12): payload {"upload_id"}. The rules live in app.services.extraction."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import extraction
from app.worker.kinds import JobKind
from app.worker.registry import register


async def on_final_failure(session: AsyncSession, payload: dict[str, Any], error: str) -> None:
    await extraction.mark_failed(session, payload, error)


@register(JobKind.EXTRACT, on_final_failure=on_final_failure)
async def extract(session: AsyncSession, payload: dict[str, Any]) -> None:
    await extraction.run_extraction(session, payload)
