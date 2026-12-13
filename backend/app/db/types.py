"""Shared column helpers for the ORM models."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import DateTime, Enum, Uuid, text
from sqlalchemy.orm import mapped_column
from sqlalchemy.orm.properties import MappedColumn

# JSONB documents (payloads, receipts, OCR output) are free-form JSON by design.
JsonDict = dict[str, Any]

TZ = DateTime(timezone=True)
NOW = text("now()")


def pg_enum(enum_cls: type[StrEnum], name: str) -> Enum:
    """A PostgreSQL enum column type; the type itself is created by the migration."""
    return Enum(
        enum_cls,
        name=name,
        create_type=False,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,
    )


def uuid_pk() -> MappedColumn[uuid.UUID]:
    """UUID primary key defaulting to gen_random_uuid() in the database."""
    return mapped_column(Uuid, primary_key=True, server_default=text("gen_random_uuid()"))


def created_at() -> MappedColumn[datetime]:
    """timestamptz NOT NULL DEFAULT now()."""
    return mapped_column(TZ, nullable=False, server_default=NOW)
