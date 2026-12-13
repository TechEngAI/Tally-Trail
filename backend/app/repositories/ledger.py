"""Queries on ledger_entries."""

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time import to_iso
from app.db.models import LedgerEntry
from app.ledger.constants import LEDGER_APPEND_LOCK_KEY
from app.ledger.verify import EntryRecord


async def acquire_append_lock(session: AsyncSession) -> None:
    """Transaction-scoped advisory lock serialising appends; released at commit or rollback."""
    await session.execute(select(func.pg_advisory_xact_lock(LEDGER_APPEND_LOCK_KEY)))


async def latest(session: AsyncSession) -> LedgerEntry | None:
    """The entry with the highest seq, or None when the ledger is empty."""
    result = await session.execute(select(LedgerEntry).order_by(LedgerEntry.seq.desc()).limit(1))
    return result.scalar_one_or_none()


async def next_seq(session: AsyncSession) -> int:
    """Reserve the next value of the ledger_entries.seq sequence."""
    result = await session.execute(
        text("SELECT nextval(pg_get_serial_sequence('ledger_entries', 'seq'))")
    )
    return int(result.scalar_one())


async def insert(session: AsyncSession, entry: LedgerEntry) -> LedgerEntry:
    """Insert one entry with its explicit seq."""
    session.add(entry)
    await session.flush()
    return entry


async def get_range(session: AsyncSession, from_seq: int, to_seq: int) -> list[LedgerEntry]:
    """Entries with from_seq <= seq <= to_seq, ordered by seq."""
    result = await session.execute(
        select(LedgerEntry)
        .where(LedgerEntry.seq >= from_seq, LedgerEntry.seq <= to_seq)
        .order_by(LedgerEntry.seq)
    )
    return list(result.scalars())


def to_record(entry: LedgerEntry) -> EntryRecord:
    """Convert a row to the pure verifier's record (created_at formatted with to_iso)."""
    return EntryRecord(
        seq=entry.seq,
        event_type=entry.event_type,
        actor=entry.actor,
        payload=entry.payload,
        payload_sha256=entry.payload_sha256,
        prev_hash=entry.prev_hash,
        entry_hash=entry.entry_hash,
        key_id=entry.key_id,
        server_sig=entry.server_sig,
        created_at=to_iso(entry.created_at),
    )
