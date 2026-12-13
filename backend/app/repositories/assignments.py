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

from app.core.pagination import Cursor, apply_keyset
from app.db.models import Assignment, PollingUnit, User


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


async def get_for_update(
    session: AsyncSession, *, org_id: uuid.UUID, assignment_id: uuid.UUID
) -> Assignment | None:
    """The org's assignment, locked; None if missing or another org's."""
    result = await session.execute(
        select(Assignment)
        .where(Assignment.id == assignment_id, Assignment.org_id == org_id)
        .with_for_update()
    )
    return result.scalar_one_or_none()


async def get_detail(
    session: AsyncSession, *, org_id: uuid.UUID, assignment_id: uuid.UUID
) -> tuple[Assignment, PollingUnit, User] | None:
    """The org's assignment with its unit and user."""
    result = await session.execute(
        select(Assignment, PollingUnit, User)
        .join(PollingUnit, Assignment.pu_id == PollingUnit.pu_id)
        .join(User, Assignment.user_id == User.id)
        .where(Assignment.id == assignment_id, Assignment.org_id == org_id)
    )
    row = result.first()
    return (row[0], row[1], row[2]) if row else None


async def list_for_org(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    active: bool,
    pu_id: str | None,
    cursor: Cursor | None,
    limit: int,
) -> list[tuple[Assignment, PollingUnit, User]]:
    """The org's assignments (active or revoked), newest first (keyset), limit + 1 rows."""
    stmt = (
        select(Assignment, PollingUnit, User)
        .join(PollingUnit, Assignment.pu_id == PollingUnit.pu_id)
        .join(User, Assignment.user_id == User.id)
        .where(Assignment.org_id == org_id)
        .where(Assignment.revoked_at.is_(None) if active else Assignment.revoked_at.is_not(None))
    )
    if pu_id is not None:
        stmt = stmt.where(Assignment.pu_id == pu_id)
    stmt = apply_keyset(stmt, Assignment.assigned_at, Assignment.id, cursor, "desc", limit)
    result = await session.execute(stmt)
    return [(row[0], row[1], row[2]) for row in result]
