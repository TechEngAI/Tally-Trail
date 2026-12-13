"""Queries on devices (one active signing key per user).

devices is reached through its owner (users.org_id); ownership and org checks are done in
app.services.devices, which answers NOT_FOUND for anything the caller may not touch.
"""

import uuid
from datetime import datetime

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Device, User


async def get_active_for_user(session: AsyncSession, user_id: uuid.UUID) -> Device | None:
    """The user's non-revoked device, if any (also used by GET /me)."""
    result = await session.execute(
        select(Device).where(Device.user_id == user_id, Device.revoked_at.is_(None))
    )
    return result.scalar_one_or_none()


async def get_active_for_user_for_update(
    session: AsyncSession, user_id: uuid.UUID
) -> Device | None:
    result = await session.execute(
        select(Device)
        .where(Device.user_id == user_id, Device.revoked_at.is_(None))
        .with_for_update()
    )
    return result.scalar_one_or_none()


async def fingerprint_exists(session: AsyncSession, fingerprint: str) -> bool:
    result = await session.execute(select(exists().where(Device.key_fingerprint == fingerprint)))
    return bool(result.scalar())


async def get_with_owner_for_update(
    session: AsyncSession, device_id: uuid.UUID
) -> tuple[Device, User] | None:
    """The device and its owner, the device row locked."""
    result = await session.execute(
        select(Device, User)
        .join(User, Device.user_id == User.id)
        .where(Device.id == device_id)
        .with_for_update(of=Device)
    )
    row = result.first()
    return (row[0], row[1]) if row else None


async def add(session: AsyncSession, device: Device) -> None:
    session.add(device)
    await session.flush()


def mark_revoked(device: Device, at: datetime) -> None:
    device.revoked_at = at
