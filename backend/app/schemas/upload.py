"""Uploads (contract §8), receipts (§2.7) and flags (§2.6)."""

import uuid
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from app.db.enums import FlagSeverity, FlagStatus, SourceRole, UploadStatus
from app.schemas.common import UtcDatetime

PuId = Annotated[str, StringConstraints(pattern=r"^SIM-\d{5}$")]
Count = Annotated[int, Field(ge=0, le=100_000, strict=True)]


class TypedTotals(BaseModel):
    """Totals the officer typed before any OCR result was shown."""

    model_config = ConfigDict(extra="forbid")

    pu_code: PuId
    accredited: Count
    total_valid: Count
    rejected: Count
    total_cast: Count


class CaptureRecord(BaseModel):
    """The signed capture record (contract §8). Strict: unknown keys are refused."""

    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    client_capture_id: uuid.UUID
    election_id: uuid.UUID
    pu_id: PuId
    image_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    typed: TypedTotals
    device_time: AwareDatetime
    key_fingerprint: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class UploadSummaryOut(BaseModel):
    id: uuid.UUID
    pu_id: str
    source: SourceRole
    status: UploadStatus
    is_late: bool
    server_received_at: UtcDatetime


class ReceiptEnvelope(BaseModel):
    # The receipt object exactly as signed (canonical JSON of these keys).
    receipt: dict[str, Any]
    key_id: str
    server_signature: str


class UploadCreatedOut(BaseModel):
    upload: UploadSummaryOut
    receipt: ReceiptEnvelope


class TypedOut(BaseModel):
    pu_code: str | None
    accredited: int | None
    total_valid: int | None
    rejected: int | None
    total_cast: int | None


class FieldOut(BaseModel):
    field: str
    # pu_code is rendered as "SIM-#####" in every value slot; other fields are integers.
    read1: int | str | None
    read2: int | str | None
    words: int | str | None
    typed: int | str | None
    final: int | str | None
    confidence: Literal["HIGH", "LOW"]
    verified: bool


class FlagOut(BaseModel):
    id: uuid.UUID
    pu_id: str
    upload_id: uuid.UUID | None
    check_code: str
    rule_version: str
    severity: FlagSeverity
    status: FlagStatus
    explanation: str
    benign_causes: list[str]
    # Figures involved, labelled by source role; shape depends on the check.
    details: dict[str, Any]
    created_at: UtcDatetime


class UploadDetailOut(BaseModel):
    id: uuid.UUID
    pu_id: str
    source: SourceRole
    uploader: str | None
    status: UploadStatus
    is_late: bool
    server_received_at: UtcDatetime
    device_time: UtcDatetime | None
    image_sha256: str
    image_url: str
    typed: TypedOut
    fields: list[FieldOut]
    flags: list[FlagOut]


class OrgUploadItem(BaseModel):
    id: uuid.UUID
    pu_id: str
    uploader: str | None
    status: UploadStatus
    is_late: bool
    server_received_at: UtcDatetime
    flag_count: int
    max_severity: FlagSeverity | None
