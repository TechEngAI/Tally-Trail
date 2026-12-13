"""Queries on assignments.

Org-scoping pattern for every repository that touches org-owned tables (invites, assignments,
uploads, upload_fields via upload, flags via upload or unit, exports, closure_confirmations):

- take `org_id` as an explicit **keyword-only** argument;
- callers pass `principal.org_id`, never a value from the request;
- always filter by it, so rows of another organisation are simply not found (the service then
  answers NOT_FOUND, never FORBIDDEN).
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Assignment


async def get_active_for_unit(
    session: AsyncSession, *, org_id: uuid.UUID, election_id: uuid.UUID, pu_id: str
) -> Assignment | None:
    """The organisation's active (non-revoked) assignment for a unit in an election, if any."""
    result = await session.execute(
        select(Assignment).where(
            Assignment.org_id == org_id,
            Assignment.election_id == election_id,
            Assignment.pu_id == pu_id,
            Assignment.revoked_at.is_(None),
        )
    )
    return result.scalar_one_or_none()
