"""Queries on users, their organisation, active assignments and active device."""

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Assignment, Device, Organization, PollingUnit, User


async def find_by_email(session: AsyncSession, email: str) -> tuple[User, Organization] | None:
    """User with this (normalised) email and their organisation."""
    result = await session.execute(
        select(User, Organization)
        .join(Organization, User.org_id == Organization.id)
        .where(User.email == email)
    )
    row = result.first()
    return (row[0], row[1]) if row else None


async def find_by_phone(session: AsyncSession, phone: str) -> tuple[User, Organization] | None:
    """User with this (normalised) phone and their organisation."""
    result = await session.execute(
        select(User, Organization)
        .join(Organization, User.org_id == Organization.id)
        .where(User.phone == phone)
    )
    row = result.first()
    return (row[0], row[1]) if row else None


async def get_with_org(
    session: AsyncSession, user_id: uuid.UUID
) -> tuple[User, Organization] | None:
    """User by id and their organisation."""
    result = await session.execute(
        select(User, Organization)
        .join(Organization, User.org_id == Organization.id)
        .where(User.id == user_id)
    )
    row = result.first()
    return (row[0], row[1]) if row else None


async def active_assignments(
    session: AsyncSession, user_id: uuid.UUID
) -> list[tuple[Assignment, PollingUnit]]:
    """The user's non-revoked assignments with their polling units, oldest first."""
    result = await session.execute(
        select(Assignment, PollingUnit)
        .join(PollingUnit, Assignment.pu_id == PollingUnit.pu_id)
        .where(Assignment.user_id == user_id, Assignment.revoked_at.is_(None))
        .order_by(Assignment.assigned_at, Assignment.id)
    )
    return [(row[0], row[1]) for row in result]


async def active_device(session: AsyncSession, user_id: uuid.UUID) -> Device | None:
    """The user's non-revoked device, if any."""
    result = await session.execute(
        select(Device).where(Device.user_id == user_id, Device.revoked_at.is_(None))
    )
    return result.scalar_one_or_none()


async def record_login(
    session: AsyncSession, user_id: uuid.UUID, at: datetime, new_hash: str | None
) -> None:
    """Set last_login_at, and replace the password hash when it was rehashed."""
    values: dict[str, object] = {"last_login_at": at}
    if new_hash is not None:
        values["password_hash"] = new_hash
    await session.execute(update(User).where(User.id == user_id).values(**values))
