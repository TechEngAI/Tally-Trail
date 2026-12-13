"""Devices and assignments (contract §7)."""

import uuid
from typing import Annotated, Any

from pydantic import BaseModel, StringConstraints

from app.db.models import Device
from app.schemas.common import UtcDatetime
from app.schemas.unit import UnitOut, unit_out
from app.services.assignments import AssignmentDetail


class DeviceIn(BaseModel):
    # A JWK is an open JSON object; device_keys validates its members.
    public_key_jwk: dict[str, Any]


class DeviceOut(BaseModel):
    id: uuid.UUID
    key_fingerprint: str
    registered_at: UtcDatetime


class AssignedUser(BaseModel):
    pseudonym: str
    display_name: str
    phone: str | None
    email: str | None


class AssignmentOut(BaseModel):
    id: uuid.UUID
    pu_id: str
    unit: UnitOut
    user: AssignedUser
    is_post_freeze: bool
    assigned_at: UtcDatetime
    revoked_at: UtcDatetime | None


class AssignmentRevokeIn(BaseModel):
    # Permanent ledger text, max 500 characters (contract §1.9).
    reason: Annotated[str, StringConstraints(max_length=500)]


def device_out(device: Device) -> DeviceOut:
    return DeviceOut(
        id=device.id, key_fingerprint=device.key_fingerprint, registered_at=device.registered_at
    )


def assignment_out(detail: AssignmentDetail) -> AssignmentOut:
    """Own-org view: includes the user's name and contact details."""
    assignment, user = detail.assignment, detail.user
    return AssignmentOut(
        id=assignment.id,
        pu_id=assignment.pu_id,
        unit=unit_out(detail.unit),
        user=AssignedUser(
            pseudonym=user.pseudonym,
            display_name=user.display_name,
            phone=user.phone,
            email=user.email,
        ),
        is_post_freeze=assignment.is_post_freeze,
        assigned_at=assignment.assigned_at,
        revoked_at=assignment.revoked_at,
    )
