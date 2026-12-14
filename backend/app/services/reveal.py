"""Reveal (BE-14): when a unit's copies become public, manually at closure or at the deadline.

Every later task that needs "is this unit public?" calls `is_revealed`.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time import utcnow
from app.db.enums import FlagSeverity
from app.ledger.events import EventType
from app.ledger.service import SYSTEM_ACTOR, append
from app.repositories import closures as closures_repo
from app.repositories import flags as flags_repo
from app.services import elections as elections_service
from app.services import flags as flags_service
from app.services.election_phase import auto_reveal_at
from app.worker.kinds import JobKind
from app.worker.queue import enqueue

AUTO_REVEAL_BATCH = 200
NOT_CLOSED_BY_OFFICER = "NOT_CLOSED_BY_OFFICER"


async def is_revealed(session: AsyncSession, election_id: uuid.UUID, pu_id: str) -> bool:
    """True when the unit has a unit_closures row with revealed_at set."""
    closure = await closures_repo.get_closure(session, election_id, pu_id)
    return closure is not None and closure.revealed_at is not None


async def reveal(
    session: AsyncSession, election_id: uuid.UUID, pu_id: str, *, auto: bool, actor: str
) -> bool:
    """Reveal the unit; False if it was already revealed (idempotent, row-locked).

    Writes ledger UNIT_REVEALED {"pu_id", "auto"} and enqueues COMPARE_UNIT (deduplicated).
    """
    closure = await closures_repo.lock_closure(session, election_id, pu_id)
    if closure.revealed_at is not None:
        return False
    closure.revealed_at = closure.closed_at or utcnow()
    closure.auto_revealed = auto
    await session.flush()
    await append(session, EventType.UNIT_REVEALED, actor, {"pu_id": pu_id, "auto": auto})
    await enqueue(session, JobKind.COMPARE_UNIT, {"pu_id": pu_id}, dedupe=True)
    return True


async def auto_reveal_due(session: AsyncSession) -> list[str]:
    """REVEAL_DUE: reveal up to one batch of overdue units; return the units revealed now.

    Only units with at least one upload are revealed (contract v1.7 §9); each gets a
    NOT_CLOSED_BY_OFFICER flag. A full batch enqueues another REVEAL_DUE for the rest, so each
    batch commits in its own transaction.
    """
    election = await elections_service.get_current(session)
    if election is None or utcnow() < auto_reveal_at(election):
        return []
    candidates = await closures_repo.unrevealed_units_with_uploads(
        session, election.id, AUTO_REVEAL_BATCH
    )
    revealed = []
    for pu_id in candidates:
        if not await reveal(session, election.id, pu_id, auto=True, actor=SYSTEM_ACTOR):
            continue  # another worker got there first
        if not await flags_repo.unit_flag_exists(
            session, election.id, pu_id, NOT_CLOSED_BY_OFFICER
        ):
            await flags_service.add_unit_flag(
                session,
                election_id=election.id,
                pu_id=pu_id,
                check_code=NOT_CLOSED_BY_OFFICER,
                severity=FlagSeverity.MEDIUM,
                details={},
            )
        revealed.append(pu_id)
    if len(candidates) == AUTO_REVEAL_BATCH:
        await enqueue(session, JobKind.REVEAL_DUE, {}, dedupe=True)
    return revealed
