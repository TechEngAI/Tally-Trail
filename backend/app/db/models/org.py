"""organizations, users, refresh_tokens."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CHAR, CheckConstraint, ForeignKey, Index, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.enums import OrgStatus, OrgType, UserRole
from app.db.types import TZ, created_at, pg_enum, uuid_pk

if TYPE_CHECKING:
    from app.db.models.device import Device


class Organization(Base):
    __tablename__ = "organizations"
    __table_args__ = (
        CheckConstraint("party_label IN ('A','B','C','D','E')", name="party_label_values"),
        CheckConstraint(
            "(type = 'PARTY') = (party_label IS NOT NULL)", name="party_label_iff_party"
        ),
        Index(
            "organizations_party_label_unique",
            "party_label",
            unique=True,
            postgresql_where=text("party_label IS NOT NULL"),
        ),
        # Names are unique case-insensitively (schema v1.4).
        Index("organizations_name_lower_unique", text("lower(name)"), unique=True),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    type: Mapped[OrgType] = mapped_column(pg_enum(OrgType, "org_type"), nullable=False)
    status: Mapped[OrgStatus] = mapped_column(
        pg_enum(OrgStatus, "org_status"), nullable=False, server_default=text("'PENDING'")
    )
    party_label: Mapped[str | None] = mapped_column(CHAR(1))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", name="organizations_approved_by_fk", use_alter=True),
    )
    approved_at: Mapped[datetime | None] = mapped_column(TZ)
    created_at: Mapped[datetime] = created_at()

    users: Mapped[list[User]] = relationship(
        back_populates="org", foreign_keys="User.org_id", lazy="raise"
    )


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("pseudonym ~ '^(OFF|ADM)-[0-9a-f]{6}$'", name="pseudonym_format"),
        CheckConstraint("email IS NOT NULL OR phone IS NOT NULL", name="email_or_phone"),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("organizations.id"), nullable=False)
    role: Mapped[UserRole] = mapped_column(pg_enum(UserRole, "user_role"), nullable=False)
    email: Mapped[str | None] = mapped_column(Text, unique=True)
    phone: Mapped[str | None] = mapped_column(Text, unique=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    pseudonym: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(nullable=False, server_default=text("true"))
    last_login_at: Mapped[datetime | None] = mapped_column(TZ)
    created_at: Mapped[datetime] = created_at()

    org: Mapped[Organization] = relationship(
        back_populates="users", foreign_keys=[org_id], lazy="raise"
    )
    devices: Mapped[list[Device]] = relationship(back_populates="user", lazy="raise")


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(TZ)
    created_at: Mapped[datetime] = created_at()
