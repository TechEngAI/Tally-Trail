"""Python enums backing the PostgreSQL enum types in docs/schema.sql."""

from enum import StrEnum


class OrgType(StrEnum):
    PLATFORM = "PLATFORM"
    INEC = "INEC"
    PARTY = "PARTY"
    OBSERVER = "OBSERVER"


class OrgStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    SUSPENDED = "SUSPENDED"


class UserRole(StrEnum):
    PLATFORM_ADMIN = "PLATFORM_ADMIN"
    ORG_ADMIN = "ORG_ADMIN"
    OFFICER = "OFFICER"


class SourceRole(StrEnum):
    INEC = "INEC"
    PARTY = "PARTY"
    OBSERVER = "OBSERVER"
    IREV_MOCK = "IREV_MOCK"


class InviteStatus(StrEnum):
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    ACCEPTED = "ACCEPTED"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"


class UploadStatus(StrEnum):
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    EXTRACTED = "EXTRACTED"
    FAILED = "FAILED"


class FlagStatus(StrEnum):
    OPEN = "OPEN"
    UNDER_REVIEW = "UNDER_REVIEW"
    RESOLVED_BENIGN = "RESOLVED_BENIGN"
    ESCALATED = "ESCALATED"


class FlagSeverity(StrEnum):
    INFO = "INFO"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class JobStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"


class ExportStatus(StrEnum):
    PENDING = "PENDING"
    READY = "READY"
    FAILED = "FAILED"
