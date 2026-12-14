"""unit_closures, closure_confirmations and unit_summaries."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Integer, SmallInteger, Text, Uuid, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import NOW, TZ, created_at


class UnitClosure(Base):
    __tablename__ = "unit_closures"

    election_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("elections.id"), primary_key=True
    )
    pu_id: Mapped[str] = mapped_column(Text, ForeignKey("polling_units.pu_id"), primary_key=True)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"))
    closed_at: Mapped[datetime | None] = mapped_column(TZ)
    revealed_at: Mapped[datetime | None] = mapped_column(TZ)
    auto_revealed: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))


class ClosureConfirmation(Base):
    __tablename__ = "closure_confirmations"
    __table_args__ = (CheckConstraint("verdict IN ('CONFIRM','DISPUTE')", name="verdict_values"),)

    election_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("elections.id"), primary_key=True
    )
    pu_id: Mapped[str] = mapped_column(Text, ForeignKey("polling_units.pu_id"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), primary_key=True)
    verdict: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()


class UnitSummary(Base):
    """Derived per-unit result of the last comparison (a cache rebuilt by COMPARE_UNIT)."""

    __tablename__ = "unit_summaries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('CONSISTENT_OBSERVED','CONSISTENT_NOT_OBSERVED','DISCREPANCY',"
            "'SINGLE_SOURCE')",
            name="status_values",
        ),
        CheckConstraint("witness_count BETWEEN 0 AND 3", name="witness_count_range"),
        CheckConstraint("flag_count >= 0", name="flag_count_non_negative"),
    )

    election_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("elections.id"), primary_key=True
    )
    pu_id: Mapped[str] = mapped_column(Text, ForeignKey("polling_units.pu_id"), primary_key=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    witness_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    agreeing_roles: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    flag_count: Mapped[int] = mapped_column(Integer, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)
