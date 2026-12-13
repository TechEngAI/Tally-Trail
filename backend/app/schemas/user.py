"""UserMe (contract §2.1) and Org (§2.2)."""

import uuid

from pydantic import BaseModel

from app.db.enums import OrgStatus, OrgType, UserRole
from app.db.models import Organization
from app.schemas.common import UtcDatetime
from app.services.auth import UserProfile


class OrgSummary(BaseModel):
    id: uuid.UUID
    name: str
    type: OrgType
    status: OrgStatus
    party_label: str | None


class Org(OrgSummary):
    created_at: UtcDatetime
    approved_at: UtcDatetime | None


class AssignmentUnit(BaseModel):
    pu_id: str
    state: str
    lga: str
    ward: str
    registered_voters: int


class MyAssignment(BaseModel):
    id: uuid.UUID
    election_id: uuid.UUID
    pu_id: str
    unit: AssignmentUnit
    is_post_freeze: bool
    assigned_at: UtcDatetime


class ActiveDevice(BaseModel):
    id: uuid.UUID
    key_fingerprint: str
    registered_at: UtcDatetime


class UserMe(BaseModel):
    id: uuid.UUID
    pseudonym: str
    display_name: str
    email: str | None
    phone: str | None
    role: UserRole
    org: OrgSummary
    assignments: list[MyAssignment]
    active_device: ActiveDevice | None


def org_summary(org: Organization) -> OrgSummary:
    """Map an organisation row to the UserMe org summary."""
    return OrgSummary(
        id=org.id, name=org.name, type=org.type, status=org.status, party_label=org.party_label
    )


def user_me(profile: UserProfile) -> UserMe:
    """Map the caller's profile to UserMe. Only the caller's own data is included."""
    user, device = profile.user, profile.device
    return UserMe(
        id=user.id,
        pseudonym=user.pseudonym,
        display_name=user.display_name,
        email=user.email,
        phone=user.phone,
        role=user.role,
        org=org_summary(profile.org),
        assignments=[
            MyAssignment(
                id=assignment.id,
                election_id=assignment.election_id,
                pu_id=assignment.pu_id,
                unit=AssignmentUnit(
                    pu_id=unit.pu_id,
                    state=unit.state,
                    lga=unit.lga,
                    ward=unit.ward,
                    registered_voters=unit.registered_voters,
                ),
                is_post_freeze=assignment.is_post_freeze,
                assigned_at=assignment.assigned_at,
            )
            for assignment, unit in profile.assignments
        ],
        active_device=(
            ActiveDevice(
                id=device.id,
                key_fingerprint=device.key_fingerprint,
                registered_at=device.registered_at,
            )
            if device is not None
            else None
        ),
    )
