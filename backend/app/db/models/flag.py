"""flags and flag_events."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, Text, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.enums import FlagSeverity, FlagStatus
from app.db.types import JsonDict, created_at, pg_enum, uuid_pk


class Flag(Base):
    __tablename__ = "flags"
    __table_args__ = (Index("flags_unit_idx", "election_id", "pu_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    election_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("elections.id"), nullable=False)
    pu_id: Mapped[str] = mapped_column(Text, ForeignKey("polling_units.pu_id"), nullable=False)
    upload_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("uploads.id"))
    check_code: Mapped[str] = mapped_column(Text, nullable=False)
    rule_version: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[FlagSeverity] = mapped_column(
        pg_enum(FlagSeverity, "flag_severity"), nullable=False
    )
    status: Mapped[FlagStatus] = mapped_column(
        pg_enum(FlagStatus, "flag_status"), nullable=False, server_default=text("'OPEN'")
    )
    details: Mapped[JsonDict] = mapped_column(JSONB, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    benign_causes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = created_at()


class FlagEvent(Base):
    __tablename__ = "flag_events"
    __table_args__ = (CheckConstraint("length(trim(reason)) >= 5", name="reason_length"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    flag_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("flags.id"), nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    from_status: Mapped[FlagStatus] = mapped_column(
        pg_enum(FlagStatus, "flag_status"), nullable=False
    )
    to_status: Mapped[FlagStatus] = mapped_column(
        pg_enum(FlagStatus, "flag_status"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = created_at()
