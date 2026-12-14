"""SQLAlchemy models, one module per aggregate. Importing this package registers every table."""

from app.db.models.device import Device
from app.db.models.election import Election, PollingUnit
from app.db.models.export import Export
from app.db.models.flag import Flag, FlagEvent
from app.db.models.job import Job
from app.db.models.ledger import LedgerEntry, MerkleAnchor, MerkleRoot
from app.db.models.org import Organization, RefreshToken, User
from app.db.models.rate_limit import RateLimitCounter
from app.db.models.roster import Assignment, Invite
from app.db.models.unit import ClosureConfirmation, UnitClosure, UnitSummary
from app.db.models.upload import Extraction, Upload, UploadField

__all__ = [
    "Assignment",
    "ClosureConfirmation",
    "Device",
    "Election",
    "Export",
    "Extraction",
    "Flag",
    "FlagEvent",
    "Invite",
    "Job",
    "LedgerEntry",
    "MerkleAnchor",
    "MerkleRoot",
    "Organization",
    "PollingUnit",
    "RateLimitCounter",
    "RefreshToken",
    "UnitClosure",
    "UnitSummary",
    "Upload",
    "UploadField",
    "User",
]
