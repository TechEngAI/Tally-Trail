"""Invite (contract §2.5) and the invite request bodies (§7)."""

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from app.db.enums import InviteStatus, UserRole
from app.schemas.common import UtcDatetime
from app.services.invites import InviteView

InviteeName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
Contact = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=320)]
Reason = Annotated[str, StringConstraints(max_length=500)]


class InviteIn(BaseModel):
    role: Literal["OFFICER", "ORG_ADMIN"]
    election_id: uuid.UUID | None = None
    invitee_name: InviteeName
    invitee_email: Contact | None = None
    invitee_phone: Contact | None = None
    pu_id: Annotated[str, StringConstraints(strip_whitespace=True, max_length=16)] | None = None
    reason: Reason | None = None


class RevokeIn(BaseModel):
    reason: Reason | None = None


class AcceptIn(BaseModel):
    code: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    secret: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class InviteOut(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    election_id: uuid.UUID | None
    role: UserRole
    invitee_name: str
    invitee_email: str | None
    invitee_phone: str | None
    pu_id: str | None
    status: InviteStatus
    proposed_by: str | None
    approved_by: str | None
    approved_at: UtcDatetime | None
    is_post_freeze: bool
    reason: str | None
    expires_at: UtcDatetime
    accepted_by: str | None
    accepted_at: UtcDatetime | None
    created_at: UtcDatetime


class InviteApprovedOut(BaseModel):
    invite: InviteOut
    one_time_code: str


def invite_out(view: InviteView) -> InviteOut:
    """Map an invite view; people appear only as pseudonyms."""
    invite = view.invite
    return InviteOut(
        id=invite.id,
        org_id=invite.org_id,
        election_id=invite.election_id,
        role=invite.role,
        invitee_name=invite.invitee_name,
        invitee_email=invite.invitee_email,
        invitee_phone=invite.invitee_phone,
        pu_id=invite.pu_id,
        status=view.status,
        proposed_by=view.proposed_by,
        approved_by=view.approved_by,
        approved_at=invite.approved_at,
        is_post_freeze=invite.is_post_freeze,
        reason=invite.reason,
        expires_at=invite.expires_at,
        accepted_by=view.accepted_by,
        accepted_at=invite.accepted_at,
        created_at=invite.created_at,
    )
