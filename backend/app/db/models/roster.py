"""invites (two-person rule) and assignments."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.enums import InviteStatus, UserRole
from app.db.types import NOW, TZ, created_at, pg_enum, uuid_pk


class Invite(Base):
    __tablename__ = "invites"
    __table_args__ = (
        CheckConstraint("role IN ('ORG_ADMIN','OFFICER')", name="role_values"),
        CheckConstraint("invitee_email IS NOT NULL OR invitee_phone IS NOT NULL", name="contact"),
        CheckConstraint("invitee_email = lower(invitee_email)", name="invitee_email_lowercase"),
        CheckConstraint(
            "role = 'ORG_ADMIN' OR (pu_id IS NOT NULL AND election_id IS NOT NULL)",
            name="officer_has_unit",
        ),
        CheckConstraint(
            "approved_by IS NULL OR approved_by <> proposed_by", name="different_approver"
        ),
        CheckConstraint(
            "status IN ('PROPOSED','REVOKED','EXPIRED') OR code_hash IS NOT NULL",
            name="code_after_approval",
        ),
        CheckConstraint(
            "NOT is_post_freeze OR (reason IS NOT NULL AND length(trim(reason)) >= 10)",
            name="post_freeze_reason",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    election_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("elections.id"))
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("organizations.id"), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        pg_enum(UserRole, "user_role"), nullable=False, server_default=text("'OFFICER'")
    )
    invitee_name: Mapped[str] = mapped_column(Text, nullable=False)
    invitee_email: Mapped[str | None] = mapped_column(Text)
    invitee_phone: Mapped[str | None] = mapped_column(Text)
    pu_id: Mapped[str | None] = mapped_column(Text, ForeignKey("polling_units.pu_id"))
    code_hash: Mapped[str | None] = mapped_column(Text, unique=True)
    status: Mapped[InviteStatus] = mapped_column(
        pg_enum(InviteStatus, "invite_status"), nullable=False, server_default=text("'PROPOSED'")
    )
    proposed_by: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(TZ)
    is_post_freeze: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))
    reason: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    accepted_user: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"))
    accepted_at: Mapped[datetime | None] = mapped_column(TZ)
    created_at: Mapped[datetime] = created_at()


class Assignment(Base):
    __tablename__ = "assignments"
    __table_args__ = (
        Index(
            "assignments_one_active",
            "election_id",
            "org_id",
            "pu_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    election_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("elections.id"), nullable=False)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("organizations.id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    pu_id: Mapped[str] = mapped_column(Text, ForeignKey("polling_units.pu_id"), nullable=False)
    invite_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("invites.id"), nullable=False)
    is_post_freeze: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))
    assigned_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)
    revoked_at: Mapped[datetime | None] = mapped_column(TZ)
