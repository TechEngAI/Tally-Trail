"""exports: evidence bundles requested by an organisation."""

import uuid
from datetime import datetime

from sqlalchemy import CHAR, BigInteger, ForeignKey, Text, Uuid, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.enums import ExportStatus
from app.db.types import TZ, created_at, pg_enum, uuid_pk


class Export(Base):
    __tablename__ = "exports"

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("organizations.id"), nullable=False)
    requested_by: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    pu_ids: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    status: Mapped[ExportStatus] = mapped_column(
        pg_enum(ExportStatus, "export_status"), nullable=False, server_default=text("'PENDING'")
    )
    file_path: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str | None] = mapped_column(CHAR(64))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = created_at()
    ready_at: Mapped[datetime | None] = mapped_column(TZ)
