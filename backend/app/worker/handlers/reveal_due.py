"""REVEAL_DUE handler (BE-14): automatic reveal at polls_close_at + auto_reveal_after_hours."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import reveal
from app.worker.kinds import JobKind
from app.worker.registry import register


@register(JobKind.REVEAL_DUE)
async def reveal_due(session: AsyncSession, payload: dict[str, Any]) -> None:
    await reveal.auto_reveal_due(session)
