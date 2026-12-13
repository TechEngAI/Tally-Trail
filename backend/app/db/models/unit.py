"""unit_closures and closure_confirmations."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import TZ, created_at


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
