"""Assignments: list and revoke an organisation's uploaders (contract §7)."""

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.core.pagination import PageParams, page
from app.core.time import utcnow
from app.db.models import Assignment, PollingUnit, User
from app.ledger import EventType
from app.ledger import append as ledger_append
from app.repositories import assignments as assignments_repo
from app.repositories import devices as devices_repo
from app.repositories import refresh_tokens as tokens_repo
from app.services.auth import Principal
from app.services.devices import revoke_device

REASON_MIN = 10
NOT_FOUND_MESSAGE = "The resource was not found."


@dataclass(frozen=True)
class AssignmentDetail:
    assignment: Assignment
    unit: PollingUnit
    user: User


async def list_assignments(
    session: AsyncSession,
    principal: Principal,
    active: bool,
    pu_id: str | None,
    params: PageParams,
) -> tuple[list[AssignmentDetail], str | None]:
    """The caller's org assignments (active by default), newest first."""
    async with session.begin():
        rows = await assignments_repo.list_for_org(
            session,
            org_id=principal.org_id,
            active=active,
            pu_id=pu_id,
            cursor=params.cursor,
            limit=params.limit,
        )
    items, next_cursor = page(rows, params.limit, key=lambda r: (r[0].assigned_at, r[0].id))
    return [AssignmentDetail(*row) for row in items], next_cursor


def validate_reason(reason: str) -> str:
    """At least 10 non-space characters. Raises VALIDATION_FAILED."""
    if len("".join(reason.split())) < REASON_MIN:
        raise AppError(
            ErrorCode.VALIDATION_FAILED,
            "The request failed validation.",
            details=[{"field": "reason", "issue": "must contain at least 10 non-space characters"}],
        )
    return reason.strip()


async def revoke(
    session: AsyncSession, principal: Principal, assignment_id: uuid.UUID, reason: str
) -> AssignmentDetail:
    """Revoke an uploader: the assignment, their active device and their refresh tokens.

    The user account stays active. Raises VALIDATION_FAILED, NOT_FOUND or CONFLICT.
    """
    reason = validate_reason(reason)
    async with session.begin():
        assignment = await assignments_repo.get_for_update(
            session, org_id=principal.org_id, assignment_id=assignment_id
        )
        if assignment is None:
            raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE)
        if assignment.revoked_at is not None:
            raise AppError(ErrorCode.CONFLICT, "The assignment is already revoked.")
        now = utcnow()
        assignment.revoked_at = now
        await session.flush()
        device = await devices_repo.get_active_for_user_for_update(session, assignment.user_id)
        if device is not None:
            await revoke_device(session, principal, device, now)
        await tokens_repo.revoke_all_live(session, assignment.user_id, now)
        await ledger_append(
            session,
            EventType.ASSIGNMENT_REVOKED,
            principal.pseudonym,
            {"assignment_id": str(assignment.id), "pu_id": assignment.pu_id, "reason": reason},
        )
        detail = await assignments_repo.get_detail(
            session, org_id=principal.org_id, assignment_id=assignment.id
        )
    assert detail is not None  # noqa: S101 (row was just locked and updated in this transaction)
    return AssignmentDetail(*detail)
