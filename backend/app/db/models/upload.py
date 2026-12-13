"""uploads, extractions, upload_fields."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.enums import SourceRole, UploadStatus
from app.db.types import NOW, TZ, JsonDict, created_at, pg_enum, uuid_pk


class Upload(Base):
    __tablename__ = "uploads"
    __table_args__ = (
        CheckConstraint(
            "image_content_type IN ('image/jpeg','image/png')", name="image_content_type_values"
        ),
        CheckConstraint("typed_accredited >= 0", name="typed_accredited_non_negative"),
        CheckConstraint("typed_total_valid >= 0", name="typed_total_valid_non_negative"),
        CheckConstraint("typed_rejected >= 0", name="typed_rejected_non_negative"),
        CheckConstraint("typed_total_cast >= 0", name="typed_total_cast_non_negative"),
        CheckConstraint(
            "source = 'IREV_MOCK' OR (assignment_id IS NOT NULL AND uploader_id IS NOT NULL"
            " AND device_id IS NOT NULL AND device_signature IS NOT NULL)",
            name="officer_upload_complete",
        ),
        Index("uploads_sha_unique", "election_id", "pu_id", "image_sha256", unique=True),
        Index(
            "uploads_capture_unique",
            "uploader_id",
            "client_capture_id",
            unique=True,
            postgresql_where=text("uploader_id IS NOT NULL"),
        ),
        Index("uploads_unit_idx", "election_id", "pu_id"),
        Index("uploads_phash_idx", "image_phash"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    election_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("elections.id"), nullable=False)
    assignment_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("assignments.id"))
    pu_id: Mapped[str] = mapped_column(Text, ForeignKey("polling_units.pu_id"), nullable=False)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("organizations.id"), nullable=False)
    source: Mapped[SourceRole] = mapped_column(pg_enum(SourceRole, "source_role"), nullable=False)
    uploader_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"))
    device_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("devices.id"))
    client_capture_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    image_path: Mapped[str] = mapped_column(Text, nullable=False)
    image_content_type: Mapped[str] = mapped_column(Text, nullable=False)
    image_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    image_phash: Mapped[str] = mapped_column(CHAR(16), nullable=False)
    capture_record: Mapped[JsonDict | None] = mapped_column(JSONB)
    device_signature: Mapped[str | None] = mapped_column(Text)
    device_time: Mapped[datetime | None] = mapped_column(TZ)
    server_received_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=NOW)
    typed_pu_code: Mapped[str | None] = mapped_column(Text)
    typed_accredited: Mapped[int | None] = mapped_column(Integer)
    typed_total_valid: Mapped[int | None] = mapped_column(Integer)
    typed_rejected: Mapped[int | None] = mapped_column(Integer)
    typed_total_cast: Mapped[int | None] = mapped_column(Integer)
    is_late: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))
    status: Mapped[UploadStatus] = mapped_column(
        pg_enum(UploadStatus, "upload_status"), nullable=False, server_default=text("'QUEUED'")
    )
    ledger_seq: Mapped[int | None] = mapped_column(BigInteger)
    receipt: Mapped[JsonDict | None] = mapped_column(JSONB)
    receipt_signature: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()

    fields: Mapped[list[UploadField]] = relationship(back_populates="upload", lazy="raise")
    extractions: Mapped[list[Extraction]] = relationship(back_populates="upload", lazy="raise")


class Extraction(Base):
    __tablename__ = "extractions"
    __table_args__ = (
        CheckConstraint("read_no IN (1, 2)", name="read_no_values"),
        UniqueConstraint("upload_id", "read_no"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    upload_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("uploads.id"), nullable=False)
    read_no: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_version: Mapped[str] = mapped_column(Text, nullable=False)
    output: Mapped[JsonDict] = mapped_column(JSONB, nullable=False)
    schema_valid: Mapped[bool] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = created_at()

    upload: Mapped[Upload] = relationship(back_populates="extractions", lazy="raise")


class UploadField(Base):
    __tablename__ = "upload_fields"
    __table_args__ = (CheckConstraint("confidence IN ('HIGH','LOW')", name="confidence_values"),)

    upload_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("uploads.id"), primary_key=True)
    field: Mapped[str] = mapped_column(Text, primary_key=True)
    read1_value: Mapped[int | None] = mapped_column(Integer)
    read2_value: Mapped[int | None] = mapped_column(Integer)
    words_value: Mapped[int | None] = mapped_column(Integer)
    typed_value: Mapped[int | None] = mapped_column(Integer)
    final_value: Mapped[int | None] = mapped_column(Integer)
    confidence: Mapped[str] = mapped_column(Text, nullable=False)
    verified: Mapped[bool] = mapped_column(nullable=False)

    upload: Mapped[Upload] = relationship(back_populates="fields", lazy="raise")
