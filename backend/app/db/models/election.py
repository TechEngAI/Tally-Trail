"""polling_units and elections."""

import uuid
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import CheckConstraint, Index, Integer, Interval, Numeric, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import TZ, created_at, uuid_pk


class PollingUnit(Base):
    __tablename__ = "polling_units"
    __table_args__ = (
        CheckConstraint("pu_id ~ '^SIM-[0-9]{5}$'", name="pu_id_format"),
        CheckConstraint("settlement IN ('urban','rural')", name="settlement_values"),
        CheckConstraint("registered_voters >= 0", name="registered_voters_non_negative"),
        CheckConstraint(
            "network_coverage IN ('none','2G','3G','4G')", name="network_coverage_values"
        ),
        Index("polling_units_ward_idx", "state", "lga", "ward"),
    )

    pu_id: Mapped[str] = mapped_column(Text, primary_key=True)
    zone: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    lga: Mapped[str] = mapped_column(Text, nullable=False)
    ward: Mapped[str] = mapped_column(Text, nullable=False)
    settlement: Mapped[str] = mapped_column(Text, nullable=False)
    registered_voters: Mapped[int] = mapped_column(Integer, nullable=False)
    network_coverage: Mapped[str] = mapped_column(Text, nullable=False)
    distance_to_lga_hq_km: Mapped[Decimal | None] = mapped_column(Numeric(6, 1))


class Election(Base):
    __tablename__ = "elections"
    __table_args__ = (
        CheckConstraint(
            "roster_freeze_at < polls_open_at AND polls_open_at < polls_close_at",
            name="time_order",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    polls_open_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    polls_close_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    roster_freeze_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    auto_reveal_after: Mapped[timedelta] = mapped_column(
        Interval, nullable=False, server_default=text("interval '24 hours'")
    )
    created_at: Mapped[datetime] = created_at()
