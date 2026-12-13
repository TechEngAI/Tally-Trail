"""Keyset pagination core (pure + query helper), used by repositories and services.

Cursor = base64url(canonical JSON {"t": to_iso(sort_time), "i": "<uuid>"}), opaque to clients.
Rows are ordered by (time, id); queries fetch limit + 1 rows to know whether a next page exists.
The HTTP side (query params, Page schema) is in app.api.pagination.
"""

import json
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import Select, literal, tuple_
from sqlalchemy.orm import InstrumentedAttribute

from app.core.canonical import canonical_json
from app.core.encoding import b64url_decode, b64url_encode
from app.core.errors import AppError, ErrorCode
from app.core.time import from_iso, to_iso

Direction = Literal["asc", "desc"]


@dataclass(frozen=True)
class Cursor:
    time: datetime
    id: uuid.UUID


@dataclass(frozen=True)
class PageParams:
    limit: int
    cursor: Cursor | None


def encode_cursor(time: datetime, row_id: uuid.UUID) -> str:
    """Opaque cursor for the row (time, id)."""
    return b64url_encode(canonical_json({"t": to_iso(time), "i": str(row_id)}))


def _invalid_cursor() -> AppError:
    return AppError(
        ErrorCode.VALIDATION_FAILED,
        "The request failed validation.",
        details=[{"field": "cursor", "issue": "invalid cursor"}],
    )


def decode_cursor(text: str) -> Cursor:
    """Parse a cursor. Raises AppError(VALIDATION_FAILED) on anything malformed."""
    try:
        data = json.loads(b64url_decode(text))
        if not isinstance(data, dict) or set(data) != {"t", "i"}:
            raise ValueError("unexpected cursor shape")
        return Cursor(time=from_iso(str(data["t"])), id=uuid.UUID(str(data["i"])))
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        raise _invalid_cursor() from exc


# Select is generic over its row type; any selectable works here.
def apply_keyset(
    stmt: Select[Any],
    time_col: InstrumentedAttribute[datetime],
    id_col: InstrumentedAttribute[uuid.UUID],
    cursor: Cursor | None,
    direction: Direction,
    limit: int,
) -> Select[Any]:
    """Add the keyset WHERE after `cursor`, ORDER BY (time, id) and LIMIT limit + 1."""
    key = tuple_(time_col, id_col)
    if cursor is not None:
        after = tuple_(literal(cursor.time, time_col.type), literal(cursor.id, id_col.type))
        stmt = stmt.where(key > after if direction == "asc" else key < after)
    if direction == "asc":
        stmt = stmt.order_by(time_col.asc(), id_col.asc())
    else:
        stmt = stmt.order_by(time_col.desc(), id_col.desc())
    return stmt.limit(limit + 1)


def page[RowT](
    rows: Sequence[RowT], limit: int, key: Callable[[RowT], tuple[datetime, uuid.UUID]]
) -> tuple[list[RowT], str | None]:
    """Trim the extra row; next_cursor points after the last returned row, or None at the end."""
    items = list(rows[:limit])
    if len(rows) > limit and items:
        time, row_id = key(items[-1])
        return items, encode_cursor(time, row_id)
    return items, None
