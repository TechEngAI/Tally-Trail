"""Scope helpers: source roles, unit assignments and org-owned lookups.

Visibility beats permission: a row of another organisation (or another user, where only the
owner may see it) is reported as NOT_FOUND, never FORBIDDEN. FORBIDDEN means "your role can
never do this".
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.db.base import Base
from app.db.enums import OrgType, SourceRole
from app.db.models import Assignment
from app.repositories import assignments as assignments_repo
from app.services.auth import Principal

NOT_FOUND_MESSAGE = "The resource was not found."
NOT_ASSIGNED_MESSAGE = "You are not assigned to this unit."
FORBIDDEN_SOURCE_MESSAGE = "Your organisation type does not allow this action."

_SOURCE_BY_ORG_TYPE = {
    OrgType.INEC: SourceRole.INEC,
    OrgType.PARTY: SourceRole.PARTY,
    OrgType.OBSERVER: SourceRole.OBSERVER,
}


def source_role(principal: Principal) -> SourceRole:
    """INEC, PARTY or OBSERVER from the caller's org type. Raises FORBIDDEN for PLATFORM."""
    role = _SOURCE_BY_ORG_TYPE.get(principal.org_type)
    if role is None:
        raise AppError(ErrorCode.FORBIDDEN, FORBIDDEN_SOURCE_MESSAGE)
    return role


def require_source(principal: Principal, allowed: set[SourceRole]) -> SourceRole:
    """The caller's source role if it is in `allowed`. Raises FORBIDDEN otherwise."""
    role = source_role(principal)
    if role not in allowed:
        raise AppError(ErrorCode.FORBIDDEN, FORBIDDEN_SOURCE_MESSAGE)
    return role


async def require_assignment(
    session: AsyncSession, principal: Principal, pu_id: str, election_id: uuid.UUID
) -> Assignment:
    """The caller's own active assignment for this unit and election. Raises NOT_ASSIGNED."""
    assignment = await assignments_repo.get_active_for_unit(
        session, org_id=principal.org_id, election_id=election_id, pu_id=pu_id
    )
    if assignment is None or assignment.user_id != principal.user_id:
        raise AppError(ErrorCode.NOT_ASSIGNED, NOT_ASSIGNED_MESSAGE)
    return assignment


async def get_owned_or_404[ModelT: Base](
    session: AsyncSession, model: type[ModelT], row_id: uuid.UUID, org_id: uuid.UUID
) -> ModelT:
    """Load a row of an org-owned table by id AND org_id. Missing either way raises NOT_FOUND.

    `model` must have `id` and `org_id` columns.
    """
    table = model.__table__
    if "id" not in table.c or "org_id" not in table.c:
        raise TypeError(f"{model.__name__} is not an org-owned table with id and org_id")
    result = await session.execute(
        select(model).where(table.c.id == row_id, table.c.org_id == org_id)
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE)
    return row
