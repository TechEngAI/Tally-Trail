"""Queries on polling_units."""

from collections.abc import Sequence
from typing import TYPE_CHECKING

from sqlalchemy import Result, literal_column, or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import PollingUnit

if TYPE_CHECKING:
    from app.services.polling_units import UnitRow

_DATA_COLUMNS = (
    "zone",
    "state",
    "lga",
    "ward",
    "settlement",
    "registered_voters",
    "network_coverage",
    "distance_to_lga_hq_km",
)


async def upsert_units(session: AsyncSession, units: Sequence["UnitRow"]) -> tuple[int, int]:
    """INSERT ... ON CONFLICT (pu_id) DO UPDATE only when a value changed.

    Returns (new, updated) counts; unchanged rows are not touched.
    """
    if not units:
        return 0, 0
    insert_stmt = insert(PollingUnit).values(
        [{"pu_id": u.pu_id, **{c: getattr(u, c) for c in _DATA_COLUMNS}} for u in units]
    )
    table = PollingUnit.__table__
    excluded = insert_stmt.excluded
    result: Result[tuple[bool]] = await session.execute(
        insert_stmt.on_conflict_do_update(
            index_elements=[table.c.pu_id],
            set_={c: excluded[c] for c in _DATA_COLUMNS},
            where=or_(*(table.c[c].is_distinct_from(excluded[c]) for c in _DATA_COLUMNS)),
        ).returning(literal_column("(xmax = 0)").label("inserted"))  # xmax = 0: row inserted
    )
    flags = [bool(row.inserted) for row in result]
    new = sum(flags)
    return new, len(flags) - new
