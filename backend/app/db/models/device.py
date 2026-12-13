"""devices: one registered signing key per phone."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Text, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.types import NOW, TZ, JsonDict, uuid_pk

if TYPE_CHECKING:
    from app.db.models.org import User


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        Index(
            "devices_one_active",
            "user_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    public_key_jwk: Mapped[JsonDict] = mapped_column(JSONB, nullable=False)
    key_fingerprint: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    registered_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)
    revoked_at: Mapped[datetime | None] = mapped_column(TZ)

    user: Mapped[User] = relationship(back_populates="devices", lazy="raise")
