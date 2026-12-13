"""UTC time helpers. Use utcnow(), never datetime.now()."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    """Current time, timezone-aware UTC, microsecond precision."""
    return datetime.now(UTC)


def to_iso(dt: datetime) -> str:
    """Format as YYYY-MM-DDTHH:MM:SS.ffffffZ (always 6 decimals). Raises ValueError if naive."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def from_iso(text: str) -> datetime:
    """Parse an ISO 8601 timestamp ending in Z or +00:00 into an aware UTC datetime.

    Raises ValueError for naive or unparseable input.
    """
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("timestamp must include a UTC offset")
    return dt.astimezone(UTC)
