"""Device registration and revocation (contract §7). One active signing key per officer."""

import uuid
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.device_keys import jwk_thumbprint, parse_p256_jwk
from app.core.errors import AppError, ErrorCode
from app.core.time import utcnow
from app.db.enums import UserRole
from app.db.models import Device
from app.ledger import EventType
from app.ledger import append as ledger_append
from app.repositories import devices as devices_repo
from app.services.auth import Principal

NOT_FOUND_MESSAGE = "The resource was not found."
DEVICE_LIMIT_MESSAGE = "You already have an active device. Revoke it first."


def validate_jwk(jwk: dict[str, object]) -> tuple[dict[str, object], str]:
    """The stored JWK (required members only) and its thumbprint. Raises VALIDATION_FAILED."""
    try:
        parse_p256_jwk(jwk)
        fingerprint = jwk_thumbprint(jwk)
    except ValueError as exc:
        raise AppError(
            ErrorCode.VALIDATION_FAILED,
            "The request failed validation.",
            details=[{"field": "public_key_jwk", "issue": str(exc)}],
        ) from exc
    public = {name: jwk[name] for name in ("kty", "crv", "x", "y")}
    return public, fingerprint


async def register(
    session: AsyncSession, principal: Principal, public_key_jwk: dict[str, object]
) -> Device:
    """Register the officer's signing key. Raises VALIDATION_FAILED, DEVICE_LIMIT or CONFLICT."""
    public, fingerprint = validate_jwk(public_key_jwk)
    async with session.begin():
        if await devices_repo.get_active_for_user(session, principal.user_id) is not None:
            raise AppError(ErrorCode.DEVICE_LIMIT, DEVICE_LIMIT_MESSAGE)
        if await devices_repo.fingerprint_exists(session, fingerprint):
            raise AppError(
                ErrorCode.CONFLICT,
                "This key is already registered.",
                details=[{"field": "public_key_jwk", "issue": "key already registered"}],
            )
        device = Device(
            user_id=principal.user_id, public_key_jwk=public, key_fingerprint=fingerprint
        )
        try:
            async with session.begin_nested():
                await devices_repo.add(session, device)
        except IntegrityError as exc:  # a concurrent registration won the race
            if "devices_one_active" in str(exc.orig):
                raise AppError(ErrorCode.DEVICE_LIMIT, DEVICE_LIMIT_MESSAGE) from exc
            raise AppError(ErrorCode.CONFLICT, "This key is already registered.") from exc
        await ledger_append(
            session,
            EventType.DEVICE_REGISTERED,
            principal.pseudonym,
            {"device_id": str(device.id), "key_fingerprint": fingerprint},
        )
    return device


async def revoke_device(
    session: AsyncSession, principal: Principal, device: Device, at: datetime
) -> None:
    """Revoke a device inside the caller's transaction, with its ledger entry."""
    devices_repo.mark_revoked(device, at)
    await session.flush()
    await ledger_append(
        session,
        EventType.DEVICE_REVOKED,
        principal.pseudonym,
        {"device_id": str(device.id), "by": principal.pseudonym},
    )


async def revoke(session: AsyncSession, principal: Principal, device_id: uuid.UUID) -> None:
    """Revoke a device: an officer their own, an org admin any in their org.

    Anything else is NOT_FOUND. Already revoked → no change and no ledger entry.
    """
    async with session.begin():
        found = await devices_repo.get_with_owner_for_update(session, device_id)
        if found is None:
            raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE)
        device, owner = found
        allowed = (principal.role == UserRole.OFFICER and owner.id == principal.user_id) or (
            principal.role == UserRole.ORG_ADMIN and owner.org_id == principal.org_id
        )
        if not allowed:
            raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE)
        if device.revoked_at is None:
            await revoke_device(session, principal, device, utcnow())
